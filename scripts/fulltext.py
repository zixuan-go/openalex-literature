from sources import *
from catalog import norm,js,clean
from urllib.parse import urljoin
import ipaddress,socket,subprocess,shutil
def safe(url):
    u=urlparse(url)
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.port not in (None,443):raise ValueError('not public HTTPS')
    for a in socket.getaddrinfo(u.hostname,443):
        if not ipaddress.ip_address(a[4][0]).is_global:raise ValueError('non-public host')
def fetch(url):
    waits=0
    for _ in range(12):
        safe(url)
        h=header(url) if urlparse(url).hostname=='content.openalex.org' else {}
        with requests.get(url,headers=h,timeout=(8,30),allow_redirects=False,stream=True) as r:
            if r.is_redirect:
                url=urljoin(url,r.headers['Location']);continue
            if r.status_code==429 and urlparse(url).hostname=='content.openalex.org' and waits<5:
                delay=r.headers.get('Retry-After','60')
                if delay.isdigit() and int(delay)<=310:
                    waits+=1
                    r.close()
                    time.sleep(int(delay)+2)
                    continue
            if r.status_code!=200:return None,str(r.status_code)
            chunks=bytearray()
            for part in r.iter_content(65536):
                chunks.extend(part)
                if len(chunks)>180*1024*1024:return None,'over-180MB'
                if not chunks[:1024].lstrip().startswith(b'%PDF-'):return None,'not-pdf'
            if b'%%EOF' not in chunks[-4096:]:return None,'incomplete'
            return bytes(chunks),'ok'
    return None,'redirect-limit'
def verify(path,p):
    if not shutil.which('pdftotext'):return 'no-pdftotext',''
    proc=subprocess.run(['pdftotext','-enc','UTF-8',str(path),'-'],capture_output=True,timeout=45)
    txt=proc.stdout.decode('utf8','replace');head=txt[:5500]
    if proc.returncode or len(clean(txt))<500:return 'unreadable',''
    flat=lambda s:''.join(norm(s).split())
    words=set(x for x in norm(p['title']).split() if len(x)>3)
    matched=flat(p['title']) in flat(head) or (len(words)>=6 and len(words&set(norm(head).split()))>=.9*len(words))
    identified=p['doi'] and p['doi'] in ''.join(head.casefold().split())
    if not (matched or identified):return 'identity-review',''
    if re.search('thank you for (your )?attention',txt[-3000:],re.I) or (len(clean(txt))/max(1,txt.count(chr(12)))<1250 and len(re.findall(r'(?m)^\s*\d{1,3}\s*/\s*\d{1,3}\s*$',txt))>=5):return 'slides-review',txt
    return 'verified',txt
def download(db,root,run,pool,limit,client,attempt_cap=None):
    made=0;n=0;log=run/'downloads.jsonl'
    for p in pool:
        if made>=limit or n>=(attempt_cap or 3*limit):break
        if p.get('media') or any((root/x).exists() for x in p['local']):continue
        urls=p['pdf'].copy()
        if p['doi'] and os.getenv('UNPAYWALL_EMAIL') and not urls:
            u=client.get(str(p['pid'])+'-unpaywall','https://api.unpaywall.org/v2/'+quote(p['doi'],safe='/'),{'email':os.environ['UNPAYWALL_EMAIL']})
            if u:urls=[z['url_for_pdf'] for z in u.get('oa_locations',[]) if z.get('url_for_pdf')]
        if not urls:continue
        n+=1
        for url in urls:
            status='failed';tmp=None
            try:
                for attempt in range(2):
                    try:data,status=fetch(url);break
                    except requests.RequestException:
                        if attempt:raise
                        time.sleep(1)
                if data:
                    sha=hashlib.sha256(data).hexdigest()
                    folder=root/'pdf'/sha[:2];folder.mkdir(exist_ok=True,parents=True)
                    tmp=folder/(sha+'.part');tmp.write_bytes(data)
                    status,txt=verify(tmp,p)
                    collision=db.execute("select pid from files where sha=? and pid!=?",(sha,p['pid'])).fetchone()
                    if collision:status='duplicate-content-review'
                    if status in ('verified','slides-review'):
                        dest=tmp.with_suffix('.pdf')
                        if not dest.exists():tmp.replace(dest)
                        dest.with_suffix('.txt').write_text(txt,encoding='utf8')
                        db.execute('insert or replace into files values(?,?,?,?,?,?)',(p['pid'],sha,str(dest.relative_to(root)),url.split('?')[0],status,utc()))
                        db.commit();made+=int(status=='verified')
            except (OSError,requests.RequestException,ValueError,subprocess.TimeoutExpired) as e:status=type(e).__name__
            finally:
                if tmp and tmp.exists():tmp.unlink()
            with log.open('a',encoding='utf8') as out:out.write(js(dict(pid=p['pid'],time=utc(),host=urlparse(url).hostname,status=status))+'\n')
            print('PDF',p['pid'],urlparse(url).hostname,status,flush=True)
            if status in ('verified','slides-review'):break
    return made
def evidence(root,p,c):
    if not p['local']:return []
    path=(root/p['local'][0]).with_suffix('.txt')
    if not path.exists():return []
    found=[]
    for page,t in enumerate(path.read_text(encoding='utf8').split('\f'),1):
        if re.search(r'(?im)^\s*(references|bibliography)\s*$',t) and page>2:break
        for s in re.split(r'(?<=[.!?])\s+',clean(t)):
            if 75<=len(s)<=520:
                groups=[k for k,v in c['groups'].items() if any(' '+x.lower() in norm(s) for x in v)]
                if len(groups)>=2:found.append((len(groups),page,s,groups))
    return sorted(found,key=lambda r:-r[0])[:8]
