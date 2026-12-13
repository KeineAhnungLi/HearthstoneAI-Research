using SabberStoneCore.Actions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class UnearthedArtifacts
    {
        internal const int DbfId = 118199;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.ConsumesHistory = true;
            card.PoweredUpWhen(DiscoveredThisTurn);
            card.Power = new Power { PowerTask = new SabberStoneCore.Tasks.SimpleTasks.CustomTask((g,c,s,t,stack) => {
                var ctx = new EffectContext(g, c.Id, s.Id, stack: stack);
                bool discovered = g.IsAnalysisReadyPlay((IPlayable)s) || DiscoveryStateRules.ThisTurn(c);
                var chosen = ctx.PickRandomCard(discovered ? TheLostCityPools.FourCostMinion() : TheLostCityPools.TwoCostMinion(), recipeDbfId: DbfId);
                if (chosen != null) ctx.Summon(chosen.Id);
            }) };
        }

        private static bool DiscoveredThisTurn(IPlayable source) => DiscoveryStateRules.ThisTurn(source.Controller);
    }
}
