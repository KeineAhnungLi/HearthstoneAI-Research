"""Materialise standard loadable PolicyRunner weights from the private Kaggle heads."""
from pathlib import Path
from collections import Counter
import zipfile,json,os,sys,io,torch,hashlib
from prepare import HERE,R,read,sig,dump
from deck_policy import PolicyRunner
torch.set_num_threads(1)
path=HERE/'job/result/heads.zip'
base=R/'kaggle/specialist/result/bc/best.pt'
targets=read(HERE/'targets.json')
weights=HERE/'weights'
state=torch.load(base,map_location='cpu',weights_only=True)
head_keys={k for k in state['model']if k.startswith(('scorer.','consequence_score.'))}
def main():
    actual=set()
    with zipfile.ZipFile(path)as z:
        receipt=json.loads(z.read('receipt.json'))
        assert receipt['base']==sig(base) and receipt['script']==sig(HERE/'fit_heads.py')
        assert receipt['profiles']==sig(HERE/'private_pack/profiles.json')
        assert set(receipt['stats'])=={g['id'] for g in targets}
        for target in targets:
            name=target['id']
            section=receipt['stats'][name]
            assert section['exact']==target['train'] and section['support_rows']==target['rows'] and section['support_games']==target['donors']
            raw=z.read(name+'.pt')
            assert hashlib.sha256(raw).hexdigest()==section['head_sha256']
            h=torch.load(io.BytesIO(raw),map_location='cpu',weights_only=True)
            assert set(h)==head_keys and all(torch.isfinite(t).all() and t.shape==state['model'][k].shape for k,t in h.items())
            fingerprint=hashlib.sha256(b''.join(h[k].contiguous().numpy().tobytes()for k in sorted(h))).hexdigest()
            assert fingerprint not in actual;actual.add(fingerprint)
            deck={'class_name':'mage','fingerprint':'burn-1213-'+name,
                  'cards':[dict(cardId=k,count=v)for k,v in sorted(Counter(target['cards']).items())]}
            params=dict(state['model']);params.update(h)
            checkpoint=dict(state,model=params,deck=deck,adapter=dict(id=name,steps=section['steps'],
                            source_sha256=receipt['base'],head_digest=fingerprint))
            folder=weights/name;folder.mkdir(parents=True,exist_ok=True)
            q=folder/'best.pt'
            if not q.exists():
                tmp=folder/'best.tmp';torch.save(checkpoint,tmp);os.replace(tmp,q)
            runner=PolicyRunner(q)
            assert runner.deck==deck and all(torch.equal(v,params[k])for k,v in runner.model.state_dict().items())
            dump(folder/'metrics.json',dict(**section,head_digest=fingerprint,checkpoint_sha256=sig(q),
                 source_sha256=receipt['base'],recorders=target['recorders'],transfer_only=not target['train'],personal=target['personal']))
        assert len(actual)==len(targets)==32
        dump(HERE/'receipt.json',receipt)
        print(len(actual),'unique heads materialized',receipt['seconds'],'seconds,',sum(x['steps']for x in receipt['stats'].values()),'steps')
if __name__=='__main__':main()
