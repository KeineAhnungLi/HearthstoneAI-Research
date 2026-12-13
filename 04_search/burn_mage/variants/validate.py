"""Frozen deck routing. Only same-list observations are scored. Checkpoints are immutable before the first decision is scored."""
from prepare import HERE, R,read,sig,dump, deck
from pathlib import Path
import torch,sys
from collections import Counter,defaultdict
import export_bc as bc
from deck_policy import PolicyRunner,collate
from strict_mage import protected_fields,blocked
torch.set_num_threads(2)
sys.path.append(str(bc.SS))
@torch.inference_mode()
def measure():
    targets=read(HERE/'targets.json')
    ids={tuple(sorted(g['cards'])):g['id'] for g in targets}
    personal={g['id'] for g in targets if g['personal']}
    baseline=R/'kaggle/specialist/result/bc/best.pt'
    base=PolicyRunner(baseline)
    checks=read(HERE/'receipt.json')
    assert sig(baseline)==checks['base']
    models={}
    for t in targets:
        k=t['id'];q=HERE/'weights'/k/'best.pt'
        assert sig(q)==read(q.with_name('metrics.json'))['checkpoint_sha256']
        r=PolicyRunner(q)
        assert r.vocab==base.vocab and sorted(e['cardId'] for e in r.deck['cards']for _ in range(e['count']))==sorted(t['cards'])
        models[k]=r
    groups={};archive=read(R/'strict/legacy_plus/approved.json')['replays']
    m=read(R/'model/specialist-pack-membership.json')
    validation={g['replay_id']for g in m['valid']}
    groups['internal']=[g for g in archive if g['replay_id']in validation]
    groups['recent']=sum((read(R/'strict'/k/'approved.json')['replays'] for k in ('enhanced','diamond_plus')),[])
    fit=[g for g in archive if g['replay_id'] not in validation]+read(HERE/'extra/approved.json')['replays']
    consumed=set().union(*(bc.aliases(g) for g in fit))
    shared={g['recorder_key']for g in fit if not g.get('separate_recorder_branch')}
    restricted={g['recorder_key']for g in fit if g.get('separate_recorder_branch')}
    excluded=protected_fields()
    drop=bc.read(bc.OLD/'turn-replacements.json')
    rows=defaultdict(list);report=defaultdict(Counter)
    for split,gs in groups.items():
        for g in gs:
            assert sig(Path(g['samples_path']))==g['samples_sha256']
            assert not blocked(g,excluded) and consumed.isdisjoint(bc.aliases(g))
            consumed.update(bc.aliases(g))
            k=ids[deck(g)]
            assert g['recorder_key'] not in shared
            if k in personal:
                assert split=='recent'
                sub='recorder_overlap' if g['recorder_key'] in restricted else 'recent_clean'
            else:
                assert g['recorder_key'] not in restricted
                sub='recent_clean' if split=='recent' else 'internal'
            rep={'excluded':drop.get(g['replay_id'],{}).get('excluded',[])} if split=='internal' else {}
            for v,y in bc.game_rows(g,rep,Counter()):
                row=bc.policy.encode(v,base.vocab,y,consequences=True)
                rows[k].append((sub,row,v['legal_actions'][y]['kind'],g['replay_id']))
    compare=defaultdict(list)
    for k,items in rows.items():
        for j in range(0,len(items),48):
            a=items[j:j+48]
            b=collate([t[1]for t in a],'cpu')
            old=base.model(b);new=models[k].model(b)
            for i,(sub,r,kind,game) in enumerate(a):
                target=r['label'];lo=old[i].log_softmax(-1);ln=new[i].log_softmax(-1)
                x=int(lo.argmax());y=int(ln.argmax())
                delta=dict(n=1,base_hit=int(x==target),hit=int(y==target),base_nll=-float(lo[target]),nll=-float(ln[target]),changed=int(x!=y),
                 gained=int(x!=target and y==target),lost=int(x==target and y!=target))
                groups=(k,sub,sub+'.'+kind)
                for key in groups:report[key].update(delta)
                compare[game].append((k,sub,x==target,y==target))
    totals={}
    for k,v in report.items():
        x=dict(v)
        x.update(base_nll=round(v['base_nll']/v['n'],5),nll=round(v['nll']/v['n'],5))
        totals[k]=x
    for k in ('internal','recent_clean','recorder_overlap'):
        dg=[sum(int(r[3])-int(r[2])for r in group)for group in compare.values()if group[0][1]==k]
        totals[k].update(games=len(dg),more_correct=sum(d>0 for d in dg),fewer_correct=sum(d<0 for d in dg))
        print(k,totals[k],flush=True)
    assert totals['internal']['n']==1155 and totals['recent_clean']['n']+totals['recorder_overlap']['n']==681
    assert totals['recent_clean']['base_hit']+totals['recorder_overlap']['base_hit']==315
    dump(HERE/'validation.json',totals)
if __name__=='__main__':measure()
