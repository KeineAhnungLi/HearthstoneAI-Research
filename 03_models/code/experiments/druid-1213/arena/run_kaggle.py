"""Private CPU-only evaluation runner, no internet. Inputs prepared by assemble.py."""
import hashlib,json,os,sys,shutil,subprocess,tarfile,tempfile,zipfile,time
from pathlib import Path
DOTNET_SHA='9574d95364110409416735e7842796f8d614c21d74cb25d204a3e4cfd11b2c05efdf19ca89b8069650a04f64add2705967dcb04b8665a36d7a3f30a5d8c05afe'
SEEDS=50
START=17200000
def run():
    start=time.monotonic()
    inputs=Path('/kaggle/input')
    public=Path('/kaggle/working')
    pack,=inputs.rglob('arena-inputs.bin')
    net,=inputs.rglob('dotnet-10.0.13-linux-x64.bin')
    if hashlib.sha256(pack.read_bytes()).hexdigest()!='INPUT_DIGEST':raise ValueError('Wrong frozen evaluation package')
    if hashlib.sha512(net.read_bytes()).hexdigest()!=DOTNET_SHA:raise ValueError('Runtime digest mismatch')
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        dotnet=root/'dotnet';src=root/'arena';out=root/'logs'
        with tarfile.open(net,'r:gz') as files:files.extractall(dotnet,filter='data')
        exe=dotnet/'dotnet'
        exe.chmod(0o755)
        with zipfile.ZipFile(pack) as z:
            if any(Path(n).name!=n for n in z.namelist()):raise ValueError('invalid bundle path')
            z.extractall(src)
        meta=json.loads((src/'protocol.json').read_text('utf8'))
        labels=[k for k in ['old','general','joint','specialist'] if k in meta['weights']]
        env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',
            OPENBLAS_NUM_THREADS='1',DOTNET_ROOT=str(dotnet),DOTNET_CLI_TELEMETRY_OPTOUT='1',DOTNET_NOLOGO='1')
        workers=max(1,min(4,len(os.sched_getaffinity(0))))
        subprocess.run([str(exe),'--list-runtimes'],check=True,env=env)
        cmd=[sys.executable,'-B',str(src/'arena.py'),'--runtime',str(exe),'--out',str(out),
             '--labels',*labels,'--seeds',str(SEEDS),'--start',str(START),'--workers',str(workers)]
        if 'specialist' in labels and ('joint' in labels or 'general' in labels):
            cmd.extend(['--direct-start','17300000'])
        try:subprocess.run(cmd,env=env,cwd=src,check=True,timeout=9000)
        finally:
            with zipfile.ZipFile(public/'paired-traces.zip','w',compression=zipfile.ZIP_DEFLATED) as z:
                for p in sorted(out.glob('*')):z.write(p,p.name)
            for p in [src/'protocol.json',src/'checksums.json',out/'results.json',out/'frozen.json']:
                if p.exists():shutil.copyfile(p,public/p.name)
            receipt=dict(seconds=round(time.monotonic()-start,3),workers=workers,seeds=SEEDS,start=START,
               labels=labels,pack_sha256=hashlib.sha256(pack.read_bytes()).hexdigest())
            (public/'receipt.json').write_text(json.dumps(receipt,indent=2),encoding='utf8')
if __name__=='__main__':run()
