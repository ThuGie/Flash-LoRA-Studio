# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""Real audio -> the music tokens Flash's language model writes (25 per second, 32,768 values)."""
import hashlib, os, sys
from pathlib import Path

import numpy as np

from .paths import CODE_DIR, ENCODER, TOKEN_CACHE, TOKENIZERS, tokenizer_weights

FRAME = 1920      # samples per token at 48 kHz


def load_audio(path):
    """[channels, samples] float32 at 48 kHz."""
    import soundfile as sf
    import torch
    import torchaudio
    data, rate = sf.read(str(path), dtype='float32', always_2d=True)
    wave = torch.from_numpy(data.T.copy())
    if rate != 48000:
        wave = torchaudio.functional.resample(wave, rate, 48000)
    return wave


def load_tokenizer(kind, device='cuda', lm_dir=None):
    """lm_dir: the lm folder of the Flash model, read only by the tokenizer that is Flash's own language model."""
    if TOKENIZERS[kind].get('engine') == 'lm':
        from .lm_tokenizer import LMTokenizer
        return LMTokenizer(lm_dir, TOKENIZERS[kind], device)
    if str(CODE_DIR) not in sys.path:
        sys.path.insert(0, str(CODE_DIR))
    from wannabe_tokenizer.quantizer import WannabeTokenizer
    return WannabeTokenizer(tokenizer_weights(kind), device=device)


def _cache_file(path, kind, song=None):
    """One cache entry per song and per tokenizer: each writes different tokens for the same audio.

    The 'lm' tokenizer also reads the song's description and lyrics, and the audio encoder's latent: its tokens
    are those of that text and that encoder, so both are part of the key.
    """
    p = Path(path); st = p.stat(); spec = TOKENIZERS[kind]
    key = f"{p.resolve()}|{st.st_size}|{int(st.st_mtime)}|{spec['revision']}|band|shift{spec['shift']}"
    if spec.get('engine') == 'lm':
        from .lm_tokenizer import texts
        key += f"|lm|{ENCODER['revision']}|" + hashlib.sha1('\0'.join(texts(song)).encode('utf-8')).hexdigest()
    return TOKEN_CACHE / (hashlib.sha1(key.encode('utf-8')).hexdigest() + '.npz')


def cached(path, kind, song=None):
    f = _cache_file(path, kind, song)
    return f if f.is_file() else None


def song_tokens(tokenizer, path, kind, song=None):
    """Tokens of one song on Flash's clock, with long silences at the ends removed. Cached per file.

    song: the song's entry (caption, lyrics), read only by the 'lm' tokenizer.
    """
    import torch
    f = _cache_file(path, kind, song)
    shift = TOKENIZERS[kind]['shift']
    if f.is_file():
        with np.load(f) as d:
            return d['codes'], int(d['head']), int(d['tail'])
    wave = load_audio(path)
    if TOKENIZERS[kind].get('engine') == 'lm':
        from .lm_tokenizer import texts
        raw = tokenizer.tokenize(path, *texts(song))
    else:
        raw = tokenizer.tokenize(wave, level='band')
    codes = np.concatenate([raw[shift:], raw[-1:].repeat(shift)]) if shift else raw
    mono = wave.mean(0)
    n = min(len(mono) // FRAME, len(codes))
    codes = codes[:n]
    level = 10 * torch.log10(mono[:n * FRAME].view(n, FRAME).pow(2).mean(1) + 1e-12).numpy()
    loud = np.nonzero(level > -55)[0]
    head, tail = (int(loud[0]), int(n - 1 - loud[-1])) if len(loud) else (0, 0)
    # a model trained on long silent endings learns not to stop
    if tail > 12:
        codes = codes[:len(codes) - (tail - 12)]
    if head > 50:
        codes = codes[head - 5:]
    TOKEN_CACHE.mkdir(parents=True, exist_ok=True)
    part = f.with_name(f'{f.stem}.{os.getpid()}.part.npz')       # whole before it has its name: another training may be reading
    np.savez(part, codes=codes.astype(np.int32), head=head, tail=tail)
    os.replace(part, f)
    return codes.astype(np.int32), head, tail
