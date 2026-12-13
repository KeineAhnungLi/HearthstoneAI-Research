"""Exploratory fork after the blind round. Only replay games with qualifying split removals."""
from pathlib import Path
import sys,os,json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from tactics.precise import Precise
from tactics.policy import hp,attack
from copy import deepcopy
HALVES={'CATA_489t','CATA_489t2'}
FILL={'CATA_EVENT_401','CORE_EX1_012','END_022','CATA_458','CORE_DRG_107','FIR_929','TLC_226','EX1_277','TIME_006','GAME_005'}
REASONS={'reduce_pressure','deny_drain','freeze_threat'}
def gaps(hand,mana):
    for a,x in enumerate(hand):
        for b,y in enumerate(hand):
            if x[0]!='CATA_489t' or y[0]!='CATA_489t2' or not 2<=abs(a-b)<=3:continue
            indexes=list(range(min(a,b)+1,max(a,b)))
            cost=sum(hand[i][1] for i in indexes)+max(x[1],y[1])
            if cost<=mana and all(hand[i][0]in FILL for i in indexes):
                yield indexes,cost

class Merge(Precise):
    def __init__(self,mode):
        super().__init__(mode);self.in_progress=None
    def choose(self,obs,proposal):
        v=obs['input'];c=v['context'];actions=v['legal_actions'];valid=[i for i,x in enumerate(v['legal_mask'])if x]
        before=deepcopy(self.deck);d=super().choose(obs,proposal)
        if c['phase']!='action' or not d.get('public'):return d
        us,enemy=c['players'];turn=c['turn']
        e={x['ref']:x for x in c['entities']};hand=[e[x]for x in us['hand']]
        def card(i):return e.get(actions[i].get('source'),{}).get('id')
        cont=turn==self.in_progress
        if d['reason']in ('instant_lethal','visible_finish','modeled_finish'):
            self.in_progress=None
            return d
        if not cont and not (d['reason']in REASONS and card(d['index'])in HALVES):return d
        def decide(i,why):
            self.deck=before
            self.deck.update(c,us,hand);self.deck.commit(actions[i],e[actions[i]['source']])
            return dict(index=i,reason=why,public=d['public'],was=d['index'])
        legal=[i for i in valid if actions[i]['kind']=='play']
        if cont:
            spells=[i for i in legal if card(i)=='CATA_489'and actions[i].get('target') in [enemy['hero'],*enemy['field']]]
            if spells:
                self.in_progress=None
                own_sp=sum(e[x].get('spellpower') or 0 for x in [*us['field'],us['hero']]if not e[x].get('dormant'))
                def value(i):
                    src=e[actions[i]['source']];t=actions[i]['target']
                    bonus=own_sp+(src.get('spellpower') or 0)
                    face=2+bonus+((4+bonus)if t==enemy['hero']else 0)
                    saved=0;removed=0
                    for ref in enemy['field']:
                        unit=e[ref]
                        if unit.get('dormant') or unit.get('type')!='MINION':continue
                        dmg=2+bonus+((4+bonus)if ref==t else 0)
                        if unit.get('shield'):dmg=(2+bonus)if ref==t else 0
                        if hp(unit)<=dmg and not unit.get('reborn'):
                            a=attack(unit);removed+=a
                            saved+=a*(2 if unit.get('lifesteal') else 1)
                    safe=d['public']['incoming']-removed<hp(e[us['hero']])
                    return (face>=hp(e[enemy['hero']]),safe,face+saved,face)
                return decide(max(spells,key=value),'merge_wave')
        for indexes,total in gaps([(x['id'],x['cost'])for x in hand],us['mana']):
            refs={us['hand'][j]for j in indexes}
            options=[i for i in legal if actions[i]['source']in refs]
            if not options:continue
            setup=[i for i in legal if card(i)=='CATA_458' and actions[i]['source']not in refs and
                   total+e[actions[i]['source']]['cost']<=us['mana'] and
                   len(us['field'])+sum(hand[k]['type']=='MINION'for k in indexes)<7]
            self.in_progress=turn
            # Only keep the intent. Actual card identities, targets, prices, and legality
            # are resolved on each new observation, never by reusing action indexes.
            if setup:return decide(setup[0],'merge_buff')
            return decide(max(options,key=lambda i:card(i)in ('CATA_EVENT_401','CATA_458','CORE_EX1_012')),'merge_gap')
        self.in_progress=None
        return d

def main():
    from tactics.duel import H,R,ac,sha,read,write,play
    import torch,arena
    from ai_contract import EngineSession
    from deck_policy import PolicyRunner
    torch.set_num_threads(1);arena.ROOT=ac.BUILD/'bridge';arena.HERO['mage']='HERO_08'
    base=read(ac.OUT/'manifest.json')
    assert all(sha(arena.ROOT/k)==v for k,v in base['engine'].items())
    rivals={}
    for name,(hero,slug)in ac.RIVALS.items():
        f=ac.OTHER/(slug+'.pt')
        assert sha(f)==base['opponents'][name]['checkpoint_sha256']
        rivals[name]=arena.bound(PolicyRunner(f),hero,base['opponents'][name]['cards'])
    dest=H/'merge';dest.mkdir(exist_ok=True)
    targets={r['id']:r['cards']for r in read(R/'variants/targets.json')}
    out=[];checks=0;events=0
    with (dest/'engine.log').open('a',encoding='utf8') as log,torch.inference_mode():
        br=arena.Bridge(ac.RUNTIME,log)
        try:
            for directory in ('confirmation','independent'):
                for f in sorted((H/directory/'precise').glob('m[0-9]*.json')):
                    a=read(f);s=a['spec'];steps=[]
                    for n,t in enumerate(a['trace']):
                        if t['meta']['reason'] in REASONS and t['action']['source_card'] in HALVES:
                            z=t['state']
                            if list(gaps(z['hand'],z['us']['mana'])):steps.append(n+1)
                    checks+=1;events+=len(steps)
                    if not steps:continue
                    assert all(sha(H/k)==v for k,v in s['files'].items() if (H/k).exists())
                    idx=s['deck'];runner,mhash,why=ac.candidate_checkpoint(idx,PolicyRunner)
                    assert why is None and s['mage']==mhash and s['deck_hash']==arena.digest(targets[idx])
                    mage=arena.bound(runner,'mage',targets[idx])
                    f2=dest/f.name
                    spec={**s,'mode':'merge','files':{**s['files'],'shatter.py':sha(Path(__file__))}}
                    if f2.exists():b=read(f2);assert b['spec']==spec
                    else:
                        b=play(br,arena,EngineSession,spec,mage,rivals[s['opponent']],Merge,'full')
                        write(f2,b)
                    start=None
                    for j,(u,v) in enumerate(zip(a['trace'],b['trace'])):
                        assert u['view']==v['view']
                        if u['action']!=v['action']:
                            assert j+1 in steps and v['meta']['reason'].startswith('merge_')
                            start=j+1;break
                    if not start:assert len(a['trace'])==len(b['trace'])and a['result']==b['result']
                    operations=[(j+1,r['meta']['reason'],r['action']['source_card'],r['action']['target_card']) for j,r in enumerate(b['trace'])if r['meta']['reason'].startswith('merge_')]
                    out.append(dict(file=f.name,round=directory,op=s['opponent'],hits=steps,step=start,old=a['result'],new=b['result'],merge=operations))
                    print(f.name,start,a['result'],b['result'],operations,flush=True)
        finally:br.close()
    write(dest/'summary.json',dict(scanned=checks,events=events,rows=out))
if __name__=='__main__':main()
