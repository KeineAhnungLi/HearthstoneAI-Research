"""Report seed-paired contrasts and trace evidence after check_results.py verifies the downloads."""
from pathlib import Path
import argparse, json, zipfile
from collections import Counter, defaultdict
import numpy as np
from arena import read,write

A=Path(__file__).resolve().parent
D=A.parents[1]
R=D/'repair-1212/v3722r302'
def names():
    cards={r['id']:r['name'] for r in read(R/'hearthstone/data/card-rule-normalized.json')['records']}
    for v in read(D/'dh-pilot-1212/diagnostics/meta-1213/lists.json').values():
        cards.update(zip(v['cards'],v['card_names']))
    cards.update({'HERO_06':'我方德鲁伊或对方德鲁伊','HERO_06bp':'变形','HERO_10':'恶魔猎手','HERO_02':'萨满','GAME_005':'幸运币'})
    return cards
def stats(groups):
    values=[np.array(xs,dtype=float) for xs in groups if xs]
    if not values:return None
    rng=np.random.default_rng(12131213)
    draws=sum(rng.choice(row,size=(20000,len(row)),replace=True).sum(1) for row in values)/sum(len(row) for row in values)
    data=np.concatenate(values)
    ci=np.quantile(draws,[.025,.975])
    return dict(paired_seed_count=len(data),mean=float(data.mean()),ci95=ci.tolist(),
                positive=int((data>0).sum()),zero=int((data==0).sum()),negative=int((data<0).sum()))
def describe(row,labels):
    turn,actor,index,count,key,kind,source,target,sel=row
    def c(x):return labels.get(x,x)
    return dict(turn=turn,actor=actor,index=index,candidates=count,kind=kind,source=c(source),target=c(target),
                selected=[c(x) for x in sel],action_key=key)
def analyze(folder):
    receipt=read(folder/'reconciled.json')
    frozen=read(folder/'frozen.json')
    labels=receipt['labels']
    if 'specialist' in labels:
        left='joint' if 'joint' in labels else 'general'
        right='specialist'
    else:
        left='general'
        right='old'
    assert left in labels and right in labels
    cards=names()
    def fetch(seed,opp,seat,label):
        n=f'{seed}-{opp}-{seat}-{label}.json'
        if n not in all_names:return None
        return json.loads(z.read(n))
    groups=defaultdict(list);delta_mirror=[];flips=[];different=Counter();flags=[];prefs=Counter()
    with zipfile.ZipFile(folder/'paired-traces.zip') as z:
        all_names=set(z.namelist())
        for seed,opp in frozen['seeds']:
            if opp.startswith('direct_'):
                pair=[fetch(seed,opp,i,'specialist') for i in (1,2)]
                if all(pair):delta_mirror.append(sum(x['points'] for x in pair)/2-.5)
                continue
            both=[{k:fetch(seed,opp,i,k) for k in labels} for i in (1,2)]
            if not all(g for row in both for g in row.values()):continue
            groups[opp].append(sum(row[left]['points']-row[right]['points'] for row in both)/2)
            for row in both:
                a,b=row[left],row[right]
                assert a['opening']==b['opening']
                divergence=next(((i,r,s) for i,(r,s) in enumerate(zip(a['trace'],b['trace'])) if r!=s),None)
                if not divergence:
                    if a['result']!=b['result'] or len(a['trace'])!=len(b['trace']):
                        flags.append([seed,opp,a['seat'],'same_prefix_but_outcome_or_length_differs'])
                    else:different['same']+=1
                    continue
                i,r,s=divergence
                if r[1]!=a['seat'] or s[1]!=a['seat'] or r[:2]!=s[:2] or r[3]!=s[3]:
                    flags.append([seed,opp,a['seat'],'first_difference_uncontrolled'])
                    continue
                phase='mulligan' if r[5]=='mulligan' else 'choice' if r[5]=='choose' else 'action'
                different[phase]+=1
                if {a['result'],b['result']}=={'WON','LOST'}:
                    winner=left if a['result']=='WON' else right
                    prefs[(opp,winner)]+=1
                    flips.append(dict(seed=seed,rival=opp,seat=a['seat'],winner=winner,phase=phase,step=i+1,
                                      first=a['first'],left=describe(r,cards),right=describe(s,cards)))
    output=dict(left=left,right=right,compared='left points minus right points per game',
        interval='20,000 bootstraps, whole seed pair sampled within opponent',
        by_opponent={k:stats([v]) for k,v in groups.items()},all=stats(groups.values()),
        head_to_head_specialist_minus_half=stats([delta_mirror]),
        first_divergence=dict(different),unexpected_divergences=flags,
        flips={'/'.join(k):v for k,v in prefs.items()})
    write(folder/'paired-review.json',output)
    write(folder/'flip-index.json',flips)
    print(json.dumps(output,ensure_ascii=False,indent=2))
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('folder',type=Path)
    analyze(ap.parse_args().folder)
