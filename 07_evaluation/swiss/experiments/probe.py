from pathlib import Path
import sys
root=Path(__file__).resolve().parent.parent
sys.path[:0]=[str(root),str(root/'audit-lethal')]
from replay import *
import torch
from tactics.instant import instant,_board_rule
from copy import deepcopy
results=[]
def one(b,path):
    d=match.load(path);g=match.load(d['path']);hit=d['hits'][0];start=hit['step'];seq=hit['route'][0]
    mage=g['order'].index(next(k for k in g['order'] if R[k]['hero']=='mage'));mid=g['order'][mage]
    known,raw,ss=prepare(g,b);runner=match.seated(mid)[0]
    for row in g['trace'][:start]:raw=b.send(dict(command='act',revision=raw['revision'],index=row[3][0]))
    out={'file':Path(d['path']).stem,'round':Path(d['path']).parent.name,'mage':mid,'op':g['order'][1-mage],'start':start+1,'line':[]}
    different=False
    for i,j in enumerate(seq):
        v=view(ss,raw,known[mage]);a=v['legal_actions'];c=v['context'];e,p,q=info(v)
        prop=runner.choose(v)
        pri=prop['action_index']
        def name(k):
            z=a[k]
            return [z['kind'],e.get(z['source'],{}).get('id'),e.get(z['target'],{}).get('id'),[e[u].get('id')for u in z['selected']],z['placement']]
        def rank(k):
            return next([n+1,float(t['probability'])] for n,t in enumerate(prop['ranking']) if t['action_index']==k)
        details=dict(action=name(j),rank=rank(j),recommendation=name(pri),prob=rank(pri),mana=p['mana'],enemy=e[q['hero']]['health'],legal=len(a),step=start+i+1,
                     spells=[[u['id'],u['cost'],u.get('spellpower')]for u in e.values()if u['zone']=='hand' and u['id'].startswith(('CATA_489','FIR_910','CATA_EVENT_401'))])
        if not different:
            row=g['trace'][start+i]
            assert match.digest(v)[:20]==row[-1]
            assert pri==(row[4]or row[3])[0],(pri,row)
            if j!=row[3][0]:
                different=True
                details.update(played=name(row[3][0]),reason=row[5],half=c['turn'])
                if c['phase']=='action':
                    try:
                        info0=instant({'input':deepcopy(v),'turn_layer':{'context_limitations':[]},'schema_version':1},budget=128)
                        details['instant']=bool(info0)
                    except Exception as ex:details['instant']=str(ex)
                    details['board']=[[e[k]['id'],list(_board_rule(e[k],k in p['field']))] for k in p['field']+q['field']]
                out['decision']=details
        out['line'].append(details)
        raw=b.send(dict(command='act',revision=raw['revision'],index=j))
    assert different and raw['players'][mage]['result']=='WON'
    return out
if __name__=='__main__':
    match.init(R);b=match.engine()
    try:
        with torch.inference_mode():
            for path in sorted((root/'audit-lethal').glob('search-*.json')):
                if not match.load(path)['hits']:continue
                out=one(b,path);results.append(out);w=out['decision']
                print(out['file'],w['step'],w['rank'][0],w['legal'],w.get('instant'),w['reason'],flush=True)
        match.save(Path(__file__).parent/'choices.json',results)
    finally:b.close()
