import sqlite3,json,re,unicodedata,collections
from pathlib import Path
from difflib import SequenceMatcher
from sources import read,key,utc
import rqv
def js(x):return json.dumps(x,ensure_ascii=False)
def norm(s):
    return ' '+re.sub(r'[\W_]+',' ',unicodedata.normalize('NFKC',s or '').casefold()).strip()+' '
def clean(s):return re.sub(r'\s+',' ',s or '').strip()
def doi(s):return re.sub(r'^(https?://(dx\.)?doi.org/|doi:\s*)','',(s or '').strip().lower())
def decode(p,oa):
    if oa:
        words=p.get('abstract_inverted_index') or {}
        ab=' '.join(w for _,w in sorted((i,t) for t,loc in words.items() for i in loc))
        locs=[l for l in p.get('locations',[]) if l.get('is_oa')]
        pdf=[(p.get('content_urls') or {}).get('pdf')]+[l.get('pdf_url') for l in locs]
        v=((p.get('primary_location') or {}).get('source') or {}).get('display_name')
        authors=[a['author']['display_name'] for a in p['authorships']]
    else:
        ab=p.get('abstract');pdf=[(p.get('openAccessPdf') or {}).get('url')]
        v=p.get('venue');authors=[a['name'] for a in p.get('authors') or []]
    date=(p.get('publication_date') or p.get('publicationDate') or str(p.get('year') or ''))
    return dict(title=clean(p['title']),doi=doi(p.get('doi') or (p.get('externalIds') or {}).get('DOI')),
        oa=p['id'].split('/')[-1] if oa else '',s2=p.get('paperId',''),year=int(date[:4] or 0),date=date,
        authors=[a for a in authors if a],journal=v or '',abstract=clean(ab),pdf=list(dict.fromkeys(x for x in pdf if x)),
        open_url=(p.get('open_access') or {}).get('oa_url') or next((x for x in pdf if x),''),
        citations=p.get('cited_by_count'),s2_citations=p.get('citationCount'),influential=p.get('influentialCitationCount'),
        kind=p.get('type',''),retracted=bool(p.get('is_retracted')),updated=p.get('updated_date',''))
def open_db(root):
    db=sqlite3.connect(root/'library.sqlite',timeout=30)
    db.row_factory=sqlite3.Row
    db.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS papers(pid INTEGER PRIMARY KEY, meta TEXT, first_seen TEXT, last_seen TEXT);
    CREATE TABLE IF NOT EXISTS aliases(alias TEXT PRIMARY KEY,pid INTEGER REFERENCES papers);
    CREATE TABLE IF NOT EXISTS projects(project TEXT,pid INTEGER REFERENCES papers,first_run TEXT,last_run TEXT,PRIMARY KEY(project,pid));
    CREATE TABLE IF NOT EXISTS runs(run TEXT PRIMARY KEY,project TEXT,config TEXT,started TEXT);
    CREATE TABLE IF NOT EXISTS sightings(run TEXT,name TEXT,pid INTEGER,raw TEXT,position INTEGER,PRIMARY KEY(run,name,raw,position));
    CREATE TABLE IF NOT EXISTS retrieval(run TEXT,name TEXT,raw TEXT,position INTEGER,direction TEXT,ordinal INTEGER,relevance_score REAL,rerank_score REAL,reranked INTEGER,PRIMARY KEY(run,name,raw,position));
    CREATE INDEX IF NOT EXISTS sp ON sightings(pid);
    CREATE INDEX IF NOT EXISTS cached_page ON sightings(raw,name);
    CREATE TABLE IF NOT EXISTS relations(src INTEGER,dst INTEGER,kind TEXT,source TEXT,PRIMARY KEY(src,dst,kind,source));
    CREATE TABLE IF NOT EXISTS flags(pid INTEGER,other INTEGER,reason TEXT,PRIMARY KEY(pid,other,reason));
    CREATE TABLE IF NOT EXISTS scores(run TEXT,pid INTEGER,details TEXT,PRIMARY KEY(run,pid));
    CREATE TABLE IF NOT EXISTS files(pid INTEGER,sha TEXT,path TEXT,url TEXT,status TEXT,created TEXT,PRIMARY KEY(pid,sha));
    CREATE TABLE IF NOT EXISTS notes(project TEXT,pid INTEGER,at TEXT,note TEXT,PRIMARY KEY(project,pid,at));
    CREATE TABLE IF NOT EXISTS checks(pid INTEGER,kind TEXT,at TEXT,data TEXT,PRIMARY KEY(pid,kind,at));
    """)
    return db
def meta(db,i):return json.loads(db.execute('select meta from papers where pid=?',(i,)).fetchone()[0])
def save(db,i,p):db.execute('update papers set meta=?,last_seen=? where pid=?',(js(p),utc(),i))
def register(db,p):
    names=[f'{k}:{p[k]}' for k in ['doi','oa','s2'] if p.get(k)]
    if not names:return None
    ids=[r[0] for a in names for r in db.execute('select pid from aliases where alias=?',(a,))]
    if ids:
        i=ids[0];old=meta(db,i)
        if len(set(ids))>1 or any(old.get(k) and p.get(k) and old[k]!=p[k] for k in ('doi','oa','s2')):
            db.execute('insert or ignore into flags values(?,?,?)',(i,ids[-1],'ID conflict '+','.join(names)));return None
        if norm(old['title'])!=norm(p['title']) and SequenceMatcher(None,norm(old['title']),norm(p['title'])).ratio()<.8:
            db.execute('insert or ignore into flags values(?,?,?)',(i,i,'title conflict '+p['title']))
            return None
        old['pdf']=list(dict.fromkeys(old['pdf']+p['pdf']))
        for k,v in p.items():
            if k=='pdf' or v in ('',None,[]):continue
            if k in ('s2_citations','influential','s2') or not old.get(k) or (p['oa'] and p['updated']>=old['updated'] and k not in ['abstract','retracted']):
                old[k]=v
            if k=='abstract' and len(v)>len(old[k]):old[k]=v
        save(db,i,old)
    else:i=db.execute('insert into papers(meta,first_seen,last_seen) values(?,?,?)',(js(p),utc(),utc())).lastrowid
    db.executemany('insert or ignore into aliases values(?,?)',[(a,i) for a in names])
    return i
def calls(run):
    f=run/'calls.jsonl'
    return [json.loads(x) for x in f.read_text(encoding='utf8').splitlines()] if f.exists() else []
def reuse_page(db,run,c,q):
    """Copy a previously indexed, identical query page within the same project."""
    row=db.execute("""select s.run,u.config from sightings s join runs u using(run)
        join retrieval using(run,name,raw,position) where s.raw=? and s.name=? and u.project=?
        and s.run!=? limit 1""",(q['raw'],q['name'],c['project'],run.name)).fetchone()
    if not row:return False
    previous=json.loads(row[1])
    if any(previous.get(k)!=c.get(k) for k in ('start','end','start_after')):return False
    keys=(row[0],q['name'],q['raw'])
    db.execute("""insert or ignore into sightings select ?,name,pid,raw,position from sightings
        where run=? and name=? and raw=?""",(run.name,*keys))
    db.execute("""insert or ignore into retrieval select ?,name,raw,position,?,position+?,
        relevance_score,rerank_score,reranked from retrieval where run=? and name=? and raw=?""",
        (run.name,q['direction'],q['start']+1,*keys))
    db.execute("""update projects set last_run=? where project=? and pid in
        (select pid from sightings where run=? and name=? and raw=?)""",(run.name,c['project'],*keys))
    return True

def ingest(db,root,run,c,page=None,payload=None):
    db.execute('insert or ignore into runs values(?,?,?,?)',(run.name,c['project'],js(c),utc()))
    offsets=collections.Counter()
    done=set() if page else set(r[0:2] for r in db.execute('select distinct name,raw from sightings where run=?',(run.name,)))
    for q in ([page] if page else calls(run)):
        name=q['name'];raw=q['raw']
        start=q.get("start",offsets[name])
        offsets[name]+=q.get("returned",0)
        if not raw or (name,raw) in done or name.endswith('-unpaywall'):continue
        if page and name.startswith('Q') and q.get('cache_hit') and reuse_page(db,run,c,q):continue
        data=payload if page else read(root/raw)
        if isinstance(data,list):data={'data':data}
        if name.endswith('-crossref'):
            i=int(name.split('-')[0]);p=meta(db,i);m=data['message']
            v=clean((m.get('title') or [''])[0]);p['crossref']=('matched' if doi(m.get('DOI'))==p['doi'] and SequenceMatcher(None,norm(v),norm(p['title'])).ratio()>.85 else 'review')
            p['update_to']=m.get('update-to',[])
            if not p['abstract'] and p['crossref']=='matched':p['abstract']=clean(re.sub('<[^>]+>',' ',m.get('abstract','')))
            save(db,i,p)
            db.execute('insert or ignore into checks values(?,?,?,?)',(i,'crossref',q['time'],js({'status':p['crossref'],'title':v,'raw':raw})))
            continue
        oa=name.endswith('-oa')
        rows=data.get('results',data.get('data',data.get('recommendedPapers',[data])))
        direction=q.get("direction",name.split("-")[0] if name.startswith("Q") else "citations")
        for pos,r in enumerate(rows):
            if not r:continue
            obj=r.get('citingPaper',r.get('citedPaper',r))
            if not obj or not obj.get('title'):continue
            p=decode(obj,oa)
            if not c['start']<=p['year']<=c['end']:continue
            if name.startswith('Q') and c.get('start_after') and p['date']<c['start_after']:continue
            i=register(db,p)
            if not i:continue
            db.execute('insert into projects values(?,?,?,?) on conflict(project,pid) do update set last_run=excluded.last_run',(c['project'],i,run.name,run.name))
            db.execute('insert or ignore into sightings values(?,?,?,?,?)',(run.name,name,i,raw,pos))
            db.execute("insert or ignore into retrieval values(?,?,?,?,?,?,?,?,?)",
                       (run.name,name,raw,pos,direction,start+pos+1,obj.get("relevance_score"),
                        obj.get("rerank_score"),data.get("meta",{}).get("reranked")))
            if name[0].isdigit():
                seed,mode,src=name.split('-')
                if mode=='seed':continue
                a,b=(i,int(seed)) if mode=='citing' else (int(seed),i)
                db.execute('insert or ignore into relations values(?,?,?,?)',(a,b,'related' if mode=='similar' else 'cites',src))
        done.add((name,raw))
    db.commit()
def find_versions(db,items):
    bins=collections.defaultdict(list)
    for p in items:
        t=norm(p['title']).strip()
        if len(t)<20:continue
        first=(p['authors'] or [''])[0].split(' ')[-1].casefold()
        for sig in {t[:28],t[-28:],first+' '+t[:10]}:
            for a,u in bins[sig]:
                if abs(a['year']-p['year'])<=2 and (u==t or SequenceMatcher(None,t,u).ratio()>=.93):
                    x,y=sorted((p['pid'],a['pid']))
                    db.execute('insert or ignore into flags values(?,?,?)',(x,y,'possible version'))
            bins[sig].append((p,t))
    db.commit()
def observations(db,run,c,repair=True):
    # A refreshed stream replaces earlier observations for ranking only. Raw history stays intact.
    # Legacy projections omitted scores. Recover global ranks from the logged page lengths.
    missing=db.execute("""select 1 from sightings left join retrieval using(run,name,raw,position)
                         where run=? and ordinal is null limit 1""",(run.name,)).fetchone()
    if missing:
        offset=collections.Counter()
        for q in calls(run):
            if not q["raw"]:continue
            name=q["name"]
            direction=q.get("direction",name.split("-")[0] if name.startswith("Q") else "citations")
            if repair:
                db.execute("""insert or ignore into retrieval
                    select run,name,raw,position,?,position+?,NULL,NULL,NULL from sightings
                    where run=? and name=? and raw=?""",(direction,offset[name]+1,run.name,name,q["raw"]))
            offset[name]+=q.get("returned",0)
    by_pid=collections.defaultdict(list)
    for row in db.execute("""SELECT s.pid,s.run,s.name,s.raw,s.position,r.direction,r.ordinal,
            r.relevance_score,r.rerank_score,r.reranked FROM sightings s JOIN runs u ON u.run=s.run
            LEFT JOIN retrieval r USING(run,name,raw,position)
            WHERE u.project=? ORDER BY (s.run=?) DESC,u.started DESC,s.name,s.position""",
            (c["project"],run.name)):
        o=dict(row)
        pid=o.pop("pid")
        o["rank"]=o.pop("ordinal") or o["position"]+1
        o["direction"]=o["direction"] or (o["name"].split("-")[0] if o["name"].startswith("Q") else "citations")
        if o["reranked"] is not None:o["reranked"]=bool(o["reranked"])
        by_pid[pid].append(o)
    return by_pid

def fuse(items,c,current):
    # Reciprocal ranks are only comparable within a direction. Interleave independent lists.
    streams=collections.defaultdict(set)
    for p in items:
        for hit in p["retrieval"]:
            if hit["run"]==current and "-bulk-" not in hit["name"]:streams[hit["direction"]].add(hit["name"])
    queues=collections.defaultdict(dict)
    prior=[]
    for p in items:
        obs=p["retrieval"]
        groups=collections.defaultdict(dict)
        for hit in obs:
            if hit["run"]!=current or "-seed-" in hit["name"]:continue
            ranks=groups[hit["direction"]]
            name=hit["name"]
            ranks[name]=min(ranks.get(name,hit["rank"]),hit["rank"])
        p["tags"]=list(groups) or list(dict.fromkeys(x["direction"] for x in obs))
        p["discovery"]=None
        p["direction_scores"]={}
        if not groups:prior.append(p)
        for direction,ranks in groups.items():
            # Bulk is a coverage list, not a relevance ranking. It casts no fusion vote.
            ranked={k:v for k,v in ranks.items() if "-bulk-" not in k}
            best=min((ranked or ranks).values())
            rrf=c.get("fusion")=="rrf" or (c.get("fusion","auto")=="auto" and len(streams[direction])>1)
            score=(sum(1/(60+r) for r in ranked.values()) if rrf else 1/best) if ranked else 0
            p["direction_scores"][direction]=score
            queues[direction][p["pid"]]=(-score,best,min(n for n,v in (ranked or ranks).items() if v==best),p["pid"],p)
            p["discovery"]=max(p["discovery"] or 0,score)
    order=list(dict.fromkeys(c.get("directions") or [f"Q{i+1:02}" for i in range(len(c["queries"]))]))
    ordered=[d for d in order if d in queues]+[d for d in queues if d not in order]
    active=[collections.deque(sorted(queues[d].values())) for d in ordered]
    seen=set()
    result=[]
    while active:
        for q in active:
            while q and q[0][-2] in seen:q.popleft()
            if q:
                *_,pid,p=q.popleft()
                seen.add(pid)
                result.append(p)
        active=[q for q in active if q]
    result.extend(prior)
    for pos,p in enumerate(result,1):p["rank"]=p["discovery_position"]=pos
    return result

def rank(db,run,c,persist=True):
    project=c['project']; items=[]
    history=observations(db,run,c,repair=persist)
    rules=rqv.rubric(c)
    records=rqv.last_checks(db,c)
    rows=db.execute('select a.pid,a.meta,b.first_run,b.last_run from papers a join projects b using(pid) where project=? order by pid',(project,)).fetchall()
    pids=[r[0] for r in rows]
    flags=collections.defaultdict(list);files=collections.defaultdict(list);media=collections.defaultdict(list);notes=collections.defaultdict(list)
    for start in range(0,len(pids),800):
        batch=pids[start:start+800]
        marks=','.join('?' for _ in batch)
        queries=(
            (flags,f'select pid,other,reason from flags where pid in ({marks}) or other in ({marks})',batch+batch),
            (files,f"select pid,path,sha from files where status='verified' and pid in ({marks}) order by created,sha",batch),
            (media,f"select pid,status from files where status!='verified' and pid in ({marks})",batch),
            (notes,f'select pid,note from notes where project=? and pid in ({marks}) order by at',[project,*batch]))
        for index,(target,sql,args) in enumerate(queries):
            found=db.execute(sql,args).fetchall()
            for row in found:target[row[0]].append(row)
            if index==0:
                for pid,other,reason in found:
                    if other in batch and other!=pid:flags[other].append((pid,other,reason))
    for r in rows:
        p=json.loads(r[1]);p.update(pid=r[0],first_run=r[2],last_run=r[3])
        if not c['start']<=p['year']<=c['end']:continue
        p["retrieval"]=history[p["pid"]]
        p["sources"]=sorted({o["name"] for o in p["retrieval"]})
        p['local'],p['hashes'],file_issues=rqv.active_files(files.get(p['pid'],[]),run.parent.parent,records.get(p['pid'],{}))
        p['media']=[x[1] for x in media.get(p['pid'],[])]
        p['notes']=[json.loads(x[1]) for x in notes.get(p['pid'],[])]
        p['flags']=list(dict.fromkeys(x[2] for x in flags.get(p['pid'],[])))
        p['flags'].extend(file_issues)
        p['flags_critical']=any(x.startswith(('ID conflict','title conflict')) for x in p['flags']) or p.get('crossref')=='review'
        q=p['rqv']=rqv.evaluate(p,c,rules,records.get(p['pid'],{}))
        if q['retracted']:p['flags'].append('retracted')
        if q['grade']=='D':p['flags'].append('D: excluded from selection')
        if q['publication_check'].get('corrections'):p['flags'].append('correction: '+', '.join(q['publication_check']['corrections']))
        items.append(p)
    ordered=fuse(items,c,run.name)
    if persist:
        db.executemany("insert or replace into scores values(?,?,?)",(
            (run.name,p["pid"],js({k:p[k] for k in ("rank","discovery","discovery_position","rqv")})) for p in ordered))
        db.commit()
    return ordered

def select(items,c):
    pool=[p for p in items if p["rqv"]["grade"]!="D" and not p["flags_critical"]
          and not (p["notes"] and p["notes"][-1]["decision"]=="exclude")]
    return pool

def seeds(pool,c):
    chosen=set(c.get("seed_dois",[]))
    eligible=[p for p in pool if p["oa"] or (p["s2"] and c.get("s2_limit",1))]
    eligible.sort(key=lambda p:p["doi"] not in chosen)
    return eligible[:c.get("seed_count",1)]
