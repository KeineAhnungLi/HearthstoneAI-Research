"""Derive own void contents from a known deck and prefix-only identity evidence.

The multiset can be exact while its assignment to hidden entities/order is not.
Assignments below belong to simulation only, never recorded policy observations.
"""
from collections import Counter
import random


def infer_own_void(cp, artifact, deck, owner, cutoff, seed=1119):
    rows={e['entity']:e for e in cp['entities']}
    first={};changed=set()
    for event in artifact['events']:
        if event['index']>cutoff:break
        eid=event.get('entity');cid=event.get('cardId')
        if eid and cid:
            first.setdefault(eid,cid)
            if event['op']=='change_entity':changed.add(eid)
    initial=[e for e in rows.values() if e.get('initialDeckOwner')==owner]
    original=Counter()
    for c in deck:original[c['cardId']]+=c['count']
    evidence=[]
    for ledger in rows.values():
        if ledger.get('cardId')!='JAIL_719e2' or ledger['tags'].get('49')!=1:continue
        entry={'ledger':ledger['entity'],'owner':ledger['tags'].get('50'),
               'multisetKnown':False,'entityAssignmentKnown':False,'orderKnown':False}
        evidence.append(entry)
        if entry['owner']!=owner:
            entry['limitations']=['opponent_deck_unknown'];continue
        ids=ledger.get('retainedEntities')
        if ids is None or any(i not in rows for i in ids):
            entry['limitations']=['void_membership_missing'];continue
        members=[rows[i] for i in ids];member_ids=set(ids);reasons=[]
        if len(initial)!=sum(original.values()):reasons.append('incomplete_initial_entity_roster')
        if cp.get('historySinceResetOnly'):reasons.append('history_reset')
        if changed.intersection(e['entity'] for e in initial):reasons.append('initial_card_transformation')
        remaining=original.copy();known=Counter();unknown=[]
        for e in initial:
            eid=e['entity'];cid=first.get(eid)
            if eid not in member_ids:
                if cid:remaining[cid]-=1
                else:reasons.append('unidentified_card_outside_void')
        for e in members:
            cid=e.get('cardId') or first.get(e['entity'])
            if cid:
                known[cid]+=1
                if e.get('initialDeckOwner')==owner:remaining[first.get(e['entity'],cid)]-=1
            elif e.get('initialDeckOwner')==owner:unknown.append(e)
            else:reasons.append('unidentified_generated_void_card')
        if any(n<0 for n in remaining.values()) or sum(remaining.values())!=len(unknown):
            reasons.append('remaining_multiset_mismatch')
        if reasons:
            entry['limitations']=sorted(set(reasons));continue
        entry['multisetKnown']=True;entry['cards']=dict(known+remaining)
        entry['basis']='known_starting_deck_minus_prefix_observed_cards_outside_void'
        # Knowing counts cannot identify which buffed hidden entity is which card.
        unknown_ids={e['entity'] for e in unknown}
        if any(e['tags'].get('202')==6 and e['tags'].get('40') in unknown_ids
               and e['tags'].get('49') not in (4,5) for e in rows.values()):
            entry['limitations']=['void_enchantment_assignment_unresolved'];continue
        pool=sorted(cid for cid,n in remaining.items() for _ in range(n))
        rng=random.Random((seed<<32)+ledger['entity']);rng.shuffle(pool)
        for e,cid in zip(unknown,pool):
            e['hidden']=True;e['imputedCardId']=cid
            e['tags']={k:v for k,v in e['tags'].items() if k in ('49','50','53')}
            e['definitionTags']={}
        for e in members:
            if not e.get('cardId') and e['entity'] in first:
                e['hidden']=True;e['imputedCardId']=first[e['entity']]
        entry['entityAssignmentKnown']=len(+remaining)<=1
        entry['simulationAssignment']='seeded_uniform_permutation_of_known_multiset'
        entry['seed']=seed;entry['limitations']=[]
    cp['voidEvidence']=evidence
    return cp
