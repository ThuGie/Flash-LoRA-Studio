# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""Runs: one folder per training under data/runs, a worker process for each one in progress (one per graphics card), and merges."""
import json, os, re, signal, subprocess, sys, threading, time
from pathlib import Path

from . import comfyui, paths

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
# On Linux a worker gets a session of its own, so that Ctrl+C in the terminal, or closing it, does not end the
# training: the same thing that having no console window does on Windows.
DETACHED = {} if os.name == 'nt' else dict(start_new_session=True, stdin=subprocess.DEVNULL)
_workers = {}            # run name -> Popen, for the trainings this session started
_starting = threading.Lock()
_merges = {}             # (run, checkpoint, strength) -> dict(state, error, folder)


def safe_name(text):
    return re.sub(r'[^A-Za-z0-9_.-]+', '-', str(text)).strip('-.')[:60] or 'training'


def lora_name(run, tag, part=''):
    """The file a run saves a LoRA in: "<run folder>_lora-<tag>.safetensors" ("<run folder>_dit_lora-<tag>" for the DiT).

    The run's name comes first, so the file still says which training made it once it is copied somewhere else.
    Only letters, digits, "-" and "_", and at most 60 characters before the extension: what Lucere Frequenza Studio
    accepts as the name of an imported LoRA.
    """
    prefix = re.sub(r'[^A-Za-z0-9_-]+', '-', str(run)).strip('-_')[:42 if part else 46] or 'training'
    return f'{prefix}_{part}_lora-{tag}.safetensors' if part else f'{prefix}_lora-{tag}.safetensors'


def saved_file(folder, name):
    """A saved LoRA of a run, by the name its event gives. Runs made before the run's name went into the file wrote
    "lora-<tag>.safetensors": one of those renamed by hand to the newer name is still found. None if it is gone."""
    if (folder / name).is_file():
        return name
    old = re.fullmatch(r'lora-([A-Za-z0-9]+)\.safetensors', name)
    renamed = lora_name(folder.name, old.group(1)) if old else None
    return renamed if renamed and (folder / renamed).is_file() else None


def process_start(pid):
    """When the process with this id started (an opaque number), or None if no such process is running.

    A process id alone is not enough to recognise a worker: the system gives the ids of ended processes to new ones.
    """
    if os.name != 'nt':
        if os.path.exists('/proc/self/stat'):       # Linux: the start time is the 22nd field of /proc/<pid>/stat
            try:
                with open(f'/proc/{int(pid)}/stat', encoding='utf-8', errors='replace') as f:
                    fields = f.read().rpartition(')')[2].split()      # what follows the name, which may hold spaces
                return None if fields[0] == 'Z' else int(fields[19])   # Z: ended, only its exit code is still kept
            except (OSError, ValueError, IndexError):
                return None
        try:                                        # no /proc: only whether such a process exists
            os.kill(int(pid), 0)
            return 1
        except OSError:
            return None
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32')
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, int(pid))        # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        code = wintypes.DWORD()
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:      # 259 = still running
            return None
        if not kernel.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            return None
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


def _left_running():
    """{run name: process id} of the workers started by an earlier session of the program and still at work.

    Closing the program's window does not end a training: the worker writes worker.json into its run folder
    (see train.py) so that the next session finds it instead of showing the run as interrupted.
    """
    found = {}
    for mark in paths.RUNS.glob('*/worker.json'):
        try:
            info = json.loads(mark.read_text(encoding='utf-8'))
            if process_start(info['pid']) == info['started']:
                found[mark.parent.name] = int(info['pid'])
        except Exception:
            pass
    return found


def _alive():
    """{run name: process id} of every training in progress, the ones started first coming first."""
    for name in [n for n, proc in list(_workers.items()) if proc.poll() is not None]:
        _workers.pop(name, None)
    return {**_left_running(), **{name: proc.pid for name, proc in list(_workers.items())}}


def running():
    """[dict(name, gpu)] of the trainings in progress. gpu: the uuid of the card each works on, None if its run does not say."""
    out = []
    for name in _alive():
        try:
            card = json.loads((paths.RUNS / name / 'config.json').read_text(encoding='utf-8')).get('gpu') or {}
        except Exception:
            card = {}
        out.append(dict(name=name, gpu=card.get('uuid')))
    return out


def start(config, env=None, free=lambda: True):
    """Create the run folder and start the worker. Returns the run's name.

    env: what to add to the worker's environment (the card it may see). free(): asked when no other start can come in
    between, whether that card is still free.
    """
    with _starting:
        if not free():
            raise ValueError('This graphics card is already in use by a training')
        return _start(config, env or {})


def _start(config, extra):
    name = safe_name(config.get('name') or 'training')
    folder = paths.RUNS / name
    n = 2
    while folder.exists():
        folder = paths.RUNS / f'{name}-{n}'; n += 1
    folder.mkdir(parents=True)
    config = dict(config, name=folder.name)
    (folder / 'config.json').write_text(json.dumps(config, indent=1, ensure_ascii=False), encoding='utf-8')
    env = dict(os.environ, PYTORCH_CUDA_ALLOC_CONF='expandable_segments:True', PYTHONUTF8='1', PYTHONIOENCODING='utf-8',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TOKENIZERS_PARALLELISM='false', **extra)
    worker = 'backend.train_dit' if config.get('target') == 'dit' else 'backend.train'
    proc = subprocess.Popen([sys.executable, '-u', '-m', worker, str(folder)], cwd=str(paths.ROOT), env=env,
                            stdout=open(folder / 'log.txt', 'w', encoding='utf-8'), stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                            **DETACHED)
    _workers[folder.name] = proc
    return folder.name


def _pick(name, alive):
    """The training a button is for. Without a name there must be only one."""
    if name is None and len(alive) == 1:
        return next(iter(alive))
    if name is None and alive:
        raise ValueError('Several trainings are running: say which one')
    return name if name in alive else None


def stop(name=None, force=False):
    """Ask a training's worker to save and stop; with force, end the process now."""
    alive = _alive()
    name = _pick(name, alive)
    if not name:
        return
    pid = alive[name]
    if not force:
        (paths.RUNS / name / 'stop').write_text('stop', encoding='utf-8')
    elif os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True, creationflags=NO_WINDOW)
    else:
        try:
            os.killpg(pid, signal.SIGKILL)        # the worker leads a process group of its own (see DETACHED)
        except OSError:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass                              # it ended in the meantime


def pause(name=None, on=True):
    """Ask a training's worker to give the graphics memory back and wait (on), or to load the model again and go on."""
    name = _pick(name, _alive())
    if not name:
        raise ValueError('No training is running')
    mark = paths.RUNS / name / 'pause'
    if on:
        mark.write_text('pause', encoding='utf-8')
    else:
        mark.unlink(missing_ok=True)


def events(folder):
    out = []
    f = Path(folder) / 'progress.jsonl'
    if f.is_file():
        for line in f.read_text(encoding='utf-8', errors='replace').splitlines():
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def summary(folder, detail=False, live=...):
    """What the interface shows for one run, rebuilt from its event log. live: the names of the trainings in progress, if already known."""
    folder = Path(folder)
    try:
        cfg = json.loads((folder / 'config.json').read_text(encoding='utf-8'))
    except Exception:
        return None
    ev = events(folder)
    last = lambda kind: next((e for e in reversed(ev) if e['t'] == kind), None)
    active = folder.name in (_alive() if live is ... else live)
    state = 'running' if active else 'done' if last('done') else 'stopped' if last('stopped') else 'error' if last('error') else 'interrupted'
    stage = last('stage'); step = last('step'); start_ev = last('start')
    # a pause: asked with the "pause" file, in effect once the worker says so, over when it says "resumed"
    asked = active and (folder / 'pause').exists()
    turn = next((e for e in reversed(ev) if e['t'] in ('paused', 'resumed')), None)
    off = active and bool(turn) and turn['t'] == 'paused'
    pause = ('paused' if asked else 'resuming') if off else 'pausing' if asked else None
    out = dict(name=folder.name, state=state, created=folder.stat().st_ctime, folder=str(folder),
               config={k: v for k, v in cfg.items() if k != 'songs'},
               songs=dict(train=sum(s.get('role') != 'held' for s in cfg['songs']), held=sum(s.get('role') == 'held' for s in cfg['songs']),
                          score=sum(bool(s.get('score')) for s in cfg['songs'])),
               stage=stage, step=step, gpu=start_ev, pause=pause, pause_message=turn.get('message') if off else None, error=(last('error') or {}).get('message'), message=(last('stopped') or last('done') or {}).get('message'), early=bool((last('done') or {}).get('early')),
               minutes=(last('done') or {}).get('minutes'),
               checkpoints=[dict(file=file, epoch=e['epoch'], step=e['step'], mb=_mb(folder / file), comfyui_mb=_mb(comfyui.path(folder / file)))
                            for e in ev if e['t'] == 'saved' for file in [saved_file(folder, e['file'])] if file],
               comfyui_folder=str(folder / comfyui.FOLDER),
               vals=[{k: e[k] for k in ('step', 'epoch', 'train', 'held', 'held_given_score', 'held_score') if k in e} for e in ev if e['t'] == 'val'],
               skipped=[dict(name=e['name'], reason=e['reason']) for e in ev if e['t'] == 'skip'],
               tokenized=[e for e in ev if e['t'] == 'tokenize'][-1:] or None,
               merged=merged(folder))
    if detail:
        out['steps'] = [dict(step=e['step'], epoch=e['epoch'], loss=e['loss']) for e in ev if e['t'] == 'step']
        log = folder / 'log.txt'
        text = log.read_text(encoding='utf-8', errors='replace') if log.is_file() else ''
        out['log'] = '\n'.join(l for l in text.splitlines() if not l.startswith('{"t"'))[-4000:]
    return out


def _mb(file):
    """A file's size in MB, or None if it is not there (a LoRA without a ComfyUI copy)."""
    return round(file.stat().st_size / 1e6) if file.is_file() else None


def all_runs():
    if not paths.RUNS.exists():
        return []
    live = _alive()
    runs = [summary(f, live=live) for f in paths.RUNS.iterdir() if f.is_dir()]
    return sorted([r for r in runs if r], key=lambda r: r['created'], reverse=True)


# ---------------------------------------------------------------- merged models
def merged(folder):
    out = []
    root = Path(folder) / 'models'
    for f in sorted(root.iterdir()) if root.exists() else []:
        if not (f / 'info.json').is_file():
            continue
        info = json.loads((f / 'info.json').read_text(encoding='utf-8'))
        # the one file a build writes new: the language model's weights, or the DiT's
        new = f / ('dit/weights.safetensors' if info.get('target') == 'dit' else 'lm/model.safetensors')
        if new.is_file():
            out.append(dict(info, folder=str(f), name=f.name, gb=round(new.stat().st_size / 1e9, 1)))
    return out


def delete_checkpoint(run, file):
    """Delete one saved LoRA of a run, and its ComfyUI copy. Models already built from it keep working."""
    folder = paths.RUNS / safe_name(run)
    target = folder / Path(str(file)).name
    if not re.fullmatch(r'(?:[A-Za-z0-9_-]+_)?lora-[A-Za-z0-9]+\.safetensors', target.name) or not target.is_file():
        raise ValueError('Checkpoint not found')
    if any(k[0] == folder.name and k[1] == target.name and v['state'] == 'running' for k, v in _merges.items()):
        raise ValueError('A model is being built from this LoRA: wait for it to finish')
    target.unlink()
    comfyui.remove(target)


def delete_model(run, name):
    """Delete one built model of a run (4 to 6 GB). The original model its links point to is left alone."""
    from . import lora
    folder = paths.RUNS / safe_name(run)
    target = folder / 'models' / Path(str(name)).name
    if target.parent != folder / 'models' or not (target / 'info.json').is_file():
        raise ValueError('Model not found')
    if any(v['state'] == 'running' and Path(v['folder']) == target for v in _merges.values()):
        raise ValueError('This model is still being built')
    lora.remove_merged(target)
    for key in [k for k, v in _merges.items() if Path(v['folder']) == target]:
        del _merges[key]


def merge_state(run):
    return [dict(checkpoint=k[1], strength=k[2], **v) for k, v in _merges.items() if k[0] == run]


def merge(run, checkpoint, strength, model_dir):
    folder = paths.RUNS / safe_name(run)
    source = folder / Path(checkpoint).name
    if not source.is_file():
        raise ValueError('Checkpoint not found')
    strength = float(strength)
    key = (folder.name, source.name, strength)
    if _merges.get(key, {}).get('state') == 'running':
        return
    out = folder / 'models' / f'{source.stem}-x{strength:g}'
    _merges[key] = dict(state='running', error=None, folder=str(out))

    def work():
        # a LoRA says in its own file which part of Flash it is for
        code = ('import sys,json;from pathlib import Path;from safetensors import safe_open;from backend import lora,flash_dit;'
                'f=safe_open(sys.argv[2],"pt");target="dit" if (f.metadata() or {}).get("target")=="dit" else "lm";del f;'
                'n=(flash_dit if target=="dit" else lora).merge(sys.argv[1],sys.argv[2],sys.argv[3],float(sys.argv[4]));'
                'Path(sys.argv[3],"info.json").write_text(json.dumps(dict(checkpoint=Path(sys.argv[2]).name,strength=float(sys.argv[4]),weights=n,target=target)))')
        r = subprocess.run([sys.executable, '-c', code, str(model_dir), str(source), str(out), str(strength)], cwd=str(paths.ROOT),
                           capture_output=True, text=True, creationflags=NO_WINDOW)
        _merges[key] = dict(state='done' if r.returncode == 0 else 'error', error=None if r.returncode == 0 else (r.stderr or r.stdout)[-500:], folder=str(out))

    threading.Thread(target=work, daemon=True).start()
