import sys,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'trainer-v4'))
from backend import paths
os.environ['HF_HUB_DISABLE_XET']='1'
from huggingface_hub import snapshot_download
snapshot_download(paths.CODE_REPO,revision=paths.CODE_REVISION,local_dir=paths.CODE_DIR,allow_patterns=['wannabe_tokenizer/**','README.md','LICENSE*'])
for k in ('flash-audiotok-v1','wannabe-v3'):
    d=paths.TOKENIZERS[k]
    snapshot_download(d['repo'],revision=d['revision'],local_dir=d['folder'],allow_patterns=[d['weights']]+d['extra'])
    assert paths.tokenizer_ready(k),k
    print(k,'ready',flush=True)
# Turing does not support native BF16 autocast.
for module,x in [('encoder','mono24'),('quantizer','self')]:
    p=paths.CODE_DIR/'wannabe_tokenizer'/(module+'.py')
    src=p.read_text('utf8')
    old=f'enabled={x}.device.type == "cuda",'
    fix=old[:-1]+' and torch.cuda.get_device_capability()[0]>=8,'
    if old in src:p.write_text(src.replace(old,fix),'utf8')
    assert fix in p.read_text('utf8')
