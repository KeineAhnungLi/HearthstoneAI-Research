"""Explain original play and card-ID replay blockers with native event evidence."""
import argparse
from collections import Counter
from pathlib import Path

from recompile_3702 import LOCAL, RANDOM_RESULT_SOURCES, read, write
from replay_training import Observation


def diagnose(ranking):
    details, counts = {}, {}
    for rid, stop in read(ranking)['replays'].items():
        group = stop['group']
        if group not in ('action_unmatched:play', 'after_difference:id'):
            continue
        stage = counts.setdefault(group, Counter())
        step = stop['evidence']
        action = step['action']
        artifact = read(LOCAL/'replays'/f'{rid}.ssr.json')
        pos = step.get('after_event',step['event']-1)
        observation = Observation(artifact,track_rules=False,capture_turn_starts=False)
        born = set()
        for event in artifact['events']:
            if event['index'] > pos:break
            observation.apply(event)
            if event['index']>=step['event'] and event['op']=='full_entity':
                born.add(event['entity'])
        detail = dict(event=step['event'], group=group, card=step.get('card'))
        if group=='action_unmatched:play':
            source = observation.entities.get(action.get('source'), {})
            available = step.get('available_same_source', [])
            if not available:
                key = 'opponent_hidden_hand_source' if (source.get('hidden')
                        and observation.tag(action.get('source'),49)==3
                        and step['player']!=artifact['source'].get('decisionPlayerId')) else 'source_action_absent'
            elif action.get('branch') is not None:
                key = 'choose_one_branch_encoding'
            elif action.get('target') is not None and all(not a.get('target') for a in available):
                key = 'inline_battlecry_target'
            else:
                key = 'duplicate_or_missing_legal_variant'
            detail.update(source=action.get('source'), action=action, available_same_source=available)
        else:
            slot, raw_card, engine_card = step['differences'][0]
            side, zone, *position = slot.split('.')
            owner = next(p for p in observation.view()['players'] if p['playerId']==int(side))
            displayed = owner.get(zone,[]) if zone!='publicObjectives' else [
                c for c in owner['secrets'] if c['id'] and not c['secret']]
            index = int(position[0]) if len(position)==2 else 0
            if isinstance(displayed,dict):
                displayed = [displayed]
            if not displayed or index>=len(displayed):
                key = 'unresolved_zone_difference'
            else:
                item=displayed[index]
                source=observation.tag(item['entity'],313)
                creator=observation.entities.get(source,{}).get('cardId')
                detail.update(native_id=raw_card, engine_id=engine_card, slot=slot,
                              native_entity=item['entity'], creator_id=source, creator_card=creator,
                              native_entity_created_in_action=item['entity'] in born)
                if item['entity'] in born and creator in RANDOM_RESULT_SOURCES:
                    key = 'native_random_generation:'+creator
                elif item['entity'] in born and creator:
                    key = 'generated_identity_other:'+creator
                elif zone=='hand':
                    key = 'existing_hand_entity_identity'
                else:
                    key = 'other_identity'
        stage[key] += 1
        details[rid] = detail | {'category':key}
    return dict(counts=counts, details=details,
                note='Native provenance is not proof of a legal RNG cut. Runtime also verifies both results and isolates slot differences.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('ranking',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    write(args.output,diagnose(args.ranking))
