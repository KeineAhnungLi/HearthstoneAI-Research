using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class LivingParadox
    {
        internal const int DbfId = 120966;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                var ctx = new EffectContext(g, c.Id, s.Id, stack: stack);
                // The first Paradox appears to the right, the second to the left.
                var source = s as Minion;
                int right = source?.Zone == c.BoardZone ? source.ZonePosition + 1 : c.BoardZone.SlotCount;
                ctx.Summon("TIME_059", right);
                int left = source?.Zone == c.BoardZone ? source.ZonePosition : c.BoardZone.SlotCount;
                ctx.Summon("TIME_059", left);
            }) };
        }
    }
}
