"""Normalize HSBox keep-packets into replace actions, without future input leakage."""
import itertools

VERSION = 1


def choice_candidates(control, observation):
    blocked=set(control.get('unchoosable') or [])
    excluded={i:'server_unchoosable' for i in blocked}
    for eid in control['entities']:
        definition=observation.definition(eid)
        if observation.tag(eid,2088) or definition.get('tags',{}).get('COIN_CARD'):
            excluded[eid]='COIN_CARD'
    eligible=[i for i in control['entities'] if i not in excluded]
    if len(eligible)>10:raise ValueError('mulligan_subset_cap')
    lo=control.get('countMin') or 0;hi=min(control.get('countMax') or 0,len(eligible))
    actions=[]
    for n in range(lo,hi+1):
        for kept in itertools.combinations(eligible,n):
            actions.append({'kind':'mulligan','selected':[i for i in eligible if i not in kept],
                            'nativeSelected':list(kept)})
    return eligible,actions,{'mulligan_cleaning_version':VERSION,'eligible_entities':eligible,
        'fixed_entities':[{'entity':i,'reason':excluded[i]} for i in control['entities'] if i in excluded],
        'selection_semantics':'native_kept_to_engine_replace_subset'}


def normalize_chosen(chosen,evidence):
    eligible=set(evidence['eligible_entities']);fixed={e['entity'] for e in evidence['fixed_entities']}
    unknown=set(chosen)-eligible-fixed
    if unknown:raise ValueError('mulligan_answer_entity_not_offered')
    return set(chosen)&eligible


def verify_replacements(events,start,owner,eligible,replaced):
    """Future zone changes only verify the target, never construct policy input."""
    returned=set();completed=None
    for event in events[start+1:]:
        if event['op']=='reset_game':break
        if event['op']=='tag_change':
            if event['entity'] in eligible and event['tag']==49 and event['value']==2:
                returned.add(event['entity'])
            if event['entity']==owner and event['tag']==305 and event['value'] in (3,4):
                completed=event['index'];break
        elif event['op']=='hide_entity' and event.get('entity') in eligible and event.get('zone')==2:
            returned.add(event['entity'])
        elif event['op']=='all_options':break
    return {'zone_returns_verified':completed is not None and returned==set(replaced),
            'returned_entities':sorted(returned),'expected_replace_entities':sorted(replaced),
            'resolution_end_event':completed}
