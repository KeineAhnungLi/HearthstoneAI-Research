using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class CoreWebspinner
    {
        internal const int DbfId = 69692;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            int recipe = card.AssetId;
            card.Power = new Power { DeathrattleTask = EffectContext.Task(ctx => {
                var chosen = ctx.PickRandomCard(CoreCostPools.Beast(), recipeDbfId: recipe);
                if (chosen != null) ctx.AddToHand(chosen.Id);
                return TaskState.COMPLETE;
            }) };
        }
    }
}
