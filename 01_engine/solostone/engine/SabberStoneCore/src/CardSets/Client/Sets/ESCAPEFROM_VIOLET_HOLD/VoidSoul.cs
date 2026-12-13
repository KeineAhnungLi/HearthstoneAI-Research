using System;
using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;
using SabberStoneCore.CardSets.Client;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class VoidSoul
    {
        internal const int DbfId = 126662;
        private static OfflinePoolFilter Filter() => OfflinePoolFilter.Random(type: CardType.MINION, race: Race.DEMON);
        internal static PoolRequirement[] DeclarePools() => new[] { new PoolRequirement("void-demon-tier", Filter(), new[] { "DEMONHUNTER" },
            PoolCostBinding.StackNumber, 1, allowThinExactCost: true, destination: PoolDestination.Summon) };
        internal const GameTag ObservedCastOffset = (GameTag)31274;
        internal static int LedgerTier(Controller owner) => 1 + owner.Game.HistoryFacts.Query.Casts().Count(c =>
            c.ControllerId == owner.Id && c.DefinitionKnown && c.DbfId == DbfId && c.Outcome == HistoryCastOutcome.Completed);
        private static int Tier(IPlayable soul) => Math.Clamp(LedgerTier(soul.Controller)+soul.Controller[ObservedCastOffset],1,10);
        [StandardCard("JAIL_732", DbfId)]
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.SetPlayRequirements(new Dictionary<PlayReq, int> { { PlayReq.REQ_NUM_MINION_SLOTS, 1 } });
            card.HistoryDisplay(GameTag.TAG_SCRIPT_DATA_NUM_1, Tier);
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                var work = new TaskStack { Number = Tier((IPlayable)s) };
                if (c.BoardZone.IsFull) return;
                var context = new EffectContext(g, c.Id, s.Id, stack: work);
                // In Black Empire Standard the two-cost Demon Treasure Fiend is
                // eligible for Void Soul, despite being an Event-set printing.
                var eventDemon = Balance3702.Enabled && work.Number == 2 && g.OfflinePools.Sets.Contains("BE")
                    ? Cards.FromId("BE_EVENT_103") : null;
                var chosen = context.PickRandomCard(Filter(), PoolCostBinding.StackNumber, DbfId,
                    confirmedCandidates: eventDemon == null ? null : new[] { eventDemon });
                if (chosen != null) context.Summon(chosen.Id);
            }) };
        }
    }
}
