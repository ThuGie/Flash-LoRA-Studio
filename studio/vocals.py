from pathlib import Path
import sys,types,torch,yaml,hashlib
def load(device):
    vendor=Path(__file__).parent/'roformer'
    sys.path.insert(0,str(vendor))
    # Load just the BS-RoFormer architecture, without unrelated ONNX runtimes.
    for mod in ['audio_separator','audio_separator.separator','audio_separator.separator.uvr_lib_v5']:
        m=types.ModuleType(mod)
        m.__path__=[str(vendor.joinpath(*mod.split('.')))]
        sys.modules[mod]=m
    from rotary_embedding_torch import RotaryEmbedding
    from audio_separator.separator.uvr_lib_v5.roformer.bs_roformer import BSRoformer
    stem='model_bs_roformer_ep_317_sdr_12.9755'
    config=Path('models/roformer')/(stem+'.yaml')
    weights=Path('models/roformer')/(stem+'.ckpt')
    for p,digest in [(config,'2bfdd16c656bd9519aba757cc4f8834b7ede675eb1e00ec4772d74ae1c41af7f'),(weights,'5b84f37e8d444c8cb30c79d77f613a41c05868ff9c9ac6c7049c00aefae115aa')]:
        h=hashlib.sha256()
        with p.open('rb') as f:
            for block in iter(lambda:f.read(2**22),b''): h.update(block)
        if h.hexdigest()!=digest:raise ValueError('Unexpected model digest '+str(p))
    spec=yaml.full_load(config.read_text('utf8'))
    model=BSRoformer(**spec['model'])
    model.load_state_dict(torch.load(weights,map_location='cpu',weights_only=True))
    for layer in model.modules():
        if isinstance(layer, RotaryEmbedding):layer.cache_if_possible=False
    return model.eval().to(device)
@torch.inference_mode()
def extract(x,device,overlap=4,model=None):
    if model is None:model=load(device)
    n=x.shape[-1]
    frame=352800
    hop=frame//overlap
    edge=frame//2
    padded=torch.nn.functional.pad(x,(edge,edge+hop),mode='reflect')
    total=torch.zeros_like(padded)
    weight=torch.zeros(padded.size(-1))
    window=torch.hann_window(frame)
    for start in range(0,n+1,hop):
        part=padded[:,start:start+frame].unsqueeze(0).to(device)
        y=model(part).reshape(2,-1).cpu()
        assert y.shape[-1]==frame and y.isfinite().all()
        total[:,start:start+frame]+=y*window
        weight[start:start+frame]+=window
        print('Vocal extraction',round(100*min(n,start+hop)/n),'%',flush=True)
    return total[:,edge:edge+n]/weight[edge:edge+n]
