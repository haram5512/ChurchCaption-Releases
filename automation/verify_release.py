"""Verify signed release assets before deploying or making them public."""
import hashlib
import json
import re
import sys
from pathlib import Path
import update_core

root=Path(__file__).resolve().parent
assets=Path(sys.argv[1])
tag=sys.argv[2]
if not re.fullmatch(r'v\d{1,5}\.\d{1,5}\.\d{1,5}',tag):
    raise SystemExit('Invalid version tag')
v=tag[1:]
if update_core.version(v)<(1,0,11):
    raise SystemExit('Do not deploy an older release')
raw=(assets/'manifest.json').read_bytes()
update_core.verify(raw,(assets/'manifest.sig').read_bytes())
m=json.loads(raw)
if (m.get('schema'),m.get('protocol'),m.get('repo'),m.get('version'))!=(1,1,update_core.REPO,v):
    raise SystemExit('Manifest mismatch')
for component in ('client','server'):
    a=m['assets'][component]
    name=f'{component}-{v}.zip'
    if a['name']!=name or not 0<a['size']<=update_core.MAX_BYTES:
        raise SystemExit('Invalid asset metadata')
    data=(assets/name).read_bytes()
    if len(data)!=a['size'] or hashlib.sha256(data).hexdigest()!=a['sha256']:
        raise SystemExit('Asset checksum mismatch')
    update_core.extract(data,root/component,component,v)
ref=(assets/'pc_environment.json').read_bytes()
a=m['assets']['cloud_reference']
if a['name']!='pc_environment.json' or len(ref)!=a['size'] or hashlib.sha256(ref).hexdigest()!=a['sha256']:
    raise SystemExit('Cloud reference checksum mismatch')
info=json.loads(ref)
if not re.fullmatch(r'[0-9a-f]{40}',info.get('cached_model_revision') or ''):
    raise SystemExit('PC model revision unverified; refuse automatic deployment')
if info.get('packages',{}).get('qwen-asr')!='0.0.6' or info.get('packages',{}).get('vllm')!='0.14.0':
    raise SystemExit('PC baseline does not match cloud dependency requirements')
(root/'pc_environment.json').write_bytes(ref)
sys.path.insert(0,str(root/'server'))
import server
if server.TRANSPORT_REVISION!='frame-batch-v1':
    raise SystemExit('Missing frame-preserving transport')
print('Signed release, both package allowlists, model revision, transport verified:',tag)
