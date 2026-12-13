using System;
using System.Linq;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Broodwatcher
    {
        internal const int DbfId = 122968;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.ConsumesHistory = true;
            card.PoweredUpWhen(IsReady);
            // Rule: R6 counts this hand residence's Mana, excluding own play; copies/bounces reset, ready overflow summons are lost.
            card.Power = new Power {
                Trigger = new MultiTrigger(Display(TriggerType.ZONE), Display(TriggerType.AFTER_PLAY_CARD),
                    Display(TriggerType.AFTER_CAST), Display(TriggerType.INSPIRE), Display(TriggerType.CARD_PREPARED)),
                PowerTask = new CustomTask((g, c, s, t, stack) => {
                    var ctx = new EffectContext(g, c.Id, s.Id, stack: stack);
                    if (!IsReady((IPlayable)s))
                    {
                        ctx.AddToHand("CATA_132t", 2);
                        return;
                    }
                    if (s is Minion source && source.Zone == c.BoardZone) {
                        ctx.Summon("CATA_132t", source.ZonePosition + 1);
                        ctx.Summon("CATA_132t", source.ZonePosition);
                    } else {
                        ctx.Summon("CATA_132t");
                        ctx.Summon("CATA_132t");
                    }
                })
            };
        }

        private const GameTag ObservedHandEntry=(GameTag)31281, ObservedSpentOffset=(GameTag)31282;

        private static int ManaSpent(IPlayable source)
        {
            var q=source.Game.HistoryFacts.Query;
            int spent=q.ManaSpentWhileHolding(source.Id,source.Controller.Id);
            if(source[ObservedHandEntry]>0&&q.Residences(source.Id,Zone.HAND).LastOrDefault().EntrySequence==source[ObservedHandEntry])
                spent+=source[ObservedSpentOffset];
            return spent;
        }

        internal static bool RestoreObserved(IPlayable source,int remaining)
        {
            if(remaining is <0 or >8)return false;
            var q=source.Game.HistoryFacts.Query;
            var hand=q.Residences(source.Id,Zone.HAND).LastOrDefault();
            if(hand.EntrySequence<=0||hand.ExitSequence.HasValue)return false;
            source[ObservedHandEntry]=checked((int)hand.EntrySequence);
            source[ObservedSpentOffset]=8-remaining-q.ManaSpentWhileHolding(source.Id,source.Controller.Id);
            return true;
        }

        private static bool IsReady(IPlayable source) => ManaSpent(source)>=8;

        private static Trigger Display(TriggerType type) => new Trigger(type) {
            TriggerActivation = TriggerActivation.HAND,
            TriggerSource = TriggerSource.FRIENDLY,
            FastExecution = true,
            SingleTask = new CustomTask((g, c, s, t, stack) =>
                s[GameTag.TAG_SCRIPT_DATA_NUM_1] = Math.Max(0, 8 - ManaSpent((IPlayable)s)))
        };
    }
}
