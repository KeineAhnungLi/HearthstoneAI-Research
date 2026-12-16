"""Local, isolated r302 bridge. Add a masked in-turn scoring probe; do not change
card rules, original ai_turn_preview, frozen engine or weights."""
import os,subprocess,hashlib
from pilot_entry import HERE,SOURCE,RUNTIME
from q04_build_reply import CODE as SAMPLE_FIXTURE
TARGET=HERE/'diagnostics/hybrid_v2/build'
BIN=TARGET/'bin/Release/net10.0/Bridge.dll'
def edit(s,old,new):
    assert s.count(old)==1,old
    return s.replace(old,new)

MASK=r'''
    static Game planSource,planTemplate;
    static int planRevision=-1;
    static Game PlanningClone() {
        if(!Object.ReferenceEquals(planSource,game)||planRevision!=revision) {
            var v=FairBotState.Create(game,game.CurrentPlayer.PlayerId,27191,DeckStyle.Tempo,new FairOptions());
            var t=v.FingerprintGame;
            // DeckCards holds the player's registered list, never the remaining draw order.
            // Masking wipes this too and would incorrectly disable "started in deck".
            var listed=game.CurrentPlayer.DeckCards.OrderBy(c=>c.Id).ToArray();
            t.CurrentPlayer.DeckCards.Clear();
            t.CurrentPlayer.DeckCards.AddRange(listed);
            if (t.CurrentOpponent.HandZone.Any(x=>x is not Unknown)
                ||t.CurrentOpponent.DeckZone.Any(x=>x is not Unknown)
                ||t.CurrentPlayer.DeckZone.Any(x=>x is not Unknown))throw new InvalidOperationException("masked zones not guaranteed");
            planTemplate=t;planSource=game;planRevision=revision;
        }
        return planTemplate.CloneExact(history:false);
    }
'''
def build():
    TARGET.mkdir(parents=True,exist_ok=True)
    src=SOURCE/'Bridge'
    text=(src/'EngineProtocol.cs').read_text(encoding='utf-8')
    text=edit(text,'entity=c.Id,id=c.Card.Id,name=c.Card.Name,text=c.Card.Text,cost=c.Cost,type=c.Card.Type.ToString(),',
        'entity=c.Id,id=c.Card.Id,name=c.Card.Name,text=c.Card.Text,cost=c.Cost,type=c.Card.Type.ToString(),visibleRaces=c.Card.Races.Select(t=>t.ToString()).Order().ToArray(),')
    text=edit(text,'mana=p.RemainingMana,maxMana=p.BaseMana,','nextFatigue=p.Hero.Fatigue+1,mana=p.RemainingMana,maxMana=p.BaseMana,')
    text=edit(text,'if(command=="catalog")result=',r'''if(command=="q04_freeze")result=FreezeDK();
                else if(command=="q04_sample")result=SampleDK(r);
                else if(command=="plan_preview")result=PlanGuard(r,true);
                else if(command=="public_minions")result=new {
                    cards=Cards.All.Where(x=>x.Collectible&&x.Type==CardType.MINION).Select(x=>new {
                       id=x.Id,name=x.Name,cost=x.Cost,atk=x.ATK,health=x.Health,text=x.Text,
                       races=x.Races.Select(t=>t.ToString()).Order().ToArray()})};
                else if(command=="catalog")result=''')
    guard=(src/'TurnGuard.cs').read_text(encoding='utf8')
    guard=guard[guard.index('    static object Guard('):guard.rfind('}')]
    guard=edit(guard,'static object Guard(','static object PlanGuard(')
    guard=edit(guard,'var branch=game.CloneExact(history:false);','var branch=PlanningClone();')
    guard=edit(guard,'var turnBefore=branch.Turn;', '''var turnBefore=branch.Turn;
                // Never materialize opponent draws across a handoff in the scoring path.
                if(end)return new {status="ended"};''')
    guard=edit(guard,'if(!actor.DeckZone.Select(c=>c.Id).Order().SequenceEqual(ownDeck))',
        '''if(!actor.DeckZone.Select(c=>c.Id).Order().SequenceEqual(ownDeck)
                    && !(actor.DeckZone.Count==ownDeck.Length+1 && ownDeck.All(k=>actor.DeckZone.Any(x=>x.Id==k))
                        && action is ChooseTask && actor.DeckZone.Any(x=>!ownDeck.Contains(x.Id))))''')
    # Draws of anonymous enemy cards, notably Chillfallen Baron, change count only.
    guard=edit(guard,'||!end&&(removed.Length!=0||!enemy.HandZone.Select(c=>c.Id).Order().SequenceEqual(enemyHand))',
        '''||!end&&(enemy.HandZone.Any(x=>x is not Unknown)||enemy.DeckZone.Any(x=>x is not Unknown)
                    ||removed.Length>1||enemyHand.Any(k=>!enemy.HandZone.Any(x=>x.Id==k))
                    ||enemy.HandZone.Count!=enemyHand.Length+removed.Length)''')
    text=text[:text.rfind('}')]+SAMPLE_FIXTURE+MASK+guard+'}\n'
    (TARGET/'EngineProtocol.cs').write_text(text,encoding='utf8')
    project=(src/'Bridge.csproj').read_text(encoding='utf8')
    ref='<ProjectReference Include="../../../.research/SoloStone/sim/HsSim/HsSim.csproj" />'
    project=edit(project,ref,'\n'.join(f'<Reference Include="{n}"><HintPath>{(RUNTIME/"bridge"/(n+".dll")).as_posix()}</HintPath></Reference>' for n in ('HsSim','SabberStoneCore'))+f'\n    <Compile Include="{src.as_posix()}/*.cs" Exclude="{src.as_posix()}/EngineProtocol.cs"/>')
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
