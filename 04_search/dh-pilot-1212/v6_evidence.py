"""Audit receipts and summarize pair-level label robustness without fitting."""
import hashlib,csv,json
from collections import Counter
from v6_fit import check,group,read,D,PLAN,write
def audit():
    p=read(PLAN)
    cache={};seen=set();future=set();decks=set();opens=set();prefix=set()
    gaps=Counter();stage=Counter();worlds=Counter()
    for seed,digest in p['source_sha256'].items():
        raw=(D/'sources'/(seed+'.json')).read_bytes()
        assert hashlib.sha256(raw).hexdigest()==digest
    for seed,i,root,part in p['entries']:
        if seed not in cache:cache={seed:read(D/'sources'/f'{seed}.json')}
        g=cache[seed];r=g['rows'][i]
        check(r,seed)
        assert r['root']==root and root not in seen and part==group(seed)
        assert not set(r['futures'])&future and not set(r['decks'])&decks
        assert (seed,r['turn']) not in prefix and r['prefix']==g['prefix'][:len(r['prefix'])]
        prefix.add((seed,r['turn']));seen.add(root);future.update(r['futures']);decks.update(r['decks'])
        if r['delta'] and part=='train':
            opens.add(seed);gaps['nonzero']+=1
            gaps['full_top_differs']+=int(len(set(r['top']))>1)
            stage[r['stage']]+=1
        for x,y in zip(r['runs'][::2],r['runs'][1::2]):
            worlds['paired_worlds']+=1
            worlds['same_terminal_score']+=int(x['score']==y['score'])
            worlds['steps']+=len(x['indices'])+len(y['indices'])+len(x['forced'])+len(y['forced'])
    assert not set(decks)&future
    assert len(seen)==len(prefix) and len(seen)*4==len(decks)==len(future)
    assert gaps['nonzero']>=1000
    print('training signal',len(opens),gaps,stage,'crossed',worlds)
    def rows(n):
        with (D/(n+'.csv')).open('r',encoding='utf-8-sig') as f:return list(csv.DictReader(f))
    rs=rows('offline');switches={}
    for l,r in [('fixed','old'),('adaptive','old'),('adaptive','fixed')]:
        vals=[a for a in rs if (float(a[l])>0)!=(float(a[r])>0)]
        wins=sum((float(a[l])>0)==(float(a['delta_B_minus_A'])>0) for a in vals if float(a['delta_B_minus_A']))
        ties=sum(not float(a['delta_B_minus_A']) for a in vals)
        switches[l+'_vs_'+r]=dict(n=len(vals),wins=wins,losses=len(vals)-wins-ties,ties=ties)
    label=rows('sensitivity');stable={}
    for tag in ['redraw','greedy']:
        for level in ('weak','strong'):
            group_rows=[a for a in label if (abs(float(a['delta']))>=.5)==(level=='strong')]
            same=sum(float(a['delta'])*float(a[tag])>0 for a in group_rows)
            opposite=sum(float(a['delta'])*float(a[tag])<0 for a in group_rows)
            stable[tag+'_'+level]=dict(n=len(group_rows),same=same,opposite=opposite,tied=len(group_rows)-same-opposite)
    report=dict(receipts=len(p['source_sha256']),unique_active=len(seen),new_nonzero_source_games=len(opens),
        counts=dict(gaps),nonzero_stages=dict(stage),consistency=dict(worlds),held_changes=switches,sensitivity=stable)
    print(stable);write(D/'evidence.json',report)
if __name__=='__main__':audit()
