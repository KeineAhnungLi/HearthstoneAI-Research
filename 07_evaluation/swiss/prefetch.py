"""Parallel computation of later controls. No tournament writes or standings access."""
from paired_dh import *
def main():
    import torch
    f=load(HOME/'frozen.json');r=f['entrants'];m.init(dict(r,**{ALT:r[PPO]}))
    planner={k for k in r if r[k]['adapter']=='dh-search'}
    assigned=0
    with torch.inference_mode():
        for n in (8,9,10):
            p=HOME/'league'/f'r{n:02d}'/'draw.json'
            until=time.monotonic()+240
            while not p.exists() and time.monotonic()<until:time.sleep(4)
            if not p.exists():break
            todos=[]
            for a,b,seed in load(p):
                for k in planner.intersection([a,b]):
                    for i,pair in enumerate(([a,b],[b,a])):
                        bench=[x if x!=k else ALT for x in pair]
                        todos.append((any(x in planner for x in bench),k,seed,i,bench))
            for _,k,seed,i,bench in sorted(todos,reverse=True):
                cp=OUT/k/f'{seed}-{i}.json'
                if cp.exists():continue
                ctrl=m.match_game(bench,seed);ctrl['run']=f['run']
                tmp=HOME/'temp'/('prefetch-'+k+str(seed)+'-'+str(i)+'.json')
                save(tmp,ctrl)
                cp.parent.mkdir(exist_ok=True,parents=True)
                try:os.rename(tmp,cp);assigned+=1
                except FileExistsError:
                    assert load(cp)['trace']==ctrl['trace'];tmp.unlink()
            print(n,assigned,flush=True)
    m.close()
if __name__=='__main__':main()
