"""Pinned RSA signed GitHub release manifests; stdlib only (Windows and WSL)."""
import base64, hashlib, json, os, re, shutil, stat, tempfile, time, urllib.request, urllib.parse, zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent
TRUST=json.loads((ROOT/'trust.json').read_text(encoding='utf-8-sig'))
REPO=TRUST['repo']
BASE='https://github.com/'+REPO+'/releases/'
MAX_BYTES=64*1024*1024

def version(v):
    if not isinstance(v,str) or not re.fullmatch(r'\d{1,5}\.\d{1,5}\.\d{1,5}',v):raise ValueError('Invalid version')
    return tuple(map(int,v.split('.')))

def read_version(folder):
    return json.loads((Path(folder)/'version.json').read_text(encoding='utf-8-sig'))['version']

def verify(data,signature):
    n=int.from_bytes(base64.b64decode(TRUST['modulus']),'big');e=int.from_bytes(base64.b64decode(TRUST['exponent']),'big');k=(n.bit_length()+7)//8
    if len(signature)!=k or int.from_bytes(signature,'big')>=n:raise ValueError('Invalid signature length')
    digest=bytes.fromhex('3031300d060960864801650304020105000420')+hashlib.sha256(data).digest()
    expected=b'\x00\x01'+b'\xff'*(k-len(digest)-3)+b'\x00'+digest
    import hmac
    if not hmac.compare_digest(pow(int.from_bytes(signature,'big'),e,n).to_bytes(k,'big'),expected):raise ValueError('Invalid release signature')

class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        u=urllib.parse.urlsplit(newurl)
        if u.scheme!='https' or not (u.hostname=='github.com' or (u.hostname or '').endswith('.githubusercontent.com')):raise ValueError('Unsafe redirect')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def download(url, limit):
    req=urllib.request.Request(url,headers={'User-Agent':'ChurchCaption-Updater/1','Accept':'application/octet-stream'})
    with urllib.request.build_opener(HTTPSRedirect()).open(req,timeout=12) as r:
        data=r.read(limit+1)
    if len(data)>limit:raise ValueError('Release asset exceeds limit')
    return data

def manifest():
    data=download(BASE+'latest/download/manifest.json',65536)
    sig=download(BASE+'latest/download/manifest.sig',4096)
    verify(data,sig); m=json.loads(data)
    if m.get('schema')!=1 or m.get('repo')!=REPO or m.get('protocol')!=1:raise ValueError('Release incompatible with bootstrap')
    version(m['version']);return m

def stage(component,m,target,current):
    target=Path(target)
    v=m['version']
    if version(v)<=version(current):return False
    a=m['assets'][component];name=component+'-'+v+'.zip'
    if a['name']!=name or not 0<a['size']<=MAX_BYTES:raise ValueError('Invalid asset')
    raw=download(BASE+'download/v'+v+'/'+name,a['size'])
    if len(raw)!=a['size'] or hashlib.sha256(raw).hexdigest()!=a['sha256']:raise ValueError('Package hash mismatch')
    extract(raw,target,component,v)
    return True

def extract(raw,target,component,v):
    import io
    target=Path(target)
    allowed={'client':{'gui.py','client.py','caption_display.py','remote_check.py','stability.py','stable_rows.py','stability_benchmark.py','benchmark.bat','profanity.txt','version.json'},'server':{'server.py','version.json'}}[component]
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names=z.namelist()
        if set(names)!=allowed or len(names)!=len(allowed):raise ValueError('Unexpected package files')
        if sum(i.file_size for i in z.infolist())>MAX_BYTES or any(stat.S_ISLNK(i.external_attr>>16) for i in z.infolist()):raise ValueError('Invalid ZIP')
        if target.exists():shutil.rmtree(target)
        target.mkdir(parents=True)
        for name in names:(target/name).write_bytes(z.read(name))
    if read_version(target)!=v:raise ValueError('Version mismatch')
    for p in target.glob('*.py'):compile(p.read_text(encoding='utf-8-sig'),str(p),'exec')

def atomic_text(path,text):
    p=Path(path); tmp=p.with_name(p.name+'.tmp');tmp.write_text(text,encoding='utf-8');os.replace(tmp,p)

def check_due(path,seconds):
    p=Path(path)
    try:return time.time()-float(p.read_text())>=seconds
    except (OSError,ValueError):return True
