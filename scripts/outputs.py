import csv,html,re,json,collections
from catalog import js,calls,clean,select,rank,find_versions
from fulltext import evidence
from sources import utc
import rqv
def url(p):
    return 'https://doi.org/'+p['doi'] if p['doi'] else 'https://openalex.org/'+p['oa'] if p['oa'] else 'https://www.semanticscholar.org/paper/'+p['s2']
def bib(s):
    return re.sub(r'[{}\\%&#_$~^]',lambda m:{'\\':r'\textbackslash{}','~':r'\textasciitilde{}','^':r'\textasciicircum{}'}.get(m[0],'\\'+m[0]),clean(str(s)))
def refs(out,pool):
    with (out/'Literature.bib').open('w',encoding='utf8') as b,(out/'Zotero.ris').open('w',encoding='utf8') as r:
        for p in pool:
            typ={'article':('article','JOUR'),'preprint':('misc','UNPB'),'book-chapter':('incollection','CHAP'),'dissertation':('misc','THES'),'conference-paper':('inproceedings','CONF'),'proceedings-article':('inproceedings','CONF'),'review':('article','JOUR')}.get(p['rqv']['kind'],('misc','GEN'))
            info={'title':p['title'],'author':' and '.join(p['authors']),'year':str(p['year']),'journal' if typ[0]=='article' else 'booktitle':p['journal'],'doi':p['doi'],'url':url(p),'abstract':p['abstract']}
            b.write('@'+typ[0]+'{research'+str(p['pid'])+',\n'+',\n'.join('  '+k+' = {'+bib(v)+'}' for k,v in info.items() if v)+'\n}\n\n')
            fields=[('TY',typ[1]),('TI',p['title']),*[('AU',x) for x in p['authors']],('PY',p['year']),('T2',p['journal']),('DO',p['doi']),('UR',url(p)),('AB',p['abstract']),*[('KW',x) for x in p['tags']]]
            r.write(''.join(k+'  - '+clean(str(v))+'\n' for k,v in fields if v)+'ER  - \n\n')
def export(db,root,run,c):
    rules=rqv.rubric(c)
    out=run/'results'
    if (out/'summary.json').exists():
        import shutil,time
        archive=run/'snapshots'/str(time.time_ns())
        shutil.copytree(out,archive,ignore=shutil.ignore_patterns('*.inspect.ndjson'))
        db.execute("create table if not exists score_history as select '' version,* from scores where 0")
        db.execute('insert into score_history select ?,* from scores where run=?',(archive.name,run.name))
        db.commit()
        if (out/'Literature.xlsx').exists():(out/'Literature.xlsx').unlink()
        (out/'summary.json').unlink()
    out.mkdir(exist_ok=True)
    # Only rerank when new version flags were added.
    items=rank(db,run,c)
    before=db.total_changes
    find_versions(db,items)
    if db.total_changes!=before:items=rank(db,run,c)
    pool=select(items,c)
    if not items:raise SystemExit('No usable records. See calls.jsonl')
    refs(out,pool)
    judgments=[n for p in items for n in p['notes'] if n.get('judgment')]
    assessments=[p['rqv']['assessment'] for p in items if p['rqv']['assessment']]
    templates=[rqv.template(p,rules) for p in pool if p['local'] and not p['rqv']['assessment']]
    publication_checks=[p['rqv']['publication_check'] for p in items if p['rqv']['publication_check']]
    unchecked=[rqv.publication_template(p) for p in pool if not p['rqv']['publication_check']]
    for name,data in [('shortlist',pool),('catalog',items),('profile',c),('rubric',rules),
                      ('judgments',judgments),('assessments',assessments),('assessment-template',templates),('publications',publication_checks),
                      ('publication-template',unchecked)]:
        (out/(name+'.json')).write_text(js(data),encoding='utf8')
    log=calls(run)
    def query(sql):return [dict(x) for x in db.execute(sql,(run.name,))]
    stats=query('select name,count(*) retained, count(distinct pid) unique_papers from sightings where run=? group by name')
    hits=query('select count(*) n,count(distinct pid) u from sightings where run=?')[0]
    rel=[dict(r) for r in db.execute('select * from relations where src in (select pid from projects where project=?) and dst in (select pid from projects where project=?)',(c['project'],c['project']))]
    for name,data in [('relations',rel),('new',[p for p in items if p['first_run']==run.name]),('review',[p for p in items if p['flags'] or p['media']]),('access',[dict(pid=p['pid'],title=p['title'],url=url(p),open_url=p['open_url'],candidates=p['pdf']) for p in pool if not p['local']])]:
        (out/(name+'.json')).write_text(js(data),encoding='utf8')
    files=[p for p in items if p['local']]
    (out/'passages.json').write_text(js({p['pid']:evidence(root,p,c) for p in files}),encoding='utf8')
    summ=dict(distinct_citations=len({(r['src'],r['dst']) for r in rel if r['kind']=='cites'}),recommendations=len({(r['src'],r['dst']) for r in rel if r['kind']=='related'}),project=c['project'],run=run.name,time=utc(),records=hits['n'],unique_in_run=hits['u'],repeat_observations=hits['n']-hits['u'],library=len(items),
              new=sum(p['first_run']==run.name for p in items),abstracts=sum(bool(p['abstract']) for p in items),
              shortlisted=len(pool),verified=len(files),flagged_media=sum(bool(p['media']) for p in items),reviewed=sum(bool(p['notes']) for p in items),
              flags=sum(bool(p['flags']) for p in items),relations=len(rel),crossref_checked=sum(bool(p.get('crossref')) for p in items),
              directions={t:sum(t in p.get('tags',[]) for p in pool) for t in dict.fromkeys(tag for p in pool for tag in p.get('tags',[]))},
              years=dict(sorted(collections.Counter(p['year'] for p in pool).items())),venues=dict(collections.Counter(p['journal'] for p in pool).most_common(15)),
              sources=stats,api_status=dict(collections.Counter(q['status'] for q in log)),api_cost_reported=sum(q['cost'] for q in log))
    summ['groups']=summ['directions']
    summ.update(scenario=rules['scenario'],selected_verified=sum(bool(p['local']) for p in pool),
                judgments=len(judgments),selected_assessed=sum(bool(p['rqv']['assessment']) for p in pool),
                selected_peer=dict(collections.Counter(p['rqv']['peer'] for p in pool)),
                selected_grade=dict(collections.Counter(p['rqv']['grade'] for p in pool)),
                excluded_D=sum(p['rqv']['grade']=='D' for p in items))
    (out/'summary.json').write_text(json.dumps(summ,ensure_ascii=False,indent=2),encoding='utf8')
    lines=['# '+c['project'],f"Run {run.name} · {summ['time']}",f"Project {len(items)} works · {summ['new']} first seen · {len(pool)} candidates · {len(files)} local papers",
           f"Reading purpose: {rules['scenario']}. Selected with a verified file: {summ['selected_verified']}. Full appraisals: {summ['selected_assessed']}.",
           'Discovery order comes from source results and fusion. See judgments.json for scoped R/Q/V evidence and assessments.json for complete appraisals.','## Queries']
    lines.extend('- '+q+' / '+s for q,s in c['queries'])
    lines.extend('- Semantic · '+q for q in c.get('semantic',[]) if q)
    lines+=['## Selected papers']
    for p in pool:
        q=p['rqv']
        lines+=['- ['+p['title']+']('+url(p)+') '+str(p['year'])+' · '+str(p['rank'])+' · '+q['peer']+' · '+q['grade']+' · '+q['route']]
        if q['assessment']:lines.append('  '+q['assessment']['finding']+' '+q['assessment']['limitations'])
        if p['notes']:lines.append('  '+p['notes'][-1].get('finding',''))
    (out/'screening.md').write_text('\n\n'.join(lines),encoding='utf8')
    print({k:v for k,v in summ.items() if not isinstance(v,(dict,list))})
    return pool
