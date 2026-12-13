"""Read current epoch (no training or mutation) using authenticated kaggle CLI."""
import json, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
def latest(key):
    try:r=subprocess.run([sys.executable,'-B','-u','-m','kaggle','kernels','logs','-f','keineahnung810975/'+key],capture_output=True,timeout=18).stdout
    except subprocess.TimeoutExpired as e:r=e.output or b''
    lines=[];mark='';arena=[]
    for s in r.decode('utf8','replace').splitlines():
        if s.startswith('17') and len(s.split())==6:arena.append(s)
        try:ev=json.loads(s)
        except ValueError:continue
        if not isinstance(ev,dict):continue
        if 'scope' in ev:mark=ev['scope']
        if 'epoch' in ev:lines.append([mark,ev['epoch'],ev['elapsed_s'],round(ev['valid']['top1'],4)])
    print(key,lines[-3:] if lines else [len(arena),arena[-2:],r.count(b'Traceback'),r.decode('utf8','replace')[-140:]],flush=True)
with ThreadPoolExecutor(2) as pool:list(pool.map(latest,sys.argv[1:] or ['ss-general-1213-cpu','ss-druid-matched-1213']))
