"""Deterministic transport/segmentation parity against the signed 1.0.10 payload.

This uses a fake recognizer, not a GPU or an acoustic accuracy test.
"""
import hashlib
import json
import os
import struct
import sys
import types
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
import numpy as np

BASE = Path(__file__).resolve().parent
sys.path.insert(0,str(BASE/'server'))
import server as cloud

release = Path(os.environ.get('CC_BASELINE_DIR', str(BASE/'baseline')))
archive = release/'server-1.0.10.zip'
from update_core import verify
raw=(release/'manifest.json').read_bytes()
verify(raw,(release/'manifest.sig').read_bytes())
manifest = json.loads(raw)
assert hashlib.sha256(archive.read_bytes()).hexdigest() == manifest['assets']['server']['sha256']
with zipfile.ZipFile(archive) as z:
    name = next(n for n in z.namelist() if n.split('/')[-1]=='server.py')
    code = z.read(name)
pc = types.ModuleType('release_pc_1010')
sys.modules[pc.__name__] = pc
pc.__file__ = 'signed-payload-1.0.10/server.py'
exec(compile(code,pc.__file__,'exec'),pc.__dict__)

class FakeModel:
    def __init__(self):
        self.calls=[]
    def init_streaming_state(self,**kwargs):
        self.calls.append(('init',kwargs))
        return SimpleNamespace(chunk_id=0,text='',n=0,buffer=[],chunk=kwargs['chunk_size_sec'])
    def streaming_transcribe(self,a,state):
        self.calls.append(('feed',a.tobytes()))
        state.n+=len(a)
        state.chunk_id=int(state.n/(16000*state.chunk))
        if state.chunk_id:
            state.text='하나님의 말씀과 예레미야' if state.chunk_id%2 else '하나님의 말씀과 예레미야 선지자'
    def finish_streaming_transcribe(self,state):
        self.calls.append(('finish',state.n))
        state.text=state.text or '하나님의 말씀'

def packet(seq,frames):
    return struct.pack('<QB',seq,len(frames))+b''.join(struct.pack('<H',len(x))+x for x in frames)

def pcm(n,amplitude):
    return np.full(n,amplitude,dtype='<i2').tobytes()

def normalize(events):
    return [{k:v for k,v in x.items() if k!='inference_seconds'} for x in events if x['type']!='ack']

class Parity(unittest.TestCase):
    def test_old_batch_reproduces_vad_difference(self):
        frames=[pcm(1600,480)]+[pcm(1600,0)]*4
        a,b=FakeModel(),FakeModel()
        reference=pc.Session(a)
        old=pc.Session(b)
        for i,frame in enumerate(frames):
            reference.feed(i,frame)
        old.feed(0,b''.join(frames))
        self.assertTrue(a.calls)
        self.assertFalse(b.calls)

    def test_same_events_and_calls(self):
        frames=([pcm(1600,0),pcm(900,480),pcm(1920,0),pcm(1400,0),pcm(1600,0)]
                +[pcm(1600,1300)]*14+[pcm(1600,0)]*10
                +[pcm(1200,700),pcm(1600,2000)]*8+[pcm(1600,0)]*11+[pcm(137,1200)])
        for mode in ('none','full','terms','dynamic'):
            with self.subTest(mode=mode):
                a,b=FakeModel(),FakeModel()
                ctx='예레미야 선지자 하나님의 말씀입니다. 예레미야에게 하신 말씀입니다.'
                reference=pc.Session(a,ctx,chunk=.5,context_mode=mode,observe_partials=True)
                corrected=cloud.Session(b,ctx,chunk=.5,context_mode=mode,observe_partials=True,frame_batch=True)
                expected=[];actual=[]
                for i,frame in enumerate(frames):
                    expected.extend(reference.feed(i,frame))
                offset=0
                while offset<len(frames):
                    batch=frames[offset:offset+(offset%5+1)]
                    encoded=packet(offset,batch)
                    result=cloud.feed_frame_batch(corrected,encoded)
                    actual.extend(result)
                    self.assertEqual(result[-1]['seq'],offset+len(batch)-1)
                    self.assertEqual(len([e for e in result if e['type']=='ack']),1)
                    calls=len(b.calls)
                    self.assertEqual(cloud.feed_frame_batch(corrected,encoded),result)
                    self.assertEqual(len(b.calls),calls)
                    offset+=len(batch)
                expected.extend(reference.finish());actual.extend(corrected.finish())
                self.assertEqual(normalize(expected),normalize(actual))
                self.assertEqual(a.calls,b.calls)
                self.assertEqual(reference.samples,corrected.samples)
                self.assertEqual(corrected.seq,len(frames)-1)
                self.assertTrue(any(e['type']=='final' for e in actual))

    def test_invalid_batch_rejected_before_ingestion(self):
        m=FakeModel();s=cloud.Session(m,frame_batch=True)
        for data in (packet(0,[b'x']),packet(0,[b'']),packet(1,[pcm(10,1000)]),
                     packet(0,[pcm(10,1000)])+b'x',packet(0,[pcm(10,1000)])[:-1]):
            with self.assertRaises(ValueError):cloud.feed_frame_batch(s,data)
            self.assertEqual(s.seq,-1)
        cloud.feed_frame_batch(s,packet(0,[pcm(20,1000)]))
        with self.assertRaises(ValueError):cloud.feed_frame_batch(s,packet(0,[pcm(20,2000)]))

if __name__=='__main__':unittest.main(verbosity=2)
