from replay import *
from search import *
def live():
 sums=collections.defaultdict(collections.Counter); shortlist=[]
 for f in WORK.glob('replay-*.json'):
  g=match.load(f); s=sums[g['rival']];s['games']+=1
  for x in g['observed']:
   row=x['row']; end=row[3][1]=='end_turn'
   e={z['ref']:z for z in x['entities']}; opp=e[x['q']['hero']]['id']; me=x['p']['hero']
   if end:
    s['ends']+=1;s['mana_left']+=row[8];s['at_least_two_left']+=row[8]>=2;s['actionable_end']+=row[9]>1
    s['at_least_two_with_alts']+=row[8]>=2 and row[9]>1
    s['face_ping_left']+=any(a[:3]==['hero_power','HERO_08bp',opp] for a in x['actions'])
    s['last_game_high_float']+=row[8]>=3 and row[9]>1
   if g['rival']=='demonhunter' and row[7]<=12 and row[9]>1:
    def at(a):
     if a[0]=='attack' and a[2]==opp:return max((c.get('atk',0) for c in e.values() if c['id']==a[1]),default=0)
     if a[2]==opp and a[1] in ('FIR_910','CATA_489','CATA_489t','END_025','EDR_941','TLC_364','CORE_CS2_024'):return 4
     if a[2]==opp and a[0]=='hero_power':return 1
     if a[0]=='play' and a[1] in ('CATA_489t2','EX1_277','CATA_EVENT_401'):return 2
     return 0
    rated={tuple(a[:3]):at(a) for a in x['actions']}
    total=sum(rated.values()); maxd=max(rated.values())
    if total>=row[7] or end and row[7]<=3:
      shortlist.append((maxd>=row[7], end, total-row[7],f.stem[7:],x['step'],row[6:10],[(k,v) for k,v in rated.items() if v]))
 for k,v in sums.items():print(k,dict(v))
 for z in sorted(shortlist,reverse=True)[:50]:print(z)
live()
