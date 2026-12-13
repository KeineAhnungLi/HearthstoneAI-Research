"""Offline standalone public action comparison. Open locally with Chrome/Edge."""
from compare import *
import base64,gzip
from collections import defaultdict
labels=[('independent','precise','独立验证 · 修订版'),('confirmation','precise','原种子 · 修订版'),('confirmation','full','原种子 · 初版')]
labels.append(('confirmation','headtohead','原种子 · 初版对修订版'))
def manifest(folder,method):
    return H/folder if method=='full' else H/folder/method
def get(card,names):return names.get(card,card or '未知')
def rows(folder,method,spec,names):
    g=read(H/folder/method/spec['file'])
    def side(p):
        cls={'taunt':'嘲讽','shield':'圣盾','lifesteal':'吸血','frozen':'冻结','dormant':'休眠'}
        board='　'.join(get(cid,names)+' '+str(atk or 0)+'/'+str(life or 0)+(' '+'·'.join(cls[v]for v in flags) if flags else '') for cid,atk,life,flags in p['board'])
        return f"{p['hp']} 血甲 · {p['mana']}/{p['maxmana']} 费 · {p['size']} 张手牌"+(' · '+get(p['weapon'],names) if p['weapon'] else '')+(' · '+str(p['secret'])+' 奥秘'if p['secret']else '')+'｜'+(board or '空场')
    seq=[]
    for r in g['trace']:
        own='state'in r;state=r.get('state')
        a=label(r['action'],names)
        if not own and r['phase'] in ('mulligan','choice'):a='对手换牌'if r['phase']=='mulligan' else '对手选择'
        st=[]
        if state:
            st=[side(state['them']),side(state['us']),'　'.join(f"{cost}费 {get(k,names)}"for k,cost in state['hand'])]
        remark=None
        if r.get('bc'):
            remark=reason.get(r['meta']['reason'],r['meta']['reason'])+' · 原建议 '+label(r['bc'],names)
        seq.append([r['turn'],own,a,remark,st])
    return seq

def build(sample=False):
    db=carddb();decks={x['id']:x['name'] for x in read(R/'variants/targets.json')}
    groups=[]
    for folder,method,title in labels:
        root=manifest(folder,method)
        if not (root/'metrics.json').exists():
            if sample:continue
            raise FileNotFoundError(root)
        metrics=read(root/'metrics.json')
        pairs=read(root/'pairs.json')
        group=dict(title=title,all=metrics['all'],op=metrics['opponents'],decks=metrics['decks'],items=[])
        for r in pairs:
            control,version=('full','precise')if method=='headtohead' else ('plain',method)
            item={**r,'why':reason.get(r['reason'],r['reason']),'text':opps[r['op']],'folder':folder,'model':version,'control':control}
            item['a']=rows(folder,control,r,db);item['b']=rows(folder,version,r,db)
            group['items'].append(item)
        groups.append(group)
    data=json.dumps(dict(decks=decks,groups=groups),ensure_ascii=False,separators=(',',':')).encode()
    blob=base64.b64encode(gzip.compress(data,compresslevel=6,mtime=0)).decode()
    html=(H/'viewer.tmpl').read_text(encoding='utf8').replace('__DATA__',blob)
    dest=H/('preview.html'if sample else '策略对照.html')
    dest.write_text(html,encoding='utf8')
    print(dest.name,len(groups),len(blob))
if __name__=='__main__':build('--sample'in sys.argv)
