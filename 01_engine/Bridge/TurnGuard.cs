using System.Text.Json;
using HsSim;
using SabberStoneCore.Actions;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.PlayerTasks;

static partial class EngineProtocol
{
    sealed class GuardChance(int count) : Exception { public int Count { get; } = count; }

    static List<PlayerTask> GuardLegal(Game position) =>
        Simulation.Legal(position).Where(a=>a.PlayerTaskType!=PlayerTaskType.CONCEDE).ToList();

    static object Guard(JsonElement request, bool outcomeOnly=false)
    {
        if(game==null||faulted||verificationOnly||game.State==State.COMPLETE
            ||request.GetProperty("revision").GetInt32()!=revision)
            throw new ArgumentException("Turn preview requires the current game revision");
        if(observedRestore?.Limitations.Count>0)
            return new {status="unknown",reason="restore_incomplete"};
        var path=request.GetProperty("path").EnumerateArray().Select(x=>x.GetInt32()).ToArray();
        if(path.Length is <1 or >16)throw new ArgumentException("Turn preview requires 1–16 actions");
        if(eventHost.Waiting||EventContinuationRules.HasPending(game))
            return new {status="unknown",reason="pending_event"};
        int[] choices=outcomeOnly&&request.TryGetProperty("randomChoices",out var tape)
            ? tape.EnumerateArray().Select(x=>x.GetInt32()).ToArray() : Array.Empty<int>();
        int cursor=0;
        if(choices.Length>32)throw new ArgumentException("Chance tape must contain at most 32 entries");
        var owner=game.CurrentPlayer.Id;
        var history=events.TakeLast(30).ToList();
        try {
            var branch=game.CloneExact(history:false);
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
                if(!actor.DeckZone.Select(c=>c.Id).Order().SequenceEqual(ownDeck))
                    return new {status="unknown",reason="own_deck_changed"};
                var afterEnemyDeck=enemy.DeckZone.Select(c=>c.Id).ToHashSet();
                var removed=enemyDeck.Values.Where(c=>!afterEnemyDeck.Contains(c.Id)).ToArray();
                if(afterEnemyDeck.Any(id=>!enemyDeck.ContainsKey(id))
                    ||!end&&(removed.Length!=0||!enemy.HandZone.Select(c=>c.Id).Order().SequenceEqual(enemyHand))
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
