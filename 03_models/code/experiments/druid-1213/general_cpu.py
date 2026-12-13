"""Release a CPU path for the cross-version baseline in case the T4 stays queued."""
import json,sys,subprocess
from kaggle_stage import ROOT,write,OWNER,cli
p=ROOT/'kaggle/general'
k=p/'kernel';d=p/'cpu-kernel'
d.mkdir(exist_ok=True)
md=json.loads((k/'kernel-metadata.json').read_text())
md.update(id=OWNER+'/ss-general-1213-cpu',title='SS General 1213 CPU',enable_gpu=False)
md.pop('machine_shape')
assert md['is_private'] and not md['enable_internet']
write(d/'kernel-metadata.json',md)
code=(k/'launch.py').read_text().replace("assert torch.cuda.is_available(), 'GPU was requested'","assert not torch.cuda.is_available()").replace("'--device','cuda'","'--device','cpu'")
(d/'launch.py').write_text(code,encoding='utf8')
if '--push' in sys.argv:
    status=subprocess.check_output([sys.executable,'-B','-m','kaggle','kernels','status',OWNER+'/ss-general-bc-1213'])
    print(status.decode())
    if b'QUEUED' in status:cli('kernels','push','-p',d,'-t','10800')
