from report import *
def main():
    db=carddb()
    reason.update(merge_buff='合并前增加法伤',merge_gap='打出夹在两半之间的牌',merge_wave='合并后打出奥术涌流')
    guide={r['id']:r['name']for r in read(R/'variants/targets.json')}
    items=[];used=set()
    for rec in read(H/'merge/summary.json')['rows']:
        old=read(H/rec['round']/'precise'/rec['file'])
        new=read(H/'merge'/rec['file']);s=old['spec'];j=rec['step'];used.add(s['deck'])
        x=dict(file=rec['file'],deck=s['deck'],name=guide[s['deck']],seed=s['seed'],seat=s['seat'],first=s['seat']==old['first'],op=s['opponent'],
             plain=old['result'],full=new['result'],flip=int(new['result']=='WON')-int(old['result']=='WON'),step=j,changes=len(rec['merge']),
             why='局面一致',text=opps[s['opponent']],folder=rec['round'],model='merge',control='precise')
        if j:
            a,b=old['trace'][j-1],new['trace'][j-1]
            x.update(old=label(a['action'],db),new=label(b['action'],db),why=reason[b['meta']['reason']],hp=[a['state']['us']['hp'],a['state']['them']['hp']],pressure=b['meta']['public']['incoming'])
        x.update(a=rows(rec['round'],'precise',x,db),b=rows('','merge',x,db))
        items.append(x)
    def agg(k):
        return {v:summary([i for i in items if i[k]==v])for v in set(i[k]for i in items)}
    group=dict(title='探索性复走 · 裂变合并',all=summary(items),op=agg('op'),decks=agg('deck'),items=items)
    data=json.dumps(dict(decks={k:v for k,v in guide.items() if k in used},groups=[group]),ensure_ascii=False,separators=(',',':')).encode()
    template=(H/'viewer.tmpl').read_text(encoding='utf8')
    html=(template.replace('32 套构筑　同种子换座　基准与策略共用一份构筑模型','只复走触发条件的局面 · 两组种子已用于分析 · 不作独立验证')
          .replace('直伤法 · 同局回看','奥术涌流 · 裂变合并').replace("g.folder+'/'+g.model+'/'+g.file","g.model+'/'+g.file")
          .replace("'初版策略':'纯模仿'","'初版策略':'修订版'").replace('加策略 · ','试合并 · ')
          .replace('if(query.has(\'round\'))',"$('flips').value='all';if(query.has('round'))")
          .replace('__DATA__',base64.b64encode(gzip.compress(data,mtime=0)).decode()))
    (H/'裂变对照.html').write_text(html,encoding='utf8')
    print(group['all'],group['op'])
if __name__=='__main__':main()
