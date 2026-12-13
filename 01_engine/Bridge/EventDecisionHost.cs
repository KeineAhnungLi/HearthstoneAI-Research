using SabberStoneCore.Actions;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Decisions;

// Compatibility adapter for the web protocol. Execution is synchronous; all
// continuation data lives in the engine checkpoint/journal, never in a thread.
sealed class EventDecisionHost : IDisposable
{
    readonly Game game;
    bool disposed;
    public bool Waiting => EventContinuationRules.HasPending(game);
    public int OwnerId => EventContinuationRules.OwnerId(game);
    public long DecisionId => EventContinuationRules.DecisionId(game);
    public EventDecisionHost(Game value) { game=value;EventContinuationRules.Enable(game); }
    public void Start(Func<bool> action) {
        if(disposed)throw new ObjectDisposedException(nameof(EventDecisionHost));
        if(Waiting)throw new InvalidOperationException("请先完成当前选择");
        if(!action())throw new InvalidOperationException("引擎拒绝了已列出的合法动作");
    }
    public void Answer(int ownerId,long decisionId,int selected) {
        if(disposed)throw new ObjectDisposedException(nameof(EventDecisionHost));
        if(!EventContinuationRules.Answer(game,new DecisionAnswer(decisionId,ownerId,new[]{selected}),out var error))
            throw new ArgumentException(error);
    }
    public void Dispose() { disposed=true; }
}
