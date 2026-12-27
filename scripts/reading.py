"""Small, auditable views of a server-side queue. Scientific judgments come from the reader."""
import json,random,hashlib,subprocess
from itertools import zip_longest
from collections import defaultdict
from sources import utc,streams
from catalog import calls,rank,select

def append(path,item):
    with path.open("a",encoding="utf8") as f:
        f.write(json.dumps(item,ensure_ascii=False)+"\n")

def lines(path):
    return [json.loads(s) for s in path.read_text(encoding="utf8").splitlines()] if path.exists() else []

def queue_rows(pool,run):
    return [[p["pid"],p["tags"],bool(p["abstract"]),p["first_run"]==run.name] for p in pool]

def index(run,pool,full=True):
    rows=queue_rows(pool,run)
    dest=run/"queue.json"
    tmp=dest.with_suffix(".part")
    tmp.write_text(json.dumps(rows,ensure_ascii=False),encoding="utf8")
    tmp.replace(dest)
    if full:(run/"results"/"queue.json").write_bytes(dest.read_bytes())

def queue(run):
    path=run/"queue.json"
    if not path.exists():path=run/"results"/"queue.json"
    if path.exists():return json.loads(path.read_text(encoding="utf8"))
    # Existing exports predate the queue. Re-export for the new eligibility policy.
    return [[p["pid"],p.get("tags",[]),bool(p["abstract"]),p["first_run"]==run.name]
            for p in json.loads((run/"results"/"shortlist.json").read_text(encoding="utf8"))]

def read_batch(db,run,a,c=None):
    # A committed page can be inspected before the download command finishes.
    log=run/"calls.jsonl";index_path=run/"queue.json"
    if a.pids and not a.unread:rows=[]
    elif c is not None and (not index_path.exists() or (log.exists() and log.stat().st_mtime_ns>index_path.stat().st_mtime_ns)):
        rows=queue_rows(select(rank(db,run,c,persist=False),c),run)
    else:rows=queue(run)
    if a.new_only:rows=[x for x in rows if x[3]]
    if a.missing:rows=[x for x in rows if not x[2]]
    if a.direction:rows=[x for x in rows if a.direction in x[1]]
    ids=[x[0] for x in rows]
    if a.stream:
        allowed=set(ids)
        ids=[i for i, in db.execute("""select pid from retrieval join sightings using(run,name,raw,position)
            where run=? and name=? group by pid order by min(ordinal),pid""",(run.name,a.stream)) if i in allowed]
    if a.pids:
        ids=list(dict.fromkeys(a.pids))
    elif a.tail:
        # Stratify by source list, not by interleaved global rank.
        allowed=set(ids)
        groups=defaultdict(list)
        for name,i,pos in db.execute("""select name,pid,min(ordinal) from retrieval join sightings
              using(run,name,raw,position) where run=? and name not like '%-seed-%'
              group by name,pid order by name,3,pid""",(run.name,)):
            if i in allowed and (not a.stream or a.stream==name):groups[name].append(i)
        for name,seq in groups.items():
            tail=seq[len(seq)*3//4:]
            random.Random(run.name+name).shuffle(tail)
            groups[name]=tail
        ids=list(dict.fromkeys(i for row in zip_longest(*groups.values()) for i in row if i is not None))
    if a.unread:
        available={i for i,_,present,_ in rows if present}
        seen={i for r in lines(run/"reads.jsonl") if r["level"]==a.level for i in r["pids"] if i not in available or i not in r.get("unavailable",[])}
        ids=[i for i in ids if i not in seen]
    size=a.batch or (len(ids) if a.pids else 12)
    picked=ids[a.offset:a.offset+size]
    papers={i:json.loads(v) for i,v in db.execute("""select p.pid,p.meta from papers p join projects j using(pid)
        join runs r using(project) where r.run=? and p.pid in (select value from json_each(?))""",
        (run.name,json.dumps(picked)))}
    if len(papers)!=len(picked):raise ValueError("Unknown project pid")
    receipt=dict(time=utc(),generation=len(calls(run)),level=a.level,tail=a.tail,pids=picked,offset=a.offset,total=len(ids),stream=a.stream)
    if a.level=="fulltext" and not a.pids:raise ValueError("Full text requires explicit --pids")
    for i in picked:
        p=papers[i]
        if a.level=="title":
            print(str(i)+("?" if not p["abstract"] else ""),p["title"])
            continue
        row={"pid":i,"year":p["year"],"title":p["title"]}
        if not p["abstract"]:
            row["missing_abstract"]=True
            if a.level=="abstract":receipt.setdefault("unavailable",[]).append(i)
        row.update(doi=p["doi"],oa=p["oa"],venue=p["journal"])
        if a.level=="abstract":
            row.update(abstract=p["abstract"] or None,kind=p["kind"],s2=p["s2"],retracted=p["retracted"])
        if a.level=="fulltext":
            files=db.execute("select path,sha from files where pid=? and status='verified'",(i,)).fetchall()
            if a.sha:files=[f for f in files if f["sha"]==a.sha]
            if len(files)!=1:raise ValueError(f"pid {i}: require one verified PDF, specify --sha for versions")
            pdf=run.parent.parent/files[0]["path"]
            if hashlib.sha256(pdf.read_bytes()).hexdigest()!=files[0]["sha"]:raise ValueError("PDF changed")
            # Regenerate pages from the verified file, not a possibly stale sidecar.
            cmd=["pdftotext","-f",str(a.page),"-l",str(a.page),"-enc","UTF-8",str(pdf),"-"]
            text=subprocess.check_output(cmd,timeout=45).decode("utf8","replace")
            row.update(page=a.page,sha=files[0]["sha"],text=text[a.char_offset:a.char_offset+a.chars],
                       more=a.char_offset+a.chars<len(text))
            receipt.update(page=a.page,char_offset=a.char_offset,chars=a.chars)
            receipt.setdefault("versions",{})[i]=files[0]["sha"]
        print(json.dumps(row,ensure_ascii=False,separators=(",",":")))
    if picked:append(run/"reads.jsonl",receipt)

INCOMPLETE={"failed","blocked","untried","rate_limited","quota_exhausted","partial"}

def progress(db,run,c):
    log=calls(run)
    observed=defaultdict(set)
    for name,raw,pid in db.execute("select name,raw,pid from sightings where run=?",(run.name,)):
        observed[name,raw].add(pid)
    channels={name:direction for name,direction,_,_ in streams(c)}
    stats={name:dict(direction=d,state="untried",seen=0) for name,d in channels.items()}
    seen=set()
    for q in log:
        name=q["name"]
        if name not in stats:
            if not name.split("-")[0].isdigit() or name.endswith(("-crossref","-unpaywall")):continue
            stats[name]=dict(direction="citations",state="untried",seen=0)
        s=stats[name]
        if not q["raw"]:
            status=q["status"]
            s["state"]="rate_limited" if str(status) in ("429","cooldown") else "quota_exhausted" if status=="quota_exhausted" else "failed"
            s["status"]=status
            if "retry_after_s" in q:s.update(retry_after_s=q["retry_after_s"],as_of=q["time"])
            continue
        for key in ("status","retry_after_s","as_of"):s.pop(key,None)
        items=observed[name,q["raw"]]
        if not q.get("timed_out"):s["seen"]+=q["returned"]
        s["reranked"]=q.get("reranked")
        s["new_unique"]=len(items-seen)
        s["repeat_fraction"]=round(1-len(items-seen)/len(items),4) if items else None
        seen.update(items)
        if q.get("timed_out"):
            s["state"]="partial"
            continue
        if not q["returned"] and not q.get("start",0):
            s["state"]="blocked" if q.get("matched") else "empty"
            continue
        end=not q["returned"] or (q.get("matched") is not None and s["seen"]>=q["matched"])
        if name.endswith("-s2"):
            more=q.get("next_token") if "-bulk-" in name else q.get("next_offset")
            s["state"]="more" if more else "end"
            if "-bulk-" not in name and more is None and (q.get("matched") or 0)>s["seen"]:s["state"]="blocked"
            continue
        s["state"]="window_end" if end and "search.semantic" in q["params"] else "end" if end else "more"
        if not end and "cursor" in q["params"] and "next_cursor" in q and not q["next_cursor"]:
            s["state"]="blocked"
    return stats

def decide(db,run,c,path):
    """The reader chooses a next action. Counters describe coverage, never scientific merit."""
    stats=progress(db,run,c)
    if not path:
        print(json.dumps(stats,ensure_ascii=False))
        return
    x=json.loads(path.read_text(encoding="utf-8-sig"))
    log=run/"decisions.jsonl"
    previous=lines(log)
    reads=lines(run/"reads.jsonl")
    shown={i for row in reads for i in row["pids"]}
    reviewed=set(x.get("reviewed",[]))
    findings=x.get("new_information",{})
    coverage=x.get("coverage",{})
    if not isinstance(findings,dict) or not isinstance(coverage,dict):raise ValueError("Expected evidence maps")
    cited={int(i) for i in findings}|{i for group in coverage.values() for i in group}
    if not reviewed<=shown or not cited<=reviewed:raise ValueError("Use PIDs actually shown and reviewed")
    if not all(isinstance(v,str) and v.strip() for v in [x.get("reason"),x.get("risk"),*findings.values()]):
        raise ValueError("Document rationale, residual risk and findings")
    action=x.get("decision","pause_incomplete" if x.get("constraint") else "review")
    if action not in ("continue","reformulate","expand","read","review","stop_with_risk","pause_incomplete"):
        raise ValueError("Unknown research action")
    scenario=c.get("scenario","explore")
    already={i for z in previous for i in z.get("reviewed",[])}
    checked={d for z in previous for d,pids in z.get("coverage",{}).items() if pids}
    checked.update(d for d,pids in coverage.items() if pids)
    failed=[name for name,s in stats.items() if s["state"] in INCOMPLETE]
    gaps=sorted({s["direction"] for s in stats.values()}-checked-{"citations"})
    sample=reviewed & {i for row in reads if row["tail"] for i in row["pids"]}
    if action=="stop_with_risk":
        if not (reviewed|already) or not all(isinstance(x.get(k),str) and x[k].strip() for k in ("counterevidence","synthesis")):
            raise ValueError("A stop requires reviewed evidence, a countercheck and synthesis")
        if failed and not findings and not any(z.get("new_information") for z in previous):
            action="pause_incomplete"
        if scenario=="systematic" and (failed or gaps or not x.get("checks",{}).get("resolved") or
                any(s["state"]=="more" for s in stats.values()) or
                {r[0] for r in queue(run)}-already-reviewed):
            action="pause_incomplete"
        if scenario=="novelty" and (failed or gaps or not all(x.get("checks",{}).get(k) for k in ("prior_art","citations","alternative_terms"))):
            action="pause_incomplete"
    record=dict(x,time=utc(),scenario=scenario,streams=stats,decision=action,gaps=gaps,failed=failed,
                tail_reviewed=sorted(sample),newly_reviewed=len(reviewed-already),reviewed=sorted(reviewed))
    append(log,record)
    print(json.dumps({k:record[k] for k in ("decision","newly_reviewed","gaps","failed","tail_reviewed")},ensure_ascii=False))
    return action
