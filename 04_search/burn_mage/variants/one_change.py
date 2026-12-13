"""Single-action ablation on the 2 illustrative lists; all subsequent decisions use the baseline again."""
import os,sys
from pathlib import Path
import arena_compare as ac
for k in ('TMP','TEMP','TMPDIR','DOTNET_CLI_HOME'):os.environ[k]=str(ac.VARIANTS/'arena_temp')
sys.path[:0]=[str(ac.ROOT/'model'),str(ac.BUILD/'hearthstone/solostone'),str(ac.OTHER)]
import torch,arena
from ai_contract import EngineSession
from deck_policy import PolicyRunner
torch.set_num_threads(1)
class Switch:
    def __init__(self,base,branch,n,diff):
        self.model=base;self.alt=branch;self.n=n;self.diff=diff;self.fired=False
    def choose(self,v):
        self.n-=1;p=self.model.choose(v)
        if self.n:return p
        r=self.alt.choose(v)
        assert p['action_index']==self.diff['baseline']['index'] and r['action_index']==self.diff['variant']['index']
        self.fired=True
        return r
@torch.inference_mode()
def test():
    dest=ac.VARIANTS/'one-change';dest.mkdir(exist_ok=True)
    protocol,base,foes,h=ac.initialize(arena,torch,PolicyRunner)
    cases=[]
    with (dest/'bridge.log').open('a',encoding='utf8') as out:
        br=arena.Bridge(ac.RUNTIME,out)
        try:
            for t in ac.select_targets(['m03','m05']):
                k=t['id'];folder=ac.OUT/f'deck-{k}'
                result=arena.read(folder/'summary.json')
                alt,checksum,_=ac.candidate_checkpoint(k,PolicyRunner)
                assert result['protocol_sha256']==h and checksum==result['variant_checkpoint_sha256']
                for c in result['cases']:
                    if not c['win_loss_flip']:continue
                    orig=arena.read(folder/c['baseline_file'])['game'];diff=c['first_difference'];step=diff['step']
                    count=sum(r['seat']==c['seat'] and r['legal_actions']>1 for r in orig['trace'][:step])
                    ch=Switch(base[0],alt,count,diff)
                    new=ac.play(arena,EngineSession,br,protocol['version'],dict(orig['spec'],arm='first_change_only',first_step=step,alternative=checksum),
                      arena.bound(ch,'mage',t['cards']),foes[c['opponent']],None)
                    assert ch.fired and new['trace'][:step-1]==orig['trace'][:step-1]
                    assert new['trace'][step-1]['visible_state_sha256']==orig['trace'][step-1]['visible_state_sha256']
                    assert new['trace'][step-1]['action']==diff['variant']
                    name=f"{k}-{c['seed']}-{c['seat']}.json";arena.write(dest/name,new)
                    z=dict(game=name,baseline=c['baseline'],variant=c['variant'],single=new['result'],step=step,first_sufficient_on_seed=new['result']==c['variant'])
                    cases.append(z);print(z,flush=True)
        finally:br.close()
    arena.write(dest/'result.json',cases)
if __name__=='__main__':test()
