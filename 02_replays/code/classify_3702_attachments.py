"""Group replay attachment issues by the first observed blocker."""
import argparse
from collections import Counter
from pathlib import Path

from recompile_3702 import LOCAL, random_dreadseed_slots, read, write


def family(ids):
    references = (
        ('hero_attack_alias', {'CS2_017o', 'HERO_10bpe'}),
        ('dreadseed_dormant_timer', {'EDR_840t1e', 'EDR_840t1e1', 'EDR_840t2e1'}),
        ('illidari_studies_discount', {'YOP_001e', 'SCH_158e2'}),
        ('arrival_turn_restriction', {'BE_EVENT_100e','BE_EVENT_101e'}),
        ('onyxia_health_payment', {'CATA_155e2'}),
        ('observed_persistent_stat_marker', {'GBL_002e', 'GBL_003e', 'CATA_153e', 'CATA_570e'}),
    )
    candidates = {label for label, group in references if ids & group}
    if len(candidates) == 1 and ids <= next(group for label, group in references if label in candidates):
        return next(iter(candidates))
    if len(ids) == 1:
        return next(iter(ids))
    return 'coincident_attachment_blockers' if ids else 'unresolved_attachment'


def audit(folder, old, output):
    original = read(old/'attachment-issues.json')['details']
    counts, earlier, rng = Counter(), Counter(), Counter()
    results = {}
    for rid in original:
        path = folder/'replays'/rid/'alignment.json'
        if not path.exists():
            counts['missing_replay_report'] += 1
            continue
        report = read(path)
        stops = []
        attachments = []
        random_cuts = []
        for segment in report['segments']:
            status = segment['status']
            if status not in ('checked', 'random_cut'):
                key = 'start' if status.startswith('restore') else 'end'
                steps = [s['event'] for s in report['steps'] if segment['start'] < s['event'] <= segment['end']
                         and s['status']==status]
                event = min(steps) if steps and key=='end' else segment[key]
                stop = dict(event=event, status=status, limitations=segment.get('limitations', []))
                stops.append(stop)
                limits = [issue for issue in stop['limitations'] if issue.startswith('attachment_')]
                if limits:
                    ids = {issue.split(':', 2)[2] for issue in limits if issue.startswith('attachment_mapping_missing:')}
                    names = sorted({family({i}) for i in ids})
                    attachments.append(dict(event=event, status=status, ids=sorted(ids), causes=names,
                                            reason=family(ids), limitations=limits,
                                            co_blockers=[i for i in stop['limitations'] if i not in limits]))
        for action in report['steps']:
            effects = action.get('attachment_differences', [])
            if action['status']=='random_cut' or (action['status']=='after_difference'
                    and random_dreadseed_slots(action.get('differences', []), effects)):
                random_cuts.append(action['event'])
                continue
            if not effects:
                continue
            ids = {pair[0] for row in effects for pair, _ in row['missing']+row['extra']}
            attachments.append(dict(event=action['event'], status=action['status'],
                                    ids=sorted(ids), reason=family(ids),
                                    causes=sorted({family({i}) for i in ids}), differences=effects,
                                    co_blockers=action.get('differences', [])))
        detail = dict(first_detected_stop=min(stops, key=lambda d:d['event']) if stops else None,
                      first_attachment_stop=min(attachments,key=lambda d:d['event']) if attachments else None,
                      random_cuts=random_cuts)
        if detail['first_detected_stop']:
            earlier[detail['first_detected_stop']['status']] += 1
        if random_cuts:
            rng['replays'] += 1
            rng['cuts'] += len(random_cuts)
        reason = (detail['first_attachment_stop'] or {}).get('reason', 'no_confirmed_attachment_stop')
        counts[reason] += 1
        results[rid] = detail
    write(output, dict(cohort=len(original), first_attachment_causes=counts,
                       first_detected_stop_status=earlier, random=rng, replays=results))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--original',type=Path,default=LOCAL/'recompile-3702-frozen')
    args=parser.parse_args()
    audit(args.folder,args.original,args.output)
