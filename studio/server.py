from pathlib import Path
import training_text as textfit
from typing import Literal
import json,sys,os,re,hashlib,time,threading,subprocess,shutil,uuid,psutil
from fastapi import FastAPI,HTTPException,UploadFile
from fastapi.responses import FileResponse,JSONResponse,Response
from pydantic import BaseModel,Field,StrictBool
import soundfile as sf
R=Path(__file__).resolve().parents[1]
os.chdir(R)
sys.path.insert(0,str(R/'trainer-v4'))
from backend import captioner,paths
import tempfile
from starlette.background import BackgroundTask
import lab,recipes,run_history
import components,render_progress,vulkan
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
lock=threading.RLock()
D=R/'studio/library'
J=R/'projects'
D.mkdir(exist_ok=True)
J.mkdir(exist_ok=True)
port=7867
def check(ok,msg):
    if not ok: raise HTTPException(400,msg)
def read(p):return json.loads(p.read_text('utf8'))
def save(p,data):
    q=p.with_suffix('.tmp')
    q.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    q.replace(p)
def name(s):
    check(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,55}',s) and s==s.strip() and not Path(s).is_reserved(),'Use letters, numbers, spaces, - or _')
    return s
def library(n):return D/name(n)/'tracks.json'
J.mkdir(exist_ok=True)
(R/'logs').mkdir(exist_ok=True)
if not any(D.glob('*/tracks.json')):
    library('My songs').parent.mkdir(exist_ok=True)
    save(library('My songs'),[])
def jobs():return [p.parent.name for p in sorted(J.glob('*/songs.json'),key=lambda p:-p.stat().st_mtime)]
def folder(n):
    check(n in jobs(),'Unknown run')
    return J/n
def files():
    paths=[*R.glob('output/mixes/*.safetensors'),*J.glob('*/output/*.safetensors'),*J.glob('*/checkpoints/*/*.safetensors'),*R.glob('output/samples/*/*/music.wav')]
    return {str(p.relative_to(R).as_posix()):p for p in sorted(paths,key=lambda p:-p.stat().st_mtime)}
def events(w):
    f=w/'logs/events.jsonl'
    a=[]
    if f.exists():
        for l in f.read_text('utf8',errors='replace').splitlines():
            try:a.append(json.loads(l))
            except ValueError:pass
    return a
def music(n,i):
    a=read(library(n))
    check(0<=i<len(a),'Unknown track')
    p=Path(a[i]['path']).resolve()
    check(p.is_relative_to(D),'Invalid audio path')
    return p
@app.middleware('http')
async def guard(req,call):
    host=req.headers.get('host')
    if host not in (f'127.0.0.1:{port}',f'localhost:{port}') or req.headers.get('origin','http://'+host)!='http://'+host or (req.method=='POST' and req.headers.get('x-studio')!='local'):
        return JSONResponse({'detail':'Local requests only'},403)
    res=await call(req)
    res.headers['X-Content-Type-Options']='nosniff'
    res.headers['Cache-Control']='no-store'
    res.headers['Content-Security-Policy']="default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
    return res
@app.get('/')
def home():return FileResponse('studio/index.html')
@app.get('/ui/{file}')
def asset(file:str):
    if file=='abcjs.js':return FileResponse(R/'engine/src/web/vendor/abcjs-basic-min.js',media_type='text/javascript')
    if file=='mark.svg':return FileResponse('studio/mark.svg',media_type='image/svg+xml')
    if file=='inter.woff2':return FileResponse('studio/inter.woff2',media_type='font/woff2')
    check(file in ('app.js','style.css','icons.js','training.js','lab.js','workbench.js'),'Invalid asset')
    return FileResponse(R/'studio'/file,media_type='text/css' if file.endswith('css') else 'text/javascript')
class RenameSong(BaseModel):
    id:str
    song_title:str=Field(max_length=120)

@app.post('/song-title')
def rename_song(d:RenameSong):
    with lock:
        p=files().get(d.id)
        check(p and p.name=='music.wav' and p.with_name('settings.json').is_file(),'Unknown song')
        config=p.with_name('settings.json')
        data=read(config)
        data['song_title']=d.song_title.strip()
        save(config,data)
        return {'song_title':data['song_title']}

def audio_name(p,strength=0):
    config=p.with_name('settings.json')
    data=read(config) if config.is_file() else {}
    title=data.get('song_title') or data.get('label') or 'music'
    title=re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]','_',title)[:120].strip(' .') or 'music'
    if re.match(r'^(CON|PRN|AUX|NUL|COM\d|LPT\d)(\.|$)',title,re.I):title='_'+title
    return title+(' - Luni' if strength=='luni' else f' - Hissyfilter {strength:.1f}' if strength else '')

@app.get('/file')
def file(id:str):
    p=files().get(id)
    check(p,'File not found')
    return FileResponse(p,filename=p.name if p.suffix!='.wav' else None)
@app.get('/levels')
def playback_levels(id:str):
    import numpy as np
    p=files().get(id)
    check(p and p.name=='music.wav','Select a Library song')
    total=count=0
    with sf.SoundFile(p) as stream:
        for block in stream.blocks(blocksize=65536,dtype='float32'):
            total+=float(np.sum(block**2,dtype='float64'))
            count+=block.size
    check(count and total>0 and np.isfinite(total),'Cannot match silent or invalid audio')
    return dict(rms=(total/count)**.5)

@app.get('/audio')
def audio(n:str,i:int):return FileResponse(music(n,i))
@app.get('/tracks')
def tracks(n:str):
    check(library(n).exists(),'Dataset missing')
    return read(library(n))
class BatchEdit(BaseModel):
    action:Literal['preview','apply','undo']='preview'
    language:str=Field(default='',pattern='^([a-z]{2,3})?$')
    voice:str=Field(default='',max_length=220)
    append:str=Field(default='',max_length=240)
    missing:bool=True
    revision:str=''

@app.post('/batch-edit')
def batch_edit(n:str,d:BatchEdit):
    with lock:
        p=library(n)
        rows=tracks(n)
        backup=p.with_name('before-batch.json')
        def digest(data):
            return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
        if d.action=='undo':
            check(backup.exists(),'No batch edit to undo')
            old=read(backup)
            check(digest(rows)==old['after'],'Dataset changed since that edit')
            save(p,old['rows'])
            backup.unlink()
            return dict(restored=True)
        changed=[]
        edited=[]
        for row in rows:
            new=dict(row)
            if row.get('lyrics')!='[Instrumental]':
                for key,value in [('language',d.language),('vocal_description',d.voice.strip())]:
                    if value and (not d.missing or not row.get(key)):new[key]=value
            suffix=d.append.strip()
            if suffix and not row.get('caption','').endswith(suffix):
                new['caption']=(row.get('caption','')+' '+suffix).strip()
                check(len(new['caption'])<=3200,'Caption too long for '+row['name'])
            if new!=row:
                changed.append(dict(name=row['name'],fields={k:[row.get(k,''),v] for k,v in new.items() if row.get(k)!=v}))
            edited.append(new)
        revision=digest([rows,edited])
        if d.action=='apply':
            check(changed and revision==d.revision,'Preview the current changes first')
            save(backup,dict(rows=rows,after=digest(edited)))
            save(p,edited)
        return dict(revision=revision,changes=changed)

@app.post('/create')
def create(n:str,source:str=''):
    with lock:
        p=library(n)
        check(not p.parent.exists(),'Choose a new dataset name')
        rows=tracks(source) if source else []
        p.parent.mkdir()
        save(p,rows)
        if source and (library(source).parent/'timeline.json').is_file():
            shutil.copyfile(library(source).parent/'timeline.json',p.parent/'timeline.json')
class Edit(BaseModel):
    caption:str=Field(max_length=3500)
    lyrics:str=Field(max_length=60000)
    bpm:int|None=Field(default=None,ge=1,le=500)
    keyscale:str=''
    timesignature:str=''
    language:str=''
    vocal_description:str=Field(default='',max_length=220)
    role:str=Field(pattern='^(train|held|exclude)$')
class TextSize(Edit):
    duration:float=Field(default=60,gt=0)

def training_preview(row):
    cleaned=textfit.normalized(row)
    return dict(textfit.measure(cleaned),training_caption=cleaned['caption'])

@app.post('/text-size')
def text_size(d:TextSize):
    try:return training_preview(d.model_dump())
    except ValueError as exc:raise HTTPException(400,str(exc)) from exc

@app.get('/dataset-size')
def dataset_size(n:str):
    try:return [training_preview(row) for row in tracks(n)]
    except ValueError as exc:raise HTTPException(400,str(exc)) from exc

@app.post('/edit')
def edit(n:str,i:int,d:Edit):
    with lock:
        check(active()!=dict(action='Captioning',name=n),'Wait until captioning finishes')
        a=tracks(n)
        check(0<=i<len(a),'Track missing')
        a[i].update(d.model_dump())
        save(library(n),a)
@app.post('/import')
def upload(n:str,files:list[UploadFile]):
    with lock:
        check(active()!=dict(action='Captioning',name=n),'Wait until captioning finishes')
        rows=tracks(n)
        texts={Path(f.filename).stem.casefold():f.file.read(100000).decode('utf-8-sig',errors='replace') for f in files if f.filename.lower().endswith('.txt')}
        added=[]; skipped=[]
        for f in files:
            src=Path(f.filename)
            if src.suffix.lower() not in ('.wav','.flac','.mp3','.ogg'): continue
            p=library(n).parent/(uuid.uuid4().hex+src.suffix.lower())
            check(shutil.disk_usage(R).free>(f.size or 0)+5*2**30,'Insufficient disk space')
            with p.open('xb') as out:shutil.copyfileobj(f.file,out)
            try:
                info=sf.info(p)
                check(10<=info.duration<=600 and info.channels<=2,'Expected 10–600 seconds mono/stereo')
                h=hashlib.sha256()
                with p.open('rb') as data:
                    for part in iter(lambda:data.read(2**20),b''):h.update(part)
                check(all(s['sha256']!=h.hexdigest() for s in rows),'Duplicate')
                key=src.stem.casefold()
                raw=texts.get(key,'')
                meta,sep,ly=raw.partition('lyrics:')
                d={k.strip():v.strip() for k,v in (l.split(':',1) for l in meta.splitlines() if ':' in l)}
                caption=texts.get(key+'.caption',d.get('caption',''))
                lyrics=texts.get(key+'.lyrics',ly if sep else ('' if 'caption' in d else raw))
                if d.get('is_instrumental','').lower()=='true':lyrics='[Instrumental]'
                voice=d.get('vocal_description','')
                language=d.get('language','').lower()
                if lyrics.strip()=='[Instrumental]':voice=language=''
                if len(voice)>220:raise ValueError('Vocal description exceeds 220 characters')
                rows.append(dict(name=src.stem,path=str(p),duration=info.duration,sha256=h.hexdigest(),caption=caption.strip(),lyrics=lyrics.strip(),bpm=int(float(d['bpm'])) if d.get('bpm') else None,keyscale=d.get('key',''),language=language,vocal_description=voice,timesignature=d.get('signature','').split('/')[0],role='train'))
                added.append(src.name)
            except Exception as e:
                skipped.append(src.name+' · '+str(e))
                p.unlink(missing_ok=True)
        save(library(n),rows)
        return dict(added=len(added),skipped=skipped)


proc=None
render_job=None
current={}
def external():
    for item in psutil.process_iter(['name','cmdline']):
        args=item.info['cmdline'] or []
        if 'python' not in (item.info['name'] or '').lower() or len(args)<5:continue
        if not args[-4].replace(chr(92),'/').endswith('studio/worker.py'):continue
        try:
            if Path(item.cwd()).resolve()==R:return dict(action=args[-3],name=args[-2])
        except (OSError,psutil.Error):continue
    return {}
def active():
    if proc and proc.poll() is None:return current
    return external()
def idle():
    check(not active(),'GPU job already active. Wait for it to finish.')
    check(shutil.disk_usage(R).free>5*2**30,'Free at least 5 GiB first')
def start(action,n,path=''):
    global proc,current,render_job
    with lock:
        idle()
        current=dict(action=action,name=n)
        with open('logs/studio.txt','w',encoding='utf8') as f:
            proc=subprocess.Popen([sys.executable,'-X','utf8','-u','studio/worker.py',action,n,str(path)],stdout=f,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        render_job=(Path(path),time.time(),proc,action,n) if action in ('Generating','Filtering') else None
        return current
PRESETS={'flash-audiotok-lm':'HoppouAI LM','flash-audiotok-v1':'HoppouAI v1','wannabe-v3':'Wannabe V3'}
SUFFIX={'flash-audiotok-lm':'LM','flash-audiotok-v1':'FlashV1','wannabe-v3':'WannabeV3'}
class Train(BaseModel):
    trim:bool=False
    rotate:bool=False
    balance:Literal['off','voice','language']='off'
    modules:Literal['all','attention','mlp']='all'
    optimizer:Literal['adamw','adam','fused','adamw8bit']='adamw'
    loss_chunk:Literal[128,256,384]=256
    reuse_cache:bool=False
    extended_benchmark:bool=False
    factorization:Literal['lora','adaptive','loha','lokr','dora']='lora'
    ema_decay:float=Field(default=0,ge=0,lt=1)
    loss_target:float=Field(default=0,ge=0,le=30)
    delta:float=Field(default=0,ge=0,le=1)
    dit_delta:float=Field(default=.002,ge=0,le=1)
    sweep:bool=False
    omit_oversize:bool=False
    target:str=Field(default='',pattern='^(lm|dit|both)?$')
    tokenizers:list[str]|None=None
    checkpointing:str=Field(default='full',pattern='^(full|auto)$')
    dit_checkpointing:str=Field(default='full',pattern='^(full|auto)$')
    margin:float=Field(default=2.5,ge=1,le=8)
    dit_margin:float=Field(default=2.5,ge=1,le=8)
    dit_alpha:int|None=Field(default=None,ge=1,le=256)
    dit_merge:bool=True
    dit_patience:int=Field(default=2,ge=0,le=40)
    dit_language:str=Field(default='en',pattern='^[a-z]{2,3}$')
    sample_use_dit:bool=False
    v4:bool=True
    score_share:int=Field(default=0,ge=0,le=100)
    add_dit:bool=False
    dit_epochs:int=Field(default=4,ge=1,le=40)
    dit_rank:int=Field(default=16,ge=1,le=64)
    dit_encoder:str=Field(default='acespec',pattern='^(acespec|ms2|luni)$')
    dit_window:float=Field(default=12.8,ge=4,le=40)
    dit_lr:float=Field(default=.0001,gt=0,le=.01)
    dit_scale:float=Field(default=1,ge=.01,le=2)
    tokenizer:str='flash-audiotok-lm'
    hq:bool=False
    dataset:str
    name:str
    trigger:str=Field(default="",max_length=96)
    epochs:int=Field(default=40,ge=1,le=500)
    rank:int=Field(default=32,ge=1,le=128)
    alpha:int=Field(default=32,ge=1,le=256)
    dropout:float=Field(default=.05,ge=0,lt=1)
    lr:float=Field(default=.00005,gt=0,le=.01)
    accum:int=Field(default=2,ge=1,le=64)
    seed:int=Field(default=42,ge=0,le=2147483647)
    limit:int=Field(default=6144,ge=1024,le=6144)
    patience:int=Field(default=4,ge=0,le=500)
    refit:bool=True
    sample_base:bool=False
    sample_end:bool=False
    sample_every:int=Field(default=0,ge=0,le=500)
    sample_duration:int=Field(default=30,ge=10,le=600)
    sample_seed:int=Field(default=42,ge=0,le=2147483647)
    sample_scale:float=Field(default=.75,gt=0,le=2)
    sample_caption:str=''
    sample_lyrics:str=''
    warmup:float=Field(default=.05,ge=0,le=.5)
    decay:float=Field(default=.01,ge=0,le=1)
    clip:float=Field(default=1,ge=.01,le=10)
    save_every:int=Field(default=2,ge=1,le=500)
    schedule:str=Field(default='cosine',pattern='^(cosine|constant|linear)$')
    lyrics_mode:str=Field(default='full',pattern='^(full|optional|omit)$')
    shorten:float=Field(default=0,ge=0,le=1)
@app.get('/training-options')
def training_options():
    return dict(tokenizers=[dict(id=k,label=v,ready=paths.tokenizer_ready(k),suffix=SUFFIX[k]) for k,v in PRESETS.items()],
                encoder=paths.encoder_ready(),scores=components.ready()['scores'],
                dit=all((R/'models/dit'/f).exists() for f in ('weights.safetensors','config.json','tokenizer/tokenizer.json')),
                lm=(R/'models/lm/config.json').is_file(),benchmark=read(R/'logs/recommendation.json') if (R/'logs/recommendation.json').is_file() else None)

def training_plan(d):
    target=d.target or ('both' if d.add_dit else 'lm')
    lm=target!='dit'
    dit=target!='lm'
    keys=d.tokenizers if d.tokenizers is not None else (list(PRESETS) if d.tokenizer=='all' else [d.tokenizer])
    check(keys and len(set(keys))==len(keys) and all(k in PRESETS for k in keys),'Select distinct audio tokenizers')
    opt=training_options()
    check(all(paths.tokenizer_ready(k) for k in keys),'Selected tokenizer missing. Run Setup.bat.')
    check(not lm or opt['lm'],'Missing Flash LM. Run Setup.bat.')
    check(not dit or opt['dit'],'Missing Flash DiT. Run Setup.bat.')
    check(not dit or d.dit_encoder!='luni' or components.ready()['luni'],'Install Luni in Settings first.')
    check(not dit or d.dit_encoder!='ms2' or components.ready()['ms2'],'Install MS2 in Settings first.')
    check(not ((dit and d.dit_encoder=='acespec') or 'flash-audiotok-lm' in keys) or opt['encoder'],'Missing audio encoder. Run Setup.bat.')
    check(not lm or not d.score_share or opt['scores'],'Install score extraction in Settings first.')
    check(len(d.name)<=43 and name(d.name),'Choose a unique run name up to 43 characters')
    if d.target or d.score_share or dit:d.v4=True
    if d.sweep:d.sample_every=0;d.sample_base=d.sample_end=d.sample_use_dit=False
    if d.hq:
        d.rank=d.alpha=64 if d.v4 else 32
        d.lr=.00005
        d.epochs=40
        d.patience=4
        d.accum=2
        d.limit=6144
        d.dropout=d.warmup=.05
        d.decay=.01
        d.clip=1
        d.schedule='cosine'
        d.lyrics_mode='full'
        d.shorten=.25
        d.save_every=8
        d.refit=True
    if lm:
        check(not d.ema_decay or d.factorization=='lora','EMA requires standard LM LoRA.')
        check(d.optimizer!='adamw8bit' or components.ready()['adam8'],'Install the optional 8-bit optimizer in Settings.')
        check(d.factorization!='dora' or 'studio_mode' in (R/'engine/acemusic/lora.py').read_text('utf8'),'Run Setup.bat before training DoRA.')
        check(d.trigger.strip(),'Enter a trigger phrase')
        if d.sample_every or d.sample_base or d.sample_end:
            check(d.sample_caption.strip() and d.sample_lyrics.strip(),'Enter a sample description and lyrics or choose instrumental')
            d.sample_caption=textfit.clean(d.sample_caption)
            d.sample_lyrics=textfit.clean(d.sample_lyrics)
            size=len(d.sample_caption)+len(d.sample_lyrics)
            check(size<4000,f'Listening preview uses {size}/3999 characters. Shorten the sample only or disable previews.')
        if d.sample_use_dit:check(dit and d.dit_merge,'Combined samples need a merged DiT')
    rows=[dict(s) for s in tracks(d.dataset) if s['role']!='exclude']
    check(any(s['role']=='train' for s in rows),'Select at least one training song')
    for s in rows:
        check(s['caption'].strip() and (s['lyrics'].strip() or (not dit and d.lyrics_mode=='omit')),s['name']+' needs a caption and lyrics or Instrumental')
        check(Path(s['path']).is_file(),s['name']+' is missing')
    try:
        timing=textfit.reviewed(library(d.dataset).parent,analysis_dir(d.dataset),tracks(d.dataset))
        rows,notes=textfit.prepare(rows,timing,d,lm,dit)
        recipes.prepare(rows,d,notes)
        for row in rows:
            for caption in row.get('variants',[])[1:] if lm else []:
                m=textfit.measure(dict(row,caption=caption),d.trigger,d.dit_language)
                check(m['chars']<=4096 and m['lm']+260<d.limit,'Alternative caption too long for '+row['name'])
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from exc
    clip_size=sum(row['duration']*48000*8 for row in rows if 'clip_start' in row)
    required=5+len(keys)*((7 if d.dit_merge else 1) if dit else 0)+len(keys)*(4 if lm else 0)
    required+=int((clip_size*(3 if d.sweep else 1)*len(keys)*(int(lm)+int(dit))+2**30-1)//2**30)
    check(shutil.disk_usage(R).free>required*2**30,f'Allow {required} GiB free for this queue')
    plans=[]
    for k in keys:
        a=d.name+('-'+SUFFIX[k] if len(keys)>1 else '')
        common=dict(d.model_dump(),gpu_at_start=gpu.get('name','Unknown'),text_notes=notes,full_conditioning=True,tokenizer=k,tokenizers=None,add_dit=dit,target=target,trigger=d.trigger.strip())
        if dit:
            config=dict(common,name=a+'-DiT',dit_only=True,rank=d.dit_rank,alpha=d.dit_alpha or d.dit_rank,lr=d.dit_lr,epochs=d.dit_epochs,checkpointing=d.dit_checkpointing,margin=d.dit_margin,refit=False,score_share=0,sample_end=False,sample_every=0,sample_base=False,trigger='')
            plans.append((config,[dict(s,language=s.get('language') or d.dit_language) for s in rows]))
        if lm:
            plans.append((dict(common,name=a,dit_only=False,sample_dit=a+'-DiT' if d.sample_use_dit else ''),rows))
    if d.sweep:
        check(lm and not dit and len(keys)==1 and len(d.name)<=37,'Search requires one LM tokenizer and a name up to 37 characters.')
        check(any(r['role']=='held' for r in rows),'Reserve a validation track for comparable trials.')
        # Up to three epochs, best/latest, resume and temporary optimizer state.
        ranks=2*d.rank+(2*d.rank if d.rank<=64 else d.rank//2)
        required+=max(0,(ranks*40_000_000+2**30-1)//2**30-4)
        check(shutil.disk_usage(R).free>required*2**30,f'Allow {required} GiB free for trials')
        base=plans[0][0]
        plans=[(dict(base,name=d.name+'-T'+str(i),rank=r,alpha=r,lr=lr,epochs=min(3,d.epochs),refit=False,
                     sample_base=False,sample_end=False,sample_every=0,sweep=False),rows)
               for i,(r,lr) in enumerate([(d.rank,d.lr),(d.rank,d.lr/2),(d.rank*2 if d.rank<=64 else d.rank//2,d.lr)],1)]
    for cfg,_ in plans:
        check(not (J/name(cfg['name'])).exists(),cfg['name']+' already exists. Choose a new run name.')
    return plans,required

@app.post('/train/preview')
def preview_train(d:Train):
    plans,space=training_plan(d)
    training=[r for r in plans[0][1] if r['role']=='train']
    stats=dict(minutes=round(sum(r['duration'] for r in training)/60,1),train=len(training),
               captions=len({r['caption'].strip() for r in training}),held=len(plans[0][1])-len(training))
    return dict(stats=stats,free_required=space,notes=plans[0][0]['text_notes'],runs=[dict(exposure=recipes.metrics(c,r,[]),name=c['name'],target='DiT' if c['dit_only'] else 'LM',rank=c['rank'],tokenizer=c['tokenizer'],epochs=c['epochs'],lr=c['lr'],alpha=c.get('alpha') or c['rank'],tracks=len(r)) for c,r in plans])

@app.post('/train')
def train(d:Train):
    with lock:
        plans,_=training_plan(d)
        queued=[]
        created=[]
        try:
            for cfg,rows in plans:
                w=J/cfg['name']
                w.mkdir()
                created.append(w)
                for sub in ['configs','logs','dataset','output']:(w/sub).mkdir()
                save(w/'configs/training.json',cfg)
                save(w/'songs.json',textfit.materialize(rows,w/'dataset'))
                queued.append(w.name)
            enqueue([dict(action='Training',name=a) for a in queued])
        except Exception as error:
            for w in created:
                if w.resolve().parent==J.resolve():shutil.rmtree(w)
            if isinstance(error,ValueError):raise HTTPException(400,str(error)) from error
            raise
        return dict(queued=queued)

@app.post('/benchmark')
def benchmark(d:Train):
    with lock:
        idle()
        check(not queue_state()['pending'],'Wait for queued jobs before benchmarking')
        check(d.target in ('lm','dit','both') and d.tokenizers and len(d.tokenizers)==1,'Benchmark one tokenizer at a time')
        d.sweep=False
        d.name='Test-'+uuid.uuid4().hex[:12]
        d.dit_merge=d.sample_use_dit=d.sample_end=d.sample_base=False
        d.sample_every=d.score_share=0
        plans,_=training_plan(d)
        w=R/'logs'/d.name
        w.mkdir()
        signature=[d.target,d.rank,d.limit,d.accum,d.dit_rank,d.dit_window,d.modules,d.optimizer,d.dit_encoder,d.factorization,d.ema_decay,d.loss_target]
        save(w/'request.json',dict(gpu=gpu.get('name',''),signature=signature,items=[dict(config=c,songs=textfit.materialize(rows,w/c['name'])) for c,rows in plans]))
        return start('Benchmark',d.name,w)


@app.post('/control')
def control(n:str,action:str):
    with lock:
        w=folder(n)
        if read(w/'configs/training.json').get('dit_only') and active()==dict(action='Training',name=n):
            mark=w/'dit/pause'
            check(mark.parent.exists(),'DiT loading')
            if action=='pause':mark.touch()
            elif action=='resume':mark.unlink(missing_ok=True)
            else:check(False,'Invalid control')
            return
        if action=='pause':
            check(active()==dict(action='Training',name=n),'No matching active run')
            set_hold(True)
            (w/'pause').touch()
        elif action=='resume':
            idle()
            (w/'pause').unlink(missing_ok=True)
            answer=start('Training',n,w)
            set_hold(False)
            return answer
        else:check(False,'Invalid control')
@app.post('/components')
def install_component(key:str,noncommercial:bool=False):
    with lock:
        check(key in components.TOOLS,'Unknown component')
        check(key!='vulkan' or vulkan.supported(),'Vulkan FP16 requires a compatible Windows NVIDIA GPU and Vulkan driver.')
        check(key!='scores' or noncommercial,'Confirm non-commercial use for SheetSage2')
        idle()
        q=queue_state()
        check(not q.get('running') and not q['pending'],'Wait for the training queue to finish.')
        check(not components.ready()[key],'Already installed')
        check(shutil.disk_usage(R).free>(6+components.TOOLS[key])*2**30,'Free more disk space before installing.')
        return start('Installing',key)

@app.post('/caption')
def caption(n:str,install:bool=False):
    with lock:
        if install:
            check(shutil.disk_usage(R).free>13*2**30,'Need 13 GiB free including reserve')
            return start('Download',n)
        check(captioner.installed(),'Download captioner first')
        rows=tracks(n)
        root=D/name(n)/('caption-'+uuid.uuid4().hex)
        root.mkdir()
        for i,s in enumerate(rows):
            if not s['caption'].strip() and s['duration']>=20 and s['role']!='exclude':
                p=Path(s['path'])
                os.link(p,root/(str(i)+p.suffix))
        check(any(root.iterdir()),'No uncaptioned tracks of 20 seconds or longer')
        return start('Captioning',n,root)
def tail(p):
    if not p.exists():return ''
    with p.open('rb') as f:
        f.seek(max(0,p.stat().st_size-3500))
        return f.read().decode('utf8','replace')[-2500:]
gpu={}
def telemetry():
    while True:
        try:
            a=subprocess.check_output(['nvidia-smi','--query-gpu=name,memory.used,memory.total,temperature.gpu,utilization.gpu,power.draw','--format=csv,noheader,nounits'],text=True,creationflags=subprocess.CREATE_NO_WINDOW).splitlines()[0].split(', ')
            gpu.update(zip(['name','used','total','temp','util','power'],a))
        except Exception:gpu.clear()
        time.sleep(6)
threading.Thread(target=telemetry,daemon=True).start()
@app.get('/status')
def status(n:str=''):
    available=jobs()
    running=active()
    queue=queue_state()
    live=run_history.active_names(sys.modules[__name__],available,queue,running)
    if n not in available:n=running.get('name') if running.get('name') in live else live[0] if live else ''
    w=folder(n) if n else R
    rows=events(w) if n else []
    tracksfile=w/('dataset/manifest.json' if w==R else 'songs.json')
    cfg=read(w/'configs/training.json') if n else {}
    stem_progress=[]
    for req in R.glob('output/stems/*/request.json'):
        if (req.parent/'complete.json').exists():continue
        info=read(req)
        initial=False
        log=R/'logs/studio.txt'
        if not initial and running.get('action')!='Separating':continue
        matches=re.findall(r'(?:Vocal extraction|Separated) (\d+) %',tail(log))
        if initial and time.time()-log.stat().st_mtime>240:continue
        stem_progress.append(dict(track=info['song']['name'],device=info['device'],model=info.get('method','demucs'),percent=int(matches[-1]) if matches else 0))
    job=render_job
    progress=render_progress.report(job[0],job[1],job[2].poll(),job[3],job[4]) if job else None
    return dict(vulkan_supported=vulkan.supported(),render_progress=progress,components=components.ready(),selected=n,dit_models=[p.parent.parent.name for p in J.glob('*/merged/ready.json')],queue=queue,presets=PRESETS,stem_progress=stem_progress,job=running,last=current,exit=proc.poll() if proc else None,paused=(w/'pause').exists() or (w/'dit/pause').exists(),gpu=gpu,ram=psutil.virtual_memory().percent,free=round(shutil.disk_usage(R).free/2**30,1),jobs=available,live_runs=live,config=cfg,datasets=[p.parent.name for p in D.glob('*/tracks.json')],tracks=len(read(tracksfile)) if n else 0,events=rows[-5000:],captioner=captioner.installed(),download=round(100*captioner.fetched_bytes()/captioner.total_bytes()),log=tail(R/'logs'/('analyzer.txt' if running.get('action')=='Analyzing' and proc is None else 'run.txt' if running.get('action')=='External run' or (not current and w==R) else 'studio.txt')))
@app.get('/files')
def inventory():
    records=[]
    configs={}
    for key,p in files().items():
        cfg={}
        if key.startswith('projects/'):
            run=key.split('/')[1]
            if run not in configs:configs[run]=read(J/run/'configs/training.json')
            cfg=configs[run]
        try:
            stat=p.stat()
            names=set()
            if p.name=='music.wav':
                with os.scandir(p.parent) as entries:
                    names={entry.name for entry in entries if entry.is_file()}
            settings=read(p.parent/'settings.json') if 'settings.json' in names else None
        except FileNotFoundError:continue
        except ValueError:settings=None
        records.append(dict(id=key,size=stat.st_size,date=stat.st_mtime,settings=settings,
            tokenizer=PRESETS.get(cfg.get('tokenizer','flash-audiotok-lm'),'Other'),trigger=cfg.get('trigger',''),
            mp3=[v for v in (0,.5,1.,1.5,'luni') if version_file(p,v,'mp3').name in names],
            filtered=[v for v in (.5,1.,1.5,'luni') if version_file(p,v,'wav').name in names],
            codes='state.npz' in names and bool(settings),retake=(settings or {}).get('dit')!='YuE2' and {'state.npz','audio.f32','events.jsonl','settings.json'}<=names))
    return records
@app.post('/yue2')
def render_codes(id:str,steps:int=16):
    with lock:
        p=files().get(id)
        check(p and p.name=='music.wav' and all((p.parent/k).is_file() for k in ('state.npz','settings.json')), 'Select a saved Flash session.')
        check(components.ready()['yue2'],'Install YuE2 in Settings first.')
        check(not queue_state().get('running') and not queue_state().get('pending'),'Wait for queue to finish.')
        check(steps in (8,12,16,24,32),'Choose 8, 12, 16, 24 or 32 steps.')
        return start('YuE2',str(steps),str(p))

@app.get('/adapters')
def adapters():
    out=[]
    for f in J.glob('*/dit/*.safetensors'):
        w=f.parent.parent
        if not (w/'configs/training.json').exists():continue
        ready=w/'merged/ready.json'
        merged=read(ready) if ready.exists() else {}
        out.append(dict(id=f.relative_to(R).as_posix(),name=w.name,tokenizer=PRESETS.get(read(w/'configs/training.json')['tokenizer']),merged=merged.get('file')==f.name,scale=merged.get('strength'),size=f.stat().st_size))
    return out
@app.get('/dit-file')
def dit_file(id:str):
    check(any(x['id']==id for x in adapters()),'Unknown DiT')
    return FileResponse(R/id,filename=Path(id).name)
FilterLevel=float|Literal['luni']
def version_file(p,v,ext):
    return p.with_name(('luni' if v=='luni' else f'hissy-{v}' if v else 'music')+'.'+ext)

def filtered(p):
    return [v for v in (0.5,1.0,1.5,'luni') if version_file(p,v,'wav').is_file()]

def mp3_levels(p):
    return [v for v in (0,0.5,1.0,1.5,'luni') if version_file(p,v,'mp3').is_file()]

@app.get('/mp3')
def mp3_file(id:str,strength:FilterLevel=0):
    p=files().get(id)
    check(p and p.name=='music.wav' and strength in mp3_levels(p),'MP3 unavailable')
    track=version_file(p,strength,'mp3')
    return FileResponse(track,media_type='audio/mpeg',filename=audio_name(p,strength)+'.mp3')

@app.get('/convert')
def convert_song(id:str,fmt:Literal['mp3','flac'],strength:FilterLevel=0):
    p=files().get(id)
    check(p and p.name=='music.wav' and strength in [0,*filtered(p)],'Unknown audio version')
    if fmt=='mp3' and strength in mp3_levels(p):return mp3_file(id,strength)
    src=version_file(p,strength,'wav')
    check(shutil.disk_usage(R).free>src.stat().st_size*2+2**28,'Free more disk space to convert audio')
    options=dict(subtype='PCM_24') if fmt=='flac' else dict(compression_level=0,bitrate_mode='CONSTANT')
    with tempfile.NamedTemporaryFile(dir=R/'logs',suffix='.'+fmt,delete=False) as handle:
        dest=Path(handle.name)
    try:
        with sf.SoundFile(src) as wav, sf.SoundFile(dest,'w',wav.samplerate,wav.channels,**options) as output:
            for block in wav.blocks(blocksize=65536,dtype='float32'):output.write(block)
        return FileResponse(dest,media_type='audio/flac' if fmt=='flac' else 'audio/mpeg',
                            filename=audio_name(p,strength)+'.'+fmt,background=BackgroundTask(dest.unlink,missing_ok=True))
    except Exception:
        dest.unlink(missing_ok=True)
        raise

@app.get('/filtered')
def filtered_file(id:str,strength:FilterLevel):
    p=files().get(id)
    check(p and p.name=='music.wav' and strength in filtered(p),'Filtered audio unavailable')
    return FileResponse(version_file(p,strength,'wav'))

@app.post('/filter')
def filter_song(id:str,strength:FilterLevel):
    with lock:
        p=files().get(id)
        check(p and p.name=='music.wav' and strength in (0.5,1.,1.5,'luni'),'Choose a generated WAV and a supported strength.')
        check(components.ready()['luni' if strength=='luni' else 'hissyfilter'],'Install the selected filter in Settings first.')
        check(strength not in filtered(p),'This version is already in Library.')
        check(not queue_state().get('running'),'Wait for queue to finish.')
        return start('Filtering',str(strength),str(p))

# Covers use opaque IDs. Never accept a client filesystem path.
COVERS=R/'logs/covers'
def score_sources():
    for root in (J,COVERS):
        titles={}
        for p in root.glob('*/scores/*.abc'):
            if not p.resolve().is_relative_to(root) or p.stat().st_size>64000:continue
            meta=p.with_suffix('.json')
            title=read(meta).get('name') if meta.exists() else None
            folder=p.parents[1]
            if not title or title==p.stem:
                if folder not in titles:
                    songs=folder/'songs.json'
                    titles[folder]={s.get('sha256'):s.get('name') for s in read(songs)} if songs.exists() else {}
                title=titles[folder].get(p.stem)
            yield hashlib.sha256(str(p).encode()).hexdigest(),(title or p.stem),p

@app.get('/scores')
def score_list():
    return [dict(id=k,title=t,source='Cover' if COVERS in p.parents else p.parents[1].name)
            for k,t,p in score_sources()]

@app.get('/score')
def load_score(id:str):
    for k,t,p in score_sources():
        if k==id:return p.read_text('utf-8-sig')
    wav=files().get(id)
    check(wav and wav.name=='music.wav','Refresh the score list')
    saved=wav.parent/'settings.json'
    if saved.exists():
        score=read(saved).get('options',{}).get('score')
        if score:return score
    path=wav.parent/'events.jsonl'
    if path.exists():
        with path.open(encoding='utf8') as stream:
            for line in stream:
                ev=json.loads(line)
                if ev.get('event')=='abc' and ev.get('text'):return ev['text']
    check(False,'This song has no saved score. Extract one with SheetSage2.')

@app.post('/score-extract')
def extract_score(n:str='',i:int=-1,id:str=''):
    with lock:
        check(components.ready()['scores'],'Install SheetSage2 in Settings first.')
        if id:
            p=files().get(id)
            check(p and p.name=='music.wav' and p.resolve().is_relative_to(R/'output'),'Unknown song')
            meta=p.parent/'settings.json'
            data=read(meta) if meta.exists() else {}
            row=dict(name=data.get('song_title') or p.parent.name,lyrics=data.get('options',{}).get('lyrics',''))
        else:
            p=music(n,i)
            row=tracks(n)[i].copy()
        with p.open('rb') as f:key=hashlib.file_digest(f,'sha256').hexdigest()
        w=COVERS/key
        target=w/'scores'/(key+'.abc')
        result=dict(id=hashlib.sha256(str(target).encode()).hexdigest(),duration=round(sf.info(p).duration))
        if target.exists():return dict(cached=True,**result)
        idle()
        w.mkdir(exist_ok=True,parents=True)
        save(w/'songs.json',[dict(row,path=str(p),sha256=key)])
        start('Scoring','Cover-'+key[:12],w)
        return dict(cached=False,**result)

@app.get('/live-audio')
def live_audio(request: str = '', offset: int = 0):
    """Serve committed stereo float32 samples from the active render only."""
    active_job = queue_state().get('running') or {}
    job = active_job.get('request', '')
    headers = {'Cache-Control': 'no-store'}
    if active_job.get('action') != 'Generating' or not re.fullmatch(r'request-[0-9a-f]{32}\.json', job) or active().get('name') != Path(job).stem:
        return JSONResponse({'status': 'idle'}, headers=headers)
    settings = read(R/'logs'/job)
    if not settings.get('live_audio'):
        return JSONResponse({'status': 'idle'}, headers=headers)
    if request and request != job:
        return JSONResponse({'status': 'idle'}, headers=headers)
    if (settings.get('audio_route') != 'flash' or settings.get('lm_base') != 'flash'
        or settings.get('dit') == '@lvw' or settings.get('retake') or settings.get('code_source')):
        return JSONResponse({'status': 'fallback', 'request': job}, headers=headers)
    check(0 <= offset <= 600 * 48000, 'Invalid sample offset')
    folder = R/'output/samples'/('studio-'+Path(job).stem[-10:])
    sources = list(folder.glob('*/audio.f32'))
    if len(sources) == 1 and request:
        with sources[0].open('rb') as pcm:
            pcm.seek(offset * 8)
            chunk = pcm.read(48000 * 8)
        chunk = chunk[:len(chunk)//8*8]
        if chunk:
            headers['X-Audio-Request'] = job
            return Response(chunk, media_type='application/octet-stream', headers=headers)
    return JSONResponse({'status': 'waiting', 'request': job}, headers=headers)

class Render(BaseModel):
    live_audio:bool=False
    vulkan_fp16:bool=False
    audio_memory_gib:float=Field(default=8.5,ge=4,le=24)
    audio_route:Literal['flash','both','yue2']='flash'
    yue_steps:Literal[8,12,16,24,32]=16
    lvw_refine:bool=False
    version_of:str=Field(default='',max_length=500)
    score:str=Field(default='',max_length=64000)
    score_semitones:int=Field(default=0,ge=-12,le=12)
    score_octaves:int=Field(default=0,ge=-2,le=2)
    plan_temp:float=Field(default=1,ge=.05,le=2)
    abc_temp:float=Field(default=.7,ge=.05,le=2)
    song_title:str=Field(default='',max_length=120)
    save_mp3:bool=False
    lm_base:str=Field(default='flash',pattern='^(flash|king-balance|king-diverse)$')
    hissyfilter:FilterLevel=0.0
    dit:str=''
    adapter:str=''
    scale:float=Field(ge=0,le=2)
    plan_caption:str=Field(default="",max_length=2048)
    plan_caption_prompt:StrictBool=False
    caption:str=Field(min_length=1,max_length=3200)
    lyrics:str=Field(max_length=4000)
    duration:int=Field(ge=10,le=600)
    seed:int=Field(ge=0,le=2147483647)
    sampler:str=Field(pattern='^(midpoint|euler|ab3)$')
    steps:int=Field(ge=1,le=100)
    cfg_scale:float=Field(default=1,ge=1,le=1)
    temperature:float=Field(ge=.05,le=2)
    top_k:int=Field(ge=1,le=1000)
    top_p:float=Field(gt=0,le=1)
    penalty:float=Field(ge=1,le=2)
    window:int=Field(ge=0,le=100)
    abc:bool
    language:str=Field(default='',pattern='^([a-z]{2,3})?$')
    keyscale:str=Field(default='',max_length=40)
    timesignature:str=Field(default='',max_length=10)
    bpm:int|None=Field(default=None,ge=1,le=300)
@app.post('/render')
def render(d:Render):
    return render_parts([d])

@app.post('/render-parts')
def render_parts(entries:list[Render]):
    return queue_renders(entries)

class Retake(BaseModel):
    id:str
    seconds:float=Field(ge=0,le=600)
    seed:int=Field(ge=0,le=2147483647)

@app.post('/retake')
def retake(req:Retake):
    inventory=files()
    p=inventory.get(req.id)
    check(p and p.name=='music.wav' and p.resolve().is_relative_to(R/'output/samples'),'Unknown source')
    check(all((p.parent/f).is_file() for f in ('state.npz','events.jsonl','audio.f32','settings.json')),
          'Retake needs the original saved session, including its audio cursor.')
    check(req.seconds<sf.info(p).duration-1,'Leave at least one second to regenerate.')
    meta=read(p.parent/'settings.json')
    opt=meta['options']
    adapter=meta.get('adapter') or {}
    path=''
    if adapter:
        matches=[k for k,v in inventory.items() if v.suffix=='.safetensors' and v.stem==adapter['name']]
        check(len(matches)==1,'Original LM LoRA missing or ambiguous. Restore the original adapter first.')
        path=matches[0]
    data=dict(opt)
    data.update(opt['sampling']['music'])
    data.update(adapter=path,scale=adapter.get('scale',1),seed=req.seed,language=opt.get('language') or '',
                keyscale=opt.get('keyscale') or '',timesignature=opt.get('timesignature') or '',
                song_title=(meta.get('song_title') or meta.get('label') or 'Song')[:90]+f' · Retake {req.seconds:g}s',
                lm_base=meta.get('lm_base','flash'),dit=meta.get('dit',''),save_mp3=meta.get('save_mp3',False),
                hissyfilter=meta.get('hissyfilter',0))
    data.pop('score',None)  # The retained session already contains the plan and score.
    try:song=Render(**data)
    except ValueError:raise HTTPException(400,'This older session has incompatible generation settings.')
    return queue_renders([song],req.model_dump())

class Replay(BaseModel):
    id:str
    dit:str=''
    sampler:Literal['ab3','midpoint','euler']='midpoint'
    steps:int=Field(default=24,ge=1,le=100)
    save_mp3:bool=True
    lvw_refine:bool=False

@app.post('/replay-codes')
def replay_codes(d:Replay):
    with lock:
        p=files().get(d.id)
        check(p and p.name=='music.wav' and (p.parent/'state.npz').is_file(),'Choose a song with saved Flash codes.')
        meta=read(p.parent/'settings.json')
        o=meta['options']
        data={**o,**o['sampling']['music']}
        data.update(song_title=(meta.get('song_title') or 'Song')[:89]+' - New render',version_of=d.id,
                    lm_base=meta.get('lm_base','flash'),scale=0,adapter='',dit=d.dit,lvw_refine=d.lvw_refine,
                    sampler=d.sampler,steps=d.steps,save_mp3=d.save_mp3,score='',abc=False,
                    language=o.get('language') or '',keyscale=o.get('keyscale') or '',timesignature=o.get('timesignature') or '')
        try:song=Render(**data)
        except ValueError:raise HTTPException(400,'Incompatible source settings.')
        return queue_renders([song],code_source=d.id)

def queue_renders(entries,branch=None,code_source=''):
    check(1<=len(entries)<=12,'Queue between 1 and 12 songs at once.')
    checked=set()
    for d in entries:
        d.plan_caption = " ".join(d.plan_caption.split())
        if d.plan_caption or d.plan_caption_prompt:
            check(d.lm_base == 'flash' and d.audio_route != 'yue2',
                  'Plan description override requires the original Flash LM and Flash audio.')
            if str(R/'engine') not in sys.path:
                sys.path.append(str(R/'engine'))
            try:
                from acemusic.options import validate_options
                validate_options(dict(caption=d.caption, lyrics=d.lyrics, plan_caption=d.plan_caption,
                                      plan_caption_prompt=d.plan_caption_prompt))
            except ImportError as error:
                raise HTTPException(400,'Update the Flash engine with Setup.bat before editing plans.') from error
            except ValueError as error:
                raise HTTPException(400,str(error)) from error
        d.score=d.score.strip()
        check(d.score or not (d.score_semitones or d.score_octaves),'Load a score before shifting it.')
        if not d.score:continue
        check(d.lm_base=='flash','Covers require the original Flash LM.')
        key=(d.score,d.score_semitones,d.score_octaves)
        if key not in checked:
            result=subprocess.run([str(R/'.infer/Scripts/python.exe'),'-X','utf8','studio/check_score.py'],
                                  input=json.dumps(key),capture_output=True,text=True,encoding='utf8',timeout=30)
            check(result.returncode==0,result.stdout.strip()[:300] or 'Score validation failed. Check the inference installation.')
            checked.add(key)
    with lock:
        q=queue_state()
        items=[]
        for d in entries:
            check(shutil.disk_usage(R).free>5*2**30,'Free at least 5 GiB first')
            check(not d.version_of or (d.version_of.endswith('/music.wav') and d.version_of in files()),'Unknown version source')
            check(d.lm_base=='flash' or components.ready().get(d.lm_base),'Install the selected King model in Settings first.')
            check(d.lm_base=='flash' or not d.abc,'King models require ABC off.')
            if d.lvw_refine:
                check(d.dit=='@lvw' and d.cfg_scale==1 and components.ready()['lvw_head'],'Use LvW with CFG 1 and install its optional correction.')
            if d.audio_route!='flash':
                check(components.ready()['yue2'],'Install YuE2 in Settings first.')
                check(not branch,'Use a new render for YuE2.')
            if d.audio_route=='yue2':
                check(not d.dit and not d.hissyfilter,'Direct YuE2 uses no Flash DiT or filter.')
            if d.dit=='@lvw':
                check(components.ready()['lvw'],'Install LvW in Settings first.')
                check(d.sampler=='euler' and d.steps==4,'LvW requires 4 Euler steps.')
            elif d.dit:check((J/name(d.dit)/'merged/ready.json').is_file(),'Merged DiT unavailable')
            check(not d.adapter or (d.adapter in files() and d.adapter.endswith('.safetensors')),'Unknown adapter')
            check(len(d.lyrics)+len(d.caption)<4000,'Shorten caption or lyrics')
            check(d.hissyfilter in (0,.5,1.,1.5,'luni'),'Unsupported strength')
            check(not d.hissyfilter or components.ready()['luni' if d.hissyfilter=='luni' else 'hissyfilter'],'Install the selected filter in Settings first.')
            check(d.caption.strip() and d.lyrics.strip(),'Enter a description and lyrics.')
        family=uuid.uuid4().hex if len(entries)>1 else ''
        for d in entries:
            p=R/'logs'/('request-'+uuid.uuid4().hex+'.json')
            payload=dict(d.model_dump(),family=family)
            if code_source:payload['code_source']=code_source
            if branch:payload['retake']=branch
            save(p,payload)
            item=dict(action='Generating',name=p.stem,request=p.name,title=d.song_title.strip() or 'Untitled song',
                      lm=d.lm_base,adapter=Path(d.adapter).stem if d.adapter and d.scale else '',dit=d.dit,
                      duration=d.duration,mp3=d.save_mp3,created=time.time())
            items.append(item)
        q['pending'].extend(items)
        save(Q,q)
        return dict(queued=[j['title'] for j in items],request=items[0]['request'])

@app.get('/stems')
def stems():
    result=[]
    for f in sorted(R.glob('output/stems/*/complete.json'),key=lambda f:-f.stat().st_mtime):
        d=read(f)
        result.append(dict(id=f.parent.name,track=d['song']['name'],seconds=d['seconds'],rate=d['rate'],device=d['device'],model=d['model'],overlap=d.get('overlap')))
    return result
def stemfile(id,k):
    check(k in ('Vocals','Instrumental'),'Invalid stem')
    p=R/'output/stems'/name(id)
    check((p/'complete.json').exists(),'Missing audio')
    return p/(k+'.wav')
@app.get('/stem')
def streamstem(id:str,k:str):
    return FileResponse(stemfile(id,k),media_type='audio/wav')
@app.post('/separate')
def separate(n:str,i:int,device:str,method:str="roformer",overlap:int=4):
    with lock:
        check(components.ready()['stems'],'Install stems in Settings first.')
        idle()
        music(n,i)
        check(device in ('cuda','cpu'),'Choose CPU or CUDA')
        check(method in ('demucs','roformer') and overlap in (2,4,8),'Invalid separation settings')
        song=tracks(n)[i]
        p=R/'output/stems'/uuid.uuid4().hex
        p.mkdir(parents=True)
        save(p/'request.json',dict(song=song,device=device,method=method,overlap=overlap))
        return start('Separating',n,p/'request.json')
@app.post('/addstem')
def addstem(n:str,id:str,k:str):
    with lock:
        check(active()!=dict(action='Captioning',name=n),'Wait for captions')
        p=stemfile(id,k)
        d=read(p.parent/'complete.json')
        rows=tracks(n)
        digest=hashlib.sha256()
        with p.open('rb') as f:
            for chunk in iter(lambda:f.read(2**20),b''):digest.update(chunk)
        check(not any(r['sha256']==digest.hexdigest() for r in rows),'Already in dataset')
        s=d['song']
        s.update(path=str(p),name=s['name']+' · '+k,duration=d['seconds'],role='train',sha256=digest.hexdigest(),caption='')
        if k=='Instrumental':
            s.update(lyrics='[Instrumental]',language='',vocal_description='')
        elif s['lyrics']=='[Instrumental]':s['lyrics']=''
        rows.append(s)
        save(library(n),rows)
        return len(rows)-1
# Serial queue, local workspace only
Q=R/'logs/studio-queue.json'
def queue_state():
    with lock:return read(Q) if Q.exists() else {'hold':False,'pending':[],'history':[]}
def enqueue(entries):
    with lock:
        q=queue_state()
        q['pending'].extend(entries)
        save(Q,q)
def set_hold(value):
    with lock:
        q=queue_state()
        q['hold']=value
        q.pop('reason',None)
        save(Q,q)
@app.post('/queue')
def queue_action(hold:bool):
    set_hold(hold)
@app.post('/queue-song')
def queue_song(request:str,move:Literal['up','remove']):
    with lock:
        q=queue_state()
        pending=q['pending']
        i=next((i for i,j in enumerate(pending) if j['action']=='Generating' and j.get('request')==request),None)
        check(i is not None,'This song is no longer waiting.')
        if move=='remove':pending.pop(i)
        else:
            check(i>0,'Already first in the queue.')
            pending[i-1],pending[i]=pending[i],pending[i-1]
        save(Q,q)

def dispatcher():
    while True:
        time.sleep(4)
        try:
            with lock:
                q=queue_state()
                if active():continue
                if q.get('running'):
                    item=q.pop('running')
                    status=proc.poll() if proc and current.get('name')==item['name'] else None
                    if item['action']=='Training':
                        w=folder(item['name'])
                        if (w/'pause').exists():status='paused'
                        elif status is None:
                            expected='final' if read(w/'configs/training.json')['refit'] and any(s['role']=='held' for s in read(w/'songs.json')) else 'train'
                            status=0 if any(e.get('completed')==expected for e in events(w)) else 'interrupted'
                    elif status is None:
                        status='interrupted'
                    q['history'].append(dict(item,result=status,finished=time.time()))
                    lab.finish(sys.modules[__name__],q,item,status)
                    if status=='interrupted' or status=='paused':q['hold']=True
                    if (R/'logs/studio.txt').exists():shutil.copyfile(R/'logs/studio.txt',R/'logs'/(name(item['name'])+'-last.txt'))
                    save(Q,q)
                if not lab.ready(sys.modules[__name__],q):continue
                item=q['pending'][0]
                path=folder(item['name']) if item['action']=='Training' else R/'logs'/item['request']
                start(item['action'],item['name'],path)
                q['running']=dict(q['pending'].pop(0),started=time.time())
                save(Q,q)
        except Exception as e:
            print('Queue error',repr(e),flush=True)
            set_hold(True)
def analysis_dir(n):
    return R/'studio/analysis'/name(n)
@app.post('/analyze')
def analyze(n:str):
    with lock:
        check(components.ready()['analysis'],'Install analysis in Settings first.')
        idle()
        w=analysis_dir(n)
        rows=[s for s in tracks(n) if s['role']!='exclude' and s['lyrics'].strip() not in ('','[Instrumental]')]
        check(rows,'Enter lyrics first')
        if (w/'songs.json').exists():
            check([(s['sha256'],s['lyrics']) for s in read(w/'songs.json')]==[(s['sha256'],s['lyrics']) for s in rows],'Snapshot changed. Copy to a new dataset to keep your old review.')
        check(not (w/'proposals.json').exists(),'Analysis already completed. Open review.')
        w.mkdir(exist_ok=True,parents=True)
        save(w/'songs.json',rows)
        return start('Analyzing',n,w)
@app.get('/review')
def review(n:str):
    w=analysis_dir(n)
    rows=read(w/'songs.json') if (w/'songs.json').exists() else []
    f=w/'review.json' if (w/'review.json').exists() else w/'proposals.json'
    return dict(progress=read(w/'progress.json') if (w/'progress.json').exists() else None,tracks=[dict(name=s['name'],duration=s['duration']) for s in rows],lines=read(f) if f.exists() else None)
@app.get('/listen')
def listen(n:str,i:int,vocal:bool):
    w=analysis_dir(n)
    rows=read(w/'songs.json')
    check(0<=i<len(rows),'Missing track')
    p=w/f'{i}.wav' if vocal else Path(rows[i]['path'])
    return FileResponse(p)
@app.post('/review')
def save_review(n:str,i:int,lines:list[dict]):
    with lock:
        w=analysis_dir(n)
        a=review(n)
        check(a['lines'] and 0<=i<len(a['lines']),'No analysis')
        check(len(lines)==len(a['lines'][i]),'Invalid line count')
        for d,r in zip(lines,a['lines'][i]):
            check(0<=d['start']<d['end']<=a['tracks'][i]['duration']+.05,'Check the line times')
            check(d['voice'] in ('A','B','?','Both') and d['language'] in ('no','da','en','fi','is','sv','unknown','other'),'Invalid label')
            check(isinstance(d['text'],str) and len(d['text'])<=4000,'Bad lyrics')
            for k in ['voice','language','text','start','end','approved']:r[k]=d[k]
        save(w/'review.json',a['lines'])
@app.post('/review-export')
def export(n:str,target:str):
    with lock:
        a=review(n)
        check(a['lines'],'Analyze first')
        p=library(target)
        check(not p.parent.exists(),'Use a new name')
        rows=read(analysis_dir(n)/'songs.json')
        for s,lines in zip(rows,a['lines']):
            if not lines:continue
            corrected=[];section=None
            for line in lines:
                if line['section'] and section!=line['section']:
                    section=line['section']
                    corrected.append('['+section+']')
                corrected.append(line['text'])
            if all(l['approved'] for l in lines):
                s['lyrics']='\n'.join(corrected)
                codes={l['language'] for l in lines}-{'unknown','other'}
                if len(codes)==1:s['language']=codes.pop()
                else:s['language']=''
                s['vocal_description']=''
                if len({l['voice'] for l in lines}-{'?'})>1 or any(l['voice']=='Both' for l in lines):
                    s['vocal_description']='Alternating or layered vocals'
        check(any(ls and all(l['approved'] for l in ls) for ls in a['lines']),'Approve all lyrics of at least one track first')
        p.parent.mkdir()
        save(p,rows)
        save(p.parent/'timeline.json',a['lines'])
        return dict(dataset=target)


run_history.register(sys.modules[__name__],'training.json')
lab.register(sys.modules[__name__],'training.json')
if __name__=='__main__':
    startup=queue_state()
    if startup.pop('shutdown_at',None) or startup.get('night',{}).get('shutdown'):
        startup.setdefault('night',{})['shutdown']=False
        save(Q,startup)
    threading.Thread(target=dispatcher,daemon=True).start()
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=port,access_log=False)
