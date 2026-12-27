import argparse, datetime, json, re, time
from pathlib import Path
from urllib.parse import quote
import requests
from linux_support import credential, home, lock, check_response, quick_fetch, DATA
from pacing import Pacer

p = argparse.ArgumentParser()
g = p.add_mutually_exclusive_group(required=True)
g.add_argument("--query")
g.add_argument("--work")
g.add_argument("--semantic",help="Natural language, without Boolean operators")
p.add_argument("--rerank",action="store_true")
p.add_argument("--page",type=int,default=1)
p.add_argument("--direction", choices=["citing", "references"])
p.add_argument("--start", type=int)
p.add_argument("--end", type=int)
p.add_argument("--limit", type=int, help="Explicit cap, otherwise one display batch")
p.add_argument("--filter")
p.add_argument("--out", type=Path)
a = p.parse_args()
if a.rerank and not a.query:p.error("--rerank requires --query")
if a.page<1:p.error("Invalid page")
if a.limit is None:a.limit=12
if a.limit < 1 or (a.start and a.end and a.start > a.end):
    p.error("Invalid limit or years")
if a.direction and not a.work:
    p.error("Direction requires --work")
if a.out and not a.out.is_absolute():
    a.out=(home()/a.out).resolve()
    if not a.out.is_relative_to(home()):p.error('Relative outputs must stay inside the library')
if a.out and a.out.exists():
    p.error("Output already exists")
lock()
key=credential()
session=requests.Session()
pacer=Pacer(DATA)
def fetch(path="", **params):
    params["select"] = "id,doi,title,publication_year,authorships,primary_location,open_access,cited_by_count,abstract_inverted_index,referenced_works,type,is_retracted,relevance_score,rerank_score"
    return quick_fetch(path,params,lambda: request(path,params))

def request(path,params):
    for attempt in range(4):
        try:
            url="https://api.openalex.org/works"+path
            block=pacer.acquire(url,params)
            if block:raise SystemExit(str(block))
            r = session.get(url, params=params,
                             headers={"Authorization":"Bearer "+key}, timeout=(7,35),allow_redirects=False)
            block=pacer.observe(url,params,r)
            if block:raise SystemExit(str(block))
            if r.status_code == 200:
                check_response(r)
                return r.json()
            delay = r.headers.get("Retry-After","")
            wait = max(2**attempt, int(delay) if delay.isdigit() else 0)
            if r.status_code not in (429,500,502,503,504) or attempt == 3 or wait > 15:
                raise SystemExit(f"OpenAlex HTTP {r.status_code}")
            time.sleep(wait)
        except (requests.RequestException, ValueError) as e:
            if attempt < 2:time.sleep(2**attempt);continue
            raise SystemExit("OpenAlex request failed: "+type(e).__name__) from None

params, filters, rows = {}, [], []
if a.semantic and (a.start or a.end):
    filters.append(f"publication_year:{a.start or ''}-{a.end or ''}")
elif a.start:
    filters.append(f"from_publication_date:{a.start}-01-01")
if a.end and not a.semantic:
    filters.append(f"to_publication_date:{a.end}-12-31")
if a.filter:
    filters.append(a.filter)
if a.work:
    w = re.sub(r"^https?://(openalex.org|doi.org)/", "", a.work, flags=re.I)
    if not re.fullmatch(r"W[0-9]+|10[.][0-9]+/.+", w, re.I):
        p.error("Expected OpenAlex W identifier or DOI")
    seed = fetch("/"+("https://doi.org/" if w.startswith("10.") else "")+quote(w,safe="/"))
    if a.direction:
        filters.append(("cites:" if a.direction == "citing" else "cited_by:")+seed["id"].split("/")[-1])
    else:
        if filters:
            p.error("Filters require a search or direction")
        rows, count = [seed], 1
elif a.semantic:
    params["search.semantic"]=a.semantic
else:
    params["search"] = a.query
    if a.rerank:params["rerank"]="true"
if filters:
    params["filter"] = ",".join(filters)
pages=[]
if not rows:
    size=min(50 if a.semantic else 100,a.limit)
    n=a.page
    while len(rows)<a.limit:
        page=fetch(**params,page=n,per_page=size)
        m=page["meta"]
        count=m["count"]
        pages.append(dict(page=n,per_page=size,reranked=m.get("reranked")))
        for pos,row in enumerate(page["results"],1):
            row.update(source_rank=(n-1)*size+pos,reranked=m.get("reranked"))
            rows.append(row)
        if not page["results"] or n*size>=count:break
        n+=1
    rows=rows[:a.limit]
for r in rows:
    idx = r.get("abstract_inverted_index") or {}
    r["abstract"] = " ".join(t for _,t in sorted((i,t) for t,positions in idx.items() for i in positions)) or None
    r["journal"] = ((r.get("primary_location") or {}).get("source") or {}).get("display_name")
    r["authors"] = [x["author"]["display_name"] for x in r.get("authorships",[])]
data = dict(retrieved=datetime.datetime.now(datetime.timezone.utc).isoformat(),work=a.work,direction=a.direction,params=params,pages=pages,matched=count,returned=len(rows),results=rows)
if a.out:
    if a.out.is_relative_to(home()) and not home().parent.is_dir():raise SystemExit('Shared workspace not ready.')
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(data,f,ensure_ascii=False)
else:
    for r in rows:
        print(r["id"],r["publication_year"],r["title"],r["doi"],r["journal"],r.get("type"),"RETRACTED" if r.get("is_retracted") else "")
print("Matched:",count,"Returned:",len(rows),"Reranked:",[m["reranked"] for m in pages] if a.rerank else None)
