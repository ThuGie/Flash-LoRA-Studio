# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""LoRA on the language model: where it goes, how it is saved, how it is merged into a model folder.

File layout (the one the community LoRAs for this model use): for every adapted matrix two tensors
"<stored layer>/<module path with slashes>/A" [rank, in] and ".../B" [out, rank]; metadata rank, alpha.
The two passes through a middle layer share one LoRA, because they share the layer's weights.
"""
import math, os, shutil, subprocess
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F

from .memory import Checkpointing

FLASH_NOTICE = ('ACE Music v1 Flash is licensed under the ACE Music v1 Flash Community License Agreement, '
                'Copyright © 2026 TimeDomain, Inc. All Rights Reserved.')
TARGETS = ('linear_attn.in_proj_qkv', 'linear_attn.in_proj_z', 'linear_attn.out_proj', 'self_attn.q_proj', 'self_attn.k_proj',
           'self_attn.v_proj', 'self_attn.o_proj', 'mlp.gate_proj', 'mlp.up_proj', 'mlp.down_proj')


class LoRALinear(nn.Module):
    def __init__(self, base, A, B, scale, dropout):
        super().__init__()
        self.base, self.A, self.B, self.scale = base, A, B, scale
        self.drop = nn.Dropout(dropout)

    def forward(self, x):
        return self.base(x) + F.linear(F.linear(self.drop(x), self.A.to(x.dtype)), self.B.to(x.dtype)) * self.scale


class Checkpointed(nn.Module):
    """Runs one layer under gradient checkpointing, unless `memory` finds room to keep its results (see memory.py)."""
    def __init__(self, inner, index, memory):
        super().__init__()
        self.inner, self.index, self.memory = inner, index, memory

    def forward(self, hidden_states, *args, **kwargs):
        if torch.is_grad_enabled() and hidden_states.requires_grad:
            return self.memory.run(self.index, lambda h: self.inner(h, *args, **kwargs), hidden_states)
        return self.inner(hidden_states, *args, **kwargs)


def add_lora(model, layout, rank, alpha, dropout, memory=None, factory=None):
    """memory: the Checkpointing that chooses which layers are checkpointed; left out, all of them are."""
    params = nn.ParameterDict()
    layers = model.model.layers
    memory = memory or Checkpointing(len(layers), 'full')
    for logical, layer in enumerate(layers):
        inner = getattr(layer, 'layer', layer)          # a Boundary wraps the first middle layer of each pass
        for name in TARGETS:
            try:
                base = inner.get_submodule(name)
            except AttributeError:
                continue
            key = f'{layout[logical]}.{name}'.replace('.', '/')
            if factory:
                parent, _, leaf = name.rpartition('.')
                setattr(inner.get_submodule(parent),leaf,factory(base,key,params,rank,alpha/rank,dropout))
                continue
            if key + '/A' not in params:
                A = nn.Parameter(torch.empty(rank, base.in_features, device=base.weight.device, dtype=torch.float32))
                nn.init.kaiming_uniform_(A, a=math.sqrt(5))
                params[key + '/A'] = A
                params[key + '/B'] = nn.Parameter(torch.zeros(base.out_features, rank, device=base.weight.device, dtype=torch.float32))
            parent, _, leaf = name.rpartition('.')
            setattr(inner.get_submodule(parent), leaf, LoRALinear(base, params[key + '/A'], params[key + '/B'], alpha / rank, dropout))
        # the loop boundary stays outside the checkpoint: it carries state from the first pass to the next
        if hasattr(layer, 'layer'):
            layer.layer = Checkpointed(layer.layer, logical, memory)
        else:
            layers[logical] = Checkpointed(layer, logical, memory)
    return params


def set_training(model, on):
    for m in model.modules():
        if isinstance(m, LoRALinear) or hasattr(m,'factors') and hasattr(m,'budget'):
            m.train(on)


def save_lora(params, path, meta):
    from safetensors.torch import save_file
    save_file({k: v.detach().cpu().contiguous() for k, v in params.items()}, str(path), metadata={k: str(v) for k, v in meta.items()})


def link_parts(model_dir, out_dir, parts):
    """Make the given subfolders of a built model point at the original ones (junctions on Windows): no copy."""
    for part in parts:
        if (model_dir / part).is_dir() and not (out_dir / part).exists():
            if os.name == 'nt':
                subprocess.run(['cmd', '/c', 'mklink', '/J', str(out_dir / part), str(model_dir / part)], check=True, capture_output=True)
            else:
                # the full path: a relative one would be read from the folder the link is in
                os.symlink((model_dir / part).resolve(), out_dir / part, target_is_directory=True)


def write_notice(model_dir, out_dir, changed, lora_name, count, part, strength):
    """What the model's licence asks of anyone who passes a modified copy on: its text, a NOTICE, and a statement of what changed."""
    for item in model_dir.iterdir():
        if item.is_file() and item.name.upper().startswith('LICENSE'):
            shutil.copy2(item, out_dir / item.name)
    (out_dir / 'NOTICE').write_text(FLASH_NOTICE + '\n', encoding='utf-8')
    (out_dir / 'README.md').write_text(
        '# ACE Music v1 Flash with a LoRA merged in\n\n'
        'This folder is based on [ACE Music](https://acemusic.ai) v1 Flash and was built with Lucere AFV1 Trainer.\n\n'
        f'**Modified file:** `{changed}`. The LoRA `{lora_name}` was merged into {count} weight matrices of the '
        f'{part} at strength {float(strength):g}. Every other file is an unchanged copy of, or a link to, the original model.\n\n'
        'It is a Model Derivative under the ACE Music v1 Flash Community License Agreement (see `LICENSE`), including its Acceptable Use Policy. '
        'If you pass this folder on, keep `LICENSE`, `NOTICE` and this file with it.\n', encoding='utf-8')


def merge(model_dir, lora_path, out_dir, strength=1.0):
    """A complete Flash model folder with the LoRA baked into the language model.

    lm/ is written new (weights merged, small files copied); dit/ and decoder/ are links to the original
    folders, so the result costs about 4 GB. Give the folder to the engine as its models folder.
    """
    from safetensors import safe_open
    from safetensors.torch import load_file, save_file
    model_dir, out_dir = Path(model_dir), Path(out_dir)
    src = model_dir / 'lm'
    (out_dir / 'lm').mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.name == 'model.safetensors':
            continue
        if item.is_dir():
            shutil.copytree(item, out_dir / 'lm' / item.name, dirs_exist_ok=True)
        else:
            shutil.copy2(item, out_dir / 'lm' / item.name)
    with safe_open(str(lora_path), 'pt') as f:
        meta = f.metadata() or {}
    scale = float(meta['alpha']) / float(meta['rank']) * float(strength)
    lora = load_file(str(lora_path))
    state = load_file(str(src / 'model.safetensors'))
    with safe_open(str(src / 'model.safetensors'), 'pt') as f:
        base_meta = f.metadata()
    count = 0
    for key in sorted(k[:-2] for k in lora if k.endswith('/A')):
        layer, _, name = key.partition('/')
        target = f'model.language_model.layers.{layer}.{name.replace("/", ".")}.weight'
        if target not in state:
            raise ValueError(f'The LoRA does not match this model: {target}')
        w = state[target]
        state[target] = (w.double() + lora[key + '/B'].double() @ lora[key + '/A'].double() * scale).to(w.dtype)
        count += 1
    save_file(state, str(out_dir / 'lm' / 'model.safetensors'), metadata=base_meta)
    link_parts(model_dir, out_dir, ('dit', 'decoder'))
    write_notice(model_dir, out_dir, 'lm/model.safetensors', Path(lora_path).name, count, 'language model', strength)
    return count


def is_link(path):
    """A symbolic link or a Windows junction: something that only points at another folder."""
    if os.path.islink(path):
        return True
    return os.name == 'nt' and bool(getattr(os.lstat(path), 'st_file_attributes', 0) & 0x400)   # FILE_ATTRIBUTE_REPARSE_POINT


def remove_merged(folder):
    """Delete a folder made by merge() without touching the original model its links point to.

    The links are taken away first, as links; the folder is deleted only once none is left inside it.
    """
    folder = Path(folder)
    for item in list(folder.iterdir()):
        if is_link(item):
            os.rmdir(item) if os.name == 'nt' else os.unlink(item)

    def links_left(directory):
        for entry in os.scandir(directory):
            if is_link(entry.path):
                return True
            if entry.is_dir(follow_symlinks=False) and links_left(entry.path):
                return True
        return False

    if links_left(folder):
        raise ValueError('The model folder still contains links: delete it by hand')
    shutil.rmtree(folder)
