"""Compare local burn Mage versions with and without the additional end-turn route."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import torch

from burn_mage_route_review import OUT as REVIEW, SFT, TOOLS
from burn_mage_transfer_ppo import DH, DK, DLL, MAGE
from play_burn_mage import Bridge, EngineSession, PolicyRunner, deck_spec, play, rank_actions
from train_ranked_policies import LOCAL, read, write
from turn_guard import TurnGuard


OUT = LOCAL / 'burn-mage-end-guard-1123'
SHAMAN = LOCAL / 'mug-shaman-1121/v1/shaman-d91dbbf81e71/best.pt'


def replay(out, sft):
    plan = read(REVIEW/'route-results.json')
    root = next(x for x in plan['selected'] if x['id']=='early_end-3')
    bridge = Bridge(DLL)
    evidence = {}
    try:
        state = bridge.send({'command':'load','saveId':root['save']})
        session = EngineSession(bridge)
        owner = state['current']
        deck = deck_spec(sft)[1]

        def rank(position):
            return rank_actions(sft,session.observe(owner,snapshot=position),deck)

        prior = TurnGuard(max_probes=16).choose(bridge,state,rank)
        changed = TurnGuard(max_probes=16).choose(bridge,state,rank,evidence=evidence,prevent_early_end=True)
        assert state['actions'][prior]==root['original'][0]
        assert state['actions'][changed]==root['alternative'][0]
        resolved = bridge.send(dict(command='act',revision=state['revision'],index=changed))
        before = next(p for p in state['players'] if p['entity']==owner)
        after = next(p for p in resolved['players'] if p['entity']==owner)
        write(out/'replay-926321.json',
              dict(seed=root['duel_seed'],turn=state['turn'],old=state['actions'][prior],
                   new=state['actions'][changed],evidence=evidence,hand=[before['handCount'],after['handCount']],
                   deck=[before['deck'],after['deck']],actor_still_owns_turn=resolved['turnOwner']==owner,
                   paired_review=root['win_points']))
        print('926321 reproduced', state['actions'][prior]['kind'], state['actions'][changed]['card'], flush=True)
    finally:
        bridge.close()


def evaluate(out, workers):
    policies = {k: PolicyRunner(p) for k,p in {'old':MAGE,'sft':SFT,'dh':DH,'dk':DK,'shaman':SHAMAN}.items()}
    policies['guarded_sft'] = policies['sft']
    replay(out,policies['sft'])
    versions = ('old','sft','guarded_sft')
    series = [(a,b,tuple(range(936441,936445))) for a,b in
              (('guarded_sft','sft'),('guarded_sft','old'),('sft','old'))]
    series.extend((a,b,(936451+2*j,936452+2*j)) for j,b in enumerate(('dh','dk','shaman')) for a in versions)
    cases = [(a,b,s,seat) for a,b,seeds in series for s in seeds for seat in (0,1)]
    folder = out/'games'
    folder.mkdir(parents=True,exist_ok=True)
    write(out/'config.json',dict(checkpoints={k:str(v) for k,v in
              {'old':MAGE,'sft':SFT,'guarded_sft':SFT,'dh':DH,'dk':DK,'shaman':SHAMAN}.items()},
              series=series,tools=TOOLS,rule='enabled for guarded_sft only',bridge=str(DLL)))

    def game(case):
        a,b,seed,seat = case
        path = folder/f'{a}-{b}-{seed}-seat{seat+1}.json'
        if path.exists():
            return read(path)
        failures = []
        result = dict(version=a,opponent=b,seed=seed,model_seat=seat+1,failures=failures)
        for _ in range(2):
            try:
                with path.with_suffix('.jsonl').open('w',encoding='utf-8') as trace:
                    g = play(policies[a],seed,seat,750,trace,opponent_policy=policies[b],
                             mirror_decks=False,compact=True,auto_rank_tools=False,bridge_dll=DLL,
                             engine_timeout=60,tool_traces=True,prevent_early_end=a=='guarded_sft',
                             opponent_prevent_early_end=b=='guarded_sft',**TOOLS)
                result.update(g)
                write(path,result)
                break
            except (ValueError,KeyError,RuntimeError,OSError) as err:
                failures.append(str(err))
        return result

    games = []
    with ThreadPoolExecutor(workers) as pool:
        jobs = [pool.submit(game,c) for c in cases]
        for task in as_completed(jobs):
            g = task.result()
            games.append(g)
            print('game',g['version'],g['opponent'],g['seed'],g['model_seat'],
                  g.get('model_result',g['failures']),flush=True)
    rows = []
    for a,b,seeds in series:
        kept = []
        for seed in seeds:
            pair = [g for g in games if (g['version'],g['opponent'],g['seed'])==(a,b,seed)]
            if len(pair)==2 and all('model_result' in g for g in pair):
                kept.extend(pair)
        tally = Counter(g['model_result'] for g in kept)
        interventions = Counter()
        for g in kept:
            interventions.update({k:v for k,v in g['turn_safety'].items() if k.startswith('early_end_')})
        rows.append(dict(version=a,opponent=b,outcomes=dict(tally),valid_pairs=len(kept)//2,
                         planned_pairs=len(seeds),interventions=dict(interventions)))
    write(out/'results.json',dict(series=rows,games=sorted(games,key=lambda g:
          (g['version'],g['opponent'],g['seed'],g['model_seat']))))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=OUT)
    parser.add_argument('--workers',type=int,default=7)
    args=parser.parse_args()
    torch.set_num_threads(1)
    evaluate(args.output,args.workers)
