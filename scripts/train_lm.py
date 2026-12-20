from pathlib import Path
import os,sys,hashlib,json,random,math,time,shutil,subprocess
R=Path(__file__).resolve().parents[1]
work=Path(os.environ['FLASH_RUN'])
os.chdir(work)
custom=work!=R
cfg=json.loads(Path('configs/training.json').read_text('utf8'))
seed=cfg.get('seed',42)
trigger=cfg['trigger']
alpha=cfg.get('alpha',cfg['rank'])
acc=cfg.get('accum',2)
v4=True
sys.path.insert(0,str(R/'trainer-v4'))
import torch,numpy as np,soundfile as sf
from backend import train as t,lora,flash_lm
torch.set_num_threads(6)
# Turing has no native FlashAttention GQA. Expand KV for efficient SDPA.
from transformers.integrations import sdpa_attention
sdpa_attention.use_gqa_in_sdpa=lambda *args,**kwargs: False
torch.manual_seed(seed)
def report(**kw):
    line=json.dumps(dict(time=time.time(),**kw))
    print(line,flush=True)
    with open('logs/events.jsonl','a') as f: print(line,file=f)
class Run:
    def emit(self,event,**kw):
        report(event=event,**kw)
        if event=='skip': raise RuntimeError(kw)
    def stop_requested(self): return False
songs=json.loads(Path('songs.json').read_text('utf8'))
assert len(songs)==len({s['sha256'] for s in songs})>=1
manifest=json.dumps(songs,indent=2,ensure_ascii=False)
Path('dataset/manifest.json').write_text(manifest,'utf8')
kind=cfg.get('tokenizer','flash-audiotok-lm')
report(tokenizer=kind)
codes=t.prepare(Run(),songs,kind,R/'models/lm')
for s,c in zip(songs,codes):
    assert 0<=min(c)<=max(c)<32768 and len(set(c))>1 and abs(len(c)/25-s['duration'])<12,s['name']
report(tokens=sum(map(len,codes)),peak=torch.cuda.max_memory_allocated()/2**30)
if sys.argv[1]=='prepare': sys.exit()
phase=sys.argv[1]

rank=cfg['rank']
tok,model,layout=flash_lm.load_lm(R/'models/lm','cuda',torch.float16)
first=flash_lm.music_token_range(tok)
memory=None
if v4:
    from backend import memory as mm
    mm.MARGIN=int(cfg.get('margin',2.5)*2**30)
    memory=mm.Checkpointing(len(layout),cfg.get('checkpointing','full'))
if cfg.get('modules','all')!='all':
    lora.TARGETS=tuple(k for k in lora.TARGETS if k.startswith('mlp.')==(cfg['modules']=='mlp'))
import lm_options
extras=lm_options.Options(cfg)
kwargs={'memory':memory} if memory else {}
if extras.mode!='lora':kwargs['factory']=extras.layer
params=lora.add_lora(model,layout,rank,alpha,cfg.get('dropout',.05),**kwargs)
assert all(p.dtype==torch.float32 for p in params.values())
opt=lm_options.optimizer(cfg,params)
scaler=torch.amp.GradScaler('cuda',init_scale=32)
sheets={}
if v4 and cfg.get('score_share'):
    from backend import score_text
    for i,s in enumerate(songs):
        p=work/'scores'/(s['sha256']+'.abc')
        if not p.exists():continue
        abc=p.read_text('utf8')
        if score_text.problem(abc):continue
        bpm=score_text.facts(abc).get('bpm')
        if bpm and s.get('bpm') and abs(float(bpm)/float(s['bpm'])-1)>.04:
            report(song=s['name'],eligible=False,tempo_mismatch=bpm)
            continue
        length=len(t.encode(tok,first,s,[],trigger+', ','full',random.Random(seed),abc)[0])
        if length<=cfg['limit']*.6:sheets[i]=abc
        report(song=s['name'],score_tokens=length,eligible=i in sheets)
    report(eligible_scores=len(sheets))
    if not any(i in sheets and s['role']=='train' for i,s in enumerate(songs)):raise ValueError('No eligible training scores')
    manifest+=json.dumps(sheets,sort_keys=True)
def example(i,e,limit):
    s,c=songs[i],codes[i]
    if s.get('variants'):s=dict(s,caption=s['variants'][e%len(s['variants'])])
    rng=random.Random(seed+e*100+i)
    if custom and s['lyrics']!='[Instrumental]' and (cfg['lyrics_mode']=='omit' or (cfg['lyrics_mode']=='optional' and e>0 and rng.random()<.25)):
        s=dict(s,lyrics='[Vocals] ...')
    if custom and s['role']!='held' and rng.random()<cfg['shorten']:
        s=dict(s,caption=t.short_caption(s['caption'],rng))
    enc=lambda row,a:t.encode(tok,first,row,a,trigger+', ','full',rng)
    if i in sheets and (s['role']!='held' or phase=='final') and rng.random()*100<cfg['score_share']:
        ids,kinds=t.encode(tok,first,s,c,trigger+', ','full',rng,sheets[i])
        if kinds[:limit].count('music')>250:
            report(scored=i,epoch=e+1,music_tokens=kinds[:limit].count('music'))
            return ids[:limit],kinds[:limit]
    ids,kinds=enc(s,c)
    if len(ids)>limit:
        # Keep excerpts free of unsynchronized lyrics.
        row=dict(s,lyrics='[Instrumental]' if s['lyrics']=='[Instrumental]' else '[Vocal excerpt] ...',caption=s['caption'][:200])
        n=limit-len(enc(row,[])[0])-8
        assert n>250
        start=int((len(c)-n)*((e+i)%4)/3)
        ids,kinds=enc(row,c[start:start+n])
    assert len(ids)<=limit
    if not custom and phase!='bench': assert kinds.count('music')==len(c), 'Increase sequence limit for full song'
    return ids,kinds
heard=[]
kept=[]
def update(batch,e,limit,force_full=False):
    kept.clear();heard.clear()
    if memory and memory.auto and not force_full:
        state_cpu=torch.get_rng_state()
        state_cuda=torch.cuda.get_rng_state()
    lora.set_training(model,True)
    for attempt in range(6):
        kept.clear();heard.clear()
        opt.zero_grad(set_to_none=True)
        losses=[]
        for i in batch:
            if not cfg.get('reuse_cache'):torch.cuda.empty_cache()
            ids,kinds=example(i,e,limit)
            heard.append(kinds.count('music')/25)
            if memory:
                kept.append((len(ids),memory.plan(len(ids),force_full)))
            retry=False
            try:
                r=t.loss_parts(model,ids,kinds,True,scaler=scaler,chunk=cfg.get('loss_chunk',256))
            except torch.OutOfMemoryError:
                if not memory or not memory.auto or force_full:raise
                model.loop_injection.write=None
                retry=True
            if retry:
                memory.failed()
                opt.zero_grad(set_to_none=True)
                torch.cuda.empty_cache()
                torch.set_rng_state(state_cpu)
                torch.cuda.set_rng_state(state_cuda)
                report(retry='full',batch=batch)
                return update(batch,e,limit,True)
            if memory:memory.done()
            assert all(math.isfinite(x) for x in r.values()),r
            losses.append(r['music'])
        scaler.unscale_(opt)
        for p in params.values():
            if p.grad is not None:p.grad.div_(len(batch))
        norm=torch.nn.utils.clip_grad_norm_(params.values(),cfg.get('clip',1.))
        if torch.isfinite(norm):
            extras.observe()
            scaler.step(opt)
            extras.after(params,float(np.mean(losses)))
            scaler.update()
            assert torch.stack([p.isfinite().all() for p in params.values()]).all()
            return np.mean(losses),float(norm)
        scaler.update()
        report(overflow=True,scale=scaler.get_scale())
    raise ArithmeticError('No finite gradients')
def save(p,e,shadow=False):
    tmp=p.with_suffix('.tmp')
    lora.save_lora(extras.export(params,shadow),tmp,dict(rank=rank,alpha=alpha,epoch=e,trigger=trigger,tokenizer=kind,studio_mode=extras.mode,ema=shadow))
    tmp.replace(p)
if phase=='probe':
    lora.set_training(model,False)
    with torch.no_grad():
        losses=[float(t.loss_parts(model,*example(i,0,cfg['limit']))['music']) for i in range(len(songs))]
    Path('result.json').write_text(json.dumps(dict(tokenizer=kind,tracks=len(losses),music_loss=float(np.mean(losses)),peak=round(torch.cuda.max_memory_allocated()/2**30,2))),'utf8')
    sys.exit()
if phase=='checkpoint-bench':
    assert v4
    sizes=sorted((len(example(i,0,cfg['limit'])[0]),i) for i,s in enumerate(songs) if s['role']=='train')
    print(sizes,flush=True)
    for step in range(5):
        batch=[sizes[(step*acc+j)%len(sizes)][1] for j in range(min(acc,len(sizes)))]
        torch.cuda.synchronize()
        then=time.perf_counter()
        loss,norm=update(batch,0,cfg['limit'])
        torch.cuda.synchronize()
        report(bench=True,step=step,seconds=time.perf_counter()-then,loss=loss,norm=norm,kept=kept,
            peak=memory.peak/2**30,reserved=memory.reserved/2**30)
    sys.exit()
final=phase=='final'
assert phase in ('pilot','train','final')
train=[i for i,s in enumerate(songs) if final or s['role']=='train']
held=[i for i in range(len(songs)) if i not in train]
folder=Path('checkpoints')/('final' if final else 'validation')
folder.mkdir(parents=True,exist_ok=True)
state=folder/'resume.pt'
out=Path('output')
bestpath=out/(work.name+'-best.safetensors')
epochs=cfg['epochs']
if final:
    from safetensors import safe_open
    with safe_open(bestpath,framework='pt') as f: epochs=int(f.metadata()['epoch'])
if cfg.get('balance','off')!='off':
    groups={}
    for i in train:groups.setdefault(songs[i]['group'],[]).append(i)
    longest=max(map(len,groups.values()))
    train=[ids[j%len(ids)] for ids in groups.values() for j in range(longest)]
total=math.ceil(len(train)/acc)*epochs
warm=max(1 if custom else 3,round(cfg.get('warmup',.05)*total))
def factor(step):
    x=step/total
    fall={'constant':1,'linear':1-.9*x,'cosine':.55+.45*math.cos(math.pi*x)}
    return min(1,(step+1)/warm)*fall[cfg.get('schedule','cosine')]
sched=torch.optim.lr_scheduler.LambdaLR(opt,factor)
key=hashlib.sha256((manifest+str(cfg)+str(epochs)).encode()).hexdigest()
start_epoch=best_epoch=0
best=float('inf')
if state.exists():
    data=torch.load(state,map_location='cpu',weights_only=True)
    assert data['key']==key,'Data/config changed. Archive prior checkpoint folder first.'
    params.load_state_dict(data['params'])
    extras.restore(data.get('extras',{}))
    opt.load_state_dict(data['opt'])
    sched.load_state_dict(data['sched'])
    scaler.load_state_dict(data['scale'])
    torch.set_rng_state(data['cpu'])
    torch.cuda.set_rng_state(data['cuda'])
    start_epoch,best,best_epoch=data['progress']
    del data
    report(resumed=start_epoch)
for e in range(start_epoch,min(3,epochs) if phase=='pilot' else epochs):
    if shutil.disk_usage(work).free<5*2**30:raise RuntimeError('Less than 5 GiB free. Free disk space and resume.')
    if held and cfg.get('patience',4) and e-best_epoch>=cfg.get('patience',4):break
    order=random.Random(seed+e).sample(train,len(train))
    results=[]
    for j in range(0,len(order),acc):
        then=time.time()
        opt.param_groups[0]['lr']*=extras.multiplier()
        loss,norm=update(order[j:j+acc],e,cfg['limit'])
        results.append(loss)
        report(draws=len(heard),heard=sum(heard),kept=kept,lr=opt.param_groups[0]['lr'],phase=phase,epoch=e+1,step=sched.last_epoch+1,total=total,loss=loss,norm=norm,seconds=time.time()-then,peak=torch.cuda.max_memory_allocated()/2**30,reserved=torch.cuda.max_memory_reserved()/2**30)
        sched.step()
    lora.set_training(model,False)
    torch.cuda.empty_cache()
    with torch.no_grad():
        val=[t.loss_parts(model,*example(i,0,cfg['limit']))['music'] for i in held]
    if held:
        score=float(np.mean(val))
        assert math.isfinite(score)
        if score<best-cfg.get('delta',0):
            best,best_epoch=score,e+1
            save(bestpath,e+1)
    report(epoch=e+1,train=np.mean(results),held=val,best_epoch=best_epoch)
    if (e+1)%cfg.get('save_every',2)==0 or (not custom and e==2) or e+1==epochs:save(folder/f'e{e+1:02}.safetensors',e+1)
    tmp=state.with_suffix('.tmp')
    torch.save(dict(extras=extras.state(),key=key,params=params.state_dict(),opt=opt.state_dict(),sched=sched.state_dict(),scale=scaler.state_dict(),cpu=torch.get_rng_state(),cuda=torch.cuda.get_rng_state(),progress=(e+1,best,best_epoch)),tmp)
    tmp.replace(state)
    if custom:
        save(out/(work.name+'-latest.safetensors'),e+1)
        if extras.avg:save(out/(work.name+'-ema.safetensors'),e+1,True)
        interval=cfg.get('sample_every',0)
        if interval and (e+1)%interval==0 and not (e+1==epochs and cfg.get('sample_end') and (final or not held or not cfg['refit'])):
            label=f'{phase}-epoch-{e+1:03}'
            artifact=folder/f'e{e+1:02}.safetensors'
            if not artifact.exists():save(artifact,e+1)
            Path('pending-sample.json').write_text(json.dumps(dict(label=label,adapter=str(artifact.resolve()))))
            report(sampling=label)
            sys.exit(23)
        if Path('pause').exists():
            report(paused=e+1)
            sys.exit()
if final:save(out/(work.name+'-final.safetensors'),epochs)
report(completed=phase)
