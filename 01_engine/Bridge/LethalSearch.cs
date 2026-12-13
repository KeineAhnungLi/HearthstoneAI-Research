using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.Json;
using HsSim;
using SabberStoneCore.Actions;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.PlayerTasks;

// Rules and legal actions are all executed by SoloStone. This class owns only
// action ordering, bounded decision/chance traversal, and probability bounds.
sealed class LethalSearch
{
    sealed class ChanceNeeded(int count) : Exception { public int Count=count; }
    sealed record Value(double Lower,double Upper,object Policy=null);
    readonly Stopwatch clock=Stopwatch.StartNew();
    readonly Dictionary<string,int> limits=new();
    readonly Dictionary<string,Value> memo=new();
    readonly int maxNodes,maxMs,maxDepth,maxChance;
    readonly bool nodeBudgetOnly;
    readonly bool drawsKnown;
    readonly bool exactMemo;
    readonly bool burnMageTurn;
    readonly bool shamanTurn;
    readonly bool liveTurn;
    readonly bool publicThreat;
    bool deterministicOnly;
    int phaseDeadline,phaseNodeLimit;
    readonly HashSet<string> blockedCards;
    int nodes,attempts,cacheHits,owner,turn;
    const double Eps=1e-10;
    internal static int? ReadFixedNodes(JsonElement request) {
        if(!request.TryGetProperty("fixedNodes",out var n))return null;
        if(!n.TryGetInt32(out int count)||count is <1 or >200000)
            throw new ArgumentException("fixedNodes must be an integer from 1 to 200000");
        return count;
    }
    public LethalSearch(JsonElement r,IEnumerable<string> exclusions=null,bool publicThreat=false,int? fixedNodes=null) {
        this.publicThreat=publicThreat;
        int Number(string key,int fallback,int cap)=>r.TryGetProperty(key,out var n)?Math.Clamp(n.GetInt32(),1,cap):fallback;
        fixedNodes??=ReadFixedNodes(r);
        nodeBudgetOnly=fixedNodes.HasValue;
        maxNodes=fixedNodes??Number("maxNodes",1500,200000);maxMs=Number("maxMs",2500,25000);
        maxDepth=Number("maxDepth",14,40);maxChance=Number("maxChance",96,4096);
        drawsKnown=r.TryGetProperty("knownRemainingDeck",out var d)&&d.GetBoolean();
        exactMemo=r.TryGetProperty("exactMemo",out var m)&&m.GetBoolean();
        burnMageTurn=r.TryGetProperty("burnMageTurn",out var burn)&&burn.GetBoolean();
        shamanTurn=r.TryGetProperty("shamanTurn",out var shaman)&&shaman.GetBoolean();
        liveTurn=r.TryGetProperty("liveTurn",out var live)&&live.GetBoolean();
        blockedCards=r.TryGetProperty("blockedCards",out var b)?b.EnumerateArray().Select(x=>x.GetString()).ToHashSet():new();
        if(exclusions!=null)blockedCards.UnionWith(exclusions);
    }
    Value Unknown(string reason) {limits[reason]=limits.GetValueOrDefault(reason)+1;return new(0,1);}
    bool Budget()=>nodes>=phaseNodeLimit||(!nodeBudgetOnly&&clock.ElapsedMilliseconds>=phaseDeadline);
    static string HiddenFingerprint(Game g,int actor,ISet<int> ignore=null)=>string.Join("|",g.ControllerById(actor).Opponent.HandZone.Concat(g.ControllerById(actor).Opponent.DeckZone).Where(e=>ignore?.Contains(e.Id)!=true).Select(e=>$"{e.Id}:{e.Card.Id}:{e.Cost}"));
    static bool Missiles(string id)=>id is "EX1_277" or "CORE_EX1_277";
    bool OpponentHiddenUnchanged(Game before,Game after,string fingerprint) {
        if(HiddenFingerprint(after,owner)==fingerprint)return true;
        if(!burnMageTurn)return false;
        var old=before.ControllerById(owner).Opponent;
        var current=after.ControllerById(owner).Opponent;
        var oldHand=old.HandZone.Select(c=>c.Id).ToHashSet();
        var spellwings=old.BoardZone.OfType<Minion>()
            .Where(m=>m.Card.Id is "CORE_DRG_107" or "DRG_107" && !m.IsSilenced)
            .Select(m=>m.Id).Except(current.BoardZone.Select(m=>m.Id)).ToHashSet();
        // Spellwing's publicly known deathrattle only adds a fixed Missile token.
        // Check that all pre-existing hidden entities are unchanged.
        var publicTokens=current.HandZone.Where(c=>!oldHand.Contains(c.Id)&&Missiles(c.Card.Id)
            &&spellwings.Contains(c[GameTag.DISPLAYED_CREATOR])).Select(c=>c.Id).ToHashSet();
        return HiddenFingerprint(after,owner,publicTokens)==fingerprint;
    }
    static object Describe(PlayerTask a)=>new {kind=a.PlayerTaskType.ToString(),source=a.Source?.Id,card=a.Source?.Card.Id,
        name=a.Source?.Card.Name,target=a.ActionTarget?.Id,targetCard=a.ActionTarget?.Card.Id,
        placement=a is PlayCardTask p?p.ZonePosition:(int?)null,choose=a.ChooseOne,label=a.ToString(),actionView=EngineProtocol.ActionView(a)};
    int Priority(PlayerTask a) {
        var p=a.Controller;
        var s=a.PlayerTaskType==PlayerTaskType.HERO_ATTACK?p.Hero:a.Source;
        int score=0;
        if(liveTurn&&a.PlayerTaskType==PlayerTaskType.END_TURN)return -250;
        if(liveTurn&&a is ChooseTask pick&&pick.Choices.Count==1&&p.Game.IdEntityDic.TryGetValue(pick.Choices[0],out var option))
            return option.Card.Id=="BE_013t1"?500:0;
        if(liveTurn&&a.ActionTarget is Minion intercept&&intercept.Controller!=p&&intercept.HasTaunt)score+=125;
        if(liveTurn&&a.PlayerTaskType==PlayerTaskType.ACTIVATE_OLD_GOD)score+=230;
        if(a.ActionTarget is Hero h&&h.Controller!=a.Controller)score+=100;
        if(s!=null) {
            int bonus=a.Controller.BoardZone.OfType<Minion>().Where(m=>!m.IsDormant).Sum(m=>m[GameTag.SPELLPOWER])+s[GameTag.SPELLPOWER];
            int face=s.Card.Id switch {
                "CS2_029" or "CORE_CS2_029"=>6+bonus,
                "CATA_485"=>2+bonus,"CATA_489"=>6+bonus*2,
                "CATA_489t"=>4+bonus,"CATA_489t2"=>2+bonus,
                "TIME_855" or "FIR_910"=>3+bonus,
                "DINO_406" or "JAIL_801"=>4+bonus,
                "EDR_814" or "JAIL_892"=>2+bonus,
                "CATA_785" when p.IsComboActive=>3+bonus,
                "EX1_277" or "CORE_EX1_277" when a.Controller.Opponent.BoardZone.Count==0=>3+bonus,
                _=>0};
            if(a.PlayerTaskType is PlayerTaskType.MINION_ATTACK or PlayerTaskType.HERO_ATTACK&&s is ICharacter character)face=character.AttackDamage;
            bool hitsFace=a.ActionTarget is Hero enemy&&enemy.Controller!=a.Controller
                ||s.Card.Id is "EX1_277" or "CORE_EX1_277"&&a.Controller.Opponent.BoardZone.Count==0;
            if(hitsFace&&face>=a.Controller.Opponent.Hero.Health+a.Controller.Opponent.Hero.Armor)score+=10000;
            else if(hitsFace)score+=face*4;
            if(s.Card[GameTag.SPELLPOWER]>0||s.Card.Id=="CATA_458")score+=180;
            if(s.Card.Id=="TLC_364") {
                int saving=a.Controller.HandZone.Where(c=>c.Id!=s.Id&&!s.Game.HistoryFacts.Query.StartedInDeck(c.Id,a.Controller.Id)).Sum(c=>Math.Min(1,c.Cost));
                score+=saving>s.Cost?160:10;
            }
            if(s.Card.Id=="END_022"||a.ActionTarget?.Card.Id=="END_022")score+=140;
            if(s.Card.Id=="JAIL_312")score+=130;
            if(s.Card.Id=="BE_EVENT_101"||s.Card.Id=="BE_251")score+=120;
            if(s.Card.Id=="FIR_911"||s.Card.Id=="BE_270")score+=60;
            if(liveTurn&&a is PlayCardTask) {
                if(s.Card.Type==CardType.WEAPON&&!p.Hero.IsFrozen&&p.Hero.NumAttacksThisTurn==0)score+=190;
                if(s.Card[GameTag.CHARGE]!=0)score+=220;
                if(s.Card.Id is "CORE_BT_187" or "BT_187")score+=350;
                if(s.Card.Id is "CORE_EX1_145" or "EX1_145" or "GAME_005")score+=140;
                if(s.Card.Id is "BE_287" or "BE_283" or "BE_013" or "BE_014" or "BE_204")score+=170;
            }
            score-=s.Cost;
        }
        if(shamanTurn) {
            if(a is PlayCardTask&&s!=null) {
                if(s.Card.Id=="TIME_218"&&!p.Hero.IsExhausted&&p.Hero.NumAttacksThisTurn==0)score+=220;
                if(s.Card.Id=="DINO_406"&&p.BoardZone.OfType<Minion>().Any(m=>!m.IsExhausted&&m.Card.IsRace(Race.ELEMENTAL)))score+=210;
            }
        }
        if(!burnMageTurn)return score;
        var controller=a.Controller;
        if(!controller.HandZone.Any(c=>Missiles(c.Card.Id)))return score;
        int spellPower=controller.BoardZone.OfType<Minion>().Where(m=>!m.IsDormant).Sum(m=>m[GameTag.SPELLPOWER]);
        var enemyMinions=controller.Opponent.BoardZone.OfType<Minion>().Where(m=>!m.IsDormant).ToArray();
        if(enemyMinions.Length==0 && s!=null && Missiles(s.Card.Id))score+=400;
        if(a is PlayCardTask && s?.Card.Id=="END_022" &&
            !controller.BoardZone.OfType<Minion>().Any(m=>m.Card.Id=="END_022"))score+=700;
        if(a is HeroPowerTask && a.ActionTarget is Minion friendly && friendly.Controller==controller &&
            friendly.Card.Id=="END_022" && !friendly.IsSilenced && friendly.Damage==0 && friendly.Health>1)score+=850;
        if(enemyMinions.Length>0 && s!=null) {
            if(Missiles(s.Card.Id))score-=450;
            if(a.ActionTarget is Minion victim && victim.Controller==controller.Opponent) {
                int damage=s.Card.Id switch {
                    "CATA_485"=>2+spellPower, "CATA_489"=>6+2*spellPower,
                    "CATA_489t"=>4+spellPower, "CORE_SW_108" or "SW_108t"=>2+spellPower, _=>0
                };
                if(damage>=victim.Health && s.Card.Type==CardType.SPELL) {
                    score+=s.Card.Id=="CATA_485" && enemyMinions.Length==2
                        ? 620+Math.Max(0,10-victim.Health) : 520;
                }
            }
        }
        return score;
    }
    Value Visit(Game g,int depth) {
        var p=g.ControllerById(owner);
        foreach(var c in new[]{g.Player1,g.Player2}) {
            int position=0;
            foreach(var card in c.HandZone) {
                if(card.Zone!=c.HandZone||card.ZonePosition!=position++||!ReferenceEquals(g.IdEntityDic[card.Id],card))
                    return Unknown("hand_membership_or_position_inconsistent");
            }
        }
        if(EventContinuationRules.HasPending(g)||p.Opponent.Choice!=null
            ||p.Choice!=null&&(!liveTurn||p.Choice.ChoiceType!=ChoiceType.GENERAL))
            return Unknown("pending_choice_continuation");
        if(p.Hero.Health<=0||p.PlayState is PlayState.LOST or PlayState.TIED)return new(0,0);
        if(p.PlayState==PlayState.WON)return new(1,1,new {kind="lethal"});
        if(p.Opponent.Hero.Health<=0)return Unknown("hero_death_not_finalized");
        if(g.State==State.COMPLETE||g.Turn!=turn||g.CurrentPlayer.Id!=owner)return new(0,0);
        if(Budget())return Unknown("search_budget");
        if(depth>=maxDepth)return Unknown("action_depth");
        nodes++;
        // Full snapshot includes history-dependent rule state, not just visible stats.
        string key=null;
        try {if(exactMemo)key=depth+":"+Convert.ToHexString(SHA256.HashData(g.SaveSnapshot()));}
        catch(NotSupportedException) {key=null;}
        if(key!=null&&memo.TryGetValue(key,out var cached)){cacheHits++;return cached;}
        var legal=Simulation.Legal(g).Where(a=>a.Controller.Id==owner&&a.PlayerTaskType!=PlayerTaskType.CONCEDE
            &&(liveTurn||a.PlayerTaskType!=PlayerTaskType.END_TURN)
            &&(!publicThreat||(a.Source?.Zone?.Type!=Zone.HAND
                &&a.PlayerTaskType is not (PlayerTaskType.PLAY_CARD or PlayerTaskType.TRADE_CARD or PlayerTaskType.PREPARE_CARD))))
            .OrderByDescending(Priority).ToList();
        double lower=0,upper=0;object best=null;
        foreach(var a in legal) {
            if(Budget()){upper=1;Unknown("search_budget");break;}
            Value v;
            if(a.Source!=null&&blockedCards.Contains(a.Source.Card.Id))v=Unknown("blocked_card:"+a.Source.Card.Id);
            else v=Action(g,a,depth);
            upper=Math.Max(upper,v.Upper);
            if(v.Lower>lower+Eps){lower=v.Lower;best=v.Policy;}
            if(lower>=1-Eps){lower=upper=1;break;}
        }
        var result=new Value(lower,upper,best);
        if(key!=null&&Math.Abs(upper-lower)<Eps)memo[key]=result;
        return result;
    }
    Value Action(Game before,PlayerTask original,int depth) {
        string actionKey=Simulation.TaskKey(original),hidden=HiddenFingerprint(before,owner);
        var oldDeck=before.ControllerById(owner).DeckZone.Select(c=>c.Id).OrderBy(id=>id).ToArray();
        var pending=new Stack<(int[] Prefix,double Mass)>();pending.Push((Array.Empty<int>(),1));
        double lower=0,upper=0;int branches=0;var outcomes=new List<object>();
        void Expand(int count,int[] prefix,double mass) {
            if(deterministicOnly){upper+=mass;Unknown("chance_deferred_to_probability_pass");}
            else if(pending.Count+count>maxChance){upper+=mass;Unknown("chance_fanout");}
            else for(int i=count-1;i>=0;i--)pending.Push((prefix.Append(i).ToArray(),mass/count));
        }
        while(pending.Count>0) {
            if(Budget()||branches>=maxChance){upper+=pending.Sum(x=>x.Mass);Unknown("chance_or_time_budget");break;}
            var (prefix,mass)=pending.Pop();branches++;attempts++;
            Game child=null;int cursor=0;
            try {
                child=before.CloneExact(history:false);
                var matches=Simulation.Legal(child).Where(a=>Simulation.TaskKey(a)==actionKey).Take(2).ToArray();
                if(matches.Length!=1) {
                    upper+=mass;
                    Unknown($"clone_legal_action_{(matches.Length==0?"missing":"ambiguous")}:{original.PlayerTaskType}");
                    continue;
                }
                var task=matches[0];
                child.SetAnalysisRandomChoice(bound=> {
                    if(bound==1)return 0;
                    if(cursor>=prefix.Length)throw new ChanceNeeded(bound);
                    return prefix[cursor++];
                });
                if(!Simulation.Process(child,task))throw new InvalidOperationException("legal_action_rejected");
                child.SetAnalysisRandomChoice(null);
                Value v;
                if(original.PlayerTaskType==PlayerTaskType.END_TURN&&child.Turn!=turn)v=new(0,0);
                else if(!OpponentHiddenUnchanged(before,child,hidden))v=Unknown("opponent_hidden_zone_changed");
                else if(!drawsKnown&&!child.ControllerById(owner).DeckZone.Select(c=>c.Id).OrderBy(id=>id).SequenceEqual(oldDeck))v=Unknown("remaining_deck_not_verified");
                else v=Visit(child,depth+1);
                lower+=mass*v.Lower;upper+=mass*v.Upper;
                if(outcomes.Count<12)outcomes.Add(new {probability=mass,randomChoices=prefix,lower=v.Lower,upper=v.Upper,next=v.Policy});
            }
            catch(ChanceNeeded chance) {
                // Every prefix is replayed from the same pre-action clone. A
                // player can react only after the action's observed outcome.
                Expand(chance.Count,prefix,mass);
            }
            catch(Exception ex) {
                // TaskQueue wraps effect exceptions; preserve chance suspension
                // rather than misclassifying it as a broken card implementation.
                Exception inner=ex;while(inner.InnerException!=null&&inner is not ChanceNeeded)inner=inner.InnerException;
                if(inner is ChanceNeeded wrapped)Expand(wrapped.Count,prefix,mass);
                else {
                    upper+=mass;
                    var method=new StackTrace(inner).GetFrames()?.Select(frame=>frame.GetMethod())
                        .FirstOrDefault(m=>m?.DeclaringType?.Namespace?.StartsWith("SabberStoneCore",StringComparison.Ordinal)==true);
                    var site=method==null?"":$" @ {method.DeclaringType.Name}.{method.Name}";
                    Unknown("engine_branch:"+inner.GetType().Name+":"+inner.Message+site);
                }
            }
            finally {child?.SetAnalysisRandomChoice(null);}
        }
        return new(lower,Math.Min(1,upper),new {kind="decision",action=Describe(original),lower,upper=Math.Min(1,upper),outcomes,
            outcomesTruncated=branches>outcomes.Count,rule="choose action first, then condition continuation on observed outcome"});
    }
    public object Run(Game source) {
        owner=source.CurrentPlayer.Id;turn=source.Turn;
        if(!publicThreat&&source.CurrentOpponent.SecretZone.Count>0)return new {status="blocked",reason="opponent_secrets_require_belief_model"};
        Game game;
        try {game=source.CloneExact(history:false);}
        catch(NotSupportedException ex) {return new {status="blocked",reason=ex.Message};}
        // Uniform sampling without replacement; never read the actual next card.
        game.ControllerById(owner).DeckZone.DrawWithRandom=true;
        bool deterministicTurn=liveTurn||burnMageTurn||shamanTurn;
        deterministicOnly=true;phaseDeadline=deterministicTurn?maxMs:maxMs/2;
        phaseNodeLimit=deterministicTurn?maxNodes:Math.Max(1,maxNodes/2);
        var value=Visit(game,0);
        if(!deterministicTurn&&value.Lower<1-Eps&&(nodeBudgetOnly?nodes<maxNodes:clock.ElapsedMilliseconds<maxMs)) {
            deterministicOnly=false;phaseDeadline=maxMs;phaseNodeLimit=maxNodes;memo.Clear();
            var probabilistic=Visit(game,0);
            value=new(Math.Max(value.Lower,probabilistic.Lower),Math.Min(value.Upper,probabilistic.Upper),
                probabilistic.Lower>value.Lower?probabilistic.Policy:value.Policy);
        }
        return new {status=value.Lower>=1-Eps?"model_certain_lethal":value.Lower>0?"model_probabilistic_lethal":value.Upper<Eps?"no_lethal_in_scope":"unresolved",
            probabilityLower=value.Lower,probabilityUpper=value.Upper,exactWithinScope=Math.Abs(value.Upper-value.Lower)<Eps,
            policy=value.Policy,nodes,actionExecutions=attempts,cacheHits,elapsedMs=clock.ElapsedMilliseconds,limits,
            scope=new {currentTurnOnly=true,endTurnTriggers=liveTurn,knownRemainingDeck=drawsKnown,
                budgetMode=nodeBudgetOnly?"fixed_nodes":"nodes_and_time",maxNodes,
                excludedCards=blockedCards,publicThreatOnly=publicThreat,
                probabilities="uniform bounded engine choices; conditional on restored rule state and supplied deck composition",
                orderRules=shamanTurn?"hero attack buffs, board buffs, taunt removal, direct damage; ordering only"
                    :"spellpower, useful discount, self-damage enablers, generation, draw; ordering only, never mandatory pruning"}};
    }
}
