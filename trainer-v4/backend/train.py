# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""The training worker: one process per run, started by the server.

  python -m backend.train <run folder>

Reads <run folder>/config.json, turns the songs into tokens (cached), trains a LoRA on Flash's language
model and writes checkpoints <run folder>_lora-eNN.safetensors into the run folder. Everything the interface shows
comes from <run folder>/progress.jsonl, one JSON event per line. A file named "stop" in the run folder
asks for a clean stop: the current state is saved as a checkpoint first. A file named "pause" asks the worker
to give the graphics memory back and wait; the training goes on from the same point once the file is removed.
"""
import gc, json, math, os, random, re, sys, time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

from . import comfyui, flash_dit, flash_lm, jobs, lora, paths, score_text, tokens
from .memory import Checkpointing

KINDS = ('plan', 'score', 'music', 'end')


class Run:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.cfg = json.loads((self.folder / 'config.json').read_text(encoding='utf-8'))
        self.log = open(self.folder / 'progress.jsonl', 'a', encoding='utf-8')
        # Lets a later session of the program find this worker if its window is closed while the training runs.
        self.mark = self.folder / 'worker.json'
        self.mark.write_text(json.dumps(dict(pid=os.getpid(), started=jobs.process_start(os.getpid()))), encoding='utf-8')

    def emit(self, kind, **data):
        line = json.dumps(dict(t=kind, time=round(time.time(), 1), **data), ensure_ascii=False)
        self.log.write(line + '\n'); self.log.flush()
        print(line, flush=True)

    def stop_requested(self):
        return (self.folder / 'stop').exists()

    def pause_requested(self):
        return (self.folder / 'pause').exists()

    def pause(self, move):
        """Give the graphics memory back while a file named "pause" is in the run folder. Returns the seconds it lasted.

        move(device) takes everything the training keeps on the graphics card to 'cpu' and back to 'cuda'. The
        process itself keeps a few hundred MB there (PyTorch's CUDA context); the rest is free for other programs.
        If the memory is no longer free when the file is removed, the pause goes on and the file is put back.
        A stop asked during the pause ends it with the model still in main memory: saving a LoRA needs no more.
        """
        start = time.time()
        message = {}
        while True:
            move('cpu'); gc.collect(); torch.cuda.empty_cache()
            self.emit('paused', **message)
            while self.pause_requested() and not self.stop_requested():
                time.sleep(1)
            if self.stop_requested():
                return time.time() - start
            try:
                move('cuda')
                break
            except torch.OutOfMemoryError:
                (self.folder / 'pause').write_text('pause', encoding='utf-8')
                message = dict(message='Not enough free graphics memory to continue: close the other programs, then press Reload and continue again')
        self.emit('resumed', seconds=round(time.time() - start))
        return time.time() - start


def optimizer_to(opt, device):
    """Move what an optimizer remembers about each weight (AdamW's running averages) to a device."""
    for state in opt.state.values():
        for key, value in state.items():
            if torch.is_tensor(value):
                state[key] = value.to(device)


def short_caption(caption, rng):
    parts = re.split(r'(?<=[.!?])\s+', caption.strip())
    return ' '.join(parts[:1 if len(parts) < 3 or rng.random() < 0.6 else 2])


def encode(tok, first_code, song, codes, trigger, mode, rng, score=None):
    """Token ids of one training example and, per token, what it is: 'prompt' (not learned), 'plan', 'score', 'music', 'end'.

    mode: 'full' = the whole description; 'short' = its first sentence or two; 'nocap' = no description at all.
    Seeing all three makes the LoRA work with long prompts, short prompts and no style prompt.
    score: the song's score, which then stands between the plan and the music, as when Flash is asked to write one.
    """
    if score:       # the plan is written before the score and agrees with it: what the song's files do not say comes from there
        song = dict(song, **{k: v for k, v in score_text.facts(score).items() if not song.get(k)})
    if mode == 'nocap':
        chat = flash_lm.chat_prompt('', song['lyrics'], bool(score))
        plan = flash_lm.plan_text(song, len(codes), with_caption=False)
    else:
        caption = short_caption(song['caption'], rng) if mode == 'short' else song['caption']
        chat = flash_lm.chat_prompt(trigger + caption, song['lyrics'], bool(score))
        plan = flash_lm.plan_text(song, len(codes))
    opening, written = flash_lm.score_block(score) if score else ('', '')
    enc = tok(chat + plan + opening + written + '\n\n', add_special_tokens=False, return_offsets_mapping=True)
    after_plan = len(chat) + len(plan)
    first, last = after_plan + len(opening), after_plan + len(opening) + len(written)
    kinds = ['plan' if len(chat) <= start < after_plan else 'score' if first <= start < last else 'prompt' for start, _ in enc['offset_mapping']]
    ids = enc['input_ids'] + [first_code + int(c) for c in codes] + [tok.convert_tokens_to_ids('<|im_end|>')]
    return ids, kinds + ['music'] * len(codes) + ['end']


def loss_parts(model, ids, kinds, backward=False, chunk=256, scaler=None):
    """Cross entropy per kind of token. The 280,000-wide output layer runs in chunks on a detached hidden state,
    so its memory does not grow with the song's length."""
    x = torch.tensor([ids], device='cuda')
    with torch.autocast('cuda', dtype=torch.float16):
        # no generation cache: with one, a layer recomputed under checkpointing would differ from its first run
        h = model.model(input_ids=x, use_cache=False).last_hidden_state
    hd = h.detach().requires_grad_(True) if backward else h
    kid = torch.tensor([KINDS.index(k) if k in KINDS else -1 for k in kinds], device='cuda')
    n = int((kid[1:] >= 0).sum())
    sums = torch.zeros(len(KINDS), device='cuda'); counts = torch.zeros(len(KINDS), device='cuda')
    for s in range(0, len(ids) - 1, chunk):
        tgt = x[0, s + 1:s + 1 + chunk]; k = kid[s + 1:s + 1 + chunk]
        with torch.autocast('cuda', dtype=torch.float16):
            logits = model.lm_head(hd[0, s:s + len(tgt)])
        l = F.cross_entropy(logits.float(), tgt, reduction='none')
        keep = k >= 0
        if backward and bool(keep.any()):
            loss = l[keep].sum() / n; (scaler.scale(loss) if scaler else loss).backward()
        with torch.no_grad():
            sums.index_add_(0, k[keep], l[keep].detach()); counts.index_add_(0, k[keep], torch.ones_like(l[keep]))
    if backward:
        h.backward(hd.grad)
    model.loop_injection.write = None
    return {name: float(sums[i] / counts[i]) for i, name in enumerate(KINDS) if counts[i] > 0}


def prepare(run, songs, kind, lm_dir=None):
    """Tokens for every song; the tokenizer is loaded only if some song is not in the cache yet.

    lm_dir: the lm folder of the Flash model, for the tokenizer that is Flash's own language model. That one reads
    the audio encoder's latent of each song, so the latents are made first and the encoder leaves the card.
    """
    tokenizer = None
    if paths.TOKENIZERS[kind].get('engine') == 'lm':
        from . import latents
        encoder = None
        for song in songs:
            try:
                if tokens.cached(song['path'], kind, song) is None and latents.cached(song['path']) is None:
                    if encoder is None:
                        run.emit('stage', stage='encoder', message='Loading the audio encoder')
                        encoder = latents.load_encoder('cuda')
                    latents.song_latent(encoder, song['path'])
            except Exception:
                pass                    # reported below, where the song's tokens are asked for
            if run.stop_requested():
                break
        loaded = encoder is not None
        del encoder
        gc.collect(); torch.cuda.empty_cache()
        if run.stop_requested():
            return []
        if loaded:
            run.emit('stage', stage='tokens', message='Converting songs to tokens')
    out = []
    for i, song in enumerate(songs, 1):
        try:
            if tokens.cached(song['path'], kind, song) is None and tokenizer is None:
                run.emit('stage', stage='tokenizer', message='Loading the audio tokenizer')
                tokenizer = tokens.load_tokenizer(kind, 'cuda', lm_dir)
            codes, head, tail = tokens.song_tokens(tokenizer, song['path'], kind, song)
            out.append(codes)
            run.emit('tokenize', i=i, n=len(songs), name=song['name'], tokens=int(len(codes)), seconds=round(len(codes) / 25))
        except Exception as error:
            out.append(None)
            run.emit('skip', name=song['name'], reason=f'audio not converted to tokens: {error}')
        if run.stop_requested():
            break
    del tokenizer
    gc.collect(); torch.cuda.empty_cache()    # the tokenizer may be a whole language model: it must be gone before the next loads
    return out


def main(folder):
    run = Run(folder)
    cfg = run.cfg
    kind = cfg.get('tokenizer') or paths.OLD_RUNS_TOKENIZER
    try:
        if not torch.cuda.is_available():
            raise RuntimeError('No NVIDIA graphics card available to PyTorch')
        torch.manual_seed(cfg.get('seed', 7)); rng = random.Random(cfg.get('seed', 7))
        gpu = torch.cuda.get_device_properties(0)
        run.emit('start', gpu=gpu.name, vram_gb=round(gpu.total_memory / 2**30, 1), songs=len(cfg['songs']))

        run.emit('stage', stage='tokens', message='Converting songs to tokens')
        all_codes = prepare(run, cfg['songs'], kind, Path(cfg['model_dir']) / 'lm')
        if run.stop_requested():
            run.emit('stopped', message='Stopped before training began'); return
        for s, c in zip(cfg['songs'], all_codes):
            if c is not None and len(c) < 250:
                run.emit('skip', name=s['name'], reason='under 10 seconds of sound once the silence is removed')
        data = [(s, c) for s, c in zip(cfg['songs'], all_codes) if c is not None and len(c) >= 250]
        train = [(s, c) for s, c in data if s.get('role') != 'held']
        held = [(s, c) for s, c in data if s.get('role') == 'held']
        if not train:
            raise RuntimeError('No usable song for training')
        if run.stop_requested():
            run.emit('stopped', message='Stopped before training began'); return

        run.emit('stage', stage='model', message='Loading the Flash model')
        tok, model, layout = flash_lm.load_lm(Path(cfg['model_dir']) / 'lm', 'cuda', torch.float16)
        first_code = flash_lm.music_token_range(tok)
        flash_lm.use_light_attention(model); flash_dit.use_fast_delta_rule()
        memory = Checkpointing(len(layout), cfg.get('checkpointing', 'auto'))
        params = lora.add_lora(model, layout, cfg['rank'], cfg['alpha'], cfg['dropout'], memory)
        trigger = (cfg.get('trigger') or '').strip()
        trigger = trigger + ', ' if trigger else ''
        limit = int(cfg['max_tokens'])

        def example(song, codes, mode, score=None):
            ids, kinds = encode(tok, first_code, song, codes, trigger, mode, rng, score)
            return ids[:limit], kinds[:limit]        # only songs longer than the card can hold lose their tail

        # The songs' scores: that part of the examples of a song that has one carries it, the others do not, so the LoRA
        # knows both ways of working. A score so long that it leaves under two fifths of the length to the music is left out.
        share = float(cfg.get('score_share') or 0) / 100
        sheets, too_long = {}, 0
        for song, codes in data:
            if share > 0 and song.get('score'):
                if len(encode(tok, first_code, song, [], trigger, 'full', rng, song['score'])[0]) <= limit * 0.6:
                    sheets[song['path']] = song['score']
                else:
                    too_long += 1

        accum = max(1, int(cfg.get('accum', 1)))
        total = math.ceil(len(train) * cfg['epochs'] / accum)
        warmup = max(3, round(total * 0.05))
        opt = torch.optim.AdamW(params.values(), lr=cfg['lr'], betas=(0.9, 0.99), weight_decay=0.01)
        sched = torch.optim.lr_scheduler.LambdaLR(
            opt, lambda s: min(1.0, (s + 1) / warmup) * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * min(1.0, s / total)))))
        def move(device):         # for a pause: the model, the LoRA and the optimizer's memory
            model.loop_injection.write = None      # left from the last song; the next one writes its own
            model.to(device); params.to(device); optimizer_to(opt, device)

        check = {'train': [example(s, c, 'full') for s, c in train[:3]]}
        if held:
            check['held'] = [example(s, c, 'full') for s, c in held]
        # The best LoRA is judged on the same number with or without scores; these two are only shown: the music of the
        # held-out songs when their score is given, and the score itself.
        sheet_check = [example(s, c, 'full', sheets[s['path']]) for s, c in held if s['path'] in sheets]
        cut = sum(len(c) + 1200 > limit for _, c in train)

        @torch.no_grad()
        def verify(step, epoch):
            lora.set_training(model, False)
            out = {}
            for name, rows in check.items():
                torch.cuda.empty_cache()
                out[name] = round(float(np.mean([loss_parts(model, ids, kinds)['music'] for ids, kinds in rows])), 4)
            if sheet_check:
                rows = []
                for ids, kinds in sheet_check:
                    torch.cuda.empty_cache()
                    rows.append(loss_parts(model, ids, kinds))
                out['held_given_score'], out['held_score'] = (round(float(np.mean([r[k] for r in rows])), 4) for k in ('music', 'score'))
            lora.set_training(model, True)
            torch.cuda.empty_cache()
            run.emit('val', step=step, epoch=round(epoch, 2), **out)
            return out

        def save(epoch, step, name=None):
            name = name or jobs.lora_name(run.folder.name, f'e{int(round(epoch)):02d}')
            meta = dict(rank=cfg['rank'], alpha=cfg['alpha'], step=step, epoch=round(epoch, 2), trigger=trigger.strip(', '),
                        base='ACE-Music-V1-Flash', tokenizer=kind, songs_with_score=sum(s['path'] in sheets for s, _ in train))
            lora.save_lora(params, run.folder / name, meta)
            if cfg.get('comfyui'):
                comfyui.save(params, run.folder / name, meta)
            run.emit('saved', file=name, epoch=round(epoch, 2), step=step)
            return name

        # "Only the best": with a held-out song, a LoRA is saved only when the held-out loss reaches a new low,
        # and the previous best file is deleted. Without held-out songs there is nothing to judge by: save_every applies.
        keep_best = bool(cfg.get('keep_best')) and bool(held)
        patience = float(cfg.get('patience') or 0) if held else 0.0      # epochs without a clear improvement before stopping
        min_delta = float(cfg.get('min_delta') or 0.0)
        best = dict(loss=None, file=None, epoch=None)                    # lowest held-out loss and the file saved for it
        mark = dict(loss=None, epoch=0.0)                                # last clear improvement, for patience

        def judge(held_loss, step, epoch):
            """After a check: keep the best LoRA and say whether training should stop early."""
            if keep_best and (best['loss'] is None or held_loss < best['loss']):
                old = best['file']
                name = save(epoch, step)
                if old and old != name:
                    (run.folder / old).unlink(missing_ok=True)
                    comfyui.remove(run.folder / old)
                best.update(loss=held_loss, file=name, epoch=round(epoch, 2))
            elif held and (best['loss'] is None or held_loss < best['loss']):
                best.update(loss=held_loss, epoch=round(epoch, 2))
            if mark['loss'] is None or held_loss < mark['loss'] - min_delta:
                mark.update(loss=held_loss, epoch=epoch)
                return False
            return patience > 0 and epoch - mark['epoch'] >= patience - 1e-6

        run.emit('stage', stage='training', message='Training', total=total, train=len(train), held=len(held),
                 parameters_m=round(sum(p.numel() for p in params.values()) / 1e6, 1), truncated=cut, warmup=warmup,
                 with_score=sum(s['path'] in sheets for s, _ in train), score_too_long=too_long, score_share=round(share * 100))
        model.eval(); lora.set_training(model, True)
        base = verify(0, 0)
        if held:
            mark['loss'] = base['held']      # the untouched model is the bar the first improvements are measured against
        step = seen = done_tokens = 0; t0 = time.time(); recent = []; kept = []
        next_save = float(cfg['save_every']); next_val = float(cfg['val_every'])
        stopped = early = False
        while step < total and not stopped and not early:
            order = train[:]; rng.shuffle(order)
            fitted = 0
            for song, codes in order:
                if run.pause_requested():
                    t0 += run.pause(move)
                    if run.stop_requested():
                        stopped = True
                        break
                r = rng.random(); mode = 'full' if r < 0.6 else 'short' if r < 0.85 else 'nocap'
                sheet = sheets.get(song['path'])     # asked only of songs that have one: without scores nothing changes
                ids, kinds = example(song, codes, mode, sheet if sheet and rng.random() < share else None)
                res = None
                # what the songs before this one left in the same step, to go back to if this one has to be tried again
                before = [p.grad.clone() for p in params.values()] if memory.auto and seen % accum else None
                for full in (False, True):      # out of memory with some layers not checkpointed: once more with all of them
                    torch.cuda.empty_cache()   # cached blocks of other sizes would push the next song into slow shared memory
                    layers_kept = memory.plan(len(ids), full)
                    try:
                        res = loss_parts(model, ids, kinds, backward=True)
                    except torch.OutOfMemoryError:
                        model.loop_injection.write = None
                    if res is not None:
                        memory.done(); kept.append(layers_kept)
                        break
                    if not layers_kept:
                        break
                    memory.failed()
                    opt.zero_grad(set_to_none=True)
                    for p, g in zip(params.values(), before or ()):
                        p.grad = g
                before = None
                if res is None:
                    opt.zero_grad(set_to_none=True); torch.cuda.empty_cache()
                    seen -= seen % accum
                    run.emit('skip', name=song['name'], reason=f'not enough graphics memory for {len(ids)} tokens: lower the maximum length')
                    continue
                done_tokens += len(ids); seen += 1; fitted += 1; recent.append(res['music'])
                if seen % accum == 0:
                    for p in params.values():
                        if p.grad is not None:
                            p.grad.div_(accum)
                    torch.nn.utils.clip_grad_norm_(params.values(), 1.0)
                    opt.step(); sched.step(); opt.zero_grad(set_to_none=True); step += 1
                    epoch = seen / len(train); el = time.time() - t0
                    run.emit('step', step=step, total=total, epoch=round(epoch, 2), loss=round(float(np.mean(recent)), 4),
                             tok_s=round(done_tokens / el), peak_gb=round(memory.peak / 2**30, 1),
                             reserved_gb=round(memory.reserved / 2**30, 1), kept=round(sum(kept) / len(kept)), layers=memory.layers, eta_min=round((total - step) * el / step / 60, 1),
                             lr=sched.get_last_lr()[0])
                    recent = []; kept = []
                    if epoch >= next_val or step == total:
                        out = verify(step, epoch)
                        while next_val <= epoch:
                            next_val += float(cfg['val_every'])
                        if 'held' in out and judge(out['held'], step, epoch):
                            early = True
                    if not keep_best and (epoch >= next_save or step == total or early):
                        save(epoch, step)
                        while next_save <= epoch:
                            next_save += float(cfg['save_every'])
                    if step >= total or early:
                        break
                if run.stop_requested():
                    stopped = True
                    break
            if not fitted and not stopped and not early and step < total:
                raise RuntimeError('No song fits in the graphics memory: lower the maximum length')
        best_text = f'{best["file"]} (epoch {best["epoch"]:g})' if best['file'] else None
        if stopped and keep_best and best['file']:
            run.emit('stopped', message=f'Training stopped: the best LoRA is {best_text}')
        elif stopped:
            name = save(seen / len(train), step, jobs.lora_name(run.folder.name, 'stopped'))
            run.emit('stopped', message=f'Training stopped: the state reached is saved in {name}')
        elif early:
            message = f'Stopped early: no clear improvement on the held-out songs for {patience:g} epochs'
            run.emit('done', minutes=round((time.time() - t0) / 60, 1), early=True,
                     message=message + (f'. Best LoRA: {best_text}' if best_text else ''))
        else:
            run.emit('done', minutes=round((time.time() - t0) / 60, 1), message=f'Best LoRA: {best_text}' if best_text else None)
    except Exception as error:
        import traceback
        traceback.print_exc()
        run.emit('error', message=f'{type(error).__name__}: {error}')
        sys.exit(1)
    finally:
        run.mark.unlink(missing_ok=True)
        (run.folder / 'pause').unlink(missing_ok=True)


if __name__ == '__main__':
    main(sys.argv[1])
