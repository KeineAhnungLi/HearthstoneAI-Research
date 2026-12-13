"""Recount aligned actions and list remaining public blockers on the frozen cohort."""
import argparse
from collections import Counter
from pathlib import Path

from recompile_3702 import read, write


def state_area(path):
    fields = path.split('.')
    return fields[1] if len(fields) > 2 else fields[-1]


def triage_group(group):
    if group == 'attachment_only' or group.startswith('restore:attachment'):
        return 'attachment_or_trigger'
    if group.startswith('state:'):
        areas = set(group.split(':', 1)[1].split('+'))
        if 'field' in areas or 'corpses' in areas:
            return 'board_deaths_and_corpses'
        if areas & {'hand', 'handCount', 'deck'}:
            return 'hand_and_deck'
        if areas & {'hero', 'weapon', 'result'}:
            return 'hero_weapon_and_result'
        return 'resources_and_other_public_state'
    return group.split(':', 1)[0]


def recount(folder, overrides=None):
    counts, fields, first_groups, affected_actions = Counter(), Counter(), Counter(), Counter()
    first_by_replay = {}
    for path in sorted((folder / 'replays').glob('*/alignment.json')):
        replay = read(path)
        if overrides and path.parent.name in overrides:
            updated = read(overrides[path.parent.name])
            if updated['sha256'] != replay['sha256']:
                raise ValueError(f'Override changed replay source: {path.parent.name}')
            replay = updated
        steps = replay['steps']
        counts.update(games=1, root_actions=replay['actions'], unreached=replay['actions']-len(steps))
        counts.update(step['status'] for step in steps)
        counts['candidate_list_disagreements'] += sum(s.get('candidate_status') == 'difference' for s in steps)
        counts['games_with_observed_mismatch'] += any(s['status'] in ('before_difference', 'after_difference') for s in steps)
        for step in steps:
            differences = step.get('differences', [])
            fields.update({diff[0].split('.')[-1] for diff in differences})
            counts['attachment_only_mismatches'] += bool(step.get('attachment_differences') and not differences)
        first = None
        for index, segment in enumerate(replay['segments']):
            low, high = segment['start'], segment['end']
            segment_steps = [s for s in steps if (
                s['segment_index'] == index if 'segment_index' in s else low < s['event'] <= high)]
            unseen = segment['total_actions']-len(segment_steps)
            reason = segment['status']
            limits = segment.get('limitations', [])
            codes = {limit.split(':', 1)[0] for limit in limits}
            if reason == 'restore_limited' and codes == {'map_deck_candidate_binding_missing'}:
                counts['missing_map_unreached'] += unseen
                continue
            if reason == 'restore_limited' and codes == {'hidden_identity_not_imputed'}:
                counts['missing_identity_unreached'] += unseen
                continue
            if reason == 'amber_out_of_scope_interval':
                counts['amber_out_of_scope_unreached'] += unseen
                continue
            if reason == 'evidence_limited_restore_interval':
                counts['missing_attachment_unreached'] += unseen
                continue
            if any(s['status'] == 'execution_error'
                   and s.get('error') == 'Recorded map candidates are hidden at the choice boundary'
                   for s in segment_steps):
                counts['missing_map_attempted'] += 1
                counts['missing_map_following_unreached'] += unseen
                continue
            if reason == 'restore_limited' and any(
                limit.startswith('assembled_definition_missing:') and '120951' in limit.split(':')[2:]
                for limit in limits
            ):
                counts['amber_out_of_scope_unreached'] += unseen
            step = next((s for s in reversed(segment_steps) if s['status'] == reason), {})
            if reason in ('checked', 'random_cut', 'choice_cut', 'opponent_reveal_cut', 'evidence_limited_cut', 'amber_out_of_scope_cut',
                          'elise_evidence_cut', 'spawn_evidence_cut', 'informant_evidence_cut', 'verified_prepare_cut'):
                continue
            if not step and not unseen:
                continue
            areas = sorted({state_area(d[0]) for d in step.get('differences', [])})
            if areas:
                group = 'state:' + '+'.join(areas)
            elif step.get('attachment_differences'):
                group = 'attachment_only'
            elif reason == 'restore_limited':
                group = 'restore:' + '+'.join(sorted(codes))
            else:
                group = reason + (':' + step['action']['kind'] if step.get('action') else '')
            entry = dict(event=step.get('event', low), group=group, status=reason,
                         card=step.get('card'), skipped_actions=unseen, limitations=limits,
                         differences=step.get('differences', []),
                         attachment_differences=step.get('attachment_differences', []),
                         error=step.get('error') or segment.get('error'))
            affected_actions[group] += unseen
            if first is None or entry['event'] < first['event']:
                first = entry
        if first:
            first_by_replay[replay['replay_id']] = first
            first_groups[first['group']] += 1
    missing_unreached = sum(counts[key] for key in (
        'missing_map_unreached', 'missing_identity_unreached',
        'missing_map_following_unreached', 'missing_attachment_unreached'))
    missing_attempted=counts['missing_map_attempted']+counts['evidence_limited_cut']
    explicit_missing = missing_unreached + missing_attempted
    total, aligned = counts['root_actions'], counts['observed_state_equal']
    nonrandom = total-counts['random_cut']
    no_choices = nonrandom-counts['choice_cut']-counts['non_gameplay_verified']
    observable = no_choices-explicit_missing
    checked = no_choices-counts['unreached']-missing_attempted
    triage = Counter(triage_group(entry['group']) for entry in first_by_replay.values())

    def metric(denominator):
        return dict(aligned=aligned, denominator=denominator,
                    percent=round(100*aligned/denominator, 6) if denominator else None)

    return dict(source=folder.name, counts=dict(counts.most_common()), explicit_missing_excluded_actions=explicit_missing,
                metrics=dict(original=metric(total), exclude_confirmed_random_only=metric(nonrandom),
                             exclude_confirmed_random_and_choice_cuts=metric(no_choices),
                             new_coverage_excluding_confirmed_missing_replay_evidence=metric(observable),
                             checked_only_after_exclusions=metric(checked),
                             new_coverage_also_excluding_amber_warden_scope=metric(
                                 observable-counts['amber_out_of_scope_unreached']-counts['amber_out_of_scope_cut'])),
                observed_difference_fields_nonexclusive=dict(fields.most_common()),
                remaining_unreached_after_exclusions=counts['unreached']-missing_unreached,
                first_blocker_triage=dict(triage.most_common()),
                first_unresolved_groups=dict(first_groups.most_common()),
                skipped_actions_by_group=dict(affected_actions.most_common()), first_unresolved_by_replay=first_by_replay)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    write(args.output, recount(args.folder))
