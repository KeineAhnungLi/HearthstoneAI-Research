using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Conditions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class TormentedDreadwing
    {
        internal const int DbfId = 116673;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { DeathrattleTask = new CustomTask((g, c, s, t, stack) => {
                var drawStack = new TaskStack();
                ComplexTask.DrawFromDeck(2, SelfCondition.IsRace(Race.DRAGON)).Process(g, c, s, null, drawStack);
                foreach (var drawn in drawStack.Playables.OfType<Playable>().Where(p => p.Zone == c.HandZone))
                {
                    var discount = Enchantment.GetInstance(c, (IPlayable)s, drawn, Cards.FromId("GBL_003e"));
                    discount[(GameTag)1284] = DbfId;
                    CostRules.AddModifier(drawn, EffectOperator.ADD, -1, enchantmentId: discount.Id);
                }
            }) };
        }
    }
}
