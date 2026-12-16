from pathlib import Path
import urllib.request, tarfile, hashlib, io
base='https://github.com/k2-fsa/sherpa-onnx/releases/download/'
root=Path('models/analysis')
def install(path,url,sha,member=None):
    dst=root/path
    if dst.exists() and hashlib.sha256(dst.read_bytes()).hexdigest()==sha:return
    with urllib.request.urlopen(base+url,timeout=120) as res:data=res.read()
    if member:
        with tarfile.open(fileobj=io.BytesIO(data),mode='r:bz2') as t:
            data=t.extractfile(member).read()
    if hashlib.sha256(data).hexdigest()!=sha:raise ValueError(path)
    dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_bytes(data)
install('speaker.onnx','speaker-recongition-models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx','98daf9bcf1c8abf3db374fec4c27a5eda7c58705bb3f180d057b085a72a88bb5')
name='sherpa-onnx-reverb-diarization-v1'
member=name+'/model.int8.onnx'
install(member,'speaker-segmentation-models/'+name+'.tar.bz2','b9d683988380daa45cade934279c456003a43c48a5b5d6f213b3b3d134b25027',member)
