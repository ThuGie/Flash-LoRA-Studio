"""Optional LM parameterizations. Standard LoRA remains the default."""
import math
import torch
from torch import nn
from torch.nn import functional as F


def optimizer(cfg, params):
    kind=cfg.get('optimizer','adamw')
    options=dict(lr=cfg['lr'], betas=(.9,.99), weight_decay=cfg.get('decay',.01))
    if kind=='adamw8bit':
        import sys
        from pathlib import Path
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'models/optimizer-runtime'))
        from bitsandbytes.optim import AdamW8bit
        return AdamW8bit(params.values(),**options)
    return (torch.optim.Adam if kind=='adam' else torch.optim.AdamW)(
        params.values(),**options,**({'fused':True} if kind=='fused' else {}))


class FactorLayer(nn.Module):
    """Expand a structured rank into A/B factors without forming a dense delta."""
    def __init__(self, base, key, params, rank, scale, dropout, mode, budget):
        super().__init__()
        self.base,self.key,self.mode,self.budget=base,key,mode,budget
        self.scale,self.drop=scale,nn.Dropout(dropout)
        device=base.weight.device
        def weight(label,shape,init='random'):
            name=key+'/'+label
            if name not in params:
                p=torch.empty(*shape,device=device,dtype=torch.float32)
                if init=='zero':p.zero_()
                elif init=='mag':p.copy_(base.weight.detach().float().norm(dim=1))
                else:nn.init.kaiming_uniform_(p,a=math.sqrt(5))
                params[name]=nn.Parameter(p)
            setattr(self,label,params[name])
        n,m=base.in_features,base.out_features
        if mode in ('loha','lokr'):
            r=max(i for i in range(1,math.isqrt(rank)+1) if rank%i==0)
            q=rank//r
            a=b=1
            if mode=='lokr':
                a=max(i for i in range(1,math.isqrt(n)+1) if n%i==0)
                b=max(i for i in range(1,math.isqrt(m)+1) if m%i==0)
            weight('A1',(r,n//a));weight('B1',(m//b,r),'zero')
            weight('A2',(q,n if mode=='loha' else a));weight('B2',(m if mode=='loha' else b,q))
        else:
            weight('A',(rank,n));weight('B',(m,rank),'zero')
            if mode=='dora':weight('mag',(m,),'mag')

    def factors(self):
        if self.mode=='lokr':
            return torch.kron(self.A1,self.A2),torch.kron(self.B1,self.B2)
        if self.mode=='loha':
            return (self.A1[:,None,:]*self.A2[None,:,:]).flatten(0,1),(self.B1[:,:,None]*self.B2[:,None,:]).flatten(1)
        n=self.budget.get(self.key,self.A.shape[0])
        return self.A[:n],self.B[:,:n]

    def forward(self,x):
        a,b=self.factors()
        y=self.base(x)+F.linear(F.linear(self.drop(x),a.to(x.dtype)),b.to(x.dtype))*self.scale
        if self.mode=='dora':
            with torch.no_grad():
                norm=torch.addmm(self.base.weight.float(),b,a,alpha=self.scale).norm(dim=1).clamp_min(1e-8)
            y=y*(self.mag/norm).to(y.dtype)
        return y


class Options:
    def __init__(self,cfg):
        self.mode=cfg.get('factorization','lora')
        self.cfg=cfg
        self.budget={}
        self.layers={}
        self.avg={}
        self.loss=None
        self.updates=0
        self.score={}

    def layer(self,base,key,params,rank,scale,dropout):
        mod=FactorLayer(base,key,params,rank,scale,dropout,self.mode,self.budget)
        self.layers[key]=mod
        return mod

    def state(self):
        return dict(budget=self.budget,avg=self.avg,updates=self.updates,loss=self.loss,score=self.score)

    def restore(self,data):
        self.budget.update(data.get('budget',{}))
        self.avg={k:v.cpu() for k,v in data.get('avg',{}).items()}
        self.updates=data.get('updates',0)
        self.loss=data.get('loss')
        self.score=data.get('score',{})

    @torch.no_grad()
    def observe(self):
        # Squared gradients of B during the first three optimizer batches are a
        # low-cost importance proxy, not a full empirical Fisher calculation.
        if self.mode!='adaptive' or self.updates>=3:return
        keys=list(self.layers)
        values=torch.stack([self.layers[k].B.grad.square().mean() for k in keys]).tolist()
        for k,v in zip(keys,values):self.score[k]=self.score.get(k,0)+v
        if self.updates==2:
            for i,k in enumerate(sorted(keys,key=self.score.get)):
                self.budget[k]=max(1,self.cfg['rank']//(4 if i<len(keys)/3 else 2 if i<2*len(keys)/3 else 1))

    @torch.no_grad()
    def after(self,params,loss):
        self.updates+=1
        self.loss=loss if self.loss is None else .9*self.loss+.1*loss
        decay=self.cfg.get('ema_decay',0)
        if decay:
            for k,v in params.items():
                sample=v.detach().cpu()
                if k in self.avg:self.avg[k].lerp_(sample,1-decay)
                else:self.avg[k]=sample.clone()

    def multiplier(self):
        goal=self.cfg.get('loss_target',0)
        if not goal or self.updates<5:return 1.
        return min(1.,max(.1,(self.loss-goal)/(.1*goal)))

    @torch.no_grad()
    def export(self,params,shadow=False):
        if self.mode=='lora':return self.avg if shadow else params
        packed={}
        for k,m in self.layers.items():
            a,b=m.factors()
            if self.mode=='dora':
                # Last B column stores target row norms. Studio unpacks it before merge.
                a=F.pad(a,(0,0,0,1));b=torch.cat([b,m.mag[:,None]],dim=1)
            if self.mode=='adaptive':
                pad=self.cfg['rank']-len(a)
                a=F.pad(a,(0,0,0,pad));b=F.pad(b,(0,pad))
            packed[k+'/A']=a.cpu().contiguous()
            packed[k+'/B']=b.cpu().contiguous()
        return packed
