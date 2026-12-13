from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
"""Check saved matches and ledger offline. No API call here."""
from validate import *
def main():
    m.engine_hashes()
    calls={r['receipt']:r for r in m.load(HERE/'api/costs.json')}
    data=[];used=set()
    b=m.engine()
    try:
        for name in SUITES:
            for h in (0,1):
                file=HERE/'api'/f'g{h}'/(name+'.json')
                g=m.load(file);assert g.get('result')in ('WON','LOST','TIED')
                x=audit(g,h,name,b,False)
                paid=0
                for step,t in enumerate(g['trace']):
                    if t['side']!='Astra' or len(t['options'])==1:continue
                    ticket=t['reply']['receipt'];c=calls[ticket];assert ticket not in used
                    receipt=m.load(file.parent/f'{name}-{step:03}.receipt')
                    assert c['state']=='ok' and c['actual_model']=='gpt-6.3-astra' and c['tier']=='default'
                    assert int(c['action'])==t['reply']['index']==int(receipt['action_id'])
                    assert ticket==receipt['receipt'] and c['cost']==round(receipt['cost_usd']*1e9)
                    assert c['cost']>=8000*(c['input_tokens']-c['cached_tokens'])+400*c['cached_tokens']+40000*c['output_tokens']
                    paid+=c['cost'];used.add(ticket)
                x['cost']=paid/1e9
                print({k:v for k,v in x.items()if k!='details'},flush=True)
                data.append(x)
        assert len(data)==6 and all(len({x['first']for x in data if x['key']==name})==2 for name in SUITES)
        assert set(calls)==used
        stats={k:sum(c[k]or 0 for c in calls.values())for k in ['input_tokens','output_tokens','cached_tokens','reasoning_tokens','elapsed','cost']}
        stats['cost']/=1e9;stats['count']=len(used);assert stats['cost']<=15
        stats['start']=min(c['created'] for c in calls.values());stats['duration']=max(c['created']+c['elapsed'] for c in calls.values())-stats['start']
        stats['seconds_median']=sorted(c['elapsed']for c in calls.values())[len(used)//2]
        print(stats,flush=True)
        assert stats['count']==198 and stats['cost']==2.901692
    finally:b.close()
if __name__=='__main__':main()
