using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class TankRegiment
    {
        internal const int DbfId = 129792;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                int position = s is Minion source && source.Zone == c.BoardZone ? source.ZonePosition : c.BoardZone.SlotCount;
                var copy = new SummonCopyTask(EntityType.SOURCE, side: SummonSide.NUMBER);
                copy.Process(g, c, s, null, new TaskStack { Number = position + 2 });
                copy.Process(g, c, s, null, new TaskStack { Number = position + 1 });
            }),
                DeathrattleTask = EffectContext.Task(ctx => ctx.RunLegacy(ComplexTask.DamageRandomTargets(1, EntityType.ENEMIES, 3))) };
        }

    }
}
