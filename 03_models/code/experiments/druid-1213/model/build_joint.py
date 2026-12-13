"""Add one copy of the specialist train split to the historical shared BC pack.
Select on the exact same current-patch validation games as specialist. Never opens test files."""
import json, shutil, hashlib
from pathlib import Path
from collections import Counter
import numpy as np
base=Path(__file__).resolve().parent
a=base/'general-pack'; b=base/'recovered/specialist-pack'; out=base/'joint-pack'
def read(p):return json.loads(p.read_text(encoding='utf8'))
def write(p,obj):p.write_text(json.dumps(obj,indent=2,ensure_ascii=False),encoding='utf8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    ga,sp=read(a/'meta.json'),read(b/'meta.json')
    assert not ga['smoke'] and not sp['smoke'] and ga['scope']=='general' and sp['scope']=='specialist'
    assert ga['policy_sha256']==sp['policy_sha256'] and ga['components']==sp['components']
    assert sha(a/'train.py')==sha(b/'train.py')
    assert set(ga['parts']['train']['clients']).isdisjoint(sp['parts']['train']['clients'])
    assert 'test' not in ga['parts'] and 'test' not in sp['parts']
    out.mkdir(exist_ok=True)
    assert not (out/'meta.json').exists()
    vocab=read(a/'vocab.json'); sv=read(b/'vocab.json')
    assert vocab['<pad>']==sv['<pad>']==0 and vocab['<unknown>']==sv['<unknown>']==1
    assert sorted(vocab.values())==list(range(len(vocab))) and sorted(sv.values())==list(range(len(sv)))
    assert 'card:BE_EVENT_106' in sv
    m=np.zeros(len(sv),dtype=np.int16)
    for name,i in sorted(sv.items(),key=lambda kv:kv[1]):
        if name not in vocab:vocab[name]=len(vocab)
        m[i]=vocab[name]
    assert len(vocab)<32767 and len(set(m.tolist()))==len(sv)
    write(out/'vocab.json',vocab)
    for f in ['train.py','deck_policy.py']:shutil.copyfile(a/f,out/f)
    parts={}
    for split in ['train','valid']:
        stats=Counter(); chunks=[]; sub={k:Counter() for k in ('classes','phases','filters','clients')}
        srcs=[(a,ga),(b,sp)] if split=='train' else [(b,sp)]
        for d,meta in srcs:
            part=meta['parts'][split]
            for k in ('games','mulligan_games'):stats[k]+=part[k]
            for k in sub:sub[k].update(part[k])
            for c in part['chunks']:
                src=d/c['file'];dest=out/f'{split}-{len(chunks):03d}.npz'
                assert sha(src)==c['sha256']
                if d==a:shutil.copyfile(src,dest)
                else:
                    with np.load(src,allow_pickle=False) as v:data=dict(v.items())
                    assert data['cats'].min()>=0 and data['cats'].max()<len(m)
                    data['cats']=m[data['cats']]
                    np.savez_compressed(dest,**data)
                chunks.append(dict(file=dest.name,rows=c['rows'],sha256=sha(dest)))
        parts[split]=dict(**stats,**sub,chunks=chunks)
    ga.update(parts=parts,split_method='joint-train-once-same-cthun-druid-validation-as-specialist',vocab_sha256=sha(out/'vocab.json'),
              parent_sha256=dict(general=sha(a/'meta.json'),specialist=sha(b/'meta.json')))
    ga['deck']['fingerprint']='standard-joint-1213'
    assert parts['valid']['phases']==sp['parts']['valid']['phases']
    write(out/'meta.json',ga)
    print('Validation unchanged',len(vocab),parts['train']['games'],parts['valid']['games'],ga['parent_sha256'])
if __name__=='__main__':main()
