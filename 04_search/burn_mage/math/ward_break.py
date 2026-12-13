"""Offline only. Two independent public checkpoints in a real Firestone game.
Measure opening up a face attack, with and without spending a newly drawn spell.
"""
import os,sys,tempfile,json
from pathlib import Path
from fractions import Fraction
from functools import lru_cache
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'strict'))
os.environ['BURN_DIAMOND']='1'
import enhance as en
from ai_contract import EngineSession
from burn_mage_turn import search_route
from burn_planner import plan_burn
from verify_burn_planner import act
from finish_window import finish

@lru_cache(None)
def open_path(targets,pings):
    """Only unshielded, damageable, trigger-free enemies. Each ping selects a live minion."""
    if not any(taunt for _,taunt in targets):return Fraction(1)
    if not pings:return Fraction(0)
    total=Fraction(0)
    for i,(hp,taunt) in enumerate(targets):
        rest=targets[:i]+targets[i+1:]+(((hp-1,taunt),) if hp>1 else ())
        total+=open_path(tuple(sorted(rest)),pings-1)
    return total/len(targets)

def checkpoints():
    row,=[g for g in en.read(en.SRC/'candidates.json')['replays'] if g['replay_id'].startswith('f0805741')]
    xml=Path(row['xml_path'])
    assert en.sha(xml.read_bytes())==row['source_sha256']
    with tempfile.TemporaryDirectory(dir=HERE.parent/'temp') as tmp:
        a=en.imp.convert(xml,*row['provider_id'].split(':',1),en.read(xml.with_name('download.json')).get('metadata') or {},en.db,artifact_root=tmp)
        assert row['match_key']==a['source']['matchKey']
        out=Path(tmp)/'out';en.export(row['replay_id'],out,artifact=a)
        for node in en.read(out/'decision-tree.json')['nodes']:
            event=node['event']
            if event not in (3318,3421):continue
            cp=en.prepare(en.read(out/node['checkpoint']),a,a['recordedDeck'],event,a['source']['decisionPlayerId'],en.aliases)
            assert cp['eventIndex']==event
            yield event,cp
def load(cp,seed):
    state=en.b.send(dict(command='ai_restore',checkpoint=cp,seed=seed))
    assert state['restore']['ready'] and state['ruleset']==en.RULE and not state['faulted']
    s=EngineSession(en.b);o=s.observe(snapshot=state)
    assert not o['turn_layer']['context_limitations']
    return s,o

def visible(o):
    c=o['input']['context'];es={x['ref']:x for x in c['entities']}
    me,enemy=c['players']
    assert me['side']=='self' and not me['secretCount'] and not enemy['secretCount']
    return [es[x]['id'] for x in me['hand']], [es[x] for x in enemy['field']], es[enemy['hero']]

def main():
    en.init()
    try:
        report={};post=None
        for event,cp in checkpoints():
            s,o=load(cp,1213);hand,field,hero=visible(o)
            assert hero['health']==11 and not hero.get('armor')
            assert ('CORE_SW_108' in hand)==(event==3421)
            _,status=search_route(en.b,fixed_nodes=300)
            forecast=plan_burn(o,turns=1,max_nodes=700)
            window=finish(o)
            print(event,status,forecast['current_turn']['lower']['net_face_damage'],window,flush=True)
            report[str(event)]=dict(ids=hand,engine_search=status,projected=forecast['current_turn']['lower']['net_face_damage'],
               limits=forecast['limits'],target=hero['id'],window=window)
            if event==3318:
                assert not window or window['line'] is None
                # Do not simulate the unknown draw. Remove the observed 2/2 taunt by combat.
                guard,=[e for e in field if e['id']=='CATA_565']
                assert guard['taunt'] and guard['health']==2 and guard['atk']==2
                assert not any(e.get('shield') or e.get('reborn') or e.get('divineShield') for e in field)
                targets=tuple((e['health'],bool(e.get('taunt'))) for e in field if e!=guard)
                assert sorted(targets)==[(1,True),(2,False),(3,False),(4,False)]
                chance=open_path(targets,2)
                assert chance==Fraction(7,16)
                report['3318']['two_pings_open_without_spending_draw']=str(chance)
            else:
                post=cp
                assert sorted((e['health'],bool(e.get('taunt'))) for e in field)==sorted(targets)
        assert post is not None
        trials=[]
        for seed in (1213,1214,1215,1216):
            # Clear the sole remaining taunt first. Spend attacks before random side hits.
            s,o=load(post,seed)
            target=visible(o)[2]['id']
            line=[(r['source'],r['target'],r['kind']) for r in report['3421']['window']['line']]
            hp=[]
            for card,dst,kind in line:
                o=act(s,o,card,target=dst,kind=kind)
                assert not s.raw['faulted']
                if not s.raw['over']:hp.append(visible(o)[2]['health'])
            assert s.raw['over'] and hp==[11,9,7,5]
            side=next(p for p in s.raw['players'] if p['hero']['id']==target)
            assert side['result']=='LOST'
            trials.append(dict(seed=seed,hp=hp,enemy_result=side['result']))
        report['3421'].update(reordered_line=line,trials=trials)
        (HERE/'ward_break.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        print(trials)
    finally:en.b.close()
if __name__=='__main__':main()
