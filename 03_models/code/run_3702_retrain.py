"""Retrain the historical DH and Blood DK protocols with verified replay inputs."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
from types import SimpleNamespace

from recompile_3702 import LOCAL, read, write


TEMPLATE = LOCAL / 'burn-mage-transfer-1123/general/models/all-standard-shared/best.pt'
OUTPUT = LOCAL / 'retrain-3702-amber'


def jsonl(path):
    if path.is_file():
        with path.open(encoding='utf-8-sig') as stream:
            return [json.loads(line) for line in stream if line.strip()]
    return []


def action_identity(inp, index):
    aliases = {'CS2_034_H1': 'CS2_034', 'HERO_10bp2': 'HERO_10bp'}
    entities = {card['ref']: card for card in inp['context']['entities']}
    action = inp['legal_actions'][index]
    def identity(ref):
        card = entities.get(ref, {})
        cid = card.get('id')
        return aliases.get(cid, cid), card.get('zone'), card.get('owner'), card.get('position')
    return action['kind'], identity(action.get('source')), identity(action.get('target')), action.get('placement')


def verified_dataset(frozen_path, alignment, root, tactical_path):
    from clean_mulligan_dataset import clean_rows
    from train_deck_policy import prepare
    from train_general_policy import compact

    frozen = read(frozen_path)
    tactical = read(tactical_path)
    summary = {}
    for family, model in frozen['models'].items():
        prior = read(Path(model['original_manifest']))
        sources = {g['replay_id']: g for split in prior['splits'].values() for g in split['sources']}
        games, counters = [], {}
        for split, cohort in model['partitions'].items():
            counts = counters.setdefault(split, Counter())
            choices = {}
            for row in jsonl(alignment/f'{family}-{split}-discover.jsonl'):
                choices.setdefault(row['replay_id'], []).append(row)
            for item in cohort:
                rid = item['replay_id']
                report = read(alignment/'replays'/rid/'alignment.json')
                if report['sha256'] != item['source_sha256']:
                    raise ValueError(f'Verification replay drift: {rid}')
                with gzip.open(alignment/'replays'/rid/'policy-decisions.json.gz', 'rt', encoding='utf-8') as stream:
                    engine = json.load(stream)
                source = sources[rid]
                native = read(LOCAL/'replays'/f'{rid}.ssr.json')
                observed, _ = clean_rows(jsonl(Path(item['samples_path'])), native)
                by_event = {r['event']: r for r in engine}
                rejected = set()
                if split == 'train':
                    audited = tactical[rid]
                    rejected.update((r['epoch'], r['turn']) for r in audited['rejected'])
                    counts.update({f'tactical:{name}': value for name, value in audited['coverage'].items()})
                counts['rejected_turns'] += len(rejected)
                known_discover = {r['answer_event'] for r in choices.get(rid, ())}
                verified_choices = {r['answer_event'] for r in report['choices'] if 'target' in r and 'answer_event' in r}
                verified_mulling = []
                for row in observed:
                    if (row['input']['context']['phase'] == 'mulligan'
                            and row['meta'].get('label_evidence', {}).get('zone_returns_verified')):
                        verified_mulling.append(row)
                counts['mulligan'] += len(verified_mulling)
                assembled = verified_mulling
                used = set()
                normal = [r for r in observed if r['input']['context']['phase'] == 'action']
                for index, row in enumerate(normal):
                    label = row['transition']['label_event']
                    meta = row['meta']
                    cut = meta['context_cutoff_event']
                    if (meta['observation_epoch'], meta['turn']) in rejected:
                        counts['excluded_tactical'] += 1
                        continue
                    next_cut = normal[index + 1]['meta']['context_cutoff_event'] if index + 1 < len(normal) else label + 24
                    sample = by_event.get(label)
                    if sample is None:
                        actual = action_identity(row['input'], row['target']['action_index'])
                        compatible = [r for r in engine if cut < r['event'] <= min(next_cut, label + 24)
                                      and (r['epoch'], r['turn']) == (meta['observation_epoch'], meta['turn'])
                                      and action_identity(r['input'], r['action_index']) == actual]
                        sample = compatible[0] if len(compatible) == 1 else None
                    if sample is None or sample['event'] in used:
                        counts['missing_verified_label'] += 1
                        continue
                    used.add(sample['event'])
                    inp = sample['input']
                    inp['context']['history'] = row['input']['context'].get('history', [])
                    assembled.append(dict(row, input=inp, target={'action_index':sample['action_index']},
                                          meta=dict(meta, candidate_source='verified_solostone')))
                    counts['engine_action'] += 1
                for row in observed:
                    if row['input']['context']['phase'] != 'choice':
                        continue
                    answer = row['transition']['label_event']
                    meta = row['meta']
                    if (answer not in known_discover and answer in verified_choices
                            and (meta['observation_epoch'], meta['turn']) not in rejected):
                        assembled.append(row)
                        counts['native_other_choice'] += 1
                for sample in choices.get(rid, ()):
                    if sample.get('context_issues') or (sample['epoch'], sample['input']['context']['turn']) in rejected:
                        continue
                    assembled.append(dict(input=sample['input'], target=sample['target'],
                        meta=dict(training_scope='standard', decision_id=f"{rid}:{sample['event']}:discover")))
                    counts['native_discover'] += 1
                game = dict(source, **{k:v for k,v in item.items() if k != 'samples_path'}, split=split)
                game['samples_path'] = item['samples_path']
                game['rows'] = [compact(row) for row in assembled]
                games.append(game)
        card_class = 'deathknight' if family == 'blood_dk' else family
        old_ckpt = (LOCAL/'blood-dk-transfer-1123/sft/deathknight-55d4ff1e9e4f/best.pt' if family=='blood_dk'
                    else LOCAL/'family-baselines-1124/random/1123/demonhunter-33b9e1385a35/best.pt')
        import torch
        deck = torch.load(old_ckpt, map_location='cpu', weights_only=True)['deck']
        group = dict(class_name=card_class, fingerprint=deck['fingerprint'], cards=deck['cards'],
                     rank_cohort=deck.get('rank_cohort','top1000'), games=games)
        keys = {split:sorted({g['match_key'] for g in games if g['split']==split})
                for split in ('train','validation','test')}
        prepared = prepare(group, 1123, fixed_partitions=keys)
        group['games'] = [{k:v for k,v in g.items() if k!='rows'} for g in games]
        with gzip.open(root/f'{family}-verified.json.gz', 'wt', encoding='utf-8', compresslevel=3) as stream:
            json.dump(dict(group=group, prepared=prepared),stream,ensure_ascii=False)
        summary[family] = dict(decisions={s:len(rows) for s, rows in prepared[0].items()},
                               independent_matches={s:len(keys[s]) for s in keys}, labels=counters)
    write(root/'dataset-summary.json', summary)
    print(summary, flush=True)


def fit(root, workers, *, seed=1123, output=None):
    import torch
    from train_deck_policy import train_one

    torch.set_num_threads(workers)
    output = output or root
    paths = {}
    for family in ('demonhunter','blood_dk'):
        with gzip.open(root/f'{family}-verified.json.gz','rt',encoding='utf-8') as stream:
            payload=json.load(stream)
        group=payload['group']
        out=output/'imitation'/family
        ckpt=out/f"{group['class_name']}-{group['fingerprint']}"/'best.pt'
        if not (ckpt.parent/'metrics.json').exists():
            dh=family=='demonhunter'
            args=SimpleNamespace(output=out, seed=seed, epochs=24 if dh else 6, patience=4 if dh else 12,
                                 batch_size=72, device='cuda' if dh else 'cpu')
            choice={'architecture_checkpoint' if dh else 'initial_checkpoint':TEMPLATE}
            train_one(group, args, prepared=payload['prepared'], learning_rate=.00012, **choice)
        if not ckpt.exists():
            raise FileNotFoundError(ckpt)
        paths[family]=str(ckpt)
    write(output/'imitation-checkpoints.json',paths)
    return {name:Path(path) for name,path in paths.items()}


def ppo(root, bridge, paths, workers, budget, *, retry_only_previous_source=None):
    import torch
    from burn_mage_transfer_ppo import train_ppo as train_dk
    from dh_scale_ppo import train as train_dh
    from dh_scale_trial import TRAIN
    torch.manual_seed(1123)
    dk = train_dk(root/'ppo'/'blood_dk', paths['blood_dk'], bridge, 4, train_seed=743230)
    out = root/'ppo'/'demonhunter'
    for count in (128, 1024, 4096):
        if count > budget:
            break
        arguments = dict(checkpoint=paths['demonhunter'], bridge=bridge, opponent=TRAIN,
                         output=out, games=count, rollout_batch=32, workers=workers, minibatch=48,
                         max_steps=750, device='cuda', seed=17301000, epochs=2, lr=3e-5,
                         critic_lr=3e-4, reference_kl=.02, entropy=.003, gae_lambda=.95)
        train_dh(SimpleNamespace(**arguments), retry_only_previous_source=retry_only_previous_source)
    return dict(blood_dk=dk, demonhunter={'terminal_ppo':out/f'policy-{budget}.pt'})


def evaluate(root, bridge, paths, updates, workers):
    from backend import Bridge
    from burn_mage_transfer_ppo import DK
    from deck_policy import PolicyRunner
    from dh_scale_ppo import TOOLS
    tools = {k:v for k,v in TOOLS.items() if k!='auto_rank_tools'}
    from dh_scale_trial import BLIND, TRAIN
    from evaluate_blood_dk_field import run
    from play_burn_mage import deck_spec
    from recompile_3702 import RULESET

    probe = Bridge(bridge)
    try:
        decks = [deck_spec(PolicyRunner(path))[0] for path in (TRAIN['mirror'], DK)]
        active = probe.send({'command': 'new', 'seed': 3702, 'decks': decks}).get('ruleset')
        if active != RULESET:
            raise RuntimeError(f'Expected {RULESET} for paired evaluation, got {active}')
    finally:
        probe.close()

    def opponent(path, cls):
        return dict(name=cls, path=str(path), class_name=cls, guard=False)
    field = {name:opponent(path, {'mage':'mage','mirror':'demonhunter','blood':'deathknight'}[name])
             for name,path in BLIND.items()}
    for family, old in (('demonhunter',TRAIN['mirror']),('blood_dk',DK)):
        if family not in updates:
            continue
        models = dict(old=old, new_imitation=paths[family], **updates[family])
        run(root/'evaluation'/family, workers,
            paired_field=(models, field, (29370201,29370219,29370239,29370271)),
            audit=True, tools=tools, dll=bridge)
        deck_class = 'demonhunter' if family == 'demonhunter' else 'deathknight'
        run(root/'evaluation_direct'/family, workers,
            paired_field=(models, {'historical': opponent(old, deck_class)},
                          (29370201,29370219,29370239,29370271)),
            audit=True, tools=tools, dll=bridge)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=OUTPUT)
    p.add_argument('--bridge',type=Path,required=True)
    p.add_argument('--alignment',type=Path)
    p.add_argument('--frozen-manifest',type=Path)
    p.add_argument('--tactical-audit',type=Path)
    p.add_argument('--retry-only-previous-source', help='Explicitly permit an audited retry-only source change')
    p.add_argument('--workers',type=int,default=6)
    p.add_argument('--dh-budget',type=int,choices=(128,1024,4096),default=4096)
    p.add_argument('--stage',choices=('imitation','ppo','all'),default='all')
    a=p.parse_args()
    if not (a.root/'dataset-summary.json').exists():
        if a.tactical_audit is None:
            p.error('--tactical-audit is required when creating the training dataset')
        verified_dataset(a.frozen_manifest or a.root/'frozen.json', a.alignment or a.root/'recompiled',
                         a.root, a.tactical_audit)
    paths=fit(a.root,a.workers)
    if a.stage in ('ppo','all'):
        arms=ppo(a.root,a.bridge,paths,a.workers,a.dh_budget,
                 retry_only_previous_source=a.retry_only_previous_source)
        if a.stage=='all':
            evaluate(a.root,a.bridge,paths,arms,a.workers)
