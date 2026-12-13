using SabberStoneCore.Actions;
using SabberStoneCore.Conditions;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class CuriousExplorer
    {
        internal const int DbfId = 118223;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { DeathrattleTask = ComplexTask.Create(
                new IncludeTask(EntityType.OP_HAND),
                new FilterStackTask(SelfCondition.IsMinion),
                new RandomTask(1, EntityType.STACK),
                new CustomTask((g, c, s, t, stack) => {
                    var target = (Playable)stack.Playables[0];
                    var discount = Enchantment.GetInstance(c, (IPlayable)s, target, Cards.FromId("GBL_002e"));
                    discount[(GameTag)1284] = DbfId;
                    CostRules.AddModifier(target, EffectOperator.ADD, -2);
                })) };
        }
    }
}
