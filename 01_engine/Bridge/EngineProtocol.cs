// Transport only. Card rules remain in the linked SoloStone assembly.
using System.Text.Json;
using HsSim;
using SabberStoneCore.Actions;
using SabberStoneCore.Enums;
using SabberStoneCore.Exceptions;
using SabberStoneCore.Loader;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.PlayerTasks;

static partial class EngineProtocol
{
    sealed class RecordedTargetMismatchException(string message) : InvalidOperationException(message) { }

    static readonly TextWriter Output = new StreamWriter(Console.OpenStandardOutput()) { AutoFlush = true };
    static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy=JsonNamingPolicy.CamelCase };
    static Game game;
    static ReplayTimeline replay;
    static EventDecisionHost eventHost;
    static int revision, seed;
    static bool faulted;
    static bool verificationOnly;
    static Game verificationProbeBase;
    static string verificationProbeKey;
    static string verificationProbeChoice;
    static int verificationProbeTarget;
    static int verificationProbeReadySource;
    static int verificationProbeRevision;
    static ObservedRestoreResult observedRestore;
    static readonly Lazy<OfflinePoolManifest> WebPools = new(()=>OfflinePoolPolicy.LoadMeta("black-empire").BuildManifest(new[]{"TIME_052"}));
    static readonly List<Dictionary<string,object>> events = new();
    static readonly string SaveDirectory=Path.GetFullPath(Path.Combine(AppContext.BaseDirectory,"../../../../local/saves"));
    static IPlayable Entity(int id) => game.IdEntityDic.TryGetValue(id,out var e)?e:null;
    static object CardView(IPlayable c)
    {
        if(c==null)return null;
        var character=c as ICharacter;
        bool dormant = c is Minion sleeper && sleeper.IsDormant;
        bool printedSleepingStats = c is Minion patriarch && DormantRules.ShowsPrintedPatriarchStats(patriarch);
        bool maskedGift = dormant && c.AppliedEnchantments?.Any(e => e.Card.Id == "EDR_100t13e") == true;
        var gifts=DarkGifts.GiftsOf(c);
        var illusion=PayloadRules.Entries(c,NativeTailRules.IllusionKey).FirstOrDefault();
        int first=c.Card[AssembleRules.FirstHalf],second=c.Card[AssembleRules.SecondHalf];
        var donor=first==0?null:Cards.FromAssetId(first==c.Card.AssetId?second:first);
        int? verificationQuotedAmount=null;
        string verificationQuotedKind=null;
        int spellpower=c[GameTag.SPELLPOWER];
        if(verificationOnly) {
            if(c is Spell && c.Zone?.Type==Zone.HAND)
                spellpower+=CompositeLocationRules.PendingSpellPower(c.Controller);
            else if(c is Hero && spellpower==0 && CompositeLocationRules.PendingSpellPower(c.Controller)>0)
                spellpower=1;
        }
        if(verificationOnly&&c is not Unknown&&c.Zone?.Type==Zone.HAND&&c.Controller==c.Game.CurrentPlayer) {
            var quote=CostRules.Quote(c.Controller,c);
            verificationQuotedAmount=quote.Amount;
            verificationQuotedKind=quote.Kind.ToString().ToLowerInvariant();
        }
        return new {
            entity=c.Id,id=c.Card.Id,name=c.Card.Name,text=c.Card.Text,cost=c.Cost,type=c.Card.Type.ToString(),visibleRaces=c.Card.Races.Select(t=>t.ToString()).Order().ToArray(),
            displayedCreator=c[GameTag.DISPLAYED_CREATOR],baseCost=c.Card.Cost,baseAtk=c.Card.ATK,baseHealth=c.Card.Health,
            verificationQuotedAmount,verificationQuotedKind,
            verificationGhuunBudget=verificationOnly&&c.Card.Id=="BE_287"?(int?)c[GameTag.TAG_SCRIPT_DATA_NUM_1]:null,
            verificationBroodwatcherRemaining=verificationOnly&&c.Card.Id=="CATA_132"?(int?)c[GameTag.TAG_SCRIPT_DATA_NUM_1]:null,
            verificationFelwoodRemaining=verificationOnly&&c.Card.Id=="CATA_131"?(int?)c[GameTag.TAG_SCRIPT_DATA_NUM_1]:null,
            verificationTrialComponents=verificationOnly&&c.Card.Id is "CAP_405tb1" or "CAP_405tb2" or "CAP_405tb3"
                ?new[]{c[GameTag.MODULAR_ENTITY_PART_1],c[GameTag.MODULAR_ENTITY_PART_2]}:null,
            verificationTreantSpell=verificationOnly&&c.Card.Id=="MEND_046t"?PayloadRules.Entries(c,1).FirstOrDefault()?.Card.Id:null,
            verificationFrostmourneKills=verificationOnly&&c.Card.Id=="CORE_RLK_086"
                ?PayloadRules.Entries(c,DeathContextRules.KillKey).Select(k=>k.Card.Id).ToArray():null,
            verificationVoidSoulTier=verificationOnly&&c.Card.Id=="JAIL_732"?(int?)c[GameTag.TAG_SCRIPT_DATA_NUM_1]:null,
            verificationIgnoresTaunt=verificationOnly&&character!=null&&CombatRules.IgnoresTaunt(character),
            verificationFinsCopy=verificationOnly&&TemporaryRules.IsFinsCopy(c),
            verificationHeldOpponentCopy=verificationOnly&&c.Card.Id=="JAIL_432"&&PayloadRules.HeldOpponentCopy(c),
            verificationBaseShadowWatcher=verificationOnly&&c.Card.Id=="CORE_RLK_567"&&c.Zone?.Type==Zone.HAND
                &&c.AppliedEnchantments?.Count(e=>e.Card.Id=="RLK_567e2"&&e.Creator==c&&e.Target==c
                    &&e.ActivatedTrigger!=null)==1,
            verificationStormComponents=verificationOnly&&c.Card.Id=="ICC_828t"
                ?new[]{c.Card[GameTag.MODULAR_ENTITY_PART_1],c.Card[GameTag.MODULAR_ENTITY_PART_2]}:null,
            atk=printedSleepingStats?c.Card.ATK:character?.AttackDamage ?? (c is Weapon w?w.AttackDamage:0),
            health=printedSleepingStats?c.Card.Health-character.Damage:character?.Health,
            maxHealth=printedSleepingStats?c.Card.Health:character==null?(int?)null:character.Health+character.Damage,
            damage=character?.Damage??c[GameTag.DAMAGE],
            armor=c is Hero h?(h.Zone?.Type==Zone.HAND?h.Card[GameTag.ARMOR]:h.Armor):0,
            durability=c is Weapon weapon?(int?)weapon.Durability:c is BoardObject b?b.Durability:null,
            taunt=c is Minion sleeping&&sleeping.IsDormant?false:character?.HasTaunt??false,frozen=character?.IsFrozen??false,
            shield=!maskedGift&&c is Character shielded&&shielded.HasDivineShield,dormant,
            prepared=c[GameTag.PREPARED]!=0,preparing=c[GameTag.PREPARING]!=0,
            objectiveRemaining=c.Zone?.Type!=Zone.SECRET?null:ObjectiveRules.IsObjective(c)?(int?)ObjectiveRules.Remaining(c)
                :c is Spell auraSpell&&auraSpell.IsAura?AuraSpellRules.Remaining(auraSpell):null,
            verificationObjectivePaidCost=verificationOnly&&c.Card.Id=="TTN_851"&&c.Zone?.Type==Zone.SECRET
                ?c.Game.HistoryFacts.Query.LatestPlay(c.Id)?.PaidCost:null,
            exhausted=c.IsExhausted,attacksThisTurn=c[GameTag.NUM_ATTACKS_THIS_TURN],
            rush=c[GameTag.RUSH]>0,charge=c[GameTag.CHARGE]>0,
            windfury=!maskedGift&&(c[GameTag.WINDFURY]>0||c[GameTag.MEGA_WINDFURY]>0),megaWindfury=!maskedGift&&c[GameTag.MEGA_WINDFURY]>0,
            lifesteal=c[GameTag.LIFESTEAL]>0,poisonous=c[GameTag.POISONOUS]>0,reborn=c[GameTag.REBORN]>0,
            silenced=c[GameTag.SILENCED]>0,spellpower,
            effects=c.AppliedEnchantments?.Select(e=>new{id=e.Card.Id,name=e.Card.Name,text=e.Card.Text,untilEndOfTurn=e.IsOneTurnActive,
                verificationCreator=verificationOnly?(int?)e.Creator?.Id:null,
                verificationFlameRemaining=verificationOnly&&e.Card.Id=="FIR_928e3"&&e.ActivatedTrigger!=null
                    ?(int?)e.ScriptTag2:null,
                verificationSlime=verificationOnly&&e.Card.Id=="CAP_805e"&&e.CapturedCard!=null
                    ?new {cardId=e.CapturedCard.Id,upper=e.CapturedCard[AssembleRules.FirstHalf],
                        lower=e.CapturedCard[AssembleRules.SecondHalf]}:null,
                verificationDrawLink=verificationOnly&&e.Card.Id=="TLC_603e"?(int?)e.ScriptTag1:null,
                verificationSymbiosis=verificationOnly&&e.Card.Id=="CATA_139e"?new[]{e.ScriptTag1,e.ScriptTag2}:null,
                publicReturn=e.Card.Id=="CATA_567e"&&c.Zone?.Type==Zone.PLAY?e.CapturedCard?.Id:null}),
            elusive=character!=null&&character.CantBeTargetedBySpells&&character.CantBeTargetedByHeroPowers,
            passive=c is HeroPower hp&&hp.IsPassiveHeroPower,secret=c is Spell sp&&sp.IsSecret,
            verificationPotionComponents=verificationOnly&&c.Card.Id=="JAIL_504t3p"
                ?new[]{c.Card[GameTag.MODULAR_ENTITY_PART_1],c.Card[GameTag.MODULAR_ENTITY_PART_2]}:null,
            verificationTorchDamage=verificationOnly&&c.Card.Id=="CATA_585"?c[GameTag.TAG_SCRIPT_DATA_NUM_1]:0,
            verificationGroveDraw=verificationOnly&&c.Card.Id=="FIR_911"&&c[(GameTag)990202]==c.Game.Turn?c[(GameTag)990201]:0,
            verificationRafaamLastStandDamage=verificationOnly&&c.Card.Id=="CATA_498"?c[GameTag.TAG_SCRIPT_DATA_NUM_1]:0,
            verificationBulbTier=verificationOnly&&c.Card.Id=="MEND_100t"?c[GameTag.TAG_SCRIPT_DATA_NUM_1]:0,
            verificationAmalgamCount=verificationOnly&&c.Card.Id=="ETC_409"?c[GameTag.TAG_SCRIPT_DATA_NUM_1]:0,
            verificationBlackwingBreathDamage=verificationOnly&&c.Card.Id=="CATA_464t"?(int?)c[GameTag.TAG_SCRIPT_DATA_NUM_1]:null,
            assembled=c.Card[AssembleRules.FirstHalf]!=0,
            assembleRecipe=new[]{c.Card.AssetId,c.Card[AssembleRules.FirstHalf],c.Card[AssembleRules.SecondHalf]},
            verificationEliseLocationRecipe=verificationOnly&&c.Card.Id is "TLC_100t1" or "TLC_100t2" or "TLC_100t3"
                ?new[]{c.Card[GameTag.MODULAR_ENTITY_PART_1],c.Card[GameTag.MODULAR_ENTITY_PART_2]}:null,
            assembleParts=first==0?null:new {header=Cards.FromAssetId(first)?.Id,payload=Cards.FromAssetId(second)?.Id},
            assembleOption=donor==null?null:new{donor=donor.Id,name=donor.Name,half=first==c.Card.AssetId?1:0,
                text=AssembleCatalog.Half(donor,first!=c.Card.AssetId)},
            darkGifts=gifts.Select(e=>new {id=e.Card.Id,name=e.Card.Name,text=e.Card.Text}),
            illusionStatus=illusion==null?null:illusion[PayloadRules.Value]==1?"illusion":"real"
        };
    }
    static List<PlayerTask> Legal()=>faulted||game.State==State.COMPLETE?new():eventHost?.Waiting==true
        ? game.ControllerById(eventHost.OwnerId).Choice.Choices.OrderBy(id=>id)
            .Select(id=>(PlayerTask)ChooseTask.Pick(game.ControllerById(eventHost.OwnerId),id)).ToList()
        : Simulation.Legal(game).Where(a=>a.PlayerTaskType!=PlayerTaskType.CONCEDE).ToList();
    internal static Dictionary<string,object> ActionView(PlayerTask a)
    {
        bool mull=a.Controller.Choice?.ChoiceType==ChoiceType.MULLIGAN;
        var kind=a.PlayerTaskType switch {
            PlayerTaskType.CHOOSE=>mull?"mulligan":"choice",PlayerTaskType.END_TURN=>"end",
            PlayerTaskType.HERO_ATTACK or PlayerTaskType.MINION_ATTACK=>"attack",PlayerTaskType.HERO_POWER=>"power",
            PlayerTaskType.PLAY_CARD=>"play",PlayerTaskType.TRADE_CARD=>"trade",PlayerTaskType.PREPARE_CARD=>"prepare",
            _=>"activate"
        };
        var source=a.PlayerTaskType==PlayerTaskType.HERO_ATTACK?a.Controller.Hero:
            a.PlayerTaskType==PlayerTaskType.HERO_POWER?(a.Source??a.Controller.Hero.HeroPower):a.Source;
        var d=new Dictionary<string,object> { ["kind"]=kind,["source"]=source?.Id,["target"]=a.ActionTarget?.Id,
            ["player"]=a.Controller.Id,["label"]=a.ToString(),["card"]=source?.Card.Id,
            ["index"]=a is PlayCardTask play?(object)play.ZonePosition:null };
        if(a is ChooseTask choose) {
            if(mull) {var replace=a.Controller.Choice.Choices.Except(choose.Choices).ToArray(); d["replace"]=replace; d["label"]=replace.Length==0?"保留起手牌":$"更换 {replace.Length} 张起手牌";}
            else d["option"]=choose.Choices.FirstOrDefault();
        }
        if(a.ChooseOne>0) d["chooseOrdinal"]=a.ChooseOne;
        if(a.ChooseOne>0&&a.Source?.ChooseOnePlayables is { } branches&&branches.Length>=a.ChooseOne
            &&branches[a.ChooseOne-1]?.Card is Card branch) {
            d["choose"]=branch.Id;d["chooseName"]=branch.Name;d["chooseText"]=branch.Text;
        }
        return d;
    }
    static object Snapshot(Game preview=null, IEnumerable<Dictionary<string,object>> previewEvents=null)
    {
        var game=preview??EngineProtocol.game;
        var actions=preview==null?Legal():Simulation.Legal(preview).Where(a=>a.PlayerTaskType!=PlayerTaskType.CONCEDE).ToList();
        IPlayable Find(int id)=>game.IdEntityDic.TryGetValue(id,out var e)?e:null;
        var actor=actions.FirstOrDefault()?.Controller??game.CurrentPlayer;
        var choice=actor.Choice;
        var assembleBody=AssembleRules.PreviewBody(game);
        return new {engine="SoloStone / SabberStone",ruleset=Balance3702.Id,mode="duel",seed,revision,faulted,turn=game.Turn,step=game.Step.ToString(),
            over=game.State==State.COMPLETE,current=actor.Id,turnOwner=game.CurrentPlayer.Id,viewer=(int?)null,eventDecision=preview==null&&eventHost?.Waiting==true,
            eventContinuation="checkpoint_journal_v1",canSave=!faulted&&observedRestore==null,
            verificationDrawCount=verificationOnly?(long?)game.VerificationRandomDrawCount:null,
            restore=observedRestore==null?null:new {ready=observedRestore.Limitations.Count==0,
                limitations=observedRestore.Limitations.Distinct(),restored=observedRestore.Restored,
                entityMap=observedRestore.EntityMap,imputedEntities=observedRestore.ImputedEntities},
            actions=actions.Select(ActionView),events=(previewEvents??events).TakeLast(30),
            choice=choice==null||choice.ChoiceType==ChoiceType.MULLIGAN?null:new {player=actor.Id,
                kind=assembleBody!=null?"assemble":choice.ChoiceAction==ChoiceAction.REWIND?"rewind":"discover",
                verificationSource=verificationOnly?(int?)choice.SourceId:null,
                verificationDarkGiftParent=verificationOnly&&Find(choice.SourceId) is IPlayable executor
                    &&executor.Card.Id=="EDR_102t"?(int?)executor[GameTag.CREATOR]:null,
                title=assembleBody!=null?"拼装：选择要替换的半段":"选择效果或卡牌",
                description=assembleBody!=null?"左右为材料，中间预览结果；禁配半段不显示。卡池依据已标注版本的资料。":"由 SoloStone 返回的候选；候选池可能受限。",
                resultType=assembleBody!=null&&Find(choice.SourceId)?.Card.Id=="BE_004"?"HERO_POWER":"MINION",baseCard=CardView(assembleBody),
                limitedPool=true,cards=choice.Choices.Select(id=>CardView(Find(id)))},
            players=new[]{game.Player1,game.Player2}.Select(p=>new {entity=p.Id,name=p.Name,hero=CardView(p.Hero),
                power=CardView(p.Hero.HeroPower),secondaryPower=CardView(p.SecondaryHeroPower),weapon=CardView(p.Hero.Weapon),
                nextFatigue=p.Hero.Fatigue+1,mana=p.RemainingMana,maxMana=p.BaseMana,deck=p.DeckZone.Count,handCount=p.HandZone.Count,
                verificationDeck=verificationOnly?p.DeckZone.Select(c=>c.Id).ToArray():null,
                verificationTreasureFiendPairs=verificationOnly?p.AppliedEnchantments?.Where(e=>e.Card.Id=="BE_EVENT_103e")
                    .Select(e=>new {source=e.Creator?.Id,first=e.ScriptTag1,second=e.ScriptTag2}).ToArray():null,
                verificationPreparation=verificationOnly&&p.AppliedEnchantments?.Any(e=>e.Card.Id=="EX1_145o"&&e.OngoingEffect!=null)==true,
                verificationRepeatPayloads=verificationOnly?RepeatRules.ActivePayloadRecipes(p):null,
                verificationSchoolRepeatMask=verificationOnly?RepeatRules.ActiveSchoolRepeatMask(p):0,
                verificationHolmesWatchSources=verificationOnly?p.AppliedEnchantments?.Where(e=>e.Card.Id=="JAIL_851e"
                    &&e.ActivatedTrigger!=null&&e[DiscoverRealRules.WatchedDefinition]>0)
                    .Select(e=>e.Creator?.Id??0).ToArray():null,
                verificationGeddonSources=verificationOnly?p.AppliedEnchantments?.Where(e=>e.Card.Id=="CATA_591e"
                    &&e.Power?.PowerTask!=null).Select(e=>e.Creator?.Id??0).ToArray():null,
                verificationChefClocks=verificationOnly?p.AppliedEnchantments?.Where(e=>e.Card.Id=="JAIL_860e"
                    &&e.ActivatedTrigger!=null).Select(e=>new {source=e.Creator?.Id, remaining=e[(GameTag)32801]}).ToArray():null,
                verificationSeteshTimers=verificationOnly?p.AppliedEnchantments?.Where(e=>e.Card.Id=="BE_557e2")
                    .Select(e=>new {source=e.Creator?.Id,remaining=e.ScriptTag1}).ToArray():null,
                verificationLashDiscounts=verificationOnly?p.AppliedEnchantments?.Where(e=>e.Card.Id=="BE_771e")
                    .Select(e=>new {entity=e.Id,creator=e.Creator?.Id,target=e.Target?.Id,
                        creatorDbf=e[(GameTag)1284],amount=e[(GameTag)1556]}).ToArray():null,
                verificationWhisperDiscounts=verificationOnly?p.AppliedEnchantments?.Where(e=>e.Card.Id=="BE_EVENT_108e")
                    .Select(e=>new {entity=e.Id,creator=e.Creator?.Id,target=e.Target?.Id,
                        creatorDbf=e[(GameTag)1284],amount=e[(GameTag)1556]}).ToArray():null,
                verificationDomainCount=verificationOnly?p.AppliedEnchantments?.Count(e=>e.Card.Id=="BE_784t4e")??0:0,
                verificationChronikarTimers=verificationOnly?p.AppliedEnchantments?.Where(e=>e.Card.Id=="END_006e")
                    .Select(e=>new {source=e.Creator?.Id??0,remaining=e.ScriptTag1}).ToArray():null,
                hand=p.HandZone.Select(CardView),field=p.BoardZone.Slots.Select(CardView),secretCount=p.SecretZone.Count,secrets=p.SecretZone.Select(CardView),
                corpses=CorpseRules.Available(p),overloadPending=p.OverloadOwed,overloadLocked=p.OverloadLocked,result=p.PlayState.ToString()})};
    }
    static void New(JsonElement r)
    {
        observedRestore=null;
        eventHost?.Dispose();eventHost=null;
        seed=r.GetProperty("seed").GetInt32();
        DeckSpec Deck(JsonElement d,string id)=>new(id,d.GetProperty("hero").GetString(),d.GetProperty("name").GetString(),d.GetProperty("cards").EnumerateArray().Select(x=>x.GetString()).ToArray()) {
            Sideboards=d.TryGetProperty("sideboards",out var sideboards)
                ? sideboards.EnumerateObject().ToDictionary(p=>p.Name,p=>p.Value.EnumerateArray().Select(x=>x.GetString()).ToArray())
                : new Dictionary<string,string[]>()
        };
        var decks=r.GetProperty("decks").EnumerateArray().ToArray();
        var first=Deck(decks[0],"web-player");var second=Deck(decks[1],"web-opponent");
        var record=new GameRecord {Id="web-local",Suite="standard-spike1",Player=first.Id,Opponent=second.Id,Seed=seed,Policy="manual"};
        game=Simulation.Create(record,pools:WebPools.Value,playerDeck:first,opponentDeck:second,startPlayer:-1);events.Clear();revision++;faulted=false;verificationOnly=false;
        eventHost=new EventDecisionHost(game);
    }
    static void Act(JsonElement r)
    {
        if(observedRestore?.Limitations.Count>0)throw new ArgumentException("此录像节点尚有未恢复规则，只能分析候选；不能冒充完整可执行状态");
        if(r.GetProperty("revision").GetInt32()!=revision)throw new ArgumentException("状态已更新，请刷新后操作");
        var actions=Legal();int index=r.GetProperty("index").GetInt32();
        if(index<0||index>=actions.Count)throw new ArgumentException("不是当前合法操作");
        if (verificationOnly && r.TryGetProperty("verificationFinsOpening", out var opening)
            && opening.ValueKind==JsonValueKind.Array && actions[index] is PlayCardTask fins
            && fins.Source.Card.Id=="TIME_706") {
            var copies = opening.EnumerateArray().ToArray();
            bool opaque = copies.All(x => x.ValueKind == JsonValueKind.Null);
            var cards = copies.Select(x => opaque ? Unknown.UnknownCard : Cards.FromId(x.GetString())).ToArray();
            if (cards.Length is <1 or >4 || !opaque && cards.Any(x=>x==null||x.Type is not (CardType.MINION or CardType.SPELL or CardType.WEAPON or CardType.HERO or CardType.LOCATION)))
                throw new ArgumentException("Invalid recorded opening hand for The Fins Beyond Time");
            TurnQueueRules.SetOpening(game.CurrentPlayer,cards);
        }
        if (verificationOnly && r.TryGetProperty("verificationFixedChoice", out var fixedChoice)
            && fixedChoice.ValueKind == JsonValueKind.String && fixedChoice.GetString() == "TIME_000tb"
            && actions[index] is PlayCardTask rewindPlay && rewindPlay.Source[GameTag.REWIND] == 1
            && rewindPlay.Source.Controller.AppliedEnchantments?.Any(e => e.Card.Id == "END_036e") == true)
            rewindPlay.Source[GameTag.USED_REWIND] = 0;
        bool isFollowup=verificationProbeBase!=null&&revision==verificationProbeRevision
            &&actions[index] is ChooseTask followup&&followup.Choices.Count==1
            &&(verificationProbeChoice!=null&&Entity(followup.Choices.Single())?.Card.Id==verificationProbeChoice
               ||verificationProbeTarget>0&&followup.Choices.Single()==verificationProbeTarget);
        if(isFollowup)verificationProbeRevision=revision+1;
        else verificationProbeBase=null;
        if(!isFollowup&&verificationOnly&&r.TryGetProperty("verificationProbe",out var probe)&&probe.GetBoolean()
            &&!eventHost.Waiting&&!EventContinuationRules.HasPending(game)
            &&game.Player1.Choice==null&&game.Player2.Choice==null) {
            try {
                verificationProbeBase=game.CloneExact();
                verificationProbeKey=Simulation.TaskKey(actions[index]);
                verificationProbeRevision=revision+1;
                verificationProbeChoice=r.TryGetProperty("verificationFixedChoice",out var choice)?choice.GetString():null;
                bool targetedProbe = verificationProbeChoice == "BE_017t4"
                    || actions[index] is PlayCardTask played && played.Source.Card.Id is "BE_781t12" or "MEND_046t" or "CATA_721";
                verificationProbeTarget=targetedProbe
                    &&r.TryGetProperty("verificationFixedTarget",out var target)&&target.ValueKind==JsonValueKind.Number
                    &&target.TryGetInt32(out int fixedTarget)?fixedTarget:0;
            }
            catch(NotSupportedException) { }
            catch(InvalidOperationException) { }
        }
        int readySource=0;
        if(verificationOnly&&r.TryGetProperty("verificationReadySource",out var ready)
            &&ready.ValueKind==JsonValueKind.Number&&ready.TryGetInt32(out int id)&&actions[index] is PlayCardTask readyPlay
            &&readyPlay.Source.Id==id&&readyPlay.Source.Card.Id is "TIME_750" or "BE_171" or "TIME_702" or "CORE_KAR_062" or "BE_784" or "CATA_111" or "BE_303" or "JAIL_035" or "TLC_462" or "EDR_251")
            readySource=id;
        if (!isFollowup && verificationProbeBase != null)
            verificationProbeReadySource = readySource;
        bool recordedKeep = verificationOnly && r.TryGetProperty("verificationConfirmObservedKeep", out var confirmKeep)
            && confirmKeep.ValueKind == JsonValueKind.True && actions[index] is ChooseTask keep
            && keep.Choices.Count == 1
            && (Entity(keep.Choices.Single())?.Card.Id == "TIME_000ta"
                || game.Rewind?.KeepBoth == true && Entity(keep.Choices.Single())?.Card.Id == "TIME_000tb");
        game.SetAnalysisReadyPlay(readySource);
        game.SetAnalysisRecordedRewindKeep(recordedKeep);
        try { ActLegal(actions[index]); }
        finally {
            game.SetAnalysisReadyPlay(0);
            game.SetAnalysisRecordedRewindKeep(false);
        }
    }

    static object VerifyRandomOutcomes(JsonElement request)
    {
        bool hasRecordedInputs=request.TryGetProperty("recorded",out var recorded)
            &&(recorded.TryGetProperty("draws",out var requestedDraws)&&requestedDraws.GetArrayLength()>0
               ||recorded.TryGetProperty("scarletDeckSource",out var scarlet)&&scarlet.GetInt32()>0
               ||recorded.TryGetProperty("anonymousScarletReward",out _)
               ||recorded.TryGetProperty("ursolCapturedSpell",out _)
               ||recorded.TryGetProperty("targets",out var deckOrder)&&deckOrder.EnumerateArray().Any(row=>
                   row.TryGetProperty("sourceCard",out var card)&&card.GetString()=="TIME_009"));
        if(!verificationOnly||faulted||verificationProbeBase==null||revision!=verificationProbeRevision
            ||request.GetProperty("revision").GetInt32()!=revision
            ||!hasRecordedInputs&&game.VerificationRandomDrawCount<=verificationProbeBase.VerificationRandomDrawCount)
            throw new ArgumentException("Requires a verified random action at the current boundary");
        var root=verificationProbeBase;
        verificationProbeBase=null;
        bool Run(Game branch,PlayerTask task) {
            // A proven conditional-play acknowledgement is part of this
            // replay fixture and must also apply to its stochastic branches.
            bool played;
            branch.SetAnalysisReadyPlay(verificationProbeReadySource);
            try { played = Simulation.Process(branch, task); }
            finally { branch.SetAnalysisReadyPlay(0); }
            if (!played) return false;
            // Seeded simulation clones omit the optional Rewind prompt. Its
            // recorded Keep preserves the result of the already-run action.
            bool keptRewind = verificationProbeChoice == "TIME_000ta"
                && branch.Player1.Choice == null && branch.Player2.Choice == null;
            if (verificationProbeChoice != null && !keptRewind)
            {
                var choices=GuardLegal(branch).OfType<ChooseTask>().Where(x=>x.Choices.Count==1
                    &&branch.IdEntityDic.TryGetValue(x.Choices.Single(),out var picked)
                    &&picked.Card.Id==verificationProbeChoice).ToArray();
                if(choices.Length!=1)return false;
                bool keepBoth=verificationProbeChoice=="TIME_000tb" && branch.Rewind?.KeepBoth==true;
                if(verificationProbeChoice=="TIME_000tb" && !keepBoth)return false;
                branch.SetAnalysisRecordedRewindKeep(keepBoth);
                try { if(!Simulation.Process(branch,choices[0]))return false; }
                finally { branch.SetAnalysisRecordedRewindKeep(false); }
            }
            if(verificationProbeTarget==0)return true;
            var targets=GuardLegal(branch).OfType<ChooseTask>().Where(x=>x.Choices.Count==1
                &&x.Choices.Single()==verificationProbeTarget).ToArray();
            return targets.Length==1&&Simulation.Process(branch,targets[0]);
        }
        var outcomes=new List<object>();
        var typedFailures=new HashSet<string>(StringComparer.Ordinal);
        if(recorded.ValueKind==JsonValueKind.Object) {
            int scarletSource=recorded.TryGetProperty("scarletDeckSource",out var scarletId)?scarletId.GetInt32():0;
            bool anonymousScarlet=recorded.TryGetProperty("anonymousScarletReward",out var anonymousReward);
            int anonymousSource=anonymousScarlet?anonymousReward.GetProperty("source").GetInt32():0;
            int anonymousOwner=anonymousScarlet?anonymousReward.GetProperty("owner").GetInt32():0;
            int anonymousSlot=anonymousScarlet?anonymousReward.GetProperty("slot").GetInt32():0;
            bool verifyUrsol=recorded.TryGetProperty("ursolCapturedSpell",out var ursol);
            int ursolSource=verifyUrsol?ursol.GetProperty("source").GetInt32():0;
            int ursolOriginal=verifyUrsol?ursol.GetProperty("original").GetInt32():0;
            int ursolOwner=verifyUrsol?ursol.GetProperty("owner").GetInt32():0;
            int ursolCopyCost=verifyUrsol?ursol.GetProperty("copy_cost").GetInt32():0;
            int ursolPrintedCost=verifyUrsol?ursol.GetProperty("printed_cost").GetInt32():0;
            var ursolDefinition=verifyUrsol?Cards.FromId(ursol.GetProperty("card").GetString()):null;
            if(anonymousScarlet&&(scarletSource!=0||anonymousSource<=0||anonymousOwner is not (1 or 2)
                ||anonymousSlot is <1 or >10))throw new ArgumentException("Invalid anonymous Scarlet Bruiser receipt");
            var picks=recorded.GetProperty("picks").EnumerateArray().Select(x=>(
                source:x.GetProperty("source").GetInt32(), card:x.GetProperty("sourceCard").GetString(),
                dbf:x.GetProperty("recipeDbfId").GetInt32(), result:x.GetProperty("result").GetString(),
                alternate:x.TryGetProperty("alternateSourceCard",out var alternate)?alternate.GetString():null)).ToArray();
            var draws=recorded.GetProperty("draws").EnumerateArray().Select(x=>(
                source:x.GetProperty("source").GetInt32(), player:x.GetProperty("player").GetInt32(),
                result:x.GetProperty("result").GetInt32(),
                opaque:x.TryGetProperty("opaque",out var opaque)&&opaque.GetBoolean())).ToArray();
            var targets=recorded.GetProperty("targets").EnumerateArray().Select(x=>(
                source:x.GetProperty("source").GetInt32(), card:x.GetProperty("sourceCard").GetString(),
                parent:x.TryGetProperty("sourceParent",out var parent)?parent.GetInt32():0,
                ordinal:x.TryGetProperty("sourceOrdinal",out var ordinal)?ordinal.GetInt32():0,
                targetCopyParent:x.TryGetProperty("targetCopyParent",out var copyParent)?copyParent.GetInt32():0,
                ids:x.GetProperty("results").EnumerateArray().Select(y=>y.GetInt32()).ToArray())).ToArray();
            var optional=(recorded.TryGetProperty("optionalPicks",out var optionalRows)
                ? optionalRows.EnumerateArray().Select(x=>(
                    source:x.GetProperty("source").GetInt32(),card:x.GetProperty("sourceCard").GetString(),
                    dbf:x.GetProperty("recipeDbfId").GetInt32(),result:x.GetProperty("result").GetString()))
                    .Take(30).ToArray() : Array.Empty<(int source,string card,int dbf,string result)>());
            var autoDiscover=(recorded.TryGetProperty("automaticOffers",out var autoRows)
                ? autoRows.EnumerateArray().Select(x=>(
                    parent:x.GetProperty("parent").GetInt32(), spell:x.GetProperty("spell").GetString(),
                    source:x.TryGetProperty("source",out var source)?source.GetInt32():0,
                    offers:x.GetProperty("offers").EnumerateArray().Select(id=>id.GetString()).ToArray(),
                    selected:x.GetProperty("selected").GetString())).Take(8).ToArray()
                : Array.Empty<(int parent,string spell,int source,string[] offers,string selected)>());
            if(anonymousScarlet&&(picks.Any(x=>x.source==anonymousSource&&x.dbf==126618)
                ||optional.Any(x=>x.source==anonymousSource&&x.dbf==126618)))
                throw new ArgumentException("Anonymous Scarlet Bruiser reward cannot select a face");
            if(verifyUrsol&&(anonymousScarlet||picks.Length+draws.Length+targets.Length+optional.Length+autoDiscover.Length!=0
                ||ursolDefinition?.Type!=CardType.SPELL||ursolDefinition.Cost!=ursolPrintedCost
                ||ursolCopyCost<0||ursolOwner is not (1 or 2)))
                throw new ArgumentException("Invalid witnessed Ursol capture");
            if(picks.Length+draws.Length+targets.Length+optional.Length+autoDiscover.Length+(anonymousScarlet||verifyUrsol?1:0) is >0 and <=60) {
                for(int i=0;i<4;i++) {
                    long candidateSeed=37020031L+1009L*i;
                    var branch=verificationProbeChoice=="TIME_000tb" ? root.CloneForReplayVerification(candidateSeed)
                        : root.CloneForSimulation(candidateSeed);
                    int lastExistingId=branch.IdEntityDic.Values.Max(entity=>entity.Id);
                    var matches=GuardLegal(branch).Where(task=>Simulation.TaskKey(task)==verificationProbeKey).ToArray();
                    if(matches.Length!=1)break;
                    if(verifyUrsol) {
                        var handOwner=ursolOwner==1?branch.Player1:branch.Player2;
                        if(matches[0].Source?.Id!=ursolSource||matches[0].Source.Card.Id!="EDR_259"
                            ||ursolOriginal==ursolSource||!observedRestore.ImputedEntities.Contains(ursolOriginal)
                            ||!branch.IdEntityDic.TryGetValue(ursolOriginal,out var original)
                            ||original is not IPlayable held||held.Controller!=handOwner||held.Zone!=handOwner.HandZone)
                            break;
                        // The observed post-action copy supplies a recipe for this discarded branch only.
                        Generic.ChangeEntityBlock(handOwner,held,ursolDefinition,true).Cost=ursolCopyCost;
                    }
                    int p=0,d=0,t=0,automated=0;
                    if (autoDiscover.Length > 0)
                        branch.SetAnalysisAutomaticOffer((source, recipe, candidates) => {
                            if (automated >= autoDiscover.Length) return null;
                            var witnessed = autoDiscover[automated];
                            if (source.Card.Id != witnessed.spell) return null;
                            bool keepAll = recipe == 117430 && source.Card.Id == "TLC_434"
                                && source.Id == witnessed.source && witnessed.selected == null;
                            bool randomPick = recipe == 120572 && source.Card.Id is ("CORE_GIL_836" or "GIL_836")
                                && source[GameTag.CREATOR] == witnessed.parent
                                && branch.IdEntityDic.TryGetValue(witnessed.parent, out var origin)
                                && origin.Card.Id == "FIR_959";
                            randomPick |= recipe == 120468 && source is Spell && source.Card.Id == "CORE_WON_350"
                                && source.Id > lastExistingId && source[GameTag.DISPLAYED_CREATOR] == witnessed.parent
                                && branch.IdEntityDic.TryGetValue(witnessed.parent, out var hammerActor)
                                && hammerActor is Weapon hammer && hammer.Card.Id == "BE_055t"
                                && source.Controller == hammer.Controller
                                && PayloadRules.WeaponSpellDbfId(hammer) == source.Card.AssetId;
                            if (!keepAll && !randomPick) return null;
                            var legal = candidates.ToDictionary(card => card.Id, StringComparer.Ordinal);
                            if (witnessed.offers.Length != 3 || witnessed.offers.Distinct().Count() != 3
                                || randomPick && !witnessed.offers.Contains(witnessed.selected)
                                || witnessed.offers.Any(id => !legal.ContainsKey(id)))
                                throw new InvalidOperationException("Recorded automatic offer is outside the legal pool");
                            automated++;
                            return (witnessed.offers.Select(id => legal[id]).ToArray(), witnessed.selected);
                        });
                    var triedOptional=new HashSet<int>();
                    branch.SetAnalysisOutcomes((source,recipe,candidates)=> {
                        if(p<picks.Length) {
                            var wanted=picks[p];
                            bool alternate=wanted.source>0&&source.Card.Id==wanted.alternate
                                &&(source[GameTag.CREATOR]==wanted.source
                                   ||wanted.alternate is ("CORE_TSC_650" or "CORE_EX1_154") && wanted.card=="MEND_046t"
                                       &&source[GameTag.DISPLAYED_CREATOR]==wanted.source
                                   ||wanted.alternate=="CATA_471e"&&source is Enchantment actor
                                       &&actor.Target?.Id==wanted.source);
                            if(recipe==wanted.dbf&&(alternate||source.Card.Id==wanted.card&&(wanted.source==0||source.Id==wanted.source))) {
                                for(int j=0;j<candidates.Count;j++)
                                    if(candidates[j].Id==wanted.result) {p++;return j;}
                                string detail = source.Card.Id == "CATA_567"
                                    ? $":pick={p}:tiers={string.Join(",", candidates.Select(card => card.Cost).Distinct().OrderBy(cost => cost))}"
                                    : "";
                                throw new InvalidOperationException($"recorded_pool_result_outside_candidates:{wanted.result}:{source.Card.Id}:{recipe}{detail}");
                            }
                            typedFailures.Add($"pool_source:{source.Card.Id}:{recipe}:{wanted.card}:{wanted.dbf}");
                        }
                        for(int k=0;k<optional.Length;k++) {
                            var wanted=optional[k];
                            if(triedOptional.Contains(k)||recipe!=wanted.dbf||source.Card.Id!=wanted.card||source.Id!=wanted.source)
                                continue;
                            for(int j=0;j<candidates.Count;j++)
                                if(candidates[j].Id==wanted.result) {triedOptional.Add(k);return j;}
                        }
                        return null;
                    }, (source,owner,candidates)=> {
                        if(d>=draws.Length)return null;
                        var wanted=draws[d];
                        if(source.Id!=wanted.source||owner.PlayerId!=wanted.player)return null;
                        for(int j=0;j<candidates.Count;j++)
                            if(candidates[j].Id==wanted.result) {d++;return j;}
                        throw new InvalidOperationException("Recorded draw is outside the current candidates");
                    }, (source,candidates,count)=> {
                        if(t>=targets.Length)return null;
                        var wanted=targets[t];
                        if(source.Card.Id!=wanted.card)return null;
                        if(wanted.parent!=0) {
                            if(source[GameTag.DISPLAYED_CREATOR]!=wanted.parent
                                ||!branch.IdEntityDic.TryGetValue(wanted.parent,out var creator))return null;
                            if(source.Card.Id=="TLC_249" && creator.Card.Id=="TLC_482") {
                                int ordinal=branch.IdEntityDic.Values.Count(actor=>actor.Card.Id=="TLC_249"
                                    &&actor[GameTag.DISPLAYED_CREATOR]==wanted.parent&&actor.Id<=source.Id);
                                if(ordinal!=wanted.ordinal)return null;
                            } else if (creator is Weapon hammer && hammer.Card.Id == "BE_055t") {
                                if (source is not Spell || source.Id <= lastExistingId
                                    || source.Controller != hammer.Controller
                                    || PayloadRules.WeaponSpellDbfId(hammer) != source.Card.AssetId) return null;
                            } else if (source.Card.Id == "CORE_EX1_154" && creator.Card.Id == "MEND_046t") {
                                if (source is not Spell || source.Id <= lastExistingId || source.Controller != creator.Controller
                                    || PayloadRules.Entries(creator, 1).FirstOrDefault()?.Card.Id != "CORE_EX1_154") return null;
                            } else if(source.Card.Id!="CORE_KAR_077" || creator.Card.Id!="BE_256"
                                || source.Id<=lastExistingId)return null;
                        } else if(source.Id!=wanted.source)return null;
                        if(wanted.targetCopyParent!=0) {
                            if (source.Card.Id!="FIR_902" || count!=1 || wanted.ids.Length!=1 || wanted.ids[0]!=0
                                || !branch.IdEntityDic.TryGetValue(wanted.targetCopyParent,out var parent)
                                || parent.Card.Id!="BE_734")
                                throw new InvalidOperationException("Invalid recorded copy reference");
                            var copies=candidates.Select((entity,index)=>(entity,index)).Where(x=>x.entity is Minion
                                && x.entity.Id>lastExistingId && x.entity.Card.Id=="BE_734"
                                && x.entity.Controller==parent.Controller
                                && x.entity[GameTag.DISPLAYED_CREATOR]==parent.Id).ToArray();
                            if(copies.Length!=1)
                                throw new InvalidOperationException("Recorded Ooze copy is outside the current candidates");
                            t++;
                            return new[]{copies[0].index};
                        }
                        if(wanted.ids.Length!=count||wanted.ids.Distinct().Count()!=count)
                            throw new InvalidOperationException("Recorded target count disagrees with the engine");
                        var indicesById=candidates.Select((entity,index)=>(entity.Id,index))
                            .ToDictionary(pair=>pair.Id,pair=>pair.index);
                        if(wanted.ids.Any(id=>!indicesById.ContainsKey(id)))
                            throw new RecordedTargetMismatchException($"Recorded target is outside the current candidates: {source.Card.Id}:{source.Id}:{string.Join(",", wanted.ids)}:{string.Join(",", candidates.Select(card => $"{card.Id}/{card.Card.Id}"))}");
                        var indices=wanted.ids.Select(id=>indicesById[id]).ToArray();
                        if(source.Card.Id is not ("JAIL_852" or "TIME_009") &&candidates.Count==count
                            &&!indices.SequenceEqual(Enumerable.Range(0,count)))
                            throw new InvalidOperationException("Recorded target order disagrees with a deterministic effect");
                        t++;
                        return indices;
                    }, (source,card)=> {
                        // The unchanged masked placeholder moves; no card definition is invented.
                        return d<draws.Length&&draws[d].opaque
                            &&source.Id==draws[d].source&&card.Controller.PlayerId==draws[d].player
                            &&card.Id==draws[d].result&&observedRestore.ImputedEntities.Contains(card.Id)
                            &&(card is Unknown||card.Card.Id=="CS2_182")
                            &&(source.Card.Id is "BE_EVENT_100" or "BE_EVENT_101" or "EDR_485"
                               || source.Card.Id=="BE_801" && branch.HistoryFacts.Query.StartedInDeck(card.Id,card.Controller.Id)
                               || source is Minion && source.Card.Id=="FIR_929" && source.Zone?.Type==Zone.GRAVEYARD
                                   && branch.HistoryFacts.Query.StartedInDeck(card.Id,card.Controller.Id)
                               ||source is Minion && source.Card.Id=="TIME_005t1"
                                   &&branch.HistoryFacts.Query.StartedInDeck(card.Id,card.Controller.Id)
                               ||source is Weapon && source.Card.Id=="TIME_875t1" && source.Controller.Hero.Weapon==source
                               ||source.Card.Id=="EDR_251"&&d==0
                                   &&branch.HistoryFacts.Query.StartedInDeck(card.Id,card.Controller.Id)
                               ||source.Card.Id=="BE_009"&&verificationProbeChoice=="BE_009t4");
                    }, source=> {
                        return source.Card.Id=="JAIL_328"
                            &&(anonymousScarlet
                                ? source.Id==anonymousSource&&source.Controller.PlayerId==anonymousOwner
                                : source.Id==scarletSource&&p<picks.Length&&picks[p].source==scarletSource&&picks[p].dbf==126618)
                            &&source.Controller.DeckZone.Where(c=>c.Card.Class==CardClass.NEUTRAL)
                                .All(c=>c.Card.Id=="CS2_182"&&observedRestore.ImputedEntities.Contains(c.Id));
                    });
                    try {
                        bool completed=Run(branch,matches[0]);
                        branch.SetAnalysisOutcomes(null,null);
                        if(!completed||p!=picks.Length||d!=draws.Length||t!=targets.Length||automated!=autoDiscover.Length
                            ||EventContinuationRules.HasPending(branch)||branch.Player1.Choice!=null||branch.Player2.Choice!=null)
                            continue;
                        if(anonymousScarlet) {
                            var hand=(anonymousOwner==1?branch.Player1:branch.Player2).HandZone;
                            var grants=hand.Where(card=>card.Id>lastExistingId&&card.Controller.PlayerId==anonymousOwner
                                &&card[GameTag.DISPLAYED_CREATOR]==anonymousSource).ToArray();
                            if(hand.Count!=anonymousSlot||grants.Length!=1||hand.ElementAt(anonymousSlot-1)!=grants[0])
                                continue;
                            var grant=grants[0];
                            if(grant.Cost!=Math.Max(0,grant.Card.Cost-2)
                                ||grant.AppliedEnchantments?.Count(enchant=>enchant.Card.Id=="GBL_002e"
                                    &&enchant.Creator?.Id==anonymousSource&&enchant.Target==grant
                                    &&enchant[(GameTag)1284]==126618)!=1)
                                continue;
                            outcomes.Add(new {candidateSeed,recorded=false,state=Snapshot(branch),
                                anonymousScarletReward=new {source=anonymousSource,owner=anonymousOwner,slot=anonymousSlot,
                                    handCount=hand.Count,discount=2}});
                        }
                        else if(verifyUrsol) {
                            var side=ursolOwner==1?branch.Player1:branch.Player2;
                            var newAuras=side.SecretZone.Auras.Where(actor=>actor.Id>lastExistingId
                                &&actor.Card.Id=="EDR_259e1"&&actor[GameTag.DISPLAYED_CREATOR]==ursolSource).ToArray();
                            if(newAuras.Length!=1||newAuras[0] is not Spell aura||aura.Cost!=ursolPrintedCost
                                ||AuraSpellRules.Remaining(aura)!=3||branch.IdEntityDic[ursolOriginal].Zone!=side.SetasideZone)
                                continue;
                            var payloads=PayloadRules.Entries(aura,1);
                            if(payloads.Length!=1||payloads[0].Card!=ursolDefinition||payloads[0].Cost!=ursolCopyCost)
                                continue;
                            outcomes.Add(new {candidateSeed,recorded=false,state=Snapshot(branch),
                                ursolCapture=new {printedCost=aura.Cost,copyCost=payloads[0].Cost,duration=3,physicalSource=ursolOriginal}});
                        }
                        else if(p+d+t+automated+triedOptional.Count>0)
                            outcomes.Add(new {candidateSeed,recorded=true,state=Snapshot(branch)});
                    }
                    catch(TaskException ex) when (ex.InnerException is RecordedTargetMismatchException targetError)
                    {
                        typedFailures.Add(targetError.Message);
                    }
                    catch(InvalidOperationException ex) { typedFailures.Add(ex.Message); }
                    catch(ArgumentException ex) { typedFailures.Add(ex.Message); }
                    catch(NotSupportedException ex) { typedFailures.Add(ex.Message); }
                    catch(Exception ex) when (ex.InnerException != null
                        && ex.GetBaseException() is InvalidOperationException or ArgumentException or NotSupportedException)
                    {
                        // Debug task wrappers should not erase the rejected candidate or suppress independent RNG probes.
                        typedFailures.Add(ex.GetBaseException().Message);
                    }
                    finally {
                        branch.SetAnalysisOutcomes(null,null);
                        branch.SetAnalysisAutomaticOffer(null);
                    }
                }
            }
        }
        var shape=request.TryGetProperty("shape",out var expectedShape)
            ?expectedShape.EnumerateArray().Select(s=>new {
                hand=s.GetProperty("hand").GetInt32(), deck=s.GetProperty("deck").GetInt32(),
                board=s.GetProperty("board").GetInt32(), damage=s.GetProperty("damage").GetInt32(),
                armor=s.GetProperty("armor").GetInt32()}).ToArray():null;
        int extras=0;
        for(int i=0;i<(shape?.Length==2?112:24);i++) {
            long candidateSeed=37020031L+1009L*i;
            var branch=verificationProbeChoice=="TIME_000tb" ? root.CloneForReplayVerification(candidateSeed)
                : root.CloneForSimulation(candidateSeed);
            var matches=GuardLegal(branch).Where(task=>Simulation.TaskKey(task)==verificationProbeKey).ToArray();
            if(matches.Length!=1)break;
            try {
                long beforeDraw=branch.VerificationRandomDrawCount;
                if(!Run(branch,matches[0])||branch.VerificationRandomDrawCount<=beforeDraw
                    ||EventContinuationRules.HasPending(branch)||branch.Player1.Choice!=null||branch.Player2.Choice!=null)continue;
                if(i>=24) {
                    var sides=new[]{branch.Player1,branch.Player2};
                    if(!sides.Select((side,k)=>side.HandZone.Count==shape[k].hand&&side.DeckZone.Count==shape[k].deck
                        &&side.BoardZone.SlotCount==shape[k].board&&side.Hero.Damage==shape[k].damage
                        &&side.Hero.Armor==shape[k].armor).All(equal=>equal))continue;
                    if(++extras>12)break;
                }
                outcomes.Add(new {candidateSeed,recorded=false,state=Snapshot(branch)});
            }
            catch(InvalidOperationException) { }
            catch(ArgumentException) { }
        }
        return new {outcomes,typedFailures=typedFailures.Take(12).ToArray()};
    }
    static void ActLegal(PlayerTask a)
    {
        var e=ActionView(a);e["turn"]=game.Turn;
        if(a.Source is Spell s&&s.IsSecret)e["_secretOwner"]=a.Controller.Id;
        if(e["kind"] is string kind&&kind is "choice" or "mulligan" or "trade" or "prepare") {
            e=new() { ["turn"]=game.Turn,["kind"]=kind,["player"]=a.Controller.Id,
                ["label"]=kind=="choice"?"完成一次选择":kind=="mulligan"?"完成起手换牌":kind=="trade"?"交易一张手牌":"预备一张手牌" };
        }
        try {
            if(eventHost.Waiting) {
                if(a is not ChooseTask pick || pick.Choices.Count!=1)throw new ArgumentException("请先完成当前选择");
                eventHost.Answer(a.Controller.Id,eventHost.DecisionId,pick.Choices.Single());
            }
            else eventHost.Start(()=>Simulation.Process(game,a));
            events.Add(e);revision++;
        }
        catch {faulted=true;revision++;throw;}
    }
    // Replay rule verification only: recorded draw outcomes are external test inputs.
    // Never used by normal actions, policy context export or lethal search.
    static object VerifyRecordedDraws(JsonElement r)
    {
        if(observedRestore==null || game==null || faulted)throw new ArgumentException("Requires an observed verification state");
        var action=Legal()[r.GetProperty("index").GetInt32()];
        if(action.Source?.Card.Id!="BE_EVENT_101")throw new ArgumentException("Recorded draws currently support Arrival of the Titans only");
        var draws=r.GetProperty("recordedDrawEntities").EnumerateArray().Select(v=>v.GetInt32()).ToArray();
        if(draws.Length!=2 || draws.Distinct().Count()!=2 || draws.Any(id=>Entity(id)?.Zone!=game.CurrentPlayer.DeckZone || Entity(id).Card.Type!=CardType.SPELL))
            throw new ArgumentException("Two distinct observed spell draws required");
        int used=0;verificationOnly=true;
        game.SetAnalysisRandomChoice(bound=> {
            var candidates=game.CurrentPlayer.DeckZone.Where(c=>c.Card.Type==CardType.SPELL).ToArray();
            if(used>=draws.Length || bound!=candidates.Length)throw new InvalidOperationException("Unexpected random operation in verification");
            int selectedId=draws[used++];
            int index=Array.FindIndex(candidates,c=>c.Id==selectedId);
            if(index<0)throw new InvalidOperationException("Recorded draw not a legal candidate");
            return index;
        });
        try {Act(r);if(used!=draws.Length)throw new InvalidOperationException("Recorded draws not fully consumed");}
        catch(Exception ex) {throw new InvalidOperationException(ex.ToString(),ex);}
        finally {game.SetAnalysisRandomChoice(null);}
        return new {state=Snapshot(),verificationOnly=true,containsRecordedFuture=true,drawsConsumed=used};
    }
    static object Save(bool clone)
    {
        if(observedRestore!=null)throw new ArgumentException("录像恢复请保存原观察检查点和补全种子；尚未迁入普通存档的完整历史账本");
        if(game==null||faulted)throw new InvalidOperationException("当前没有可保存的对局");
        var saved=clone?game.CloneExact(history:game.History):game;
        byte[] data=JsonSerializer.SerializeToUtf8Bytes(new {version=1,ruleset=Balance3702.Id,seed,revision,game=saved.SaveSnapshot(),events},Json);
        string id=Guid.NewGuid().ToString("N");Directory.CreateDirectory(SaveDirectory);
        string path=Path.Combine(SaveDirectory,id+".hss.json"),temp=path+".tmp";
        File.WriteAllBytes(temp,data);File.Move(temp,path);
        return new {saveId=id,cloned=clone,turn=game.Turn,eventDecision=eventHost.Waiting};
    }
    static void Load(JsonElement r)
    {
        string id=r.GetProperty("saveId").GetString();
        if(!Guid.TryParseExact(id,"N",out _))throw new ArgumentException("存档编号无效");
        string path=Path.Combine(SaveDirectory,id+".hss.json");
        if(!File.Exists(path)||new FileInfo(path).Length>96*1024*1024)throw new ArgumentException("存档不存在或过大");
        using var doc=JsonDocument.Parse(File.ReadAllBytes(path));var root=doc.RootElement;
        if(root.GetProperty("version").GetInt32()!=1)throw new ArgumentException("存档格式不兼容");
        string savedRuleset=root.TryGetProperty("ruleset",out var version)?version.GetString():"37.0.0-local";
        if(savedRuleset!=Balance3702.Id)throw new ArgumentException("存档与本引擎的平衡版本不一致");
        var loaded=Game.LoadSnapshotWithManifest(root.GetProperty("game").GetBytesFromBase64(),WebPools.Value);
        var savedEvents=JsonSerializer.Deserialize<List<Dictionary<string,object>>>(root.GetProperty("events").GetRawText(),Json);
        eventHost?.Dispose();game=loaded;eventHost=new EventDecisionHost(game);
        observedRestore=null;
        seed=root.GetProperty("seed").GetInt32();revision=Math.Max(revision,root.GetProperty("revision").GetInt32())+1;faulted=false;verificationOnly=false;
        events.Clear();events.AddRange(savedEvents??new());
    }
    static void RestoreObserved(JsonElement r)
    {
        var checkpoint=r.GetProperty("checkpoint");
        int initialVerifiedPlayer=checkpoint.TryGetProperty("initialDeckMembershipVerified",out var initialVerified)
            &&initialVerified.GetBoolean()&&checkpoint.TryGetProperty("initialDeckMembershipPlayer",out var initialOwner)
            &&initialOwner.TryGetInt32(out int initialPlayer)&&initialPlayer is 1 or 2?initialPlayer:0;
        if(checkpoint.GetProperty("blockDepth").GetInt32()!=0)throw new ArgumentException("不能在未完成的事件块内部创建普通引擎状态");
        bool validation=r.TryGetProperty("verificationFixture",out var validationFlag)&&validationFlag.GetBoolean();
        var rows=new List<ObservedEntity>();
        foreach(var row in checkpoint.GetProperty("entities").EnumerateArray()) {
            var e=new ObservedEntity {Id=row.GetProperty("entity").GetInt32(),CardId=row.GetProperty("cardId").GetString(),
                Hidden=row.TryGetProperty("hidden",out var hidden)&&hidden.GetBoolean(),
                VerificationHealthPaymentSource=validation&&row.TryGetProperty("verificationHealthPaymentSource",out var healthPayer)
                    ?healthPayer.GetInt32():0,
                VerificationPreparePayment=validation&&row.TryGetProperty("verificationPreparePayment",out var preparePayment)
                    ?preparePayment.GetInt32():0,
                VerificationEliseBattlecry=validation&&row.TryGetProperty("verificationEliseBattlecry",out var eliseEvidence)
                    &&eliseEvidence.GetBoolean(),
                VerificationSpawnBattlecry=validation&&row.TryGetProperty("verificationSpawnBattlecry",out var spawnEvidence)
                    &&spawnEvidence.GetBoolean(),
                VerificationWarchiefPowered=validation&&row.TryGetProperty("verificationWarchiefPowered",out var warchiefEvidence)
                    &&warchiefEvidence.ValueKind==JsonValueKind.True,
                VerificationMindflayerPowered=validation&&row.TryGetProperty("verificationMindflayerPowered",out var mindflayerEvidence)
                    &&mindflayerEvidence.ValueKind==JsonValueKind.True,
                VerificationRafaamFamily=validation&&row.TryGetProperty("verificationRafaamFamily",out var familyEvidence)
                    &&familyEvidence.GetBoolean(),
                VerificationGhuunBudget=validation&&row.TryGetProperty("verificationGhuunBudget",out var ghuunBudget)
                    &&ghuunBudget.TryGetInt32(out var quote)?quote:0,
                VerificationAmalgamCount=validation&&row.TryGetProperty("verificationAmalgamCount",out var amalgamCount)
                    &&amalgamCount.TryGetInt32(out var tribes)?tribes:0,
                InitialDeckOwner=row.TryGetProperty("initialDeckOwner",out var origin)?origin.GetInt32():0,
                InheritedDeckOwner=row.TryGetProperty("inheritedDeckOwner",out var inherited)?inherited.GetInt32():0,
                SlimeCapturedCards=row.TryGetProperty("slimeCapturedCards",out var captured)?JsonSerializer.Deserialize<ObservedCapturedCard[]>(captured.GetRawText(),new JsonSerializerOptions {IncludeFields=true,PropertyNameCaseInsensitive=true}):null,
                KalecDeckBuffs=row.TryGetProperty("kalecDeckBuffs",out var kalec)?kalec.GetInt32():0,
                ObservedPrepare=row.TryGetProperty("observedPrepare",out var preparation)?JsonSerializer.Deserialize<ObservedPrepare>(preparation.GetRawText(),new JsonSerializerOptions {IncludeFields=true,PropertyNameCaseInsensitive=true}):null,
                ObservedCostEnchantments=row.TryGetProperty("observedCostEnchantments",out var discounts)?JsonSerializer.Deserialize<ObservedCostEnchantment[]>(discounts.GetRawText(),new JsonSerializerOptions {IncludeFields=true,PropertyNameCaseInsensitive=true}):null,
                ObservedTreasureFiendPairs=row.TryGetProperty("observedTreasureFiendPairs",out var pairs)?JsonSerializer.Deserialize<ObservedTreasureFiendPair[]>(pairs.GetRawText(),new JsonSerializerOptions {IncludeFields=true,PropertyNameCaseInsensitive=true}):null,
                ObservedTreasureFiendSurvivors=row.TryGetProperty("observedTreasureFiendSurvivors",out var survivors)?JsonSerializer.Deserialize<ObservedTreasureFiendSurvivor[]>(survivors.GetRawText(),new JsonSerializerOptions {IncludeFields=true,PropertyNameCaseInsensitive=true}):null,
                KalecDeckSource=row.TryGetProperty("kalecDeckSource",out var kalecSource)?kalecSource.GetInt32():0,
                BoardEntryTurn=row.TryGetProperty("boardEntryTurn",out var entry)?entry.GetInt32():-1,
                VerificationEnteredPlayEvent=validation&&row.TryGetProperty("verificationEnteredPlayEvent",out var entered)
                    ?entered.GetInt32():-1,
                LastOldGodAbilityTurn=row.TryGetProperty("lastOldGodAbilityTurn",out var oldGodTurn)?oldGodTurn.GetInt32():-1,
                AttachmentOwnerTurns=row.TryGetProperty("attachmentOwnerTurns",out var attachedTurn)?attachedTurn.GetInt32():-1,
                ObservedBroxigarVanished=row.TryGetProperty("observedBroxigarVanished",out var vanished)&&vanished.GetBoolean(),
                VerificationOpaqueDeck=validation&&row.TryGetProperty("verificationOpaqueDeck",out var opaque)&&opaque.GetBoolean(),
                VerificationDeckBottomRank=validation&&row.TryGetProperty("verificationDeckBottomRank",out var bottom)
                    &&bottom.TryGetInt32(out int rank)&&rank is >=1 and <=3?rank:0,
                VerificationTemporaryHand=validation&&row.TryGetProperty("verificationTemporaryHand",out var temporary)
                    &&temporary.GetBoolean(),
                VerificationMapSelectedProxy=validation&&row.TryGetProperty("verificationMapSelectedProxy",out var mapProxy)
                    ?mapProxy.GetInt32():0,
                VerificationSpellweaverExpiry=validation&&row.TryGetProperty("verificationSpellweaverExpiry",out var expires)
                    ?expires.GetInt32():0,
                RetainedEntities=row.TryGetProperty("retainedEntities",out var retained)?retained.EnumerateArray().Select(x=>x.GetInt32()).ToArray():null,
                ImputedCardId=row.TryGetProperty("imputedCardId",out var imputed)?imputed.GetString():""};
            foreach(var p in row.GetProperty("tags").EnumerateObject())e.Tags[(GameTag)int.Parse(p.Name)]=p.Value.GetInt32();
            // Native encodes four swings as three additional attacks. SoloStone's
            // combat rules read MEGA_WINDFURY for that grant and remove it on expiry.
            if(e.Tags.TryGetValue(GameTag.WINDFURY,out var extraSwings)&&extraSwings==3) {
                e.Tags.Remove(GameTag.WINDFURY);
                e.Tags[GameTag.MEGA_WINDFURY]=1;
            }
            if(row.TryGetProperty("definitionTags",out var defs))foreach(var p in defs.EnumerateObject())e.DefinitionTags[(GameTag)int.Parse(p.Name)]=p.Value.GetInt32();
            if (row.TryGetProperty("dormantCachedTags", out var dormantTags))
                foreach (var p in dormantTags.EnumerateObject())
                    e.DormantCachedTags[(GameTag)int.Parse(p.Name)] = p.Value.GetInt32();
            rows.Add(e);
        }
        int current=rows.Where(e=>e.Id==2||e.Id==3).FirstOrDefault(e=>e.Tag(GameTag.CURRENT_PLAYER)==1)?.Id==3?2:1;
        int newSeed=r.TryGetProperty("seed",out var requested)?requested.GetInt32():1118;
        var turns=checkpoint.TryGetProperty("turnStarts",out var turnRows)?JsonSerializer.Deserialize<ObservedTurn[]>(turnRows.GetRawText(),new JsonSerializerOptions {IncludeFields=true,PropertyNameCaseInsensitive=true}):null;
        var choices=checkpoint.TryGetProperty("completedChoices",out var choiceRows)?JsonSerializer.Deserialize<ObservedChoice[]>(choiceRows.GetRawText(),new JsonSerializerOptions {IncludeFields=true,PropertyNameCaseInsensitive=true}):null;
        var history=checkpoint.TryGetProperty("ruleHistory",out var historyRows)?JsonSerializer.Deserialize<ObservedRuleHistory>(historyRows.GetRawText(),new JsonSerializerOptions {IncludeFields=true,PropertyNameCaseInsensitive=true}):null;
        var startingDecks=r.TryGetProperty("verificationFixture",out var verify)&&verify.GetBoolean()
            &&checkpoint.TryGetProperty("startingDeckEvidence",out var deckEvidence)
            ?JsonSerializer.Deserialize<ObservedDeckEvidence[]>(deckEvidence.GetRawText(),
                new JsonSerializerOptions {IncludeFields=true,PropertyNameCaseInsensitive=true}):null;
        var restored=Game.RestoreObserved(rows,current,rows.First(e=>e.Id==1).Tag(GameTag.TURN),newSeed,WebPools.Value,
            turns,choices,history,initialVerifiedPlayer,startingDecks,validation);
        if(validation&&checkpoint.TryGetProperty("verificationVyranothCohort",out var cohort)) {
            int player=cohort.GetProperty("player").GetInt32();
            int minions=cohort.GetProperty("minions").GetInt32();
            var members=cohort.GetProperty("entities").EnumerateArray().Select(item=>item.GetInt32()).ToArray();
            if(startingDecks?.Any(deck=>deck.Player==player&&deck.Complete)!=true
                ||members.Any(id=>!rows.Any(row=>row.Id==id&&row.VerificationOpaqueDeck&&row.InitialDeckOwner==player)))
                throw new InvalidOperationException("Missing verified original deck for opaque Vyranoth cohort");
            restored.Game.InstallVerificationVyranothCohort(player,members,minions);
            restored.Restored.Add($"{player}:vyranoth_opaque_deck_cohort:{minions}:{members.Length}");
        }
        if(checkpoint.TryGetProperty("observedFutureTurnOwners",out var futureTurnOwners)) {
            var owners=futureTurnOwners.EnumerateArray().Select(owner=>owner.GetInt32() switch {
                2=>restored.Game.Player1,
                3=>restored.Game.Player2,
                _=>throw new InvalidOperationException("Invalid observed future turn owner")
            }).ToArray();
            if(owners.Length>0) TurnQueueRules.Prepend(restored.Game,owners);
        }
        if(checkpoint.TryGetProperty("historySinceResetOnly",out var resetHistory)&&resetHistory.GetBoolean())
            restored.Limitations.Add("historical_rule_state:reset_game_replaced_history");
        eventHost?.Dispose();observedRestore=restored;game=restored.Game;replay=null;
        seed=newSeed;events.Clear();faulted=false;verificationOnly=false;revision++;eventHost=new EventDecisionHost(game);
    }
    public static void Main()
    {
        Console.SetOut(Console.Error);
        string line;
        while((line=Console.ReadLine())!=null) {
            try {
                using var doc=JsonDocument.Parse(line);var r=doc.RootElement;var command=r.GetProperty("command").GetString();
                object result;
                
                V6Allow(command);
                if(command=="v6_mark")result=V6Mark(r);
                else if(command=="v6_load")result=V6Load(r);
                else if(command=="v6_restore")result=V6Restore();
                else if(command=="v6_finish")result=V6Finish();
                else if(command=="q04_freeze")result=FreezeDK();
                else if(command=="q04_sample")result=SampleDK(r);
                else if(command=="plan_strict")result=PlanGuard(r,true,true);
                else if(command=="plan_preview")result=PlanGuard(r,true);
                else if(command=="public_minions")result=new {
                    cards=Cards.All.Where(x=>x.Collectible&&x.Type==CardType.MINION).Select(x=>new {
                       id=x.Id,name=x.Name,cost=x.Cost,atk=x.ATK,health=x.Health,text=x.Text,
                       races=x.Races.Select(t=>t.ToString()).Order().ToArray()})};
                else if(command=="catalog")result=new {cards=Cards.All.Select(c=>new {id=c.Id,dbfId=c.AssetId,name=c.Name,text=c.Text,cost=c.Cost,
                    attack=c[GameTag.ATK],health=c[GameTag.HEALTH],type=c.Type.ToString(),implemented=c.Implemented,collectible=c.Collectible,
                    assemble=AssembleCatalog.Supports(c),assembleRegistered=AssembleMigrationManifest.Triggers.ContainsKey(c.Id),
                    assembleManualChoiceHeader=AssembleMigrationManifest.Triggers.ContainsKey(c.Id) && AssembleSplitRecipes.SupportsManualChoiceHeader(c),
                    assembleChoiceContinuation=AssembleMigrationManifest.Triggers.ContainsKey(c.Id)?AssembleSplitRecipes.ChoiceContinuation(c):null,
                    assembleLimitation=AssembleCatalog.Supports(c)?null:AssembleSplitRecipes.Limitation(c),
                    rajhComponent=AssembleMigrationManifest.Rajh.Contains(c.Id),
                    splitKind=AssembleSplitRecipes.Kind(c),
                    powerTask=c.Power?.PowerTask?.GetType().Name,deathTask=c.Power?.DeathrattleTask?.GetType().Name,
                    trigger=c.Power?.Trigger?.Type.ToString(),triggerTask=c.Power?.Trigger?.SingleTask?.GetType().Name,
                    assembleText=AssembleCatalog.Entries.TryGetValue(c.Id,out var entry)?entry.Text:null})};
                else if(command=="register_workshop") {
                    if(game!=null)throw new InvalidOperationException("Register workshop cards before starting a game");
                    var c=r.GetProperty("card");
                    var id=Cards.RegisterWorkshopCard(r.TryGetProperty("slot",out var slot)?slot.GetInt32():0,c.GetProperty("name").GetString(),c.GetProperty("cost").GetInt32(),
                        c.GetProperty("attack").GetInt32(),c.GetProperty("health").GetInt32(),
                        c.GetProperty("effects").EnumerateArray().Select(e=>(e.GetProperty("when").GetString(),e.GetProperty("op").GetString(),e.GetProperty("n").GetInt32())).ToArray());
                    result=new {id};
                }
                else if(command=="ai_restore") {RestoreObserved(r);verificationOnly=r.TryGetProperty("verificationFixture",out var vf)&&vf.GetBoolean();result=Snapshot();}
                else if(command=="ai_rollout_finish")result=FinishRollout(r);
                else if(command=="ai_pilot_search")result=PilotSearch(r);
                else if(command=="ai_pilot_fork")result=PilotFork(r);
                else if(command=="ai_pilot_resources") {
                    var resources=new Dictionary<string,object>();
                    var (_,reason)=PilotWorld(r,391007,resources,
                        r.TryGetProperty("strictPublicOrigin", out var mode) && mode.GetBoolean());
                    result=new {reason,resources};
                }
                else if(command=="ai_pilot_privacy")result=PilotPrivacy(r);
                else if(command=="ai_rollout_load") {
                    Load(r);replay=null;
                    // Preserve the saved zones and shuffle order. Only future
                    // engine random effects use the paired rollout seed.
                    game.SetRandomSeed(r.GetProperty("futureSeed").GetInt32());
                    result=Snapshot();
                }
                else if(command=="ai_verify_recorded_draws")result=VerifyRecordedDraws(r);
                else if(command=="ai_verify_random_outcomes")result=VerifyRandomOutcomes(r);
                else if(command=="ai_guard"||command=="ai_turn_preview")result=Guard(r,command=="ai_turn_preview");
                else if(command=="ai_lethal") {
                    if(game==null||faulted)throw new ArgumentException("No usable engine state");
                    if(verificationOnly)throw new ArgumentException("Recorded-future verification state is excluded from lethal search");
                    var exclusions=new HashSet<string>();var blockers=new List<string>();
                    foreach(string issue in observedRestore?.Limitations??new List<string>()) {
                        var parts=issue.Split(':');
                        if(parts.Length==3&&parts[0]=="historical_rule_state"&&int.TryParse(parts[1],out var resolvedId)
                           &&Entity(resolvedId)?.Controller==game.CurrentPlayer) {
                            if(parts[2]=="FIR_911"&&Entity(resolvedId)[(GameTag)990202]==game.Turn
                               &&Entity(resolvedId)[(GameTag)990201] is >=1 and <=3)continue;
                        }
                        // These three cards only consume missing history when played
                        // (or at end of turn, outside this search). Block their plays;
                        // never mark the general restored match ready or mutate it.
                        if(parts.Length==3&&parts[0]=="historical_rule_state"&&parts[2] is "CATA_452" or "FIR_911" or "TLC_364"
                           &&int.TryParse(parts[1],out var eid)&&Entity(eid)?.Controller==game.CurrentPlayer
                           &&Entity(eid)?.Zone?.Type is Zone.HAND or Zone.DECK)exclusions.Add(parts[2]);
                        else blockers.Add(issue);
                    }
                    if(blockers.Count>0)result=new {status="blocked",reason="restore_incomplete",limitations=blockers};
                    else result=new LethalSearch(r,exclusions).Run(game);
                }
                else if(command=="replay_load") {
                    var loaded=new ReplayTimeline(r.GetProperty("replayId").GetString());
                    result=loaded.Seek(r.TryGetProperty("eventIndex",out var start)?start.GetInt32():loaded.LastIndex);
                    eventHost?.Dispose();eventHost=null;game=null;replay=loaded;
                }
                else if(command=="replay_seek") {
                    if(replay==null)throw new ArgumentException("请先载入录像");
                    result=replay.Seek(r.GetProperty("eventIndex").GetInt32());
                }
                else if(replay!=null&&command=="state")result=replay.Snapshot();
                else if(replay!=null&&command!="new"&&command!="load")throw new ArgumentException("录像仅供读取，不能执行动作或伪装为可续玩存档");
                else if(command=="save"||command=="clone")result=Save(command=="clone");
                else {if(command=="new"){New(r);replay=null;}else if(command=="load"){Load(r);replay=null;}else if(game==null)throw new ArgumentException("请先新建对局");
                    else if(command=="act")Act(r);else if(command!="state"&&command!="ai_state")throw new ArgumentException("未知指令");result=Snapshot();}
                Output.WriteLine(JsonSerializer.Serialize(new {ok=true,state=result},Json));
            } catch(Exception e) {Console.Error.WriteLine(e);var root = e.GetBaseException();
                // Verification fixtures may have missing observations. Only propagate
                // known evidence gaps, never unwrap unrelated execution failures.
                var reason = verificationOnly && observedRestore != null && root is InvalidOperationException &&
                    (root.Message == "Recorded map candidates are hidden at the choice boundary" ||
                     root.Message == "dragonscale_armaments_deck_partition_unverified")
                    ? root.Message : e.Message;
                Output.WriteLine(JsonSerializer.Serialize(new {ok=false,error=reason,faulted,revision},Json));}
        }
        eventHost?.Dispose();
    }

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

    static Game planSource,planTemplate;
    static int planRevision=-1;
    static bool priorMask;
    static Game PlanningClone(bool strict) {
        if(!Object.ReferenceEquals(planSource,game)||planRevision!=revision||strict!=priorMask) {
            var v=FairBotState.Create(game,game.CurrentPlayer.PlayerId,27191,DeckStyle.Tempo,new FairOptions{ StrictPlanningMask=strict });
            var t=v.FingerprintGame;
            // DeckCards holds the player's registered list, never the remaining draw order.
            // Masking wipes this too and would incorrectly disable "started in deck".
            var listed=game.CurrentPlayer.DeckCards.OrderBy(c=>c.Id).ToArray();
            t.CurrentPlayer.DeckCards.Clear();
            t.CurrentPlayer.DeckCards.AddRange(listed);
            if (t.CurrentOpponent.HandZone.Any(x=>x is not Unknown)
                ||t.CurrentOpponent.DeckZone.Any(x=>x is not Unknown)
                ||t.CurrentPlayer.DeckZone.Any(x=>x is not Unknown))throw new InvalidOperationException("masked zones not guaranteed");
            planTemplate=t;planSource=game;planRevision=revision;priorMask=strict;
        }
        return planTemplate.CloneExact(history:false);
    }
    static object PlanGuard(JsonElement request, bool outcomeOnly=false, bool strict=false)
    {
        if(game==null||faulted||verificationOnly||game.State==State.COMPLETE
            ||request.GetProperty("revision").GetInt32()!=revision)
            throw new ArgumentException("Turn preview requires the current game revision");
        if(observedRestore?.Limitations.Count>0)
            return new {status="unknown",reason="restore_incomplete"};
        var path=request.GetProperty("path").EnumerateArray().Select(x=>x.GetInt32()).ToArray();
        if(path.Length>16)throw new ArgumentException("Plan preview requires 0–16 actions");
        if(eventHost.Waiting||EventContinuationRules.HasPending(game))
            return new {status="unknown",reason="pending_event"};
        int[] choices=outcomeOnly&&request.TryGetProperty("randomChoices",out var tape)
            ? tape.EnumerateArray().Select(x=>x.GetInt32()).ToArray() : Array.Empty<int>();
        int cursor=0;
        if(choices.Length>32)throw new ArgumentException("Chance tape must contain at most 32 entries");
        var owner=game.CurrentPlayer.Id;
        var history=events.TakeLast(30).ToList();
        try {
            var branch=PlanningClone(strict);
            var rootKeys=Legal().Select(Simulation.TaskKey);
            if(!rootKeys.SequenceEqual(GuardLegal(branch).Select(Simulation.TaskKey)))
                return new {status="unknown",reason="clone_legal_actions_changed"};
            foreach(int index in path) {
                var actor=branch.ControllerById(owner);var enemy=actor.Opponent;
                if(branch.State==State.COMPLETE||branch.CurrentPlayer.Id!=owner||enemy.Choice!=null)
                    return new {status="unknown",reason="turn_boundary"};
                var legal=GuardLegal(branch);
                if(index<0||index>=legal.Count||legal[index].Controller.Id!=owner
                    ||actor.Choice?.ChoiceType==ChoiceType.MULLIGAN)
                    return new {status="unknown",reason="action_unavailable"};
                var action=legal[index];var view=ActionView(action);view["turn"]=branch.Turn;
                if(action.Source is Spell secret&&secret.IsSecret)view["_secretOwner"]=owner;
                var end=action.PlayerTaskType==PlayerTaskType.END_TURN;
                // An unrevealed enemy secret can change a simulated attack or play.
                if(enemy.SecretZone.Count!=0)return new {status="unknown",reason="enemy_secret"};
                var ownDeck=actor.DeckZone.Select(c=>c.Id).Order().ToArray();
                var enemyDeck=enemy.DeckZone.ToDictionary(c=>c.Id);
                var enemyHand=enemy.HandZone.Select(c=>c.Id).Order().ToArray();
                var turnBefore=branch.Turn;
                // Never materialize opponent draws across a handoff in the scoring path.
                if(end)return new {status="ended"};
                branch.SetAnalysisRandomChoice(bound=> {
                    if(bound==1)return 0;
                    if(cursor==choices.Length)throw new GuardChance(bound);
                    int value=choices[cursor++];
                    return value>=0&&value<bound?value:throw new ArgumentException("Invalid chance outcome");
                });
                if(!Simulation.Process(branch,action))return new {status="unknown",reason="action_rejected"};
                branch.SetAnalysisRandomChoice(null);
                if(EventContinuationRules.HasPending(branch))
                    return new {status="unknown",reason="pending_event"};
                if(!actor.DeckZone.Select(c=>c.Id).Order().SequenceEqual(ownDeck)
                    && !(actor.DeckZone.Count==ownDeck.Length+1 && ownDeck.All(k=>actor.DeckZone.Any(x=>x.Id==k))
                        && action is ChooseTask && actor.DeckZone.Any(x=>!ownDeck.Contains(x.Id))))
                    return new {status="unknown",reason="own_deck_changed"};
                var afterEnemyDeck=enemy.DeckZone.Select(c=>c.Id).ToHashSet();
                var removed=enemyDeck.Values.Where(c=>!afterEnemyDeck.Contains(c.Id)).ToArray();
                if(afterEnemyDeck.Any(id=>!enemyDeck.ContainsKey(id))
                    ||!end&&(enemy.HandZone.Any(x=>x is not Unknown)||enemy.DeckZone.Any(x=>x is not Unknown)
                    ||removed.Length>1||enemyHand.Any(k=>!enemy.HandZone.Any(x=>x.Id==k))
                    ||enemy.HandZone.Count!=enemyHand.Length+removed.Length)
                    ||end&&(removed.Length>1||removed.Any(c=>c.Power?.TopdeckTask!=null
                        || c.AppliedEnchantments?.Any(e=>e.Card.Id=="BE_143t2e")==true)))
                    return new {status="unknown",reason="hidden_draw_or_zone_change"};
                if(actor.PlayState==PlayState.LOST||branch.State==State.COMPLETE) {
                    string status=actor.PlayState==PlayState.LOST?"self_loss":actor.PlayState==PlayState.WON?"win":"tie";
                    return outcomeOnly ? new {status,state=Snapshot(branch,history),randomConsumed=cursor} : new {status};
                }
                if(end) {
                    if(branch.CurrentPlayer.Id!=enemy.Id||branch.Turn==turnBefore||enemy.Choice!=null||actor.Choice!=null)
                        return new {status="unknown",reason="turn_boundary"};
                    if(outcomeOnly)return new {status="ended",state=Snapshot(branch,history),randomConsumed=cursor};
                    // The opponent may use board, weapons and powers. Never search their private hand.
                    using var opts=JsonDocument.Parse("""{"liveTurn":true,"maxMs":110,"maxNodes":240,"maxDepth":12,"maxChance":16}""");
                    return new {status="ended",threat=new LethalSearch(opts.RootElement,publicThreat:true,
                        fixedNodes:LethalSearch.ReadFixedNodes(request)).Run(branch)};
                }
                history.Add(view);
            }
            return new {status="progress",state=Snapshot(branch,history),randomConsumed=cursor};
        }
        catch(Exception error) {
            var cause=error;
            while(cause.InnerException!=null&&cause is not GuardChance)cause=cause.InnerException;
            if(outcomeOnly&&cause is GuardChance chance)return new {status="chance",bound=chance.Count,randomConsumed=cursor};
            return new {status="unknown",reason=cause is GuardChance?"unobserved_random":"preview_"+cause.GetType().Name};
        }
    }
}
