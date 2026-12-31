"""Local ASGI protocol check, no GPU or network."""
import asyncio, json,struct,uuid,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'server'))
from server import create_app
async def test(batch=False):
    app=create_app(None)
    recv=asyncio.Queue()
    sent=[]
    async def send(event):sent.append(event)
    cfg=dict(session=str(uuid.uuid4()),chunk=.5)
    data=struct.pack('<Q',0)+bytes(16000)
    if batch:
        cfg['audio_transport']='frame-batch-v1'
        frames=[bytes(3200),bytes(1800),bytes(1500)]
        data=struct.pack('<QB',0,len(frames))+b''.join(struct.pack('<H',len(f))+f for f in frames)
    for message in [
        dict(type='websocket.connect'),
        dict(type='websocket.receive',text=json.dumps(cfg)),
        dict(type='websocket.receive',bytes=data),
        dict(type='websocket.receive',text='{"type":"finish"}')]:
        await recv.put(message)
    await app(dict(type='websocket',path='/stream',headers=[],query_string=b'',scheme='wss',root_path=''),recv.get,send)
    result=[json.loads(e['text'])['type'] for e in sent if 'text' in e]
    print(result)
    assert result==['ready','ack','done']
    ack=next(json.loads(e['text']) for e in sent if 'text' in e and json.loads(e['text'])['type']=='ack')
    assert ack['seq']==(2 if batch else 0)
    assert ack['audio_end']==(6500 if batch else 16000)/32000
asyncio.run(test())
asyncio.run(test(True))
