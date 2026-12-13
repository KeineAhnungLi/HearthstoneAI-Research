"""Reconcile private Kaggle outputs with the local frozen batch. No network."""
import argparse,contextlib,io,sys,tempfile,shutil,zipfile
from pathlib import Path
import arena
A=Path(__file__).resolve().parent

def smoke():
    verify={}
    out0=A/'check1'
    for g in sorted(out0.glob('17*.json')):
        a=arena.read(g)
        verify[g.stem]={}
        for k in ['checkmixed','checkredacted']:
            c=arena.read(A/k/g.name)
            assert all(a[q]==c[q] for q in ['opening','result','trace','first'])
            verify[g.stem][k]=dict(steps=a['steps'],trace=arena.digest(a['trace']))
    assert len(verify)==6
    print('Reproducibility checks: ',len(verify),sum(item['checkredacted']['steps'] for item in verify.values()))
    with tempfile.TemporaryDirectory(dir=A.parent/'temp') as tmp:
        x=Path(tmp)
        for seat in (1,2):
            path=out0/f'17120000-druid-{seat}-old.json'
            shutil.copyfile(path,x/f'17120000-direct_joint-{seat}-specialist.json')
        with contextlib.redirect_stdout(io.StringIO()):
            arena.summarize(x,[(17120000,'direct_joint')],['old','general','joint','specialist'])
        r=arena.read(x/'results.json')
        assert r['head_to_head_only']['games']==2 and r['head_to_head_only']['joint']['WON']==1
        assert r['head_to_head_only']['specialist']['WON']==1 and r['planned_games']==0 and r['all']['complete_seeds']==0
    print('Separate head-to-head scoring OK using old-vs-old mirror fixtures')
    arena.write(A/'acceptance.json',dict(anchors=verify,mirrored_points_test='old-vs-old fixtures only',primary_seeds=[17200000,17210000,17220000],head_to_head_seed=17300000))

def verify(folder,source):
    info=arena.read(folder/'receipt.json')
    assert info['pack_sha256']==arena.sha(source/'dataset/arena-inputs.bin')
    for n in ('protocol.json','checksums.json'):
        assert arena.sha(folder/n)==arena.sha(source/'files'/n)
    f=arena.read(folder/'frozen.json')
    assert f['inputs']==arena.sha(folder/'checksums.json')
    labels=info['labels']
    assert labels==f['labels'] and f['seats']==[1,2] and f['mulligan'] and not f['turn_guard'] and not f['search']
    assert info['seeds']==50 and info['start']==17200000
    specs=[(17200000+10000*j+i,n) for i in range(50) for j,n in enumerate(['dh','shaman','druid'])]
    if 'specialist' in labels and ('joint' in labels or 'general' in labels):
        direct='direct_joint' if 'joint' in labels else 'direct_general'
        specs.extend((17300000+i,direct) for i in range(50))
    assert [list(s) for s in specs]==f['seeds']
    with tempfile.TemporaryDirectory(dir=A.parent/'temp') as tmp:
        x=Path(tmp)
        with zipfile.ZipFile(folder/'paired-traces.zip') as z:
            assert len(set(z.namelist()))==len(z.namelist()) and all(Path(k).name==k for k in z.namelist())
            z.extractall(x)
        assert arena.read(x/'results.json')==arena.read(folder/'results.json')
        count=steps=0
        missing=[]
        for seed,opp in specs:
            for seat in (1,2):
                for label in (['specialist'] if opp.startswith('direct_') else labels):
                    path=x/f'{seed}-{opp}-{seat}-{label}.json'
                    if not path.exists():
                        assert path.with_suffix('.fault').exists(),path
                        missing.append(path.stem)
                        continue
                    g=arena.read(path)
                    assert [seed,opp,seat,label]==[g[k] for k in ['seed','rival','seat','label']]
                    assert g['steps']==len(g['trace']) and arena.POINTS[g['result']]==g['points']
                    assert all(0<=t[2]<t[3] and t[1] in (1,2) for t in g['trace'])
                    count+=1;steps+=g['steps']
        assert len(list(x.glob('17*.json')))==count
        with contextlib.redirect_stdout(io.StringIO()):
            arena.summarize(x,specs,labels)
        expected=arena.read(folder/'results.json')
        observed=arena.read(x/'results.json')
        for value in (expected,observed):
            value['faults'].sort()
            if 'head_to_head_only' in value:value['head_to_head_only']['faults'].sort()
        assert expected==observed
        check=dict(complete=count,steps=steps,failed=missing,pack=info['pack_sha256'],labels=labels)
        print(check)
        arena.write(folder/'reconciled.json',check)
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--smoke',action='store_true')
    ap.add_argument('--outputs',type=Path)
    ap.add_argument('--source',type=Path)
    args=ap.parse_args()
    if args.smoke:smoke()
    else:verify(args.outputs,args.source)
