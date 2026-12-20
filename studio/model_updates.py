"""Check the exact artifacts used by Studio. Remote code is never installed here."""
import concurrent.futures,hashlib,json,os,re,shutil,tempfile,threading,time,urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'models/updates'
gate=threading.Lock()
cached=None

def active(key):
    try:
        meta=json.loads((BASE/key/'active.json').read_text('utf8'))
        if re.fullmatch('[a-f0-9]{40}',meta['revision']):return meta
    except (OSError,ValueError,KeyError):pass
    return {}

def folder(key,default):
    rev=active(key).get('revision')
    return BASE/key/rev if rev else default

def spec(key,name,size,digest):
    record=active(key).get('files',{}).get(name) if name.endswith('.safetensors') else None
    return (record['size'],record['sha256']) if record else (size,digest)

def catalog():
    import king,variants,flash_tools
    result={}
    for key,(pin,size,digest) in king.PINS.items():
        result[key]=('longyu1315/'+key+'-preview',pin,ROOT/'models/variants'/key/pin,
                     {'model.safetensors':('lm/model.safetensors',size,digest)})
    for key,p in flash_tools.PINS.items():
        result[key]=(p['repo'],p['revision'],ROOT/'models'/p['folder'],{n:(n,*v) for n,v in p['files'].items()})
    for key,parts in variants.PINS.items():
        files={}
        for name,(url,size,digest) in parts.items():
            remote=None
            if url.startswith('https://huggingface.co/'):
                repo,tail=url.split('huggingface.co/')[1].split('/resolve/')
                pin,remote=tail.split('/',1)
            files[name]=(remote,size,digest)
        result[key]=(repo,pin,ROOT/'models/variants'/key,files)
    return result

def remote(repo):
    with urllib.request.urlopen('https://huggingface.co/api/models/'+repo+'?blobs=true',timeout=12) as res:
        data=json.load(res)
    if not re.fullmatch('[a-f0-9]{40}',data['sha']):raise ValueError('Missing immutable revision')
    return data['sha'],{x['rfilename']:x for x in data['siblings']}

def compare(key):
    repo,pin,base,parts=catalog()[key]
    current=active(key).get('revision',pin)
    row=dict(key=key,repo=repo,pin=current,baseline=pin,latest='',changed={},blocked=[],extra=[])
    try:
        revision,files=remote(repo)
        row['latest']=revision
        tracked=set()
        for name,(path,size,digest) in parts.items():
            if not name.endswith('.safetensors'):continue
            tracked.add(path)
            item=files.get(path,{})
            sha=item.get('lfs',{}).get('sha256','')
            if not re.fullmatch('[a-f0-9]{64}',sha) or not item.get('size'):
                row['blocked'].append(path)
            elif sha!=spec(key,name,size,digest)[1]:
                row['changed'][name]=dict(sha256=sha,size=item['size'])
        row['extra']=[n for n in files if n.endswith('.safetensors') and n not in tracked]
    except (OSError,ValueError,KeyError,TypeError):
        row['latest']=''
    return row

def scan(force=False):
    global cached
    with gate:
        if not force and cached and time.time()-cached[0]<(21600 if all(r['latest'] for r in cached[1]) else 900) and all(active(r['key']).get('revision',r['baseline'])==r['pin'] for r in cached[1]):return cached[1]
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            rows=list(pool.map(compare,catalog()))
        cached=time.time(),rows
        return rows

def layout(path):
    from safetensors import safe_open
    with safe_open(str(path),framework='np') as f:
        return {k:(f.get_slice(k).get_shape(),f.get_slice(k).get_dtype()) for k in f.keys()}

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        while chunk:=f.read(2**20):h.update(chunk)
    return h.hexdigest()

def install(key,expected,fetch):
    repo,pin,base,parts=catalog()[key]
    if not re.fullmatch('[a-f0-9]{40}',expected):raise ValueError('Invalid revision')
    row=compare(key)
    if row['latest']!=expected or not row['changed'] or row['blocked']:
        raise ValueError('Release changed or unavailable. Check again.')
    parent=BASE/key
    parent.mkdir(parents=True,exist_ok=True)
    target=parent/expected
    meta=dict(revision=expected,files={})
    need=sum(v['size'] for v in row['changed'].values())
    if shutil.disk_usage(ROOT).free<need+5*2**30:raise ValueError('Not enough free disk space')
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        for name,(remote_name,size,sha) in parts.items():
            src=folder(key,base)/name
            dest=Path(tmp)/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            size,sha=spec(key,name,size,sha)
            if name in row['changed']:
                new=row['changed'][name]
                fetch(key,dest,f'https://huggingface.co/{repo}/resolve/{expected}/{remote_name}',new['sha256'])
                if layout(src)!=layout(dest):raise ValueError('Incompatible tensor layout. Original remains active.')
                size,sha=new['size'],new['sha256']
            else:
                os.link(src,dest)
            if dest.stat().st_size!=size or digest(dest)!=sha:raise ValueError('File verification failed: '+name)
            if name.endswith('.safetensors'):meta['files'][name]=dict(size=size,sha256=sha)
        if target.exists():
            if target==folder(key,base):raise ValueError('Already active')
            for name in parts:
                if not (target/name).exists():
                    (target/name).parent.mkdir(parents=True,exist_ok=True)
                    os.link(Path(tmp)/name,target/name)
                if digest(target/name)!=digest(Path(tmp)/name):
                    raise ValueError('Stored revision differs. Remove the inactive copy in Storage.')
        else:
            target.mkdir()
            for item in Path(tmp).iterdir():item.rename(target/item.name)
        pending=parent/'active.tmp'
        pending.write_text(json.dumps(meta),'utf8')
        pending.replace(parent/'active.json')
    print('Activated',key,expected,flush=True)

def register(s,idle):
    from fastapi import HTTPException
    @s.app.get('/lab/models')
    def models(force:bool=False):
        return scan(force)

    @s.app.post('/lab/model-update')
    def change(key:str,revision:str,rollback:bool=False):
        with s.lock:
            idle()
            if key not in catalog():raise HTTPException(400,'Unknown model')
            repo,pin,base,parts=catalog()[key]
            if rollback:
                if revision!=active(key).get('revision') or not all((base/n).is_file() and (base/n).stat().st_size==v[1] for n,v in parts.items()):
                    raise HTTPException(400,'Original installation unavailable or selection changed.')
                (BASE/key/'active.json').unlink()
                return dict(restored=pin)
            if not s.components.ready().get(key):raise HTTPException(400,'Install the tested version in Settings first.')
            row=next(x for x in scan() if x['key']==key)
            if row['latest']!=revision or not row['changed'] or row['blocked']:
                raise HTTPException(400,'No compatible update. Check again.')
            if shutil.disk_usage(ROOT).free<sum(v['size'] for v in row['changed'].values())+5*2**30:
                raise HTTPException(400,'Free space for the download plus 5 GiB first.')
            return s.start('Updating',key,revision)

if __name__=='__main__':
    import sys,components
    install(sys.argv[1],sys.argv[2],components.fetch)
