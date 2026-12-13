"""Witness tests of single-card DK finishes in the synthetic A position.
Each attempt uses the sampled slot plus inert hand fillers and no inspection of a future draw.
A witness must use only the specified source, board and powers, never a random recruit."""
from q04_rollouts import *
from q04_public_lines import dk_move
def probe(b,ds,cid):
    fake=[cid]+['TLC_100']*3+['RLK_708']*13
    s=b.send(dict(command='q04_sample',sample=20832,cards=fake,dkDeck=ds['blood'],dhDeck=ds['dh']))
    for tok in ('neophyte','worm','shuffle','end'):s=take(b,s,tok)
    acts=[]
    def combat(src,target='face'):
        nonlocal s
        if s['over']:return
        s=dk_move(b,s,src,target);acts.append(src)
    def pick(fn):
        nonlocal s
        if s['over']:return False
        for j,a in enumerate(s['actions']):
            if fn(a):
                acts.append(a['label'])
                s=step(b,s,j)
                return True
        return False
    def face(a):
        return a.get('target')==s['players'][1]['hero']['entity']
    def play(a):
        return a['kind']=='play' and a.get('card')==cid and (not a.get('target') or face(a) or cid=='JAIL_441')
    def ghoul():
        if pick(lambda a:a['kind']=='power' and 'Ghoul' in a['label']):combat('ghoul')
    def attack():
        return pick(lambda a:a['kind']=='attack' and a['source']==s['players'][0]['hero']['entity'] and face(a))
    if cid=='JAIL_446':
        if not pick(play):return dict(id=cid,ok=False)
        pick(lambda a:a['kind']=='power' and a.get('target')==next(x['entity'] for x in s['players'][0]['field'] if x['id']==OLD))
        combat(OLD)
        return dict(id=cid,ok=s['over'] and s['players'][1]['hero']['health']<=0,acts=acts)
    combat(OLD)
    if cid=='JAIL_441':ghoul()
    if not pick(play):return dict(id=cid,ok=False,reason='no play',acts=acts)
    if cid=='CATA_190h':
        for label in ('Raze','Topple','Dominate','Enslave'):
            pick(lambda a:label in a['label'])
        pick(lambda a:a['kind']=='power')
    else:
        for _ in range(3):
            if s['over'] or not s.get('choice'):break
            pick(lambda a:'CHOOSE' in a['label'])
        ghoul()
    attack()
    if cid=='JAIL_450':combat('ghoul')
    for _ in range(3):
        if s['over'] or not s.get('choice'):break
        pick(lambda a:'CHOOSE' in a['label'])
    pick(lambda a:a['kind']=='end')
    return dict(id=cid,ok=s['over'] and s['players'][1]['hero']['health']<=0 and s['players'][0]['hero']['health']>0,dh=s['players'][1]['hero']['health'],acts=acts)
def main():
    m,_,be=load_pilot();diag.DLL=BIN
    from play_burn_mage import deck_spec
    ds={name:deck_spec(x)[0]['cards'] for name,x in m.items()}
    out={}
    with quiet_bridge(be.DOTNET) as b:
        s=run_dh(b,m,'aoe spawn drain husk')
        z=b.send(dict(command='q04_freeze'))
        assert z['hand']==z['masked']==4 and z['deck']==z['maskedDeck']==13
        for cid in ['EDR_814','CATA_190h','EDR_817','EDR_810','JAIL_441','JAIL_446']+pool['weapons']:
            try:d=probe(b,ds,cid)
            except Exception as ex:d=dict(id=cid,ok=False,reason=type(ex).__name__+' '+str(ex)[:80])
            out[cid]=d
            if cid not in pool['weapons'] or not d['ok']:print(d,flush=True)
    print(sum(d['ok'] for d in out.values()))
    save(dd/'dk_proofs.json',out)
if __name__=='__main__':main()
