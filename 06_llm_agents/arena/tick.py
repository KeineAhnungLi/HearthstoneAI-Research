"""Only public option lists and player observations are shown. One command per decision wave."""
import sys,json,time,os
from pathlib import Path
root=Path(__file__).resolve().parent/sys.argv[1]
def load():
    return json.loads((root/'turn.json').read_bytes())
d=load()
if len(sys.argv)>2:
    assert d['turn']==sys.argv[2], 'stale'
    a={}
    for arg in sys.argv[3:]:
        k,i,why=arg.split('/',2)
        assert 0<=int(i)<len(d['tables'][k]['options'])
        a[k]=dict(index=int(i),why=why,source='gpt-6.3-astra')
    assert set(a)==set(d['tables'])
    f=root/(d['turn']+'.play');assert not f.exists()
    t=f.with_suffix('.pending')
    watch=root/'turn.json'
    before=watch.stat().st_mtime_ns
    t.write_text(json.dumps(a,ensure_ascii=False),encoding='utf8')
    t.rename(f)
    for _ in range(650):
        time.sleep(.1)
        if watch.stat().st_mtime_ns==before:continue
        new=load()
        if new['turn']!=d['turn']:d=new;break
    else:sys.exit('busy, read current observation again')
print('KEY',d['turn'])
if not d['tables']:print('FINISHED')
for table,x in d['tables'].items():
    p=x['public'];print('===',table,'T'+str(p['turn']),p['phase'])
    if p['phase']=='mulligan':print('牌表',','.join(p['starting_list']))
    print(*p['state'],sep='\n')
    print(' '.join(k+'='+v for k,v in p['text'].items()if v))
    print(' '.join(p['history'][-7:]))
    print(' | '.join(a['action_id']+' '+a['move']for a in x['options']))
