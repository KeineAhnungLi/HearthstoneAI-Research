using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Soothsayer
    {
        internal const int DbfId = 124079;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { DeathrattleTask = new CustomTask((g, c, s, t, stack) => {
                var ctx = new EffectContext(g, c.Id, s.Id, stack: stack);
                ctx.Heal(c.Hero.Id, 6);
                var chosen = ctx.PickRandomCard(EscapeFromVioletHoldPools.SixCostMinion(), recipeDbfId: DbfId);
                if (chosen == null) return;
                int position = EffectContext.DeathrattlePosition(c, s);
                ctx.Summon(chosen.Id, position);
            }) };
        }
    }
}
