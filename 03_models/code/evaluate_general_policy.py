"""Compare a shared checkpoint against the three prior specialist policies."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import torch

from play_burn_mage import PolicyRunner,play
from train_ranked_policies import LOCAL,write

SPECIALISTS={'mage':('legend','mage-5a9a08f21b53'),
             'demonhunter':('all','demonhunter-33b9e1385a35'),
             'deathknight':('legend','deathknight-55d4ff1e9e4f')}


def predictions(file):
    with file.open(encoding='utf-8') as stream:
        return {r['decision_id']:r for r in map(json.loads,stream)}


def run(output,dll):
    torch.set_num_threads(1)
    folder=output/'models/all-standard-shared'
    general=PolicyRunner(folder/'best.pt')
    shared_pred=predictions(folder/'test-predictions.jsonl')
    prior=LOCAL/'ranked-policies-1122/models'

    def compare(item):
        cls,(band,name)=item
        source=prior/band/name
        specialized=PolicyRunner(source/'best.pt')
        bound=general.for_deck(specialized.deck)
        reference=predictions(source/'test-predictions.jsonl')
        same=[(r,shared_pred[key]) for key,r in reference.items() if key in shared_pred
              and r['target']==shared_pred[key]['target'] and r['candidate_count']==shared_pred[key]['candidate_count']]
        target=output/'smoke'
        target.mkdir(exist_ok=True)
        rejected=[]
        for seed in (372221,372222,372223):
            games=[]
            try:
                for seat in (0,1):
                    with (target/f'{cls}-{seed}-seat-{seat+1}.jsonl').open('w',encoding='utf-8') as trace:
                        game=play(bound,seed,seat,750,trace,opponent_policy=specialized,bridge_dll=dll,
                                  mirror_decks=False,compact=True,lethal=True,opponent_lethal=True,
                                  lethal_max_ms=110,turn_safety=True,engine_timeout=75)
                    games.append(game)
            except (RuntimeError,ValueError,KeyError) as exc:
                rejected.append({'seed':seed,'error':str(exc)})
            else:
                break
        if len(games)!=2:
            raise RuntimeError(f'Could not complete paired games for {cls}: {rejected}')
        result={'class_name':cls,'specialist':str(source/'best.pt'),'fixed_seed':seed,
                'common_test_decisions':len(same),'specialist_test_correct':sum(a['correct'] for a,b in same),
                'shared_test_correct':sum(b['correct'] for a,b in same),'paired_games':games,'retries':rejected}
        write(target/f'{cls}.json',result)
        print(cls,len(same),result['specialist_test_correct'],result['shared_test_correct'],
              [g['model_result'] for g in games],flush=True)
        return result

    with ThreadPoolExecutor(max_workers=3) as pool:
        results=list(pool.map(compare,SPECIALISTS.items()))
    write(output/'specialist-comparison.json',results)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--bridge',type=Path,required=True)
    a=p.parse_args()
    run(a.output.resolve(),a.bridge.resolve())
