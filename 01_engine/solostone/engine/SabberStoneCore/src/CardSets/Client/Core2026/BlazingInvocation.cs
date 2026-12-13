using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Core2026
{
    internal static class BlazingInvocation
    {
        internal const int DbfId = 120572;
        internal static void Configure(Card card)
        {
            card.Power = new Power { PowerTask = new DecisionSpellTask("client/CORE_GIL_836/v1",
                new DiscoverThenContinueTask(Sets.CoreCostPools.BattlecryMinion(), recipeDbfId: DbfId),
                new CustomTask((g, c, s, t, stack) => {
                    var chosen = stack.Playables.SingleOrDefault();
                    if (chosen == null) return;
                    var discount = Enchantment.GetInstance(c, (IPlayable)s, chosen, Cards.FromId("GBL_003e"));
                    discount[(GameTag)1284] = DbfId;
                    CostRules.AddModifier((Playable)chosen, EffectOperator.ADD, -1);
                    if (Generic.RemoveFromZone(c, chosen)) Generic.AddHandPhase(c, chosen);
                })) };
        }
    }
}
