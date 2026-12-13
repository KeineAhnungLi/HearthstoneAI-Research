"""Summarize immutable per-replay recompilation reports and extract attachment flags."""
import argparse
from collections import Counter
import json
from pathlib import Path

from recompile_3702 import FROZEN, read, write


def run(folder):
    frozen = read(FROZEN)
    counts = {}
    all_training, all_holdout = set(), set()
    attachment_flags = {}
    for family, model in frozen['models'].items():
        for split, sources in model['partitions'].items():
            key = f'{family}-{split}'
            counts[key] = stats = Counter()
            sample_path = folder / f'{key}-discover.jsonl'
            samples = [json.loads(line) for line in sample_path.read_text('utf-8').splitlines()] if sample_path.exists() else []
            assert len(samples) == len({(s['replay_id'], s['epoch'], s['event'], s['player']) for s in samples})
            assert all(s['family'] == family and s['partition'] == split for s in samples)
            eligible = {row['replay_id']: row['match_key'] for row in sources}
            for sample in samples:
                assert eligible[sample['replay_id']] == sample['match_key']
                inp = sample['input']
                cards = {c['ref']: c for c in inp['context']['entities']}
                actions = inp['legal_actions']
                assert len(inp['context']['offers']) == len(actions) >= 2
                assert all(cards[ref]['id'] for ref in inp['context']['offers'])
                assert 0 <= sample['target']['action_index'] < len(actions)
            stats['discover_samples'] = len(samples)
            for source in sources:
                rid = source['replay_id']
                (all_training if split == 'train' else all_holdout).add(source['match_key'])
                report_path = folder/'replays'/rid/'alignment.json'
                if not report_path.exists():
                    stats['missing_reports'] += 1
                    continue
                report = read(report_path)
                assert report['sha256'] == source['source_sha256']
                stats['replays'] += 1
                stats['root_actions'] += report['actions']
                stats['discover_breakpoints'] += sum(c['discover'] for c in report['choices'])
                stats['other_choice_breakpoints'] += sum(not c['discover'] for c in report['choices'])
                flags = []
                for step in report['steps']:
                    stats['action_' + step['status']] += 1
                    stats['candidate_' + step.get('candidate_status', 'unchecked')] += 1
                    if step.get('attachment_differences'):
                        flags.append(dict(event=step['event'], position=step['status'],
                                          differences=step['attachment_differences']))
                stats['action_unreached'] += report['actions'] - len(report['steps'])
                for segment in report['segments']:
                    stats['segment_'+segment['status']] += 1
                    issues = [issue for issue in segment.get('limitations', ()) if issue.startswith('attachment_')]
                    if issues:
                        flags.append(dict(event=segment['start'], position=segment['status'], limitations=issues))
                if flags:
                    stats['replays_with_attachment_flags'] += 1
                    attachment_flags[rid] = flags
    assert not all_training & all_holdout
    attachment_counts = Counter()
    for flags in attachment_flags.values():
        for flag in flags:
            attachment_counts.update({issue.rsplit(':', 1)[-1] for issue in flag.get('limitations', ())})
    write(folder/'attachment-issues.json', dict(replays=len(attachment_flags),
          identifier_counts_by_restore_point=attachment_counts, details=attachment_flags))
    write(folder/'acceptance.json', dict(partitions=counts, frozen_train_matches=len(all_training),
          frozen_holdout_matches=len(all_holdout), overlap=0))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    run(parser.parse_args().folder)
