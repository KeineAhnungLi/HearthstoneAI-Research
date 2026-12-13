"""Read-only local checks before copying a train-only pack to a private Kaggle Dataset."""
from pathlib import Path
import argparse,json,hashlib,re
import numpy as np
from collections import Counter
from export_bc import sha,read,safe_word,SCHEMA
from deck_policy import KINDS,CONSEQUENCE_FIELDS,NUM_DIM
HERE=Path(__file__).resolve().parent

def verify(root):
    m=read(root/'meta.json'); vocabulary=read(root/'vocab.json')
    assert not m['smoke'] and m['schema']==SCHEMA and m['scope'] in ('general','specialist')
    assert set(m['parts'])=={'train','valid'} and list(CONSEQUENCE_FIELDS)==m['components']
    assert sha(root/'vocab.json')==m['vocab_sha256'] and sha(root/'deck_policy.py')==m['policy_sha256']==sha(HERE/'deck_policy.py')
    assert sha(root/'train.py')==sha(HERE/'train.py')
    assert all(k in ('<pad>','<unknown>') or safe_word(k) for k in vocabulary)
    assert sorted(vocabulary.values())==list(range(len(vocabulary)))
    expected={'train.py','deck_policy.py','meta.json','vocab.json'}
    info={'pack_sha256':sha(root/'meta.json'),'vocab':len(vocabulary),'scope':m['scope'],'parts':{}}
    for split,p in m['parts'].items():
        n=0;counts=Counter();maximum=Counter()
        for i,b in enumerate(p['chunks']):
            fn=b['file'];expected.add(fn)
            assert fn==f'{split}-{i:03d}.npz' and sha(root/fn)==b['sha256']
            with np.load(root/fn,allow_pickle=False) as data:
                assert set(data)=={'sizes','nums','cats','selected','kinds','action_nums','mask','refs','consequences'}
                vals={k:data[k] for k in data}
                assert all(v.dtype.kind in 'bifu' for v in vals.values())
                assert all(np.isfinite(v).all() for v in vals.values() if v.dtype.kind=='f')
                nt,na,y=vals['sizes'].T
                assert len(y)==b['rows'] and min(nt)>0 and min(na)>=2 and min(y)>=0 and np.all(y<na)
                assert vals['cats'].min()>=0 and vals['cats'].max()<len(vocabulary)
                assert vals['nums'].shape==(sum(nt),NUM_DIM) and len(vals['cats'])==sum(nt)
                assert vals['action_nums'].shape==(sum(na),5) and vals['consequences'].shape==(sum(na),2*len(CONSEQUENCE_FIELDS))
                assert vals['kinds'].min()>=0 and vals['kinds'].max()<len(KINDS)
                max_ref=np.repeat(nt,na)[:,None]
                for key in ('refs','selected'):
                    assert vals[key].min()>=-1 and np.all(vals[key]<max_ref)
                offsets=na.cumsum()-na
                assert np.all(vals['mask'][offsets+y]) and np.all(np.add.reduceat(vals['mask'],offsets)>=2)
                counts.update(KINDS[i] for i in vals['kinds'][offsets+y])
                maximum|=Counter(tokens=int(max(nt)),actions=int(max(na)),attributes=vals['cats'].shape[1])
                n+=len(y)
        assert n==sum(p['phases'].values())==sum(p['classes'].values())==sum(p['clients'].values())
        assert counts['mulligan']>=p['mulligan_games']>0
        info['parts'][split]=dict(rows=n,games=p['games'],mulligan_games=p['mulligan_games'],class_count=len(p['classes']),targets=counts,largest=maximum)
    if m['scope']=='specialist':
        assert sum(p['games'] for p in m['parts'].values())>=100 and sum(p['mulligan_games'] for p in m['parts'].values())>=80
    assert {p.name for p in root.iterdir()}==expected, 'Unexpected file in upload pack'
    return info
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pack',type=Path)
    args=parser.parse_args()
    print(json.dumps(verify(args.pack),indent=2))
