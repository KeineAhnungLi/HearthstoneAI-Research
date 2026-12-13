using SabberStoneCore.Actions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class ScarletBruiser
    {
        internal const int DbfId = 126618;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { DeathrattleTask = new CustomTask((g, c, s, t, stack) => {
                if (!VigilantSentry.NoNeutralCards((IPlayable)s)
                    && g.AnalysisScarletDeck?.Invoke(s)!=true) return;
                var ctx = new EffectContext(g, c.Id, s.Id, stack: stack);
                var chosen = ctx.PickRandomCard(OfflinePoolDeclarations.PaladinCard(), recipeDbfId: DbfId);
                if (chosen == null) return;
                var generated = Entity.FromCard(c, chosen);
                generated[GameTag.DISPLAYED_CREATOR] = s.Id;
                Generic.AddHandPhase(c, generated);
                if (generated is Playable held && held.Zone == c.HandZone)
                {
                    var discount = Enchantment.GetInstance(c, (IPlayable)s, held, Cards.FromId("GBL_002e"));
                    discount[(GameTag)1284] = DbfId;
                    CostRules.AddModifier(held, EffectOperator.SUB, 2, enchantmentId: discount.Id);
                }
            }) };
        }
    }
}
