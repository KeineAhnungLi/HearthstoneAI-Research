"""Read-only audit of augmented labels against original XML packets, not engine labels."""
from pathlib import Path
from collections import Counter,defaultdict
import xml.etree.ElementTree as et
import json,sys
from fetch_hsguru import ROOT,OUT,read,sha,write,st
DST=OUT/'enhanced'
def audit(man, fast=False):
    stats=Counter()
    details=[]
    witnesses=defaultdict(set)
    families=Counter()
    actor_ranks=[]
    per_player=Counter()
    for r in man:
        rid=r['replay_id'];src=ROOT/'public/firestone'/r['provider_id'].split(':')[1]/'source.xml'
        assert sha(src.read_bytes())==r['source_sha256']
        history=read(src.with_name('download.json'))
        assert history['metadata']['creationDate']==r['played_at']
        assert history['sha256']==r['source_sha256']
        assert history['playerLegendRank']==r['player_legend_rank']
        assert 1<=r['player_legend_rank']<=1000
        actor_ranks.append(r['player_legend_rank'])
        per_player[r['recorder_key']]+=1
        families[r['overlap']]+=1
        xml=et.parse(src).find('Game')
        assert str(xml.get('buildNumber'))==str(r['client'])
        assert len([p for p in xml.findall('Player') if p.get('isMainPlayer')=='true'])==1
        for e in xml.iter():
            name=e.get('cardID')
            if name in ('BE_349t','BE_009','TIME_713') and e.tag in ('ShowEntity','FullEntity'):
                tag='45' if name=='BE_349t' else '48'
                vals={t.get('tag'):t.get('value') for t in e.findall('Tag')}
                if vals.get(tag)=={'BE_349t':'1','BE_009':'10','TIME_713':'6'}[name]:
                    witnesses[name].add(rid)
        packets=defaultdict(list)
        for i,event in enumerate(xml):
            if event.tag!='Options':continue
            packet=int(event.get('id'))
            packets[packet].append(i)
        path=DST/'data'/rid
        item=read(path/'summary.json')
        assert item['base']==r['samples_sha256']
        new=Path(item['entry']['samples_path'])
        assert sha(new.read_bytes())==item['entry']['samples_sha256']
        rows={r['meta']['decision_id']:r for r in map(json.loads,new.read_bytes().splitlines())}
        base={r['meta']['decision_id']:r for r in map(json.loads,Path(r['samples_path']).read_bytes().splitlines())}
        assert all(rows[k]==v for k,v in base.items())
        stats['base_unchanged']+=len(base)
        extra={r['meta']['context_cutoff_event']:r for k,r in rows.items() if k not in base}
        assert len(extra)==len(item['added_proof'])==len(rows)-len(base)
        for proof in item['added_proof']:
            row=extra[proof['event']]
            assert row['meta']['source_sha256']==r['source_sha256']
            assert row['meta']['replay_id']==rid
            assert row['meta']['decision_id']==f"{rid}:{proof['event']}:normal"
            assert proof['proof']['cutoff']==proof['event']
            positions=packets[row['meta']['label_evidence']['options_id']]
            if len(positions)!=1:
                details.append([rid,proof['event'],['ambiguous_options_id']])
                continue
            i=positions[0]
            selected=proof['action']; kind=selected[0]
            inp=row['input']; ctx=inp['context']; raw=xml[i]
            assert ctx['phase']=='action' and ctx['activeSide']=='self'
            cards={c['ref']:c for c in ctx['entities']}
            assert len(cards)==len(ctx['entities'])
            assert not any(c['owner']=='opponent' and c['zone'] in ('hand','deck','secret','offer') for c in cards.values())
            assert all(mask is True for mask in inp['legal_mask'])
            assert sum(inp['legal_mask'])==len(inp['legal_actions'])==proof['proof']['filtered']>=2
            assert len(set(a['key'] for a in inp['legal_actions']))==len(inp['legal_actions'])
            actual=inp['legal_actions'][row['target']['action_index']]
            assert actual['kind']==kind
            stats['accepted']+=1;stats['chosen_'+kind]+=1
            if proof['proof']['filtered']<proof['proof']['native']:stats['native_actions_pruned']+=1
            if not ctx['history']:stats['no_history']+=1
            for a in inp['legal_actions']:
                if a['kind']=='attack':
                    assert cards[a['source']]['owner']=='self'
                    assert cards[a['target']]['owner']=='opponent'
                    assert cards[a['target']]['type'] in ('MINION','HERO')
                    stats['attack_candidates']+=1
            if kind!='attack':continue
            stats['attack_to_'+cards[actual['target']]['type']]+=1
            flags=[]
            srcid=str(selected[1]);target=str(selected[2])
            if not any(a.get('entity')==srcid and any(t.get('entity')==target for t in a.findall('Target'))
                       for a in raw.findall('Option')):
                flags.append('attack_not_listed')
            picked=None
            for e in xml[i+1:]:
                if e.tag=='Options':break
                if e.tag=='Block' and e.get('type') in ('1','7','13'):
                    picked=(e.get('type'),e.get('entity'),e.get('target'));break
            if picked!=('1',srcid,target):flags.append('block_mismatch')
            if flags:details.append([rid,proof['event'],flags])
            else:stats['direct_xml_attack_match']+=1
    result={'games':len(man),'counts':stats,'mismatches':details,'patch_witness_games':{k:len(v) for k,v in witnesses.items()},
            'witness_union':len(set().union(*witnesses.values())),'overlap':families,
            'rank_range':[min(actor_ranks),max(actor_ranks)],'player_games_desc':sorted(per_player.values(),reverse=True)}
    print(json.dumps(result,ensure_ascii=False,indent=2))
    write(DST/('audit-sample.json' if fast else 'audit.json'),result)
    assert not details
if __name__=='__main__':
    man=read(ROOT/'approved.json')['replays']
    n=int(sys.argv[1]) if len(sys.argv)>1 else 0
    audit(man if not n else man[:n],bool(n))
