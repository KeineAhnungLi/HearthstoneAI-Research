"""Re-export verified Firestone decisions into an independent training input."""

import argparse
import json
from pathlib import Path

from replay_training import ROOT, export


def verify_choices(artifact):
    if artifact['source'].get('provider') != 'firestone':
        return []
    recorder = artifact['source'].get('decisionPlayerId')
    verified = []
    events = artifact['events']
    for offer_event, answer_event in zip(events, events[1:]):
        if (offer_event['op'], answer_event['op']) != ('entity_choices', 'entities_chosen'):
            continue
        offer, answer = offer_event['control'], answer_event['control']
        if (offer.get('issues') != ['firestone_choice_pairing_not_verified']
                or offer['choiceType'] != 2 or offer['playerId'] != recorder
                or offer['countMin'] != 1 or offer['countMax'] != 1):
            continue
        candidates = offer['entities']
        selected = answer['entities']
        left = offer_event['raw']['attributes']
        right = answer_event['raw']['attributes']
        if (answer['choiceId'] != offer['choiceId'] or answer['playerId'] != recorder
                or answer['choiceType'] != 2 or not left.get('playerID')
                or left['playerID'] != right.get('playerID')
                or right.get('count') != '1'
                or len(candidates) < 2 or len(set(candidates)) != len(candidates)
                or len(selected) != 1 or selected[0] not in candidates
                or selected[0] in offer.get('unchoosable', [])):
            continue
        evidence = {'label_method': 'firestone_adjacent_single_choice_same_native_player',
                    'offer_event': offer_event['index'], 'answer_event': answer_event['index']}
        offer['issues'] = []
        offer['verifiedChoiceEvidence'] = evidence
        verified.append(evidence)
    return verified


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('index', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    entries = json.loads(args.index.read_text('utf-8'))['replays']
    repairs = []
    for entry in entries:
        if entry.get('provider') != 'firestone':
            continue
        rid = entry['replay_id']
        path = ROOT / 'local' / 'replays' / f'{rid}.ssr.json'
        artifact = json.loads(path.read_text('utf-8'))
        verified = verify_choices(artifact)
        if not verified:
            continue
        folder = args.output / rid
        export(rid, folder, artifact=artifact)
        # Keep the baseline rows, then append only newly verified choice decisions.
        old = Path(entry['samples_path']).read_text('utf-8').splitlines()
        seen = {json.loads(line)['meta']['decision_id'] for line in old}
        added = []
        for line in (folder / 'samples.jsonl').read_text('utf-8').splitlines():
            row = json.loads(line)
            meta = row['meta']
            if (meta['decision_id'] in seen
                    or meta['label_evidence'].get('label_method') != 'firestone_adjacent_single_choice_same_native_player'
                    or row['input']['context']['phase'] != 'choice'
                    or not all(card['identityKnown'] for card in row['input']['context']['entities']
                               if card['zone'] == 'offer')):
                continue
            meta.update(training_scope='standard', provider='firestone', played_at=entry['played_at'])
            added.append(json.dumps(row, ensure_ascii=False))
        if added:
            merged = folder / 'samples-with-verified-choices.jsonl'
            merged.write_text('\n'.join(old + added) + '\n', 'utf-8')
            entry.update(samples_path=str(merged.resolve()), samples=len(old) + len(added))
        repairs.append({'replay_id': rid, 'verified_packets': verified, 'added': len(added)})
    result = {'replays': entries, 'choice_repairs': repairs}
    (args.output / 'index.json').write_text(json.dumps(result, indent=2) + '\n', 'utf-8')
    print(json.dumps({'repair_views': len(repairs), 'added_choices': sum(row['added'] for row in repairs)}))


if __name__ == '__main__':
    main()
