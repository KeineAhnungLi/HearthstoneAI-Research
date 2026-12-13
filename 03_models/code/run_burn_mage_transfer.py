"""Run isolated standard pretraining and top-1000 burn Mage adaptation."""
import argparse
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from train_general_policy import compact, fit as fit_general
from train_ranked_policies import LOCAL, read, rows, write


GENERAL = LOCAL / 'general-policy-1122'
RANKED = LOCAL / 'ranked-policies-1122'
OUT = LOCAL / 'burn-mage-transfer-1123'
DK_OUT = LOCAL / 'blood-dk-transfer-1123'


def freeze(out, card_class='mage'):
    path = out / 'frozen-split.json'
    if path.exists():
        return read(path)
    general = read(GENERAL / 'corpus.json')['games']
    ranked = read(RANKED / 'corpus.json')
    by_match = {}
    for game in general:
        match, split = game['match_key'], game['split']
        if by_match.setdefault(match, split) != split:
            raise ValueError('An original match crosses the frozen general partitions')
    specialists = [dict(g, split=by_match[g['match_key']]) for g in ranked['games']
                   if g['class_name'] == card_class and g['rank_tier'] == 'top1000']
    for original in ranked['games']:
        if original['class_name'] == card_class and original['rank_tier'] == 'top1000':
            if original['split'] != 'train' and by_match[original['match_key']] != original['split']:
                raise ValueError('Existing specialist holdout changed partition')
    manifest = dict(general=general, general_matches=dict(Counter(by_match.values())))
    manifest.update({card_class:specialists, f'{card_class}_deck':ranked['decks'][card_class],
                     f'{card_class}_matches':dict(Counter(g['split'] for g in specialists))})
    write(path, manifest)
    return manifest


def train(out, threads, *, card_class='mage', general_output=None):
    import torch
    from train_deck_policy import train_one

    frozen = freeze(out, card_class)
    print('frozen', frozen['general_matches'], frozen[f'{card_class}_matches'], flush=True)
    general_output = general_output if general_output is not None else out / 'general'
    reports = read(GENERAL / 'turn-replacements.json')
    if not (general_output / 'results.json').exists():
        general_output.mkdir(parents=True, exist_ok=True)
        fit_general(frozen['general'], reports, general_output, epochs=2, threads=threads)
    checkpoint = general_output / 'models/all-standard-shared/best.pt'
    manifest = read(checkpoint.parent / 'split-manifest.json')
    base_train = {g['match_key'] for g in manifest['splits']['train']['sources']}
    holdout = {g['match_key'] for g in frozen[card_class] if g['split'] != 'train'}
    if base_train & holdout:
        raise ValueError('Earlier shared checkpoint was trained on the specialist holdout')
    deck = frozen[f'{card_class}_deck']
    dest = out / 'sft'
    status = dest / f"{card_class}-{deck['fingerprint']}/metrics.json"
    if status.exists():
        return Path(read(status)['checkpoint'])

    group, prepared, cleaned = prepare_specialist(frozen, card_class, reports)
    write(dest / 'cleaning-summary.json', dict(cleaned))
    torch.set_num_threads(threads)
    result = train_one(group, SimpleNamespace(output=dest, seed=1123, epochs=6, batch_size=72, device='cpu'),
                       prepared=prepared, initial_checkpoint=checkpoint, learning_rate=0.00012)
    return Path(result['checkpoint'])


def prepare_specialist(frozen, card_class, reports):
    from clean_mulligan_dataset import clean_rows
    from ranked_replay_clean import decision_turn
    from train_deck_policy import digest, prepare

    deck = frozen[f'{card_class}_deck']
    games = []
    cleaned = Counter()
    for source in frozen[card_class]:
        rid = source['replay_id']
        data = rows(source['samples_path'])
        if any(r['input']['context']['phase'] == 'mulligan' and
               not r['meta'].get('label_evidence', {}).get('zone_returns_verified') for r in data):
            data, _ = clean_rows(data, read(LOCAL / 'replays' / f'{rid}.ssr.json'))
        if source['split'] == 'train':
            audit = read(RANKED / 'audit' / f'{rid}.json')
            if audit['sample_sha256'] != digest(source['samples_path']):
                raise ValueError(f'Changed audited sample source {rid}')
            removed = {(r['epoch'], r['turn']) for r in audit['rejected']}
            repair = reports.get(rid, {})
            removed.update(map(tuple, repair.get('excluded', [])))
            kept = [r for r in data if r['input']['context']['phase'] == 'mulligan'
                    or decision_turn(r) not in removed]
            cleaned['removed_decisions'] += len(data) - len(kept)
            replacements = repair.get('replacement', [])
            cleaned['verified_replacement_decisions'] += len(replacements)
            data = kept + replacements
        games.append(dict(source, rows=[compact(r) for r in data]))
    group = dict(class_name=card_class, fingerprint=deck['fingerprint'], cards=deck['cards'],
                 rank_cohort='top1000', games=games)
    partitions = {s: sorted({g['match_key'] for g in games if g['split'] == s})
                  for s in ('train', 'validation', 'test')}
    prepared = prepare(group, 1123, fixed_partitions=partitions)
    return group, prepared, cleaned


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--threads', type=int, default=8)
    parser.add_argument('--class', dest='card_class', choices=('mage','deathknight'), default='mage')
    parser.add_argument('--shared-run', type=Path, help='Reuse this run directory’s shared checkpoint')
    args = parser.parse_args()
    is_dk = args.card_class == 'deathknight'
    target = args.output or (DK_OUT if is_dk else OUT)
    shared = args.shared_run or (OUT if is_dk else None)
    train(target.resolve(), args.threads, card_class=args.card_class,
          general_output=shared.resolve()/'general' if shared else None)
