"""Install the pinned upstream inference runtime without changing an existing checkout's revision."""
import subprocess
from pathlib import Path
rev='009c3c6b22ec88ce1309a5f461a0ed292bb120a1'
if not Path('engine').exists():
    subprocess.run(['git','clone','-q','--no-checkout','https://github.com/ACE-Music/ACE-Music-V1-Flash.git','engine'],check=True)
    subprocess.run(['git','-C','engine','checkout','-q','--detach',rev],check=True)
if subprocess.check_output(['git','-C','engine','rev-parse','HEAD'],text=True).strip()!=rev:
    raise SystemExit('Unexpected engine version. Move the old engine directory aside before setup.')
p=Path('engine/acemusic/backend/pytorch/lm_transformers.py')
src=p.read_text('utf8')
old='choices=tuple(SAMPLES), default="bfloat16"'
new=old.replace('bfloat16','float16')
if old in src:p.write_text(src.replace(old,new),'utf8')
elif new not in src:raise SystemExit('Unexpected upstream LM precision option.')
