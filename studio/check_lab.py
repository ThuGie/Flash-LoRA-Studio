"""Temporary fixtures. No GPU work, external fetches, real queue or system shutdown."""
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import subprocess,tempfile,time,threading,sys
import numpy as np
import soundfile as sf
from fastapi import FastAPI
import lab,recipes,server as s

def run(root):
    root=root.resolve()
    def git(*args):
        return subprocess.check_output(['git','-C',str(root),*args],text=True).strip()
    git('init','-q','-b','main')
    git('config','user.name','Studio Test')
    git('config','user.email','studio@example.invalid')
    git('config','commit.gpgsign','false')
    git('remote','add','origin','https://github.com/ThuGie/Flash-LoRA-Studio.git')
    def commit(n):
        (root/'file').write_text(n)
        git('add','file')
        git('commit','-qm',n)
        return git('rev-parse','HEAD')
    head=commit('previous')
    git('switch','-qc','release')
    update=commit('new')
    git('switch','-q','main')
    (root/'.git/FETCH_HEAD').write_text(update+'\n')
    (root/'logs').mkdir()
    q=dict(history=[],pending=[],hold=False)
    stub=SimpleNamespace(R=root,J=root/'projects',app=FastAPI(),Train=s.Train,lock=threading.RLock(),
                         active=lambda:None,queue_state=lambda:q,read=s.read,save=s.save,
                         set_hold=lambda b:q.update(hold=b),Q=root/'logs/q.json')
    lab.register(stub,'training.json')
    def route(name):return next(r.endpoint for r in stub.app.routes if r.path=='/lab/'+name)
    assert route('version')('update',update)==update
    assert route('version')('rollback',head)==head
    q.update(hold=False,night=dict(retry=True,shutdown=False))
    item=dict(action='Generating',name='example')
    lab.finish(stub,q,item,1)
    assert q['pending'][0]['retried']
    lab.finish(stub,q,q['pending'].pop(),1)
    assert q['hold'] and not q['pending']
    q.update(pending=[item,dict(action='Training',name='test')],hold=False)
    route('job')('test','up')
    assert q['pending'][0]['name']=='test'
    route('job')('test','time',time.time()+1000)
    assert not lab.ready(stub,q)
    route('job')('test','remove')
    assert len(q['pending'])==1
    route('night')(True,5,True)
    lab.finish(stub,q,q['pending'].pop(),0)
    assert q['shutdown_at']>time.time()
    route('night')(False,5,False)
    assert 'shutdown_at' not in q
    audio=root/'fixture.wav'
    sf.write(audio,np.r_[np.zeros(16000),np.ones(96000)*.3,np.zeros(16000)],8000)
    import hashlib
    r=dict(path=str(audio),name='Example',caption='female vocal',lyrics='Verse',duration=16,role='train',
           sha256=hashlib.sha256(audio.read_bytes()).hexdigest(),alternatives=['sung verse'])
    assert list(recipes.audit([r]))[0]['voice']=='female'
    d=s.Train(dataset='Temp',name='Example',trigger='Test',balance='voice',trim=True,rotate=True)
    trimmed=recipes.prepare([r.copy()],d,[])
    assert 12<trimmed[0]['duration']<13 and len(trimmed[0]['variants'])==2
    assert 12<s.textfit.materialize(trimmed,root/'clips')[0]['duration']<13 and sf.info(audio).duration==16
    cfg=dict(epochs=320,accum=8,rank=32,alpha=32,lr=.0001,limit=750,dit_only=False)
    rows=[dict(r,caption=str(i),duration=240) for i in range(50)]
    events=[dict(step=i+1,phase='train',draws=8,heard=240,lr=.0001) for i in range(2000)]
    m=recipes.metrics(cfg,rows,events)
    assert (m['R_song'],m['R_sec'],m['R_cap'],m['D'],m['scheduled_D'])==(320,40,320,.2,.2)
    assert recipes.metrics(cfg,rows,events+events[-1:])==m
    with patch.object(s,'tracks',return_value=[r,dict(r,role='held')]),patch.object(s.textfit,'reviewed',return_value={}),patch.object(s.shutil,'disk_usage',return_value=SimpleNamespace(free=100*2**30)):
        sweep=d.model_copy(update=dict(trim=False,sweep=True,target='lm'))
        plan=s.preview_train(sweep)
        assert len(plan['runs'])==3 and plan['runs'][1]['lr']==d.lr/2
    code="""
import sys
from pathlib import Path
sys.path.insert(0,'studio')
import blend,numpy as np
from safetensors.numpy import save_file,load_file
p=Path(sys.argv[1])
for k in (1,2):
 save_file({'0/q/A':np.full((1,2),k,np.float32),'0/q/B':np.ones((2,1),np.float32)},str(p/f'{k}.safetensors'),metadata={'rank':'1','alpha':'2'})
blend.mix(p/'1.safetensors',p/'2.safetensors',p/'mix.safetensors',.25,.75)
w=load_file(str(p/'mix.safetensors'))
assert np.allclose(w['0/q/B']@w['0/q/A'],3.5)
"""
    subprocess.run([str(s.R/'.infer/Scripts/python.exe'),'-c',code,str(root)],check=True)
    assert lab.inspect(root/'mix.safetensors')['native_pairs']

if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=s.R/'logs') as tmp:run(Path(tmp))
    print('Update, rollback, queue, audio, exposure, trial and adapter tests passed.')
