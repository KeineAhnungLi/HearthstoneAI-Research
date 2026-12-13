using System;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class DragonscaleArmaments
    {
        internal const int DbfId = 114511;
        internal const GameTag ObservedPartitionIncomplete = (GameTag)31275;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.ConsumesHistory = true;
            // Rule: history-facts R2/v1 uses physical entity origin relative to caster; missing partitions do not draw.
            card.Power = new Power { PowerTask = new CustomTask((game, controller, source, target, stack) => {
                if (source[ObservedPartitionIncomplete] != 0 && !game.IsAnalysisReadyPlay((IPlayable)source))
                    throw new InvalidOperationException("dragonscale_armaments_deck_partition_unverified");
                var ctx = new EffectContext(game, controller.Id, source.Id, target?.Id, stack);
                ctx.DrawWhere(candidate => candidate.Card.Type == CardType.SPELL
                    && ctx.History.StartedInDeck(candidate.Id, ctx.ControllerId));
                ctx.DrawWhere(candidate => candidate.Card.Type == CardType.SPELL
                    && !ctx.History.StartedInDeck(candidate.Id, ctx.ControllerId));
            }) };
        }
    }
}
