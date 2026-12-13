using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class CoreWagglePick
    {
        internal const int DbfId = 120462;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.Power = new Power { DeathrattleTask = ComplexTask.Create(
                new RandomTask(1, EntityType.MINIONS),
                new ReturnHandTask(EntityType.STACK),
                new CustomTask((g, c, s, t, stack) => {
                    if (stack.Playables[0] is not Playable returned || returned.Zone != c.HandZone) return;
                    var discount = Enchantment.GetInstance(c, (IPlayable)s, returned, Cards.FromId("GBL_002e"));
                    discount[(GameTag)1284] = DbfId;
                    CostRules.AddModifier(returned, EffectOperator.ADD, -2);
                })) };
        }
    }
}
