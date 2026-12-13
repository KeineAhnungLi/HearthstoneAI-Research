"""Frozen game policy; explicit postgame validator erratum for Aya's forced coin."""
from swiss import *
if __name__=='__main__':
    import hashlib
    data=load(HOME/'frozen.json')
    assert digest({k:v for k,v in data.items()if k!='run'})==data['run']
    for path,h in data['scripts'].items():
        if Path(path)==HOME/'match.py':
            raw=Path(path).read_bytes()
            prefix=raw[:raw.index(b'        # JAIL_504')]
            suffix=raw[raw.index(b'        return dict(a=a,b=b,seed=seed,games=records)'):]
            original=prefix+b"        assert records[0]['first']!=records[1]['first']\n"+suffix
            assert hashlib.sha256(original).hexdigest()==h
            save(HOME/'validator.json',{'run':data['run'],'old':h,'current':hashfile(path),'rule':'JAIL_504 must be second if one-sided. No policy or game changes.'})
        else:assert hashfile(path)==h,path
    play_all(data,int(sys.argv[1]) if len(sys.argv)>1 else 5,10)
