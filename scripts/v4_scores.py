import sys,json,torch,os
from pathlib import Path
R=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(R/'trainer-v4'))
from backend import scores,paths,captioner,score_text
torch.set_num_threads(3)
w=Path(sys.argv[1])
rows=json.loads((w/'songs.json').read_text('utf8'))
dest=w/'scores'
dest.mkdir(exist_ok=True)
for f in paths.SCORER['files']:
 if f['name'].endswith('.py'):assert captioner._sha256(f['place'])==f['sha256']
sys.path.insert(0,str(paths.SCORER['folder']/'code'))
from sheetsage2_refined import SheetSage2Refined
from sheetsage2_refined.transcribe import load_waveform
model=None
for i,s in enumerate(rows):
 p=dest/(s['sha256']+'.abc')
 if p.exists():continue
 if model is None:model=SheetSage2Refined.load(paths.SCORER['folder']/'model','cpu')
 print('Scoring',i+1,s['name'],flush=True)
 with torch.inference_mode():
    empty,ev=scores.listen(model,load_waveform(Path(s['path'])))
 try:text,notes=scores.write_score(s,ev,empty)
 except ValueError as e:print('Skipped',s['name'],e);continue
 print(len(text),notes,flush=True)
 p.with_suffix('.tmp').write_text(text,'utf8')
 p.with_suffix('.tmp').replace(p)
 p.with_suffix('.json').write_text(json.dumps(dict(name=s['name'],notes=notes,facts=score_text.facts(text))),'utf8')
assert list(dest.glob('*.abc'))
