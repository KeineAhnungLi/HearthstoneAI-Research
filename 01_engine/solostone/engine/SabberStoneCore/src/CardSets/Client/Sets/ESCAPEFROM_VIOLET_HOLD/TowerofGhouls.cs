using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class TowerofGhouls
    {
        internal const int DbfId = 126252;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { Trigger = new Trigger(TriggerType.TAKE_DAMAGE) {
                TriggerSource = TriggerSource.SELF,
                SingleTask = new CustomTask((g, c, s, t, stack) => {
                    var ctx = new EffectContext(g, c.Id, s.Id, stack: stack);
                    SummonAdjacent(c, s, ctx);
                })
            } };
        }

        internal static void SummonAdjacent(Controller controller, IEntity source, EffectContext context)
        {
            var minion = source as Minion ?? (source as Enchantment)?.Target as Minion;
            for (int i = 0; i < 2 && !controller.BoardZone.IsFull; i++)
            {
                int position = minion?.Zone == controller.BoardZone
                    ? minion.ZonePosition + i : EffectContext.DeathrattlePosition(controller, source) + i;
                context.Summon("HERO_11bpt", position);
            }
        }

        internal static void ConfigureGhoul(Card card)
        {
            card.Implemented = true;
            card.Power = new Power { Trigger = new Trigger(TriggerType.TURN_END) {
                SingleTask = new DestroyTask(EntityType.SOURCE)
            } };
        }
    }
}
