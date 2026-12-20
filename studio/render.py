import os,sys,json
from pathlib import Path
from types import SimpleNamespace
os.environ.setdefault('ACEMUSIC_AUDIO_VRAM_GIB','8.5')
os.environ.update(ACEMUSIC_LOW_VRAM='1',ACEMUSIC_ENCODER_BITS='0')
from acemusic import generate,lora
req=json.loads(Path(sys.argv[1]).read_text('utf8'))
family=req.pop('family','')
version_of=req.pop('version_of','')
branch=req.pop('retake',None)
song_title=req.pop('song_title','').strip()
save_mp3=req.pop('save_mp3',False)
postfilter=req.pop('hissyfilter',0)
dit=req.pop('dit','')
models=Path('models')
if dit and dit!='@lvw':
    assert Path(dit).name==dit and dit not in ('.','..')
    models=Path('projects')/dit/'merged'
    assert (models/'ready.json').is_file()
lm_base=req.pop('lm_base','flash')
if lm_base!='flash' or dit=='@lvw':
    import king
    model_view=king.assemble(lm_base,models,dit=='@lvw')
    models=Path(model_view.name)
    print('Using',lm_base,flush=True)
adapter=req.pop('adapter')
scale=req.pop('scale')
info=lora.configure(Path(adapter).resolve() if adapter and scale else None,scale,'flash')
req['sampling']={'music':{k:req.pop(k) for k in ('temperature','top_k','top_p','penalty','window')}}
req['sampling']['plan']={'temperature':req.pop('plan_temp',1)}
req['sampling']['abc']={'temperature':req.pop('abc_temp',.7)}
opts=generate.validate_options(dict(**req,music=True,fixed_window=True,streaming=False))
request=Path(sys.argv[1])
scheduled=request.name.startswith('sample-')
label=request.parents[1].name+' - '+request.stem[7:] if scheduled else ''
folder=Path('output/samples')/((request.parents[1].name+'-'+request.stem) if scheduled else 'studio-'+request.stem[-10:])
before=set(folder.glob('*/music.wav'))
if branch and not os.environ.get('FLASH_RESTORE'):
    source=Path(branch['id']).resolve()
    if source.name!='music.wav' or not source.is_relative_to(Path('output/samples').resolve()):
        raise ValueError('Invalid retake source')
    metadata=json.loads((source.parent/'settings.json').read_text('utf8'))
    if (metadata.get('adapter') or {}).get('sha256')!=(info or {}).get('sha256'):
        raise ValueError('The original LM adapter has changed')
    original=generate.Session.restore(source.parents[1],source.parent.name)
    if original.status!='complete':raise ValueError('Only completed sessions can be retaken')
    folder.mkdir(parents=True,exist_ok=True)
    version=original.fork(folder.resolve(),branch['seed'],branch['seconds'])
    opts=version.options
    generate.Session=lambda root,options:version
    print('Retake from',branch['seconds'],'seconds',flush=True)
if os.environ.get('FLASH_RESTORE'):
    key=os.environ['FLASH_RESTORE']
    restored=generate.Session.restore(folder.resolve(),key)
    if branch and restored.options['seed']==branch['seed']:opts=restored.options
    assert restored.state['lm_complete'] and restored.options==opts and restored.status=='failed'
    generate.Session=lambda root,options:restored
def validated(_):return opts
generate.validate_options=validated
sys.argv=['generate','--models',str(models.resolve()),'--backend','pytorch','--lm-backend','transformers','--staged','--lm-device','cuda','--audio-device','cuda','--whole-song','--caption',opts['caption'],'--out',str(folder)]
generate.main()
for wav in set(folder.glob('*/music.wav'))-before:
    (wav.parent/'settings.json').write_text(json.dumps(dict(label=label,family=family,version_of=version_of,retake=branch,hissyfilter=postfilter,song_title=song_title,save_mp3=save_mp3,lm_base=lm_base,dit=dit,options=opts,adapter=info,backend='pytorch',lm_backend='transformers',lm_dtype='float16',staged=True),indent=2,ensure_ascii=False,default=str),'utf8')

    if scheduled:request.with_suffix('.done').write_text(str(wav.resolve()),'utf8')
