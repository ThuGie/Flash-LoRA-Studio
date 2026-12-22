"""Optional local tools. Only fixed component IDs are accepted."""
from pathlib import Path
import hashlib, json, os, subprocess, sys, urllib.request
ROOT=Path(__file__).resolve().parents[1]
import flash_tools,king,variants
import yue_render,vulkan
LVW_HEAD='models/lvw-correction/refine.safetensors'
LVW_HASH='a01563fb564647b7f5eba1f2b045bbb672a87254fc95ef7947cd5149d4dacf20'
TOOLS={'vulkan':vulkan.SIZE_GIB,'adam8':.4,'lvw_head':.001,'yue2':8.5,'luni':.27,'lvw':5.88,**dict.fromkeys(king.PINS,3.9),'ms2':.17,'hissyfilter':.001,'stems':1,'analysis':2.3,'scores':3}
STEM='models/roformer/model_bs_roformer_ep_317_sdr_12.9755'
DEMUCS='models/demucs/torchaudio/models/hdemucs_high_trained.pt'
MMS='models/analysis/checkpoints/model.pt'
SCORE=ROOT/'trainer-v4/vendor/SheetSage2Refined'
PACKAGES={'audio-separator':'0.49.1','beartype':'0.23.1','einops':'0.8.2','rotary-embedding-torch':'0.6.5'}

def ready():
    def matches(path,size):
        try:return (ROOT/path).stat().st_size==size
        except OSError:return False
    stems=matches(DEMUCS,334697255) and matches(STEM+'.ckpt',639331213) and (ROOT/(STEM+'.yaml')).is_file() and all(
        (ROOT/'studio/roformer'/name.replace('-','_')/'__init__.py').is_file() for name in PACKAGES)
    analysis=stems and matches(MMS,1262047414) and matches('models/analysis/speaker.onnx',29596979) and matches('models/analysis/sherpa-onnx-reverb-diarization-v1/model.int8.onnx',2416155)
    try:
        pins=json.loads((SCORE/'installed.json').read_text('utf8'))
        scores=bool(pins) and matches(SCORE/'model/sheetsage2/model.safetensors',2708194940) and all((SCORE/key).is_file() for key in pins)
    except (OSError,ValueError):scores=False
    return dict(vulkan=vulkan.ready(),adam8=(ROOT/'models/optimizer-runtime/checked').is_file(),lvw_head=matches(LVW_HEAD,2736) and hashlib.sha256((ROOT/LVW_HEAD).read_bytes()).hexdigest()==LVW_HASH,yue2=yue_render.ready(),luni=variants.ready("luni"),lvw=variants.ready("lvw"),stems=stems,analysis=analysis,scores=scores,**{k:flash_tools.installed(k) for k in flash_tools.PINS},**{k:king.ready(k) for k in king.PINS})

def fetch(name,path,url,digest,*,offset=0,total=0):
    def report(stage,n,limit):
        print('INSTALL_PROGRESS',json.dumps(dict(stage=stage,file=str(path),done=offset+n,total=total or limit)),flush=True)
    p=ROOT/path
    p.parent.mkdir(parents=True,exist_ok=True)
    h=hashlib.sha256()
    if p.exists():
        report('Checking existing file',0,p.stat().st_size)
        with p.open('rb') as f:
            while data:=f.read(2**20):h.update(data)
        if h.hexdigest()==digest:return
    h=hashlib.sha256()
    tmp=p.with_suffix('.part')
    print('Downloading',name,flush=True)
    with urllib.request.urlopen(url,timeout=180) as src,tmp.open('wb') as out:
        limit=int(src.headers.get('Content-Length') or 0)
        report('Downloading',0,limit)
        while data:=src.read(2**20):
            h.update(data)
            out.write(data)
            if out.tell()%(16*2**20)==0:report('Downloading',out.tell(),limit)
        report('Verifying checksum',out.tell(),limit)
    if h.hexdigest()!=digest:raise ValueError(name+' checksum mismatch')
    tmp.replace(p)
    print('Verified',name,flush=True)

def install(key):
    if key not in TOOLS:raise ValueError('Unknown component')
    os.chdir(ROOT)
    if key=='adam8':
        target=ROOT/'models/optimizer-runtime'
        subprocess.run(['uv','pip','install','--python',sys.executable,'--target',str(target),'--no-deps','bitsandbytes==0.48.2'],check=True)
        sys.path.insert(0,str(target))
        import torch,bitsandbytes as bnb
        x=torch.nn.Parameter(torch.ones(8192,device='cuda'))
        opt=bnb.optim.AdamW8bit([x],lr=.001)
        x.grad=torch.ones_like(x)
        opt.step()
        if not x.isfinite().all() or x.mean()>=1:raise RuntimeError('8-bit optimizer check failed')
        (target/'checked').touch()
    elif key=='lvw_head':
        fetch('LvW residual',LVW_HEAD,'https://huggingface.co/Lucasgitguy-co/LvW-Music-f4/resolve/24c7e75e125dee386f2a41caba28099d787d6ab9/refine.safetensors',LVW_HASH)
    elif key=='yue2':yue_render.install(fetch)
    elif key in variants.PINS:variants.install(key,fetch)
    elif key in king.PINS:king.install(key,fetch)
    elif key in flash_tools.PINS:
        flash_tools.download(key,fetch)
    elif key=='scores':
        sys.path.insert(0,str(ROOT/'trainer-v4'))
        from backend import scores
        print('Downloading and checking SheetSage2',flush=True)
        scores.fetch()
        if not scores.installed():raise RuntimeError('Score files incomplete')
    else:
        if not ready()['stems']:
            print('Installing audio libraries',flush=True)
            subprocess.run(['uv','pip','install','--python',sys.executable,'--target','studio/roformer','--no-deps',*[n+'=='+v for n,v in PACKAGES.items()]],check=True)
            print('Downloading and checking BS-RoFormer',flush=True)
            subprocess.run([sys.executable,'-X','utf8','scripts/roformer.py'],check=True)
            fetch('HDemucs',DEMUCS,'https://download.pytorch.org/torchaudio/models/hdemucs_high_trained.pt','a004b2790d73ffeaa535db458a1a79b539dfdbafbccc31f275d07e632ebd7816')
            import vocals
            vocals.load('cpu')
        if key=='analysis':
            print('Checking speaker and segmentation models',flush=True)
            subprocess.run([sys.executable,'-X','utf8','scripts/setup_analysis.py'],check=True)
            fetch('MMS alignment',MMS,'https://dl.fbaipublicfiles.com/mms/torchaudio/ctc_alignment_mling_uroman/model.pt','20ef12963ab4924bef49ac4fc7f58ad5da2ee43b2c11bc8c853c9b90ecdbc680')
    if not ready()[key]:raise RuntimeError('Missing files after installation')
    print('Installed',key,flush=True)

if __name__=='__main__':install(sys.argv[1])
