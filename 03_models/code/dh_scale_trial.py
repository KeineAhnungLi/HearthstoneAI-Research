"""Run the registered small/deep PPO comparison from the SoloStone directory."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path.cwd()
CODE = Path(__file__).resolve().parent
OUT = ROOT / 'local/dh-scale-ppo-1124'
IMPORTS = [str(p) for p in (CODE, ROOT/'local/dh-turn-head-1124',
           ROOT/'local/dh-search-pilot-1124/code', ROOT/'local/blood-dk-fixed-1124/code', ROOT) if p.is_dir()]
ORIGINAL_BRIDGE = ROOT / 'local/dh-turn-head-1124/bridge/Bridge.dll'
RUNTIME_CHANGE = OUT / 'runtime-change.json'
def active_bridge():
    if not RUNTIME_CHANGE.exists():
        return ORIGINAL_BRIDGE
    runtime = json.loads(RUNTIME_CHANGE.read_text('utf-8'))['blind_engine']
    if not runtime.startswith('runtime-v') or not runtime.removeprefix('runtime-v').isdigit():
        raise ValueError('Unexpected runtime directory in the engine change record')
    return OUT / runtime / 'Bridge.dll'


BRIDGE = active_bridge()
FAMILY = ROOT / 'local/family-baselines-1124/random'
BLOOD = ROOT / 'local/blood-dk-dev-1124/neural/random'


def opponents(seed):
    return dict(mage=FAMILY / str(seed) / 'mage-5a9a08f21b53/best.pt',
                blood=BLOOD / str(seed) / 'deathknight-55d4ff1e9e4f/best.pt',
                mirror=FAMILY / str(seed) / 'demonhunter-33b9e1385a35/best.pt')


TRAIN = opponents(1123)
TRAIN['shaman'] = ROOT / 'local/mug-shaman-1121/v1/shaman-d91dbbf81e71/best.pt'
ARMS = {'compact': TRAIN['mirror'], 'deep': OUT / 'initial/deep.pt'}
BLIND = opponents(1125)


def record(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    tmp.replace(path)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def registration(workers):
    if RUNTIME_CHANGE.exists():
        change = json.loads(RUNTIME_CHANGE.read_text('utf-8'))
        for name, hashes in change['runtime_files'].items():
            if sha(ORIGINAL_BRIDGE.parent/name) != hashes['original'] or sha(BRIDGE.parent/name) != hashes['active']:
                raise ValueError(f'Unexpected original or patched engine binary: {name}')
    old = {sha(p) for p in TRAIN.values()}
    if old.intersection(sha(p) for p in BLIND.values()):
        raise ValueError('A blind opponent duplicates a training policy')
    spec = dict(workers=workers, steps=[128, 1024, 4096], train_seed=17301000,
                train={k: sha(p) for k,p in TRAIN.items()}, bridge=sha(BRIDGE),
                arms={k: sha(p) for k,p in ARMS.items()},
                blind={k: sha(p) for k,p in BLIND.items()},
                blind_seeds={k: list(range(29112000 + 100*n, 29112012 + 100*n)) for n,k in enumerate(BLIND)},
                final_arms=['base', 'compact-4096', 'deep-4096'], both_seats=True)
    path = OUT / 'registration.json'
    if path.exists() and json.loads(path.read_text('utf-8')) != spec:
        raise ValueError('Registration differs from the existing run')
    if not path.exists():
        record(path, spec)
    return spec


def train(target, workers):
    for budget in (128,1024,4096):
        if budget > target:
            return
        for arm, checkpoint in ARMS.items():
            # The 5080 uses embedded Python with a ._pth file; PYTHONPATH is ignored there.
            start = ("import json,runpy,sys;sys.path[:0]=json.loads(sys.argv[1]);"
                     "del sys.argv[:2];runpy.run_path(sys.argv[0],run_name='__main__')")
            args = [sys.executable, '-B', '-u', '-c', start, json.dumps(IMPORTS), str(CODE/'dh_scale_ppo.py'),
                    '--checkpoint', str(checkpoint), '--output', str(OUT/arm),
                    '--bridge', str(BRIDGE), '--games', str(budget), '--workers', str(workers)]
            for name, p in TRAIN.items():
                args.extend(['--opponent', f'{name}={p}'])
            print(f'{arm} to {budget}', flush=True)
            with (OUT/f'{arm}.log').open('a', encoding='utf-8') as log:
                subprocess.run(args, env=os.environ, stdout=log, stderr=subprocess.STDOUT, check=True)


def evaluate(spec, workers):
    from deck_policy import PolicyRunner
    from dh_scale_ppo import TOOLS
    from play_burn_mage import play
    import torch
    torch.set_num_threads(1)
    folder = OUT/'blind-4096'
    folder.mkdir(exist_ok=True)
    paths = dict(base=ARMS['compact'], **{f'{a}-4096':OUT/a/'policy-4096.pt' for a in ARMS})
    policies = {name: PolicyRunner(p) for name,p in paths.items()}
    rivals = {name: PolicyRunner(p) for name,p in BLIND.items()}
    def game(case):
        model, opponent, seed, seat = case
        path = folder / f'{model}-{opponent}-{seed}-{seat}.json'
        if path.exists():
            return json.loads(path.read_text('utf-8'))
        tracepath = path.with_suffix('.jsonl')
        with tracepath.open('w',encoding='utf-8') as trace:
            result = play(policies[model], seed, seat, 750, trace, opponent_policy=rivals[opponent],
                          bridge_dll=BRIDGE, mirror_decks=False, compact=True, audit=True, **TOOLS)
        row = dict(model=model,opponent=opponent,seed=seed,seat=seat,outcome=result['model_result'])
        record(path, row)
        return row
    cases = [(a,b,s,i) for b,seeds in spec['blind_seeds'].items() for s in seeds
             for i in (0,1) for a in paths]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(game, cases))
    points = {'WON':1.,'TIED':.5,'LOST':0.}
    scores = {(r['model'],r['opponent'],r['seed'],r['seat']):points[r['outcome']] for r in rows}
    tally = {}
    for name in paths:
        tally[name] = {}
        for rival,seeds in spec['blind_seeds'].items():
            diffs = [scores[name,rival,s,i]-scores['base',rival,s,i] for s in seeds for i in (0,1)]
            tally[name][rival] = dict(games=len(diffs),points=sum(scores[name,rival,s,i] for s in seeds for i in (0,1)),
                                      score_delta=sum(diffs), better=sum(d>0 for d in diffs), worse=sum(d<0 for d in diffs),
                                      paired_seed_deltas=[a+b for a,b in zip(diffs[::2],diffs[1::2])])
    record(folder/'results.json', dict(standings=tally, games=rows,policy_sha256={k:sha(v) for k,v in paths.items()}))


def main():
    sys.path[:0] = IMPORTS
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workers', type=int, default=6)
    p.add_argument('--through', type=int, choices=[128,1024,4096], default=4096)
    args = p.parse_args()
    spec = registration(args.workers)
    train(args.through,args.workers)
    if args.through == 4096:
        evaluate(spec,args.workers)


if __name__ == '__main__':
    main()
