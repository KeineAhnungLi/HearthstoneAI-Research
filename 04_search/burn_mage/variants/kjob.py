"""Private CPU job, explicit file allowlist. New, isolated Kaggle slug."""
import hashlib,os,sys,subprocess,json,re,zipfile
from pathlib import Path
here=Path(__file__).resolve().parent;root=here.parent
work=here/'job';ds=work/'dataset';kernel=work/'kernel'
id='keineahnung810975/ss-burn-variants-1213'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def cli(*args):subprocess.run([sys.executable,'-B','-m','kaggle',*map(str,args)],check=True)
def write(p,x):p.write_text(json.dumps(x,indent=2),encoding='utf8')
def stage():
    ds.mkdir(parents=True,exist_ok=True);kernel.mkdir(parents=True,exist_ok=True)
    assert not any(p.name not in ['bundle.bin','dataset-metadata.json'] or p.is_symlink()for p in ds.iterdir())
    assert not any(p.name not in ['launch.py','kernel-metadata.json'] or p.is_symlink()for p in kernel.iterdir())
    scripts=root/'model'
    ckpt=root/'kaggle/specialist/result/bc/best.pt'
    assert sha(ckpt)=='449b7d4c0f6e40a99432743ad749dae514da274a029cc354fba02f5764aef189'
    files={'base.pt':ckpt,'fit_heads.py':here/'fit_heads.py','deck_policy.py':scripts/'deck_policy.py','train.py':scripts/'train.py','profiles.json':here/'private_pack/profiles.json'}
    meta=json.loads(files['profiles.json'].read_bytes())
    assert set(meta)=={'chunks','groups','targets','counts'}
    assert len(meta['targets'])==32
    assert not any(x in files['profiles.json'].read_text() for x in ('recorder_key','source_sha256','provider_id','samples_path','match_key','replay_id','http:','https:'))
    for r in meta['chunks']:
        f=r['file'];p=here/'private_pack'/f
        assert re.fullmatch('train-[0-9]+[.]npz',f) and sha(p)==r['sha256']
        files[f]=p
    with zipfile.ZipFile(ds/'bundle.bin','w',compression=zipfile.ZIP_STORED)as z:
        for name,p in files.items():
            assert p.is_file()and not p.is_symlink()
            z.writestr(zipfile.ZipInfo(name),p.read_bytes())
    write(ds/'dataset-metadata.json',dict(id=id+'-inputs',title='SS Burn Variants 1213 Inputs',licenses=[dict(name='other')]))
    write(kernel/'kernel-metadata.json',dict(id=id,title='SS Burn Variants 1213',code_file='launch.py',language='python',kernel_type='script',is_private=True,enable_gpu=False,enable_internet=False,dataset_sources=[id+'-inputs'],kernel_sources=[],competition_sources=[]))
    code="""from pathlib import Path
import sys,tempfile,zipfile,subprocess,hashlib
p,=Path('/kaggle/input').rglob('bundle.bin')
assert hashlib.sha256(p.read_bytes()).hexdigest()=='HASH'
with tempfile.TemporaryDirectory() as tmp:
    with zipfile.ZipFile(p)as z:z.extractall(tmp)
    subprocess.run([sys.executable,'-B','-u',tmp+'/fit_heads.py',tmp+'/heads'],check=True)
    with zipfile.ZipFile('/kaggle/working/heads.zip','w',zipfile.ZIP_DEFLATED) as z:
        for f in (Path(tmp)/'heads').iterdir():z.write(f,f.name)
"""
    (kernel/'launch.py').write_text(code.replace('HASH',sha(ds/'bundle.bin')),encoding='utf8')
    print('private pack',sha(ds/'bundle.bin'),(ds/'bundle.bin').stat().st_size,flush=True)
if __name__=='__main__':
    op=sys.argv[1]
    if op=='stage':stage()
    elif op=='upload':
        stage();cli('datasets','create','-p',ds,'-q')
    elif op=='push':
        meta=json.loads((kernel/'kernel-metadata.json').read_bytes())
        assert meta['is_private']and meta['id']==id and not meta['enable_internet']
        cli('kernels','push','-p',kernel,'-t','3000')
    elif op=='status':cli('kernels','status',id)
    elif op=='download':cli('kernels','output',id,'-p',work/'result')
    elif op=='log':cli('kernels','logs',id)
    else:raise ValueError(op)
