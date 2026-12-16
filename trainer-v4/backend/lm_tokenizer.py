# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""Real audio -> Flash's music tokens, written by Flash's own language model.

HoppouAI's "LM Audio Tokenizer" is not a separate model: it is a rank-64 LoRA for Flash's language model and a small
projector. The audio encoder (latents.py) turns a song into Flash's latent, 25 rows a second; the projector turns
each row into something the language model can read; the model, with the LoRA on, is shown the song's description
and lyrics (both optional), then the whole song, and writes every token in one pass rather than one after another.
Songs longer than 200 seconds are read in overlapping windows.

This file follows the author's flash_tokenize.py (same prompt, same windows, same way of joining them), with the
model loaded by flash_lm.py instead of the official engine, so that nothing else has to be installed. The
tokenizer was trained with the middle layers run twice, so the model is loaded that way whatever its folder says.
"""
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from . import flash_lm, latents
from .lora import TARGETS

LOOP_DEPTH = 2
WINDOW, STRIDE = 1536, 1152     # frames: 200 s read at a time, each window starting 160 s after the one before
EDGE = 400                      # frames near a window's edge count less where two windows overlap


def texts(song):
    """(description, lyrics) as the tokenizer is given them; the same text gives the same tokens, so it keys the cache.

    The description goes without the trigger word, as it does to the DiT. Lyrics made only of section marks become
    "[Instrumental]", the word the tokenizer was trained with; a song with no lyrics at all gets no lyrics block.
    """
    song = song or {}
    caption = str(song.get('caption') or '').strip()
    lyrics = '\n'.join(line.strip() for line in str(song.get('lyrics') or '').replace('\r\n', '\n').replace('\r', '\n').splitlines()).strip()
    if lyrics and flash_lm._instrumental(lyrics):
        lyrics = '[Instrumental]'
    return caption, lyrics


def prompt(caption, lyrics):
    """The chat text before and after the audio rows."""
    parts = []
    if caption:
        parts.append(f'# Caption\n{caption}\n')
    if lyrics:
        parts.append(f'# Lyric\n{lyrics}\n')
    body = '\n'.join(parts) + ('\n' if parts else '') + '# Audio\n'
    before = f'<|im_start|>system\n{flash_lm.SYSTEM_PROMPT.rstrip()}<|im_end|>\n<|im_start|>user\n{body}'
    return before, '<|im_end|>\n<|im_start|>assistant\n\n'


def windows(frames):
    """Where each window starts: every STRIDE frames, and a last one that ends with the song."""
    return list(range(0, max(1, frames - WINDOW), STRIDE)) + ([frames - WINDOW] if frames > WINDOW else [])


class LoRALinear(nn.Module):
    def __init__(self, base, A, B, scale):
        super().__init__()
        self.base, self.A, self.B, self.scale = base, A, B, scale

    def forward(self, x):
        return self.base(x) + F.linear(F.linear(x, self.A.to(x.dtype)), self.B.to(x.dtype)) * self.scale


def add_lora(model, layout, path):
    """Put the tokenizer's LoRA on the model. The two passes through a middle layer share one LoRA, as in lora.py."""
    from safetensors import safe_open
    from safetensors.torch import load_file
    with safe_open(str(path), framework='pt') as f:
        meta = f.metadata() or {}
    state = load_file(str(path))
    rank = next(v for k, v in state.items() if k.endswith('/A')).shape[0]
    scale = float(meta.get('alpha') or 64) / rank
    shared, used = {}, set()
    for logical, layer in enumerate(model.model.layers):
        inner = getattr(layer, 'layer', layer)          # a Boundary wraps the first middle layer of each pass
        for name in TARGETS:
            key = f'{layout[logical]}.{name}'.replace('.', '/')
            if key + '/A' not in state:
                continue
            base = inner.get_submodule(name)
            if key not in shared:
                shared[key] = tuple(state[key + end].to(base.weight.device, base.weight.dtype) for end in ('/A', '/B'))
                if shared[key][0].shape[1] != base.in_features or shared[key][1].shape[0] != base.out_features:
                    raise ValueError('The tokenizer\'s LoRA does not fit this Flash model')
            parent, _, leaf = name.rpartition('.')
            setattr(inner.get_submodule(parent), leaf, LoRALinear(base, *shared[key], scale))
            used.update((key + '/A', key + '/B'))
    if len(used) != len(state):
        raise ValueError('The tokenizer\'s LoRA does not fit this Flash model')


class Projector(nn.Module):
    """Latent rows [frames, 128] -> rows the language model reads [frames, width]. `slot` marks the rows to fill in."""

    def __init__(self, width):
        super().__init__()
        self.register_buffer('mean', torch.zeros(128))
        self.register_buffer('std', torch.ones(128))
        self.net = nn.Sequential(nn.Linear(128, width), nn.GELU(), nn.Linear(width, width), nn.GELU(), nn.Linear(width, width))
        self.slot = nn.Parameter(torch.zeros(width))

    def forward(self, latent):
        return self.net((latent - self.mean) / self.std)


class LMTokenizer:
    """Flash's language model with the tokenizer's LoRA and projector, on the graphics card until it is deleted."""

    def __init__(self, lm_dir, spec, device='cuda'):
        from safetensors.torch import load_file
        if not lm_dir or not (Path(lm_dir) / 'model.safetensors').is_file():
            raise ValueError('This tokenizer needs the lm folder of the Flash model')
        self.device = torch.device(device)
        self.tok, self.model, layout = flash_lm.load_lm(lm_dir, device, torch.float16, depth=LOOP_DEPTH)
        add_lora(self.model, layout, spec['folder'] / spec['weights'])
        self.model.eval()
        self.projector = Projector(self.model.config.hidden_size).to(self.device)
        self.projector.load_state_dict(load_file(str(spec['folder'] / spec['projector'])))
        self.projector.eval().requires_grad_(False)
        first = flash_lm.music_token_range(self.tok)
        self.table = self.model.model.embed_tokens.weight[first:first + flash_lm.MUSIC_VOCAB].float()

    def _release(self):
        """Give back the graphics memory kept for sizes no longer in use. Songs differ in length, so every window
        asks for blocks of another size; kept, they add up past the card's memory, and on Windows the longest
        windows then run in the slow shared memory."""
        if self.device.type == 'cuda':
            torch.cuda.empty_cache()

    def _rows(self, text):
        ids = self.tok(text, add_special_tokens=False)['input_ids']
        return self.model.model.embed_tokens(torch.tensor(ids, device=self.device))

    @torch.inference_mode()
    def tokenize(self, path, caption='', lyrics=''):
        """The tokens of a whole song, one per frame of its latent (25 a second), as int32."""
        file = latents.cached(path)
        if file is None:
            raise RuntimeError('the audio encoder could not turn this file into a latent')
        latent = torch.from_numpy(np.load(file).astype(np.float32)).to(self.device)
        before, after = prompt(caption, lyrics)
        head, tail = self._rows(before), self._rows(after)
        frames = len(latent)
        if not frames:
            raise RuntimeError('there is no sound in this file')
        total = torch.zeros(frames, flash_lm.MUSIC_VOCAB, device=self.device)
        weight = torch.zeros(frames, 1, device=self.device)
        for start in windows(frames):
            chunk = latent[start:start + WINDOW]
            n = len(chunk)
            with torch.autocast(self.device.type, dtype=torch.float16):
                rows = self.projector(chunk).to(torch.float16)
            # the song is shown twice: once to be read, once (marked by `slot`) as the places where the tokens go
            x = torch.cat([head, rows, tail, rows + self.projector.slot.to(rows.dtype)])[None]
            if x.shape[1] > flash_lm.CONTEXT:
                raise ValueError('The description and lyrics are too long for this tokenizer')
            try:
                hidden = self.model.model(inputs_embeds=x, use_cache=False).last_hidden_state[0, -n:]
            finally:
                self.model.loop_injection.write = None
            logp = torch.log_softmax(hidden.float() @ self.table.T, -1)
            pos = torch.arange(n, device=self.device).float()
            w = torch.minimum(pos + 1, n - pos).clamp(max=EDGE)[:, None]
            total[start:start + n] += logp * w
            weight[start:start + n] += w
            del x, rows, hidden, logp
            self._release()
        assert torch.isfinite(total).all() and weight.min()>0, 'Invalid tokenizer scores'
        codes = (total / weight).argmax(-1).cpu().numpy().astype(np.int32)
        del total, weight, latent
        self._release()
        return codes
