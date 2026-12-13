import inspect,sys
from pair import m,OUT
from tactics.compare import carddb
db=carddb()
src=inspect.getsource(m.match_game)
insert='''
        step=len(trace)+1
        if i==focus:
            if mode=='except' and step in edits or mode=='only' and step not in edits:
                j=base
            if mode.startswith('no_') and reason in mode[3:].split('+'):
                j=base
            if mode=='force' and step in edits:
                j=edits[step]
            if mode=='baseforce':
                j=edits.get(step,base)
            if step in windows:
                e0={x['ref']:x for x in c['entities']}
                def name(x):
                    return db.get(x,x)
                def card(ref):
                    return e0.get(ref,{})
                def desc(ref,fields):
                    x=card(ref)
                    return [name(x.get('id'))]+[x.get(k) for k in fields]
                print('STATE',step,c['turn'],reason,base,j)
                for pp in c['players']:
                    flip=(pp['side']=='self')
                    print(pp['side'],'HP',desc(pp['hero'],['health','armor']),'mana',pp['mana'],'board',[desc(k,['atk','health','lifesteal','taunt','frozen','spellpower']) for k in pp['field']], 'hand',[desc(k,['cost','spellpower','effects']) for k in pp['hand']] if flip else pp['handCount'])
                for k,a in enumerate(acts):
                    print(k,a['kind'],desc(a.get('source'),['cost','health','spellpower']),desc(a.get('target'),['health']),a.get('placement'),a.get('branch'))
                if tool:print('META',decision)
'''
m.__dict__['db']=db
exec(src.replace('        assert 0<=j',insert+'        assert 0<=j'),m.__dict__)
def txt(t):
 def act(a):return ','.join(str(db.get(k,k) if k else '-') for k in a[1:4])
 return [t[0],t[1],act(t[3]),act(t[4]) if t[4] else '',t[5],*t[6:9]]
if __name__=='__main__':
 rnd,file,k,mode=sys.argv[1:5]
 g=m.load(m.HOME/'league'/f'r{int(rnd):02d}'/(file+'.json'))
 f=m.load(m.HOME/'frozen.json')['entrants']
 m.init(f)
 m.focus=g['order'].index(k); m.mode=mode
 m.edits={int(x.split(':')[0]):int(x.split(':')[1]) if ':' in x else None for x in sys.argv[5].split(',') if x}
 m.windows={int(x) for x in sys.argv[6].split(',') if x}
 import torch
 with torch.inference_mode(): result=m.match_game(g['order'],g['seed'])
 m.save(OUT/(f'{file}.{k}.{mode}.'+str(sys.argv[5]).replace(':','-')+'.json'), result)
 print('RESULT',result['winner'],result['turn'])
 for i,t in enumerate(result['trace'],1):print(i,txt(t))



