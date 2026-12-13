"""Counter-lethal on DH turn 11. Exact integration over 110 equiprobable ordered
physical pairs and surviving missile targets for the supported lines. No future actions."""
from q04_rollouts import *
from q04_pressure import prob
from math import comb,sqrt
from statistics import mean,stdev
from fractions import Fraction
from functools import lru_cache
COS='JAIL_892'
BUG='TLC_902'
void=read(dd/'void_pool.json')
pf=forced()
mass=Counter()
for x in void['ordered_pairs']:
    l,r=x['cards']
    kind='bugs' if BUG in (l,r) else 'right' if r==COS else 'left' if l==COS else 'none'
    mass[kind]+=x['weight']
assert mass=={'none':56,'left':16,'right':18,'bugs':20}
@lru_cache(None)
def shots(need,field):
    if need<=0:return 1.
    if need>6:return 0.
    return float(prob(need,field,6))
def alive_flags(e):
    return [(x,f) for x,f in zip(e['board'],e['flags']) if x[2] and x[2]>0 and not f.get('dormant')]
def view(e):
    dh,dk=e['dh'],e['dk']
    friends=alive_flags(dh)
    hit=sorted([x[1] for x,f in friends if not f.get('exhausted') and not f.get('frozen')],reverse=True)
    enemy=tuple((x[0],x[1],x[2],x[3],bool(f.get('shield')),bool(f.get('lifesteal')),bool(f.get('reborn'))) for x,f in alive_flags(dk))
    hp=dk['hp']+dk['armor']
    n=len(hit)
    if dh['mana']!=10 or dh['handCount']!=5 or dh['deck']!=0 or dh['frozen'] or dk['secrets']:
        return 'unknown',hp,n,None
    if dk['weapon'] and dk['weapon'][0] in {'CORE_BT_781','BE_000'}:
        return 'defense',hp,n,None
    return 'normal',hp,n,(hp,tuple(hit),len(friends),dh['hp']+dh['armor'],enemy)
def hurt(field,k,dmg):
    out=list(field)
    c,a,h,t,sh,ls,re=out.pop(k)
    if not sh:h-=dmg
    if h>0:out.append((c,a,h,t,False,ls,re))
    elif re:out.append((c,a,1,t,False,ls,False))
    return tuple(sorted(out))
def sweep(field):
    result=[]
    for m in field:result.extend(hurt((m,),0,2))
    return tuple(sorted(result))
@lru_cache(None)
def rush(field,moves):
    # Optional 2/1 rush hits. Never trade into Lifesteal or special taunt deathrattles.
    if moves==0:return (field,)
    result={field}
    taunts=any(x[3] for x in field)
    for i,(cid,a,h,t,sh,ls,re) in enumerate(field):
        if (taunts and not t) or ls or cid in ('BE_900','BE_861','BE_784'):continue
        result.update(rush(hurt(field,i,2),moves-1))
    return tuple(result)
def targets(field):
    return tuple(sorted(100 if c=='BE_784' else h+int(sh) for c,a,h,t,sh,ls,re in field))
@lru_cache(None)
def estimate(hp,hit,nbody,ownhp,field,kind):
    # Each option is a concrete mana schedule, damage to the enemy hero,
    # hero attack, optional rush hits, and prior sweep. Attacks can go before sweep.
    options=[(0,2,0,False),(0,2,0,True)]
    if kind=='bugs':options += [(4,2,2,False)]
    if kind in ('left','right'):
        options += [(2,2,0,False),(2,2,0,True)]
        if kind=='right':options += [(4,2,0,True),(4,2,0,False)] # clear right via sweep or dormant mode
        else:options += [(4,1,0,False)] # equip Lash, empty-deck Xavius then left-edge Cosmic
    best=0.
    for direct,hero,tokens,aoe in options:
        if hp<=direct:return 1.
        if hp>direct+hero+sum(hit)+6:continue
        # Unobstructed Domain may be used before playing the rush generators / sweep.
        if not any(x[3] for x in field) and nbody==len(hit):
            if hp<=direct+hero+sum(hit)+2*min(2,len(hit)):return 1.
        if hp>direct+hero+sum(hit)+6:continue
        if not any(x[3] for x in field):
            # Attack all friendly bodies before the optional sweep.
            need=hp-direct-hero-sum(hit)
            if need<=0:return 1.
            base=sweep(field) if aoe else field
            for after in rush(base,tokens):
                best=max(best,shots(need,targets(after)))
        else:
            # Limited taunt handling: trade rush bodies or attack with hero to proc Lash.
            # Do not count arbitrary taunt sacrifices or targets with complicated deathrattles.
            if aoe and any(m[0] in ('BE_900','BE_861') for m in field):continue
            left=tuple(x for x in hit) if not aoe else ()
            for after in rush(sweep(field) if aoe else field,tokens):
                if not any(x[3] for x in after):
                    best=max(best,shots(hp-direct-hero-sum(left),targets(after)))
                for j,(cid,a,h,t,sh,ls,re) in enumerate(after):
                    if not t or a>=ownhp or ls or cid in ('BE_900','BE_861'):continue
                    rest=hurt(after,j,hero)
                    n=0 if any(x[3] for x in rest) else sum(left)
                    best=max(best,shots(hp-direct-n,targets(rest)))
    return best
def result(e):
    flag,hp,n,packed=view(e)
    rates={k:estimate(*packed,k) if packed is not None else 0. for k in mass}
    p=sum(mass[k]*v for k,v in rates.items())/110
    return dict(classification=flag,hp=hp,n=n,chances=rates,p=p,known=rates['none'])
def summarize(rows):
    def fmt(arr):
        if not arr:return None
        ps=[x['p'] for x in arr]
        return dict(n=len(arr),p=mean(ps),known=mean(x['known'] for x in arr),
                    se=stdev(ps)/sqrt(len(ps)) if len(ps)>1 else None,
                    excluded=sum(x['classification']!='normal' for x in arr),
                    guaranteed=sum(x['known']==1 for x in arr),positive=sum(x['p']>0 for x in arr))
    return dict(all=fmt(rows),by_board={str(n):fmt([x for x in rows if x['n']==n]) for n in range(4)},
                by_hp={str(h):fmt([x for x in rows if x['hp']==h]) for h in [8,12]},
                clear12=fmt([x for x in rows if x['hp']==12 and x['n']==0]))
def run(case):
    scenario=pool['scenarios'][case]
    cards=scenario['unseen']
    n=len(cards);k=scenario['original_after_draw']
    miss=Fraction(comb(n-sum(cid in pf for cid in cards),k),comb(n,k))
    for g in [blood]+([] if case==5 else [pool['weapons']]):
        miss*=Fraction(len(set(g)-pf),len(g))
    raw=[];safe=[];counts=Counter();witness=Counter()
    for f in sorted(dd.glob(f'replies_{case}_*.jsonl')):
        for r in map(json.loads,f.read_text('utf8').splitlines()):
            i=r['i'];cs=draw(i,case);prior=cs[:4]+cs[-1:]
            if r['status']!='fault':assert prior==r['synthetic_prior']
            equal=bool(pf.intersection(prior))
            if r.get('conditional'):assert not equal
            else:counts['raw_'+r['status']]+=1
            if not equal:counts['after_'+r['status']]+=1
            elif not r.get('conditional') and r['status']=='survived':counts['missed']+=1
            if r['status']!='survived':continue
            a=dict(i=i,**result(r['end']))
            if not r.get('conditional'):raw.append(a)
            if not equal:safe.append(a)
    save(dd/f'counter_{case}_detail.json',dict(raw=raw,guard=safe))
    return dict(case=case,counts=dict(counts),prior_no_simple_lethal=float(miss),raw=summarize(raw),guard=summarize(safe))
if __name__=='__main__':
    example=read(dd/'pressure.json')['branches']
    examples=[]
    for row in example:
        s=row['start']
        for who in ('dk','dh'):
            s[who].update(frozen=False,flags=[{} for _ in s[who]['board']],secrets=0)
        examples.append(result(s))
    assert examples[0]['p']==1 and abs(examples[1]['p']-(54+56*7/64)/110)<1e-9
    res=[run(c) for c in (0,5)]
    print('witness',examples)
    for r in res:
        print(r['case'],r['counts'],r['prior_no_simple_lethal'])
        print(r['raw']['all']);print(r['guard']['all']);print('board',[(k,v and (v['n'],round(v['p'],4))) for k,v in r['guard']['by_board'].items()]);print('clear12',r['guard']['clear12'])
    save(dd/'counter_summary.json',dict(mass=mass,examples=examples,experiments=res))
