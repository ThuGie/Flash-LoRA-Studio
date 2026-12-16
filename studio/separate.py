"""Local overlap-add HDemucs two-stem export from a checked studio track."""
import os,sys,json,shutil,hashlib
from pathlib import Path
import numpy as np,torch,torchaudio,soundfile as sf
root=Path(__file__).resolve().parents[1]
os.chdir(root)
torch.hub.set_dir(str(root/'models/demucs'))
torch.set_num_threads(4)
job=Path(sys.argv[1])
req=json.loads(job.read_text('utf8'))
audio=Path(req['song']['path'])
folder=job.parent
device=req['device']
bundle=torchaudio.pipelines.HDEMUCS_HIGH_MUSDB_PLUS
rate=bundle.sample_rate

method=req.get('method','roformer')
x,sr=sf.read(audio,dtype='float32',always_2d=True)
x=torch.from_numpy(x.T.copy())
if x.shape[0]==1:x=x.repeat(2,1)
if sr!=rate:x=torchaudio.functional.resample(x,sr,rate)
assert x.shape[0]==2 and torch.isfinite(x).all()
N=x.shape[1]
assert shutil.disk_usage(root).free>5*2**30+N*12
ref=x.mean(0)
sigma=ref.std()
assert sigma>1e-7,'Silent input'
if method=='roformer':
    from vocals import extract
    voice=extract(x,device,req.get('overlap',4))
else:
    model=bundle.get_model().to(device).eval()
    mix=(x-ref.mean())/sigma
    N=x.shape[1]
    assert shutil.disk_usage(root).free>5*2**30+N*12
    length=rate*10
    fade=rate*2
    total=torch.zeros_like(x)
    count=torch.zeros(N)
    with torch.inference_mode():
        for start in range(0,N,length-fade):
            chunk=mix[:,start:start+length]
            n=chunk.size(-1)
            padded=torch.nn.functional.pad(chunk,(0,length-n))[None].to(device)
            y=model(padded)[0,model.sources.index('vocals'),:,:n].cpu()
            win=torch.ones(n)
            if start:win[:fade]=torch.linspace(0,1,fade)
            if start+n<N:win[-fade:]=torch.linspace(1,0,fade)
            total[:,start:start+n]+=y*win
            count[start:start+n]+=win
            print('Separated',round(100*(start+n)/N),'%',flush=True)
            if start+n>=N:break
    voice=total/count*sigma
assert torch.isfinite(voice).all()
if voice.square().mean().sqrt()<sigma*0.0005:raise ValueError('No audible vocals detected. Try the other model.')
backing=x-voice
gain=min(1.,.999/max(float(voice.abs().max()),float(backing.abs().max()),1e-6))
for key,t in [('Vocals',voice),('Instrumental',backing)]:
    path=folder/(key+'.wav')
    sf.write(path,(t*gain).T.numpy(),rate,subtype='PCM_24')
    print(key,'RMS',t.square().mean().sqrt().item(),flush=True)
req.update(gain=gain,seconds=N/rate,rate=rate,model='HDemucs MUSDB Plus' if method=='demucs' else 'BS-RoFormer 1297')
(folder/'complete.json').write_text(json.dumps(req,ensure_ascii=False),'utf8')
