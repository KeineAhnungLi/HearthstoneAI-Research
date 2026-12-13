"""Classify selected first blockers from native events and check their original nodes."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path

from recompile_3702 import LOCAL, read, write
from replay_training import Observation


GROUPS = {'after_difference:id', 'action_unmatched:play', 'action_unmatched:attack', 'after_difference:damage'}


def audit(previous, fixed=None):
    entries={}
    counts=defaultdict(Counter)
    outcomes=defaultdict(Counter)
    for rid,stop in read(previous/'first-nonrandom-blockers.json')['replays'].items():
        kind=stop['group']
        if kind not in GROUPS:continue
        step=stop['evidence']
        begin=step['event']
        end=step.get('after_event',begin)
        artifact=read(LOCAL/'replays'/f'{rid}.ssr.json')
        obs=Observation(artifact,track_rules=False,capture_turn_starts=False)
        source_entity=step['action'].get('source')
        attack_tags={}
        source_hidden=False
        stack=[]
        changes=[]
        deck_moves=[]
        window_sources=set()
        for row in artifact['events']:
            event=row['index']
            if event>end:break
            if event==begin:
                source=obs.entities.get(source_entity,{})
                source_hidden=source.get('hidden')
                if kind=='action_unmatched:attack':
                    attack_tags={name:obs.tag(source_entity,tag) for name,tag in
                                 (('rush_ready',930),('rush',791),('exhausted',43),('attacks_taken',297))}
            eid=row.get('entity',0)
            zone=obs.tag(eid,49)
            if row['op']=='block_start':
                stack.append(row['source'])
                if event>=begin:
                    window_sources.add(obs.entities.get(row['source'],{}).get('cardId'))
            if event>=begin and row['op']=='tag_change' and row['tag']==44 and row['value']>obs.tag(eid,44):
                actor=stack[-1] if stack else None
                changes.append(dict(source=obs.entities.get(actor,{}).get('cardId'),entity=eid,
                                    amount=row['value']-obs.tag(eid,44), event=event))
            obs.apply(row)
            if event>=begin and obs.tag(eid,49)==3 and zone in (2,6):
                deck_moves.append(dict(entity=eid,old_zone=zone,event=event,packet=row['op'],
                                       card=obs.entities[eid]['cardId']))
            if row['op']=='block_end' and stack:stack.pop()
        info=dict(kind=kind,event=begin,action=step['action'],card=step['card'])
        if kind=='action_unmatched:play':
            if not step.get('available_same_source'):
                category='hidden_opponent_source' if source_hidden else 'source_not_legal'
            elif step['card'] in ('JAIL_461','JAIL_455','CAP_004') and step['action'].get('branch') is None:
                category='either_side_branch_omitted'
            else:category='other_legal_variant'
        elif kind=='action_unmatched:attack':
            category='rush_ready_and_exhausted' if (attack_tags.get('rush_ready') and attack_tags.get('exhausted')
                                                    and not attack_tags.get('attacks_taken')) else 'other_attack'
            info['native_attack_tags']=attack_tags
        elif kind=='after_difference:damage':
            causes=sorted({row['source'] or 'unknown' for row in changes})
            category='+'.join(causes) or 'no_separate_native_damage_packet'
            info['damage_events']=changes
        else:
            field=step['differences'][0][0]
            zone=field.split('.')[1]
            flow=tuple(sorted({move['old_zone'] for move in deck_moves}))
            if zone=='field' and step['card'] in ('EDR_810','CAP_106'):
                category='deterministic_flanking_summon'
            elif zone=='hand' and step['card'] in ('BE_EVENT_100','BE_EVENT_101'):
                category='filtered_draw'
            elif zone=='hand' and 2 in flow and 'TIME_875t1' in window_sources:
                category='legendary_filtered_draw'
            elif zone=='hand' and 6 in flow:category='setaside_return'
            elif zone=='hand' and 2 in flow:category='ordinary_draw'
            else:category=zone+'_identity'
            info.update(deck_moves=deck_moves,differences=step.get('differences',[]))
        counts[kind][category]+=1
        if fixed and (fixed/'replays'/rid/'alignment.json').exists():
            report=read(fixed/'replays'/rid/'alignment.json')
            after=next((s for s in report['steps'] if s['event']==begin),{})
            outcomes[kind][after.get('status','not_reached')]+=1
            info['rerun']=after
            if kind=='action_unmatched:play':
                segment=next((s for s in report['segments'] if s['start']<begin<=s['end']),{})
                info['verified_payment']=segment.get('verified_hidden_play_payment')
        entries[rid]=info|{'category':category}
    return dict(counts=counts,after=outcomes,details=entries)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('previous',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--fixed',type=Path)
    args=parser.parse_args()
    write(args.output,audit(args.previous,args.fixed))
