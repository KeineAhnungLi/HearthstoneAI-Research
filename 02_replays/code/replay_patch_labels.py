"""Recompute a separate set of post-balance replay labels."""
import argparse
from collections import Counter
import json
from pathlib import Path

import torch

from ai_contract import canonical_engine_action
from dh_search_pilot import MODEL
from dh_tempo import OPPONENTS
from lethal_replay import ROOT, SupportDirectory, prepare
from play_burn_mage import Bridge, PolicyRunner, deck_spec
from replay_engine import semantic

LOCAL = ROOT / 'local'
PATCH_BRIDGE = LOCAL / 'balance-3702-focus-v2/bridge/Bridge.dll'
RULESET = '37.0.2-focus-v2'
UNPATCHED = {'CAP_405', 'BE_085', 'DINO_402', 'TIME_030', 'TLC_817', 'BE_553',
             'BE_552', 'BE_222', 'CATA_581', 'BE_721', 'BE_722'}


def read(path):
    return json.loads(path.read_text('utf-8-sig'))


def select(index, limit):
    torch.set_num_threads(1)
    families = {cls: Counter({c['id']: c['count'] for c in deck_spec(PolicyRunner(model))[1]})
                for cls, model in (('demonhunter', MODEL), ('deathknight', OPPONENTS['blood']))}
    taken = Counter()
    rows = sorted(read(index)['replays'], key=lambda r: (r.get('played_at') or '', r['replay_id']), reverse=True)
    for row in rows:
        rid, cls = row['replay_id'], row['class_name']
        if (cls not in families or taken[cls] >= limit or not row.get('samples_path')
                or not '2026-11-04' <= (row.get('played_at') or '')[:10] < '2026-11-26'):
            continue
        folder = Path(row['samples_path']).parent
        source = LOCAL / 'replays' / (rid + '.ssr.json')
        info = LOCAL / 'replay-batch' / rid / 'summary.json'
        tree = folder / 'decision-tree.json'
        if not (tree.exists() and source.exists() and info.exists()):
            continue
        deck = read(info).get('recordedDeck') or []
        if sum((families[cls] & Counter({c['cardId']: c['count'] for c in deck})).values()) < 24:
            continue
        samples = {}
        for line in Path(row['samples_path']).open(encoding='utf-8'):
            sample = json.loads(line)
            c = sample['input']['context']
            if c['phase'] != 'action' or c['activeSide'] != 'self' or c['players'][0]['mana'] < 2:
                continue
            hero = next((e for e in c['entities'] if e['ref'] == c['players'][1]['hero']), {})
            if isinstance(hero.get('health'), int):
                samples.setdefault(c['turn'], (hero['health'] + (hero.get('armor') or 0), sample))
        if samples:
            taken[cls] += 1
            nodes = {n['id']: n for n in read(tree)['nodes']}
            artifact = read(source)
            for _, sample in sorted(samples.values(), key=lambda item: item[0])[:2]:
                yield cls, folder, artifact, deck, sample, nodes.get(sample['meta']['decision_id'])


def refresh(bridge, aliases, item, offline):
    cls, folder, artifact, deck, sample, node = item
    meta = sample['meta']
    row = {k: meta.get(k) for k in ('decision_id', 'replay_id', 'turn', 'played_at', 'client_version')}
    row.update(ruleset=RULESET, class_name=cls, candidate_status='blocked')
    selected = next((e['native_action'] for e in node['edges'] if e.get('selected')), None) if node else None
    if selected is None:
        return dict(row, restriction='no_recorded_selected_action')
    cutoff = meta['context_cutoff_event']
    changed = {e.get('cardId') for e in artifact['events'] if e['index'] <= cutoff} & UNPATCHED
    if changed:
        return dict(row, restriction='earlier_unpatched_card', unpatched=sorted(changed))
    cp = prepare(read(folder / meta['checkpoint']), artifact, deck, cutoff, meta['player'], aliases)
    state = bridge.send(dict(command='ai_restore', checkpoint=cp, seed=1119))
    if state.get('ruleset') != RULESET:
        raise RuntimeError('Wrong ruleset for replay label export.')
    row['restore'] = state['restore']
    if not state['restore']['ready']:
        return dict(row, restriction='restore_limited')
    context = sample['input']['context']
    cards = {c['ref']: c for c in context['entities']}
    own, enemy = sorted(state['players'], key=lambda p: p['entity'] != state['current'])
    for before, after in zip(context['players'], (own, enemy)):
        hero = cards[before['hero']]
        if (hero['health'], hero.get('armor') or 0) != (after['hero']['health'], after['hero']['armor']):
            return dict(row, restriction='visible_hero_mismatch')
    if context['players'][0]['mana'] != own['mana']:
        return dict(row, restriction='visible_mana_mismatch')
    mapping = state['restore'].get('entityMap') or {}
    mapped = {k: mapping.get(str(v), v) if k in ('source', 'target') else v for k, v in selected.items()}
    actions = [canonical_engine_action(a) for a in state['actions']]
    matches = [i for i, a in enumerate(actions) if semantic(a) == semantic(mapped)]
    row.update(candidate_status='aligned' if len(matches) == 1 else 'native_selection_unmatched',
               original_candidates=len(sample['input']['legal_actions']), actions=actions,
               recorded_selection=selected, target_index=matches[0] if len(matches) == 1 else None)
    lethal_request = dict(command='ai_lethal', maxMs=2000, fixedNodes=96, maxNodes=96,
                          maxChance=12, maxDepth=12,
                          knownRemainingDeck=cp['lethalEvidence']['remainingDeckKnown'])
    row['lethal'] = bridge.send(lethal_request)
    if offline is not None and len(matches) == 1:
        job = dict(decision_id=row['decision_id'], ruleset=RULESET, checkpoint=cp, lethal=lethal_request)
        offline.write(json.dumps(job, ensure_ascii=False) + '\n')
        offline.flush()
    return row


def run(index, output, limit, bridge_path):
    output.mkdir(parents=True, exist_ok=False)
    statuses, lethals, classes = Counter(), Counter(), Counter()
    cards = SupportDirectory().cards
    aliases = {cid: base for base in ('GAME_005', 'CS2_101t') for cid, card in cards.items()
               if all(card.get(k) == cards[base].get(k) for k in ('name', 'text', 'type', 'cost', 'attack', 'health'))}
    bridge = Bridge(bridge_path, timeout=75)
    try:
        with ((output / 'labels.jsonl').open('w', encoding='utf-8') as stream,
              (output / 'offline-jobs.jsonl').open('w', encoding='utf-8') as jobs):
            for item in select(index, limit):
                try:
                    record = refresh(bridge, aliases, item, jobs)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    record = dict(decision_id=item[4]['meta']['decision_id'], ruleset=RULESET,
                                  candidate_status='error', restriction=str(exc))
                statuses[record.get('restriction', record['candidate_status'])] += 1
                if 'lethal' in record:
                    lethals[record['lethal']['status']] += 1
                classes[item[0]] += 1
                stream.write(json.dumps(record, ensure_ascii=False) + '\n')
                stream.flush()
    finally:
        bridge.close()
    summary = dict(ruleset=RULESET, boards=dict(classes), candidates=dict(statuses), lethal=dict(lethals))
    (output / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--index', type=Path, default=LOCAL / 'training-overnight-all-1119/standard-dataset-index.json')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--limit-per-class', type=int, default=6)
    parser.add_argument('--bridge', type=Path, default=PATCH_BRIDGE)
    args = parser.parse_args()
    run(args.index, args.output, args.limit_per_class, args.bridge)
