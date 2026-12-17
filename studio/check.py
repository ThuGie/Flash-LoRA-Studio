"""Verify the dataset flow in a temporary directory, without launching a GPU job."""
import tempfile,io,wave,os
from pathlib import Path
from fastapi import UploadFile,HTTPException
import server as s
with tempfile.TemporaryDirectory(dir=s.R/'logs') as tmp:
    s.D=Path(tmp)/'lib';s.J=Path(tmp)/'runs';s.J.mkdir();s.D.mkdir()
    s.create('Demo')
    b=io.BytesIO()
    with wave.open(b,'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(8000);f.writeframes(bytes(11*8000*2))
    b.seek(0)
    a=UploadFile(b,filename='Þór.wav')
    t=UploadFile(io.BytesIO('caption: test\nbpm: 120\nlyrics:\nVölva'.encode()),filename='Þór.txt')
    assert s.upload('Demo',[a,t])['added']==1
    r=s.tracks('Demo')[0]
    assert r['lyrics']=='Völva' and r['bpm']==120
    s.edit('Demo',0,s.Edit(caption='test',lyrics='Example',role='train'))
    assert s.music('Demo',0).exists()
    s.create('Second','Demo')
    assert s.tracks('Second')[0]['lyrics']=='Example'
    try:s.create('../invalid');raise RuntimeError('invalid name')
    except HTTPException:pass
    d=s.Train(dataset='Demo',name='Test',trigger='Demo',epochs=1,rank=8,alpha=8,dropout=.05,lr=.0001,accum=1,seed=1,limit=2048,patience=1,refit=False)
    s.start=lambda *args:args
    s.active=lambda:dict(action='Training')
    s.Q=Path(tmp)/'queue.json'
    assert s.train(d)['queued']==['Test']
    assert s.queue_state()['pending'][0]['name']=='Test'
    d.name='Sweep'
    d.tokenizer='all'
    d.hq=True
    assert len(s.train(d)['queued'])==3
    for key,suffix in s.SUFFIX.items():
        config=s.read(s.J/('Sweep-'+suffix)/'configs/training.json')
        assert config['tokenizer']==key and config['rank']==64
    assert s.read(s.J/'Test/songs.json')[0]['lyrics']=='Example'
    d.name='Pilot'
    d.tokenizer='flash-audiotok-v1'
    d.v4=True
    d.add_dit=True
    d.score_share=50 if s.training_options()['scores'] else 0
    assert s.train(d)['queued']==['Pilot-DiT','Pilot']
    assert s.read(s.J/'Pilot-DiT/configs/training.json')['rank']==16
    assert s.read(s.J/'Pilot/configs/training.json')['rank']==64
    assert s.read(s.J/'Pilot/configs/training.json')['score_share']==d.score_share
    d.name='Isolated'
    d.target='dit'
    d.add_dit=False
    d.tokenizers=['flash-audiotok-v1']
    assert s.train(d)['queued']==['Isolated-DiT']
    assert not (s.J/'Isolated').exists()
    d.name='Pair'
    d.dit_merge=False
    d.target='both'
    d.tokenizers=list(s.SUFFIX)[:2]
    assert len(s.train(d)['queued'])==4
print('Dataset, edit, copy, validation, concurrency and snapshot tests passed')
