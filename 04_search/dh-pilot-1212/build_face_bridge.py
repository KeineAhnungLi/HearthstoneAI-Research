"""Create a separate diagnostic adapter. No changes to any frozen binary/source."""
import os,subprocess,hashlib
from pathlib import Path
from pilot_entry import HERE, SOURCE, RUNTIME
TARGET=HERE/'diagnostics/face-bridge'
BIN=TARGET/'bin/Release/net10.0/Bridge.dll'
def build():
    TARGET.mkdir(parents=True,exist_ok=True)
    src=SOURCE/'Bridge'
    adapter=(src/'EngineProtocol.cs').read_text(encoding='utf8')
    src_marker='entity=c.Id,id=c.Card.Id,name=c.Card.Name,text=c.Card.Text,cost=c.Cost,type=c.Card.Type.ToString(),'
    catalog='if(command=="catalog")result='
    assert adapter.count(src_marker)==1 and adapter.count(catalog)==1
    adapter=adapter.replace(src_marker,src_marker+'\n            visibleRaces=c.Card.Races.Select(r=>r.ToString()).Order().ToArray(),')
    adapter=adapter.replace(catalog,'''if(command=="public_minions")result=new {
                    cards=Cards.All.Where(x=>x.Collectible&&x.Type==CardType.MINION).Select(x=>new {
                       id=x.Id,name=x.Name,cost=x.Cost,atk=x.ATK,health=x.Health,text=x.Text,
                       races=x.Races.Select(t=>t.ToString()).Order().ToArray()})};
                else '''+catalog)
    (TARGET/'EngineProtocol.cs').write_text(adapter,encoding='utf8')
    project=(src/'Bridge.csproj').read_text(encoding='utf8')
    ref='<ProjectReference Include="../../../.research/SoloStone/sim/HsSim/HsSim.csproj" />'
    assert ref in project
    project=project.replace(ref,'\n'.join(f'<Reference Include="{n}"><HintPath>{(RUNTIME/"bridge"/(n+".dll")).as_posix()}</HintPath></Reference>' for n in ('HsSim','SabberStoneCore'))+f'\n    <Compile Include="{src.as_posix()}/*.cs" Exclude="{src.as_posix()}/EngineProtocol.cs"/>')
    project=project.replace('../../../.research/',(RUNTIME/'.research').as_posix()+'/')
    proj=TARGET/'Bridge.csproj'
    proj.write_text(project,encoding='utf8')
    cfg=TARGET/'NuGet.Config'
    cfg.write_text('<configuration><packageSources><clear/></packageSources></configuration>',encoding='utf8')
    env=os.environ.copy()
    for k in ('DOTNET_CLI_HOME','TEMP','TMP','TMPDIR','NUGET_PACKAGES','NUGET_HTTP_CACHE_PATH','APPDATA','LOCALAPPDATA'):
        env[k]=str(HERE/'temp')
    env.update(DOTNET_CLI_TELEMETRY_OPTOUT='1', DOTNET_NOLOGO='1', DOTNET_SKIP_FIRST_TIME_EXPERIENCE='1',DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE='1')
    subprocess.run(['dotnet','build',str(proj),'-c','Release','--disable-build-servers','--nologo','-v:q','-p:NuGetAudit=false','-p:RestoreConfigFile='+str(cfg)],cwd=TARGET,env=env,check=True)
    for dep in ('SabberStoneCore.dll','HsSim.dll'):
        assert (BIN.parent/dep).read_bytes()==(RUNTIME/'bridge'/dep).read_bytes()
    print('Adapter',hashlib.sha256(BIN.read_bytes()).hexdigest())
if __name__=='__main__':build()
