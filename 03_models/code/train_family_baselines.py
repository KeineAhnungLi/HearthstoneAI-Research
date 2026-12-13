"""Prepare frozen family datasets and train matched specialist baselines."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
from types import SimpleNamespace

from run_burn_mage_transfer import GENERAL, LOCAL, OUT as MAGE, RANKED, prepare_specialist
from train_ranked_policies import read, write


DEFAULT_OUT = LOCAL / 'family-baselines-1124'
FAMILIES = ('mage', 'demonhunter')


def prepare(out):
    ranked = read(RANKED / 'corpus.json')
    mage = read(MAGE / 'frozen-split.json')
    general_split = {g['match_key']: g['split'] for g in mage['general']}
    dh = [dict(g, split=general_split[g['match_key']]) for g in ranked['games']
          if g['class_name'] == 'demonhunter' and g['rank_tier'] == 'top1000']
    ranked_holdout = {g['match_key']: g['split'] for g in ranked['games'] if g['split'] != 'train'}
    for game in dh:
        if ranked_holdout.get(game['match_key'], game['split']) != game['split']:
            raise ValueError('An existing Demon Hunter holdout moved')
    frozen = dict(mage=mage['mage'], mage_deck=mage['mage_deck'], demonhunter=dh,
                  demonhunter_deck=ranked['decks']['demonhunter'])
    reports = read(GENERAL / 'turn-replacements.json')
    out.mkdir(parents=True, exist_ok=True)
    summary = {}
    for family in FAMILIES:
        group, prepared, cleaned = prepare_specialist(frozen, family, reports)
        group['games'] = [{k: v for k, v in g.items() if k != 'rows'} for g in group['games']]
        with gzip.open(out / f'{family}.json.gz', 'wt', encoding='utf-8', compresslevel=3) as file:
            json.dump(dict(group=group, prepared=prepared), file, ensure_ascii=False)
        summary[family] = dict(matches=Counter(g['split'] for g in group['games']),
                               decisions={s: len(r) for s, r in prepared[0].items()}, cleaning=cleaned)
    write(out / 'dataset-summary.json', summary)
    print(summary, flush=True)


def fit(out, device):
    import torch
    from train_deck_policy import train_one

    torch.set_num_threads(4)
    template = MAGE / 'general/models/all-standard-shared/best.pt'
    for family in FAMILIES:
        with gzip.open(out / f'{family}.json.gz', 'rt', encoding='utf-8') as file:
            payload = json.load(file)
        for seed in (1123, 1124, 1125):
            output = out / 'random' / str(seed)
            if list(output.glob(f'{family}-*/metrics.json')):
                continue
            args = SimpleNamespace(output=output, seed=seed, epochs=24, patience=4,
                                   batch_size=72, device=device)
            train_one(payload['group'], args, prepared=payload['prepared'],
                      architecture_checkpoint=template, learning_rate=.00012)


def evaluate(out, bridge, workers):
    import torch
    from evaluate_blood_dk_field import TOOLS, run

    torch.set_num_threads(1)
    fixed = dict(TOOLS, lethal_fixed_nodes=32, guard_fixed_nodes=32)
    for seed in (1123, 1124, 1125):
        paths = {family: next((out / 'random' / str(seed)).glob(f'{family}-*/best.pt'))
                 for family in FAMILIES}
        paths['deathknight'] = next((LOCAL / 'blood-dk-dev-1124' / 'neural' / 'random' / str(seed))
                                   .glob('deathknight-*/best.pt'))
        for family, opponents in (('mage', ('demonhunter', 'deathknight')),
                                  ('demonhunter', ('deathknight',))):
            field = {other: dict(name=other, path=str(paths[other]), class_name=other, guard=False)
                     for other in opponents}
            run(out / 'arena' / str(seed) / family, workers,
                paired_field=({family: paths[family]}, field, (988103, 988121, 988133)),
                audit=True, tools=fixed, dll=bridge)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('prepare', 'fit', 'evaluate'))
    parser.add_argument('--output', type=Path, default=DEFAULT_OUT)
    parser.add_argument('--device', default='cuda')
    parser.add_argument('--bridge', type=Path)
    parser.add_argument('--workers', type=int, default=6)
    args = parser.parse_args()
    if args.stage == 'prepare':
        prepare(args.output)
    elif args.stage == 'fit':
        fit(args.output, args.device)
    else:
        if not args.bridge:
            parser.error('evaluate requires the fixed-node bridge via --bridge')
        evaluate(args.output, args.bridge, args.workers)
