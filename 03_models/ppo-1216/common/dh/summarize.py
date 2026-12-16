"""Read only frozen run data. Output human reviews separately from the baseline."""
from __future__ import annotations
import argparse,csv,json,statistics
from pathlib import Path
from hashlib import sha256
from collections import Counter,defaultdict

HERE=Path(__file__).resolve().parent
RUN=HERE/'runs/round1'
def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p,x):
    p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def cell(s):
    return "'"+s if isinstance(s,str) and s.lstrip().startswith(('=', '+','-','@')) else s

def reviews(p):
    if not p: return {},RUN
    report=read(p)
    assert report['version']=='dh-blind-1'
    lookup={}
    for a in report['answers']:
        q=a['case_id']
        assert q not in lookup and q in {f'Q{i:02d}' for i in range(1,13)}
        labels=read(RUN/q/'lookup.json')
        assert set(a['accepted'])<=labels.keys() and (not a.get('preferred') or a['preferred'] in a['accepted'])
        assert not (a['skip'] and a['accepted'])
        lookup[q]=a
    folder=RUN/('review-'+sha256(p.read_bytes()).hexdigest()[:12])
    folder.mkdir(exist_ok=True)
    save(folder/'answers.json',report)
    return lookup,folder

def summarize(review=None):
    human,out=reviews(review)
    prot=read(RUN/'protocol.json')
    assert read(RUN/'errors.json')==[]
    for file,h in prot['inputs'].items():
        if file.endswith('.py'):assert sha256((HERE/file).read_bytes()).hexdigest()==h
    iso=read(HERE/'isolation/results.json')
    assert iso['all_passed'] and iso['search_sha256']==prot['inputs']['tempo_search.py']
    reasons=[Counter(),Counter()]
    cards=defaultdict(lambda:dict(first=0,second=0,roots=set(),first_roots=set()))
    table=[]; details=[]; terminal=[]; evidence=[]
    with (HERE/'对照记录.csv').open(encoding='utf-8-sig',newline='') as f:
        header=next(csv.reader(f))
    sequence=[(k,i) for k in prot['seeds'] for i in prot['seats']]
    for i,(seed,seat) in enumerate(sequence,1):
        q=f'Q{i:02d}'; d=RUN/q
        a=read(d/'A.json')
        assert (a['seed'],a['seat'])==(seed,seat)
        s=a['search']; m=read(d/'pair.json')
        assert a['root_key']==s['root_key'] and s['unchanged'] and s['comparable']
        assert s['first_count']==len(a['actions']) and len(s['paths'])==s['first_count']+s['second_count']
        letter={v:k for k,v in read(d/'lookup.json').items()}
        first={p['path'][0]:p for p in s['paths'] if len(p['path'])==1}
        assert sorted(first)==list(range(len(a['actions'])))
        idx=m['idx']; complete=s['complete']; result=m['results']
        assert set(m['routes'])==set(result)==(set('ABC') if complete else {'A'})
        baseline_tail=None
        for tag in sorted(set(m['routes'].values())):
            other=read(d/(tag+'.json'))
            for k in ['seed','seat','revision','turn','root_step','prefix_hash','root_key','idx_a','actions']:
                assert a[k]==other[k],(q,tag,k)
            assert other['selected']==idx[tag]
            status=other['result']['model_result']
            assert status in ('WON','LOST','TIED','TIE','DRAW')
            terminal.append(status)
            log=[json.loads(line) for line in (d/(tag+'.jsonl')).read_text(encoding='utf-8').splitlines()]
            root_log=log[a['root_step']:]
            same_turn=[row['engine_action']['label'] for row in root_log if row['turn']==a['turn']]
            tail=[(row['turn'],row['model'],row['engine_action'],row['heroes_after']) for row in root_log if row['turn']>a['turn']]
            if tag=='A':baseline_tail=tail
            evidence.append(dict(case_id=q,seed=seed,seat=seat,turn=a['turn'],revision=a['revision'],
                trajectory=tag,used_by=[k for k in m['routes'] if m['routes'][k]==tag],prefix_hash=a['prefix_hash'],
                root_key=a['root_key'],first=other['label'],terminal=status,log=f'{q}/{tag}.jsonl',
                turn_actions=same_turn,later_actions=len(tail),same_later_actions_and_heroes_as_A=(tail==baseline_tail if tag!='A' else None)))
        for k,tag in m['routes'].items():
            assert idx[k]==idx[tag] and result[k]==result[tag]
        tops=[]
        for depth in [1,2]:
            reasons[depth-1].update(s['reasons'][depth-1])
            pool=[r for r in s['paths'] if len(r['path'])<=depth and 'value' in r]
            score=max(r['value'] for r in pool)
            tops.append({r['path'][0] for r in pool if r['value']==score})
        assert idx['B'] in tops[0] and idx['C'] in tops[1]
        for p in s['paths']:
            if 'unknown' not in p:continue
            card=p['labels'][-1].split('·')[-1] if ' → ' not in p['labels'][-1] else p['labels'][-1].split(' → ')[0].split('·')[-1]
            card=card.split('（')[0]
            x=cards[card]; x['roots'].add(q)
            x['first' if len(p['path'])==1 else 'second']+=1
            if len(p['path'])==1:x['first_roots'].add(q)
        def name(tag):return letter[idx[tag]]+' '+first[idx[tag]]['labels'][0]
        h=human.get(q,{})
        accept=h.get('accepted',[])
        scoreable=bool(accept and not h.get('other') and not h.get('skip'))
        pref=h.get('preferred') or None
        agree={tag:(letter[j] in accept if scoreable else None) for tag,j in idx.items()}
        b,c=s['B'],s['C']
        dterms={k:c['terms'][k]-b['terms'][k] for k in c['terms']} if c['terms'] and b['terms'] else {}
        values='/'.join(['、'.join(f'{k}×{v}' for k,v in reason.items()) or '无' for reason in s['reasons']])
        changes='、'.join(k+f'{n:+g}' for k,n in dterms.items() if n) or '同分项'
        reason=h.get('reason','')
        row=dict(seed=seed,seat=seat,case_id=q,own_turn=a['own_turn'],revision=a['revision'],eligible=True,
            root_actions=s['first_count'],known_actions=s['known'],second=s['second_count'],
            complete=complete,comparable=s['comparable'],a_first=name('A'),b_first=name('B'),c_first=name('C'),
            a_scoreable='value' in first[idx['A']],c_line=c['labels'],b_terms=b['terms'],c_terms=c['terms'],
            **{'delta_'+k:v for k,v in dterms.items()},b_value=b['value'],c_value=c['value'],
            b_best=sorted(letter[k] for k in tops[0]),c_best=sorted(letter[k] for k in tops[1]),
            changed=idx['B']!=idx['C'],strict_switch=not bool(tops[0]&tops[1]),
            a_among_c_best=idx['A'] in tops[1] if 'value' in first[idx['A']] else None,
            human_accepts=accept or None,human_preferred=pref,reason=reason,other=h.get('other',''),skip=h.get('skip'),
            human_accepts_option=agree,human_preferred_covered=(('value' in first[{v:k for k,v in letter.items()}[pref]]) if pref else None),
            unknown_reason=s['reasons'],budget_skips=s['not_evaluated'],probes=len(s['paths']),milliseconds=s['ms'],
            first_ms=s['first_ms'],actual_first={tag:name(tag) for tag in m['routes']},result=result,
            followed=m['followed'],trajectories=m['routes'])
        details.append(row)
        category='两层最佳集合不相交' if row['strict_switch'] else '第一层有并列' if row['changed'] else '两者同首手'
        if not complete:category='局部排名，不改招。'+category
        hx='暂跳过' if h.get('skip') else '、'.join(accept)
        if pref:hx+='（首选 '+pref+'）'
        if h.get('other'):hx+=' 其他 '+h['other']
        tab=[seed,seat,a['own_turn'],q,'是',s['first_count'],s['known'],'完整' if complete else '局部',
              values,hx,reason,name('A'),name('B'),name('C'),' '.join(c['labels'][1:]),{True:'是',False:'否',None:'—'}[m['followed']],
              changes,len(s['paths']),s['ms'],*[result.get(k,'未续打') for k in 'ABC'],category]
        assert len(tab)==len(header)
        table.append([cell(z) for z in tab])
    with (out/'实测对照.csv').open('w',encoding='utf-8-sig',newline='') as fp:
        w=csv.writer(fp);w.writerow(header);w.writerows(table)
    (out/'decisions.jsonl').write_text(''.join(json.dumps(d,ensure_ascii=False)+'\n' for d in details), encoding='utf-8')
    save(out/'pair_index.json',evidence)
    def human_stats(group):
        scored=[d for d in group if d['human_accepts_option']['A'] is not None]
        return dict(n=len(scored),accepted={tag:sum(d['human_accepts_option'][tag] for d in scored) for tag in 'ABC'},
                    C_only=[d['case_id'] for d in scored if d['human_accepts_option']['C'] and not d['human_accepts_option']['B']],
                    B_only=[d['case_id'] for d in scored if d['human_accepts_option']['B'] and not d['human_accepts_option']['C']])
    full=[d for d in details if d['complete']]
    part=[d for d in details if not d['complete']]
    t=lambda k:sum(d[k] for d in details)
    metrics=dict(n=len(details),seeds=len(prot['seeds']),complete=[d['case_id'] for d in full],partial=len(part),
        full_first=sum(d['known_actions']==d['root_actions'] for d in details),
        cases_with_only_secondary_blockers=[d['case_id'] for d in part if d['known_actions']==d['root_actions']],
        examples_by_unknown={k:sum(any(k in r for r in d['unknown_reason']) for d in details) for k in ('chance','choice_pending')},
        coverage=dict(first=t('root_actions'),known=t('known_actions'),second=t('second'),second_known=t('second')-sum(reasons[1].values()),
                      reasons=reasons, A_overall_evaluated=t('a_scoreable'),budget_skips=t('budget_skips')),
        blockers={k:{j:(sorted(v) if isinstance(v,set) else v) for j,v in row.items()} for k,row in cards.items()},
        changes=[d['case_id'] for d in details if d['changed']],
        strict_switches=[d['case_id'] for d in details if d['strict_switch']],
        aggregate_A=Counter(d['result']['A'] for d in details),formal_trajectories=len(terminal),
        comparable_arms={k:Counter(d['result'][k] for d in full) for k in 'ABC'},
        distinct_per_pair={'AB':sum(d['a_first']!=d['b_first'] for d in full),
                           'AC':sum(d['a_first']!=d['c_first'] for d in full),'BC':sum(d['changed'] for d in full)},
        flips=[d['case_id'] for d in full if len(set(d['result'].values()))>1],
        C_second_followed=Counter(str(d['followed']) for d in full),times={k:{'median_ms':round(statistics.median(d[k] for d in details),2),
            'total_ms':round(t(k),2)} for k in ('first_ms','milliseconds')},unchanged=len(details),
        isolation=dict(debug_roots=1,variants=len(iso['results']),passed=iso['all_passed']),
        human=dict(complete=human_stats(full),partial=human_stats(part)))
    save(out/'metrics.json',metrics)
    print(json.dumps(metrics,ensure_ascii=False))
    print(out)
if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--answers',type=Path)
    summarize(cli.parse_args().answers)
