"""Independent judgments and legacy evidence validation. No publication or access proxy supplies a quality score."""
import hashlib
import json
import math
import re
from pathlib import Path
from urllib.parse import urlsplit
from sources import utc

DIMENSIONS = {
    "R": {"problem":"科学问题", "method":"方法相关性", "object":"研究对象",
          "conditions":"实验条件", "metrics":"评价指标"},
    "Q": {"publication":"同行评审与出版状态", "venue":"期刊或会议学术水平",
          "theory":"理论推导与假设", "validation":"实验设计与验证",
          "reproducibility":"数据、代码与可复现性", "independent":"独立引用与后续验证"},
    "V": {"conflict":"创新性冲突风险", "transfer":"方法借鉴", "theory":"理论支撑",
          "comparison":"对比实验", "ideas":"研究启发"},
}
SCENARIOS = {
    "explore":{"label":"初次探索"},
    "systematic":{"label":"系统综述"},
    "novelty":{"label":"创新性查重"},
    "theory":{"label":"理论依据"},
    "baseline":{"label":"对比方法"},
    "citation":{"label":"正式引用"},
}
PEER = {"unknown":"未核实","verified":"已确认","unreviewed":"未同行评审"}
SCHEMA = "rqv-1"
PUB = SCHEMA + "/publication"

def rubric(c):
    cfg=c.get("rqv",{})
    scenario=c.get("scenario","explore")
    if scenario not in SCENARIOS:raise ValueError("Unknown scenario")
    return dict(version=SCHEMA,scenario=scenario,scenarios=SCENARIOS,
                dimensions=DIMENSIONS,checks=cfg.get("checks",{}),unmapped=[])


def record_url(p):
    if p.get("doi"):return "https://doi.org/"+p["doi"]
    if p.get("oa"):return "https://openalex.org/"+p["oa"]
    return "https://www.semanticscholar.org/paper/"+p.get("s2","")

def require(ok,reason):
    if not ok:raise ValueError(reason)

def filled(s):
    return isinstance(s,str) and bool(s.strip()) and s.strip().casefold() not in ("待填写","待评估","todo","pending","-","?")

def link(s):
    return filled(s) and urlsplit(s).scheme=="https" and bool(urlsplit(s).hostname)

def preprint(p,kind):
    return (p.get("kind")=="preprint" or kind=="preprint" or
            (p.get("doi") or "").casefold().startswith(("10.48550/arxiv.","10.1101/")) or
            (p.get("journal") or "").casefold()=="arxiv")

def publication(p,entry):
    kind=entry.get("kind") or p.get("kind") or "unknown"
    peer=PEER[entry.get("peer_review","unknown")]
    if preprint(p,kind):
        kind="preprint"
        peer="预印本"
    note=entry.get("peer_evidence") or "未核实针对该版本的同行评审记录。"
    if entry.get("remarks"):
        note+=" "+entry["remarks"]
    return dict(kind=kind,peer=peer,source=entry.get("peer_url") or record_url(p),note=note,
                retracted=bool(p.get("retracted") or entry.get("retracted")),
                publication_check=entry)

def validate_publication(p,x):
    require(x.get("peer_review") in PEER,"peer_review must be unknown, verified or unreviewed")
    require(filled(x.get("kind")) and link(x.get("peer_url")) and filled(x.get("peer_evidence")),
            "Specify kind, evidence and an HTTPS source for this version")
    require(type(x.get("retracted")) in (bool,type(None)),"Invalid retraction flag")
    if x["peer_review"]=="verified":
        require(not preprint(p,x["kind"]) and x.get("article_specific") is True,
                "Article-specific peer review evidence required for this version")
    if "authors" in x:
        require(isinstance(x["authors"],list) and x["authors"] and all(map(filled,x["authors"])) and
                link(x.get("authors_url")),"Author correction requires publisher source")
    require(isinstance(x.get("remarks",""),str),"Invalid remarks")
    require(isinstance(x.get("corrections",[]),list) and all(map(link,x.get("corrections",[]))),"Invalid correction links")
    require(isinstance(x.get("sources",[]),list) and all(filled(s) for s in x.get("sources",[])),"Invalid source list")

def publication_template(p):
    return dict(pid=p["pid"],doi=p["doi"],title=p["title"],kind=p.get("kind") or "unknown",
                peer_review="unknown",article_specific=False,peer_url=record_url(p),peer_evidence="",
                retracted=True if p.get("retracted") else None,remarks="",corrections=[],sources=[])

def last_checks(db,c):
    out={}
    for r in db.execute("""select pid,kind,data from checks join projects using(pid)
                           where project=? and kind in (?,?) order by at""",
                        (c["project"],PUB,SCHEMA+"/"+c["project"])):
        out.setdefault(r[0],{})["pub" if r[1]==PUB else "assessment"]=json.loads(r[2])
    return out

def check_pages(pages,count):
    require(filled(pages),"Physical PDF pages required")
    for part in re.split(r"[,，]",pages):
        m=re.fullmatch(r"\s*(\d+)(?:\s*[-–]\s*(\d+))?\s*",part)
        require(m,"Use physical page numbers and ranges")
        require(1<=int(m[1])<=int(m[2] or m[1])<=count,"Page outside verified PDF")

def validate_assessment(db,root,p,x,pub,rules):
    require(x.get("basis")=="fulltext" and x.get("read_complete") is True,
            "A complete full-text review is required. Use notes for excerpts.")
    sha=x.get("sha")
    row=db.execute("select path from files where pid=? and sha=? and status='verified'",(p["pid"],sha)).fetchone()
    require(row,"Specify the exact verified PDF sha")
    path=root/row[0]
    require(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==sha,"PDF absent or changed")
    from fulltext import verify
    status,text=verify(path,p)
    require(status=="verified","File identity could not be verified")
    pages=len(text.rstrip().split("\f"))
    check_pages(x.get("pages"),pages)
    for group,dims in DIMENSIONS.items() if x.get("dimensions") else ():
        values=x.get("dimensions",{}).get(group,{})
        require(set(values)==set(dims),"Missing or unknown "+group+" dimension")
        for k,v in values.items():
            if v is None:continue
            require(type(v) in (float,int) and math.isfinite(v) and 0<=v<=100,"Invalid score "+group+"."+k)
    for k in ("reviewer","finding","limitations","grade_reason","relevance_reason","value_reason"):
        require(filled(x.get(k)),k+" required")
    for k in DIMENSIONS["Q"]:
        require(filled(x.get("evidence",{}).get(k)),"Evidence required for Q."+k)
    for k in rules["checks"]:
        require(filled(x.get("checks",{}).get(k)),"Answer or explain inapplicability of "+k)
    grade=x.get("grade")
    require(grade in ("S","A","B","C","D"),"Invalid evidence grade")
    require(not pub["retracted"] or grade=="D","Retracted works must be D")
    if grade in ("S","A","B"):
        require(pub["peer"]=="已确认" and pub["kind"]!="unknown",
                "Verified peer review and publication type required for B or higher")
    if grade in ("S","A"):
        require(x.get("rigorous_validation") is True,"Document rigorous validation for S/A")
    if grade=="S":
        require(link(x.get("independent_url")) and x.get("strong_venue") is True and
                x["independent_url"] not in (pub["source"],record_url(p)),
                "S requires independent validation evidence and documented venue assessment")
    if grade=="D":require(filled(x.get("critical_issue")) or pub["retracted"],"Record the critical issue")
    if x.get("critical_issue"):require(grade=="D","Critical problems require grade D")
    x["publication_basis"]=publication_basis(pub)
    x["page_count"]=pages

def ingest_checks(db,root,c,file,action):
    rows=json.loads(Path(file).read_text(encoding="utf-8-sig"))
    require(isinstance(rows,list) and rows,"Expected a non-empty JSON array")
    by_pid=last_checks(db,c)
    rules=rubric(c)
    kind=PUB if action=="publication" else SCHEMA+"/"+c["project"]
    seen=set()
    with db:
        for x in rows:
            i=x.get("pid")
            require(type(i) is int and i not in seen,"Duplicate or invalid pid")
            seen.add(i)
            r=db.execute("select meta from papers join projects using(pid) where pid=? and project=?",(i,c["project"])).fetchone()
            require(r,"Unknown project record")
            p=dict(json.loads(r[0]),pid=i)
            require(x.get("doi")==p["doi"] and x.get("title")==p["title"],"Identity mismatch for "+str(i))
            old=by_pid.get(i,{})
            if action=="publication":
                validate_publication(p,x)
                before=old.get("pub")
            else:
                validate_assessment(db,root,p,x,publication(p,old.get("pub",{})),rules)
                before=old.get("assessment")
            if before!=x:
                db.execute("insert into checks values(?,?,?,?)",(i,kind,utc(),json.dumps(x,ensure_ascii=False)))
    return len(seen)

def publication_basis(pub):
    return [pub["kind"],pub["peer"],pub["source"],pub["publication_check"].get("corrections",[])]

def active_files(files,root,entries):
    paths,hashes,issues=[],[],[]
    sha=entries.get("assessment",{}).get("sha")
    for rel,digest in files:
        pdf=root/rel
        if not pdf.is_file():
            issues.append("missing PDF: "+digest)
        elif digest==sha and hashlib.sha256(pdf.read_bytes()).hexdigest()!=digest:
            issues.append("changed PDF: "+digest)
        else:
            paths.append(rel)
            hashes.append(digest)
    return paths,hashes,issues

def template(p,rules):
    return dict(pid=p["pid"],doi=p["doi"],title=p["title"],sha=p["hashes"][0] if len(p["hashes"])==1 else "",
        available_sha=p["hashes"],basis="fulltext",read_complete=False,pages="",reviewer="",
        evidence={k:"" for k in DIMENSIONS["Q"]},checks={k:"" for k in rules["checks"]},
        grade="",grade_reason="",rigorous_validation=False,strong_venue=False,independent_url="",
        critical_issue="",finding="",limitations="",relevance_reason="",value_reason="")

def evaluate(p,c,rules,entries):
    pub=publication(p,entries.get("pub",{}))
    if pub["publication_check"].get("authors"):
        p["original_authors"]=p["authors"]
        p["authors"]=pub["publication_check"]["authors"]
    assessment=entries.get("assessment")
    stale=bool(assessment and (assessment["sha"] not in p["hashes"] or
          assessment["publication_basis"]!=publication_basis(pub) or
          assessment["doi"]!=p["doi"] or assessment["title"]!=p["title"] or
          not set(rules["checks"]).issubset(assessment["checks"])))
    if stale:assessment=None
    note=next((n for n in reversed(p["notes"]) if n.get("judgment") and (n.get("basis")!="fulltext" or n.get("sha") in p["hashes"])),None)
    if assessment:
        dims=assessment.get("dimensions") or {axis:{} for axis in DIMENSIONS}
        R,Q,V=(assessment[k] for k in ("relevance_reason","grade_reason","value_reason"))
        grade=assessment["grade"]
    else:
        dims={axis:{} for axis in DIMENSIONS}
        R,Q,V=(note["judgment"].get(k) if note else None for k in "RQV")
        grade="待评估"
    if pub["retracted"] or (stale and entries["assessment"]["grade"]=="D"):
        grade="D"
        Q=None
    if grade=="D":route="撤稿或严重问题，仅供核查"
    elif grade=="C" or pub["peer"] in ("预印本","未同行评审"):route="查新或方法参考，先核对正式版本"
    elif grade=="待评估":route="待复核全文与评审依据" if pub["peer"]!="已确认" else "待复核全文"
    elif grade=="B":route="注明验证局限后有条件引用"
    else:route="核对具体论断与适用范围后引用"
    if stale and grade!="D":route="证据版本或要求变化，须重新复核"
    if pub["publication_check"].get("corrections") and grade!="D":route="先核对正式更正。"+route
    scenario=rules["scenario"]
    return dict(**pub,scenario=scenario,R=R,Q=Q,V=V,grade=grade,route=route,
                basis="fulltext" if assessment else note.get("basis","pending") if note else "pending",dimensions=dims,
                priority=None,checks=assessment["checks"] if assessment else {},assessment=assessment,stale=stale)
