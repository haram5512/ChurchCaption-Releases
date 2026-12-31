"""One authenticated bounded GPU smoke test, no private recordings."""
import json
import math
import os
import struct
import sys
import time
import uuid
from urllib.parse import urljoin,urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError
from pathlib import Path
import re
import websocket

base=os.environ['MODAL_ENDPOINT'].rstrip('/')
if not re.fullmatch(r'https://[a-z0-9-]+(?:\.[a-z0-9-]+)?\.modal\.run',base):
    raise SystemExit('Invalid Modal HTTPS endpoint')
headers={'Modal-Key':os.environ['MODAL_PROXY_KEY'],'Modal-Secret':os.environ['MODAL_PROXY_SECRET']}
tag=sys.argv[1]
ref=json.loads(Path(__file__).with_name('pc_environment.json').read_text())
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
url=initial=base+'/health'
opener=build_opener(NoRedirect())
deadline=time.monotonic()+330
for _ in range(3):
    remaining=deadline-time.monotonic()
    if remaining<=0:raise SystemExit('GPU readiness timeout')
    try:
        with opener.open(Request(url,headers=headers),timeout=min(165,remaining)) as response:
            health=json.load(response)
        break
    except HTTPError as e:
        if e.code!=303:raise SystemExit(f'Health failed: HTTP {e.code}') from None
        nxt=urljoin(url,e.headers.get('Location',''))
        if urlsplit(nxt).scheme!='https' or urlsplit(nxt).netloc!=urlsplit(initial).netloc or nxt==initial:
            raise SystemExit('Unsafe health result redirect')
        url=nxt
        e.close()
else:raise SystemExit('GPU readiness timeout')
runtime=health.get('runtime',{})
if not (health.get('ready') and health.get('release_version')==tag[1:] and
        health.get('model')=='Qwen/Qwen3-ASR-1.7B' and health.get('audio_transport')=='frame-batch-v1'
        and runtime.get('model_revision_pinned') and runtime.get('model_revision')==ref['cached_model_revision']):
    raise SystemExit('Unexpected cloud release/model fingerprint')
ws=websocket.create_connection(base.replace('https://','wss://')+'/stream',header=headers,timeout=30,redirect_limit=0)
try:
    ws.send(json.dumps(dict(session=str(uuid.uuid4()),chunk=.5,context_mode='none',audio_transport='frame-batch-v1')))
    if json.loads(ws.recv()).get('type')!='ready':raise RuntimeError('Stream not ready')
    frame=struct.pack('<1600h',*(int(1200*math.sin(i*2*math.pi*180/16000)) for i in range(1600)))
    for first in (0,5):
        body=struct.pack('<QB',first,5)+(struct.pack('<H',len(frame))+frame)*5
        ws.send_binary(body)
        while True:
            e=json.loads(ws.recv())
            if e['type']=='error':raise RuntimeError('GPU streaming failed')
            if e['type']=='ack':
                if e['seq']!=first+4:raise RuntimeError('Frame ACK mismatch')
                break
    ws.send(json.dumps({'type':'finish'}))
    while True:
        e=json.loads(ws.recv())
        if e['type']=='error':raise RuntimeError('GPU finish failed')
        if e['type']=='done':
            if e.get('inference_seconds',0)<=0:raise RuntimeError('GPU inference was not exercised')
            break
finally:ws.close()
print('Authenticated GPU streaming smoke PASS; not an acoustic accuracy test')
