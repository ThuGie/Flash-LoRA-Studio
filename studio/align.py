"""Local lyric alignment with candidate voice groups. All labels require review."""
from pathlib import Path
import re,sys,json,torch,torchaudio,numpy as np,soundfile as sf
from scipy.cluster.vq import kmeans2
from scipy.signal import resample_poly
from unidecode import unidecode
from lingua import Language as L,LanguageDetectorBuilder
import sherpa_onnx as sh,onnxruntime as ort
from analyze import w,songs,progress,save
torch.hub.set_dir('models/analysis')
bundle=torchaudio.pipelines.MMS_FA
device='cpu' if '--cpu' in sys.argv else 'cuda'
model=bundle.get_model().eval().to(device)
lang=LanguageDetectorBuilder.from_languages(L.ENGLISH,L.BOKMAL,L.NYNORSK,L.SWEDISH,L.DANISH,L.ICELANDIC,L.FINNISH).build()
speaker=sh.SpeakerEmbeddingExtractor(sh.SpeakerEmbeddingExtractorConfig(model='models/analysis/speaker.onnx',num_threads=2))
opts=ort.SessionOptions()
opts.intra_op_num_threads=2
od=ort.InferenceSession('models/analysis/sherpa-onnx-reverb-diarization-v1/model.int8.onnx',opts)
def language(s):
    v=lang.compute_language_confidence_values(s)
    scores={}
    for item in v:
        k=item.language.iso_code_639_1.name.lower()
        if k in ('nb','nn'):k='no'
        scores[k]=scores.get(k,0)+item.value
    key=max(scores,key=scores.get)
    return (key if scores[key]>.44 else 'unknown',round(scores[key],2))
def overlap(x):
    out=[]
    for j in range(0,len(x),160000):
        z=x[j:j+160000]
        q=np.pad(z,(0,160000-len(z)))[None,None,:]
        y=od.run(None,{od.get_inputs()[0].name:q})[0][0]
        out.extend(np.argmax(y,axis=-1)>=4)
    return np.array(out),len(y)/10
@torch.inference_mode()
def align(i,s):
    x,r=sf.read(w/f'{i}.wav',dtype='float32',always_2d=True)
    x=resample_poly(x.mean(1),160,441)
    x=x/max(.01,float(abs(x).max()))
    over,hz=overlap(x)
    lines=[];clean=[];section=''
    for raw in s['lyrics'].splitlines():
        t=raw.strip()
        if not t:continue
        if re.fullmatch(r'(?i)(\[.*?\]|(?:verse|chorus|pre.chorus|intro|bridge|break|outro|drop|hook|instrumental)(?:\s*\d+)?\:?)',t):
            section=t.strip('[]:');continue
        tok=re.sub('[^a-z]','',unidecode(t).lower())
        if tok:lines.append((section,t));clean.append(tok)
    if not clean:return []
    outputs=[]
    for j in range(0,len(x),320000):
        z=x[j:j+320000]
        if len(z)<1600:break
        e,_=model(torch.from_numpy(z)[None].to(device))
        outputs.append(e[0].cpu())
    emission=torch.cat(outputs)
    spans=bundle.get_aligner()(emission,bundle.get_tokenizer()(clean))
    dt=len(x)/16000/len(emission)
    rows=[]
    for (sect,t),sp in zip(lines,spans):
        a,b=sp[0].start*dt,sp[-1].end*dt
        confidence=float(np.mean([k.score for k in sp]))
        z=x[int(a*16000):int(b*16000)]
        emb=None
        if len(z)>11200 and np.std(z)>.002:
            stream=speaker.create_stream()
            stream.accept_waveform(16000,z)
            stream.input_finished()
            if speaker.is_ready(stream):
                v=np.array(speaker.compute(stream))
                if np.isfinite(v).all():emb=(v/max(1e-8,np.linalg.norm(v))).tolist()
        code,score=language(t)
        mask=over[int(a*hz):max(int(a*hz)+1,int(b*hz))]
        rows.append(dict(start=round(a,2),end=round(b,2),text=t,section=sect,language=code,langScore=score,match=round(confidence,2),overlap=bool(len(mask) and mask.mean()>.18),embedding=emb))
    return rows
data=[]
for i,s in enumerate(songs):
    if '--cpu' in sys.argv and i:break
    if '--cpu' not in sys.argv:progress('Aligning lyrics',i)
    p=w/f'{i}-lines.json'
    if not p.exists():save(p,align(i,s))
    data.append(json.loads(p.read_text('utf8')))
allrows=[r for rows in data for r in rows if r['embedding'] is not None]
if len(allrows)>3:
    vec=np.asarray([r['embedding'] for r in allrows])
    centers,_=kmeans2(vec,2,iter=30,minit='++',seed=42)
    centers/=np.maximum(np.linalg.norm(centers,axis=1,keepdims=True),1e-8)
    for r,dist in zip(allrows,vec@centers.T):
        margin=float(abs(dist[0]-dist[1]))
        r['voice']='AB'[np.argmax(dist)] if margin>.035 else '?'
        r['margin']=round(margin,3)
for rows in data:
    for r in rows:
        r.pop('embedding')
        r.setdefault('voice','?')
        r['review']=r['overlap'] or r['voice']=='?' or r['language']=='unknown' or r['match']<.4
        r['approved']=False
if '--cpu' in sys.argv:print(data[0][:3])
else:
    save(w/'proposals.json',data)
    progress('Ready for review',len(songs))
