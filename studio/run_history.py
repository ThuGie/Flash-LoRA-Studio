"""Training records are separate from generated audio and dataset storage."""

def active_names(s,names,queue,worker):
    busy={x.get('name') for x in [*queue['pending'],queue.get('running') or {},worker] if x.get('action') in ('Training','External run')}
    def live(n):
        if n in busy:return True
        w=s.folder(n)
        patterns=['checkpoints/*/*.safetensors','checkpoints/*/resume.pt']
        if w==s.R:patterns.append('output/'+n+'/*.safetensors')
        else:patterns.extend(['dit/*.safetensors','output/*.safetensors','merged/dit/weights.safetensors'])
        return any(p.is_file() for pattern in patterns for p in w.glob(pattern))
    return [n for n in names if live(n)]

def register(s,config):
    @s.app.post('/history/delete')
    def delete(n:str,confirm:str):
        with s.lock:
            s.check(n==confirm and n in s.jobs(),'Type the exact run name to confirm.')
            q=s.queue_state()
            s.check(not active_names(s,[n],q,s.active() or {}),'Cannot remove a queued, running or retained training run.')
            w=s.folder(n)
            legacy=w==s.R
            s.check(legacy or (w.resolve()==w and w.parent==s.J),'Unexpected run location.')
            targets=[w/'logs/events.jsonl',s.R/'logs'/(n+'-last.txt')]
            if not legacy:
                targets.extend(w/x for x in ('configs/'+config,'selection.json','dit/progress.jsonl','dit/config.json','dataset/manifest.json','songs.json'))
            targets=[p for p in targets if p.is_file()]
            s.check(all(p.resolve()==p and p.is_relative_to(s.R) for p in targets),'Linked files cannot be removed.')
            for p in targets:p.unlink()
            if legacy:(s.R/'logs/legacy-hidden').touch()
            q['history']=[j for j in q['history'] if not (j['action']=='Training' and j['name']==n)]
            s.save(s.Q,q)
            return dict(removed=n)
