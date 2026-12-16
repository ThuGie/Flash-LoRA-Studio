from pathlib import Path
import sys,subprocess,shutil
import torch
sys.path.insert(0,'trainer-v4')
from backend import paths,flash_dit,train_dit,train
print('Disk free %.1f GiB'%(shutil.disk_usage('.').free/2**30))
if not torch.cuda.is_available():raise SystemExit('CUDA unavailable. Check your NVIDIA driver.')
props=torch.cuda.get_device_properties(0)
print('GPU',props.name,round(props.total_memory/2**30,1),'GiB')
print('CUDA',torch.version.cuda)
torch.ones(2,device='cuda').sum().item()
for key in paths.TOKENIZERS:
    if not paths.tokenizer_ready(key):raise SystemExit('Missing tokenizer '+key)
if not paths.encoder_ready():raise SystemExit('Missing audio encoder')
for part in ['lm','decoder','dit']:
    if not list(Path('models',part).rglob('*.safetensors')):raise SystemExit('Missing weights for '+part)
if flash_dit.check_model_dir('models'):raise SystemExit('Incomplete DiT model')
for env,source in [('.infer','from acemusic import generate,lora'),('.studio','import sys;sys.path.insert(0,"studio");import server;server.status()')]:
    subprocess.run([env+'/Scripts/python.exe','-X','utf8','-c',source],check=True)
print('Studio, training and generation prerequisites passed.')
