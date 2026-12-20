"""Paired, isolated LoRA speed tests. No optimizer state is reused by training."""
import json, os, sys, subprocess, statistics, math
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def read(p):return json.loads(p.read_text('utf8'))
def save(p,d):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(d,indent=2,ensure_ascii=False),'utf8')
    tmp.replace(p)

def trial(root,target,cfg,songs,mode,margin):
    folder=root/(target+'-'+mode+'-'+str(margin)+'-'+str(cfg.get('loss_chunk',256))+'-'+str(int(cfg.get('reuse_cache',False))))
    folder.mkdir()
    env=os.environ.copy()
    if target=='LM':
        for name in ('configs','logs','dataset','scores'):(folder/name).mkdir()
        save(folder/'configs/training.json',dict(cfg,checkpointing=mode,margin=margin,score_share=0))
        save(folder/'songs.json',songs)
        env['FLASH_RUN']=str(folder)
        args=['scripts/train_lm.py','checkpoint-bench']
        source=folder/'logs/events.jsonl'
    else:
        save(folder/'config.json',dict(cfg,checkpointing=mode,margin=margin,model_dir=str(ROOT/'models'),songs=songs,window=round(cfg['dit_window']*25),keep_best=True,val_every=1,save_every=1,benchmark_steps=14,epochs=max(14,cfg['epochs'])))
        args=['scripts/benchmark.py',str(folder),'dit']
        source=folder/'progress.jsonl'
    print('Testing',target,mode,margin,'GiB',flush=True)
    with (folder/'trial.log').open('w',encoding='utf8') as f:
        subprocess.run([sys.executable,'-X','utf8','-u',*args],check=True,env=env,stdout=f,stderr=subprocess.STDOUT)
    events=[json.loads(line) for line in source.read_text('utf8').splitlines()]
    steps=[e for e in events if e.get('bench') or e.get('t')=='bench']
    times=[e['seconds'] for e in steps[(1 if target=='LM' else 4):]]
    if not times or any(e.get('retry') or e.get('overflow') for e in events):raise RuntimeError('No stable timing')
    loss=[e['loss'] for e in steps]
    if not all(math.isfinite(x) for x in times+loss):raise RuntimeError('Nonfinite results')
    return dict(target=target,mode=mode,margin=margin,loss_chunk=cfg.get('loss_chunk',256),reuse_cache=cfg.get('reuse_cache',False),median=statistics.median(times),slowest=max(times),reserved=max(e.get('reserved',0) for e in steps),seconds=round(statistics.mean(times),3),peak=round(max(e['peak'] for e in steps),2),loss=loss)

def choose(rows):
    if not rows or rows[0]['mode']!='full':raise ValueError('Missing full baseline')
    base=rows[0]
    valid=[r for r in rows if len(r['loss'])==len(base['loss']) and all(abs(x-y)<=.005*max(1,abs(y)) for x,y in zip(r['loss'],base['loss']))]
    fastest=min(valid,key=lambda r:r['seconds'])
    return fastest if fastest['seconds']<base['seconds']*.97 else base

def run(root):
    request=read(root/'request.json')
    results=[]
    for item in request['items']:
        cfg=item['config']
        target='DiT' if cfg['dit_only'] else 'LM'
        songs=sorted([s for s in item['songs'] if s['role']=='train'],key=lambda x:x['duration'])
        if len(songs)>5:songs=[songs[round(i*(len(songs)-1)/4)] for i in range(5)]
        measured=[]
        for mode,margin in [('full',2.5),('auto',2.5),('auto',1.25)]:
            try:measured.append(trial(root,target,cfg,songs,mode,margin))
            except Exception as exc:
                print('Trial failed',target,mode,exc,flush=True)
                if mode=='full':raise RuntimeError('Baseline failed. Check trial.log and lower the rank or sequence limit.') from exc
        if target=='LM' and cfg.get('extended_benchmark'):
            winner=choose(measured)
            for chunk,reuse in [(256,True),(128,True),(384,True),(256,False)]:
                if (chunk,reuse)==(cfg.get('loss_chunk',256),cfg.get('reuse_cache',False)):continue
                if chunk==384 and winner['reserved']>winner['peak']+2:continue
                try:
                    measured.append(trial(root,target,dict(cfg,loss_chunk=chunk,reuse_cache=reuse),songs,winner['mode'],winner['margin']))
                except Exception as exc:print('Rejected LM trial',chunk,reuse,exc,flush=True)
        save(root/(target+'.json'),measured)
        results.append(choose(measured))
    save(ROOT/'logs/recommendation.json',dict(results=results,gpu=request['gpu'],dataset=cfg['dataset'],tokenizer=cfg['tokenizer'],signature=request['signature']))
    print('Measured recommendations',results,flush=True)

if __name__=='__main__':
    os.chdir(ROOT)
    folder=Path(sys.argv[1])
    if len(sys.argv)>2:
        sys.path.insert(0,str(ROOT/'trainer-v4'))
        import torch
        from backend import train_dit,memory
        torch.set_num_threads(5)
        memory.MARGIN=int(read(folder/'config.json')['margin']*2**30)
        train_dit.main(folder)
    else:run(folder)
