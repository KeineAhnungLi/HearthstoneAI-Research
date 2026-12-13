"""Locally check the development part only. No historical or fresh test decisions are loaded."""
from collections import Counter
from pathlib import Path
import argparse,sys
from prepare_specialist import membership,membership_digest
from export_bc import read,write,sha,aliases,loads,HERE,WORK

def load_records(game):
    p=Path(game['samples_path'])
    assert sha(p)==game['samples_sha256']
    rows=[loads(line) for line in p.read_bytes().splitlines() if line.strip()]
    mapping={r['meta']['decision_id']:r for r in rows}
    assert len(mapping)==len(rows)==game['samples']
    return mapping

def audit(new,reference):
    membership_old=membership(reference)
    by_game={t[1]:k for k,values in membership_old.items() for keys in values for t in keys if t[0]=='match_key'}
    old=read(reference)['replays'];records={g['match_key']:g for g in read(new)['replays']}
    assert len(records)==len(old) and set(records)==set(by_game)
    report=dict(test_labels_reviewed=False,membership_sha=membership_digest(membership_old))
    for part in ('train','valid'):
        total=Counter();added=Counter();before=Counter();changed=Counter()
        for source in old:
            m=source['match_key']
            if by_game[m]!=part:continue
            updated=records[m]
            assert aliases(source)==aliases(updated)
            assert source['known_deck']==updated['known_deck']
            oldrows=load_records(source);rows=load_records(updated)
            assert all(rows.get(k)==r for k,r in oldrows.items()),'A previous sample changed'
            total['matches']+=1
            for rid,r in rows.items():
                context=r['input']['context']
                idx=r['target']['action_index']
                actions=r['input']['legal_actions']
                target=actions[idx]['kind']
                if rid in oldrows:before[target]+=1;continue
                meta=r['meta'];proof=meta['target_proof']
                assert meta['label_source']=='unique_recorded_human'
                assert meta['native_candidate_set_verified'] is False and meta['engine_restoration_ready']
                assert meta['context_cutoff_event']==proof['cutoff']
                assert len(actions)==proof['filtered'] and 2<=proof['filtered']<=proof['native']
                assert context['knownDeck']==source['known_deck']
                assert r['input'].get('legal_mask',[True]*len(actions))[idx]
                assert all(e.get('owner')!='opponent' or e['zone'] not in ('deck','hand','secret','offer') for e in context['entities'])
                if context.get('history'):total['with_history']+=1
                if proof['filtered']<proof['native']:changed[target]+=1
                added[target]+=1
        assert total['matches']==len(membership_old[part])
        assert total['with_history']>0,'Missing public history on restored records'
        report[part]=dict(total=total,original_keys=before,added_keys=added,restricted_keys=changed,
                          combined_keys=before+added)
    return report

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--new',type=Path,default=WORK/'strict/enhanced/approved.json')
    a.add_argument('--reference',type=Path,default=HERE/'split-local/split.json')
    a.add_argument('--out',type=Path,default=HERE/'recovered')
    args=a.parse_args()
    if not args.out.resolve().is_relative_to(WORK):raise ValueError('D: only')
    r=audit(args.new,args.reference)
    args.out.mkdir(parents=True,exist_ok=True)
    write(args.out/'dev-audit.json',r)
    print(r)
