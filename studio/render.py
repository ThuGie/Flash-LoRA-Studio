import os,sys,json
from pathlib import Path
from types import SimpleNamespace
os.environ.setdefault('ACEMUSIC_AUDIO_VRAM_GIB','8.5')
os.environ.update(ACEMUSIC_LOW_VRAM='1',ACEMUSIC_ENCODER_BITS='0')
from acemusic import generate,lora
req=json.loads(Path(sys.argv[1]).read_text('utf8'))
route=req.pop('audio_route','flash')
live_audio=req.pop('live_audio',False)
vulkan_fp16=req.pop('vulkan_fp16',False)
memory_gib=req.pop('audio_memory_gib',8.5)
os.environ['ACEMUSIC_AUDIO_VRAM_GIB']=str(memory_gib)
yue_steps=req.pop('yue_steps',16)
source=req.pop('code_source','')
refine=req.pop('lvw_refine',False)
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
if refine:
    if dit!='@lvw' or req.get('cfg_scale')!=1 or req.get('steps')!=4 or req.get('sampler')!='euler':
        raise ValueError('LvW correction requires LvW, Euler, four steps and CFG 1.')
    if 'FLASH_STUDIO_LVW_HEAD' not in Path('engine/acemusic/backend/pytorch/dit.py').read_text('utf8'):
        raise RuntimeError('Run Setup.bat to update Flash before using the LvW correction.')
    os.environ['FLASH_STUDIO_LVW_HEAD']=str(Path('models/lvw-correction/refine.safetensors').resolve())
else:
    os.environ.pop('FLASH_STUDIO_LVW_HEAD',None)
streaming=bool(live_audio and route=='flash' and lm_base=='flash' and dit!='@lvw' and not branch and not source)
if live_audio and not streaming:
    print('Live audio is unavailable for this workflow. Rendering the complete song.',flush=True)
import vulkan
use_vulkan=bool(vulkan_fp16 and vulkan.settings_allowed(route,lm_base,dit,score=bool(req.get('score')),
                                                      retake=bool(branch),codes=bool(source))
                and vulkan.ready() and vulkan.supported())
if vulkan_fp16 and not use_vulkan:
    print('Vulkan FP16 is unavailable for this workflow. Using Transformers FP16.',flush=True)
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
opts=generate.validate_options(dict(**req,music=True,fixed_window=True,streaming=streaming))
request=Path(sys.argv[1])
scheduled=request.name.startswith('sample-')
label=request.parents[1].name+' - '+request.stem[7:] if scheduled else ''
folder=Path('output/samples')/((request.parents[1].name+'-'+request.stem) if scheduled else 'studio-'+request.stem[-10:])
before=set(folder.glob('*/music.wav'))
if branch and not os.environ.get('FLASH_RESTORE'):
    original_path=Path(branch['id']).resolve()
    if original_path.name!='music.wav' or not original_path.is_relative_to(Path('output/samples').resolve()):
        raise ValueError('Invalid retake source')
    metadata=json.loads((original_path.parent/'settings.json').read_text('utf8'))
    if (metadata.get('adapter') or {}).get('sha256')!=(info or {}).get('sha256'):
        raise ValueError('The original LM adapter has changed')
    original=generate.Session.restore(original_path.parents[1],original_path.parent.name)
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
sys.argv=['generate','--models',str(models.resolve()),'--backend','pytorch','--lm-backend','transformers','--staged','--lm-device','cuda','--audio-device','cuda','--caption',opts['caption'],'--out',str(folder)]
if not streaming:sys.argv.append('--whole-song')
if use_vulkan:vulkan.configure(sys.argv,models)

if source:
    saved=Path(source).with_name('settings.json')
    if saved.is_file():info=json.loads(saved.read_text('utf8')).get('adapter')
    import code_render
    code_render.restore_codes(generate,source,opts)
if route=='yue2':
    import code_render
    codes=code_render.install_codes_only(generate,opts)
generate.main()
targets=[codes.directory/'music.wav'] if route=='yue2' else set(folder.glob('*/music.wav'))-before
for wav in targets:
    (wav.parent/'settings.json').write_text(json.dumps(dict(live_audio=live_audio,live_audio_effective=streaming,vulkan_fp16=vulkan_fp16,audio_memory_gib=memory_gib,audio_route=route,yue_steps=yue_steps,code_source=source,lvw_refine=refine,label=label,family=family,version_of=version_of,retake=branch,hissyfilter=postfilter,song_title=song_title,save_mp3=save_mp3,lm_base=lm_base,dit=dit,options=opts,adapter=info,backend='pytorch',lm_backend='cpp' if use_vulkan else 'transformers',lm_dtype='float16',staged=True),indent=2,ensure_ascii=False,default=str),'utf8')

    if scheduled:request.with_suffix('.done').write_text(str(wav.resolve()),'utf8')
