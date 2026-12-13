"""One offline private Kaggle session for matched data, two fresh models, no checkpoints shared."""
import json, hashlib, zipfile, shutil, sys, subprocess, argparse
from pathlib import Path
from kaggle_stage import stage,ROOT,write,digest,OWNER,cli
BASE=ROOT/'kaggle'/'matched'
DS=BASE/'dataset';K=BASE/'kernel';CODE=OWNER+'/ss-druid-matched-1213'
def prepare(cpu=False):
    DS.mkdir(parents=True,exist_ok=True)
    K.mkdir(parents=True,exist_ok=True)
    assert all(x.name in ('specialist.bin','joint.bin','dataset-metadata.json') and not x.is_symlink() for x in DS.iterdir())
    assert all(x.name in ('kernel-metadata.json','launch.py') and not x.is_symlink() for x in K.iterdir())
    m=ROOT/'model'
    cert=json.loads((m/'recovered/split-local/verified.json').read_text('utf8'))
    assert cert['parts']['train']['targets'].get('attack',0)>0
    assert cert['parts']['train']['games']==174 and cert['parts']['valid']['games']==19
    assert digest(m/'recovered/specialist-pack/meta.json')==cert['pack_sha256']
    assert json.loads((m/'joint-pack/meta.json').read_text('utf8'))['parent_sha256']==dict(general=digest(m/'general-pack/meta.json'),specialist=cert['pack_sha256'])
    hashes={}
    for scope in ['specialist','joint']:
        stage(scope)
        shutil.copyfile(ROOT/'kaggle'/scope/'dataset/bc1213.bin',DS/(scope+'.bin'))
        hashes[scope]=digest(DS/(scope+'.bin'))
    write(DS/'dataset-metadata.json',dict(id=CODE+'-inputs',title='SS Druid Matched 1213 Inputs',licenses=[dict(name='other')]))
    md=dict(id=CODE,title='SS Druid Matched 1213',code_file='launch.py',language='python',kernel_type='script',is_private=True,enable_gpu=not cpu,enable_internet=False,dataset_sources=[CODE+'-inputs'],competition_sources=[],kernel_sources=[])
    if not cpu:md['machine_shape']='NvidiaTeslaT4'
    write(K/'kernel-metadata.json',md)
    launcher="""from pathlib import Path
import hashlib, zipfile, tempfile, sys, subprocess, torch
hashes=CHECKSUM
for key,digest in hashes.items():
    p,=Path('/kaggle/input').rglob(key+'.bin')
    assert hashlib.sha256(p.read_bytes()).hexdigest()==digest
    print(key, 'begin', flush=True)
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        with zipfile.ZipFile(p) as z:z.extractall(tmp)
        subprocess.run([sys.executable,'-B',tmp+'/train.py','--out','/kaggle/working/'+key+'/bc','--epochs','6','--batch','96','--device','auto'],check=True)
"""
    (K/'launch.py').write_text(launcher.replace('CHECKSUM',repr(hashes)),encoding='utf8')
def install():
    for key in ['specialist','joint']:
        src=BASE/'result'/key/'bc'
        dst=ROOT/'kaggle'/key/'result/bc'
        metrics=json.loads((src/'metrics.json').read_text(encoding='utf8'))
        assert digest(src/'best.pt')==metrics['checkpoint_sha256'] and metrics['test_used']==False
        with zipfile.ZipFile(DS/(key+'.bin')) as z:assert hashlib.sha256(z.read('meta.json')).hexdigest()==metrics['pack_sha256']
        dst.mkdir(parents=True,exist_ok=True)
        for f in ('best.pt','progress.json','metrics.json'):
            if (dst/f).exists():assert digest(dst/f)==digest(src/f)
            else:shutil.copyfile(src/f,dst/f)
        print(key,metrics['device'],metrics['best_epoch'],metrics['internal_validation']['top1'],flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('op',choices=['stage','upload','push','status','download','install']);p.add_argument('--cpu',action='store_true');a=p.parse_args()
    if a.op in ('stage','upload'):
        prepare(a.cpu)
        if a.op=='upload':cli('datasets','create','-p',DS,'-q')
    elif a.op=='push':
        md=json.loads((K/'kernel-metadata.json').read_text());assert md['is_private'] and not md['enable_internet'] and md['id']==CODE
        cli('kernels','push','-p',K,'-t','7200')
    elif a.op=='status':cli('kernels','status',CODE)
    else:
        if a.op=='download':cli('kernels','output',CODE,'-p',BASE/'result')
        install()
