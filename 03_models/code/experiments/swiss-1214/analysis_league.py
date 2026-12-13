"""Score actual results only. Keep swapped results, mirrors, forced coin and direct comparisons separate."""
from match import HOME,L,BUILD,load,save,Counter,Path,hashfile
from swiss import score
from collections import defaultdict
import csv,os,statistics,random,re,json,sqlite3,base64,gzip,sys
HERO=dict(demonhunter='恶魔猎手',mage='法师',deathknight='死亡骑士',rogue='潜行者',shaman='萨满',druid='德鲁伊')
SPLITS={'dh-ppo-b-20032':'寻罪克瞎 PPO B · 20,032',
        'dh-v1-proof':'寻罪克瞎 V1 · 斩杀搜索','dh-v2-hybrid':'寻罪克瞎 V2 · 混合搜索','dh-v3-selective':'寻罪克瞎 V3 · 节制版','dh-v4-manual':'寻罪克瞎 V4 · 人工评分',
        'dh-v6-original-fixed':'寻罪克瞎 V6 · 原固定评分','dh-v6-refit-fixed':'寻罪克瞎 V6 · 重训固定','dh-v6-refit-adaptive':'寻罪克瞎 V6 · 重训动态',
        'dh-v5-refit-fixed':'寻罪克瞎 V5 · 重训固定','dh-v5-adaptive':'寻罪克瞎 V5 · 动态评分'}
def label(r):
    k=r['id'];n=r['name']
    if k in SPLITS:return SPLITS[k]
    mapping={'blood-dk-initialization-1123/models/pretrained-':'预训练初始化 · ','blood-dk-initialization-1123/models/random-':'随机初始化 · ',
             'blood-dk-dev-1124/neural/':'1124 实验 · ','blood-dk-next-1129/a':'1129 BC A','blood-dk-next-1129/b':'1129 BC B',
             'blood-dk-transfer-1123/':'迁移 · ','burn-mage-transfer-1123/':'迁移 · ','dh-scale-ppo-1124/initial/deep':'深层初始模型',
             'family-baselines-1124/random/':'从零专精 · ','retrain-3702-amber/deliverables/seeds-1124-1125/':'37.0.2 BC · ',
             'retrain-3702-amber/deliverables/':'37.0.2 · ','retrain-3702-amber/developer-results/blood_dk/terminal-ppo-10016':'37.0.2 PPO · 10,016',
             'ppo/terminal_ppo/update-4':'终局 PPO','ppo/value_initialized_ppo/update-4':'价值初始化 PPO','ppo/blood_dk/terminal_ppo/update-4':'终局 PPO',
             'ppo/blood_dk/value_initialized_ppo/update-4':'价值初始化 PPO','/imitation/demonhunter':'','/imitation/blood_dk':'','imitation/demonhunter':'BC','imitation/blood_dk':'BC',
             'sft':'SFT','imitation/':'模仿 ','random/':'从零 ','mechanism/':'机制 ','mulligan/':'留牌 ','placement/':'站位 ','old-transfer/':'旧迁移 ','10016局':'· 10,016'}
    for a,b in mapping.items():n=n.replace(a,b)
    return n
def classify(r):
    if r['adapter']=='dh-search':return '瞎子搜索'
    if r['adapter']=='druid':return '克德策略'
    if r['adapter'].startswith('mage'):return '法师策略'
    if 'PPO' in label(r):return 'PPO'
    if r['adapter']=='legacy-tempo':return '节奏'
    if '通用'in label(r):return '通用'
    if 'SFT'in label(r):return 'SFT'
    return 'BC'
def iswin(v):return v==1
def point(g,k):return .5 if g['winner'] is None else int(g['winner']==k)
def wr(triple):return round(100*triple[0]/sum(triple),2) if sum(triple)else None
def relative(ps):
    if not ps:return dict(n=0)
    by=defaultdict(float);counts=Counter()
    for r in ps:
        by[r['seed']]+=r['delta']
        counts[r['seed']]+=1
    # Whole-seed blocks include both seats and both interventions when two DH planners meet.
    vals=list(by);n=len(ps);rng=random.Random(121421)
    sims=[]
    for _ in range(4000):
        sample=rng.choices(vals,k=len(vals))
        sims.append(100*sum(by[k] for k in sample)/sum(counts[k] for k in sample))
    sims.sort()
    return dict(n=n,base=sum(q['base'] for q in ps),policy=sum(q['actual']for q in ps),
                delta=sum(q['delta']for q in ps),changed=sum(bool(q['step']) for q in ps),
                up=sum(q['delta']>0 for q in ps),down=sum(q['delta']<0 for q in ps),seeds=len(vals),
                ci=[round(sims[a],2)for a in (99,3899)])
def export_csv(path,data):
    with open(HOME/path,'w',encoding='utf-8-sig',newline='')as f:csv.writer(f).writerows(data)
def analyze(last=10):
    frozen=load(HOME/'frozen.json');roster=frozen['entrants'];names={k:label(r)for k,r in roster.items()}
    root=HOME/'league'
    matches=[];dealt=set();seeds=set();sidewins=Counter();totalgames=0;latest={}
    head=defaultdict(Counter);same=Counter();lengths=[];forced=0
    deck_wl=defaultdict(Counter);prior=defaultdict(list)
    for n in range(1,last+1):
        doc=load(root/f'r{n:02d}'/'complete.json');assert doc['run']==frozen['run'] and doc['round']==n
        players=[]
        for m in doc['games']:
            a,b=m['a'],m['b'];assert a!=b and a and b and len(m['games'])==2
            players.extend((a,b))
            both=tuple(sorted([a,b]));assert both not in dealt and m['seed']not in seeds
            dealt.add(both);seeds.add(m['seed'])
            p,q=m['games'];assert p['order']==[a,b] and q['order']==[b,a]
            force=[k for k in (a,b)if 'JAIL_504'in roster[k]['cards']]
            if len(force)==1:
                assert all(g['first']!=force[0]for g in m['games']);forced+=1
            else:assert p['first']!=q['first']
            for game in m['games']:
                assert m['seed']==game['seed'] and game['winner'] in [a,b,None]
                totalgames+=1;lengths.append(game['turn'])
                sidewins['draw' if not game['winner']else 'first' if game['winner']==game['first']else 'second']+=1
                for k,opp in ((a,b),(b,a)):
                    hero=roster[k]['hero'];rival=roster[opp]['hero']
                    v=point(game,k);key='W' if v==1 else 'L' if v==0 else 'D'
                    if hero==rival:same[hero]+=1
                    else:
                        head[hero][key]+=1
                        deck_wl[k][rival]+=v
                        prior[k].append(opp)
            matches.append(m)
        assert sorted(players)==sorted(roster)
        latest=score(frozen,matches)
        assert latest==doc['standings']
    table=[]
    for i,r in enumerate(latest):
        k=r['id'];meta=roster[k];assert len(set(r['opp']))==last and r['w']+r['l']+r['t']==last*2
        summary=dict(**r,rank=i+1,name=names[k],hero=meta['hero'],group=classify(meta),
             hero_name=HERO[meta['hero']],rate=wr((r['w'],r['l'],r['t'])),crossrate=wr(r['cross']),start_rate=wr(r['start']),coin_rate=wr(r['coin']),
             opponents=Counter(roster[x]['hero']for x in r['opp']),params=meta['params'],weights=meta['weights'][:12],deck=meta['deck_hash'][:12])
        table.append(summary)
    assert sum(r['points']for r in table)==len(matches) and sum(r['w']for r in table)+sidewins['draw']==totalgames
    controls=load(HOME/'ablation/matches.json')if (HOME/'ablation/matches.json').exists()else []
    controls=[r for r in controls if r['round']<=last]
    if last==10:assert len(controls)==180 and len({(r['id'],r['file'])for r in controls})==180
    comparison={k:relative([x for x in controls if x['id']==k])for k,r in roster.items() if r['adapter']=='dh-search'}
    arena={k:dict(n=sum(x.values()),w=x['W'],l=x['L'],t=x['D'],mirror=same[k]//2,players=sum(r['hero']==k for r in table))for k,x in head.items()}
    stats=dict(n=totalgames,rounds=last,registered=len(roster),weights=len(set(r['weights']for r in roster.values())),decks=len(set(r['deck_hash']for r in roster.values())),byclass=arena,turn_median=statistics.median(lengths),maxturn=max(lengths),forced_pairs=forced,sidewins=sidewins,pairs=len(matches),search=relative(controls),bysearch=comparison)
    return stats,table,matches,controls
def results(stats,table,matches,controls):
    save(HOME/'standings.json',dict(stats=stats,table=table))
    save(HOME/'fixtures.json',matches)
    names={x['id']:x['name']for x in table};meta=load(HOME/'frozen.json')['entrants']
    output=[['名次','选手','职业','策略','分数','对手分','轮胜','轮平','轮负','胜','平','负','小局胜率%','跨职业胜','跨职业负','跨职业平','同职业胜','同职业负','同职业平','先手胜','先手总局','后手胜','后手总局','改选动作数','ID','权重摘要','牌表摘要','原文件']]
    for r in table:output.append([r[k]for k in ('rank','name','hero_name','group','points','bh','mw','mt','ml','w','t','l','rate')]+r['cross']+r['own']+[r['start'][0],sum(r['start']),r['coin'][0],sum(r['coin']),r['changes'],r['id'],r['weights'],r['deck'],meta[r['id']]['path']])
    export_csv('瑞士轮排名.csv',output)
    export_csv('逐局对阵.csv',[['轮次','种子','座位一','座位二','实际先手','胜者','操作数','终局半回合','操作记录']]+[[m['round'],m['seed'],*[names[k]for k in g['order']],names[g['first']],names.get(g['winner'],'平'),g['steps'],g['turn'],f"league/r{m['round']:02d}/{g['file']}"]for m in matches for g in m['games']])
    export_csv('瞎子同局对照.csv',[['轮次','搜索版本','对手','种子','座位','实际先手','纯 PPO 得分','搜索得分','首次改选步','改选来源','搜索记录','纯 PPO 记录']]+[[x['round'],names[x['id']],names[x['op']],x['seed'],x['seat']+1,int(x['first']),x['base'],x['actual'],x['step'],x['reason'],f"league/r{x['round']:02d}/{x['file']}",f"ablation/{x['id']}/{x['file']}"]for x in controls])
if __name__=='__main__':
    n=int(sys.argv[1])if len(sys.argv)>1 else 10
    s,t,m,c=analyze(n)
    print({k:v for k,v in s.items() if k not in ('bysearch','byclass')})
    for r in t[:8]:print(r['rank'],r['name'],r['points'],r['w'],r['l'],r['t'])
    if n==10:results(s,t,m,c)
