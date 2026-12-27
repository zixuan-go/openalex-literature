import sqlite3,json,re,unicodedata,math,collections,os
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
    CREATE INDEX IF NOT EXISTS sp ON sightings(pid);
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
def ingest(db,root,run,c):
    db.execute('insert or ignore into runs values(?,?,?,?)',(run.name,c['project'],js(c),utc()))
    done=set(r[0:2] for r in db.execute('select distinct name,raw from sightings where run=?',(run.name,)))
    for q in calls(run):
        name=q['name'];raw=q['raw']
        if not raw or (name,raw) in done or name.endswith('-unpaywall'):continue
        data=read(root/raw)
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
        cap=c['limit'] if oa else c['s2_limit']
        if name.startswith('Q'):
            n=db.execute("select count(*) from sightings where run=? and name=?",(run.name,name)).fetchone()[0]
            rows=rows[:max(0,cap-n)]
        for pos,r in enumerate(rows):
            obj=r.get('citingPaper',r.get('citedPaper',r))
            if not obj or not obj.get('title'):continue
            p=decode(obj,oa)
            if not c['start']<=p['year']<=c['end']:continue
            if name.startswith('Q') and c.get('start_after') and p['date']<c['start_after']:continue
            i=register(db,p)
            if not i:continue
            db.execute('insert into projects values(?,?,?,?) on conflict(project,pid) do update set last_run=excluded.last_run',(c['project'],i,run.name,run.name))
            db.execute('insert or ignore into sightings values(?,?,?,?,?)',(run.name,name,i,raw,pos))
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
def hits(t,terms):
    return [x for x in terms if (' '+x.casefold()) in t]
def score(p,c,year):
    title=norm(p['title']);ab=norm(p['abstract']);g=c['groups']
    matches={k:hits(title+ab,v) for k,v in g.items()}
    val={k:1 if hits(title,v) else .76 if matches[k] else 0 for k,v in g.items()}
    priority=any(x.casefold() in p['journal'].casefold() for x in c.get('preferred',[]))
    penalty=26 if hits(title,c.get('negative',[])) else 0
    focus=hits(title,c.get('focus',[]))
    bonus=17 if focus else 0
    if any(hits(title+ab,[x]) for x in c.get('exclude',[])):penalty+=80
    if any(not matches[k] for k in c.get('required',[])):penalty+=32
    rel=min(100,round(max(0,sum(v*w for v,w in zip(val.values(),c['weights']))-penalty+bonus)))
    def part(keys):return round(100*sum(val[k] for k in keys)/max(len(keys),1))
    overlap=part(c['conflict']);trans=part(c['transfer'])
    annual=(p['citations'] if p['citations'] is not None else p.get('s2_citations'))
    return dict(relevance=rel,transfer=trans,overlap=overlap,annual=round(annual/max(1,year-p['year']+1),2) if annual is not None else None,
                tags=[k for k in g if matches[k]],terms={k:v for k,v in matches.items() if v},
                focus=focus,preferred=priority,penalty=penalty,rank=round(.80*rel+.12*trans+.08*overlap+3*priority,2))
def rank(db,run,c):
    project=c['project']; items=[]
    rules=rqv.rubric(c)
    records=rqv.last_checks(db,c)
    rescore=not (run/'results'/'summary.json').exists()
    if rescore:db.execute('delete from scores where run=?',(run.name,))
    for r in db.execute('select a.pid,a.meta,b.first_run,b.last_run from papers a join projects b using(pid) where project=? order by pid',(project,)):
        p=json.loads(r[1]);p.update(pid=r[0],first_run=r[2],last_run=r[3])
        if not c['start']<=p['year']<=c['end']:continue
        s=score(p,c,int(utc()[:4]))

        p.update(s)
        p['sources']=[x[0] for x in db.execute('select distinct name from sightings join runs using(run) where pid=? and project=? order by name',(r[0],project))]
        files=db.execute("select path,sha from files where pid=? and status='verified' order by created,sha",(r[0],)).fetchall()
        p['local'],p['hashes'],file_issues=rqv.active_files(files,run.parent.parent,records.get(p['pid'],{}))
        p['media']=[x[0] for x in db.execute("select status from files where pid=? and status!='verified'",(r[0],))]
        p['notes']=[json.loads(x[0]) for x in db.execute('select note from notes where pid=? and project=? order by at',(r[0],project))]
        if p['notes'] and p['notes'][-1].get('review_score') is not None:
            p['rank']=round(.35*p['rank']+.65*float(p['notes'][-1]['review_score']),2)
        p['flags']=[x[0] for x in db.execute('select reason from flags where pid=? or other=?',(r[0],r[0]))]
        p['flags'].extend(file_issues)
        p['flags_critical']=any(x.startswith(('ID conflict','title conflict')) for x in p['flags']) or p.get('crossref')=='review'
        p['discovery']=p['rank']
        q=p['rqv']=rqv.evaluate(p,c,rules,records.get(p['pid'],{}))
        p['rank']=q['priority']
        if q['retracted']:p['flags'].append('retracted')
        if q['grade']=='D':p['flags'].append('D: excluded from selection')
        if q['publication_check'].get('corrections'):p['flags'].append('correction: '+', '.join(q['publication_check']['corrections']))
        if rescore:
            db.execute('insert or replace into scores values(?,?,?)',(run.name,p['pid'],js(dict(s,rank=p['rank'],discovery=p['discovery'],rqv=q))))
        items.append(p)
    db.commit()
    return sorted(items,key=lambda x:(-x['discovery'],x['pid']))
def select(items,c):
    filtered=[p for p in items if p['rqv']['grade']!='D' and p['abstract'] and not p['media'] and not p['flags_critical'] and (not p['notes'] or p['notes'][-1].get('decision')!='exclude')]
    pool=[p for p in filtered if p['notes'] and p['notes'][-1].get('decision')=='include']
    for p in filtered:
        if len(pool)>=c['top']:break
        if p not in pool and p['relevance']>=c.get('min_score',25):pool.append(p)
    return rqv.order(sorted(pool[:c["top"]],key=lambda p:-p["discovery"]),c)
def seeds(pool,c):
    out=[]
    for p in pool:
        if p['doi'] in c.get('seed_dois',[]) and p['oa']:out.append(p)
    for p in pool:
        if len(out)>=c['seed_count']:break
        if p['oa'] and p.get('doi') and p not in out:out.append(p)
    return out[:c['seed_count']]
