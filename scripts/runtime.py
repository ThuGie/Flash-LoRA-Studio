"""Install the pinned upstream inference runtime and upgrade known Studio checkouts."""
import subprocess
from pathlib import Path
rev='9ceb015365da1b90dbeaab9e64f8e75ca6db1e83'  # official v0.3.2
previous='009c3c6b22ec88ce1309a5f461a0ed292bb120a1'
remote='https://github.com/ACE-Music/ACE-Music-V1-Flash.git'
def git(*args):
    return subprocess.check_output(['git','-C','engine',*args],text=True).strip()
if not Path('engine').exists():
    subprocess.run(['git','clone','-q','--no-checkout',remote,'engine'],check=True)
    git('checkout','-q','--detach',rev)
elif git('rev-parse','HEAD')==previous:
    changed=set(git('diff','--name-only','HEAD').splitlines())
    if changed-{'acemusic/backend/pytorch/lm_transformers.py'}:
        raise SystemExit('Local engine edits detected. Save them before upgrading.')
    if subprocess.run(['git','-C','engine','cat-file','-e',rev],stderr=subprocess.DEVNULL).returncode:
        git('fetch',remote,'refs/tags/v0.3.2')
    # Both revisions use the same LM file. Git preserves Studio's local FP16 setting.
    git('checkout','-q','--detach',rev)
if git('rev-parse','HEAD')!=rev:
    raise SystemExit('Unexpected engine revision. Keep a backup before changing it.')
p=Path('engine/acemusic/backend/pytorch/lm_transformers.py')
src=p.read_text('utf8')
old='choices=tuple(SAMPLES), default="bfloat16"'
new=old.replace('bfloat16','float16')
if old in src:p.write_text(src.replace(old,new),'utf8')
elif new not in src:raise SystemExit('Unexpected upstream LM precision option.')
# The optional LvW head uses four Euler velocities plus the final latent.
# Hook at the sampling boundary to preserve the original overlap and reference.
p=Path('engine/acemusic/backend/pytorch/dit.py')
src=p.read_text('utf8')
old='        result = flow_sample(native_sampler, velocity, initial, nfe, shift)[:frames]'
new="""        import os
        head = os.environ.get('FLASH_STUDIO_LVW_HEAD')
        if head:
            from safetensors.torch import load_file
            if native_sampler != 'euler' or nfe != 4:
                raise ValueError('LvW correction requires four Euler predictions')
            weights = load_file(head)['residual']
            if weights.shape != (128, 5) or weights.dtype != torch.float32 or not weights.isfinite().all():
                raise ValueError('Invalid LvW correction')
            predictions = []
            def capture(*args):
                v = velocity(*args)
                predictions.append(v[:frames])
                return v
            result = flow_sample(native_sampler, capture, initial, nfe, shift)[:frames]
            fresh = slice(len(reference), frames)
            features = torch.stack([result[fresh]]+[v[fresh] for v in predictions], dim=-1)
            result[fresh] += (features * weights.to(device)).sum(-1)
            print('LvW residual applied', flush=True)
        else:
            result = flow_sample(native_sampler, velocity, initial, nfe, shift)[:frames]"""
if 'FLASH_STUDIO_LVW_HEAD' not in src:
    if src.count(old)!=1:raise SystemExit('Unknown DiT sampling boundary')
    p.write_text(src.replace(old,new),'utf8')
# Studio's DoRA export packs the learned row magnitude in one extra B column.
# Unpack before rank scaling, then interpolate from original to normalized weights.
p=Path('engine/acemusic/lora.py')
src=p.read_text('utf8')
if 'studio_mode' not in src:
    replacements=[
        ('    factor: float\n','    factor: float\n    magnitude: object = None\n    strength: float = 1.0\n'),
        ('            return torch.addmm(','''            if self.magnitude is not None:
                base=weight.float()
                target=torch.addmm(base,self.b.float().to(weight.device),self.a.float().to(weight.device),alpha=self.factor)
                target.mul_((self.magnitude.float().to(weight.device)/target.norm(dim=1).clamp_min(1e-8))[:,None])
                return torch.lerp(base,target,self.strength).to(weight.dtype)
            return torch.addmm('''),
        ('        rank = a.shape[0]', '''        magnitude = None
        if meta.get("studio_mode") == "dora":
            if framework != "pt" or a.shape[0] < 2 or b.shape[1] != a.shape[0]:
                raise ValueError("Studio DoRA requires PyTorch and paired magnitudes")
            magnitude=b[:,-1]
            a,b=a[:-1],b[:,:-1]
        rank = a.shape[0]'''),
        ('        result[name] = Pair(a, b, factor * spec["scale"])','''        result[name] = (Pair(a,b,factor,magnitude,spec["scale"]) if magnitude is not None
                        else Pair(a, b, factor * spec["scale"]))''')]
    for old,new in replacements:
        if src.count(old)!=1:raise SystemExit('Unknown LoRA merge boundary: '+old)
        src=src.replace(old,new)
    p.write_text(src,'utf8')
