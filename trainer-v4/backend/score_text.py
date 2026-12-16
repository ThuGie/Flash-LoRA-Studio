# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""Scores as Flash writes them, in ABC notation.

Flash can write a score before the music: two voices (Vocal and Ins), chords on the Vocal voice at the start of every
bar and at every change, four bars to a line, sections as comments ("% verse"), a sixteenth as the unit. This file
turns a transcription by SheetSage2-Refined (a list of events, see scores.py) into that layout, and says whether a
score found in the dataset has it. The layout was taken from scores written by Flash itself, and the conversion was
checked by taking 69 of them apart into events and writing them again: notes and chords came back identical.

  convert(events, lift_vocal)   events -> the score; lift_vocal: semitones added to the sung part
  problem(text)                 why a score cannot be used, or None
  facts(text)                   the tempo, key and metre it declares
"""
import re
from statistics import median

SIZES = (64, 48, 32, 24, 16, 12, 8, 6, 4, 3, 2, 1)
SECTIONS = {'intro': 'intro', 'verse': 'verse', 'rap': 'verse', 'intro and verse': 'verse', 'verse and pre-chorus': 'verse',
            'pre-chorus': 'pre-chorus', 'chorus': 'chorus', 'pre-chorus and chorus': 'chorus', 'post-chorus': 'chorus',
            'bridge': 'bridge', 'interlude': 'interlude', 'instrumental': 'interlude', 'solo': 'interlude', 'loop': 'interlude',
            'theme': 'interlude', 'development': 'interlude', 'variation': 'interlude', 'outro': 'outro', 'pre-outro': 'outro',
            'fade-out': 'outro'}
SHARP, FLAT = 'C C# D D# E F F# G G# A A# B'.split(), 'C Db D Eb E F Gb G Ab A Bb B'.split()
MAJOR = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']
MINOR = ['Cm', 'C#m', 'Dm', 'D#m', 'Em', 'Fm', 'F#m', 'Gm', 'G#m', 'Am', 'Bbm', 'Bm']
PC = {n: i for i, n in enumerate(SHARP)} | {n: i for i, n in enumerate(FLAT)}
MINORISH = ('minor', 'dorian', 'phrygian', 'locrian', 'harmonic')
DEGREE = {'1': 0, 'b2': 1, '2': 2, 'b3': 3, '3': 4, '4': 5, '#4': 6, 'b5': 6, '5': 7, '#5': 8, 'b6': 8, '6': 9, 'bb7': 9, 'b7': 10, '7': 11, '9': 2, 'b9': 1}
QUALITY = {'maj': '', 'min': 'm', '7': '7', 'maj7': 'maj7', 'min7': 'm7', 'dim': 'dim', 'aug': 'aug', 'dim7': 'dim7', 'hdim7': 'm7b5',
           'minmaj7': 'mmaj7', 'sus2': 'sus2', 'sus4': 'sus4', 'sus4(b7)': '7sus4', 'maj6': '6', 'min6': 'm6', '9': '7', 'maj9': 'maj7',
           'min9': 'm7', '11': '7', 'min11': 'm7', '13': '7', 'maj13': 'maj7', 'min13': 'm7', '5': '', '1': ''}


def key_name(label):
    """('A', accidentals per letter, flats?) of 'A:major'; None for no key."""
    if not label or label == 'N':
        return None
    tonic, mode = label.split(':')
    name = (MINOR if mode.startswith(MINORISH) else MAJOR)[PC[tonic]]
    rel = (PC[name.removesuffix('m')] + (3 if name.endswith('m') else 0)) % 12
    flats = name not in ('D#m', 'G#m') and rel in (5, 10, 3, 8, 1)
    n = [0, 5, 2, 3, 4, 1, 6, 1, 4, 3, 2, 5][rel]
    letters = ('BEADGCF' if flats else 'FCGDAEB')[:n]
    return name, {x: -1 if flats else 1 for x in letters}, flats


def chord_name(label, flats):
    if not label or label == 'N':
        return None
    root, _, rest = label.partition(':')
    if not rest:
        root, _, bass = root.partition('/'); quality = 'maj'
    else:
        quality, _, bass = rest.partition('/')
    names = FLAT if flats else SHARP
    extra = re.search(r'\(([^)]*)\)', quality)
    plain = quality if quality in QUALITY else re.sub(r'\([^)]*\)', '', quality)
    out = QUALITY.get(plain, '')
    if plain == 'sus4' and extra and 'b7' in extra[1]: out = '7sus4'
    text = names[PC[root]] + out
    if bass:
        text += '/' + names[(PC[root] + DEGREE.get(bass, 0)) % 12]
    return text


def spell(pitch, key, flats, state):
    """A pitch as ABC, with an accidental only where the key and the bar so far do not already give it."""
    name = None
    for letter, base in zip('CDEFGAB', (0, 2, 4, 5, 7, 9, 11)):      # the note of the key, when there is one
        if (base + key.get(letter, 0)) % 12 == pitch % 12: name = (letter, key.get(letter, 0)); break
    if name is None:
        n = (FLAT if flats else SHARP)[pitch % 12]; name = (n[0], {'#': 1, 'b': -1}.get(n[1:], 0))
    letter, alter = name
    octave = (pitch - alter) // 12 - 5
    text = letter if octave <= 0 else letter.lower()
    text += ',' * -octave if octave < 0 else "'" * (octave - 1)
    if state.get((letter, octave), key.get(letter, 0)) != alter:
        state[(letter, octave)] = alter
        text = {1: '^', -1: '_', 0: '='}[alter] + text
    return text


def pieces(n):
    out = []
    for size in SIZES:
        while n >= size: out.append(size); n -= size
    return out


num = lambda n: '' if n == 1 else str(n)


def voice_bar(start, length, notes, key, flats, chords):
    """One bar of one voice; chords is [(step, name)] for the Vocal voice, [] for the other."""
    marks = dict(chords); cuts = sorted({start + length} | {s for s in marks if s > start})
    state, text, at = {}, '', start
    def fill(upto, body, tie_out):
        nonlocal text, at
        while at < upto:
            if at in marks: text += f'"{marks[at]}"'
            stop = min(upto, next(c for c in cuts if c > at))
            parts = pieces(stop - at)
            for i, n in enumerate(parts):
                last = stop == upto and i == len(parts) - 1
                text += (body() if body else 'z') + num(n) + ('-' if body and (not last or tie_out) else '')
            at = stop
    for a, b, pitch in notes:
        if b <= start or a >= start + length: continue
        a, stop = max(a, start), min(b, start + length)
        if a > at: fill(a, None, False)
        fill(stop, lambda: spell(pitch, key, flats, state), b > start + length)
    fill(start + length, None, False)
    return text + '|', bool(marks) or any(not (b <= start or a >= start + length) for a, b, _ in notes)


def one_line(events, track, lift=0):
    """The melody of a track as one line: a note ends where the next begins."""
    raw = sorted({(e['global_subbeat'], n['pitch'] + lift, n['duration_steps']) for e in events for n in e['values'].get('melody', []) if n['track'] == track})
    best = {}
    for step, pitch, size in raw: best[step] = max(best.get(step, (0, 0)), (pitch, size))
    steps = sorted(best)
    return [(s, min(s + best[s][1], steps[i + 1] if i + 1 < len(steps) else 10 ** 9), best[s][0]) for i, s in enumerate(steps)]


def convert(events, lift_vocal=0):
    events = sorted(events, key=lambda e: e['global_subbeat'])
    beats = [(e['global_subbeat'], e['time'], e['values']['rhythm']) for e in events if 'rhythm' in e['values']]
    downs = [(s, r) for s, _, r in beats if r.get('eighth_position') == 0]
    if len(downs) < 2: raise ValueError('no bars')
    meter, meters = (4, 4), {}
    for s, _, r in beats:
        if 'meter' in r: meter = tuple(r['meter'])
        meters[s] = meter
    bars = []
    for i, (s, _) in enumerate(downs):
        n, d = meters[s]; size = n * 16 // d
        end = downs[i + 1][0] if i + 1 < len(downs) else s + size
        real = end - s
        if real != size: n, d = (real // 4, 4) if real % 4 == 0 else (real // 2, 8) if real % 2 == 0 else (real, 16)
        bars.append((s, real, f'{n}/{d}'))
    # a first bar shorter than the others is an upbeat: with notes it becomes a full bar with rests in front, without it goes
    if len(bars) > 1 and bars[0][1] < bars[1][1]:
        s0, size0, _ = bars.pop(0)
        if any(s0 <= e['global_subbeat'] < s0 + size0 and e['values'].get('melody') for e in events):
            bars.insert(0, (s0 + size0 - bars[0][1], bars[0][1], bars[0][2]))
    played = [e['global_subbeat'] for e in events if e['values'].get('melody')]
    while played and played[0] < bars[0][0]: bars.insert(0, (bars[0][0] - bars[0][1], bars[0][1], bars[0][2]))
    rate = [(t2 - t1) / (s2 - s1) for (s1, t1, _), (s2, t2, _) in zip(beats, beats[1:]) if s2 > s1]
    bpm = round(15 / median(rate))
    at = lambda field: [(e['global_subbeat'], e['values'][field]) for e in events if field in e['values']]
    keys, chords, parts = at('key'), at('chord'), at('structure')
    now = lambda rows, step: next((v for s, v in reversed(rows) if s <= step), rows[0][1] if rows else None)
    voices = {'Vocal': one_line(events, 0, lift_vocal), 'Ins': one_line(events, 1)}
    last = max([b for v in voices.values() for _, b, _ in v] + [s + 1 for s, c in chords if c != 'N'] + [0])
    while len(bars) > 1 and bars[-1][0] >= last: bars.pop()
    head_meter = bars[0][2]
    near = lambda s: now(keys, s + 2)
    lines, group, cur_meter, cur_key, cur_part = [], [], head_meter, near(bars[0][0]), None
    k0 = key_name(cur_key) or ('C', {}, False)
    head = ['X:1', 'T:', f'M:{head_meter}', 'L:1/16', f'Q:1/4={bpm}', 'V: Vocal clef=treble name="Vocal Melody" snm="Vocal"',
            'V: Ins clef=treble name="Ins Melody" snm="Inst."', f'K:{k0[0]}']
    change = []
    def flush():
        if not group: return
        for name in ('Vocal', 'Ins'):
            lines.append(f'V: {name}'); lines.extend(change)
            text, rest = '', 0
            for s, size, _ in group:
                key, acc, flats = key_name(near(s)) or k0
                ch = []
                if name == 'Vocal':
                    inside = [(x, chord_name(c, flats)) for x, c in chords if s < x < s + size]
                    ch = [(s, chord_name(now([(a, b) for a, b in chords if a <= s] or [(s, 'N')], s), flats))] + inside
                    clean, prev = [], object()
                    for x, c in ch:
                        if c != prev: clean.append((x, c))
                        prev = c
                    ch = [(x, c) for x, c in clean if c]
                bar, filled = voice_bar(s, size, voices[name], acc, flats, ch)
                if filled:
                    if rest: text += f'Z{num(rest)}|'; rest = 0
                    text += bar
                else: rest += 1
            if rest: text += f'Z{num(rest)}|'
            lines.append(text)
        group.clear(); change.clear()
    for s, size, m in bars:
        part = SECTIONS.get(now([(a, b) for a, b in parts if a <= s + size // 2] or [(0, None)], s + size // 2))
        key = near(s)
        new_part = part and part != cur_part
        # a new phrase of the same section starts a new line too, without a second mark
        if new_part or m != cur_meter or key != cur_key or len(group) == 4: flush()
        if new_part: lines.append(f'% {part}'); cur_part = part
        if m != cur_meter: change.append(f'M:{m}'); cur_meter = m
        if key != cur_key:
            if (key_name(key) or k0)[0] != (key_name(cur_key) or k0)[0]: change.append(f'K:{(key_name(key) or k0)[0]}')
            cur_key = key
        group.append((s, size, m))
    flush()
    return '\n'.join(head + lines) + '\n'


# ---------------------------------------------------------------- reading
def tidy(text):
    """A score as it goes into a training example: plain line ends, nothing before or after."""
    return '\n'.join(line.rstrip() for line in text.replace('\r\n', '\n').replace('\r', '\n').split('\n')).strip()


def problem(text):
    """Why this score cannot be used; None if it can. Any ABC file can be lying next to a song, and one in another
    layout would teach Flash a notation it does not use."""
    if '<' in text or '>' in text:
        return 'it contains < or >, which Flash never writes in a score'
    for voice in ('Vocal', 'Ins'):
        if not re.search(rf'^V: {voice} clef=', text, re.M) or not re.search(rf'^V: {voice}$', text, re.M):
            return 'it is not laid out with the two voices Flash uses, Vocal and Ins'
    if not facts(text).get('bpm') or not re.search(r'^K:\S', text, re.M) or '|' not in text:
        return 'the tempo (Q:1/4=...), the key (K:) or the bars are missing'
    return None


def facts(text):
    """What the score's first lines declare, in the words of Flash's plan: bpm, keyscale ("A minor"), timesignature."""
    found = {}
    tempo, key, metre = (re.search(p, text, re.M) for p in (r'^Q:\s*1/4\s*=\s*(\d+)', r'^K:\s*([A-G][#b]?)(m?)\s*$', r'^M:\s*(\d+)/4\s*$'))
    if tempo:
        found['bpm'] = int(tempo[1])
    if key:
        found['keyscale'] = f'{key[1]} {"minor" if key[2] else "major"}'
    if metre:
        found['timesignature'] = metre[1]
    return found
