"""Run two paired-seed rounds of each blood DK against the local model field."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
from pathlib import Path
from threading import local

import torch

from burn_mage_route_review import SFT as MAGE_SFT, TOOLS
from burn_mage_transfer_ppo import DK, DLL
from play_burn_mage import Bridge, PolicyRunner, play
from run_burn_mage_transfer import DK_OUT, OUT as MAGE_OUT
from train_ranked_policies import LOCAL, read, write


OUT = LOCAL / 'blood-dk-field-1123'
WORKER = local()
POINTS = {'WON':1, 'LOST':0, 'TIED':.5}


def entrants():
    dk = {
        'old': DK,
        'sft': DK_OUT/'sft/deathknight-55d4ff1e9e4f/best.pt',
        'terminal_ppo': DK_OUT/'ppo/terminal_ppo/update-4.pt',
        'value_ppo': DK_OUT/'ppo/value_initialized_ppo/update-4.pt',
    }
    previous = read(LOCAL/'swiss-ranked-1122/config.json')['roster']
    field = {key:dict(name=r['name'],path=r['checkpoint'],class_name=r['class_name'],guard=False)
             for key,r in previous.items()}
    for key,name,path,guard in (
        ('mage-sft','直伤法 SFT',MAGE_SFT,False),
        ('mage-sft-guard','直伤法 SFT＋防提前结束',MAGE_SFT,True),
        ('mage-terminal-ppo','直伤法终局 PPO',MAGE_OUT/'ppo/terminal_ppo/update-4.pt',False),
        ('mage-value-ppo','直伤法胜率初始化 PPO',MAGE_OUT/'ppo/value_initialized_ppo/update-4.pt',False),
    ):
        field[key] = dict(name=name,path=str(path),class_name='mage',guard=guard)
    return dk, field


def run(out, workers, *, part=None, parts=3, summarize=False, paired_field=None, audit=False,
        tools=None, dll=DLL):
    tools = TOOLS if tools is None else tools
    dk, field = entrants() if paired_field is None else paired_field[:2]
    folder = out/'games'
    folder.mkdir(parents=True,exist_ok=True)
    field_keys = list(field)
    seeds = [(other,956601+2*i+round_id) for round_id in range(2)
             for i,other in enumerate(field_keys)] if paired_field is None else [
                 (other,seed) for other in field_keys for seed in paired_field[2]]
    cases = [(arm,other,seed,seat) for other,seed in seeds for arm in dk for seat in (0,1)]
    new = tuple(dk)[1:]
    internal = [] if paired_field is not None else [(a,b,956701+i,seat) for i in range(2)
                for j,a in enumerate(new) for b in new[j+1:] for seat in (0,1)]
    paths = set(dk.values()) | {Path(r['path']) for r in field.values()}
    config = dict(field=field, blood_dk={k:str(v) for k,v in dk.items()},
                  checkpoints={str(p):sha256(p.read_bytes()).hexdigest() for p in sorted(paths)},
                  bridge_sha256=sha256(dll.read_bytes()).hexdigest(),
                  tools=tools,cases=[list(c) for c in cases],internal=[list(c) for c in internal])
    if (out/'config.json').exists():
        if read(out/'config.json') != config:
            raise ValueError('Existing evaluation uses a different protocol')
    else:
        write(out/'config.json',config)
    runners = {} if summarize else {path:PolicyRunner(path) for path in paths}
    print('planned',len(field),len(cases),len(internal),flush=True)

    def result_path(case):
        arm, other, seed, seat = case
        return folder/f'{arm}-{other}-{seed}-seat{seat+1}.json'

    def game(case, cross):
        arm, other, seed, seat = case
        path = result_path(case)
        if path.exists():
            cached = read(path)
            if 'model_result' in cached:
                return cached
        opponent = dk[other] if cross else Path(field[other]['path'])
        errors = []
        for _ in range(2):
            try:
                if not hasattr(WORKER,'bridge'):
                    WORKER.bridge = Bridge(dll,timeout=70)
                with path.with_suffix('.jsonl').open('w',encoding='utf-8') as trace:
                    details = play(runners[dk[arm]],seed,seat,900,trace,opponent_policy=runners[opponent],
                                   mirror_decks=False,compact=True,auto_rank_tools=False,
                                   bridge_instance=WORKER.bridge,
                                   opponent_prevent_early_end=not cross and field[other]['guard'],
                                   audit=audit, tool_traces=audit, **tools)
                result = dict(arm=arm,opponent=other,internal=cross,errors=errors,**details)
                if result['model_result'] not in POINTS:
                    raise ValueError('Unexpected terminal state '+result['model_result'])
                write(path,result)
                return result
            except (ValueError,RuntimeError,KeyError,OSError) as exc:
                errors.append(str(exc))
                if hasattr(WORKER,'bridge'):
                    WORKER.bridge.close()
                    del WORKER.bridge
        result = dict(arm=arm,opponent=other,seed=seed,model_seat=seat+1,internal=cross,errors=errors)
        write(path,result)
        return result

    if summarize:
        games = [read(result_path(c)) for c in cases+internal]
    else:
        tasks = [(c,False) for c in cases] + [(c,True) for c in internal]
        # Interleave by a seed block while keeping its variants in one process.
        if part is not None:
            tasks = [(c,cross) for c,cross in tasks if (c[2]-(956701 if cross else 956601))%parts==part]
        games = []
        with ThreadPoolExecutor(workers) as pool:
            pending = [pool.submit(game,case,cross) for case,cross in tasks]
            for count,task in enumerate(as_completed(pending),1):
                games.append(task.result())
                if count%15==0 or count==len(pending):
                    print('completed',count,'/',len(pending),'failed',
                          sum('model_result' not in g for g in games),flush=True)
        if part is not None:
            return
    lookup = {(g['arm'],g['opponent'],g['seed'],g['model_seat']):g for g in games}
    valid = {(opponent,seed) for _,opponent,seed,_ in cases if all(
        'model_result' in lookup[a,opponent,seed,seat] for a in dk for seat in (1,2))}
    results = {}
    for arm in dk:
        selected = [g for g in games if g['arm']==arm and not g['internal']
                    and (g['opponent'],g['seed']) in valid]
        by_family = {family:Counter(g['model_result'] for g in selected
                     if field[g['opponent']]['class_name']==family)
                     for family in sorted({r['class_name'] for r in field.values()})}
        results[arm] = dict(outcomes=Counter(g['model_result'] for g in selected),by_family=by_family,
                            by_opponent={o:Counter(g['model_result'] for g in selected if g['opponent']==o)
                                         for o in field})
        if 'old' in dk:
            versus_old = Counter()
            for g in selected:
                before = lookup['old',g['opponent'],g['seed'],g['model_seat']]['model_result']
                delta = POINTS[g['model_result']] - POINTS[before]
                versus_old['better' if delta>0 else 'worse' if delta<0 else 'same'] += 1
            results[arm]['same_cases_vs_old'] = versus_old
    cross_results = {}
    for a,b,_,_ in internal:
        key = f'{a} vs {b}'
        if key in cross_results:
            continue
        cross_results[key] = Counter(g['model_result'] for g in games if g['internal']
                                     and g['arm']==a and g['opponent']==b and 'model_result' in g)
    write(out/'results.json',dict(results=results, common_seed_blocks=len(valid),
          planned_seed_blocks=len({(o,s) for _,o,s,_ in cases}),field=field,
          new_blood_dk_head_to_head=cross_results,
          games=sorted(games,key=lambda g:(g['internal'],g['arm'],g['opponent'],g['seed'],g['model_seat']))))
    print({a:r['outcomes'] for a,r in results.items()},flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=OUT)
    parser.add_argument('--workers',type=int,default=12)
    parser.add_argument('--part',type=int)
    parser.add_argument('--parts',type=int,default=3)
    parser.add_argument('--summarize',action='store_true')
    args = parser.parse_args()
    if args.part is not None and not 0 <= args.part < args.parts:
        parser.error('Part must be a zero-based number below parts')
    torch.set_num_threads(1)
    run(args.output,args.workers,part=args.part,parts=args.parts,summarize=args.summarize)
