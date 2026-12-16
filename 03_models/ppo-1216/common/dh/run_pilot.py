"""Pre-registered, replayable one-root experiment. Run from D: work folder."""
from pathlib import Path
import argparse, json, sys, traceback
from random import Random
from collections import Counter
from hashlib import sha256
from pilot_entry import load_pilot, HERE, DLL, CHECKPOINTS, VERSION, TOOLS_OFF
from tempo_search import eligible, evaluate, describe, public, digest, MAX_SECOND, COEFF

def write(f,x):
    tmp=f.with_suffix(f.suffix+'.tmp')
    tmp.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(f)
def read(f):
    return json.loads(f.read_text(encoding='utf-8'))
def code_id(paths):
    return {p.name:sha256(p.read_bytes()).hexdigest() for p in paths}
def play_one(models,play,seed,seat,f,base=None,arm='A'):
    item=dict(seed=seed,seat=seat+1,arm=arm)
    actionlog=[]
    def decide(bridge,state,preferred,ranking,evidence):
        if 'revision' in item:return preferred
        obs=public(bridge,state)
        if not eligible(obs):return preferred
        item.update(revision=state['revision'],turn=state['turn'],own_turn=(state['turn']+1)//2,
                    root_step=len(actionlog),prefix_hash=digest(actionlog),root_key=digest(obs),
                    idx_a=preferred,context=obs['context'],actions=obs['legal_actions'])
        if base is None:
            item['search']=evaluate(bridge,state)
            selected=preferred
        else:
            for k in ('revision','turn','root_step','prefix_hash','root_key','idx_a','actions'):
                if item[k]!=base[k]:raise RuntimeError(f'paired replay mismatch: {k}')
            if not base['search']['complete']: raise ValueError('Do not override on partial panels')
            selected=base['search'][arm]['path'][0]
        item['selected']=selected
        item['label']=describe(obs,obs['legal_actions'][selected])
        return selected
    def observed(state,obs,actor,i,source):
        a=obs['input']['legal_actions'][i]
        actionlog.append(dict(turn=state['turn'],key=a['key'],kind=a['kind'],index=i))
    with f.with_suffix('.jsonl').open('w',encoding='utf-8') as log:
        res=play(models['dh'],seed,seat,600,log,opponent_policy=models['blood'],bridge_dll=DLL,
                 choose_override=decide,on_decision=observed,**TOOLS_OFF)
    if res['turn_safety'] is not None or res['lethal_searches']:raise RuntimeError('unexpected tools')
    if base is not None and 'revision' not in item:raise RuntimeError('could not get to requested position')
    if 'revision' in item:
        j=item['root_step']
        if actionlog[j]['index']!=item['selected']:raise RuntimeError('different action executed')
        item['next_actual']=actionlog[j+1] if j+1<len(actionlog) else None
    item['result']=res
    write(f,item)
    return item
def make_blind(out):
    rows=[]
    for i,f in enumerate(sorted(out.glob('Q*/A.json')),1):
        a=read(f)
        if 'revision' not in a: continue
        case=f.parent.name
        inp=dict(context=a['context'],legal_actions=a['actions'])
        indices=list(range(len(a['actions'])))
        Random(f'dh-1212/first/{case}').shuffle(indices)
        opts=[];lookup={}
        for j,idx in enumerate(indices):
            key=chr(65+j) if j<26 else 'X'+str(j)
            lookup[key]=idx
            opts.append(dict(key=key,label=describe(inp,a['actions'][idx])))
        rows.append(dict(case_id=case,context=a['context'],options=opts))
        write(f.parent/'lookup.json',lookup)
    write(out/'blind_cases.json',rows)
def run_case(out,models,play,i,seed,seat):
    d=out/f'Q{i:02d}';d.mkdir(exist_ok=True)
    f=d/'A.json'
    a=read(f) if f.exists() else play_one(models,play,seed,seat,f)
    if 'revision' not in a:
        print(d.name,'no hit',flush=True);return
    s=a['search']
    idxs={'A':a['idx_a']}
    reuse={a['idx_a']:'A'}
    results={'A':a['result']['model_result']}
    routes={'A':'A'}
    for arm in ['B','C']:
        idx=s[arm]['path'][0] if s[arm] else None
        idxs[arm]=idx
        if not s['complete']:continue
        if idx not in reuse:
            path=d/(arm+'.json')
            if not path.exists():play_one(models,play,seed,seat,path,a,arm)
            reuse[idx]=arm
        routes[arm]=reuse[idx]
        results[arm]=read(d/(routes[arm]+'.json'))['result']['model_result']
    nxt=None
    if s['complete'] and len(s['C']['path'])==2:
        c=read(d/(routes['C']+'.json'))
        actual=c['next_actual']
        nxt=actual is not None and actual['turn']==a['turn'] and actual['key']==s['C']['keys'][1]
    meta=dict(idx=idxs,routes=routes,results=results,followed=nxt)
    write(d/'pair.json',meta)
    print(d.name,a['own_turn'],s['known'],'/',s['first_count'],s['second_count'],s['reasons'],
          'budget',s['not_evaluated'],'full',s['complete'],'choices',idxs,'ms',s['ms'],flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('name',choices=['dev','round1'])
    args=parser.parse_args()
    out=HERE/'runs'/args.name
    out.mkdir(parents=True,exist_ok=True)
    seeds=[12120001] if args.name=='dev' else list(range(12121001,12121007))
    protocol=dict(coef=COEFF,second_cap=MAX_SECOND,models=CHECKPOINTS,version=VERSION,flags=TOOLS_OFF,
                  inputs=code_id([DLL,HERE/'pilot_entry.py',HERE/'tempo_search.py',HERE/'run_pilot.py']),
                  seeds=seeds,seats=[1,2],sampling='first DH action decision on own turn 2-4 with enemy active minion and 2 non-pass legal actions; no choice',
                  partial='no forced alternate first play; local ranking only',root='midturn end is valued immediately before handoff')
    pr=out/'protocol.json'
    if pr.exists() and read(pr)!=json.loads(json.dumps(protocol)):raise RuntimeError('Protocol differs')
    if not pr.exists():write(pr,protocol)
    models,play,_=load_pilot()
    errors=[]
    for j,seed in enumerate(seeds):
        for seat in (0,1):
            i=j*2+seat+1
            try:run_case(out,models,play,i,seed,seat)
            except Exception as exc:
                traceback.print_exc()
                errors.append([i,repr(exc)])
    write(out/'errors.json',errors)
    make_blind(out)
    if errors:sys.exit(1)
if __name__=='__main__':main()
