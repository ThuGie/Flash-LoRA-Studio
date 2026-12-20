"""Optional YuE2 acoustic pass over an existing Flash song."""
import json
from pathlib import Path
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / 'models/yue2'
LIB = MODEL / 'runtime'
PYTHON = ROOT / '.infer/Scripts/python.exe'


def assets():
    manifest = ROOT / 'engine/acemusic/data/addons.json'
    for repo in json.loads(manifest.read_text('utf8')):
        if repo['id'] == 'yue2':
            for item in repo['files']:
                path = Path('models') / repo['directory'] / item['path']
                url = f"https://huggingface.co/{repo['repository']}/resolve/{repo['revision']}/{item['path']}"
                yield path, url, item


def ready():
    try:
        return (LIB / 'checked').exists() and all(
            (ROOT / p).stat().st_size == item['size'] for p, _, item in assets())
    except (OSError, ValueError, KeyError):
        return False


def install(fetch):
    items = list(assets())
    wheel = next(p for p, _, _ in items if p.name == 'yue2_infer-0.1.5-py3-none-any.whl')
    total = sum(item['size'] for _, _, item in items)
    offset = 0
    for p, url, item in items:
        fetch(p.name, p, url, item['sha256'], offset=offset, total=total)
        offset += item['size']
    print('Installing Python packages', flush=True)
    cmd = ['uv', 'pip', 'install', '--python', str(PYTHON), '--target', str(LIB)]
    subprocess.run(cmd + ['transformers==4.57.6', 'huggingface-hub==0.36.2',
                          'tiktoken==0.12.0', 'psutil>=6', 'numpy==2.2.6'], check=True)
    subprocess.run(cmd + ['--no-deps', str(wheel), 'accelerate==1.13.0'], check=True)
    print('Checking YuE2 runtime', flush=True)
    subprocess.run([str(PYTHON), __file__, '--check'], check=True)
    (LIB / 'checked').touch()


def read_codes(src):
    import numpy as np
    with np.load(src.parent / 'state.npz', allow_pickle=False) as data:
        meta = json.loads(data['metadata'].item())
    codes = meta['state'].get('music_tokens')
    if not codes or any(type(t) is not int or not 0 <= t < 32768 for t in codes):
        raise ValueError('This session has no compatible Flash music codes.')
    return codes, meta['options']


def render(src, steps=16, direct=False):
    sys.path.insert(0, str(LIB))
    import numpy as np
    import torch
    import soundfile as sf
    from yue2.pipeline import YuE2Pipeline
    from yue2.nar import synthesize
    from yue2.protocol import SongRequest, GenerationConfig, token_prefixes
    from yue2 import modeling_yue2, modeling_vae
    if src == '--check':
        return
    src = Path(src)
    if steps not in (8, 12, 16, 24, 32):raise ValueError('Unsupported synthesis steps')
    codes, options = read_codes(src)
    seed = int(options.get('seed') or 0) % (2**63)
    request = SongRequest(options.get('caption') or '', options.get('lyrics') or '', cot='off', seed=seed)
    gpu = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
    device = 'cuda' if gpu else 'cpu'
    print('YuE2 rendering', len(codes), 'Flash codes on', device, flush=True)
    with YuE2Pipeline(MODEL, MODEL/'vae', device=device, memory_budget_gib=11,
                      offload_ar=gpu, generation_config=GenerationConfig(ode_steps=steps)) as pipe:
        prefix = token_prefixes(request, pipe.tokenizer, [])
        # The pipeline defaults to full-length CUDA attention, even on GPUs
        # without fused BF16 kernels. Tile queries without cutting song context.
        model = pipe._load_model(for_nar=True)
        if gpu and model.lm_head.weight is not model.model.embed_tokens.weight:
            model.lm_head.to('cpu')
            torch.cuda.empty_cache()
        def progress(step, total):
            print(f'YuE2 synthesis: {step}/{total} steps', flush=True)
        latent = synthesize(model, prefix, codes, seed,
                            steps=pipe.generation_config.ode_steps,
                            context=pipe.generation_config.context,
                            query_chunk_size=128, offload_ar=gpu,
                            on_progress=progress).detach().float().cpu().numpy()
        pcm = pipe.decode(latent)
    if pcm.ndim != 2 or pcm.shape[1] != 2 or abs(len(pcm)-len(codes)*1920)>1920 or not np.isfinite(pcm).all() or not pcm.any():
        raise ValueError('Invalid YuE2 audio')
    out = ROOT / 'output/samples' / ('yue2-' + uuid.uuid4().hex[:12]) / 'render'
    if direct:out=src.parent
    else:out.mkdir(parents=True)
    original = json.loads((src.parent/'settings.json').read_text('utf8'))
    settings = dict(original, song_title=(original.get('song_title') or src.parent.parent.name)+' - YuE2',
                    yue2_source=src.relative_to(ROOT).as_posix(), yue2_steps=steps, save_mp3=bool((direct or original.get('audio_route')=='both') and original.get('save_mp3')),
                    source_dit=original.get('dit') or '', dit='YuE2')
    if direct:
        settings.update(yue2_source='embedded', song_title=original['song_title'],audio_route='yue2')
    else:
        settings.update(audio_route='yue2',version_of=src.relative_to(ROOT).as_posix())
    (out/'settings.tmp').write_text(json.dumps(settings), 'utf8')
    (out/'settings.tmp').replace(out/'settings.json')
    sf.write(out/'writing.wav', pcm, 48000, subtype='PCM_24')
    (out/'writing.wav').rename(out/'music.wav')
    if not direct and original.get('audio_route')=='both' and original.get('save_mp3'):
        subprocess.run([str(ROOT/'.venv/Scripts/python.exe'),str(ROOT/'studio/export_mp3.py'),str(out/'music.wav')],check=True)
    print('Saved', settings['song_title'])


if __name__ == '__main__':
    render(sys.argv[1], int(sys.argv[2]) if len(sys.argv)>2 else 16, '--direct' in sys.argv)
