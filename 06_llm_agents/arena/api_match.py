from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
"""Real API series. Stepwise public observation only; one budget shared by all six boards."""
from battle import *
import concurrent.futures as cf
from decimal import Decimal
sys.path.insert(0,str(HERE.parent/'providers'))
import local_coach_agent as original
MODEL='gpt-6.3-astra'
F=m.ROOT/'.work'/'api'
ledger=F/'shared.sqlite3'
BUDGET=0
GUIDE='目标是赢下本局。state中我和敌按当前行动方标记，身材是攻击/当前血量，手牌按顺序排列。名称前的e编号只在当前观察有效。history中的数字是双方交替的半回合号。换牌动作列出要换掉的牌。法强可能来自手中法术本身和场上随从。先检查本回合能否斩杀，然后比较场面、血量、费用与后续资源，结束前再检查。只返回一项合法编号和一句简短中文理由。'
class Capped(original.CoachAgent):
    def reservation(self,body):
        # Worst case on short requests, including a cache write for every input token.
        padded=len(body)+2048
        return self.price(padded,0,self.max_output_tokens,cache_writes=padded)
def make():
    return Capped(model=MODEL,ledger=ledger,budget_usd=BUDGET,input_usd_per_million=8,cached_input_usd_per_million='0.4',output_usd_per_million=40,
                  effort='low',transport='persistent',max_output_tokens=1536,timeout=100)
def play(api,g):
    x=g.pending
    step=len(g.out['trace'])
    key=f"api1214-v2/{g.name}/{g.h}/{step}"
    cache=g.folder/f"{g.name}-{step:03}.receipt"
    opts=dict(public_state=x['public'],legal_actions=x['options'],baseline_id='0',guide=GUIDE,show_recommendation=False)
    dg=m.digest(opts)
    if cache.exists():
        rec=m.load(cache);assert rec['input_hash']==dg
    else:
        rec=api.choose(**opts,decision_id=key)
        rec['input_hash']=dg
        persist(cache,rec)
    print(key,rec['status'],rec['cost_usd'],api.summary()['known_cost_usd'],flush=True)
    if rec['status']not in ('ok','reused_ok')or rec['source']!='agent':
        return None
    return dict(index=int(rec['action_id']),why=rec['reason'],source=MODEL,cost=rec['cost_usd'],receipt=rec['receipt'])
def main():
    m.init(R);F.mkdir(exist_ok=True)
    cases=[(n,h)for n in ['M','DH','K']for h in (0,1)]
    engines=[];apis=[];active={}
    try:
        # One real decision before enabling concurrent boards.
        for n,h in cases:
            folder=F/f'g{h}';folder.mkdir(exist_ok=True)
            if (folder/(n+'.json')).exists() and 'result' in m.load(folder/(n+'.json')):continue
            g=Game(n,h,folder);engines.append(g);api=make();apis.append(api)
            g.advance()
            if g.done():continue
            if not active and not api.summary()['requests']:
                reply=play(api,g)
                if not reply:return
                g.advance(reply)
            if not g.done():active[g]=api
        with cf.ThreadPoolExecutor(max_workers=4)as pool:
            futures={pool.submit(play,api,g):g for g,api in active.items()}
            while futures:
                done,_=cf.wait(futures,return_when=cf.FIRST_COMPLETED)
                for f in done:
                    g=futures.pop(f);res=f.result()
                    if res is None:
                        print('paused',g.name,g.h,flush=True)
                        continue
                    g.advance(res)
                    if not g.done():
                        futures[pool.submit(play,active[g],g)]=g
    finally:
        for g in engines:
            if not g.done():g.br.close()
        for a in apis:a.request.client.close()
        if apis:print(apis[0].summary(),flush=True)
if __name__=='__main__':raise SystemExit('Paid use must be explicitly enabled via cli.py agent')
