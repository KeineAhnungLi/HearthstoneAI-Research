"""Summaries from logs only. Preserve both rounds and the exploratory fork separately."""
from pathlib import Path
from collections import Counter
import json,statistics,csv
from pilot_entry import HERE
from run_pilot import read,write
D=HERE/'diagnostics/hybrid_v2'
names={'base':'PPO B','proof':'仅确杀','hybrid':'全面搜索','selective':'节制版','coin':'跳币飞龙','sigil':'留币咒符'}
def logs(f):
    return list(map(json.loads,f.read_text('utf8').splitlines()))
def short(s):
    return s.strip().replace(' → 对方英雄','→脸').replace('己方场上','我方').replace('对方场上','对面').replace('打出 手牌','手').replace('（从左第1位）','').replace('mulligan','换牌').replace('|','／')
def paired(sub):
    d=D/sub;pr=read(d/'protocol.json');arms=pr['arms']
    rows=[];rootprefix=[];summ={}
    for seed in pr['seeds']:
        for seat in pr['seats']:
            trajectories={}
            for arm in arms:
                f=d/f'{seed}_{seat}_{arm}.json'
                a=read(f);trace=logs(f.with_suffix('.jsonl'))
                assert len(trace)==a['n'] and a['result'] in ('WON','LOST','TIED')
                trajectories[arm]=trace;rows.append(a)
            for arm in arms[1:]:
                for left,right in zip(trajectories['base'],trajectories[arm]):
                    assert left['key']==right['key']
                    if left['action_key']!=right['action_key']:
                        assert right['role']=='dh'
                        rootprefix.append(dict(seed=seed,seat=seat,arm=arm,step=right['step'],
                                model=left['selected'],action=right['selected']))
                        break
    for arm in arms:
        items=[r for r in rows if r['arm']==arm]
        trace=[t for f in d.glob('12*_'+arm+'.jsonl') for t in logs(f) if t['role']=='dh']
        ms=sorted(x['ms'] for x in trace)
        summ[arm]=dict(w=sum(x['result']=='WON' for x in items),n=len(items),steps=len(trace),
            changed=sum(r['different'] for r in trace),sec=round(statistics.mean(r['sec'] for r in items),2),
            p95=round(ms[int(.95*len(ms))],2),worst=max(ms),abstentions=sum(x['detail']['reason']=='preserve_policy' for x in trace),
            nodes_cap_fallbacks=sum(x['counts'].get('exhausted',0) for x in items))
    write(d/'summary.json',dict(arms=summ,divergence=rootprefix))
    with (d/'配对.csv').open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f);out.writerow(['种子','座位','版本','瞎子结果','结束时总回合','实耗秒','瞎子改选次数'])
        for a in rows:out.writerow([a['seed'],a['seat'],names[a['arm']],a['result'],a['turn'],a['sec'],a['counts'].get('dh.changed',0)])
    print(sub,summ)
def review(sub,seed,seat,arms):
    d=D/sub;book=['# 寻罪克瞎对血 DK　'+str(seed)+'　座位 '+str(seat),'',
        '每一行是一次交还回合。下表按当局次序展示双方实际动作。粗体是相对当时策略网络首选发生的变动，带星号的动作由当回合确杀搜索接管。每条路线独立决策，后续抽牌、随机效果和对手应对会随行动而变化。','']
    traces={arm:logs(d/f'{seed}_{seat}_{arm}.jsonl') for arm in arms}
    book+=['| 回合 | '+' | '.join('['+names[k]+' · '+('胜' if read(d/f'{seed}_{seat}_{k}.json')['result']=='WON' else '负')+f'](./{seed}_{seat}_{k}.jsonl)' for k in arms)+' |','|---|'+'---|'*len(arms)]
    for number in range(1,max(t[-1]['turn'] for t in traces.values())+1):
        row=[];side=''
        for arm,trace in traces.items():
            cols=[]
            for x in trace:
                if x['turn']!=number or 'mulligan' in x['model']:continue
                side='瞎子' if x['role']=='dh' else '血 DK'
                if x['selected']=='结束回合' and cols:continue
                lab=short(x['selected'])
                if x['detail']['reason'].startswith('proof'):lab='★'+lab
                cols.append('**'+lab+'**' if x['different'] else lab)
            row.append(' → '.join(cols) or '—')
        book.append('| '+str(number)+' '+side+' | '+' | '.join(row)+' |')
    for arm in arms[1:]:
        book+=['','## '+names[arm]+'的改选记录','', '| 总回合 | 原模型 | 最终选择 | 来源 |','|---|---|---|---|']
        for x in traces[arm]:
            if x['role']!='dh' or not x['different']:continue
            label={'plan_next':'续接路线','proof_next':'确杀续步','proof':'确杀','tempo':'节奏','closing':'残局','visible_frog':'蛙生牌面','visible_key_card':'核心牌'}.get(x['detail']['reason'],'其他')
            book.append('| '+str(x['turn'])+' | '+short(x['model'])+' | '+short(x['selected'])+' | '+label+' |')
    (d/f'复盘_{seed}_{seat}.md').write_text('\n'.join(book),encoding='utf8')
def coin():
    d=D/'coin_fork';pr=read(d/'protocol.json')
    rows=[]
    for n in pr['futures']:
        a,b=[read(d/f'{n}_1_{key}.json') for key in ('coin','sigil')]
        rows.append([n,a['result'],b['result'],a['turn'],b['turn']])
    print('coin',Counter((x[1],x[2]) for x in rows))
    with (d/'续打.csv').open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f);out.writerow(['未来种子','跳币飞龙','保币咒符','前者结束总回合','后者结束总回合']);out.writerows(rows)
if __name__=='__main__':
    paired('pair1');paired('pair2')
    review('pair1',12128104,1,['base','hybrid'])
    review('pair2',12128206,1,['base','hybrid','selective'])
    coin()
