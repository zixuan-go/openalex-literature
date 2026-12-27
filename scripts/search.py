import argparse, datetime, json, os, re, time
from pathlib import Path
from urllib.parse import quote
import requests
from linux_support import credential, home, lock, check_response, quick_fetch

p = argparse.ArgumentParser()
g = p.add_mutually_exclusive_group(required=True)
g.add_argument("--query")
g.add_argument("--work")
p.add_argument("--direction", choices=["citing", "references"])
p.add_argument("--start", type=int)
p.add_argument("--end", type=int)
p.add_argument("--limit", type=int, default=20)
p.add_argument("--filter")
p.add_argument("--out", type=Path)
a = p.parse_args()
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
def fetch(path="", **params):
    params["select"] = "id,doi,title,publication_year,authorships,primary_location,open_access,cited_by_count,abstract_inverted_index,referenced_works,type,is_retracted"
    return quick_fetch(path,params,lambda: request(path,params))

def request(path,params):
    for attempt in range(4):
        try:
            r = requests.get("https://api.openalex.org/works"+path, params=params,
                             headers={"Authorization":"Bearer "+key}, timeout=35,allow_redirects=False)
            if r.status_code == 200:
                check_response(r)
                return r.json()
            if r.status_code==429 and 'daily_budget' in r.text:
                raise SystemExit('OpenAlex daily budget exhausted')
            delay = r.headers.get("Retry-After","")
            wait = max(2**attempt, int(delay) if delay.isdigit() else 0)
            if r.status_code not in (429,500,502,503,504) or attempt == 3 or wait > 60:
                raise SystemExit(f"OpenAlex HTTP {r.status_code}")
            time.sleep(wait)
        except (requests.RequestException, ValueError) as e:
            raise SystemExit("OpenAlex request failed: "+type(e).__name__) from None

params, filters, rows = {}, [], []
if a.start:
    filters.append(f"from_publication_date:{a.start}-01-01")
if a.end:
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
else:
    params["search"] = a.query
if filters:
    params["filter"] = ",".join(filters)
if not rows:
    cursor, seen = "*", set()
    while cursor and cursor not in seen and len(rows) < a.limit:
        seen.add(cursor)
        page = fetch(**params, cursor=cursor, per_page=min(100,a.limit))
        count = page["meta"]["count"]
        rows.extend(page["results"])
        cursor = page["meta"].get("next_cursor")
        if not page["results"] or len(rows) >= count:
            break
    rows = rows[:a.limit]
for r in rows:
    idx = r.get("abstract_inverted_index") or {}
    r["abstract"] = " ".join(t for _,t in sorted((i,t) for t,positions in idx.items() for i in positions)) or None
    r["journal"] = ((r.get("primary_location") or {}).get("source") or {}).get("display_name")
    r["authors"] = [x["author"]["display_name"] for x in r.get("authorships",[])]
data = dict(retrieved=datetime.datetime.now(datetime.timezone.utc).isoformat(),work=a.work,direction=a.direction,params=params,matched=count,returned=len(rows),results=rows)
if a.out:
    if a.out.is_relative_to(home()) and not home().parent.is_dir():raise SystemExit('Shared workspace not ready.')
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(data,f,ensure_ascii=False)
else:
    for r in rows:
        print(r["id"],r["publication_year"],r["title"],r["doi"],r["journal"],r.get("type"),"RETRACTED" if r.get("is_retracted") else "")
print("Matched:",count,"Returned:",len(rows))
