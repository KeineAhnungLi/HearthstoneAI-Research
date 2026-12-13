"""Read reconciled errors, replay only their exact seeds. Never change tournament originals or outcomes."""
from pathlib import Path
import sys,os,json,shutil,zipfile
here=Path(__file__).resolve().parent
pack=here/'paired/files'
out=here/'paired/output'
sys.path.insert(0,str(pack))
os.environ.update(OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',DOTNET_CLI_TELEMETRY_OPTOUT='1')
import arena as a
from deck_policy import PolicyRunner
import torch
torch.set_num_threads(1)
diag=here/'paired/diagnostics'
diag.mkdir(exist_ok=True)
assert a.ROOT==pack
for key,h in a.read(pack/'checksums.json').items():assert a.sha(pack/key)==h
info=a.read(pack/'protocol.json')
pending=a.read(out/'reconciled.json')['failed']
records=[]
original=PolicyRunner.choose
def on_choice(self,inp):
    x=original(self,inp)
    i=x['action_index']
    offer=inp['legal_actions'][i]
    ctx=inp['context']
    byref={c['ref']:c.get('id') for c in ctx['entities']}
    trace.append(dict(phase=ctx.get('phase'),turn=ctx.get('turn'),index=i,n=len(inp['legal_actions']),
                      action=offer['key'],kind=offer['kind'],source=byref.get(offer.get('source')),
                      target=byref.get(offer.get('target')),selected=[byref.get(k) for k in offer.get('selected',[])]))
    return x
PolicyRunner.choose=on_choice
base=a.Bridge
class Watch(base):
    def send(self,msg):
        state=super().send(msg)
        if trace:trace[-1].update(engine_turn_after=state['turn'])
        return state
a.Bridge=Watch
model={k:PolicyRunner(pack/(k+'.pt')) for k in info['weights']}
pol={k:a.bound(model[k],'druid',info['decks']['druid']['cards']) for k in ['old','joint','general','specialist']}
for n,deck in info['decks'].items():pol['opp_'+n]=a.bound(model['old'],n,deck['cards'])
pol['opp_direct_joint']=pol['joint']
pol['opp_dh']=a.bound(model['dh'],'demonhunter',[c['cardId'] for c in model['dh'].deck['cards'] for _ in range(c['count'])])
with zipfile.ZipFile(out/'paired-traces.zip') as z, (diag/'bridge-local.log').open('a',encoding='utf8') as f:
    for name in pending:
        seed,rival,seat,label=name.split('-')
        err=json.loads(z.read(name+'.fault'))['error'].strip().splitlines()[-1]
        b=Watch(shutil.which('dotnet'),f)
        trace=[]
        local=None
        try:a.game(b,info,pol,int(seed),label,rival,int(seat))
        except Exception as ex:local=type(ex).__name__+': '+str(ex)
        finally:b.close()
        rec=dict(name=name,kaggle=err,windows=local,same_error=err==local,step=len(trace),last=trace[-3:])
        a.write(diag/(name+'.json'),dict(summary=rec,trace=trace))
        print(json.dumps(rec,ensure_ascii=False),flush=True)
        records.append(rec)
a.write(diag/'faults.json',records)
