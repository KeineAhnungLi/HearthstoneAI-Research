using SabberStoneCore.Actions;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;

namespace SabberStoneCore.Tasks
{
    // The durable action journal catches its explicit pause signal after legacy
    // finally scopes unwind. No worker thread remains parked between answers.
    internal sealed class EventDecisionTask : SimpleTask
    {
        private readonly SuspendableTask recipe;
        internal EventDecisionTask(SuspendableTask value) { recipe = value; }
        public override TaskState Process(in Game game, in Controller controller, in IEntity source,
            in IPlayable target, in TaskStack stack = null)
        {
            int previous = controller[Generic.AutomaticDecisionTag];
            controller[Generic.AutomaticDecisionTag] = 1;
            game.TaskQueue.StartEvent();
            try
            {
                game.Resolution.RunAutomaticEffect(game, recipe.RecipeKey, controller, source, target,
                    stack ?? new TaskStack(), EventContinuationRules.Selector(game, controller), isolatePendingChoice: true);
                game.ProcessTasks();
                return TaskState.COMPLETE;
            }
            finally { game.TaskQueue.EndEvent(); controller[Generic.AutomaticDecisionTag] = previous; }
        }
    }
}
