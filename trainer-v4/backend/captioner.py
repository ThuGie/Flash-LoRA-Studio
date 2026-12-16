# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""Captions and lyrics for the songs that have none, written by two models that listen to them.

The models are the ACE-Step Captioner (the one the ACE-Step team labelled its own training songs with) and its twin,
the ACE-Step Transcriber, in the compact form that llama.cpp runs. llama.cpp's server is started for the time the
songs take and stopped at the end, so the graphics memory is the trainer's again. What is downloaded, from where
and with which SHA-256 is in paths.py.

  fetch()                  run in a helper process: download, check, put the engine together
  fetch_transcriber()      the same for the transcriber's two files
  start(folder, what, ..)  write "<song>.caption.txt" (what='captions') or "<song>.lyrics.txt" (what='lyrics')
                           for every song of the folder that has none
A file that is already there is never replaced.
"""
import base64, hashlib, http.client, io, json, os, platform, shutil, socket, ssl, subprocess, sys, threading, time
import urllib.error, urllib.request, zipfile
from pathlib import Path

from . import dataset, paths

PROMPT = '*Task* Describe this audio in detail'      # the one the model was trained with
LYRICS_PROMPT = '*Task* Transcribe this audio in detail'
LYRICS_TOKENS = 2048        # the longest transcript; one that reaches it was either cut or is a loop (see _lyrics)
# When the transcriber gets stuck repeating a passage it is asked again, each time freer to move on:
# (temperature, repeat penalty). The same steps ai-toolkit takes for this model.
RETRIES = ((0.4, 1.2), (0.7, 1.3), (1.0, 1.5))
CONTEXT = 16384             # tokens: a song takes about 25 a second, so this holds the ten minutes below
MAX_SECONDS = 600           # of a longer song, only the first ten minutes are listened to
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
# Layers of the model kept on the graphics card, by the card's size: (GB the card must have, layers, GB that must be
# free). The 12 GB row was measured here with this context (7.9 GB used); the two smaller rows are the settings the
# conversion's authors measured on a shorter context, and were not tried here.
TIERS = ((11, 99, 8.5), (7.5, 20, 6.2), (0, 4, 3.8))


def available():
    """The one build that was measured: Windows on a 64-bit Intel or AMD processor, with an NVIDIA card."""
    return sys.platform == 'win32' and platform.machine().lower() in ('amd64', 'x86_64')


def _place(item):
    if 'place' in item:                 # a file of another component says itself where it goes
        return item['place']
    folder = paths.CAPTIONER['folder']
    return folder / ('models' if item['kind'] == 'model' else 'download') / item['name']


def engine_dir():
    return paths.CAPTIONER['folder'] / 'engine'


def _pins():
    return {item['name']: item['sha256'] for item in paths.CAPTIONER['files']}


def installed():
    """Everything fetched and checked, and the engine put together from exactly the files paths.py names."""
    spec = paths.CAPTIONER
    try:
        if json.loads((spec['folder'] / 'installed.json').read_text(encoding='utf-8')) != _pins():
            return False
    except Exception:
        return False
    models = [item for item in spec['files'] if item['kind'] == 'model']
    return all(_place(item).is_file() and _place(item).stat().st_size == item['bytes'] for item in models) \
        and (engine_dir() / 'llama-server.exe').is_file() and (engine_dir() / 'mtmd.dll').is_file()


def total_bytes():
    return sum(item['bytes'] for item in paths.CAPTIONER['files'])


def fetched_bytes(spec=None):
    """How much of the download is on disk, for the progress bar."""
    done = 0
    for item in (spec or paths.CAPTIONER)['files']:
        target = _place(item)
        part = target.with_name(target.name + '.part')
        done += target.stat().st_size if target.is_file() else part.stat().st_size if part.is_file() else 0
    return done


# ---------------------------------------------------------------- the transcriber's files
def transcriber_present():
    """Both files of the transcriber are in the models folder, with the expected size. Their SHA-256 is checked when
    they are downloaded, or the first time they are used (_check_transcriber)."""
    return all(_place(item).is_file() and _place(item).stat().st_size == item['bytes'] for item in paths.TRANSCRIBER['files'])


def transcriber_downloadable():
    """Its files have an address to be downloaded from (paths.py)."""
    return all(item.get('url') for item in paths.TRANSCRIBER['files'])


def _transcriber_marker():
    return paths.CAPTIONER['folder'] / 'transcriber.json'


def _check_transcriber():
    """The SHA-256 of the two files, once: files put there by hand are trusted no more than downloaded ones."""
    pins = {item['name']: item['sha256'] for item in paths.TRANSCRIBER['files']}
    try:
        if json.loads(_transcriber_marker().read_text(encoding='utf-8')) == pins:
            return
    except Exception:
        pass
    for item in paths.TRANSCRIBER['files']:
        if _sha256(_place(item)) != item['sha256']:
            raise RuntimeError(f'{item["name"]} is not the expected file (its SHA-256 differs): delete it and get it again')
    _transcriber_marker().write_text(json.dumps(pins, indent=1), encoding='utf-8')


def fetch_transcriber():
    """Download the transcriber's two files and check them (helper process)."""
    if not transcriber_downloadable():
        raise SystemExit('The transcriber is not published yet: there is no address to download it from')
    _transcriber_marker().unlink(missing_ok=True)
    for item in paths.TRANSCRIBER['files']:
        _download(item)
    _check_transcriber()
    print('installed', flush=True)


# ---------------------------------------------------------------- download (helper process)
def _sha256(file):
    digest = hashlib.sha256()
    with open(file, 'rb') as f:
        while chunk := f.read(1 << 22):
            digest.update(chunk)
    return digest.hexdigest()


def _open(request):
    """Open an address, checking the site's certificate against Windows' own list; when that list cannot vouch for the
    site (seen with github.com), against the list that comes with the Python libraries. Either way it is checked."""
    try:
        return urllib.request.urlopen(request, timeout=60)
    except urllib.error.URLError as error:
        if not isinstance(error.reason, ssl.SSLCertVerificationError):
            raise
        try:
            import certifi
        except ImportError:
            raise error
        return urllib.request.urlopen(request, timeout=60, context=ssl.create_default_context(cafile=certifi.where()))


def _download(item):
    """One file, continued from where an earlier attempt stopped, and kept only if its SHA-256 is the expected one."""
    target = _place(item)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        if target.stat().st_size == item['bytes'] and _sha256(target) == item['sha256']:
            return print(f'already here: {item["name"]}', flush=True)
        target.unlink()
    if not item.get('url'):
        raise RuntimeError(f'{item["name"]} is not published yet: there is no address to download it from')
    part = target.with_name(target.name + '.part')
    for attempt in range(6):
        have = part.stat().st_size if part.is_file() else 0
        if have > item['bytes']:
            part.unlink()
            have = 0
        if have < item['bytes']:
            print(f'downloading {item["name"]} from byte {have}', flush=True)
            headers = {'User-Agent': 'LucereAFV1Trainer'}
            if have:
                headers['Range'] = f'bytes={have}-'
            try:
                with _open(urllib.request.Request(item['url'], headers=headers)) as answer:
                    with open(part, 'ab' if have and answer.status == 206 else 'wb') as out:
                        while chunk := answer.read(1 << 20):
                            out.write(chunk)
            except (urllib.error.URLError, http.client.HTTPException, OSError) as error:
                if attempt == 5:
                    raise RuntimeError(f'{item["name"]} could not be downloaded: {error}')
                print(f'  interrupted ({error}): trying again', flush=True)
                time.sleep(4)
                continue
        if part.stat().st_size == item['bytes'] and _sha256(part) == item['sha256']:
            part.replace(target)
            return print(f'checked: {item["name"]}', flush=True)
        if part.stat().st_size >= item['bytes']:
            part.unlink()               # whole but not the expected file: from the start
    raise RuntimeError(f'{item["name"]} was downloaded but is not the expected file (SHA-256 differs)')


def fetch():
    """Download what is missing, check every file, then build the engine folder: llama.cpp's official archives
    unpacked, with the corrected audio library over the stock one."""
    spec = paths.CAPTIONER
    if not available():
        raise SystemExit('The captioner is available on Windows only')
    if installed():
        return print('already installed', flush=True)
    for item in spec['files']:
        _download(item)
    marker, new = spec['folder'] / 'installed.json', spec['folder'] / 'engine.new'
    marker.unlink(missing_ok=True)
    shutil.rmtree(new, ignore_errors=True)
    for item in spec['files']:
        if item['kind'] == 'archive':
            print(f'unpacking {item["name"]}', flush=True)
            with zipfile.ZipFile(_place(item)) as archive:
                archive.extractall(new)
    for item in spec['files']:
        if item['kind'] == 'overlay':
            shutil.copyfile(_place(item), new / item['name'])
    if not (new / 'llama-server.exe').is_file():
        raise RuntimeError('The llama.cpp archive does not contain llama-server.exe')
    shutil.rmtree(engine_dir(), ignore_errors=True)
    new.rename(engine_dir())
    marker.write_text(json.dumps(_pins(), indent=1), encoding='utf-8')
    for item in spec['files']:          # the archives are in the engine folder now
        if item['kind'] != 'model':
            _place(item).unlink(missing_ok=True)
    try:
        (spec['folder'] / 'download').rmdir()
    except OSError:
        pass
    print('installed', flush=True)


# ---------------------------------------------------------------- the songs
def needs_caption(song):
    """No caption yet, and audio the model can be given."""
    return not song['caption'] and song['seconds'] is not None and song['seconds'] >= 20 \
        and not any('.json file cannot be read' in problem for problem in song['problems'])


def caption_file(audio):
    audio = Path(audio)
    return audio.with_name(audio.stem + '.caption.txt')


def needs_lyrics(song):
    """No lyrics yet, not declared instrumental, and audio the model can be given."""
    return not song['lyrics'].strip() and not song.get('instrumental') and song['seconds'] is not None \
        and song['seconds'] >= 20 and not any('.json file cannot be read' in problem for problem in song['problems'])


def lyrics_file(audio):
    audio = Path(audio)
    return audio.with_name(audio.stem + '.lyrics.txt')


def _wav(audio):
    """The song as the model hears it: one channel, 16,000 samples a second, as a WAV file in memory."""
    import numpy as np
    import soundfile as sf
    sound, rate = sf.read(str(audio), dtype='float32', always_2d=True, frames=-1)
    sound = sound[: MAX_SECONDS * rate].mean(axis=1)
    if rate != 16000:
        count = len(sound)
        sound = np.pad(sound, (0, (-count) % rate))          # whole seconds: the new length is then exact
        spectrum = np.fft.rfft(sound)
        length = len(sound) // rate * 16000
        keep = length // 2 + 1
        if keep <= len(spectrum):                           # fewer samples: what is above 8 kHz goes, with a soft edge
            spectrum = spectrum[:keep].copy()
            edge = max(1, keep // 20)
            spectrum[-edge:] *= np.cos(np.linspace(0, np.pi / 2, edge)) ** 2
        else:
            spectrum = np.pad(spectrum, (0, keep - len(spectrum)))
        sound = (np.fft.irfft(spectrum, length) * (length / len(sound)))[: round(count * 16000 / rate)]
    out = io.BytesIO()
    sf.write(out, np.clip(sound, -1, 1).astype('float32'), 16000, format='WAV', subtype='PCM_16')
    return out.getvalue()


def _chat(port, wav, prompt, max_tokens, **sampling):
    """One song and one request to the engine: (what the model wrote, why it stopped)."""
    body = dict(messages=[dict(role='user', content=[
        dict(type='input_audio', input_audio=dict(data=base64.b64encode(wav).decode('ascii'), format='wav')),
        dict(type='text', text=prompt)])],
        max_tokens=max_tokens, seed=4242, stream=False, cache_prompt=False, **sampling)
    request = urllib.request.Request(f'http://127.0.0.1:{port}/v1/chat/completions', data=json.dumps(body).encode('utf-8'),
                                     headers={'Content-Type': 'application/json'}, method='POST')
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=900) as answer:
                choice = json.loads(answer.read().decode('utf-8'))['choices'][0]
            return str(choice['message']['content'] or ''), choice.get('finish_reason')
        except urllib.error.HTTPError as error:
            raise RuntimeError(f'the engine answered {error.code}: {error.read().decode("utf-8", "replace")[:200]}')
        except (urllib.error.URLError, ConnectionError, http.client.HTTPException) as error:
            # Now and then the engine drops one connection and goes on working (seen once in about thirty songs):
            # the same song is asked again. A timeout is not a dropped connection and is not asked again.
            dropped = isinstance(getattr(error, 'reason', error), (ConnectionError, http.client.HTTPException))
            if not dropped or attempt == 2 or _stop.is_set() or _engine is None or _engine.poll() is not None:
                raise
            time.sleep(1)


def _caption(port, wav):
    """The caption of one song. Greedy decoding: the same song always gets the same caption."""
    text, finish = _chat(port, wav, PROMPT, 400, temperature=0, top_k=1)
    text = ' '.join(text.split())
    if finish == 'length' and '.' in text:
        text = text[: text.rfind('.') + 1]                  # cut by the length limit: the unfinished sentence goes
    if not text:
        raise RuntimeError('the model wrote nothing')
    return text


def _repeat(items, single, block):
    """The end of `items` is one block of 1 to 12 items said over and over: (where the repetition starts, block length).
    At least `block` times in a row, `single` times for a block of one. None when the end is not such a repetition."""
    best, n = None, len(items)
    for period in range(1, min(12, n) + 1):
        last, times = items[n - period:], 1
        while n - period * (times + 1) >= 0 and items[n - period * (times + 1): n - period * times] == last:
            times += 1
        if times >= (single if period == 1 else block) and (best is None or times * period > best[2]):
            best = (n - times * period, period, times * period)
    return best and best[:2]


def _cut_loop(text):
    """A transcript that ran to the length limit, with the repetition it got stuck in cut down to two rounds.
    None when it does not end in a repetition (it was simply long)."""
    lines = [line.rstrip() for line in text.split('\n')]
    whole, last = lines[:-1], lines[-1]                     # the last line is the one the limit cut
    found = _repeat(whole, 5, 3)
    if found:
        return '\n'.join(whole[: found[0] + 2 * found[1]])
    words = last.split()                                    # stuck inside one endless line
    found = _repeat(words, 12, 6)
    if found:
        return '\n'.join(whole + [' '.join(words[: found[0] + 2 * found[1]])])
    return None


def _tidy(text):
    """A transcript as it is written to the file: no trailing spaces, one empty line at most between parts. If no word
    was heard, it says so the way the trainer understands. Returns (text, True if nothing was sung)."""
    lines, blank = [], False
    for line in text.replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        line = line.rstrip()
        if line or (lines and not blank):
            lines.append(line)
        blank = not line
    while lines and not lines[-1]:
        lines.pop()
    at = next((i for i, line in enumerate(lines) if line.strip().lower() == '# lyrics'), None)
    body = lines if at is None else lines[at + 1:]
    sung = [line for line in body if line.strip() and not line.startswith('#') and not dataset.SECTION.match(line.strip())]
    if not sung:
        return '# Lyrics\n[Instrumental]', True
    return '\n'.join(lines), False


def _lyrics(port, wav):
    """The lyrics of one song as the transcriber writes them ("# Languages", "# Lyrics", sections in square brackets),
    and a note for the person when something about them needs a look. Greedy decoding first. This model now and then
    gets stuck repeating a passage until the length limit: then it is asked again with freer settings, and if it gets
    stuck every time the first answer is kept, cut where the repetition starts."""
    greedy = dict(temperature=0, top_k=1, repeat_penalty=1.05)
    text, finish = _chat(port, wav, LYRICS_PROMPT, LYRICS_TOKENS, **greedy)
    note = None
    if finish == 'length':
        cut = _cut_loop(text)
        if cut is None:
            text = text[: text.rfind('\n')] if '\n' in text else text
            note = 'longer than the transcriber can write: the end is missing'
        else:
            for temperature, penalty in RETRIES:
                again, finish = _chat(port, wav, LYRICS_PROMPT, LYRICS_TOKENS, temperature=temperature, top_k=40, repeat_penalty=penalty)
                if finish != 'length':
                    text, note = again, 'the transcriber got stuck repeating a passage and was asked again: check these lyrics'
                    break
            else:
                text, note = cut, 'the transcriber got stuck repeating a passage: cut where the repetition starts, check the end'
    text, silent = _tidy(text)
    return text, 'no words were heard: written as instrumental' if silent else note


# ---------------------------------------------------------------- the engine
_engine = None              # the running llama-server, if any
_keeper = None              # Windows job object that ends the engine if this program ends first


def _tie_to_me(process):
    """Windows: put the engine in a job that is closed with this program, so that the engine can never be left
    running, holding the graphics memory, after the program's window is closed."""
    global _keeper
    try:
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64),
                        ('LimitFlags', wintypes.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                        ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                        ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD), ('SchedulingClass', wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [('Basic', Basic), ('Io', ctypes.c_uint64 * 6), ('ProcessMemoryLimit', ctypes.c_size_t),
                        ('JobMemoryLimit', ctypes.c_size_t), ('PeakProcessMemoryUsed', ctypes.c_size_t),
                        ('PeakJobMemoryUsed', ctypes.c_size_t)]

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
        kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
        kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        if _keeper is None:
            job = kernel.CreateJobObjectW(None, None)
            limits = Extended()
            limits.Basic.LimitFlags = 0x2000                # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                return
            _keeper = job
        kernel.AssignProcessToJobObject(_keeper, wintypes.HANDLE(int(process._handle)))
    except Exception:
        pass                    # without it the engine is still stopped at the end of every run


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def _start_engine(layers, log, spec, env):
    """Start llama.cpp's server on this machine only, with the model of `spec` (the captioner or the transcriber),
    and wait until it is loaded. Returns its port."""
    global _engine
    port = _free_port()
    models = paths.CAPTIONER['folder'] / 'models'
    _engine = subprocess.Popen([str(engine_dir() / 'llama-server.exe'), '-m', str(models / spec['model']),
                                '--mmproj', str(models / spec['projector']), '-ngl', str(layers), '-c', str(CONTEXT),
                                '-np', '1', '--host', '127.0.0.1', '--port', str(port)],
                               stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=str(engine_dir()), env=dict(os.environ, **env),
                               creationflags=NO_WINDOW)
    _tie_to_me(_engine)
    began = time.time()
    while True:
        if _engine.poll() is not None:
            raise RuntimeError('The captioner could not start: see captioner.log in the data folder')
        if _stop.is_set():
            raise RuntimeError('Stopped')
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=2) as answer:
                if answer.status == 200:
                    return port
        except (urllib.error.URLError, http.client.HTTPException, OSError):
            pass
        if time.time() - began > 600:
            raise RuntimeError('The captioner did not finish loading in ten minutes')
        time.sleep(0.5)


def _stop_engine():
    global _engine
    if _engine is not None and _engine.poll() is None:
        _engine.terminate()
        try:
            _engine.wait(20)
        except subprocess.TimeoutExpired:
            _engine.kill()
    _engine = None


# ---------------------------------------------------------------- the job
_job = dict(state='idle')
_lock, _stop = threading.Lock(), threading.Event()


def busy():
    return _job['state'] == 'running'


def job():
    return dict(_job, written=list(_job.get('written', [])), failed=list(_job.get('failed', [])), notes=list(_job.get('notes', [])))


def start(folder, what='captions', vram_gb=None, free_gb=None, card=None, env=None):
    """Write the missing captions (what='captions') or the missing lyrics (what='lyrics') of a folder, in the
    background. Returns how many songs it will listen to. card: the uuid of the graphics card to use, env: what
    makes the engine see that one only."""
    lyrics = what == 'lyrics'
    if not available():
        raise ValueError('The captioner is available on Windows only')
    if not installed():
        raise ValueError('The captioner is not installed yet')
    if lyrics and not transcriber_present():
        raise ValueError('The transcriber is not installed yet')
    with _lock:
        if busy():
            raise ValueError('Captions or lyrics are already being written')
        songs = [song for song in dataset.scan(folder)['songs'] if (needs_lyrics if lyrics else needs_caption)(song)]
        if not songs:
            raise ValueError('No song without lyrics in this folder' if lyrics else 'No song without a caption in this folder')
        _, layers, needed = next(tier for tier in TIERS if (vram_gb or 0) >= tier[0])
        if free_gb is not None and free_gb < needed:
            raise ValueError(f'Not enough free graphics memory to listen to the songs: {needed} GB are needed, '
                             f'{round(free_gb, 1)} GB are free. Close the programs that are using the graphics card')
        _stop.clear()
        _job.clear()
        _job.update(state='running', what='lyrics' if lyrics else 'captions', folder=str(Path(folder)), total=len(songs), done=0,
                    current='', written=[], failed=[], notes=[], error=None, loading=True, gpu=card)
        threading.Thread(target=_work, args=(songs, layers, lyrics, env or {}), name='captioner', daemon=True).start()
        return len(songs)


def stop():
    _stop.set()
    _stop_engine()


def _work(songs, layers, lyrics, env):
    paths.DATA.mkdir(parents=True, exist_ok=True)
    try:
        with open(paths.DATA / 'captioner.log', 'w', encoding='utf-8', errors='replace') as log:
            try:
                if lyrics:
                    _check_transcriber()
                port = _start_engine(layers, log, paths.TRANSCRIBER if lyrics else paths.CAPTIONER, env)
                _job['loading'] = False
                for song in songs:
                    if _stop.is_set():
                        break
                    _job['current'] = song['name']
                    target = (lyrics_file if lyrics else caption_file)(song['path'])
                    try:
                        if target.exists():
                            raise FileExistsError
                        text, note = _lyrics(port, _wav(song['path'])) if lyrics else (_caption(port, _wav(song['path'])), None)
                        with open(target, 'x', encoding='utf-8', newline='\n') as out:
                            out.write(text + '\n')
                        _job['written'].append(song['name'])
                        if note:
                            _job['notes'].append(dict(name=song['name'], note=note))
                    except FileExistsError:
                        _job['failed'].append(dict(name=song['name'], error=f'{target.name} is already there: left as it is'))
                    except Exception as error:
                        if _stop.is_set():
                            break
                        _job['failed'].append(dict(name=song['name'], error=str(error)[:300]))
                        if _engine is None or _engine.poll() is not None:
                            raise RuntimeError('The captioner stopped while working: see captioner.log in the data folder')
                    _job['done'] += 1
            finally:
                _stop_engine()
    except Exception as error:
        if not _stop.is_set():
            _job['error'] = str(error)
    _job.update(state='stopped' if _stop.is_set() else 'error' if _job.get('error') else 'done', current='', loading=False)
