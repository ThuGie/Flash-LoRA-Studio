"""Dataset audit, copy-only trimming and phase-specific exposure reports."""
import math,re,statistics
from pathlib import Path
import numpy as np
import soundfile as sf

def boundaries(path):
    with sf.SoundFile(path) as f:
        sr=f.samplerate
        start=end=hits=offset=0
        for x in f.blocks(blocksize=65536,always_2d=True,dtype='float32'):
            a=np.abs(x).max(axis=1)
            hits+=int((a>=.9999).sum())
            ix=np.flatnonzero(a>.00316)
            if len(ix):
                if not end:start=offset+int(ix[0])
                end=offset+int(ix[-1])+1
            offset+=len(a)
        return start/sr,end/sr,offset/sr,hits

def labels(r):
    override=r.get('voice_group','')
    detected=r.get('language_group','')
    text=(r.get('vocal_description','')+' '+r.get('caption','')).lower()
    m=bool(re.search(r'\b(male|man|baritone|tenor|masculine)\b',text))
    f=bool(re.search(r'\b(female|woman|soprano|feminine)\b',text))
    voice='instrumental' if r.get('lyrics','').strip()=='[Instrumental]' else 'duet' if (m and f) or 'duet' in text else 'female' if f else 'male' if m else 'unknown'
    language=r.get('language') or ('el' if re.search('[Α-ω]',r.get('lyrics','')) else 'unknown')
    return override or voice,detected or language

def audit(rows):
    seen=set()
    for r in rows:
        voice,lang=labels(r)
        flags=[]
        if r['sha256'] in seen:flags.append('duplicate')
        seen.add(r['sha256'])
        if not r.get('caption','').strip():flags.append('no caption')
        lyrics=r.get('lyrics','').strip()
        if not lyrics:flags.append('no lyrics')
        elif lyrics!='[Instrumental]':
            language=r.get('language','').strip()
            if not language:flags.append('missing language code')
            elif not re.fullmatch('[a-z]{2,3}',language) or language=='zxx':flags.append('check language code')
            if not r.get('vocal_description','').strip() and voice=='unknown':
                flags.append('review vocal description')
            if re.search(r'(?im)^[ \t]*(?:verse(?: +\d+)?|(?:pre[- ]?|post[- ]?|final )?chorus|bridge|intro|outro)[ \t]*$',lyrics):
                flags.append('use brackets for section headings')
        try:
            a,b,d,hits=boundaries(r['path'])
            if not b:flags.append('near silent')
            if a>1 or d-b>1:flags.append(f'quiet edges {a:.1f}s / {d-b:.1f}s')
            if hits>10:flags.append(f'{hits} near-peak frames')
            if len(r.get('lyrics','').split())>d*5:flags.append('check lyric density')
        except (OSError,RuntimeError):flags.append('unreadable')
        yield dict(name=r['name'],voice=voice,language=lang,flags=flags)

def prepare(rows,d,notes):
    for r in rows:
        voice,lang=labels(r)
        r['group']=voice if d.balance=='voice' else lang if d.balance=='language' else 'all'
        if d.trim and 'clip_start' not in r:
            a,b,duration,_=boundaries(r['path'])
            if not b:raise ValueError(r['name']+' appears silent.')
            a=max(0,a-.35);b=min(duration,b+.35)
            if b-a>=10 and duration-(b-a)>.5:
                r.update(clip_start=a,clip_end=b,source_sha256=r['sha256'],duration=b-a)
        if d.rotate and r['role']=='train':
            alts=[x.strip() for x in r.get('alternatives',[]) if x.strip()]
            r['variants']=list(dict.fromkeys([r['caption'],*alts]))
    return rows

def metrics(c,rows,events,phase='train'):
    rows=[r for r in rows if phase=='final' or r['role']=='train']
    if not rows:return {}
    dit=c.get('dit_only')
    counts=[max(1,round(r['duration']/c.get('dit_window',12.8))) if dit else 1 for r in rows]
    groups={}
    for r,n in zip(rows,counts):groups[r.get('group','all')]=groups.get(r.get('group','all'),0)+n
    per=sum(counts)
    if c.get('balance','off')!='off':per=len(groups)*max(groups.values())
    epochs=c['epochs']
    batch=1 if dit else c.get('accum',2)
    steps=math.ceil(per/batch)*epochs
    draws=per*epochs
    seconds=sum(r['duration'] for r in rows)
    cap=len({v for r in rows for v in ((r.get('variants') if not dit else None) or [r['caption']])})
    total_audio=sum(n*min(r['duration'],c.get('dit_window',12.8) if dit else c.get('limit',6144)/25)*
                    (max(groups.values())/groups[r.get('group','all')] if c.get('balance','off')!='off' else 1)
                    for r,n in zip(rows,counts))
    fraction=total_audio/per/(seconds/len(rows))
    observed=list({e['step']:e for e in events if e.get('phase')==phase and e.get('step') and 'lr' in e}.values())
    applied=sum(e['lr'] for e in observed)
    if observed and all('draws' in e for e in observed):
        draws=sum(e['draws'] for e in observed)
        fraction=sum(e['heard'] for e in observed)/draws/(seconds/len(rows))
        steps=len(observed)
        source='logged updates'
    else:source='planned maximum · approximate audio fraction'
    scale=(c.get('alpha') or c['rank'])/c['rank']
    return dict(basis=source,steps=steps,draws=draws,tracks=len(rows),captions=cap,
                R_song=round(draws/len(rows),3),f=round(fraction,4),R_sec=round(draws/len(rows)*fraction,3),
                R_cap=round(draws/cap,3),D=round(steps*c['lr']*scale,7),
                scheduled_D=round(applied*scale,7) if source=='logged updates' else None)

def listen(wav):
    with sf.SoundFile(wav) as audio:
        power=0.;peak=0.;quiet=frames=0
        for block in audio.blocks(blocksize=65536,dtype='float32',always_2d=True):
            values=np.abs(block).max(axis=1)
            peak=max(peak,float(values.max()))
            quiet+=int((values<.001).sum())
            power+=float(np.square(block,dtype=np.float64).sum())
            frames+=len(block)
        return dict(seconds=round(frames/audio.samplerate,1),peak=round(peak,4),
                    quiet=round(100*quiet/max(1,frames),1),
                    rms=round(10*math.log10(max(power/max(1,frames*audio.channels),1e-12)),1))

def report(c,rows,events):
    val=[dict(epoch=e['epoch'],loss=statistics.mean(e['held'])) for e in events if e.get('held') and isinstance(e['held'],list)]
    return dict(train=metrics(c,rows,events),refit=metrics(c,rows,events,'final') if any(e.get('phase')=='final' for e in events) else None,
                best=min(val,key=lambda e:e['loss']) if val else None,validation=val,
                peak=max((e.get('peak') or 0 for e in events),default=0),
                overflows=sum(bool(e.get('overflow')) for e in events))
