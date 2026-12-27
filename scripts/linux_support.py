"""Shared Linux settings, private token storage and single-user process locks."""
from pathlib import Path
import os,stat,json,hashlib,tempfile,time,sys
DATA=Path.home()/'.local/share/openalex-literature'
KEY=Path.home()/'.config/openalex/credentials.env'
PAPERS=DATA/'papers'
# Keep a process-supplied token away from child processes (PDF reader).
_env=os.environ.pop('OPENALEX_API_KEY','').strip()
_locks=[]
def home():
    path=Path(os.getenv('LITERATURE_HOME') or PAPERS).expanduser()
    if not path.is_absolute():raise SystemExit('LITERATURE_HOME must be absolute')
    return path.resolve()

def lock(root=None,network=True):
    """Protect local writes per library and coordinate provider limits across processes."""
    import fcntl
    if network:DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
    names=([DATA/'session.lock'] if network else [])+([root/'.catalog.lock'] if root else [])
    for path in names:
        handle=open(path,'a')
        fcntl.flock(handle,fcntl.LOCK_EX)
        _locks.append(handle)

def verify_mode(path,mode):
    st=path.lstat()
    if not ((stat.S_ISDIR(st.st_mode) if mode==0o700 else stat.S_ISREG(st.st_mode)) and
            st.st_uid==os.getuid() and stat.S_IMODE(st.st_mode)==mode):
        raise SystemExit('Check private OpenAlex configuration owner and permissions')

def valid(token):
    if not token or not token.isascii() or any(ord(c)<33 or ord(c)>126 for c in token):
        raise SystemExit('Invalid or missing OpenAlex credential')
    return token

def credential():
    if _env:return valid(_env)
    if not KEY.exists():raise SystemExit('Run ~/.local/share/openalex-literature/setup-key.sh in a private terminal')
    verify_mode(KEY.parent,0o700)
    verify_mode(KEY,0o600)
    values=[line.partition('=')[2].strip() for line in KEY.read_text(encoding='utf8').splitlines() if line.startswith('OPENALEX_API_KEY=')]
    if len(values)!=1:raise SystemExit('Invalid OpenAlex credential file')
    return valid(values[0])

def check_response(r):
    if r.url.split('/')[2]=='api.openalex.org' and credential().encode() in r.content:
        raise SystemExit('Unexpected credential in server response. Nothing cached.')

def quick_fetch(path,params,request):
    name=hashlib.sha256(json.dumps([path,params],sort_keys=True).encode()).hexdigest()
    folder=DATA/'quick-cache'
    folder.mkdir(mode=0o700,exist_ok=True)
    f=folder/(name+'.json')
    if f.exists() and 0<=time.time()-f.stat().st_mtime<300:
        print('Reused recent OpenAlex result (<5 min)',file=sys.stderr)
        return json.loads(f.read_text(encoding='utf8'))
    data=request()
    tmp=f.with_suffix('.part')
    tmp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
    tmp.replace(f)
    for old in folder.glob('*.json'):
        if time.time()-old.stat().st_mtime>86400:old.unlink(missing_ok=True)
    return data

def test_key(token):
    import requests
    try:
        r=requests.get('https://api.openalex.org/rate-limit',headers={'Authorization':'Bearer '+valid(token)},timeout=(6,15),allow_redirects=False)
        if r.status_code!=200 or not isinstance(r.json(),dict):
            raise SystemExit('OpenAlex did not confirm the key (HTTP %d). Existing settings unchanged.'%r.status_code)
        j=r.json()
        if j.get('error') or j.get('api_key') is False or not ('rate_limit' in j or 'per_second_limits' in j or 'daily_budget_usd' in j):
            raise SystemExit('Unrecognized response. Existing settings unchanged.')
    except (ValueError,requests.RequestException):
        raise SystemExit('OpenAlex test failed. Existing settings unchanged.') from None

def setup():
    import getpass,warnings
    os.umask(0o077)
    warnings.simplefilter('error',getpass.GetPassWarning)
    if sys.argv[1:]==['--test']:
        test_key(credential())
        print('OpenAlex check OK')
        return
    if sys.argv[1:]:raise SystemExit('No key arguments accepted. Optional flag: --test')
    if not sys.stdin.isatty():raise SystemExit('Interactive terminal required')
    token=valid(getpass.getpass('OpenAlex API key (hidden): ').strip())
    test_key(token)
    KEY.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    verify_mode(KEY.parent,0o700)
    if KEY.exists() or KEY.is_symlink():
        verify_mode(KEY,0o600)
        extra=[s for s in KEY.read_text(encoding='utf8').splitlines() if not s.startswith('OPENALEX_API_KEY=')]
    else:extra=[]
    fd,tmp=tempfile.mkstemp(dir=KEY.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf8') as out:
            out.write('\n'.join(extra+['OPENALEX_API_KEY='+token])+'\n')
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp,KEY)
    finally:Path(tmp).unlink(missing_ok=True)
    print('OpenAlex test OK. Saved with mode 600.'+(' Process environment overrides this file.' if _env else ''))

if __name__=='__main__':setup()
