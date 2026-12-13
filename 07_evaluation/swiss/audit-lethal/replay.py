from pathlib import Path
import sys,os,collections,json,time
WORK=Path(__file__).resolve().parent
HOME=WORK.parent
sys.path.insert(0,str(HOME))
import match
for k in ('TMP','TEMP','TMPDIR','DOTNET_CLI_HOME'):
    os.environ[k]=str(WORK)
from ai_contract import EngineSession
R=match.load(HOME/'frozen.json')['entrants']
def prepare(g,b):
    roster=[R[k] for k in g['order']]
    known=[[dict(id=k,count=n) for k,n in sorted(collections.Counter(x['cards']).items())] for x in roster]
    raw=b.send(dict(command='new',seed=g['seed'],decks=[match.newdeck(x) for x in roster]))
    assert match.digest([[c.get('id') for c in p['hand']] for p in raw['players']])==g['opening']
    return known,raw,EngineSession(b)
def view(ss,raw,known):
    obs=ss.observe(snapshot=raw)
    assert not obs['turn_layer']['context_limitations'],obs['turn_layer']['context_limitations']
    return match.arena.project(obs['input'],known)
def info(v):
    c=v['context']; e={z['ref']:z for z in c['entities']}; p,q=c['players']
    return e,p,q
def label(v,a):
    e,_,_=info(v)
    return [a['kind'],e.get(a.get('source'),{}).get('id'),e.get(a.get('target'),{}).get('id'),[e.get(x,{}).get('id') for x in a.get('selected',[])],a.get('branch')]
def detail(v):
    e,p,q=info(v)
    def card(z):
        return {k:z.get(k) for k in ['id','type','cost','atk','health','armor','text','taunt','shield','frozen','owner','zone','ref','spellPower'] if z.get(k) is not None}
    return dict(p=p,q=q,entities=[card(z) for z in e.values()],actions=[label(v,a) for a in v['legal_actions']])
def games():
    for d in sorted((HOME/'league').glob('r*')):
        if not d.is_dir():continue
        for path in sorted(d.glob('*.json')):
            g=match.load(path)
            if not isinstance(g,dict) or not g.get('winner'):continue
            w=R[g['winner']]['hero']
            mage=[i for i,k in enumerate(g['order']) if R[k]['hero']=='mage']
            if w in ('demonhunter','deathknight') and len(mage)==1:
                yield path,g,mage[0],w
def scan(b,subset=None):
    reports=[]
    for path,g,mage,w in games():
        if subset and path.stem not in subset:continue
        known,raw,ss=prepare(g,b)
        out=[]; checks=0
        for i,row in enumerate(g['trace']):
            if row[1]==mage and row[2]!='mulligan':
                v=view(ss,raw,known[mage])
                assert match.digest(v)[:20]==row[-1],(path,i,row[-1],match.digest(v)[:20])
                checks+=1
                if row[3][1]=='end_turn' or row[7]<=12 or row[3][1]=='play' and row[3][3] and row[3][3] not in ('HERO_10','HERO_11'):
                    out.append(dict(step=i,row=row,**detail(v)))
            raw=b.send(dict(command='act',revision=raw['revision'],index=row[3][0]))
        assert raw['over'] and not raw['faulted'] and raw['players'][mage]['result']=='LOST'
        match.save(WORK/('replay-'+path.name),dict(path=str(path),order=g['order'],mage=mage,rival=w,checks=checks,observed=out))
        reports.append((str(path),w,checks,len(out)))
        if len(reports)%10==0:print('scan',len(reports),flush=True)
    match.save(WORK/'scan.json',reports)
if __name__=='__main__':
    with open(WORK/'bridge.log','a',encoding='utf8') as log:
        b=match.Engine(match.RUN,log)
        try:scan(b,set(sys.argv[1:]))
        finally:b.close()

