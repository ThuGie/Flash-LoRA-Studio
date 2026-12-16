# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""Scores for the songs that have none, written by a model that listens to them.

Flash can write a score (ABC notation) before the music, and then follows it. A LoRA trained only on examples without
one has never worked that way; with "<song>.abc" next to the audio, part of the examples carry the score (train.py).

The model is SheetSage2-Refined: it hears bars, sections, key, chords and melody, and score_text.py lays them out the
way Flash does. Its code is MIT, its weights are for non-commercial use only (CC BY-NC 4.0), so it is downloaded only
when asked. What is downloaded, from where and with which SHA-256 is in paths.py.

  fetch()              run in a helper process: download and check
  start(folder, ..)    write "<song>.abc" for every song of the folder that has none
  python -m backend.scores   the worker: songs on standard input, one JSON line of progress at a time on standard output
A file that is already there is never replaced.
"""
import json, os, subprocess, sys, threading
from pathlib import Path

from . import captioner, dataset, paths, score_text

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
DETACHED = {} if os.name == 'nt' else dict(start_new_session=True)      # Ctrl+C in the terminal is for the program
NEEDED_GB = 6.5             # free graphics memory to start with: 5.2 GB were measured in use, whatever the length
LIFT_VOCAL = 12             # the model writes the sung part one octave under where Flash writes it (8 songs out of 8)
# How the model is asked, best first: (chord vocabulary, whether its helper models correct it). With either
# vocabulary it now and then answers "no chord" for a whole song; the next way then usually finds them.
WAYS = (('chord_full', True), ('chord_detail', False), ('chord_detail', True), ('chord_full', False))


# ---------------------------------------------------------------- the files
def _pins():
    return {item['name']: item['sha256'] for item in paths.SCORER['files']}


def installed():
    try:
        if json.loads((paths.SCORER['folder'] / 'installed.json').read_text(encoding='utf-8')) != _pins():
            return False
    except Exception:
        return False
    return all(item['place'].is_file() and item['place'].stat().st_size == item['bytes'] for item in paths.SCORER['files'])


def total_bytes():
    return sum(item['bytes'] for item in paths.SCORER['files'])


def fetch():
    """Download what is missing and check every file (helper process)."""
    marker = paths.SCORER['folder'] / 'installed.json'
    marker.unlink(missing_ok=True)
    for item in paths.SCORER['files']:
        captioner._download(item)
    marker.write_text(json.dumps(_pins(), indent=1), encoding='utf-8')
    print('installed', flush=True)


# ---------------------------------------------------------------- the songs
def score_file(audio):
    return Path(audio).with_suffix('.abc')


def needs_score(song):
    """No score file yet, and audio the model can be given."""
    return not score_file(song['path']).exists() and song['seconds'] is not None and song['seconds'] >= 20


# ---------------------------------------------------------------- the job (in the program)
_job = dict(state='idle')
_lock, _stop = threading.Lock(), threading.Event()
_worker = None


def busy():
    return _job['state'] == 'running'


def job():
    return dict(_job, written=list(_job.get('written', [])), failed=list(_job.get('failed', [])), notes=list(_job.get('notes', [])))


def start(folder, free_gb=None, card=None, env=None):
    """Write the missing scores of a folder, in the background. Returns how many songs it will listen to.
    card: the uuid of the graphics card to use, env: what makes the worker see that one only."""
    if not installed():
        raise ValueError('SheetSage2-Refined is not installed yet')
    with _lock:
        if busy():
            raise ValueError('Scores are already being written')
        songs = [song for song in dataset.scan(folder)['songs'] if needs_score(song)]
        if not songs:
            raise ValueError('No song without a score in this folder')
        if free_gb is not None and free_gb < NEEDED_GB:
            raise ValueError(f'Not enough free graphics memory to listen to the songs: {NEEDED_GB} GB are needed, '
                             f'{round(free_gb, 1)} GB are free. Close the programs that are using the graphics card')
        _stop.clear()
        _job.clear()
        _job.update(state='running', folder=str(Path(folder)), total=len(songs), done=0, current='', written=[], failed=[],
                    notes=[], error=None, loading=True, gpu=card)
        threading.Thread(target=_follow, args=(songs, env or {}), name='scores', daemon=True).start()
        return len(songs)


def stop():
    _stop.set()
    if _worker is not None and _worker.poll() is None:
        _worker.terminate()


def _follow(songs, extra):
    """Run the worker and keep the job's state up to date with what it says."""
    global _worker
    paths.DATA.mkdir(parents=True, exist_ok=True)
    finished = False
    try:
        with open(paths.DATA / 'scores.log', 'w', encoding='utf-8', errors='replace') as log:
            env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8', HF_HUB_OFFLINE='1', **extra)
            _worker = subprocess.Popen([sys.executable, '-u', '-m', 'backend.scores'], cwd=str(paths.ROOT), env=env, text=True,
                                       encoding='utf-8', stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                       creationflags=NO_WINDOW, **DETACHED)
            # The worker must not outlive this program, holding the graphics memory. On Windows the two are tied together;
            # elsewhere its standard input stays open as long as this program lives, and the worker ends when it closes.
            if os.name == 'nt':
                captioner._tie_to_me(_worker)
            _worker.stdin.write(json.dumps([{k: song[k] for k in ('name', 'path', 'lyrics', 'bpm')} for song in songs]) + '\n')
            _worker.stdin.flush()
            if os.name == 'nt':
                _worker.stdin.close()
            if _stop.is_set():
                _worker.terminate()
            for line in _worker.stdout:
                try:
                    said = json.loads(line)
                except ValueError:
                    continue
                kind, name = said.get('t'), said.get('name')
                if kind == 'song':
                    _job.update(loading=False, current=name)
                elif kind == 'written':
                    _job['written'].append(name)
                    _job['notes'] += [dict(name=name, note=note) for note in said.get('notes', [])]
                elif kind == 'failed':
                    _job['failed'].append(dict(name=name, error=said['error']))
                elif kind == 'error':
                    _job['error'] = said['error']
                elif kind == 'end':
                    finished = True
                if kind in ('written', 'failed'):
                    _job['done'] += 1
            _worker.wait()
            if not finished and not _job['error']:
                _job['error'] = 'SheetSage2-Refined stopped while working: see scores.log in the data folder'
    except Exception as error:
        _job['error'] = str(error)[:300]
    if _stop.is_set():
        _job['error'] = None
    _job.update(state='stopped' if _stop.is_set() else 'error' if _job['error'] else 'done', current='', loading=False)


# ---------------------------------------------------------------- the worker (a process of its own: it loads torch)
def listen(model, wave):
    """The events of one song, asked in the next way when a whole song comes back without chords."""
    best, terms = None, model.rescoring
    for vocabulary, corrected in WAYS:
        model.rescoring = terms if corrected else {}
        try:
            events = model.transcribe([wave], tuple(vocabulary if p.startswith('chord') else p for p in model.prompts))[0]
        finally:
            model.rescoring = terms
        chords = [e['values']['chord'] for e in events if 'chord' in e['values']]
        empty = sum(c == 'N' for c in chords) / len(chords) if chords else 1.0
        if best is None or empty < best[0]:
            best = (empty, events)
        if empty < 0.5:
            break
    return best


def write_score(song, events, empty):
    """The score of one song and what the person should look at in it. Raises ValueError when it must not be used."""
    from . import flash_lm              # it loads torch, which the program itself has no need of
    sung = sum(note['track'] == 0 for e in events for note in e['values'].get('melody', []))
    if not sung and not flash_lm._instrumental(song['lyrics']):
        raise ValueError('the voice was not told apart from the instruments: no score written, the song is studied without one')
    text = score_text.convert(events, LIFT_VOCAL)
    wrong = score_text.problem(text)
    if wrong:
        raise ValueError(f'the score came out unusable: {wrong}')
    notes = []
    if empty >= 0.5:
        notes.append('no chords were heard in most of the song')
    bpm = score_text.facts(text)['bpm']
    if song.get('bpm') and abs(bpm / float(song['bpm']) - 1) > 0.04:
        notes.append(f'the score says {bpm} BPM, the song\'s file says {float(song["bpm"]):g}: one of the two is wrong')
    return text, notes


def work():
    say = lambda kind, **data: print(json.dumps(dict(t=kind, **data), ensure_ascii=False), flush=True)
    songs = json.loads(sys.stdin.readline())

    def leave_with_the_program():
        sys.stdin.read()                # returns only when the program that started this process has closed it, or ended
        os._exit(1)
    if os.name != 'nt':                 # on Windows a pending read on standard input blocks the loading of torch
        threading.Thread(target=leave_with_the_program, daemon=True).start()
    try:
        # this folder's code is about to be run: it must still be the code that was read
        for item in paths.SCORER['files']:
            if item['name'].endswith('.py') and captioner._sha256(item['place']) != item['sha256']:
                raise RuntimeError(f'{item["name"]} is not the expected file (its SHA-256 differs): delete it and get it again')
        sys.path.insert(0, str(paths.SCORER['folder'] / 'code'))
        import torch
        from sheetsage2_refined import SheetSage2Refined
        from sheetsage2_refined.transcribe import load_waveform
        if not torch.cuda.is_available():
            raise RuntimeError('No NVIDIA graphics card available to PyTorch')
        model = SheetSage2Refined.load(paths.SCORER['folder'] / 'model', 'cuda')
        for song in songs:
            say('song', name=song['name'])
            target = score_file(song['path'])
            try:
                if target.exists():
                    raise FileExistsError
                empty, events = listen(model, load_waveform(Path(song['path'])))
                text, notes = write_score(song, events, empty)
                with open(target, 'x', encoding='utf-8', newline='\n') as out:
                    out.write(text)
                say('written', name=song['name'], notes=notes)
            except FileExistsError:
                say('failed', name=song['name'], error=f'{target.name} is already there: left as it is')
            except Exception as error:
                if not isinstance(error, ValueError):
                    import traceback
                    traceback.print_exc()
                say('failed', name=song['name'], error=str(error)[:300] or type(error).__name__)
            torch.cuda.empty_cache()
        say('end')
    except Exception as error:
        import traceback
        traceback.print_exc()
        say('error', error=str(error)[:300] or type(error).__name__)
    sys.stdout.flush()
    os._exit(0)                         # the thread above may be waiting on standard input: do not wait for it


if __name__ == '__main__':
    work()
