"""Attribute each unchecked replay action to the stop that skipped it."""
import argparse
from collections import Counter
from pathlib import Path

from recompile_3702 import read, write


def diagnose(folder):
    entries = {}
    first_groups, all_skipped, first_skipped = Counter(), Counter(), Counter()
    attachment_codes = Counter()
    checked = 0
    for path in sorted((folder/'replays').glob('*/alignment.json')):
        replay = read(path)
        stops = []
        for index, segment in enumerate(replay['segments']):
            low, high = segment['start'], segment['end']
            steps = [s for s in replay['steps'] if (
                s['segment_index'] == index if 'segment_index' in s else low<s['event']<=high)]
            unvisited = segment['total_actions']-len(steps)
            assert unvisited>=0,(replay['replay_id'],low,high)
            reason = segment['status']
            if reason in ('checked','random_cut','opponent_reveal_cut','elise_evidence_cut','spawn_evidence_cut','informant_evidence_cut','verified_prepare_cut'):
                assert unvisited==0,(replay['replay_id'],low,reason)
                continue
            limits = segment.get('limitations', [])
            step = next((s for s in reversed(steps) if s['status']==reason), {})
            group = reason
            if reason=='restore_limited':
                classes = {limit.split(':',1)[0] for limit in limits}
                group += ':history' if 'historical_rule_state' in classes else ':'+','.join(sorted(classes))
                attachment_codes.update({limit.split(':',2)[2] for limit in limits
                                         if limit.startswith('attachment_mapping_missing:')})
            elif reason=='action_unmatched':
                group += ':'+step.get('action',{}).get('kind','unknown')
            elif step.get('differences'):
                group += ':'+step['differences'][0][0].split('.')[-1]
            elif step.get('attachment_differences'):
                d = step['attachment_differences'][0]
                group += ':'+(d['missing'] or d['extra'])[0][0][0]
            stop = dict(event=step.get('event',low), group=group, status=reason,
                        skipped_actions=unvisited, limitations=limits, evidence=step,
                        restore_error=segment.get('error'))
            stops.append(stop)
            all_skipped[reason] += unvisited
        checked += len(replay['steps'])
        if stops:
            first = min(stops,key=lambda x:x['event'])
            first_groups[first['group']] += 1
            first_skipped[first['group']] += first['skipped_actions']
            entries[replay['replay_id']] = first | {'skipped_in_replay':sum(x['skipped_actions'] for x in stops)}
        assert replay['actions']-len(replay['steps'])==sum(x['skipped_actions'] for x in stops),replay['replay_id']
    return dict(first_groups=first_groups, actions_skipped_by_first_group=first_skipped,
                all_skipped_actions_by_stop_status=all_skipped, checked_actions=checked,
                attachment_codes_by_restore_point=attachment_codes, replays=entries)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    write(args.output,diagnose(args.folder))
