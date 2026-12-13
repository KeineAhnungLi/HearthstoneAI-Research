"""Resume Kaggle retrieval and 2-leg CPU matches. No automatic resubmission of uncertain requests."""
from pathlib import Path
import json,os,time,sys,subprocess,re,hashlib,shutil
from kaggle_stage import ROOT,write,digest,OWNER
import pair_train as pt
B=ROOT/'arena/paired'
def now():return time.strftime('%Y-%m-%d %H:%M:%S')
def say(*s):print(now(),*s,flush=True)
def cmd(*args,timeout=None):
    r=subprocess.run([sys.executable,'-B',*map(str,args)],check=False,cwd=ROOT,timeout=timeout,capture_output=True,encoding='utf-8',errors='replace')
    if r.returncode:
        say(r.stdout[-480:],r.stderr[-680:])
        raise RuntimeError('Failed: '+str(args[:4]))
    return r.stdout
def kg(*args):
    # Bounded transient retries on read-only CLI operations only.
    read=args[1] in ('status','output','files')
    attempts=5 if args[1]=='output' else 1 if args[0]=='kernels' else 2
    if not read: attempts=1
    for i in range(attempts):
        try:return cmd('-m','kaggle',*args,timeout=28 if args[1]=='status' else 360)
        except (subprocess.TimeoutExpired,RuntimeError) as e:
            if not read or i+1==attempts:raise RuntimeError(str(e)) from e
            time.sleep(5+i*5)

def status(k):
    try:
        result=kg('kernels','status',k)
        return re.search(r'KernelWorkerStatus\.([A-Z]+)',result).group(1)
    except (AttributeError,RuntimeError):return 'UNKNOWN'
def query_until(work,interval=50):
    last={};checks=0
    while work:
        for name,key in list(work.items()):
            state=status(key)
            if last.get(name)!=state or checks%5==0:say(name,state)
            if state=='COMPLETE':
                yield name,key;del work[name]
            elif state in ('ERROR','CANCELLED','CANCELED','FAILED'):
                raise RuntimeError(key+' '+state)
            last[name]=state
        if work:time.sleep(interval)
        checks+=1
def fetch_models():
    # Preselected from identical-device CPU runs. Never select hardware using test metrics.
    specs={'general':OWNER+'/ss-general-1213-cpu','matched':pt.CODE}
    if (ROOT/'kaggle/general/result/bc/metrics.json').exists():specs.pop('general')
    if (ROOT/'kaggle/joint/result/bc/metrics.json').exists():specs.pop('matched')
    for key,slug in query_until(specs):
        dst=ROOT/'kaggle'/key/'result'
        kg('kernels','output',slug,'-p',dst)
        say('retrieved',key)
        if key=='matched':pt.install()
    for key in ['general','joint','specialist']:
        out=ROOT/'kaggle'/key/'result/bc'
        m=json.loads((out/'metrics.json').read_text('utf8'))
        pack=ROOT/'model'/('recovered' if key=='specialist' else '.')/(key+'-pack')
        assert digest(pack/'meta.json')==m['pack_sha256']
        assert m['device']=='cpu' and m['seed']==1213 and not m['test_used'] and not m['smoke']
        assert digest(out/'best.pt')==m['checkpoint_sha256']
        assert len(m['curves'])==6
        say(key,m['parameters'],m['train_decisions'],m['best_epoch'],m['elapsed_s'])
def wt(key):return ROOT/'kaggle'/key/'result/bc/best.pt'
def send_once(name,*args):
    ticket=B/(name+'-request.json')
    if ticket.exists():
        prev=json.loads(ticket.read_text('utf8'))
        if prev.get('ack'):return
        raise RuntimeError('Unconfirmed Kaggle submission; check before retrying '+name)
    data=dict(requested=now(),cmd=[str(i) for i in args])
    write(ticket,data)
    answer=kg(*args)
    if not ('successfully pushed' in answer or 'private Dataset is being created' in answer):
        raise RuntimeError('Check Kaggle confirmation '+answer[-260:])
    say(answer[-200:])
    write(ticket,dict(**data,ack=now(),result=answer[-300:]))
def start_arena():
    if not (B/'dataset-request.json').exists():
        cmd('arena/assemble.py','--name','paired','--general',wt('general'),'--joint',wt('joint'),'--specialist',wt('specialist'),'--bundle')
        say(cmd('arena/shards.py','prepare'))
    ds=json.loads((B/'dataset/dataset-metadata.json').read_text('utf8'))['id']
    assert ds==OWNER+'/paired-druid-1213-paired-inputs'
    send_once('dataset','datasets','create','-p',B/'dataset','-q')
    for _ in range(40):
        try:
            if kg('datasets','status',ds).strip().lower().splitlines()[-1]=='ready':break
        except RuntimeError:pass
        time.sleep(12)
    else:raise RuntimeError('Dataset not yet ready')
    jobs={}
    for i in [0,1]:
        code=B/('part-'+str(i))/'kernel'
        md=json.loads((code/'kernel-metadata.json').read_text('utf8'))
        assert md['is_private'] and not md['enable_internet'] and not md['enable_gpu'] and md['dataset_sources']==[ds]
        send_once(f'kernel-{i}','kernels','push','-p',code,'-t','10800')
        if not (code.parent/'output/receipt.json').exists():jobs[f'part-{i}']=md['id']
    return jobs
if __name__=='__main__':
    os.environ['PYTHONDONTWRITEBYTECODE']='1'
    fetch_models()
    jobs=start_arena()
    if not (ROOT/'model/comparison-local/paired.json').exists():
        cmd('model/paired_actions.py','--general',wt('general'),'--specialist',wt('specialist'),'--mixed',wt('joint'),'--run',ROOT/'model/recovered/split-local')
    say(cmd('model/style.py'))
    for name,slug in query_until(jobs):
        kg('kernels','output',slug,'-p',B/name/'output')
        say('retrieved',name)
    say(cmd('arena/shards.py','join')[:580])
    say(cmd('arena/compare_page.py')[:360])
    say('complete')
