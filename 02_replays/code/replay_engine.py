"""Restore sampled observation checkpoints and compare native vs engine candidates.

Imputation belongs exclusively to the simulation layer, never the policy context.
"""
import argparse
from collections import Counter
import copy
import json
from pathlib import Path
import random
import sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent))
from backend import Bridge
from support_directory import SupportDirectory
from ai_contract import canonical_engine_action, EngineSession
from replay_rule_history import upgrade_checkpoint
from replay_void import infer_own_void


def restore_known_void(cp, artifact, replay_id, seed):
    summary=ROOT/'local/replay-batch'/replay_id/'summary.json'
    owner=artifact.get('source',{}).get('decisionPlayerId')
    if summary.exists() and owner in (1,2):
        deck=json.loads(summary.read_text('utf8')).get('recordedDeck',[])
        if deck:infer_own_void(cp,artifact,deck,owner,cp['eventIndex'],seed)
    return cp


def semantic(a):
    return (a['kind'],a.get('source') or None,a.get('target') or None,a.get('placement'),a.get('branch'),tuple(a.get('selected') or []))


def complete_hidden(checkpoint, support, seed):
    cp=copy.deepcopy(checkpoint); rng=random.Random(seed)
    names={2:'DRUID',3:'HUNTER',4:'MAGE',5:'PALADIN',6:'PRIEST',7:'ROGUE',8:'SHAMAN',9:'WARLOCK',10:'WARRIOR',14:'DEMONHUNTER',15:'DEATHKNIGHT'}
    classes={e['tags'].get('50'):names.get(e['tags'].get('199')) for e in cp['entities'] if e['tags'].get('202')==3 and e['tags'].get('49')==1}
    for player in (1,2):
        candidates=sorted(cid for cid in support.supported if (c:=support.cards.get(cid))
                          and c.get('type') in ('MINION','SPELL','WEAPON')
                          and ('NEUTRAL' in c.get('classes',[]) or classes.get(player) in c.get('classes',[])))
        if not candidates:raise ValueError('No fixed-standard imputation pool for player')
        deck=[]
        for e in cp['entities']:
            t=e['tags']
            if t.get('50')!=player:continue
            if e.get('hidden') and t.get('49') in (2,3):e['imputedCardId']=rng.choice(candidates)
            if t.get('49')==2 and t.get('202')!=6:deck.append(e)
        # Branch simulation uses its own permutation, regardless of old transport positions.
        rng.shuffle(deck)
        for pos,e in enumerate(deck,1):e['tags']['263']=pos
    cp['completion']={'policy':'uniform_class_legal_fixed_standard_entities_v1','seed':seed,
                      'deck_order':'local_random_permutation','actual_original_deck_claim':False,
                      'voidPools':cp.get('voidEvidence',[])}
    return cp


def restore_export(replay_id, limit=None):
    folder=ROOT/'local/training'/replay_id
    tree=json.loads((folder/'decision-tree.json').read_text('utf-8'))
    artifact=json.loads((ROOT/'local/replays'/f'{replay_id}.ssr.json').read_text('utf-8'))
    support=SupportDirectory(); results=[]; bridge=Bridge()
    try:
        for node in tree['nodes']:
            if node['kind']!='normal':continue
            if limit is not None and len(results)>=limit:break
            cp=json.loads((folder/node['checkpoint']).read_text('utf-8'))
            cp=upgrade_checkpoint(cp,artifact,node['event'])
            cp=restore_known_void(cp,artifact,replay_id,1118+node['event'])
            cp=complete_hidden(cp,support,1118+node['event'])
            result={'decision_id':node['id'],'event':node['event'],'completion':cp['completion'],
                    'voidEvidence':cp.get('voidEvidence',[])}
            try:
                state=bridge.send({'command':'ai_restore','checkpoint':cp,'seed':1118+node['event']})
                result.update(status='restored_for_analysis',restore=state.get('restore'),
                              engine_actions=state['actions'],engine_action_count=len(state['actions']))
                result['native_action_count']=len(node['edges'])
                native={semantic(e['native_action']) for e in node['edges']}
                engine={semantic(canonical_engine_action(a)) for a in state['actions']}
                chosen=next((semantic(e['native_action']) for e in node['edges'] if e['selected']),None)
                result['candidate_comparison']={'equal':native==engine,'native_only':len(native-engine),
                    'engine_only':len(engine-native),'chosen_present':chosen in engine if chosen is not None else None,
                    'native_only_actions':list(native-engine),'engine_only_actions':list(engine-native)}
            except (ValueError,RuntimeError) as exc:
                result.update(status='restore_failed',error=str(exc))
            results.append(result)
    finally:bridge.close()
    (folder/'engine-restoration.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in results),'utf-8')
    report={'attempted':len(results),'statuses':dict(Counter(r['status'] for r in results)),
            'restored_entries':sum(len((r.get('restore') or {}).get('restored',[])) for r in results),
            'limitation_categories':dict(Counter(s.split(':')[0] for r in results for s in (r.get('restore') or {}).get('limitations',[]))),
            'ready_nodes':sum(bool((r.get('restore') or {}).get('ready')) for r in results),
            'candidate_sets_equal':sum(r.get('candidate_comparison',{}).get('equal',False) for r in results),
            'chosen_action_present':sum(r.get('candidate_comparison',{}).get('chosen_present') is True for r in results),
            'limits':['Imputation uses a class-legal sampling prior, not reconstructed opponent deck composition.',
                      'Incomplete native history/attachment state remains an explicit execution blocker.',
                      'Choice checkpoints inside a running action require continuation restoration and are not imported here.']}
    (folder/'engine-restoration-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8')
    aligned={r['decision_id'] for r in results if r.get('candidate_comparison',{}).get('equal') and r.get('restore',{}).get('ready')}
    rows=[]
    for line in (folder/'samples.jsonl').read_text('utf-8').splitlines():
        sample=json.loads(line)
        if sample['meta']['decision_id'] in aligned:
            sample['meta']['engine_candidates_verified']=True
            rows.append(sample)
    (folder/'engine-aligned-samples.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),'utf-8')
    report['engine_aligned_training_samples']=len(rows)
    (folder/'engine-restoration-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8')
    return report


def step_observed(replay_id, event):
    """Execute one recorded action from an independently restored quiet node.

    Future random outcomes and hidden cards belong to a synthetic simulation branch;
    this file must never be merged into human imitation samples as observed truth.
    """
    folder=ROOT/'local/training'/replay_id
    nodes=json.loads((folder/'decision-tree.json').read_text('utf-8'))['nodes']
    node=next(n for n in nodes if n['event']==event and n['kind']=='normal')
    selected=next(e['native_action'] for e in node['edges'] if e['selected'])
    artifact=json.loads((ROOT/'local/replays'/f'{replay_id}.ssr.json').read_text('utf-8'))
    cp=upgrade_checkpoint(json.loads((folder/node['checkpoint']).read_text('utf-8')),artifact,event)
    cp=complete_hidden(restore_known_void(cp,artifact,replay_id,1118+event),SupportDirectory(),1118+event)
    bridge=Bridge()
    try:
        state=bridge.send({'command':'ai_restore','checkpoint':cp,'seed':1118+event})
        if not state['restore']['ready']:raise ValueError('Unresolved rule state: '+str(state['restore']['limitations']))
        hits=[i for i,a in enumerate(state['actions']) if semantic(canonical_engine_action(a))==semantic(selected)]
        if len(hits)!=1:raise ValueError('Recorded action has no unique engine mapping')
        session=EngineSession(bridge);before=session.observe()
        result=session.step(before['turn_layer']['handles'][hits[0]])
        record={'replay_id':replay_id,'event':event,'kind':'synthetic_continuation_not_training_truth',
                'completion':cp['completion'],'restoration':state['restore'],
                'before':before,'result':result,'full_after_state':bridge.send({'command':'ai_state'})}
        path=folder/f'executed-{event}.json'
        path.write_text(json.dumps(record,ensure_ascii=False,indent=2),'utf-8')
        return {'event':event,'path':str(path),'transition':result['transition']}
    finally:bridge.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('replay_id');parser.add_argument('--limit',type=int)
    parser.add_argument('--step-event',type=int,help='execute a recorded action once; synthetic branch, not a training label')
    args=parser.parse_args()
    result=step_observed(args.replay_id,args.step_event) if args.step_event is not None else restore_export(args.replay_id,args.limit)
    print(json.dumps(result,ensure_ascii=False,indent=2))
