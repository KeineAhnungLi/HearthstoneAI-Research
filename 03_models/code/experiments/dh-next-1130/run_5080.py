"""Run the registered DH consequence comparison from the 5080 repo checkout."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import msvcrt
from pathlib import Path
import sys
from types import SimpleNamespace

STAGE = Path(__file__).resolve().parent
ROOT = Path.cwd().resolve()
sys.path[:0] = [str(STAGE / 'code'), str(ROOT), str(ROOT.parent)]
import torch
import dh_scale_ppo as ppo
from deck_policy import PolicyRunner
from dh_scale_trial import TRAIN
from evaluate_blood_dk_field import run as evaluate

TRAIN_SEED = 47261130
EVAL_SEEDS = tuple(range(71680003, 71680043))
TOTAL = 10016
SOURCE = ROOT / 'local/retrain-3702-amber-visible'
OLD = ROOT / 'local/blood-dk-next-1129'
BRIDGE = STAGE / 'engine/Bridge.dll'
DISABLED = dict(lethal=False, opponent_lethal=False, turn_safety=False,
                opponent_turn_safety=False, prevent_early_end=False,
                opponent_prevent_early_end=False, auto_rank_tools=False)
CLASSES = dict(burn_mage='mage', blood_dk='deathknight', void_dh='demonhunter',
               old_specialist='deathknight')


def read(path):
    return json.loads(path.read_text('utf-8-sig'))


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def register():
    frozen = read(STAGE / 'freeze.json')
    for relative, expected in frozen['files'].items():
        if digest(STAGE / relative) != expected:
            raise ValueError(f'Frozen file differs: {relative}')
    train = dict(TRAIN)
    copies = read(SOURCE / 'seeds-1124-1125/1124/imitation-checkpoints.json')
    for family in ('demonhunter', 'blood_dk'):
        train[family + '_replica1124'] = Path(copies[family])
    old = read(OLD / 'short-b/protocol.json')
    hashes = {name: digest(p) for name,p in train.items()}
    if list(train) != old['opponent_order'] or hashes != old['opponents']:
        raise ValueError('Six training opponents differ from the registered pool')
    field = {n: Path(p) for n,p in read(OLD / 'paired-verify-panel.json')['paths'].items()}
    eval_hashes = {n:digest(p) for n,p in field.items()}
    if eval_hashes != frozen['eval_hashes'] or set(hashes.values()) & set(eval_hashes.values()):
        raise ValueError('Evaluation opponents differ or overlap training opponents')
    trained_split = SOURCE / 'imitation/demonhunter/demonhunter-33b9e1385a35/split-manifest.json'
    if digest(trained_split) != frozen['split_hash']:
        raise ValueError('DH split manifest differs')
    base = STAGE / 'initial'
    original = PolicyRunner(base / 'bc.pt')
    for arm,mode in [('a','control'), ('b','enabled')]:
        start = PolicyRunner(base / (arm + '.pt'))
        if (not start.supports_mulligan or start.deck != original.deck or
                start.deck['fingerprint'] != '33b9e1385a35' or start.deck['class_name'] != 'demonhunter'
                or start.model.consequences != mode):
            raise ValueError(f'Unexpected starting policy: {arm}')
        states = start.model.state_dict()
        if any(not torch.equal(value, states[key]) for key,value in original.model.state_dict().items()):
            raise ValueError('Initial BC weights differ')
        if states['consequence_score.weight'].count_nonzero().item():
            raise ValueError('Expected zero initial consequence head')
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA unavailable')
    registration = dict(family='demonhunter-33b9e1385a35', inputs=frozen, training_seed=TRAIN_SEED,
                        evaluation_seeds=EVAL_SEEDS, games_per_arm=TOTAL, workers=8, tools=DISABLED,
                        train_opponents=hashes, evaluation_opponents=eval_hashes, device=torch.cuda.get_device_name(0))
    saved = STAGE / 'protocol.json'
    if saved.exists() and read(saved) != json.loads(json.dumps(registration)):
        raise ValueError('A different comparison already occupies this directory')
    ppo.write_json(saved, registration)
    return train, field


def verify_terminals(out, amount):
    outcomes = Counter()
    substitutions = 0
    for stop in range(32,amount+1,32):
        receipt = read(out / f'update-{stop:06d}.json')
        games = receipt['games']
        if [g['ordinal'] for g in games] != list(range(stop-32,stop)):
            raise ValueError(f'Unexpected or missing ordinals ending at {stop}')
        for game in games:
            if game['outcome'] not in ppo.REWARD:
                raise ValueError('Nonterminal result')
            outcomes[game['outcome']] += 1
        substitutions += receipt['discarded_engine_faults']
    return dict(valid=sum(outcomes.values()), outcomes=dict(outcomes), replaced_seeds=substitutions)


def train_arm(arm, count, opponents):
    ppo.TOOLS.update(DISABLED)
    out = STAGE / ('ppo-' + arm)
    args = SimpleNamespace(checkpoint=STAGE / 'initial' / (arm + '.pt'), bridge=BRIDGE,
        opponent=opponents, output=out, games=count, rollout_batch=32, workers=8, minibatch=48,
        max_steps=900, device='cuda', seed=TRAIN_SEED, epochs=2, lr=3e-5, critic_lr=3e-4,
        reference_kl=.02, entropy=.003, gae_lambda=.95)
    ppo.train(args)
    return verify_terminals(out, count)


def main():
    args = argparse.ArgumentParser()
    args.add_argument('--preflight', action='store_true')
    options = args.parse_args()
    torch.set_num_threads(1)
    with (STAGE / 'driver.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        opponents, field = register()
        print('preflight passed', flush=True)
        if options.preflight:
            return
        for count in (256,TOTAL):
            for arm in ('a','b'):
                result = train_arm(arm,count,opponents)
                ppo.write_json(STAGE / f'completed-{arm}-{count}.json',result)
        models = {'old':STAGE/'initial/bc.pt', **{k: STAGE/f'ppo-{k}'/f'policy-{TOTAL}.pt' for k in ('a','b')}}
        panel = {n:dict(name=n,path=str(p),class_name=CLASSES[n],guard=False) for n,p in field.items()}
        switches = {k:v for k,v in DISABLED.items() if k not in ('auto_rank_tools','opponent_prevent_early_end')}
        evaluate(STAGE/'evaluation',8,paired_field=(models,panel,EVAL_SEEDS),tools=switches,dll=BRIDGE)
        results = read(STAGE/'evaluation/results.json')
        if results['common_seed_blocks'] != 160:
            raise RuntimeError('Incomplete paired evaluation; inspect recorded failures')
        ppo.write_json(STAGE/'completed.json',dict(results=results['results'], games_per_model=320))


if __name__ == '__main__':
    main()
