"""Portable BC snapshots, offline results and inference loader. Does not include the private replay corpus."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import json
H=Path(__file__).resolve().parent
def run():
    dest=H/'BurnMage-32-BC.zip'
    targets=json.loads((H/'targets.json').read_bytes())
    files={n:H/n for n in ['route.py','构筑对比.html','targets.json','metrics_table.json','validation.json','rollup.json','receipt.json','train_summary.json','README.md','one-change/result.json','check_m32/result.json']}
    files['deck_policy.py']=H.parent/'model/deck_policy.py'
    for t in targets:
        for f in ('best.pt','metrics.json'):
            k='weights/'+t['id']+'/'+f
            files[k]=H/k
    with ZipFile(dest.with_suffix('.tmp'),'w',compression=ZIP_DEFLATED,compresslevel=1)as z:
        for k,p in files.items():
            assert p.is_file() and not p.is_symlink()
            z.write(p,k)
    with ZipFile(dest.with_suffix('.tmp'))as z:
        assert z.testzip() is None and len(z.namelist())==len(files)
    dest.with_suffix('.tmp').replace(dest)
    print(dest,len(files),dest.stat().st_size)
if __name__=='__main__':run()
