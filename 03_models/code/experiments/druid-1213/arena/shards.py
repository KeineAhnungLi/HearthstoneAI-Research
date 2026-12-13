"""Evaluate 2 x 25 paired seeds on Kaggle CPU using the same private dataset. Verify before pooling."""
import argparse,json,hashlib,zipfile,sys,shutil,tempfile,re,subprocess,time,contextlib,io
from pathlib import Path
import arena
A=Path(__file__).resolve().parent
B=A/'paired'
def prepare():
    src=B/'kernel'
    raw=(src/'run_kaggle.py').read_text('utf8')
    meta=arena.read(src/'kernel-metadata.json')
    assert meta['is_private'] and not meta['enable_gpu'] and not meta['enable_internet']
    assert arena.sha(B/'dataset/arena-inputs.bin') in raw
    assert "SEEDS=50" in raw and "START=17200000" in raw and "'17300000'" in raw
    for i in [0,1]:
        p=B/f'part-{i}'/'kernel'
        p.mkdir(parents=True,exist_ok=True)
        d=dict(meta,id=meta['id']+'-'+str(i),title=meta['title']+' '+str(i))
        arena.write(p/'kernel-metadata.json',d)
        script=raw.replace('SEEDS=50','SEEDS=25').replace('START=17200000','START='+str(17200000+i*25)).replace("'17300000'","'"+str(17300000+i*25)+"'")
        (p/'run_kaggle.py').write_text(script,encoding='utf8')
        assert set(k.name for k in p.iterdir())=={'kernel-metadata.json','run_kaggle.py'}
        print(d['id'])
def join():
    from check_results import verify
    from paired_review import analyze
    out=B/'output';out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=A.parent/'temp') as tmp:
        d=Path(tmp)
        receipts=[];claimed=set(); modes=[]
        for i in [0,1]:
            p=B/f'part-{i}'/'output'
            r=arena.read(p/'receipt.json')
            f=arena.read(p/'frozen.json')
            for key in ['protocol.json','checksums.json']:
                assert arena.sha(p/key)==arena.sha(B/'files'/key)
                shutil.copyfile(p/key,out/key)
            assert r['pack_sha256']==arena.sha(B/'dataset/arena-inputs.bin')
            assert r['start']==17200000+25*i and r['seeds']==25
            assert f['inputs']==arena.sha(p/'checksums.json') and not f['search'] and not f['turn_guard']
            assert r['labels']==f['labels']==['old','general','joint','specialist']
            specs=[(17200000+10000*j+t,n) for t in range(25*i,25*i+25) for j,n in enumerate(['dh','shaman','druid'])]
            specs.extend((17300000+t,'direct_joint') for t in range(25*i,25*i+25))
            assert [list(s) for s in specs]==f['seeds'] and not claimed.intersection(specs)
            claimed.update(specs);receipts.append(r); modes.append({k:v for k,v in f.items() if k!='seeds'})
            with zipfile.ZipFile(p/'paired-traces.zip') as z:
                assert json.loads(z.read('frozen.json'))==f and json.loads(z.read('results.json'))==arena.read(p/'results.json')
                for name in z.namelist():
                    if re.fullmatch(r'17\d{6}-(?:direct_joint|druid|dh|shaman)-[12]-(?:general|old|joint|specialist)\.(?:json|fault)',name):
                        assert not (d/name).exists() and (int(name.split('-')[0]),name.split('-')[1]) in specs
                        (d/name).write_bytes(z.read(name))
        assert modes[0]==modes[1]
        specs=[(17200000+10000*j+t,n) for t in range(50) for j,n in enumerate(['dh','shaman','druid'])]
        specs.extend((17300000+t,'direct_joint') for t in range(50))
        assert set(specs)==claimed
        arena.write(d/'frozen.json',dict(modes[0],seeds=specs))
        with contextlib.redirect_stdout(io.StringIO()):arena.summarize(d,specs,receipts[0]['labels'])
        with zipfile.ZipFile(out/'paired-traces.zip','w',zipfile.ZIP_DEFLATED) as z:
            for x in sorted(d.iterdir()):z.write(x,x.name)
        for key in ['frozen.json','results.json']:shutil.copyfile(d/key,out/key)
        arena.write(out/'receipt.json',dict(seeds=50,start=17200000,labels=receipts[0]['labels'],pack_sha256=receipts[0]['pack_sha256'],parts=receipts))
    verify(out,B);analyze(out)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('op',choices=['prepare','join']);a=ap.parse_args()
    prepare() if a.op=='prepare' else join()
