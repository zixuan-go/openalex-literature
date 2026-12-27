from linux_support import credential, check_response
"""Network adapters. Only public search terms and record IDs leave this process."""
import os,json,gzip,hashlib,time,datetime as dt,requests,re
from urllib.parse import quote,urlparse
from pathlib import Path
from functools import lru_cache
OA='https://api.openalex.org/works'
S2='https://api.semanticscholar.org/'
FIELDS='id,doi,title,authorships,abstract_inverted_index,publication_date,primary_location,open_access,locations,referenced_works,cited_by_count,content_urls,has_content,is_retracted,updated_date,type'
SF='title,year,externalIds,authors,venue,abstract,openAccessPdf,citationCount,influentialCitationCount,publicationDate'
def utc(): return dt.datetime.now(dt.timezone.utc).isoformat()
def key(s):return hashlib.sha256(s.encode()).hexdigest()
def read(f):
    with gzip.open(f,'rt',encoding='utf8') as src:return json.load(src)
def config(f):
    c=json.loads(Path(f).read_text(encoding='utf-8-sig'))
    if not re.fullmatch('[a-zA-Z0-9_-]+',c['project']):raise ValueError('use a short project identifier')
    assert len(c['groups'])==len(c['weights']) and sum(c['weights'])==100
    assert all(len(q)==2 and not isinstance(q,str) for q in c['queries'])
    return c
def header(url):
    h={'User-Agent':'AcademicResearch/2.0'}
    host=urlparse(url).hostname
    if host in ('api.openalex.org','content.openalex.org'):
        h['Authorization']='Bearer '+credential()
    if host=='api.semanticscholar.org' and os.getenv('SEMANTIC_SCHOLAR_API_KEY'):
        h['x-api-key']=os.environ['SEMANTIC_SCHOLAR_API_KEY'].strip()
    return h
class Client:
    def __init__(self,root,run,ttl=7):
        self.path=root/'raw'; self.path.mkdir(parents=True,exist_ok=True)
        self.run=run; self.ttl=ttl;self.last=0;self.cool=0
    def get(self,name,url,params=None):
        params=params or {}
        ident=key(json.dumps([url,{k:v for k,v in params.items() if k!='email'}],sort_keys=True))
        bucket=self.path/ident[:2];bucket.mkdir(exist_ok=True)
        hits=sorted(bucket.glob(ident+'*.gz'))
        status='failed';data=None;file=None;cost=0
        if hits and time.time()-hits[-1].stat().st_mtime<self.ttl*86400:
            file=hits[-1];data=read(file);status='cached'
        else:
            for i in range(3):
                if url.startswith(S2):
                    if self.cool>time.time():
                        if 0<self.cool-time.time()<=61 and '/recommendations/' in url:time.sleep(max(0,self.cool-time.time()))
                        else:status='cooldown';break
                    time.sleep(max(0,1.15+self.last-time.monotonic()));self.last=time.monotonic()
                try:
                    r=requests.get(url,params=params,headers=header(url),timeout=(7,28),allow_redirects=False)
                    status=str(r.status_code)
                    cost+=float(r.headers.get('X-RateLimit-Cost-USD','0'))
                    if r.ok and not r.is_redirect:
                        check_response(r)
                        data=r.json()
                        file=bucket/(ident+'-'+str(time.time_ns())+'.json.gz')
                        tmp=file.with_suffix('.part')
                        with gzip.open(tmp,'wt',encoding='utf8') as fh:json.dump(data,fh,ensure_ascii=False)
                        tmp.replace(file);break
                    if r.status_code not in [429,500,502,503,504]:break
                    if r.status_code==429:
                        if 'daily_budget' in r.text:break
                        delay=r.headers.get('Retry-After','')
                        delay=int(delay) if delay.isdecimal() else 5
                        if url.startswith(S2) and (delay>15 or i>=1):
                            self.cool=time.time()+max(60,delay);break
                        if delay>15:break
                        time.sleep(delay)
                except (requests.RequestException,ValueError) as e:status=type(e).__name__
                if i<2:time.sleep(1.5**i)
        rec=dict(time=utc(),name=name,status=status,cost=cost,raw=str(file.relative_to(self.path.parent)) if file else None,
                 path=urlparse(url).path,params={k:v for k,v in params.items() if k!='email'})
        if data is not None:
            rec['matched']=data.get('meta',{}).get('count',data.get('total'))
            rec['returned']=len(data.get('results',data.get('data',data.get('recommendedPapers',[1]))))
        with (self.run/'calls.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps(rec,ensure_ascii=False)+'\n')
        print(name,status,rec.get('matched'),rec.get('returned'),flush=True)
        return data
def collect(client,c,only='all'):
    common=f"from_publication_date:{c['start']}-01-01,to_publication_date:{c['end']}-12-31,is_retracted:false"
    if c.get('start_after'):
        common=common.replace(str(c['start'])+'-01-01',max(str(c['start'])+'-01-01',c['start_after']))
    for i,(q,s) in enumerate(c['queries'],1):
        label=f'Q{i:02}'
        if only!='s2' and q:
            cur='*';seen=set();n=0
            while cur and n<c['limit'] and cur not in seen:
                seen.add(cur)
                d=client.get(label+'-oa',OA,dict(search=q,filter=common+(','+c['filter'] if c.get('filter') else ''),select=FIELDS,per_page=min(100,c['limit']),cursor=cur))
                if not d:break
                n+=len(d['results']);cur=d['meta'].get('next_cursor')
                if not d['results'] or n>=d['meta']['count']:break
        if only!='oa' and s and c['s2_limit']:
            off=0
            while off<c['s2_limit']:
                d=client.get(label+'-s2',S2+'graph/v1/paper/search',dict(query=s,year=f"{c['start']}-{c['end']}",fields=SF,limit=min(100,c['s2_limit']-off),offset=off))
                if not d or (d.get('next') or 0)<=off:break
                off=d['next']
def expand(client,c,seeds):
    if seeds and 0<client.cool-time.time()<=61:time.sleep(max(0,client.cool-time.time()))
    # Prioritize recommendations before the more heavily throttled graph edges.
    for seed in seeds:
        i=seed['pid'];s=seed.get('s2');doi=seed.get('doi')
        if not (s or doi):continue
        z=client.get(f'{i}-seed-s2',S2+'graph/v1/paper/'+(s or 'DOI:'+quote(doi,safe='/')),dict(fields=SF))
        if z and z.get("paperId"):
            sid=z['paperId'];seed['s2']=sid
            client.get(f'{i}-similar-s2',S2+'recommendations/v1/papers/forpaper/'+sid,dict(limit=min(25,c['edges']),fields=SF))
    for seed in seeds:
        i=seed['pid'];w=seed.get('oa');doi=seed.get('doi');s=seed.get('s2')
        n=c['edges']
        if w:
            for mode,f in [('citing','cites:'),('refs','cited_by:')]:
                client.get(f'{i}-{mode}-oa',OA,dict(filter=f+w+f",from_publication_date:{c['start']}-01-01,to_publication_date:{c['end']}-12-31,is_retracted:false",per_page=min(100,n),select=FIELDS))
        if s:
            for mode,way in [('citing','citations'),('refs','references')]:
                client.get(f'{i}-{mode}-s2',S2+'graph/v1/paper/'+s+'/'+way,dict(limit=min(100,n),fields=SF+',isInfluential'))
        if doi:client.get(f'{i}-crossref','https://api.crossref.org/works/'+quote(doi,safe='/'))
if __name__=='__main__':
    import sys
    root=Path(sys.argv[1]);c=config(sys.argv[2]);run=root/'runs'/sys.argv[3]
    run.mkdir(parents=True,exist_ok=True)
    collect(Client(root,run),c)
