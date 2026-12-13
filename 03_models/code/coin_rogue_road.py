"""Offline Aya specialist training and paired A/B evaluation on the 5080."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import gzip
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import torch
from deck_policy import PolicyRunner, encode
from train_deck_policy import evaluate, train_one, write_json


ROGUE = 'rogue-db8af6b1ec62'
OLD = Path('policies/1119-family80-v3') / ROGUE / 'best.pt'
OPPONENTS = {
    'mage': 'family-baselines-1124/random/1125/mage-5a9a08f21b53/best.pt',
    'blood': 'blood-dk-dev-1124/neural/random/1125/deathknight-55d4ff1e9e4f/best.pt',
    'dh': 'family-baselines-1124/random/1125/demonhunter-33b9e1385a35/best.pt',
}
CORE = '127b7bed7f8855ef579b0cf6240f432257ae1d7e267da3f77262f9c537872d46'
SEEDS = {name: list(range(241124701+i*100, 241124709+i*100)) for i,name in enumerate(OPPONENTS)}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def register(path, protocol):
    if path.exists():
        if json.loads(path.read_text('utf-8')) != protocol:
            raise ValueError(f'Configuration changed for {path}')
    else:
        write_json(path, protocol)


def fit(args):
    old = args.local / OLD
    with gzip.open(args.data, 'rt', encoding='utf-8') as stream:
        packed = json.load(stream)
    group, (raw, manifest) = packed['group'], packed['prepared']
    out = args.output/'model'
    train_args = SimpleNamespace(output=out, seed=1124, epochs=24, patience=4,
                                 batch_size=64, device='cuda')
    register(args.output/'training-protocol.json', dict(seed=train_args.seed, epochs=train_args.epochs,
             patience=train_args.patience, batch_size=train_args.batch_size, learning_rate=0.00012,
             pretrained_sha256=digest(old), data_sha256=digest(args.data),
             rows={s:len(rows) for s,rows in raw.items()}))
    folder = out / (group['class_name']+'-'+group['fingerprint'])
    if not (folder/'metrics.json').is_file():
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA unavailable for the registered training run')
        train_one(group, train_args, prepared=(raw, manifest), initial_checkpoint=old, learning_rate=0.00012)
    new = folder/'best.pt'
    prior = Counter(r['input']['legal_actions'][r['label']]['kind'] for r in raw['train'])
    offline = {}
    for name, path in [('A',old), ('B',new)]:
        runner = PolicyRunner(path, device='cuda')
        encoded = [encode(r['input'],runner.vocab,r['label']) for r in raw['test']]
        stats, predicted = evaluate(runner.model, encoded, raw['test'], 'cuda',64,prior)
        offline[name] = {k:stats[k] for k in ('decisions','nll','top1','by_kind','mulligan_per_card_accuracy')}
        write_json(args.output/f'{name}-heldout-predictions.json',predicted)
    write_json(args.output/'offline.json',offline)
    return new


def matches(args, arm, checkpoint):
    import backend
    from play_burn_mage import deck_spec, play
    if args.dotnet:
        backend.DOTNET = args.dotnet.resolve()
    if digest(args.bridge.with_name('SabberStoneCore.dll')) != CORE:
        raise ValueError('Expected the corrected Aya runtime')
    model = PolicyRunner(checkpoint)
    original = PolicyRunner(args.local/OLD)
    if Counter(deck_spec(model)[0]['cards']) != Counter(deck_spec(original)[0]['cards']):
        raise ValueError('A and B must use the same 30-card deck')
    opponents = {k:PolicyRunner(args.local/v) for k,v in OPPONENTS.items()}
    folder = args.output/'matches'/arm
    folder.mkdir(parents=True,exist_ok=True)
    register(folder/'protocol.json', dict(arm=arm, checkpoint=digest(checkpoint), seeds=SEEDS, core=CORE,
             bridge=digest(args.bridge), opponents={k:digest(args.local/v) for k,v in OPPONENTS.items()},
             seats=[0,1], turn_guard=False, lethal=False, aya_search=False))
    def one(case):
        name,seed,seat = case
        base = folder/f'{name}-{seed}-{seat}'
        result_file = base.with_suffix('.json')
        if result_file.exists():
            return json.loads(result_file.read_text('utf-8'))
        partial = base.with_suffix('.partial')
        with partial.open('w',encoding='utf-8') as trace:
            result = play(model,seed,seat,750,trace,opponent_policy=opponents[name],
                          bridge_dll=args.bridge,engine_timeout=90,mirror_decks=False,compact=True,
                          lethal=False,opponent_lethal=False,turn_safety=False,opponent_turn_safety=False,
                          auto_rank_tools=False)
        outcome = result['model_result']
        if outcome not in ('WON','LOST','TIED'):
            raise RuntimeError(f'Incomplete game: {case}')
        partial.replace(base.with_suffix('.jsonl'))
        row = dict(opponent=name,seed=seed,seat=seat,outcome=outcome,turns=result['turn'])
        write_json(result_file,row)
        return row
    cases = [(name,seed,seat) for name,seeds in SEEDS.items() for seed in seeds for seat in (0,1)]
    rows, errors = [], []
    with ThreadPoolExecutor(args.workers) as pool:
        futures = {pool.submit(one,c):c for c in cases}
        for future in as_completed(futures):
            try:
                rows.append(future.result())
            except (ValueError,RuntimeError,OSError) as error:
                errors.append(dict(case=futures[future],error=str(error)))
            write_json(folder/'status.json',dict(completed=len(rows),total=len(cases),errors=errors))
    write_json(folder/'results.json',sorted(rows,key=lambda r:(r['opponent'],r['seed'],r['seat'])))
    if errors:
        raise RuntimeError(f'{len(errors)} matches need retry; see {folder}/status.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', choices=['baseline','train-eval'], required=True)
    parser.add_argument('--local',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--data',type=Path)
    parser.add_argument('--bridge',type=Path,required=True)
    parser.add_argument('--dotnet',type=Path)
    parser.add_argument('--workers',type=int,default=3)
    args = parser.parse_args()
    if args.stage=='train-eval' and not args.data:
        parser.error('--train-eval requires --data')
    args.local, args.output, args.bridge = (p.resolve() for p in (args.local,args.output,args.bridge))
    args.output.mkdir(parents=True,exist_ok=True)
    torch.set_num_threads(1)
    if args.stage=='baseline':
        matches(args,'A',args.local/OLD)
    else:
        checkpoint = fit(args)
        matches(args,'B',checkpoint)


if __name__=='__main__':
    main()
