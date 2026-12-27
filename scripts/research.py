"""Run from any project. Root points to a local persistent catalog, not to this package."""
from sources import *
from catalog import *
from fulltext import download,verify
from outputs import export
import argparse,sys,subprocess,shutil
import rqv
BASE=Path(__file__).resolve().parent.parent
from linux_support import home, credential, lock
def notes(db,c,f):
    for n in json.loads(Path(f).read_text(encoding='utf-8-sig')):
        i=n['pid']
        if not db.execute('select 1 from projects where pid=? and project=?',(i,c['project'])).fetchone():raise ValueError('Unknown paper')
        if n.get('decision') not in ('include','exclude','review') or not 0<=n.get('review_score',50)<=100:raise ValueError('Invalid note')
        if n.get('basis')=='fulltext' and (not n.get('pages') or not db.execute("select 1 from files where pid=? and status='verified'",(i,)).fetchone()):raise ValueError('Full text review requires a verified document and pages')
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
def workbook(run):
    bundled=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node'
    if (bundled/'bin/node').is_file() and (bundled/'node_modules/@oai/artifact-tool').is_dir():
        subprocess.run([str(bundled/'bin/node'),str(BASE/'scripts'/'sheet.mjs'),str(run.resolve())],check=True)
    else:
        from portable_excel import save
        save(run/'results')
def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['review','update','continue','export','download','notes','check','backup','status','lookup','publication','assess'])
    p.add_argument('--scenario',choices=list(rqv.SCENARIOS),help='Reading purpose, default explore or profile scenario')
    p.add_argument('--root',type=Path,default=home())
    p.add_argument('--config',type=Path)
    p.add_argument('--run')
    p.add_argument('--input',type=Path)
    p.add_argument('--days',type=int)
    p.add_argument('--limit',type=int)
    p.add_argument('--mode',choices=['quick','topic','deep'],default='topic')
    p.add_argument('--rounds',type=int,default=1,choices=range(0,6))
    p.add_argument('--xlsx',action='store_true')
    p.add_argument('--refresh',action='store_true')
    p.add_argument('--text')
    a=p.parse_args()
    if not a.root.is_absolute():p.error('--root must be absolute')
    root=a.root.resolve()
    if a.action=='status' and not (root/'library.sqlite').exists():
        print('No catalog yet:',root)
        return
    lock()
    if a.action in ('review','update','continue'):credential()
    if a.action=='review' and root.is_relative_to(home()) and not home().parent.is_dir():
        raise SystemExit('Shared workspace not ready. Specify an independent absolute --root.')
    if a.action!='review' and not (root/'library.sqlite').exists():raise SystemExit('No catalog at '+str(root))
    root.mkdir(exist_ok=True,parents=True);db=open_db(root)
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
        if (run/'results'/'Literature.xlsx').exists():a.xlsx=True
        if a.scenario:c['scenario']=a.scenario
        rqv.rubric(c)
    print('Library',root,'run',rid)
    cl=Client(root,run,0 if a.refresh or a.action=='update' else 7)
    if new or a.action=='continue':
        if new:collect(cl,c)
        ingest(db,root,run,c)
        if not db.execute('select count(*) from sightings where run=?',(rid,)).fetchone()[0]:
            raise SystemExit('No records this run. See calls.jsonl. Existing library unchanged.')
        expanded={int(q['name'].split('-')[0]) for q in calls(run) if q['name'][0].isdigit() and q['raw'] and '-citing-oa' in q['name']}
        for _ in range(a.rounds):
            pool=select(rank(db,run,c),c)
            ss=seeds([x for x in pool if x['pid'] not in expanded and (a.action!='update' or x['first_run']==rid)],c)
            if not ss:break
            before=db.execute('select count(*) from projects where project=?',(c['project'],)).fetchone()[0]
            expand(cl,c,ss);ingest(db,root,run,c);expanded.update(x['pid'] for x in ss)
            if db.execute('select count(*) from projects where project=?',(c['project'],)).fetchone()[0]==before:break
    if a.action=='notes':
        if not a.input:raise SystemExit('--input required')
        notes(db,c,a.input)
    if a.action in ('publication','assess'):
        if not a.input:raise SystemExit('--input required')
        print('Validated',rqv.ingest_checks(db,root,c,a.input,a.action),a.action,'records')
    if a.action in ('review','download','update','continue'):
        pool=select(rank(db,run,c),c)
        if a.action=='update':pool=[p for p in pool if p['first_run']==rid]
        n=a.limit if a.limit is not None else (0 if a.mode=='quick' else len(pool))
        if n>0:download(db,root,run,pool,n,cl)
    selection=export(db,root,run,c)
    if a.mode=='deep' or a.action=='download' or (run/'results'/'Institutional-access.csv').exists():
        import csv
        from outputs import url
        with (run/'results'/'Institutional-access.csv').open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f)
            writer.writerow(['ID','Year','Title','Journal','DOI','Record','Open link','Status'])
            for p in selection:
                if not p['local']:
                    row=[p['pid'],p['year'],p['title'],p['journal'],p['doi'],url(p),p['open_url'],'check access' if not p['pdf'] else 'check failed download']
                    writer.writerow([("'"+str(x)) if str(x).startswith(('=','+','-','@')) else x for x in row])
    if a.xlsx:workbook(run)
if __name__=='__main__':main()
