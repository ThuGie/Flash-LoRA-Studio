"""Combine native LM low-rank updates by concatenating factors, without touching base weights."""
from pathlib import Path
import sys
import numpy as np
from safetensors import safe_open
from safetensors.numpy import save_file

def mix(left,right,dest,a,b):
    with safe_open(left,framework='np') as x,safe_open(right,framework='np') as y:
        if set(x.keys())!=set(y.keys()):raise ValueError('Different target modules')
        u,v=x.metadata(),y.metadata()
        rank=int(u['rank'])+int(v['rank'])
        if rank>256:raise ValueError('Combined rank exceeds 256')
        factors=[amount*float(meta.get('alpha',meta['rank']))/int(meta['rank']) for amount,meta in [(a,u),(b,v)]]
        tensors={}
        for k in x.keys():
            parts=[z.get_tensor(k).astype(np.float32) for z in (x,y)]
            if k.endswith('/B'):parts=[t*w for t,w in zip(parts,factors)]
            elif not k.endswith('/A'):raise ValueError('Unknown format')
            tensors[k]=np.concatenate(parts,axis=int(k.endswith('/B')))
        if dest.exists():raise FileExistsError(dest)
        tmp=dest.with_suffix('.part')
        try:
            save_file(tensors,str(tmp),metadata=dict(rank=str(rank),alpha=str(rank),trigger=', '.join(m.get('trigger','') for m in (u,v)),sources=f'{left.stem} × {a}, {right.stem} × {b}'))
            tmp.rename(dest)
        finally:tmp.unlink(missing_ok=True)
if __name__=='__main__':mix(*map(Path,sys.argv[1:4]),*map(float,sys.argv[4:]))
