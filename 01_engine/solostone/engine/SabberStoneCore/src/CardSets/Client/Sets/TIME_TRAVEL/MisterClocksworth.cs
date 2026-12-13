using System;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class MisterClocksworth
    {
        internal const int DbfId = 120646;
        internal static readonly OfflinePoolFilter Filter = new OfflinePoolFilter(PoolScope.Standard,
            PoolClassMode.Any, type: CardType.MINION, rarity: Rarity.LEGENDARY);
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                var context = new EffectContext(g, c.Id, s.Id, stack: stack);
                for (int i = 0; i < 2 && !c.BoardZone.IsFull; i++)
                {
                    // Watfin can grant this battlecry to a card with a different
                    // entity definition. Each Clocksworth form declares its own pool.
                    var pick = context.PickRandomCard(Filter, recipeDbfId: card.AssetId);
                    if (pick == null) continue;
                    int position = ((IPlayable)s).ZonePosition + (i == 0 ? 1 : 0);
                    context.Summon(pick.Id, Math.Min(position, c.BoardZone.SlotCount));
                }
            }) };
        }
    }
}
