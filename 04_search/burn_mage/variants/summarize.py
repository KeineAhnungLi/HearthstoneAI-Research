from pathlib import Path
from collections import Counter,defaultdict
from prepare import HERE, R,read,dump,sig
import sqlite3,json,subprocess,sys,hashlib
def summarise():
    validate=read(HERE/'validation.json')
    receipt=read(HERE/'receipt.json')
    targets=read(HERE/'targets.json')
    stats={};agg=defaultdict(Counter);seen=set();versions=Counter()
    with sqlite3.connect((R.parent/'repair-1212/v3722r302/hearthstone/data/catalog.sqlite').as_uri()+'?mode=ro',uri=True)as c:
        db={x['id']:x for (s,) in c.execute('select data from cards')for x in [json.loads(s)]}
    def title(k):return db.get(k,{}).get('name') or k or ''
    def move(a):
        kind=a['kind'];src=title(a.get('source_card'));dst=title(a.get('target_card'))
        if kind=='mulligan':
            return ('换掉'+'、'.join(map(title,a['selected_cards']))) if a['selected_cards'] else '全留'
        what={'choose':'选择','play':'打出','attack':'攻击','activate':'使用','hero_power':'使用','end_turn':'结束回合','prepare':'准备'}.get(kind,kind)
        if kind=='attack':return src+'攻击'+dst
        return what+src+(' → '+dst if dst else '')+('（位置 '+str(a['placement']+1)+'）' if a.get('placement')is not None else '')
    for d in targets:
        k=d['id'];folder=HERE/'arena_results'/('deck-'+k)
        result=read(folder/'summary.json')
        info=read(HERE/'weights'/k/'metrics.json')
        assert result['status']=='complete' and result['id']==k and result['baseline_checkpoint_sha256']==receipt['base']
        assert info['checkpoint_sha256']==result['variant_checkpoint_sha256'] and info['head_digest']not in seen
        seen.add(info['head_digest'])
        assert result['cards']==d['cards']and result['all']['pairs']==12
        a=result['all'];s=validate.get(k,{}) if d['fresh']else {}
        stats[k]=dict(trained=True,donors=d['donors'],rows=d['rows'],base_hit=s.get('base_hit'),hit=s.get('hit'),n=s.get('n'),
                   base_w=a['baseline']['WON'],w=a['variant']['WON'],games=a['pairs'],flips=[],by_opponent={},
                   decklist=sorted([[db[c]['cost'],title(c),v] for c,v in Counter(d['cards']).items()]),
                   internal=validate.get(k) if d['valid'] else None)
        versions['improved' if stats[k]['w']>stats[k]['base_w']else 'worse' if stats[k]['w']<stats[k]['base_w']else 'equal']+=1
        for opponent,r in result['by_opponent'].items():stats[k]['by_opponent'][opponent]=[r['baseline']['WON'],r['variant']['WON'],r['pairs']]
        for c in result['cases']:
            x=c['first_difference'];o=c['opponent']
            for f in ['all',o,'personal' if d['personal'] else 'separate','exact' if d['train'] else 'transfer','seed'+str(c['seed']),'first' if c['mage_plays_first']else 'second']:
                agg[f].update(pairs=1,bw=int(c['baseline']=='WON'),vw=int(c['variant']=='WON'),bt=int(c['baseline']=='TIED'),vt=int(c['variant']=='TIED'),
                  plus=int(c['baseline']=='LOST' and c['variant']=='WON'),minus=int(c['baseline']=='WON' and c['variant']=='LOST'),
                  different=int(x is not None),first_mull=int(x is not None and x['phase']=='mulligan'),
                  changes=c['changed_choices'],choices=c['variant_mage_multichoice_decisions'])
            if not c['result_changed']:continue
            lines=[]
            for field in ('baseline','variant'):
                game=read(folder/c[field+'_file'])['game']
                assert hashlib.sha256(json.dumps(game,sort_keys=True,separators=(',',':')).encode()).hexdigest()==c[field+'_game_sha256']
                lines.append([[row['turn'],row['seat']==c['seat'],move(row['action'])]for row in game['trace']])
            stats[k]['flips'].append(dict(rival=o,seed=c['seed'],seat=c['seat'],step=x['step'],phase=x['phase'],
              old=c['baseline'],new=c['variant'],before=move(x['baseline']),after=move(x['variant']),lines=lines))
    assert len(seen)==32
    dump(HERE/'metrics_table.json',stats)
    dump(HERE/'rollup.json',dict(aggregate=agg,versions=versions))
    print(versions)
    for name,s in agg.items():print(name,dict(s))
    subprocess.run([sys.executable,'-B',str(HERE/'ui.py')],check=True)
if __name__=='__main__':summarise()
