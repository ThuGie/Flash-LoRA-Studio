"""Local Studio tools. All user selections resolve against current inventory."""
import json,os,sys,shutil,time,hashlib,subprocess,struct,uuid,re,urllib.request,concurrent.futures,datetime
from pathlib import Path
from fastapi import HTTPException
from pydantic import BaseModel,Field
import recipes
from components import king,variants,flash_tools

def check(ok,msg):
    if not ok:raise HTTPException(400,msg)

def header(p):
    with p.open('rb') as f:
        n=int.from_bytes(f.read(8),'little')
        check(0<n<8_000_000,'Invalid tensor header')
        return json.loads(f.read(n))

def inspect(p):
    h=header(p)
    meta=h.pop('__metadata__',{})
    pairs=[k[:-2] for k in h if k.endswith('/A')]
    valid=bool(pairs) and len(pairs)*2==len(h) and all(k+'/B' in h and len(h[k+'/A']['shape'])==len(h[k+'/B']['shape'])==2 and h[k+'/A']['shape'][0]==h[k+'/B']['shape'][1]==int(meta.get('rank',0)) for k in pairs)
    return dict(target=meta.get('target','LM' if valid else 'unknown'),native_pairs=valid,
                modules=len(pairs),layers=sorted({k.split('/')[0] for k in pairs}),metadata=meta)

class Mix(BaseModel):
    left:str
    right:str
    name:str
    a:float=Field(ge=0,le=2)
    b:float=Field(ge=0,le=2)

class Profile(BaseModel):
    id:str
    favorite:bool=False
    stars:int=Field(ge=0,le=5,default=0)
    playlist:str=Field(max_length=100,default='')
    tags:str=Field(max_length=200,default='')

def register(s,config):
    app=s.app
    R=s.R
    log=R/'logs'
    index=log/'music-index.json'
    def read(p):return s.read(p) if p.exists() else {}
    def idle():
        check(not s.active() and not any(s.queue_state().get(k) for k in ('pending','running')),'Wait until the queue is empty.')
    @app.get('/lab/music')
    def music():return read(index)
    @app.post('/lab/music')
    def store(d:Profile):
        with s.lock:
            check(d.id in s.files() and d.id.endswith('/music.wav'),'Song unavailable')
            entries=read(index);entries[d.id]=d.model_dump();s.save(index,entries)
    @app.get('/lab/audit')
    def audit(n:str):
        rows=s.tracks(n)
        for i in range(len(rows)):s.music(n,i)
        output=list(recipes.audit(rows))
        analysis=s.review(n)
        if analysis['lines']:
            from collections import Counter
            for row,entry in zip(rows,output):
                pairs=[lines for track,lines in zip(analysis['tracks'],analysis['lines']) if track['name']==row['name'] and abs(track['duration']-row['duration'])<.1]
                if len(pairs)!=1:continue
                lines=pairs[0]
                voices={x.get('voice') for x in lines} & {'A','B'}
                languages=Counter(x['language'] for x in lines if x.get('language') not in ('unknown','',None))
                if languages and entry['language']=='unknown':entry['language']=languages.most_common(1)[0][0]
                if len(voices)==2 and entry['voice']=='unknown':entry['voice']='duet'
                if lines and sum(x.get('match',1)<.4 for x in lines)>len(lines)/3:entry['flags'].append('review lyric alignment')
        return output
    @app.post('/lab/captions')
    def captions(n:str,i:int,values:list[str],voice:str='',language:str='',sha:str=''):
        with s.lock:
            rows=s.tracks(n)
            check(0<=i<len(rows) and len(values)<=10 and all(0<len(x.strip())<=1200 for x in values),'Enter up to ten descriptions of 1–1,200 characters.')
            check(rows[i]['sha256']==sha,'Dataset changed. Scan again.')
            check(voice in ('male','female','duet','instrumental','unknown','') and re.fullmatch(r'[a-z]{2,3}|unknown|',language),'Use a two or three letter language code.')
            rows[i].update(alternatives=values,voice_group=voice,language_group=language)
            s.save(s.library(n),rows)
    @app.get('/lab/report')
    def summary(n:str):
        w=s.folder(n);c=read(w/'configs'/config)
        rows=read(w/'dataset/manifest.json' if w==R else w/'songs.json')
        check(rows and all(k in c for k in ('epochs','rank','lr')),'No training snapshot available for this run.')
        events=s.events(w)
        result=recipes.report(c,rows,events)
        result['samples']=[]
        for p in (w/'logs').glob('sample-*.done'):
            wav=Path(p.read_text('utf8'))
            if wav.is_file() and wav.is_relative_to(R/'output/samples'):
                result['samples'].append(dict(metrics=read(p.with_suffix('.metrics')),label=p.stem,id=wav.relative_to(R).as_posix()))
        result['hardware']=c.get('gpu_at_start','Unknown')
        result['recipe']={k:v for k,v in c.items() if k in s.Train.model_fields and k not in ('name','dataset','trigger','sample_caption','sample_lyrics','sample_dit','text_notes')}
        result['recipe'].update(tokenizers=[c.get('tokenizer','wannabe-v3')],target='dit' if c.get('dit_only') else 'lm')
        result['samples'].sort(key=lambda row:row['label'])
        result['trials']=[]
        prefix=re.fullmatch(r'(.+)-T[123]',n)
        if prefix:
            for j in (1,2,3):
                trial=prefix[1]+'-T'+str(j)
                if trial not in s.jobs():continue
                x=s.folder(trial)
                settings=read(x/'configs'/config)
                scores=[sum(e['held'])/len(e['held']) for e in s.events(x) if e.get('held') and isinstance(e['held'],list)]
                if scores:result['trials'].append(dict(name=trial,rank=settings['rank'],lr=settings['lr'],loss=min(scores)))
            result['trials'].sort(key=lambda row:row['loss'])
        return result
    @app.get('/lab/inspect')
    def details(id:str):
        known=set(s.files())|{v['id'] for v in s.adapters()}
        check(id in known and id.endswith('.safetensors') and (R/id).resolve().is_relative_to(R),'Unknown adapter')
        return inspect(R/id)
    @app.post('/lab/mix')
    def mix(d:Mix):
        with s.lock:
            idle()
            check(d.a+d.b and d.left!=d.right,'Choose two different LM adapters and a positive weight.')
            paths=[]
            for key in (d.left,d.right):
                p=s.files().get(key)
                check(p and p.resolve().is_relative_to(R) and p.suffix=='.safetensors' and inspect(p)['native_pairs'],'Choose native Flash LM adapters.')
                paths.append(p)
            check(shutil.disk_usage(R).free>sum(p.stat().st_size for p in paths)+2**30,'Free more disk space.')
            dest=R/'output/mixes'/(s.name(d.name)+'.safetensors')
            dest.parent.mkdir(exist_ok=True,parents=True)
            check(not dest.exists(),'That mix already exists')
            proc=subprocess.run([str(R/'.infer/Scripts/python.exe'),'studio/blend.py',*map(str,paths),str(dest),str(d.a),str(d.b)],capture_output=True,text=True)
            check(proc.returncode==0,'Incompatible module names, rank, shape or dtype. '+proc.stderr[-240:])
            return dest.name
    @app.post('/lab/job')
    def job(key:str,action:str,when:float=0):
        with s.lock:
            q=s.queue_state();items=q['pending']
            pending=next((x for x in items if x['name']==key),None)
            if action in ('retry','copy'):
                old=next((x for x in reversed(q['history']) if x['name']==key),None) or pending
                check(old and (action=='copy' or old.get('result')!=0),'No matching job')
                if old['action']=='Generating':
                    p=log/old['request']
                    check(p.is_file(),'Original request missing')
                    d=read(p)
                    if d.get('retake'):return s.retake(s.Retake(**d['retake']))
                    return s.render(s.Render(**d))
                check(old['action']=='Training','Unsupported job')
                w=s.folder(key)
                check(w!=R,'Legacy runs cannot be retried or duplicated.')
                if action=='copy':
                    cfg=read(w/'configs'/config)
                    cfg.setdefault('tokenizer','wannabe-v3')
                    cfg.setdefault('dit_only',False)
                    cfg.update(name='Copy-'+uuid.uuid4().hex[:10],target='dit' if cfg['dit_only'] else 'lm',add_dit=False,tokenizers=[cfg['tokenizer']],sample_use_dit=False)
                    return s.train(s.Train(**cfg))
                check(not pending and (q.get('running') or {}).get('name')!=key and (s.active() or {}).get('name')!=key,'Already queued')
                check(not (w/'merged').exists(),'Output already exists. Duplicate this job instead.')
                for p in (w/'pause',w/'dit/pause'):p.unlink(missing_ok=True)
                items.append(dict(action='Training',name=key))
            else:
                check(pending,'Queue changed. Refresh first.')
                i=items.index(pending)
                if action=='remove':items.pop(i)
                elif action in ('up','down'):items.insert(max(0,i+(-1 if action=='up' else 1)),items.pop(i))
                elif action=='time':
                    check(0<=when<time.time()+366*86400,'Choose a time within one year')
                    pending['after']=when
                else:check(False,'Unknown action')
            s.save(s.Q,q)
    @app.post('/lab/night')
    def night(retry:bool,reserve:int,shutdown:bool):
        with s.lock:
            check(5<=reserve<=500,'Leave at least 5 GiB')
            q=s.queue_state()
            check(not shutdown or q['pending'] or q.get('running'),'Queue work before arming shutdown.')
            q.pop('shutdown_at',None)
            q['night']=dict(retry=retry,reserve=reserve,shutdown=shutdown)
            s.save(s.Q,q)
    def candidates():
        for key in ('king-balance','king-diverse','luni','lvw','ms2','hissyfilter'):
            paths=([king.weights(key)] if key in king.PINS else
                   [variants.location(key)/part for part in variants.PINS[key]] if key in variants.PINS else
                   [R/'models'/flash_tools.PINS[key]['folder']/part for part in flash_tools.PINS[key]['files']])
            yield key,[p for p in paths if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(R/'models')]
        for w in s.J.iterdir():
            if w.is_dir() and w.resolve().parent==s.J and w.name in s.jobs():
                for label,pat in [('epoch weights','checkpoints/*/e*.safetensors'),('resume state','checkpoints/*/resume.pt')]:
                    yield w.name+' · '+label,[p for p in w.glob(pat) if p.is_file() and p.resolve().is_relative_to(w)]
        for label,folder,ext in [('Audio token cache',s.paths.TOKEN_CACHE,'*.npz'),('Training latent cache',s.paths.LATENT_CACHE,'*.npy')]:
            yield label,[p for p in folder.rglob(ext) if p.is_file() and p.resolve().is_relative_to(R/'trainer-v4/data/cache')]
        yield 'Partial model downloads',[p for p in (R/'models').rglob('*.part') if p.is_file() and p.resolve().is_relative_to(R/'models')]
    @app.get('/lab/space')
    def space():
        def size(files):return sum(p.stat().st_size for p in files if p.is_file() and not p.is_symlink())
        return dict(free=shutil.disk_usage(R).free,areas={k:size((R/k).rglob('*')) for k in ('models','projects','studio/library','output','logs','trainer-v4/vendor','trainer-v4/data/cache')},
                    groups={k:size(v) for k,v in candidates() if v})
    @app.post('/lab/clean')
    def clean(key:str,expected:int):
        with s.lock:
            idle()
            paths=dict(candidates()).get(key)
            check(paths and sum(p.stat().st_size for p in paths)==expected,'Inventory changed. Scan again.')
            for p in paths:
                check(not p.is_symlink() and p.resolve()==p.absolute() and p.is_relative_to(R),'Unsafe cleanup path')
            for p in paths:p.unlink()
            return len(paths)
    @app.get('/lab/discover')
    def discover():
        found=set()
        for kind in ('adapter','finetune'):
            url='https://huggingface.co/api/models?sort=lastModified&limit=40&filter=base_model:'+kind+':ACE-Music/ACE-Music-V1-Flash'
            try:
                with urllib.request.urlopen(url,timeout=8) as response:
                    for m in json.load(response):
                        if re.fullmatch(r'[A-Za-z0-9._-]+/[A-Za-z0-9._-]+',m['id']):found.add(m['id'])
            except (OSError,ValueError,KeyError):continue
        return sorted(found)
    @app.get('/lab/models')
    def models():
        catalog={k:('longyu1315/'+k+'-preview',v[0]) for k,v in king.PINS.items()}
        catalog.update({k:(v['repo'],v['revision']) for k,v in flash_tools.PINS.items()})
        for k,parts in variants.PINS.items():
            url=next(v[0] for v in parts.values() if 'huggingface.co/' in v[0])
            catalog[k]=url.split('huggingface.co/')[1].split('/resolve/')[0],url.split('/resolve/')[1].split('/')[0]
        def fetch(k):
            repo,pin=catalog[k]
            try:
                with urllib.request.urlopen('https://huggingface.co/api/models/'+repo,timeout=8) as f:latest=json.load(f)['sha']
            except Exception:latest=''
            return dict(key=k,repo=repo,pin=pin,latest=latest)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:return list(pool.map(fetch,catalog))
    @app.post('/lab/version')
    def version(action:str,expected:str=''):
        with s.lock:
            def git(*args):
                p=subprocess.run(['git','-C',str(R),*args],capture_output=True,text=True,timeout=90)
                check(not p.returncode,p.stderr[-300:] or 'Git failed')
                return p.stdout.strip()
            check((R/'.git').exists(),'This is a custom installation. Use a clean Git clone for one-click updates.')
            check(git('remote','get-url','origin').removesuffix('.git').lower()=='https://github.com/thugie/flash-lora-studio','Only official HTTPS clones can update.')
            idle()
            head=git('rev-parse','HEAD')
            backup=log/'studio-version.json'
            if action=='check':
                git('fetch','origin','main')
                previous=read(backup)
                return dict(head=head,latest=git('rev-parse','FETCH_HEAD'),changes=git('log','--oneline','-15','HEAD..FETCH_HEAD'),previous=previous.get('before') if head==previous.get('after') else None)
            check(not git('status','--porcelain','--untracked-files=no'),'Save local modifications first.')
            check(action in ('update','rollback'),'Invalid action')
            if action=='update':
                check(expected==git('rev-parse','FETCH_HEAD') and git('branch','--show-current') in ('main',''),'Check again from main or a rollback.')
                check(head!=expected or not git('branch','--show-current'),'Already up to date.')
                git('merge-base','--is-ancestor',head,expected)
                git('switch','main')
                git('merge','--ff-only',expected)
                s.save(backup,dict(before=head,after=expected))
            else:
                prior=read(backup)
                check(head==prior.get('after') and expected==prior.get('before'),'No matching local backup')
                git('switch','--detach',prior['before'])
            s.set_hold(True)
            return git('rev-parse','HEAD')

    @app.post('/lab/probe')
    def probe(d:s.Train):
        with s.lock:
            idle()
            d.target='lm';d.shorten=0;d.rotate=False;d.balance='off';d.dit_merge=d.sample_base=d.sample_end=d.sample_use_dit=d.refit=False
            d.sample_every=d.score_share=0
            d.sweep=False
            d.name='Probe-'+uuid.uuid4().hex[:12]
            d.tokenizers=[k for k in s.PRESETS if s.paths.tokenizer_ready(k)]
            check(len(d.tokenizers)>1,'Install two or more tokenizers first.')
            d.tokenizers=d.tokenizers[:1]
            plans,_=s.training_plan(d)
            cfg,rows=plans[0]
            cfg.update(shorten=0,rotate=False)
            w=log/d.name
            w.mkdir()
            for sub in ('configs','logs','dataset'):(w/sub).mkdir()
            rows=[r for r in rows if r['role']=='train'][:3]
            s.save(w/'songs.json',s.textfit.materialize(rows,w/'dataset'))
            s.save(w/'configs'/config,cfg)
            s.save(w/'probe.json',dict(config=config,keys=[k for k in s.PRESETS if s.paths.tokenizer_ready(k)]))
            return s.start('Tokenizing',w.name,w)
    @app.get('/lab/probe')
    def probe_results():
        return read(log/'token-results.json')
    @app.post('/lab/precision')
    def precision():
        with s.lock:
            idle()
            code="import torch,json;g=torch.cuda.get_device_properties(0);print(json.dumps(dict(name=g.name,cuda=torch.version.cuda,total=round(g.total_memory/2**30,1),bf16=g.major>=8 and torch.cuda.is_bf16_supported())))"
            p=subprocess.run([str(R/'.venv/Scripts/python.exe'),'-c',code],capture_output=True,text=True,timeout=60)
            check(p.returncode==0,'CUDA unavailable. Check Setup and the NVIDIA driver.')
            data=json.loads(p.stdout)
            return dict(data,advice='Start with full checkpointing, then benchmark adaptive.' if data['total']<12 else 'Benchmark adaptive checkpointing on your longest track.')
    @app.post('/lab/speed')
    def speed():
        with s.lock:
            idle()
            args=dict(caption='Acoustic pop, close vocal, acoustic guitar',lyrics='[Verse]\nFollow the river home tonight',duration=15,
                      seed=42,scale=0,steps=16,cfg_scale=1,sampler='midpoint',temperature=1,top_k=100,top_p=.95,penalty=1.2,window=50,abc=False)
            entries=[s.Render(**args,song_title='Speed test · Flash')]
            if s.components.ready()['lvw']:
                entries.append(s.Render(**dict(args,dit='@lvw',steps=4,sampler='euler'),song_title='Speed test · LvW'))
            return s.render_parts(entries)

def finish(s,q,item,status):
    night=q.get('night',{})
    if status!=0:
        night['shutdown']=False
        if status not in ('paused','interrupted') and not list((s.R/'output/samples'/('studio-'+item['name'][-10:])).glob('*/music.wav')) and night.get('retry') and not item.get('retried') and item['action']=='Generating':
            q['pending'].insert(0,dict(item,retried=True))
        elif night.get('retry'):q['hold']=True
    if not q['pending'] and not q['hold'] and status==0 and night.get('shutdown'):
        night['shutdown']=False
        q['shutdown_at']=time.time()+120

def ready(s,q):
    if q.get('shutdown_at'):
        if q['pending'] or q['hold']:
            q.pop('shutdown_at')
            s.save(s.Q,q)
        elif time.time()>=q['shutdown_at']:
            q.pop('shutdown_at')
            s.save(s.Q,q)
            subprocess.run(['shutdown.exe','/s','/t','0'],check=True)
    if q['hold'] or not q['pending']:return False
    if shutil.disk_usage(s.R).free<q.get('night',{}).get('reserve',5)*2**30:
        q['hold']=True
        q['reason']='Disk reserve reached'
        s.save(s.Q,q)
        return False
    return q['pending'][0].get('after',0)<=time.time()
