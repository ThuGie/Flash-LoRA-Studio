# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""A dataset is a folder of songs. Each song is an audio file plus its caption and lyrics, with the same name.

Either a .json:

  {"caption": "how the song sounds", "lyrics": "[Verse]\\n...", "bpm": 117, "keyscale": "A minor",
   "timesignature": "4", "language": "en"}

or text files, one per thing, named "<song>.<what>.txt" or "<song>.<what>_<anything>.txt":

  Song.caption.txt   (what: caption, prompt, description; then tags, tag)
  Song.lyrics.txt    (what: lyrics, lyric, testo)
  Song.txt           the caption, followed by the lyrics if the file has them

A score in Flash's own ABC layout can be next to them, as Song.abc: it is optional (scores.py writes it).

A text file may be split by "# Caption", "# Lyrics", "# Language", "# BPM", "# Key" header lines.
The .json comes first; text files fill in what it does not give. Only the caption is required. Without lyrics
the song is treated as instrumental.
"""
import json
import re
from pathlib import Path

from . import score_text

AUDIO = ('.mp3', '.wav', '.flac', '.ogg')
NAMES = dict(caption=('caption', 'prompt', 'description', 'tags'), lyrics=('lyrics', 'lyric'), bpm=('bpm',),
             keyscale=('keyscale', 'key'), timesignature=('timesignature', 'time_signature'),
             language=('language', 'vocal_language'))
# "<song>.<word>.txt": which field the file holds, in order of preference.
TEXT_FILES = dict(caption=('caption', 'prompt', 'description', 'tags', 'tag'), lyrics=('lyrics', 'lyric', 'testo'))
# "# Header" lines inside a text file.
HEADERS = dict(caption='caption', prompt='caption', description='caption', tags='caption', tag='caption',
               lyrics='lyrics', lyric='lyrics', testo='lyrics', language='language', languages='language',
               lingua='language', bpm='bpm', key='keyscale', keyscale='keyscale',
               timesignature='timesignature', time_signature='timesignature')
SECTION = re.compile(r'^\[[^\[\]]+\]$')      # a lyrics section on its own line: [Verse], [Chorus - piano]


def read_text(file):
    data = Path(file).read_bytes()
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('cp1252', errors='replace')      # a text file saved by an old Windows editor


def parse_text(text, kind):
    """The fields a text file gives. `kind` is what its name says it holds ('caption', 'lyrics' or '' for a plain .txt)."""
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    lines = text.split('\n')
    header = lambda line: HEADERS.get(line[1:].strip().lower().replace(' ', '_')) if line.startswith('#') else None
    if any(header(line) for line in lines):
        found, field = {}, kind or 'caption'     # what comes before the first header is what the file's name says
        for line in lines:
            if header(line):
                field = header(line)
            else:
                found.setdefault(field, []).append(line)
        fields = {name: '\n'.join(body).strip() for name, body in found.items()}
        if fields.get('language'):       # "it", or a list: the first one
            fields['language'] = re.split(r'[\s,;]+', fields['language'])[0]
        return {name: value for name, value in fields.items() if value}
    if kind:
        return {kind: text.strip()} if text.strip() else {}
    # A plain .txt: the caption, then the lyrics from the first [Section] line on ("[Lyrics]" itself is only a mark).
    first = next((i for i, line in enumerate(lines) if SECTION.match(line.strip())), len(lines))
    lyrics = [line for line in lines[first:] if line.strip().lower() != '[lyrics]']
    fields = dict(caption=' '.join(part.strip() for part in lines[:first] if part.strip()), lyrics='\n'.join(lyrics).strip())
    return {name: value for name, value in fields.items() if value}


def text_files(audio):
    """The text files of a song, best first: [(field or '', word, file)]. "Song.caption.txt" before "Song.caption_v2.txt"."""
    stem = audio.stem.lower()
    found = []
    for file in audio.parent.iterdir():
        name = file.name.lower()
        if not file.is_file() or not name.endswith('.txt') or not name.startswith(stem):
            continue
        rest = name[len(stem):-4]                  # '' or '.caption' or '.caption_something'
        if rest == '':
            found.append((2, 0, 1, file.name, '', '', file))
            continue
        match = re.fullmatch(r'\.([a-z]+)([_\-.].*)?', rest)
        if not match:
            continue
        for field, words in TEXT_FILES.items():
            if match.group(1) in words:
                found.append((0 if field == 'caption' else 1, words.index(match.group(1)), 1 if match.group(2) else 0,
                              file.name, field, match.group(1), file))
    return [(field, word, file) for *_, field, word, file in sorted(found, key=lambda item: item[:4])]


def read_song(audio):
    """The fields the trainer uses for one audio file, where they came from, and what is wrong with it (if anything)."""
    audio = Path(audio)
    song = dict(name=audio.stem, path=str(audio), caption='', lyrics='', bpm=None, keyscale='', timesignature='', language='', score='',
                seconds=None, sources={}, problems=[], warnings=[])
    side = audio.with_suffix('.json')
    instrumental = False
    if side.is_file():
        try:
            meta = json.loads(side.read_text(encoding='utf-8-sig'))
            for field, keys in NAMES.items():
                for key in keys:
                    if meta.get(key) not in (None, ''):
                        song[field] = meta[key]
                        song['sources'][field] = side.name
                        break
            instrumental = bool(meta.get('is_instrumental'))
        except Exception as error:
            song['problems'].append(f'The .json file cannot be read: {error}')
    texts = text_files(audio)
    extra, used = {}, {}                         # two versions of the same file ("Song.lyrics.txt", "Song.lyrics_v2.txt")
    for kind, word, file in texts:
        try:
            fields = parse_text(read_text(file), kind)
        except OSError as error:
            song['warnings'].append(f'The file {file.name} cannot be read: {error}')
            continue
        for field, value in fields.items():
            if song[field] in (None, ''):
                song[field] = value
                song['sources'][field] = file.name
                used[field] = word
            elif field == kind and used.get(field) == word:
                extra.setdefault(field, []).append(file.name)
    short = lambda name: '*' + name[len(audio.stem):]      # "*.lyrics.txt": the song's name is already on the row
    for field, files in extra.items():
        song['warnings'].append(f'More than one {field} file: using {short(song["sources"][field])}, not {", ".join(map(short, files))}')
    song['instrumental'] = instrumental          # the .json says so: nobody should go looking for its lyrics
    if instrumental:
        song['lyrics'] = ''
        song['sources'].pop('lyrics', None)
    sheet = audio.with_suffix('.abc')
    if sheet.is_file():
        try:
            text = score_text.tidy(read_text(sheet))
            wrong = score_text.problem(text)
        except OSError as error:
            text, wrong = '', str(error)
        if wrong:
            song['warnings'].append(f'The score in {short(sheet.name)} is not used: {wrong}')
        else:
            song['score'], song['sources']['score'] = text, sheet.name
    song['caption'] = str(song['caption'] or '').strip()
    song['lyrics'] = str(song['lyrics'] or '')
    song['timesignature'] = str(song['timesignature'] or '')
    song['language'] = str(song['language'] or '')
    try:
        song['bpm'] = float(song['bpm']) if song['bpm'] not in (None, '') else None
    except (TypeError, ValueError):
        song['bpm'] = None
    try:
        import soundfile as sf
        info = sf.info(str(audio))
        song['seconds'] = round(info.frames / info.samplerate, 1)
    except Exception as error:
        song['problems'].append(f'The audio cannot be read: {error}')
    if not song['caption'] and not any('json' in p for p in song['problems']):
        song['problems'].append('No caption found' if side.is_file() or texts else 'No .json or .txt file with the caption')
    if not song['lyrics'].strip():
        song['warnings'].append('No lyrics: treated as instrumental')
    longest = max((len(line) for line in song['lyrics'].splitlines()), default=0)
    if longest > 200:
        song['warnings'].append(f'A lyrics line is {longest} characters long: check the line breaks')
    if song['seconds'] is not None and song['seconds'] < 20:
        song['problems'].append('Too short (under 20 seconds)')
    return song


def scan(folder):
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError('The folder does not exist')
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in AUDIO)
    songs = [read_song(p) for p in files]
    other = sorted(p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ('.m4a', '.aac', '.wma', '.opus'))
    return dict(folder=str(folder), songs=songs, unsupported=other,
                usable=sum(not s['problems'] for s in songs), seconds=sum(s['seconds'] or 0 for s in songs if not s['problems']))
