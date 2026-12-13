"""Attack destinations in unsealed historical games. Includes forced targets; no inference of intent."""
from meta_views_1213 import *
def main():
 src={x['replay_id']:x for x in read(ROOT.parent/'replay-repair-1203/corpus/ssr-inventory.json') if x['status']!='protected'}
 examples=[r for r in readcsv('offline/evidence.csv') if r['category'] in ('visible_ct_druid','candidate_zee_plain','visible_zee_ct')]
 audit=[];total=Counter();ids=set()
 for r in examples:
    x=src[r['replay_id']];who=int(x['decision_player_id'])
    assert r['direction']=='dh' and r['match_key'] not in ids
    ids.add(r['match_key']);total[r['category']]+=1
    data=read(local(x['path']))['events']
    players={z['entity']:int(z['tags']['50']) for z in data[0]['players']}
    cards=defaultdict(dict);turn=0
    for ev in data:
        e=ev.get('entity')
        if e is not None:
            cards[e].update(ev.get('tags') or {})
            if ev.get('cardId'):cards[e]['name']=ev['cardId']
            if ev.get('op')=='tag_change':
                cards[e][str(ev['tag'])]=ev['value']
                if ev['tag']==20 and e==data[0]['game']['entity']:turn=ev['value']
        if ev['op']!='block_start' or ev.get('blockType')!=1:continue
        a=cards[ev['source']];b=cards[ev['target']]
        if a.get('50')!=who or b.get('50')!=3-who:continue
        if b.get('202') not in (3,4) or a.get('202') not in (3,4):continue
        if not turn:continue
        audit.append(dict(id=r['replay_id'],event=ev['index'],category=r['category'],round=(turn+1)//2,
          source=a.get('name'),target=b.get('name'),source_type=a['202'],target_type=b['202']))
 savecsv(D/'target_log.csv',audit)
 summary={}
 for key in total:
    summary[key]={'games':total[key]}
    for span,lo,hi in [('early',1,4),('later',5,100)]:
        rs=[a for a in audit if a['category']==key and lo<=a['round']<=hi]
        summary[key][span]=dict(attacks=len(rs),with_attack=len(set(y['id'] for y in rs)),face=sum(a['target_type']==3 for a in rs),minion=sum(a['target_type']==4 for a in rs))
 print(summary);dump(D/'target_summary.json',summary)
if __name__=='__main__': main()
