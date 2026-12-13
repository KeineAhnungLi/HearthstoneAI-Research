"""BC plus public-state tactics. One Decision per Mage, one step per observation."""
from collections import Counter
from itertools import combinations
from tactics.instant import instant
from tactics.horizon import forecast, RULESET

BLAST = {'CATA_485':2,'CATA_489':4,'CATA_489t':4,'CORE_CS2_024':3,'CS2_024':3,
         'CORE_BAR_541':2,'FIR_910':3,'TIME_855':3,'CS2_029':6,'CORE_CS2_029':6}
REMOVAL = {'CORE_SW_108':2,'SW_108':2,'SW_108t':2,'END_025':3}
FROST = {'CORE_CS2_024','CS2_024','CORE_UNG_205','CORE_CS2_028'}
VALUE = {'CATA_458':8,'BE_251':8,'CORE_DRG_107':6,'FIR_929':6,'TLC_226':7,'BE_270':8,
         'CATA_452':7,'FIR_911':5,'BE_EVENT_101':6,'JAIL_122':6,'JAIL_312':4,'BE_257':3}
POWER = {'END_022','CATA_EVENT_401','CORE_EX1_012'}
BURST = set(BLAST)|{'EX1_277','CORE_EX1_277','CATA_489t2'}
SETUPS = POWER|{'TLC_364','JAIL_312','CATA_458'}
def hp(obj):return (obj.get('health') or 0)+(obj.get('armor')or 0)
def attack(obj):
    if obj.get('dormant') or obj.get('frozen'):return 0
    return (obj.get('atk') or 0)*(4 if obj.get('megaWindfury') else 2 if obj.get('windfury') else 1)
def hand_key(cards):
    cards=Counter(cards)
    if cards['CATA_489t'] and cards['CATA_489t2']:
        n=min(cards['CATA_489t'],cards['CATA_489t2'])
        cards['CATA_489t']-=n;cards['CATA_489t2']-=n;cards['CATA_489']+=n
    cards.pop('GAME_005',None)
    return +cards

class Composition:
    """Stop draw forecasts on unexplained transitions. Never cache opaque actor refs."""
    def __init__(self):
        self.remaining=None;self.started=False;self.hand=None
    def update(self,c,us,hand):
        if c['phase']=='mulligan':return
        current=hand_key(x['id'] for x in hand)
        if not self.started:
            self.started=True
            known=Counter({x['id']:x['count'] for x in c.get('knownDeck',())})
            if c['turn']<=2 and sum(known.values())==30 and not current-known:
                self.remaining=known-current
        elif self.remaining:
            diff=current-self.hand
            n=sum(self.remaining.values())-us['deck']
            if n<0 or n and (sum(diff.values())!=n or self.hand-current or diff-self.remaining):
                self.remaining=None
            elif n:self.remaining-=diff
        if self.remaining and (sum(self.remaining.values())!=us['deck'] or not us['deck']):
            self.remaining=None
        self.hand=current
    def commit(self,action,src):
        if self.hand is None or action['kind']!='play':return
        cid=src['id']
        if cid in ('BE_250','CATA_458','CATA_489t','CATA_489t2','JAIL_122'):self.remaining=None
        if self.hand[cid]:self.hand[cid]-=1

class Decision:
    def __init__(self,mode='full'):
        self.mode=mode;self.deck=Composition()
    def choose(self,obs,proposal):
        v=obs['input'];c=v['context'];actions=v['legal_actions'];mask=v['legal_mask']
        base=int(proposal['action_index']);original=dict(index=base,reason='bc')
        if c['phase']=='mulligan' or c['ruleset']!=RULESET or obs['turn_layer'].get('context_limitations'):return original
        e={x['ref']:x for x in c['entities']}
        players={p['side']:p for p in c['players']};u=players['self'];o=players['opponent']
        hand=[e[k]for k in u['hand']]
        self.deck.update(c,u,hand)
        def action(i):return actions[i]
        def src(i):return e.get(action(i).get('source'),{})
        def dst(i):return action(i).get('target')
        def key(i):return src(i).get('id')
        def kind(i):return actions[i]['kind']
        def cost(i):return max(0,src(i).get('cost') or 0) if kind(i)in ('play','hero_power') else 0
        ids=[i for i,x in enumerate(mask) if x]
        if c['phase']!='action' or c['activeSide']!='self' or len(ids)<2:
            self.deck.commit(actions[base],src(base));return original
        opp=o['hero'];my=u['hero'];enemy=hp(e[opp]);ours=hp(e[my])
        mana=u['mana'];mm=u['maxMana'];risk=o.get('secretCount',0)
        board=[e[k]for k in o['field'] if e[k].get('type')=='MINION' and not e[k].get('dormant')]
        friends=[e[k]for k in u['field']if e[k].get('type')=='MINION' and not e[k].get('dormant')]
        sp=sum(x.get('spellpower')or 0 for x in [e[my],*friends])
        def spell(i):return sp+(src(i).get('spellpower')or 0)
        def damage(i):
            if kind(i)=='attack':return src(i).get('atk')or 0
            if kind(i)=='hero_power' and key(i) in ('CS2_034','HERO_08bp','CS2_034_H2'):return 1
            if kind(i)=='play' and (key(i)in BLAST or key(i)in REMOVAL):
                return (BLAST.get(key(i))or REMOVAL.get(key(i)))+spell(i)
            return 0
        face=[i for i in ids if dst(i)==opp and damage(i)>0]
        attacks=[i for i in face if kind(i)=='attack']
        power=next((i for i in face if kind(i)=='hero_power'),None)
        weapon=e.get(o.get('weapon'),{})
        power_id=e.get(o.get('power'),{}).get('id')
        dh=power_id in ('HERO_10bp','HERO_10bp2','HERO_10bp_H1')or e[opp].get('id','').startswith('HERO_10')
        extra=0 if e[opp].get('frozen') else (weapon.get('atk')or 0)+int(dh)
        physical=sum(attack(x)for x in board)+extra
        drain=sum(attack(x)for x in board if x.get('lifesteal'))
        blocks=sum(min(hp(x),4)for x in friends if x.get('taunt'))
        gap=ours-physical
        acute=gap<=4 or (dh and gap<=6 and mm>=4)
        pressure=acute or physical>=max(6 if dh else 8, (ours+2*min(blocks,4)+2)//3) or (dh and physical>=5 and mm<=4)
        info=dict(life=ours,enemy=enemy,incoming=physical,drain=drain,blocks=blocks,pressure=pressure,acute=acute)
        probabilities={int(x['action_index']):x['probability']for x in proposal['ranking']}
        def weight(i):return probabilities.get(i,0)
        def pick(i,reason,**details):
            assert i in ids
            self.deck.commit(actions[i],src(i))
            return dict(index=i,reason=reason,public=info,**details)
        # No persistent script, no engine stepping. Expose the reason even for agreement.
        if not risk and not e[opp].get('immune'):
            direct=[i for i in face if damage(i)>=enemy and not (kind(i)=='attack' and src(i).get('lifesteal'))]
            if direct:return pick(base if base in direct else max(direct,key=weight),'visible_finish')
        available=sum(src(i).get('atk')or 0 for i in attacks)
        cards={x['id']for x in hand}
        if enemy<=available+2+min(30,4*mana+2*sp) and not risk and (face or cards&(BURST|SETUPS)):
            result=instant(obs,budget=128)
            if result:
                return pick(result['index'],result['reason'],proof={k:result[k] for k in ('nodes','line','damage')})
        # A short projection is allowed to change actions only when alternatives
        # fit the supported model. Deck forecasts have no access to actual order.
        ref=dst(base);own_target=ref in u['field']
        boost=own_target and e[ref]['id']=='END_022' and not e[ref].get('damage') and 0<damage(base)<hp(e[ref])
        if boost:return pick(base,'activate_seer')
        self_kill=own_target and e[ref]['id']=='END_022' and damage(base)>=hp(e[ref]) and not e[ref].get('shield')
        shadow=None;candidate=None
        if (self.mode in ('full','burst') and not risk and mana>=1 and enemy<=min(24,5+mana*4+available)
            and cards&BURST and (enemy<=12 or cards&SETUPS) and len(ids)>2):
            prediction=forecast(obs,budget=340,base_index=base)
            if prediction:
                j=prediction['index'];r=prediction['by_action'][j];z=prediction['base']
                def compact(row):
                    return [row['now']['lethal_probability'],row['next']['lethal_by_next_probability'],
                            row['now']['expected_damage'],row['next']['expected_total_damage']] if row else None
                shadow=dict(index=j,why=prediction['reason'],score=compact(r),base=compact(z),
                            complete=prediction['complete_within_scope'],limits=prediction['limits'])
                rn,rp,rd,rt=compact(r);bn,bp,bd,bt=compact(z) if z else (0,0,0,0)
                if self.deck.remaining and not acute and enemy<=16 and z and r['complete_within_scope'] and j!=base:
                    draws=forecast(obs,budget=680,base_index=base,remaining_deck=self.deck.remaining)
                    if draws and draws['draw']['status']=='uniform_public_composition':
                        shadow['draws']=dict(n=sum(self.deck.remaining.values()),base=compact(draws['base']),
                            score=compact(draws['by_action'].get(j)),complete=draws['complete_within_scope'])
                if (j!=base and r['complete_within_scope'] and (not z or z['complete_within_scope'])
                    and not own_target and not (kind(j)=='end_turn' and attacks)):
                    if rn==1 and bn<1:
                        candidate=(j,'modeled_finish')
                    elif acute and gap<=0 and rn>=0.35 and rn-bn>=0.25:
                        candidate=(j,'race_last_chance')
                    elif (not drain and not pressure and z and rp-bp>=0.3 and rp>=0.7 and
                          (kind(j)!='end_turn' or kind(base)=='play' and key(base) in BURST) and
                          (not shadow.get('draws',{}).get('complete') or not shadow['draws'].get('score')
                          or not shadow['draws'].get('base') or shadow['draws']['score'][1]>=shadow['draws']['base'][1])):
                        candidate=(j,'two_turn_setup')
                    elif not pressure and not drain and z and rt-bt>=3 and rd>=bd and kind(j)!='end_turn':
                        candidate=(j,'two_turn_damage')
        if candidate and candidate[1]=='modeled_finish':return pick(*candidate,forecast=shadow)
        if self.mode=='burst':
            return pick(*(candidate or (base,'bc')),forecast=shadow)
        # A fountain used at full mana wastes refresh. Spend first if possible.
        fountain=next((i for i in ids if kind(i)=='activate' and key(i)=='BE_251'),None)
        if fountain is not None and u['deck']>0 and len(hand)<10 and (mm-mana>=2 or kind(base)=='end_turn'):
            if kind(base)=='end_turn' or (key(base) not in ('CATA_458','BE_EVENT_101') and len(hand)<8 and not acute):
                return pick(fountain,'refresh_draw')
        if (pressure or drain) and self.mode!='tempo':
            # Bounded target combinations. Count each physical hand/board source once;
            # unobserved RNG, deathrattles and attacks through taunt are not credited.
            options=[]
            for target in board:
                atk=attack(target);leech=target.get('lifesteal')
                if atk<=0 or not (pressure or leech):continue
                t=target['ref']; value=atk*(1.9 if leech else 1)+int(target.get('taunt'))
                frozen=[];hits=[]
                for i in ids:
                    k=key(i);a=kind(i);n=damage(i)
                    if a=='play' and k=='CORE_CS2_028':
                        frozen.append(i);continue
                    if dst(i)!=t:continue
                    if k in FROST and a=='play':frozen.append(i)
                    if n<=0:continue
                    if a=='attack' and (leech or (src(i).get('zone')=='hero' and atk>=ours)):continue
                    if k=='CATA_489':n+=2+spell(i)
                    if k=='CATA_485' and len(board)==1:n+=1+spell(i)
                    if k=='FIR_910' and any(x['id'] in {'FIR_910','CORE_SW_108','END_025','SW_108t'} and x['ref']!=action(i)['source'] for x in hand):
                        n+=3+spell(i)
                    loss=(0.4 if hp(src(i))>target.get('atk',0) else 1.6) if a=='attack' else (0.2 if k in REMOVAL else 0.55 if a=='hero_power' else 2.3)
                    if k=='END_025':loss-=min(2.5,(30-ours)*.4)
                    if a=='attack' and target.get('poisonous'):loss+=2
                    hits.append((i,n,cost(i),loss))
                for group_size in (1,2,3):
                    for hits_group in combinations(hits,group_size):
                        if len({action(x[0])['source']for x in hits_group})!=group_size:continue
                        spent=sum(x[2]for x in hits_group)
                        if spent>mana:continue
                        seq=sorted(hits_group,key=lambda x:(x[1] if target.get('shield') else x[3],-weight(x[0])))
                        amount=sum(x[1] for x in seq[int(bool(target.get('shield'))):])
                        extra_flame=any(key(x[0])=='CORE_SW_108' for x in seq) and spent<mana
                        if amount<hp(target):
                            if not extra_flame or amount+2+sp<hp(target):continue
                            spent+=1
                        price=sum(x[3] for x in seq)+spent*.28
                        score=value*(1.45 if acute else 1)-price-int(bool(target.get('reborn')))*atk*.66
                        if not acute and not leech and atk<=2 and any(key(x[0])in BLAST for x in seq):continue
                        options.append((score,seq[0][0],'deny_drain' if leech else 'reduce_pressure',t))
                for i in frozen:
                    k=key(i)
                    score=value*(1.1 if acute else .84)-(0.8 if k=='CORE_UNG_205' else 2.0)
                    if k=='CORE_CS2_028':score=(physical-extra)*1.2-2
                    options.append((score,i,'freeze_threat',t))
            if options:
                rate,i,why,t=max(options,key=lambda z:(z[0],weight(z[1]),-z[1]))
                if rate>=0.6 or acute and rate>0:
                    return pick(i,why,score=round(rate,2),threat=e[t]['id'])
            if acute:
                body=[i for i in ids if kind(i)=='play' and key(i)in ('TIME_006','BE_270','CORE_CS2_028') and physical>extra]
                if body and not candidate:return pick(max(body,key=lambda i:(key(i)!='BE_270',weight(i))),'buy_time')
        if candidate:return pick(*candidate,forecast=shadow)
        # No retargeting beneficial friendly pings. No spending spells solely to fill mana.
        if self_kill and key(base) not in ('CATA_489','TIME_855'):
            alt=[i for i in ids if action(i).get('source')==action(base).get('source') and
                 dst(i) in o['field'] and attack(e[dst(i)])>0 and hp(e[dst(i)])<=damage(i)]
            if alt:return pick(max(alt,key=lambda i:attack(e[dst(i)])),'save_seer')
            same=[i for i in face if action(i)['source']==action(base)['source']]
            if same and not risk:return pick(same[0],'save_seer')
            if key(base) in REMOVAL and not (acute or 'CATA_452' in cards):
                keep=[i for i in ids if dst(i) not in u['field'] and kind(i)!='prepare']
                if keep:return pick(max(keep,key=weight),'save_seer')
        if not risk and not pressure and not drain and ref in o['field'] and not e[ref].get('taunt'):
            same=[i for i in face if action(i)['source']==action(base)['source']]
            victim=e[ref]
            if same and ((kind(base)=='attack' and hp(src(base))<=victim.get('atk',0) and damage(base)<hp(victim))
                or damage(base)<hp(victim) and key(base)not in FROST|{'CATA_485','CATA_489','FIR_910','TIME_855'}
                and victim.get('atk',0)<=1):
                return pick(same[0],'early_face')
        if (kind(base)=='end_turn' or kind(base)=='hero_power' and not own_target and not pressure
            or kind(base)=='play' and key(base) in POWER and mm<=3 and mana==cost(base)):
            if attacks and kind(base)=='end_turn' and not risk:
                return pick(max(attacks,key=lambda i:damage(i)),'free_attack')
            value=[]
            for i in ids:
                k=key(i)
                if kind(i)!='play' or k not in VALUE:continue
                if k in ('BE_270','BE_EVENT_101','FIR_911') and (len(hand)>8 or u['deck']<2):continue
                if k=='JAIL_312' and len(hand)>7:continue
                if k=='FIR_911' and len(hand)>5 and not src(i).get('effects'):continue
                if k=='BE_EVENT_101' and any(key(x) in ('BE_270','CATA_458')for x in ids):continue
                value.append(i)
            if value and not (kind(base)=='hero_power' and ref in o['field'] and hp(e[ref])==1 and attack(e[ref])>=2):
                return pick(max(value,key=lambda i:(VALUE[key(i)],weight(i))),'resource_develop')
            if kind(base)=='end_turn' and mm==1 and dh and physical>=4 and self.mode!='tempo':
                seer=[i for i in ids if kind(i)=='play' and key(i)=='END_022']
                if seer:return pick(max(seer,key=weight),'contest_opener')
            if power is not None and not risk and kind(base)=='end_turn' and not (pressure and any(attack(x)>0 and hp(x)==1 for x in board)):
                return pick(power,'spare_ping')
        return pick(base,'bc',forecast=shadow)
