"""Run under the inference environment with the Studio-patched Flash checkout."""
import tempfile
from pathlib import Path
import torch
from safetensors.torch import save_file
from acemusic import lora
from lm_options import Options

def check(mode):
    torch.manual_seed(4)
    cfg=dict(rank=8,factorization=mode)
    opt=Options(cfg)
    params={}
    key='0/linear_attn/in_proj_qkv'
    base=torch.nn.Linear(32,48,bias=False).requires_grad_(False)
    layer=opt.layer(base,key,params,8,.5,0)
    x=torch.randn(5,32)
    torch.testing.assert_close(layer(x),base(x))
    optimizer=torch.optim.AdamW(params.values(),lr=.01)
    for _ in range(4):
        optimizer.zero_grad()
        layer(x).square().mean().backward()
        opt.observe()
        optimizer.step()
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'test.safetensors'
        save_file(opt.export(params),path,metadata={'alpha':'4','studio_mode':mode})
        lora.configure(path,1.,'flash')
        pairs=lora.read('flash','pt')
        name,pair=next(iter(pairs.items()))
        merged=pair.torch_weight(name,base.weight)
        torch.testing.assert_close(layer(x),x@merged.T)
        assert not torch.equal(merged,base.weight)
    print(mode,'passed')

if __name__=='__main__':
    for mode in ('lora','loha','lokr','adaptive','dora'):
        check(mode)
