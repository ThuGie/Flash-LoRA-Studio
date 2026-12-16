from pathlib import Path
import urllib.request,hashlib
folder=Path('models/roformer')
folder.mkdir(exist_ok=True,parents=True)
base='https://github.com/nomadkaraoke/python-audio-separator/releases/download/model-configs/'
for ext,digest in [('yaml','2bfdd16c656bd9519aba757cc4f8834b7ede675eb1e00ec4772d74ae1c41af7f'),('ckpt','5b84f37e8d444c8cb30c79d77f613a41c05868ff9c9ac6c7049c00aefae115aa')]:
    p=folder/('model_bs_roformer_ep_317_sdr_12.9755.'+ext)
    if p.exists() and hashlib.sha256(p.read_bytes()).hexdigest()==digest:continue
    tmp=p.with_suffix('.part')
    h=hashlib.sha256()
    with urllib.request.urlopen(base+p.name,timeout=240) as res,tmp.open('wb') as out:
        while b:=res.read(2**20):
            h.update(b)
            out.write(b)
    if h.hexdigest()!=digest:raise ValueError('Checksum mismatch '+p.name)
    tmp.replace(p)
