"""Network adapters. Only public search terms and record IDs leave this process."""
from linux_support import credential, check_response, DATA
from pacing import Pacer
import os,json,gzip,hashlib,time,datetime as dt,requests,re,threading,random,concurrent.futures
from urllib.parse import quote,urlparse
from pathlib import Path
OA='https://api.openalex.org/works'
S2='https://api.semanticscholar.org/'
_s2key=os.environ.pop('SEMANTIC_SCHOLAR_API_KEY','').strip()
FIELDS='id,doi,title,authorships,abstract_inverted_index,publication_date,primary_location,open_access,locations,referenced_works,cited_by_count,content_urls,has_content,is_retracted,updated_date,type,relevance_score,rerank_score'
SF='title,year,externalIds,authors,venue,abstract,openAccessPdf,citationCount,influentialCitationCount,publicationDate'
def utc(): return dt.datetime.now(dt.timezone.utc).isoformat()
def key(s):return hashlib.sha256(s.encode()).hexdigest()
def read(f):
    with gzip.open(f,'rt',encoding='utf8') as src:return json.load(src)
def config(f):
    c=json.loads(Path(f).read_text(encoding='utf-8-sig'))
    if not re.fullmatch('[a-zA-Z0-9_-]+',c['project']):raise ValueError('use a short project identifier')
    pairs=c["queries"]
    if not pairs or not all(isinstance(q,list) and len(q)==2 and all(isinstance(x,str) for x in q) for q in pairs):
        raise ValueError("queries must contain [OpenAlex, Semantic Scholar] pairs")
    for field in ("directions","semantic","s2_bulk"):
        if field in c and (len(c[field])!=len(pairs) or not all(isinstance(x,str) for x in c[field])):
            raise ValueError(field+" must align with queries")
    if not 0<c["start"]<=c["end"] or c.get("fusion","auto") not in ("auto","rrf","native"):
        raise ValueError("Invalid years or fusion mode")
    if "directions" in c and not all(x.strip() for x in c["directions"]):raise ValueError("Empty direction")
    if c.get("filter") and any(c.get("semantic",[])) and "semantic_filter" not in c:
        raise ValueError("Specify semantic_filter explicitly. Semantic search supports fewer filters.")
    if not any(streams(c)):raise ValueError("No enabled search stream")
    return c
def header(url):
    h={'User-Agent':'AcademicResearch/2.0'}
    host=urlparse(url).hostname
    if host in ('api.openalex.org','content.openalex.org'):
        h['Authorization']='Bearer '+credential()
    if host=='api.semanticscholar.org' and _s2key:h['x-api-key']=_s2key
    return h
class Client:
    """Independent queues for local cache, OpenAlex, Semantic Scholar and ancillary requests."""
    def __init__(self,root,run,ttl=7,workers=4,on_page=None):
        self.path=root/'raw';self.path.mkdir(parents=True,exist_ok=True)
        self.run=run;self.ttl=ttl;self.on_page=on_page
        self._local=threading.local()
        self.pacer=Pacer(DATA)
        self.pools={k:concurrent.futures.ThreadPoolExecutor(max_workers=v) for k,v in
                    [('cache',2),('oa',max(1,min(4,workers))),('semantic',3),('s2',1),('other',1)]}
    def _session(self):
        if not hasattr(self._local,'session'):self._local.session=requests.Session()
        return self._local.session
    def _submit(self,url,params):
        ident=key(json.dumps([url,{k:v for k,v in params.items() if k!='email'}],sort_keys=True))
        bucket=self.path/ident[:2];bucket.mkdir(exist_ok=True)
        hit=max(bucket.glob(ident+'*.json.gz'),default=None)
        if hit and 0<=time.time()-hit.stat().st_mtime<self.ttl*86400:
            return self.pools['cache'].submit(self._request,url,params,bucket/ident,hit)
        lane='s2' if url.startswith(S2) else 'semantic' if 'search.semantic' in params else 'oa' if url.startswith(OA) else 'other'
        return self.pools[lane].submit(self._request,url,params,bucket/ident,None)
    def _request(self,url,params,base,hit):
        cache_start=time.perf_counter()
        cache_write=network=waited=cost=0.0
        attempts=0;status='failed';data=file=None;feedback={}
        if hit:
            try:
                data=read(hit)
                if isinstance(data,dict) and data.get('meta',{}).get('timed_out'):data=None
                else:file=hit;status='cached'
            except (OSError,EOFError,json.JSONDecodeError):pass
        cache_read=time.perf_counter()-cache_start
        if data is None:
            for attempt in range(3):
                before=time.perf_counter()
                feedback=self.pacer.acquire(url,params) or {}
                waited+=time.perf_counter()-before
                if feedback:break
                attempts+=1
                start=time.perf_counter()
                try:
                    try:
                        session=self._session()
                        options=dict(headers=header(url),timeout=(7,28),allow_redirects=False)
                        if 'ids' in params:
                            r=session.post(url,params={'fields':SF},json={'ids':params['ids']},**options)
                        else:r=session.get(url,params=params,**options)
                    finally:network+=time.perf_counter()-start
                    status=str(r.status_code)
                    feedback=self.pacer.observe(url,params,r) or {}
                    cost+=float(r.headers.get('X-RateLimit-Cost-USD','0'))
                    if r.ok and not r.is_redirect:
                        check_response(r);data=r.json()
                        if not isinstance(data,list if 'ids' in params else dict):raise ValueError("Invalid response")
                        if url==OA and not isinstance(data.get('results'),list):raise ValueError("Expected OpenAlex results")
                        if url.startswith(S2) and isinstance(data,dict) and not any(k in data for k in ('paperId','data','recommendedPapers')):
                            raise ValueError("Expected Semantic Scholar records")
                        file=base.with_name(base.name+'-'+str(time.time_ns())+'.json.gz')
                        tmp=file.with_suffix('.part');t=time.perf_counter()
                        with gzip.open(tmp,'wb',compresslevel=1) as fh:fh.write(r.content)
                        tmp.replace(file);cache_write=time.perf_counter()-t;break
                    if feedback or r.status_code not in (500,502,503,504):break
                except (requests.RequestException,ValueError) as e:
                    data=None;status=type(e).__name__
                if attempt<2:
                    delay=2**attempt+random.uniform(0,.5);time.sleep(delay);waited+=delay
        rec=dict(time=utc(),status=status,cost=cost,raw=str(file.relative_to(self.path.parent)) if file else None,
                 path=urlparse(url).path,params={k:v for k,v in params.items() if k not in ('email','api_key','api-key','token')})
        rec.update(feedback)
        if isinstance(data,list):data={'data':data}
        if 'token' in params:rec['continuation_token_hash']=hashlib.sha256(str(params['token']).encode()).hexdigest()[:16]
        rec.update(request_count=attempts,network_seconds=round(network,4),rate_wait_seconds=round(waited,4),
                   cache_read_seconds=round(cache_read,4),cache_write_seconds=round(cache_write,4),
                   cache_hit=status=='cached')
        if data is not None:
            meta=data.get('meta',{})
            nxt=data.get('token')
            rec.update(timed_out=bool(meta.get("timed_out")),reranked=meta.get('reranked'),next_cursor=meta.get('next_cursor'),next_offset=data.get('next'),
                       next_token="present" if nxt else None)
            rec['matched']=meta.get('count',data.get('total'))
            rec['returned']=len(data.get('results',data.get('data',data.get('recommendedPapers',[1]))))
        return data,rec

    def get(self,name,url,params=None,**context):
        return self.get_many([(name,url,params,context)])[0]

    def get_many(self,requests_):
        """Persist completed pages immediately. Return values in caller order."""
        if not requests_:return []
        groups={}
        for i,(name,url,params,context) in enumerate(requests_):
            sig=(url,json.dumps(params or {},sort_keys=True))
            groups.setdefault(sig,[]).append(i)
        jobs={self._submit(requests_[ids[0]][1],requests_[ids[0]][2] or {}):ids for ids in groups.values()}
        out=[None]*len(requests_)
        with (self.run/'calls.jsonl').open('a',encoding='utf8') as log:
            for job in concurrent.futures.as_completed(jobs):
                data,info=job.result()
                for j,i in enumerate(jobs[job]):
                    name,_,_,ctx=requests_[i]
                    rec=dict(info,name=name,**ctx)
                    if j:
                        rec.update(status='shared' if data is not None else rec['status'],cost=0.0,
                                   request_count=0,network_seconds=0.0,rate_wait_seconds=0.0,
                                   cache_read_seconds=0.0,cache_write_seconds=0.0,shared_response=True)
                    log.write(json.dumps(rec,ensure_ascii=False)+'\n');log.flush()
                    if self.on_page and rec['raw']:self.on_page(rec,data)
                    print(name,rec['status'],rec.get('matched'),rec.get('returned'),flush=True)
                    out[i]=data
        return out

def streams(c):
    after=max(c.get("start_after",""),f"{c['start']}-01-01")
    dates=f"from_publication_date:{after},to_publication_date:{c['end']}-12-31,is_retracted:false"
    year=f"publication_year:{after[:4]}-{c['end']},is_retracted:false"
    for i,(query,s2) in enumerate(c["queries"]):
        label=f"Q{i+1:02}"
        direction=c["directions"][i] if "directions" in c else label
        semantic=c["semantic"][i] if c.get("semantic") else ""
        if query:
            params=dict(search=query,filter=dates,select=FIELDS)
            if c.get("filter"):params["filter"]+=","+c["filter"]
            if c.get("rerank",True):params["rerank"]="true"
            yield label+"-oa",direction,OA,params
        if semantic:
            params={"search.semantic":semantic,"filter":year,"select":FIELDS}
            if c.get("semantic_filter"):params["filter"]+=","+c["semantic_filter"]
            yield label+"-semantic-oa",direction,OA,params
        if c.get("s2_limit",1):
            options=dict(year=f"{after[:4]}-{c['end']}",fields=SF)
            if s2:
                yield label+"-s2",direction,S2+"graph/v1/paper/search",dict(query=s2.replace("-"," "),**options)
            if c.get("s2_bulk") and c["s2_bulk"][i]:
                yield label+"-bulk-s2",direction,S2+"graph/v1/paper/search/bulk",dict(query=c["s2_bulk"][i],**options)

def collect(client,c,only="all",names=None):
    """Advance requested streams by one transport page. Never infer saturation here."""
    log=client.run/"calls.jsonl"
    history=[json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    channels=list(streams(c))
    pending=[]
    # Graph edges can be paged individually using the logged seed and filters.
    if names:
        for name in dict.fromkeys(names):
            if not re.fullmatch(r"\d+-(?:(?:citing|refs)-(?:oa|s2)|similar-s2)",name):continue
            first=next((x for x in history if x["name"]==name),None)
            if first:
                url=OA if name.endswith("-oa") else S2+first["path"].lstrip("/")
                channels.append((name,"citations",url,first["params"].copy()))
    if names and set(names)-{v[0] for v in channels}:raise ValueError("Unknown query stream")
    for name,direction,url,params in channels:
        if names and name not in names:continue
        if only!="all" and not name.endswith("-"+only):continue
        semantic="search.semantic" in params
        s2=url.startswith(S2)
        bulk=url.endswith("/bulk")
        prior=[x for x in history if x["name"]==name and x["raw"] and not x.get("timed_out")]
        start=sum(x["returned"] for x in prior)
        prev=prior[-1] if prior else {}
        if prior:
            if not prev["returned"] or (not s2 and prev.get("matched") is not None and start>=prev["matched"]):continue
            if "next_cursor" not in prev:
                data=read(client.path.parent/prev["raw"])
                prev.update(next_cursor=data.get("meta",{}).get("next_cursor"),next_offset=data.get("next"))
            # Keep the original query, ordering and page size across legacy continuations.
            params=prev["params"].copy()
        if name.endswith("-similar-s2"):
            if not prior:pending.append((name,url,params,dict(direction=direction,start=0)))
            continue
        if bulk:
            if prior:
                data=read(client.path.parent/prev["raw"])
                token=data.get("token")
                token_hash=hashlib.sha256(str(token).encode()).hexdigest()[:16] if token else None
                if not token or any(q.get("continuation_token_hash")==token_hash for q in prior):continue
                params["token"]=token
        elif s2:
            off=prev.get("next_offset",0)
            if off is None or (prior and off<=params.get("offset",0)):continue
            params.setdefault("limit",min(100,c.get("s2_limit",100)))
            params["offset"]=off
        else:
            size=min(50 if semantic else 100,c.get("limit",100))
            if size<=0:raise ValueError("limit must be a positive transport page size")
            params.setdefault("per_page",size)
            if semantic:
                params["page"]=prev.get("params",{}).get("page",0)+1
            else:
                cursor=prev.get("next_cursor","*")
                if not cursor or any(x["params"].get("cursor")==cursor for x in prior):continue
                params["cursor"]=cursor
        pending.append((name,url,params,dict(direction=direction,start=start)))
    client.get_many(pending)

def expand(client,c,seeds):
    if not seeds:return
    lookup=[p for p in seeds if not p.get('s2') and p.get('doi') and c.get('s2_limit',1)]
    # Resolve several missing Semantic Scholar IDs in one native batch per chunk.
    # Overlap DOI resolution with OpenAlex edges and already-resolved recommendations.
    requests_=[]
    for off in range(0,len(lookup),500):
        group=lookup[off:off+500]
        ids=['DOI:'+p['doi'] for p in group]
        url=S2+'graph/v1/paper/'+(quote(ids[0],safe=':/') if len(ids)==1 else 'batch')
        params=dict(fields=SF)
        if len(ids)>1:params['ids']=ids
        requests_.append((f"{group[0]['pid']}-seed-s2",url,params,dict(seed_pids=[p['pid'] for p in group])))
    done={q['name'] for q in map(json.loads,(client.run/'calls.jsonl').read_text().splitlines()) if q['raw']}
    for seed in seeds:
        if seed.get('s2') and c.get('s2_limit',1):
            sid=seed['s2']
            requests_.append((f"{seed['pid']}-similar-s2",S2+'recommendations/v1/papers/forpaper/'+sid,
                            dict(limit=min(25,c.get('edges',100)),fields=SF),{}))
    for seed in seeds:
        i=seed['pid'];w=seed.get('oa');doi=seed.get('doi');sid=seed.get('s2')
        n=min(100,c.get('edges',100))
        if w:
            for mode,prefix in [('citing','cites:'),('refs','cited_by:')]:
                requests_.append((f'{i}-{mode}-oa',OA,dict(filter=prefix+w+f",from_publication_date:{c['start']}-01-01,to_publication_date:{c['end']}-12-31,is_retracted:false",per_page=n,cursor='*',select=FIELDS),{}))
        if sid and c.get('s2_limit',1):
            for mode,way in [('citing','citations'),('refs','references')]:
                requests_.append((f'{i}-{mode}-s2',S2+'graph/v1/paper/'+sid+'/'+way,dict(limit=n,fields=SF+',isInfluential'),{}))
        if doi and c.get('crossref',True):
            requests_.append((f'{i}-crossref','https://api.crossref.org/works/'+quote(doi,safe='/'),{},{}))
    pending=[q for q in requests_ if q[0] not in done or '-seed-' in q[0]]
    resolved=[]
    for (name,_,_,ctx),data in zip(pending,client.get_many(pending)):
        if not data or not name.endswith('-seed-s2'):continue
        for pid,obj in zip(ctx['seed_pids'],data.get('data',[data])):
            if obj and obj.get('paperId'):resolved.append(dict(pid=pid,s2=obj['paperId']))
    if resolved:expand(client,c,resolved)

if __name__=='__main__':
    import sys
    root=Path(sys.argv[1]);c=config(sys.argv[2]);run=root/'runs'/sys.argv[3]
    run.mkdir(parents=True,exist_ok=True)
    collect(Client(root,run),c)
