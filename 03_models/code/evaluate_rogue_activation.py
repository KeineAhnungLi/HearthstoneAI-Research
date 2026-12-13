"""Compare two frozen policies on confirmed Aya timing contrasts in held-out games."""
import gzip
import json
from collections import Counter, defaultdict

import torch
from ai_contract import project
from deck_policy import PolicyRunner
from prepare_rogue_road import LOCAL, OLD, OUT, digest, read, write_json
from replay_training import Observation


def certified_actions(obs, cutoff, row):
    proof = row['proof']
    owner = obs.artifact['source']['decisionPlayerId']
    control = obs.artifact['events'][cutoff]['control']
    native, _ = obs.native_options(control)
    _, _, refs = project(obs.view(), obs.players[owner], [])
    ids = {eid for eid, ref in refs.items() if ref in row['available_aya_refs']}
    by_option = {op['nativeIndex']: op for op in control['options']}
    sources = Counter((op.get('main') or {}).get('entity') for op in control['options'] if (op.get('main') or {}).get('playError')==0)
    choices = []
    for act in native:
        op = by_option[act['nativeOption']]
        main = op.get('main') or {}
        source = act.get('source')
        target = act.get('target') or None
        actual = (act['kind'], source, target, act.get('placement')) == (proof['kind'], proof['native_source'], proof['native_target'] or None, proof['placement'])
        is_aya = act['kind']=='play' and source in ids
        explicit_target = not target or any(t['entity']==target and t.get('errorName','native') is not None and t['playError']==0 for t in main.get('targets',[]))
        known = (not op.get('subOptions') and sources[source]==1 and main.get('errorName','native') is not None
                 and main.get('playError')==0 and explicit_target)
        if is_aya or actual or act['kind']=='end_turn' or known:
            choices.append((act, is_aya, actual))
    inputs, issues, _ = project(obs.view(), obs.players[owner], [a for a,_,_ in choices], history=row['context']['history'])
    inputs['context']['knownDeck'] = row['context']['knownDeck']
    if inputs['context'] != row['context'] or issues:
        return None
    return inputs, [i for i,(_,yes,_) in enumerate(choices) if yes], [i for i,(_,_,yes) in enumerate(choices) if yes]


def run():
    torch.set_num_threads(2)
    files = {'A':OLD/'best.pt','B':OUT/'received/model/rogue-db8af6b1ec62/best.pt'}
    models = {k:PolicyRunner(p) for k,p in files.items()}
    source = OUT/'rogue-v1-activation-timing.json.gz'
    with gzip.open(source,'rt',encoding='utf8') as file:
        rows = json.load(file)['splits']['test']
    groups = defaultdict(list)
    for row in rows:
        groups[row['replay_id']].append(row)
    results = []
    for rid, game in groups.items():
        artifact = read(LOCAL/'replays'/f'{rid}.ssr.json')
        obs = Observation(artifact, track_rules=False, capture_turn_starts=False)
        cursor = 0
        for r in sorted(game,key=lambda n:n['proof']['options_event']):
            cut = r['proof']['options_event']
            while cursor <= cut:
                obs.apply(artifact['events'][cursor]); cursor += 1
            decision = certified_actions(obs,cut,r)
            rec = dict(decision_id=r['decision_id'],play_now=r['play_aya_now'],provider=artifact['source']['provider'])
            results.append(rec)
            if decision is None:
                rec['reason']='incomplete_reference_or_changed_context';continue
            inp, aya, actual = decision
            if not aya or len(actual)!=1:
                rec['reason']='missing_aya_or_actual';continue
            rec['other_count'] = len(inp['legal_actions'])-len(aya)
            for k, model in models.items():
                ranking = [p['action_index'] for p in model.choose(inp)['ranking']]
                best_aya = next(i for i in ranking if i in aya)
                end = next(i for i in ranking if inp['legal_actions'][i]['kind']=='end_turn')
                rec[k] = dict(aya_best_in_subset=ranking[0] in aya,
                              aya_beats_end=ranking.index(best_aya) < ranking.index(end),
                              actual_beats_aya=ranking.index(actual[0]) < ranking.index(best_aya))
    metrics = {}
    for name in files:
        pos=[r for r in results if name in r and r['play_now']]; neg=[r for r in results if name in r and not r['play_now']]
        metrics[name] = dict(played=len(pos), aya_over_end=sum(r[name]['aya_beats_end'] for r in pos),
                             aya_best_in_proven_subset=sum(r[name]['aya_best_in_subset'] for r in pos),
                             played_other=len(neg), recorded_other_over_aya=sum(r[name]['actual_beats_aya'] for r in neg),
                             other_best_in_proven_subset=sum(not r[name]['aya_best_in_subset'] for r in neg))
    write_json(OUT/'heldout-aya-timing-comparison.json', dict(input_sha256=digest(source),
               model_sha256={k:digest(p) for k,p in files.items()},
               note='Ranks only demonstrated moves, Aya placements, end and other independently certified options. No estimate of full-policy action accuracy or live win rate.',
               metrics=metrics, results=results))
    print(metrics,flush=True)


if __name__=='__main__':
    run()
