"""Q04/A step 98. Infer the unseen void multiset from own public evidence only.

The native prefix is used only to reconstruct our own views and match the
frozen root. Nothing from step 98 onwards, hidden zones or entity order is
fed to the inventory or probability calculation.
"""
import json
from collections import Counter
from itertools import combinations, permutations
from math import comb
from pathlib import Path
from turn_diagnostic import quiet_bridge, check, load_pilot, OUT, RUN
from human_probe import take_row
from tempo_search import public, digest, cn

STOP = 98
GENERATED = Counter({'GAME_005': 1, 'TLC_630t': 2, 'CORE_BT_491': 1})
SOURCE = {'GAME_005':'coin', 'TLC_630t':'TLC_902', 'CORE_BT_491':'CORE_YOP_001'}


def views(b, models):
    from play_burn_mage import deck_spec
    specs = [deck_spec(models[name])[0] for name in ('blood', 'dh')]
    raw = b.send(dict(command='new', seed=12121002, decks=specs))
    owner = raw['players'][1]['entity']
    evidence, plays = {}, []
    with (RUN/'Q04/A.jsonl').open(encoding='utf-8') as stream:
        for i in range(STOP+1):
            if raw['current'] == owner:
                inp = public(b, raw)
                ctx = inp['context']
                player = next(x for x in ctx['players'] if x['side']=='self')
                cards = {x['ref']:x for x in ctx['entities'] if x['owner']=='self' and x['zone']=='hand'}
                hand = [cards[x]['id'] for x in player['hand']]
                check(len(hand)==player['handCount'], 'incomplete own hand')
                evidence[i] = dict(turn=ctx['turn'], deck=player['deck'], hand=hand,
                                   costs=[cards[x]['cost'] for x in player['hand']])
            if i == STOP:
                break
            row = json.loads(next(stream))
            check(row['step']==i and row['seed']==12121002, 'prefix')
            action = row['engine_action']
            if raw['current']==owner and action['kind']=='play':
                cid=action['card']
                check(cid in evidence[i]['hand'], 'own play not in own hand')
                plays.append(dict(step=i, id=cid, source=SOURCE.get(cid,'deck')))
            raw = take_row(b,raw,row)
    frozen = json.loads((OUT/'Q04_A_step98_visible.json').read_text('utf-8'))
    check(STOP in evidence and digest(inp)==frozen['root_key'], 'frozen root mismatch')
    return Counter(specs[1]['cards']), evidence, plays, digest(inp)


def inventory(deck, v, plays):
    check(sum(deck.values())==30 and not set(deck).intersection(GENERATED), 'initial list')
    check(v[0]['hand'].count('GAME_005')==1, 'coin')
    check(v[8]['hand'][-2:]==['TLC_630t']*2 and v[49]['hand'][-1]=='CORE_BT_491', 'generated')
    check(Counter(x['id'] for x in plays if x['source']!='deck')==GENERATED,'generation ledger')
    check(v[57]['deck']==18 and v[58]['deck']==1 and v[62]['deck']==0, 'void size')
    check(v[62]['hand'][-1]=='BE_204', 'last normal draw')
    void_before = deck.copy()
    void_before.subtract(x['id'] for x in plays if x['step']<=61 and x['source']=='deck')
    void_before.subtract(v[62]['hand'])
    check(sum(void_before.values())==17 and min(void_before.values())>=0,'initial void')
    returned = []
    for before,after in [(62,68),(72,81),(89,98)]:
        a,z=v[before],v[after]
        check(z['hand'][:len(a['hand'])]==a['hand'] and z['deck']==0,'turn-start carry')
        added=z['hand'][len(a['hand']):]
        check(len(added)==2+a['deck'] and len(z['hand'])<10, 'possible burn')
        if a['deck']:
            check(v[88]['hand'][0]=='EDR_856' and v[88]['hand'][1:]==v[89]['hand']
                  and added[2:]==['EDR_856'] and z['costs'][-1]==3,'refill vs return')
        returned.append(dict(turn=z['turn'],from_void=added[:2],normal_draw=added[2:]))
    pool=void_before.copy()
    for r in returned:
        pool.subtract(r['from_void'])
    direct=deck.copy()
    direct.subtract(x['id'] for x in plays if x['source']=='deck')
    direct.subtract(v[STOP]['hand'])
    check(direct==pool and min(pool.values())>=0 and sum(pool.values())==11 and v[STOP]['deck']==0,
          'independent inventories disagree')
    return +pool, +void_before, returned


def pairs(pool,ordered):
    copies=sorted(pool.elements())
    weights=Counter((permutations if ordered else combinations)(copies,2))
    den=comb(len(copies),2)*(2 if ordered else 1)
    check(sum(weights.values())==den,'pair mass')
    return [dict(cards=list(key),weight=n,den=den) for key,n in sorted(weights.items())]


def after_a(v):
    hand=list(zip(v[STOP]['hand'],v[STOP]['costs']))
    for cid in ('EDR_820','BE_014','CORE_SCH_713','BE_566'):
        hand.pop(next(i for i,(c,_) in enumerate(hand) if c==cid))
    # Wriggler clears old hand enchantments, then gives a fresh one-cost reduction.
    reduced={'EDR_820':2,'EDR_856':3,'BE_771':4}
    check({c for c,_ in hand}==set(reduced),'A hand')
    return {cid:dict(before_void=[[c,k] for c,k in hand if c!=cid],
                     after_void=[[cid,reduced[cid]]]) for cid,_ in hand}


def main():
    models,_,backend=load_pilot()
    with quiet_bridge(backend.DOTNET) as b:
        deck,v,plays,key=views(b,models)
    pool,initial,returned=inventory(deck,v,plays)
    unordered=pairs(pool,False)
    ordered=pairs(pool,True)
    groups=Counter()
    for pair in unordered:
        a,b=pair['cards'].count('JAIL_892'),pair['cards'].count('TLC_902')
        groups[f'cosmic_{a}_infestation_{b}']+=pair['weight']
    result=dict(case='Q04',arm='A',step=STOP,root_key=key,consumed_prefix_steps=STOP,
        assumption=('Exchangeable unseen physical copies without replacement, conditional on no '
                    'intervening change to the hand or the void. This is not a native RNG law. '
                    'Unannotated r302 uses a fixed order, which was not inspected.'),
        deck_counts=deck, own_plays=plays, own_hand=v[STOP], own_deck_before_irida=v[57]['deck'],
        original_void_counts=initial, observed_returns=returned,
        pool_counts=pool, names={cid:cn(cid) for cid in sorted(set(deck)|set(GENERATED))},
        n_void=sum(pool.values()), ordered_pairs=ordered, unordered_pairs=unordered,
        unordered_signature_mass=dict(sorted(groups.items())),
        a_hand_layout=after_a(v),
        layout_rule='before_void + ordered cards + after_void. Assumes one ordinary draw, no disruption.',
        notes=['FIR_902 deals damage next turn after being played, not on return.',
               'JAIL_892 deals 2, repeated once only if played from the edge.',
               'TLC_902 costs 2 then generates two one-cost targeted spells for 2 damage each.',
               'No probability of winning or survival is inferred from the pair counts.'])
    folder=OUT/'Q04_response'
    folder.mkdir(exist_ok=True)
    path=folder/'void_pool.json'
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(path, key, pool, groups, len(ordered), len(unordered),result['a_hand_layout'])


if __name__=='__main__':
    main()
