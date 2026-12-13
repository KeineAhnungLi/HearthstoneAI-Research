using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class ContrabandWands
    {
        internal const int DbfId = 126109;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            var wands = new AddCardTo("EX1_277", EntityType.HAND, 3);
            card.Power = new Power { PowerTask = new CustomTask((game, controller, source, target, stack) => {
                // Finish adding the batch before newly adjacent Shatter halves can free a hand slot.
                using var entries = controller.HandZone.DeferCardStateEntry();
                wands.Process(game, controller, source, target, stack);
            }) };
        }
    }
}
