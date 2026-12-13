// Read-only observed-state replay. Never executes effects or invents hidden identities/RNG.
using System.Text.Json;
using SabberStoneCore.Enums;

internal sealed class ReplayTimeline
{
    sealed class EntityState
    {
        public int Id; public string CardId=""; public bool Hidden; public int? InitialOwner;
        public readonly Dictionary<int,int> Tags=new();
        public readonly Dictionary<int,int> DefinitionTags=new();
        public readonly Dictionary<int,int> DormantCachedTags=new();
        public int Tag(int id,int fallback=0)=>Tags.TryGetValue(id,out int n)?n:fallback;
    }
    readonly JsonElement document;
    readonly JsonElement[] timeline;
    readonly Dictionary<int,EntityState> entities=new();
    readonly Dictionary<int,int> players=new(); // player ID -> entity ID
    readonly List<JsonElement> recent=new();
    readonly Stack<JsonElement> blocks=new();
    readonly Stack<JsonElement> subSpells=new();
    readonly Dictionary<int,int> shuffleCounts=new();
    readonly Dictionary<int,JsonElement> choices=new();
    readonly Dictionary<int,JsonElement> answers=new();
    JsonElement options;
    int subSpellStarts,subSpellEnds,boundaryErrors,optionsOwner;
    readonly string replayId;
    int cursor=-1,gameId,revision,unknownApplied;
    bool initial=true;
    const int Zone=49,Controller=50,CardTypeTag=202;
    static int Number(JsonElement e,string key,int fallback=0)=>e.TryGetProperty(key,out var v)&&v.ValueKind==JsonValueKind.Number&&v.TryGetInt32(out int n)?n:fallback;
    static string Text(JsonElement e,string key,string fallback="")=>e.TryGetProperty(key,out var v)&&v.ValueKind==JsonValueKind.String?v.GetString():fallback;
    static int EnumTag(string name,int fallback=-1)=>Enum.TryParse<GameTag>(name,out var t)?(int)t:fallback;
    EntityState Get(int id)
    {
        if(id<=0)throw new ArgumentException("Invalid replay entity ID");
        if(!entities.TryGetValue(id,out var e))entities[id]=e=new EntityState{Id=id};
        return e;
    }
    static void Tags(JsonElement e,string key,Dictionary<int,int> target)
    {
        if(e.TryGetProperty(key,out var tags))foreach(var p in tags.EnumerateObject())target[int.Parse(p.Name)]=p.Value.GetInt32();
    }
    void Upsert(JsonElement row,bool replace=false)
    {
        var e=Get(Number(row,"entity"));
        if(replace){e.Tags.Clear();e.DefinitionTags.Clear();e.DormantCachedTags.Clear();}
        e.CardId=Text(row,"cardId");e.Hidden=e.CardId.Length==0;
        Tags(row,"tags",e.Tags);Tags(row,"definitionTags",e.DefinitionTags);
        if(initial&&e.Tag(Zone)==2)e.InitialOwner=e.Tag(Controller);
    }
    public ReplayTimeline(string id)
    {
        if(id==null||id.Length!=32||id.Any(c=>!Uri.IsHexDigit(c)))throw new ArgumentException("Invalid replay ID");
        replayId=id.ToLowerInvariant();
        string path=Path.GetFullPath(Path.Combine(AppContext.BaseDirectory,"../../../../local/replays",replayId+".ssr.json"));
        if(!File.Exists(path)||new FileInfo(path).Length>64*1024*1024)throw new ArgumentException("Replay is absent or exceeds 64 MiB");
        using var parsed=JsonDocument.Parse(File.ReadAllBytes(path));document=parsed.RootElement.Clone();
        if(Text(document,"format")!="solostone-observed-replay"||Number(document,"version") is not (1 or 2)||Text(document,"replayId")!=replayId)
            throw new ArgumentException("Unsupported replay format or identity mismatch");
        timeline=document.GetProperty("events").EnumerateArray().ToArray();
        if(timeline.Length==0||timeline.Length>200000)throw new ArgumentException("Invalid replay event count");
        for(int i=0;i<timeline.Length;i++)if(Number(timeline[i],"index",-1)!=i)throw new ArgumentException("Non-contiguous replay events");
    }
    void Apply(JsonElement row)
    {
        string op=Text(row,"op");
        switch(op)
        {
            case "create_game":
                entities.Clear();players.Clear();blocks.Clear();subSpells.Clear();initial=true;
                Upsert(row.GetProperty("game"));gameId=Number(row.GetProperty("game"),"entity");
                foreach(var p in row.GetProperty("players").EnumerateArray()){Upsert(p);players.Add(Number(p,"playerId"),Number(p,"entity"));}
                break;
            case "full_entity": Upsert(row,true);break;
            case "show_entity":case "change_entity":
                if(op=="change_entity")Get(Number(row,"entity")).DefinitionTags.Clear();
                Upsert(row);break;
            case "tag_change":
                var e=Get(Number(row,"entity"));
                var dict=row.TryGetProperty("definitionChange",out var def)&&def.GetBoolean()?e.DefinitionTags:e.Tags;
                dict[Number(row,"tag")]=Number(row,"value");e.DormantCachedTags.Remove(Number(row,"tag"));break;
            case "cached_dormant_tag":Get(Number(row,"entity")).DormantCachedTags[Number(row,"tag")]=Number(row,"value");break;
            case "hide_entity":var hidden=Get(Number(row,"entity"));hidden.Hidden=true;hidden.CardId="";hidden.DefinitionTags.Clear();hidden.Tags[Zone]=Number(row,"zone");break;
            case "block_start":blocks.Push(row);initial=false;break;
            case "block_end":if(blocks.Count>0)blocks.Pop();else boundaryErrors++;break;
            case "sub_spell_start":subSpells.Push(row);subSpellStarts++;break;
            case "sub_spell_end":if(subSpells.Count>0)subSpells.Pop();else boundaryErrors++;subSpellEnds++;break;
            case "shuffle_deck":
                int owner=Number(row,"playerId");shuffleCounts[owner]=shuffleCounts.GetValueOrDefault(owner)+1;
                // A shuffle notification carries no permutation. Old positions must not become a fake deck order.
                foreach(var card in entities.Values.Where(e=>e.Tag(Controller)==owner&&e.Tag(Zone)==2))card.Tags.Remove(263);
                break;
            case "entity_choices":
                var offered=row.GetProperty("control");choices[Number(offered,"choiceId")]=offered;break;
            case "entities_chosen":
                var chosen=row.GetProperty("control");int choiceId=Number(chosen,"choiceId");
                choices.Remove(choiceId);answers[choiceId]=chosen;break;
            case "all_options":
                options=row.GetProperty("control");optionsOwner=players.FirstOrDefault(p=>Get(p.Value).Tag(23)==1).Key;break;
            case "reset_game":
                entities.Clear();players.Clear();choices.Clear();answers.Clear();shuffleCounts.Clear();options=default;optionsOwner=0;initial=false;
                // RESET republishes CreateGame inside an existing rewind effect block.
                // Keep that block envelope so its following end remains balanced.
                if(row.TryGetProperty("game",out var resetGame)) {
                    Upsert(resetGame);gameId=Number(resetGame,"entity");
                    foreach(var p in row.GetProperty("players").EnumerateArray()){Upsert(p);players.Add(Number(p,"playerId"),Number(p,"entity"));}
                } else {gameId=0;unknownApplied++;}
                break;
            case "meta_data":break;
            default:unknownApplied++;break;
        }
        if(op=="block_start"||op=="shuffle_deck"||op=="entities_chosen"||op.StartsWith("unknown_")){recent.Add(row);if(recent.Count>30)recent.RemoveAt(0);}
    }
    public object Seek(int index)
    {
        if(index < -1 || index>=timeline.Length)throw new ArgumentException("Replay event index is out of range");
        if(index<cursor){entities.Clear();players.Clear();recent.Clear();blocks.Clear();subSpells.Clear();shuffleCounts.Clear();choices.Clear();answers.Clear();options=default;optionsOwner=0;
            cursor=-1;gameId=0;unknownApplied=0;subSpellStarts=0;subSpellEnds=0;boundaryErrors=0;initial=true;}
        while(cursor<index)Apply(timeline[++cursor]);
        revision++;return Snapshot();
    }
    public int LastIndex=>timeline.Length-1;
    JsonElement Definition(EntityState e)
    {
        if(!e.Hidden&&document.GetProperty("cardDefinitions").TryGetProperty(e.CardId,out var d))return d;
        return default;
    }
    int Value(EntityState e,int tag,string property=null,int fallback=0)
    {
        if(e.Tags.TryGetValue(tag,out int n))return n;
        if(e.DefinitionTags.TryGetValue(tag,out n))return n;
        var d=Definition(e);
        if(d.ValueKind==JsonValueKind.Object){
            if(d.TryGetProperty("tags",out var tags)&&tags.TryGetProperty(((GameTag)tag).ToString(),out var v)&&v.TryGetInt32(out n))return n;
            if(property!=null)return Number(d,property,fallback);
        }
        return fallback;
    }
    int Type(EntityState e)=>Value(e,CardTypeTag);
    object Card(EntityState e)
    {
        if(e==null)return null;
        var d=Definition(e);bool known=!e.Hidden&&e.CardId.Length>0;
        string name=d.ValueKind==JsonValueKind.Object?Text(d,"name",e.CardId):known?e.CardId:"未知卡牌";
        int hp=Value(e,45,"health"),damage=Value(e,44),type=Type(e);
        return new {entity=e.Id,id=known?e.CardId:"",name,text=d.ValueKind==JsonValueKind.Object?Text(d,"text"):"",
            identityKnown=known, cost=known?(int?)Value(e,48,"cost"):null,
            type=Enum.IsDefined(typeof(CardType),type)?((CardType)type).ToString():"UNKNOWN",
            atk=Value(e,47,"attack"),health=hp-damage,maxHealth=hp,damage,armor=Value(e,292),
            durability=type==7?(int?)(Value(e,187,"durability")-damage):null,
            taunt=Value(e,190)>0,frozen=Value(e,260)>0,shield=Value(e,194)>0,dormant=Value(e,EnumTag("DORMANT"))>0,
            elusive=false,passive=false,secret=Value(e,219)>0,assembled=false,assembleRecipe=new[]{0,0,0},
            darkGifts=Array.Empty<object>(),illusionStatus=(string)null,zone=e.Tag(Zone),zonePosition=e.Tag(263),
            origin=e.InitialOwner.HasValue?(e.InitialOwner==e.Tag(Controller)?"initial_deck":"foreign_initial_owner"):"unknown_from_recording"};
    }
    public object Snapshot()
    {
        EntityState game=entities.GetValueOrDefault(gameId);
        int turn=game?.Tag(20)??0;
        int current=players.Values.FirstOrDefault(id=>Get(id).Tag(23)==1);
        return new {engine="SoloStone Bridge / observed replay",mode="replay",seed=(int?)null,revision,faulted=false,
            turn,step="REPLAY",over=game?.Tag(204)==3,current,viewer=(int?)null,eventDecision=false,canSave=false,
            readOnly=true,actions=Array.Empty<object>(),choice=(object)null,
            replay=new {id=replayId,eventIndex=cursor,eventCount=timeline.Length,
                packetIndex=cursor>=0?Number(timeline[cursor],"packet"):-1,complete=cursor==LastIndex,
                semanticCoverage="partial",unknownEventsApplied=unknownApplied,blockDepth=blocks.Count,
                subSpellDepth=subSpells.Count,subSpellStarts,subSpellEnds,boundaryErrors,shuffleCounts,
                pendingChoices=choices.Values.ToArray(),recordedAnswers=answers.Values.ToArray(),
                lastOptions=options.ValueKind==JsonValueKind.Object?(object)options:null,lastOptionsPlayerId=optionsOwner,
                continuation=new {ready=false,resolutionBoundary=blocks.Count==0&&subSpells.Count==0,
                    blockers=new[]{"official_rng_unavailable","hidden_identities_or_order_unavailable","native_triggers_and_enchantments_not_reconstructed","observed_options_not_engine_action_handles"}},
                canContinue=false,source=document.GetProperty("source"),limitations=document.GetProperty("limitations"),
                cardCompatibility=document.GetProperty("cardCompatibility"),unknownSemantics=document.GetProperty("unknownSemantics")},
            players=players.OrderBy(p=>p.Key).Select(p=>{
                var owner=Get(p.Value);var owned=entities.Values.Where(e=>e.Tag(Controller)==p.Key).ToArray();
                EntityState[] InZone(int zone)=>owned.Where(e=>e.Tag(Zone)==zone).OrderBy(e=>e.Tag(263)).ThenBy(e=>e.Id).ToArray();
                var hero=entities.GetValueOrDefault(owner.Tag(27))??InZone(1).FirstOrDefault(e=>Type(e)==3);
                var hand=InZone(3);var secrets=InZone(7);
                int mana=owner.Tag(26),used=owner.Tag(25),locked=owner.Tag(EnumTag("OVERLOAD_LOCKED"));
                int result=owner.Tag(17);
                return new {entity=p.Value,playerId=p.Key,name=$"玩家 {p.Key}（录像席位）",hero=Card(hero),
                    power=Card(InZone(1).FirstOrDefault(e=>Type(e)==10)),secondaryPower=(object)null,
                    weapon=Card(InZone(1).FirstOrDefault(e=>Type(e)==7)),mana=Math.Max(0,mana-used-locked),maxMana=mana,
                    deck=InZone(2).Length,handCount=hand.Length,hand=hand.Select(Card),
                    deckOrderKnown=InZone(2).Length==0||InZone(2).All(e=>e.Tag(263)>0)&&InZone(2).Select(e=>e.Tag(263)).Distinct().Count()==InZone(2).Length,
                    field=InZone(1).Where(e=>Type(e)==4||Type(e)==39).Select(Card),secretCount=secrets.Length,secrets=secrets.Select(Card),
                    corpses=owner.Tag(EnumTag("CORPSES")),overloadPending=owner.Tag(EnumTag("OVERLOAD_OWED")),overloadLocked=locked,
                    result=Enum.IsDefined(typeof(PlayState),result)?((PlayState)result).ToString():"UNKNOWN"};
            }).ToArray(),
            events=recent.Select(e=>new {turn,kind=Text(e,"op"),source=Number(e,"source"),target=Number(e,"target"),eventIndex=Number(e,"index"),label="录像事件"}),
            observedEntities=entities.Values.OrderBy(e=>e.Id).Select(e=>new {entity=e.Id,cardId=e.Hidden?"":e.CardId,
                identityKnown=!e.Hidden&&e.CardId.Length>0,tags=e.Tags,definitionTags=e.DefinitionTags,initialDeckOwner=e.InitialOwner}),
            backendNotice="录像观察状态；未知事件保留，不能直接续玩"};
    }
}
