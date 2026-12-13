"""Read one normalized view directly from the optional private release asset."""
from pathlib import Path
import argparse,hashlib,json,sys,zipfile
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE/'code'),str(HERE.parent/'03_models/code')]
from replay_training import export
def main():
    p=argparse.ArgumentParser()
    p.add_argument('archive',type=Path)
    p.add_argument('--number',type=int,default=1)
    p.add_argument('--out',type=Path,default=HERE.parent/'.work'/'corpus')
    p.add_argument('--verify',action='store_true')
    a=p.parse_args()
    if a.verify:
        with a.archive.open('rb')as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!='8518dc098ad121a8243a2c38ac1656a147fdba53c7a9448c925a43b3e78a57c3':raise ValueError('Unexpected ZIP checksum')
    index=json.loads((HERE/'manifests/observed-corpus.json').read_bytes())
    if not 1<=a.number<=index['count']:p.error('View number out of range')
    alias=index['views'][a.number-1]['view_alias']
    with zipfile.ZipFile(a.archive)as z:
        if len(z.namelist())!=index['count']:raise ValueError('Archive count mismatch')
        raw=z.read(f'replays/{alias}.ssr.json')
    artifact=json.loads(raw)
    if artifact['replayId']!=alias:raise ValueError('Wrong view alias')
    # Export identifiers refer exclusively to these normalized bytes.
    identifier=hashlib.sha256(('v01/'+alias).encode()).hexdigest()[:32]
    artifact['source']['sha256']=hashlib.sha256(raw).hexdigest()
    artifact['source'].setdefault('clientVersion',None)
    artifact['replayId']=identifier
    out=a.out/alias
    export(identifier,out,artifact=artifact)
    r=json.loads((out/'report.json').read_bytes())
    print(json.dumps(dict(view=alias,provider=artifact['source'].get('provider'),events=len(artifact['events']),decisions=r['decisions'],samples=r['training_samples'],out=str(out)),ensure_ascii=False))
if __name__=='__main__':main()
