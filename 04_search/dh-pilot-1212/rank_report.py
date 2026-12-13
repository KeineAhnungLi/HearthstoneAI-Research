"""Summarize frozen blocks separately. Every reported game is paired and checked."""
from rank_extra import rows,extra
from rank_arena import OUT,ROOT,paired_rows,_verified
from rank_statistics import paired_summary
from rank_confirm import schedule,traces,first,CONF
from rank_fit import load_scorer
from run_pilot import read,write
from collections import Counter
import csv,json
def export(name,items):
    with (ROOT/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,list(items[0]));w.writeheader();w.writerows(items)
def pct(x):return f'{100*x:.1f}%'
def results():
    load_scorer()
    a=paired_rows('mirror');b=rows();c=paired_rows('dk')
    stats={name:paired_summary(r) for name,r in [('initial',a),('replication',b),('combined',a+b),('blood',c)]}
    games=[];evidence=[];flow=Counter()
    jobs=list(schedule())+[(n+100,k,0,[(1,'mirror'),(2,'mirror')]) for n,k in enumerate(extra())]
    for _,k,seat,g in jobs:
        block='blood' if seat else 'replication' if k>=12153000 else 'initial'
        rec=[_verified(k,j,arm) for j,arm in g]
        t=traces(k,g)
        j=first(t)
        f=read(CONF/f'{k}_{seat}.json')
        assert f['step']==j
        for game,trace in zip(rec,t):
            assert len(trace)==game['n']
            games.append({x:game[x] for x in ('seed','seat','arm','result','turn','n','sec','rank_panels','rank_changed','rank_accepted','trace_sha256')})
            for n,r in enumerate(trace):
                if r['player']!='learned':continue
                h=r['detail'].get('rank_audit',{})
                if h.get('eligible'):flow['two_or_more']+=1
                if 'changed' in h:flow['scored']+=1
                if h.get('changed'):
                    flow['new_leader']+=1
                    if h['accepted']:
                        flow['gate_accepted']+=1
                        use=[s['selected'] for s in trace[n:] if s['turn']==r['turn']]
                        labels=h['reranked']
                        if labels==use[:len(labels)]:
                            flow['followed_labels']+=1
                            if use[len(labels):] in (['结束回合'],[]):flow['no_extra_moves']+=1
        rates=f.get('rates',{})
        item=dict(block=block,seed=k,seat=seat,first_step=j,turn=f.get('turn'),status=f['status'],
             learned_points=rec[0]['score']+(rec[1]['score'] if not seat else 0),
             manual_points=rec[1]['score'] if seat else 2-rec[0]['score']-rec[1]['score'],
             learned_line='',manual_line='',learned_fork=rates.get('learned'),manual_fork=rates.get('manual'),
             first_reason='',original_reason='',threshold_rejection=False)
        if j is not None:
            side=0 if t[0][j]['player']=='learned' else 1
            left=t[side];right=t[1-side]
            assert left[j]['key']==right[j]['key']==f['root']
            trigger=[r for r in left[:j+1] if r['turn']==f['turn'] and r['detail'].get('abstention')=='insufficient_advantage']
            item.update(learned_line=' / '.join(f['lines']['learned']),manual_line=' / '.join(f['lines']['manual']),
                first_reason=left[j]['detail']['reason'],original_reason=right[j]['detail']['reason'],threshold_rejection=bool(trigger))
        evidence.append(item)
    assert len(games)==200 and len(evidence)==100
    export('games.csv',games);export('pairs.csv',evidence);export('labels.csv',read(ROOT/'decisions.json'))
    check={}
    for block in ('initial','replication','blood','all'):
        items=[r for r in evidence if r['block']==block or block=='all']
        done=[r for r in items if r['status']=='done']
        check[block]=dict(status=dict(Counter(r['status'] for r in items)),
            same_seat_winner=sum(x['learned_points']==x['manual_points'] for x in items),
            rejected_on_divergence=sum(r['threshold_rejection'] for r in items),
            new_better=sum(r['learned_fork']>r['manual_fork'] for r in done),
            new_worse=sum(r['learned_fork']<r['manual_fork'] for r in done),
            equal=sum(r['learned_fork']==r['manual_fork'] for r in done),
            points={x:sum(r[x+'_fork']*4 for r in done) for x in ('learned','manual')})
    out=dict(scores=stats,turns=dict(flow),divergence=check,workers_seconds=sum(r['sec'] for r in games))
    write(ROOT/'results.json',out)
    for k,v in stats.items():print(k,v['learned_wdl'],v['seed_wdl'],v['p_two_sided'])
    print(dict(flow),check['all'])
    return out
if __name__=='__main__':results()
