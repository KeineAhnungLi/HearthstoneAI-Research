using SabberStoneCore.Actions;
using SabberStoneCore.Enums;
using SabberStoneCore.Loader;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;

namespace SabberStoneCore.Tasks.SimpleTasks
{
    // Keep the generated header and its borrowed payload in snapshot state.
    internal sealed class AssembleHeaderTask : SimpleTask
    {
        private readonly Card header;
        private readonly ISimpleTask payload;

        internal AssembleHeaderTask(Card header, ISimpleTask payload)
        {
            this.header = header;
            this.payload = payload;
        }

        public override TaskState Process(in Game game, in Controller controller, in IEntity source,
            in IPlayable target, in TaskStack stack = null)
        {
            using var historyShuffle = game.Facts.Shuffle(controller.Id);
            if (header.Id == "BE_270")
            {
                for (int i = 0; i < 2; i++)
                {
                    bool room = !controller.HandZone.IsFull;
                    var drawn = Generic.Draw(controller);
                    if (room && drawn != null && drawn is not Minion)
                        payload.Process(game, controller, source, target, new TaskStack());
                }
                return TaskState.COMPLETE;
            }
            int repeats = AssembleSplitRecipes.RunHeader(header, game, controller, source, target, stack);
            for (int i = 0; i < repeats; i++)
                payload.Process(game, controller, source, target, new TaskStack());
            return TaskState.COMPLETE;
        }
    }
}
