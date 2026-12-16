from pathlib import Path
import sys,os,json,torch,torchaudio,soundfile as sf,hashlib,shutil
import vocals
R=Path(__file__).resolve().parents[1]
os.chdir(R)
torch.set_num_threads(4)
w=Path(sys.argv[1]).resolve()
songs=json.loads((w/'songs.json').read_text('utf8'))
def save(p,data):
    q=p.with_suffix('.part')
    q.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    q.replace(p)
def progress(stage,i):
    data=dict(stage=stage,i=i,n=len(songs),track=songs[i]['name'] if i<len(songs) else '')
    print(data,flush=True)
    save(w/'progress.json',data)
def separate():
    existing={}
    for f in R.glob('output/stems/*/complete.json'):
        d=json.loads(f.read_text('utf8'))
        if d['model'].startswith('BS-RoFormer') and (f.parent/'Vocals.wav').exists():existing[d['song']['sha256']]=f.parent
    model=None
    for i,s in enumerate(songs):
        progress('Isolating vocals',i)
        dst=w/f'{i}.wav'
        if dst.exists():continue
        assert shutil.disk_usage(R).free>6*2**30
        folder=existing.get(s['sha256'])
        if folder is None:
            folder=R/'output/stems'/('analysis-'+s['sha256'][:20])
            folder.mkdir(exist_ok=True)
            a,r=sf.read(s['path'],dtype='float32',always_2d=True)
            x=torch.from_numpy(a.T.copy())
            if r!=44100:x=torchaudio.functional.resample(x,r,44100)
            if x.shape[0]==1:x=x.repeat(2,1)
            if model is None:model=vocals.load('cuda')
            voice=vocals.extract(x,'cuda',2,model=model)
            assert voice.isfinite().all() and voice.std()>1e-6
            b=x-voice
            gain=min(1.,.999/max(float(voice.abs().max()),float(b.abs().max()),1e-6))
            for k,t in [('Vocals',voice),('Instrumental',b)]:
                sf.write(folder/(k+'.wav'),(t*gain).T.numpy(),44100,subtype='PCM_24')
            save(folder/'complete.json',dict(song=s,device='cuda',model='BS-RoFormer 1297',method='roformer',overlap=2,rate=44100,seconds=x.shape[-1]/44100,gain=gain))
        os.link(folder/'Vocals.wav',dst)
    progress('Vocals ready',len(songs))
if __name__=='__main__':separate()
