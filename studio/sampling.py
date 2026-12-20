"""Release the CUDA process before each scheduled sample. Reuse completed renders."""
from pathlib import Path
import json,sys,os,subprocess
def training(w,execute):
    os.environ['FLASH_RUN']=str(w)
    cfg=json.loads((w/'configs/training.json').read_text('utf8'))
    songs=json.loads((w/'songs.json').read_text('utf8'))
    refit=cfg['refit'] and any(s['role']=='held' for s in songs)
    pause=w/'pause'
    def sample(label,adapter=None):
        target=w/'logs'/('sample-'+label+'.json')
        done=target.with_suffix('.done')
        if done.exists() and Path(done.read_text('utf8')).is_file():return
        settings=dict(caption=cfg['sample_caption'],lyrics=cfg['sample_lyrics'],seed=cfg['sample_seed'],duration=cfg['sample_duration'],scale=cfg['sample_scale'] if adapter else 0,adapter=str(adapter or ''),sampler='midpoint',steps=16,cfg_scale=1,temperature=1,top_k=100,top_p=.95,penalty=1.2,window=50,abc=False)
        if cfg.get('sample_dit') and adapter:
            settings['dit']=cfg['sample_dit']
        target.write_text(json.dumps(settings,ensure_ascii=False),'utf8')
        print('Rendering',label,flush=True)
        try:
            execute('.infer','studio/render.py',str(target))
            if done.exists():
                import recipes
                stats=recipes.listen(Path(done.read_text('utf8')))
                target.with_suffix('.metrics').write_text(json.dumps(stats),'utf8')
        except subprocess.CalledProcessError as e:
            print('Sample failed, continuing training',label,e,flush=True)
            (w/'logs'/'sample-errors.txt').open('a').write(label+' failed'+chr(10))
    if cfg.get('sample_base'):sample('baseline')
    for phase in (['train','final'] if refit else ['train']):
        pending=w/'pending-sample.json'
        while not pause.exists():
            if pending.exists():
                item=json.loads(pending.read_text())
                sample(item['label'],item['adapter'])
                pending.unlink()
                if pause.exists():return
            try:execute('.venv','scripts/train_lm.py',phase)
            except subprocess.CalledProcessError as e:
                if e.returncode==23 and pending.exists():continue
                raise
            break
        if pause.exists():return
    if cfg.get('sample_end'):
        suffix='final' if refit else 'latest'
        sample('finished',w/'output'/f'{w.name}-{suffix}.safetensors')
