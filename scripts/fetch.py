from huggingface_hub import snapshot_download
from pathlib import Path
import sys,shutil,os
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'trainer-v4'))
from backend import paths
assert shutil.disk_usage(root).free>6*2**30
for d in [paths.ENCODER,paths.TOKENIZERS['flash-audiotok-lm']]:
    snapshot_download(d['repo'],revision=d['revision'],local_dir=d['folder'],allow_patterns=list(filter(None,[d['weights'],d.get('projector'),d.get('code'),*d['extra']])))
for item in ['lm','dit','decoder']:
    snapshot_download('ACE-Music/ACE-Music-V1-Flash',revision='24af681c6be59f85cca8213a898de2e0b854ea04',local_dir=root/'models',allow_patterns=['LICENSE','README.md',item+'/*'])
