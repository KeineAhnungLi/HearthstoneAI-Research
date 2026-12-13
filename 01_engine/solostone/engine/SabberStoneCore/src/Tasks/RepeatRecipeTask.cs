using System;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;

namespace SabberStoneCore.Tasks
{
    // The scheduler saves the repetition count and runs one isolated child at a time.
    // A child's scratch stack cannot overwrite its parent's repetition count.
    internal sealed class RepeatRecipeTask : SimpleTask
    {
        internal readonly SuspendableTask Recipe;
        internal readonly Func<Game, Controller, IEntity, IPlayable, TaskStack, int> Count;
        internal RepeatRecipeTask(SuspendableTask recipe, Func<Game, Controller, IEntity, IPlayable, TaskStack, int> count)
        { Recipe = recipe; Count = count; }
        public override TaskState Process(in Game game, in Controller controller, in IEntity source,
            in IPlayable target, in TaskStack stack = null)
            => throw new NotSupportedException("Repeated recipes require the effect scheduler.");
    }
}
