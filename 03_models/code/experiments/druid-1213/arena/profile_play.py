"""Post-hoc behavior summaries. Uses only complete paired groups. No outcome retuning."""
from pathlib import Path
import zipfile,json,collections
import arena as a
from paired_review import stats,names
p=Path(__file__).resolve().parent/'paired/output'
f=a.read(p/'frozen.json')
arms=f['labels']
scores={l:collections.defaultdict(dict) for l in arms}
usage={l:collections.Counter() for l in arms}
vs=collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
first=collections.defaultdict(collections.Counter)
direct=collections.defaultdict(collections.Counter)
cards=names()
def add(g,l,seat,stats):
    used=set()
    stats['games']+=1
    for i,(n,actor,idx,count,key,kind,source,target,sel) in enumerate(g['trace']):
        if actor!=seat:continue
        if kind=='mulligan':
            stats['redrawn']+=len(sel)
            for card in sel:stats['out_'+str(cards.get(card,card))]+=1
            continue
        if kind=='play':
            used.add(str(cards.get(source,source)))
            if source in ('CORE_EX1_169','GAME_005'):
                name=cards[source]
                stats['played_'+name]+=1
                nxt=g['trace'][i+1:i+2]
                if nxt and nxt[0][:2]==[n,seat] and nxt[0][5]=='end_turn':
                    stats['before_end_'+name]+=1
        if n>8:continue
        stats['t1-4_'+kind]+=1
        if kind=='play':stats['early_'+str(cards.get(source,source))]+=1
        if kind=='end_turn' and count>1:stats['t1-4_end_with_other_actions']+=1
    for c in used:stats['used_'+c]+=1
with zipfile.ZipFile(p/'paired-traces.zip') as z:
    files=set(z.namelist())
    for seed,opp in f['seeds']:
        mirror=opp.startswith('direct')
        jobs=[(s,l,f'{seed}-{opp}-{s}-{l}.json') for s in [1,2] for l in (['specialist'] if mirror else arms)]
        if not all(k in files for _,_,k in jobs):continue
        batch=collections.defaultdict(float)
        for s,l,k in jobs:
            g=json.loads(z.read(k))
            if mirror:
                add(g,l,s,direct[l])
                add(g,'joint',3-s,direct['joint'])
                first['direct_specialist']['first' if s==g['first'] else 'second']+=g['points']
                continue
            batch[l]+=g['points']*.5
            first[l]['first' if s==g['first'] else 'second']+=g['points']
            add(g,l,s,usage[l]);add(g,l,s,vs[opp][l])
        for l,x in batch.items():scores[l][opp][seed]=x
pairs={}
for l,r in [('joint','specialist'),('specialist','general'),('joint','general'),('specialist','old')]:
    pairs[l+'_minus_'+r]=stats([[x-scores[r][opp][s] for s,x in group.items()] for opp,group in scores[l].items()])
out=dict(secondary_contrasts=pairs,points_by_initiative=first,counts=usage,by_rival=vs,direct=direct)
a.write(p/'behavior.json',out)
print(json.dumps(pairs,ensure_ascii=False))
print(dict(first))
for section in [usage,direct]:
    print({k:[section[l][k] for l in section] for k in sorted(set().union(*section.values())) if k.startswith(('games','redrawn','early_','t1-4','used_克苏恩','used_火光','used_柳牙','used_梦境'))})
