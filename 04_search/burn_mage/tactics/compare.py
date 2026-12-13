"""Compare complete saved offline games. Pairs match through the first divergence."""
import sys,json,hashlib,statistics,sqlite3,random,os,math
from collections import Counter,defaultdict
from pathlib import Path
from itertools import groupby
from statistics import median
H=Path(__file__).resolve().parent;R=H.parent
def read(p):return json.loads(p.read_bytes())
def write(p,x):
    tmp=p.with_suffix(p.suffix+'.tmp')
    tmp.write_text(json.dumps(x,ensure_ascii=False,indent=1),encoding='utf8')
    os.replace(tmp,p)
def carddb():
    path=R.parent/'repair-1212/v3722r302/hearthstone/data/catalog.sqlite'
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as con:
        return {x['id']:x.get('name') or x['id'] for s, in con.execute('select data from cards')for x in [json.loads(s)]}
opps=dict(dh='寻罪克瞎',druid='克德',shaman='萨满')
reason=dict(visible_finish='直接斩杀',instant_lethal='搜索当回合斩杀',modeled_finish='条件模型当回合斩杀',race_last_chance='濒死抢斩',two_turn_setup='准备下回合爆发',two_turn_damage='两回合伤害',refresh_draw='启动星界之泉',buy_time='紧急站场',early_face='低压抢血',free_attack='补攻击',spare_ping='补火冲',save_seer='避免打死先知',reduce_pressure='处理场攻',deny_drain='处理吸血',freeze_threat='冻结威胁',resource_develop='过牌或铺场',contest_opener='开局抗压',activate_seer='激活先知',cheap_seer='低费激活先知',bc='保留模仿策略',identical='操作一致')
verbs=dict(mulligan='换牌',attack='攻击',play='出牌',prepare='预备',activate='启动',end_turn='结束回合',choose='选择',hero_power='技能')
def label(a,names):
    def name(cid):return names.get(cid,cid or '')
    txt=verbs.get(a['kind'],a['kind'])+' '+name(a.get('source_card'))
    if a.get('target_card'):txt+=' → '+name(a['target_card'])
    if a.get('selected_cards'):txt+=' '+ '、'.join(name(x) for x in a['selected_cards'])
    if a.get('kind')=='mulligan' and not a.get('selected_cards'):txt+='全留'
    if a.get('branch')!=None:txt+=' 选项 '+str(a['branch'])
    return txt.strip()
def summary(rows):
    n=len(rows)
    if not n:return {'n':0}
    def win(s):return sum(x[s]=='WON' for x in rows)
    def flips(k):return sum(x['flip']==k for x in rows)
    groups=defaultdict(int);seats=Counter()
    for x in rows:
        groups[x['seed']]+=int(x['full']=='WON')-int(x['plain']=='WON')
        seats[x['seed']]+=1
    result=dict(n=n,base=win('plain'),new=win('full'),up=flips(1),down=flips(-1),diff=win('full')-win('plain'),pp=round(100*(win('full')-win('plain'))/n,2),same_action=sum(x['step'] is None for x in rows),
                draws=sum(x['plain']=='TIED' or x['full']=='TIED' for x in rows))
    if len(groups)>=10 and set(seats.values())=={2}:
        rng=random.Random(121401)
        vals=list(groups.values())
        samples=sorted(100*sum(rng.choices(vals,k=len(vals)))/n for _ in range(4000))
        result['paired_seed_95_pp']=[round(samples[i],2)for i in [99,3899]]
    return result
def inspect(labeldir='confirmation',policy='full',final=True,control=None):
    folder=H/labeldir
    names=carddb()
    m={r['id']:r for r in read(R/'variants/targets.json')}
    games=[];inc=Counter();why=Counter();forecasts=Counter();act=Counter();duration=[]
    scripts=set();pairing=defaultdict(set);terminal=defaultdict(Counter);views=0
    different=defaultdict(Counter); fail=[];turn_stats=defaultdict(Counter)
    for path in sorted((folder/policy).glob('m[0-9]*.json')):
        plain=control or 'plain'
        p=folder/plain/path.name
        a,b=read(p),read(path);s=b['spec'];scripts.add(tuple(sorted(s['files'].items())))
        for k in ('seed','seat','rule','deck','opponent','mage','deck_hash','base'):assert a['spec'][k]==s[k],(k,path)
        assert a['spec']['mode']==plain and s['mode']==policy
        assert all(s['files'][k]==v for k,v in a['spec']['files'].items())
        assert a['first']==b['first'] and a['opening']==b['opening']
        seat=s['seat'];ally=seat==a['first'];pairing[s['seed']].add(ally)
        start=None
        for i,(x,y)in enumerate(zip(a['trace'],b['trace'])):
            assert x['view']==y['view'] and x['seat']==y['seat'] and x['turn']==y['turn'],(path,i)
            views+=1
            if x['action']!=y['action']:
                assert (y['bc'] or y['action'])==(x['bc'] or x['action']) and y['seat']==seat and x['phase']=='action' and x['state']==y['state']
                start=i;break
        if start is None:assert a['trace'].__len__()==len(b['trace']) and a['result']==b['result']
        r=b['trace'][start] if start is not None else None
        row=dict(file=path.name,deck=s['deck'],name=m[s['deck']]['name'],seed=s['seed'],seat=seat,first=ally,op=s['opponent'],plain=a['result'],full=b['result'],
             flip=int(b['result']=='WON')-int(a['result']=='WON'),step=start+1 if r else None,turn=r['turn'] if r else None,
             reason=r['meta']['reason']if r else 'identical',old=label(a['trace'][start]['action'],names) if r else '',new=label(r['action'],names) if r else '',
             hp=[r['state']['us']['hp'],r['state']['them']['hp']] if r else None,pressure=r['meta']['public']['incoming'] if r else None,
             changes=sum(bool(x['bc']) for x in b['trace']))
        duration.append(b['planner_s'])
        seen=set()
        for t in b['trace']:
            if t['seat']!=seat:continue
            k=t['meta']['reason']
            if t['bc']:
                assert t['phase']=='action' and t['bc']['index']!=t['action']['index']
                inc[k]+=1;different[s['opponent']][k]+=1
            why[k]+=1;act[t['phase']]+=1
            f=t['meta'].get('forecast')
            if f:
                forecasts['calls_recorded']+=1
                if f.get('draws'):forecasts['belief_comparison']+=1
                if f['complete']:forecasts['complete_in_scope']+=1
            if k in ('instant_lethal','visible_finish','modeled_finish'):
                terminal[k]['actions']+=1
                if b['result']=='WON' and t['turn']==b['last']:terminal[k]['won_same_ply']+=1
                if (k,t['turn']) not in seen:
                    seen.add((k,t['turn']))
                    turn_stats[k]['turns']+=1
                    if b['result']=='WON' and t['turn']==b['last']:turn_stats[k]['won']+=1
                    else:fail.append([path.name,t['turn'],k])
        games.append(row)
    assert len(scripts)==1
    if final:
        assert len(games)==384 and all(v=={False,True} for v in pairing.values()) and len(pairing)==192
        assert all(sum(r['deck']==d and r['op']==o for r in games)==4 for d in m for o in opps)
    def agg(field):return {k:summary([r for r in games if r[field]==k]) for k in sorted(set(r[field]for r in games))}
    result=dict(all=summary(games),opponents=agg('op'),decks=agg('deck'),first_divergence=agg('reason'),by_mage_first=agg('first'),identical_views_checked=views,
                decisions=act,interventions=inc,reasons=why,forecast=forecasts,finish=terminal,planner_seconds=dict(total=round(sum(duration),2),per_game_median=round(median(duration),3),p95=sorted(duration)[int(len(duration)*.95)]),
                pairing_seeds=len(pairing),hashes=dict(next(iter(scripts))),by_opp_changes=different,finish_turns=turn_stats,unrealized=fail)
    print(json.dumps({k:v for k,v in result.items() if k not in ('hashes','decks','first_divergence')},ensure_ascii=False))
    if final:
        dest=folder if policy=='full' else folder/policy if plain=='plain' else folder/'headtohead'
        dest.mkdir(exist_ok=True)
        write(dest/'metrics.json',result);write(dest/'pairs.json',games)
    return result,games
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--label',default='confirmation')
    p.add_argument('--mode',default='full')
    p.add_argument('--control',default='plain')
    p.add_argument('--partial',action='store_true')
    a=p.parse_args()
    inspect(a.label,a.mode,not a.partial,a.control)
