"""Run from any project. Root points to a local persistent catalog, not to this package."""
from sources import *
from catalog import *
from fulltext import download,verify
from outputs import export
import argparse
import rqv,reading
from linux_support import home, credential, lock
def notes(db,c,f):
    for n in json.loads(Path(f).read_text(encoding='utf-8-sig')):
        i=n['pid']
        if not db.execute('select 1 from projects where pid=? and project=?',(i,c['project'])).fetchone():raise ValueError('Unknown paper')
        if n.get('decision') not in ('include','exclude','review') or not 0<=n.get('review_score',50)<=100:raise ValueError('Invalid note')
        if 'judgment' in n:
            j=n['judgment']
            if not isinstance(j,dict) or not all(rqv.filled(j.get(k)) for k in 'RQV') or not all(rqv.filled(n.get(k)) for k in ('basis','source','finding','limitations')):
                raise ValueError("Document R/Q/V independently, cite a source and state limitations")
        if n.get('basis')=='fulltext':
            hashes={r[0] for r in db.execute("select sha from files where pid=? and status='verified'",(i,))}
            if not n.get('pages') or not hashes or (n.get("sha") or (next(iter(hashes)) if len(hashes)==1 else None)) not in hashes:
                raise ValueError('Full text review requires verified pages and an unambiguous PDF')
            n.setdefault("sha",next(iter(hashes)))
        if not db.execute('select 1 from notes where pid=? and project=? and note=?',(i,c['project'],js(n))).fetchone():
            db.execute('insert into notes values(?,?,?,?)',(c['project'],i,utc(),js(n)))
    db.commit()
def verify_all(db,root):
    bad=[]
    assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
    assert not db.execute('pragma foreign_key_check').fetchall()
    for f in db.execute("select * from files where status='verified'").fetchall():
        path=root/f['path']
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest()!=f['sha']:bad.append((f['pid'],'hash'))
        else:
            status,txt=verify(path,meta(db,f['pid']))
            if status!='verified':bad.append((f['pid'],status))
            elif not path.with_suffix('.txt').exists():path.with_suffix('.txt').write_text(txt,encoding='utf8')
    print('Catalog integrity OK; file issues:',bad)
    if bad:raise SystemExit(2)
def refine(db,run,c,path):
    """Append query streams without invalidating earlier stream identifiers or pages."""
    extra=config(path)
    for k in ('project','start','end','filter','semantic_filter'):
        if extra.get(k)!=c.get(k):raise ValueError(f"Changed {k}: start a new review")
    start=len(c["queries"])
    for k in ("semantic","directions","s2_bulk"):
        default=lambda n: f"Q{n+1:02}" if k=="directions" else ""
        c.setdefault(k,[default(i) for i in range(start)]).extend(
            extra.get(k,[default(start+i) for i in range(len(extra["queries"]))]))
    c["queries"].extend(extra["queries"])
    rows=list(zip(map(tuple,c["queries"]),c["semantic"],c["s2_bulk"],c["directions"]))
    if set(rows[:start]) & set(rows[start:]) or len(set(rows[start:]))!=len(rows[start:]):
        raise ValueError("Duplicate refinement. Page or retry the existing stream with --more.")
    names=[n for n,*_ in streams(c) if int(n.split("-")[0][1:])>start]
    if not names:raise ValueError("No new stream enabled under this run's source settings")
    with db:db.execute("update runs set config=? where run=?",(js(c),run.name))
    reading.append(run/'refinements.jsonl',dict(time=utc(),added=extra,names=names))
    return names

def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['review','update','continue','export','download','notes','check','backup','status','lookup','publication','assess','read','decide'])
    p.add_argument('--scenario',choices=list(rqv.SCENARIOS),help='Reading purpose, default explore or profile scenario')
    p.add_argument('--root',type=Path,default=home())
    p.add_argument('--config',type=Path)
    p.add_argument('--run')
    p.add_argument('--input',type=Path)
    p.add_argument('--days',type=int)
    p.add_argument('--limit',type=int)
    p.add_argument('--mode',choices=['quick','topic','deep'],default='topic')
    p.add_argument('--rounds',type=int,default=None)
    p.add_argument('--xlsx',action='store_true')
    p.add_argument('--refresh',action='store_true')
    p.add_argument('--text')
    p.add_argument('--retry',action='store_true',help='Resume failed or untried streams without advancing successful ones')
    p.add_argument('--more',nargs='+',help='Advance named streams, or all')
    p.add_argument('--level',choices=['title','abstract','fulltext'],default='title')
    p.add_argument('--pids',type=int,nargs='+')
    p.add_argument('--offset',type=int,default=0)
    p.add_argument('--batch',type=int,help="Display size, not a research cutoff")
    p.add_argument('--unread',action='store_true',help='Skip previously shown titles or abstracts')
    p.add_argument('--brief',action='store_true',help='Refresh the reading queue, defer reports and spreadsheets')
    p.add_argument('--preview',action='store_true',help='Display a reading batch immediately')
    p.add_argument('--direction')
    p.add_argument('--stream',help='Inspect a single source in its native order')
    p.add_argument('--new-only',action='store_true')
    p.add_argument('--missing',action='store_true')
    p.add_argument('--tail',action='store_true')
    p.add_argument('--sha')
    p.add_argument('--page',type=int,default=1)
    p.add_argument('--char-offset',type=int,default=0)
    p.add_argument('--chars',type=int,default=2400)
    a=p.parse_args()
    if a.preview and a.level=='fulltext':p.error('Use read with explicit PDF pages')
    if a.unread and a.level=='fulltext':p.error('Choose the physical PDF page instead')
    if a.brief and (a.xlsx or a.action=='export' or a.mode=='deep'):p.error('Use full export for deep or Excel output')
    if a.config and a.action=='continue' and a.more:p.error('Use new streams or page an existing stream separately')
    if min(a.page,a.chars,12 if a.batch is None else a.batch)<1 or min(a.char_offset,a.offset,a.limit or 0,a.rounds or 0)<0:p.error('Invalid range')
    if a.pids and a.action!='continue' and (a.tail or a.direction or a.stream or a.new_only or a.missing):p.error('Explicit pids cannot be combined with view filters')
    if a.retry and (a.action!='continue' or a.more or a.pids or a.config or a.rounds is not None):p.error('Use continue --retry by itself')
    if a.more and a.action!='continue':p.error('--more requires continue')
    if a.action=='continue' and not a.more and a.rounds is None and not a.pids and not a.config and not a.retry:a.more=['all']
    if a.rounds is None:a.rounds=int(a.action=='continue' and bool(a.pids))
    if not a.root.is_absolute():p.error('--root must be absolute')
    root=a.root.resolve()
    if a.action=='status' and not (root/'library.sqlite').exists():
        print('No catalog yet:',root)
        return
    if a.action=='review' and root.is_relative_to(home()) and not home().parent.is_dir():
        raise SystemExit('Shared workspace not ready. Specify an independent absolute --root.')
    if a.action!='review' and not (root/'library.sqlite').exists():raise SystemExit('No catalog at '+str(root))
    root.mkdir(exist_ok=True,parents=True)
    if a.action in ('read','lookup','status') or (a.action=='decide' and not a.input):
        db=sqlite3.connect((root/'library.sqlite').as_uri()+'?mode=ro',uri=True,timeout=10)
        db.row_factory=sqlite3.Row
    else:
        lock(root,network=False)
        db=open_db(root)
    if a.action=='status':
        print(root)
        for r in db.execute('select project,count(*) works from projects group by project'):print(dict(r))
        for r in db.execute('select run,project,started from runs order by started desc limit 15'):print(dict(r))
        return
    if a.action=='check':return verify_all(db,root)
    if a.action=='backup':
        dest=root/'backups'/('catalog-'+str(time.time_ns())+'.sqlite');dest.parent.mkdir(exist_ok=True)
        with sqlite3.connect(dest) as destdb:db.backup(destdb)
        print(dest);return
    if a.action=='lookup':
        if not a.text:raise SystemExit('--text required')
        for r in db.execute("select pid,json_extract(meta,'$.title'),json_extract(meta,'$.doi') from papers where instr(lower(meta),lower(?))>0 limit ?",(a.text,a.limit or 20)):print(*r)
        return
    new=a.action in ('review','update')
    if not new and not a.run:raise SystemExit('Specify --run')
    rid=a.run or dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    if not re.fullmatch(r'[\w-]+',rid):raise SystemExit('Invalid run')
    run=root/'runs'/rid
    if new:
        if not a.config:raise SystemExit('Provide --config profile.json')
        c=config(a.config)
        if any(url==OA for _,_,url,_ in streams(c)):credential()
        if a.scenario:c['scenario']=a.scenario
        rqv.rubric(c)
        if a.action=='update':
            prev=db.execute('select max(started) from runs where project=?',(c['project'],)).fetchone()[0]
            if not prev:raise SystemExit('Run review first')
            if a.days is not None:
                if a.days<1:raise SystemExit('Invalid window')
                since=(dt.date.today()-dt.timedelta(days=a.days)).isoformat()
                c['start_after']=since
        run.mkdir(parents=True,exist_ok=False)
        (run/'profile.json').write_text(js(c),encoding='utf8')
        db.execute('insert into runs values(?,?,?,?)',(rid,c['project'],js(c),utc()));db.commit()
    else:
        rec=db.execute('select config from runs where run=?',(rid,)).fetchone()
        if not rec:raise SystemExit('Run not found')
        c=json.loads(rec[0])
        previous=run/'results'/'summary.json'
        if previous.is_file() and not a.scenario:
            a.scenario=json.loads(previous.read_text(encoding='utf8')).get('scenario')
        if not a.brief and (run/'results'/'Literature.xlsx').exists():a.xlsx=True
        if a.scenario:c['scenario']=a.scenario
        rqv.rubric(c)
    if a.action=='read':return reading.read_batch(db,run,a,c)
    if a.action=='decide':return reading.decide(db,run,c,a.input)
    if a.action=='continue':
        if a.input and reading.decide(db,run,c,a.input) in ("stop_with_risk","pause_incomplete","read"):return
        if a.config:a.more=refine(db,run,c,a.config)
        # Recover response files logged before an interrupted commit.
        ingest(db,root,run,c)
        if a.retry:
            pending=[n for n,v in reading.progress(db,run,c).items() if v["state"] in reading.INCOMPLETE]
            a.more=[n for n in pending if "-seed-" not in n]
            a.pids=sorted({pid for q in calls(run) if q["name"] in pending and "-seed-" in q["name"]
                           for pid in q.get("seed_pids",[int(q["name"].split("-")[0])])})
            a.rounds=int(bool(a.pids))
            if not pending:print("No outstanding failed or untried requests.")
    started=time.perf_counter()
    remote=0.0
    print('Library',root,'run',rid,flush=True)
    processing=0.0
    first_ready=None
    def commit_page(rec,data):
        nonlocal processing,first_ready
        t=time.perf_counter()
        ingest(db,root,run,c,rec,data)
        processing+=time.perf_counter()-t
        if first_ready is None and db.execute('select 1 from sightings where run=? limit 1',(rid,)).fetchone():
            first_ready=time.perf_counter()-started
    cl=Client(root,run,0 if a.refresh or a.action=='update' else 7,on_page=commit_page)
    if new or a.action=='continue':
        if new or a.more:
            t=time.perf_counter()
            collect(cl,c,names=None if new or a.more==['all'] else a.more)
            remote+=time.perf_counter()-t
        if not db.execute('select count(*) from sightings where run=?',(rid,)).fetchone()[0]:
            status=reading.progress(db,run,c)
            elapsed=time.perf_counter()-started
            reading.append(run/'timings.jsonl',dict(time=utc(),action=a.action,wall_s=elapsed,
                retrieval_wall_s=remote,local_s=elapsed-remote,ingest_s=processing,first_ready_s=first_ready))
            if any(v["state"] in reading.INCOMPLETE for v in status.values()):
                raise SystemExit("No records and incomplete requests. Inspect calls.jsonl and retry with continue --retry.")
            print("No eligible records in this batch. Check remaining streams with decide.",status)
            return
        expanded={int(q['name'].split('-')[0]) for q in calls(run) if q['name'][0].isdigit() and q['raw'] and '-citing-' in q['name']}
        for _ in range(a.rounds):
            pool=select(rank(db,run,c,persist=False),c)
            eligible=[x for x in pool if (a.pids or x['pid'] not in expanded) and (a.action!='update' or x['first_run']==rid)]
            ss=[x for x in eligible if x['pid'] in a.pids and (x['oa'] or (x['s2'] and c.get('s2_limit',1)))] if a.pids else seeds(eligible,c)
            if not ss:break
            before=db.execute('select count(*) from projects where project=?',(c['project'],)).fetchone()[0]
            t=time.perf_counter()
            expand(cl,c,ss)
            remote+=time.perf_counter()-t
            expanded.update(x['pid'] for x in ss)
            if db.execute('select count(*) from projects where project=?',(c['project'],)).fetchone()[0]==before:break
    if a.action=='notes':
        if not a.input:raise SystemExit('--input required')
        notes(db,c,a.input)
    if a.action in ('publication','assess'):
        if not a.input:raise SystemExit('--input required')
        print('Validated',rqv.ingest_checks(db,root,c,a.input,a.action),a.action,'records')
    if a.action=='download' or (a.action in ('review','update','continue') and a.limit!=0 and
            (a.limit or (a.mode!='quick' and db.execute("select 1 from notes where project=? limit 1",(c["project"],)).fetchone()))):
        pool=select(rank(db,run,c,persist=False),c)
        if a.action=='update':pool=[p for p in pool if p['first_run']==rid]
        if a.pids and a.action=='download':pool=[p for p in pool if p['pid'] in a.pids]
        elif a.limit is None and a.action!='download':
            pool=[p for p in pool if p['notes'] and p['notes'][-1].get('decision')=='include']
        n=a.limit if a.limit is not None else len(pool)
        if n>0:
            t=time.perf_counter()
            download(db,root,run,pool,n,cl)
            remote+=time.perf_counter()-t
    if a.brief:
        selection=select(rank(db,run,c,persist=False),c)
        print('Queue',len(selection),'papers. Reports deferred until export.')
    else:selection=export(db,root,run,c)
    reading.index(run,selection,not a.brief)
    if not a.brief and (a.mode=='deep' or a.action=='download' or (run/'results'/'Institutional-access.csv').exists()):
        import csv
        from outputs import url
        with (run/'results'/'Institutional-access.csv').open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f)
            writer.writerow(['ID','Year','Title','Journal','DOI','Record','Open link','Status'])
            for p in selection:
                if not p['local']:
                    row=[p['pid'],p['year'],p['title'],p['journal'],p['doi'],url(p),p['open_url'],'check access' if not p['pdf'] else 'check failed download']
                    writer.writerow([("'"+str(x)) if str(x).startswith(('=','+','-','@')) else x for x in row])
    if a.xlsx:
        from portable_excel import save
        save(run/'results')
    if a.preview:
        if a.action=='continue':a.pids=None
        reading.read_batch(db,run,a)
    elapsed=time.perf_counter()-started
    reading.append(run/'timings.jsonl',dict(time=utc(),action=a.action,brief=a.brief,wall_s=elapsed,
        retrieval_wall_s=remote,local_s=elapsed-remote,ingest_s=processing,first_ready_s=first_ready))
if __name__=='__main__':main()
