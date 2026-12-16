"""Isolated in-memory diagnostic bridge for sample DK hands. No changes to the sealed build."""
import os,subprocess,hashlib
from pilot_entry import HERE, SOURCE, RUNTIME
TARGET=HERE/'diagnostics/Q04_response/reply-build'
BIN=TARGET/'bin/Release/net10.0/Bridge.dll'
CODE=r"""
    static FairBotState template;
    static List<Dictionary<string,object>> beforeReply;
    static object FreezeDK() {
        if(game.Turn!=20 || game.CurrentPlayer.Choice!=null || eventHost.Waiting)throw new Exception("Wrong fork");
        template=FairBotState.Create(game,game.CurrentPlayer.PlayerId,121228,DeckStyle.Tempo,
            new FairOptions{TrackOwnDeck=true,MaterializeOwnDeckTriggers=true});
        beforeReply=events.ToList();
        var player=template.FingerprintGame.CurrentPlayer;
        var dk=player.Opponent;
        return new {hand=dk.HandZone.Count(),masked=dk.HandZone.Count(x=>x is Unknown),
            deck=dk.DeckZone.Count(),maskedDeck=dk.DeckZone.Count(x=>x is Unknown),
            ownCount=player.DeckZone.Count(),omitted=player.DeckZone.Count(x=>x is Unknown)};
    }
    static object SampleDK(JsonElement r) {
        int sample=r.GetProperty("sample").GetInt32();
        string[] cards=r.GetProperty("cards").EnumerateArray().Select(x=>x.GetString()).ToArray();
        var root=template.FingerprintGame.CurrentPlayer.Opponent;
        if(root.HandZone.Count!=4||root.DeckZone.Count!=13||
           root.HandZone.Any(c=>c is not Unknown)||root.DeckZone.Any(c=>c is not Unknown)||
           cards.Length!=17)throw new Exception("Mask mismatch");
        var fork=template.Determinize(cards.Take(4).ToArray(),sample).FingerprintGame;
        var dk=fork.CurrentPlayer.Opponent;
        var old=dk.DeckZone.ToArray();
        for(int i=0;i<old.Length;i++){
            var def=Cards.FromId(cards[4+i]);
            if(def==null||def.ChooseOne)throw new Exception("Invalid prior");
            var replacement=SabberStoneCore.Model.Entities.Entity.FromCard(dk,def,id:old[i].Id);
            dk.DeckZone.Remove(old[i]);dk.DeckZone.Add(replacement,i);
        }
        foreach(var p in new[]{fork.CurrentPlayer,dk}){
            var list=r.GetProperty(p==dk?"dkDeck":"dhDeck").EnumerateArray().Select(x=>Cards.FromId(x.GetString())).ToArray();
            if(list.Length!=30 || list.Any(c=>c==null))throw new Exception("Deck size");
            p.DeckCards.Clear();p.DeckCards.AddRange(list);
        }
        fork.SetRandomSeed(sample);
        eventHost?.Dispose();game=fork;eventHost=new EventDecisionHost(game);events.Clear();events.AddRange(beforeReply);
        faulted=false;verificationOnly=false;observedRestore=null;revision++;
        if(game.CurrentPlayer.Id==dk.Id||game.Turn!=20)throw new Exception("Wrong sample");
        return Snapshot();
    }
"""
def build():
    TARGET.mkdir(parents=True,exist_ok=True)
    src=SOURCE/'Bridge'
    text=(src/'EngineProtocol.cs').read_text(encoding='utf-8')
    start='if(command=="catalog")result='
    assert text.count(start)==1
    text=text.replace(start,'''if(command=="q04_freeze")result=FreezeDK();
                else if(command=="q04_sample")result=SampleDK(r);
                else '''+start)
    text=text[:text.rfind('}')]+CODE+'}\n'
    (TARGET/'EngineProtocol.cs').write_text(text,encoding='utf8')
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
    env.update(DOTNET_CLI_TELEMETRY_OPTOUT='1',DOTNET_NOLOGO='1',DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE='1')
    subprocess.run(['dotnet','build',str(proj),'-c','Release','--disable-build-servers','--nologo','-v:q','-p:NuGetAudit=false','-p:RestoreConfigFile='+str(cfg)],cwd=TARGET,env=env,check=True)
    for dep in ('SabberStoneCore.dll','HsSim.dll'):
        assert (BIN.parent/dep).read_bytes()==(RUNTIME/'bridge'/dep).read_bytes()
    print('Adapter',hashlib.sha256(BIN.read_bytes()).hexdigest())
if __name__=='__main__':build()
