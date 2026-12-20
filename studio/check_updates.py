"""Run with the training interpreter. All files and network responses are fixtures."""
import tempfile,shutil
from pathlib import Path
from unittest.mock import patch
import numpy as np
from safetensors.numpy import save_file
import model_updates as m

def run(root):
    name='weights.safetensors'
    original=root/name
    source=root/'new.safetensors'
    save_file({'x':np.zeros((2,2),np.float32)},str(original))
    save_file({'x':np.ones((2,2),np.float32)},str(source))
    old=m.digest(original)
    data={'test':('community/model','1'*40,root,{name:(name,original.stat().st_size,old)})}
    files={name:dict(size=source.stat().st_size,lfs={'sha256':old})}
    def fetch(key,dest,url,sha):shutil.copyfile(source,dest)
    with patch.object(m,'BASE',root/'updates'),patch.object(m,'catalog',return_value=data),patch.object(m,'remote',return_value=('2'*40,files)):
        assert not m.compare('test')['changed']
        files[name]['lfs']['sha256']='a'*64
        try:m.install('test','2'*40,fetch)
        except ValueError:pass
        else:raise AssertionError('Bad checksum accepted')
        assert not m.active('test')
        files[name]['lfs']['sha256']=m.digest(source)
        m.install('test','2'*40,fetch)
        assert not m.compare('test')['changed']
        assert m.digest(m.folder('test',root)/name)==m.digest(source) and m.digest(original)==old
        (m.BASE/'test/active.json').unlink()
        assert m.folder('test',root)==root
        save_file({'x':np.ones((3,2),np.float32)},str(source))
        files[name].update(size=source.stat().st_size,lfs={'sha256':m.digest(source)})
        try:m.install('test','2'*40,fetch)
        except ValueError as exc:assert 'layout' in str(exc)
        else:raise AssertionError('Incompatible update accepted')
        assert not m.active('test')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as t:run(Path(t))
    print('Revision, checksum, layout, activation and restore tests passed.')
