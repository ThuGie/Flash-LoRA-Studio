# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""A copy of a saved LoRA for ComfyUI: the same matrices under the names ComfyUI's LoRA loaders read.

ComfyUI (v0.49 and later) runs Flash from its own checkpoint, with the language model as the text encoder (CLIP,
text_encoders.lm) and the DiT's backbone as the model (MODEL, diffusion_model): the same layers, in the same order,
as the released model. So the copy only renames. A language-model LoRA's "<layer>/<module path>/A|B" becomes
text_encoders.lm.layers.<layer>.<module>.lora_down|lora_up.weight; a DiT LoRA's
"model.transformer.layers.<n>.<module>.weight.A|B" becomes diffusion_model.layers.<n>.<module>.lora_down|lora_up.weight
(the output head, model.flow_head, becomes diffusion_model.flow_head). Each matrix gets its alpha, so ComfyUI adds
B @ A * alpha / rank to the weight, as this program does.

Checked on ComfyUI v0.49.1 with ace_music_v1_flash_int8_convrot.safetensors: every matrix of both kinds is matched
(no "lora key not loaded"), each patched weight moves by B @ A * alpha / rank, and a song renders with both loaded.
The copy is written into the run's comfyui/ folder under the LoRA's own name; nothing here reads it back.
"""
from pathlib import Path

FOLDER = 'comfyui'
DIT_LAYERS = 'model.transformer.layers.'


def path(lora_path):
    """Where the ComfyUI copy of a saved LoRA goes."""
    lora_path = Path(lora_path)
    return lora_path.parent / FOLDER / lora_path.name


def name(key, dit):
    """ComfyUI's name for the matrix a LoRA key (without its A/B ending) adapts."""
    if not dit:
        layer, _, module = key.partition('/')
        return f'text_encoders.lm.layers.{int(layer)}.{module.replace("/", ".")}'
    weight = key.removesuffix('.weight')
    if weight.startswith(DIT_LAYERS):
        return 'diffusion_model.layers.' + weight[len(DIT_LAYERS):]
    if weight == 'model.flow_head':
        return 'diffusion_model.flow_head'
    raise ValueError(f'Not a matrix of the DiT backbone: {key}')


def tensors(lora, alpha, dit):
    """The tensors of a LoRA (as saved by lora.save_lora) under ComfyUI's names."""
    import torch
    sep = '.' if dit else '/'
    out = {}
    for key in sorted(k[:-2] for k in lora if k.endswith(sep + 'A')):
        target = name(key, dit)
        out[f'{target}.lora_down.weight'] = lora[key + sep + 'A'].detach().cpu().contiguous()
        out[f'{target}.lora_up.weight'] = lora[key + sep + 'B'].detach().cpu().contiguous()
        out[f'{target}.alpha'] = torch.tensor(float(alpha))     # one tensor each: safetensors refuses shared ones
    return out


def save(params, lora_path, meta):
    """Write the ComfyUI copy of the LoRA just saved at lora_path, with the same metadata."""
    from safetensors.torch import save_file
    target = path(lora_path)
    target.parent.mkdir(exist_ok=True)
    save_file(tensors(params, meta['alpha'], meta.get('target') == 'dit'), str(target),
              metadata={k: str(v) for k, v in meta.items()})


def remove(lora_path):
    """Delete the ComfyUI copy of a LoRA, if it has one."""
    path(lora_path).unlink(missing_ok=True)
