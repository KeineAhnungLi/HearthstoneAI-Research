"""Post-hoc shared-test analysis. Never fits a model or writes weights."""
import json,csv,sys
from pathlib import Path
from collections import Counter,defaultdict
from export_bc import HERE, WORK, read,write,game_rows
from paired_actions import frozen_rows
def summarize():
    out=HERE/'comparison-local';games=frozen_rows(HERE/'recovered/split-local')
    raw=read(out/'paired-rows.json')
    names=['human','general','mixed','specialist']
    turns={n:Counter() for n in names}
    hand=defaultdict(Counter); seen=Counter(); examples=[]; moments=[]
    decisions={(r['game'],r['event']):r for r in raw}
    assert len(decisions)==len(raw)
    def name(e):return e.get('name') or e.get('id') or '—'
    for i,g in enumerate(games):
        for inp,y,ev in game_rows(g,{},Counter(),with_evidence=True):
            r=decisions.pop((i,ev['event']),None)
            if not r: continue
            assert r['target']==y
            ctx=inp['context']; entities={c['ref']:c for c in ctx['entities']}
            actions=inp['legal_actions']; acts={n:actions[y if n=='human' else r[n]['choice']] for n in names}
            if r['phase']=='mulligan':
                keys=set(s for a in actions for s in a.get('selected',[]))
                for ref in keys:
                    cid=name(entities[ref]);seen[cid]+=1
                    for n in names:hand[cid][n]+=int(ref not in acts[n]['selected'])
                continue
            if r['phase']!='ordinary':continue
            def kind(a):
                k=a['kind']
                if k=='attack':
                    dst=entities[a['target']]
                    return 'face' if dst['zone']=='hero' else 'trade'
                return k
            def pretty(a):
                k=kind(a)
                s=name(entities.get(a.get('source'),{})); t=name(entities.get(a.get('target'),{}))
                return {'face':s+'打脸','trade':s+'解'+t,'end_turn':'结束回合','hero_power':'英雄技能','activate':'启动地标'}.get(k,s+(' → '+t if t!='—' else ''))
            legal={kind(a) for a in actions}
            for n,a in acts.items():
                k=kind(a);v=turns[n]
                v['ordinary']+=1; v['picked_'+k]+=1
                for option in ['face','trade','play','end_turn']:
                    if option in legal:v['had_'+option]+=1
                if 'face' in legal and k=='end_turn':v['face_available_ended']+=1
                if 'face' in legal and 'trade' in legal:v['both']+=1;v['both_picked_'+k]+=1
                if kind(acts['human']) in ('face','trade'):
                    v['human_attacked']+=1;v['attacked_when_human']+=int(k in ('face','trade'))
                    v['same_attack_type']+=int(k==kind(acts['human']))
            if r['mixed']['choice']!=r['specialist']['choice']:
                moments.append(dict(test=i+1,event=ev['event'],turn=ctx['turn'],evidence=r['evidence'],
                    choices={n:pretty(a) for n,a in acts.items()},kinds={n:kind(a) for n,a in acts.items()},right=[n for n in names[1:] if r[n]['hit']]))
    assert not decisions
    write(out/'style.json',dict(by_actor=turns,hand={k:dict(seen=seen[k],**hand[k]) for k in seen},ordinary_disagreements=moments))
    with (out/'留牌对照.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['卡牌','可换张数','真人保留','跨版本通用保留','同批通用保留','克德专精保留'])
        for k,c in seen.most_common():w.writerow([k,c,*[hand[k][n] for n in names]])
    print('Compared',len(raw),'decisions from',len(games),'matches,',len(moments),'ordinary divergences')
if __name__=='__main__':summarize()
