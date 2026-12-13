using System;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class FelwoodTreant
    {
        internal const int DbfId = 122967;
        [StandardCard("CATA_131", DbfId)]
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.HistoryDisplay(GameTag.TAG_SCRIPT_DATA_NUM_1, Remaining);
            card.PoweredUpWhen(Ready);
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                if (!Ready((IPlayable)s))
                    Generic.AddTempMana(c, 1);
                else if (c.BaseMana >= c[GameTag.MAXRESOURCES])
                    new EffectContext(g, c.Id, s.Id, stack: stack).RefreshMana(1);
                else
                    Generic.ChangeManaCrystal(c, 1, true);
            }) };
        }

        private const GameTag ObservedResidence=(GameTag)31274, ObservedSpentOffset=(GameTag)31275;
        internal static bool RestoreObserved(IPlayable source,int remaining)
        {
            var query=source.Game.HistoryFacts.Query;
            var residence=query.Residences(source.Id,Zone.HAND).LastOrDefault().EntrySequence;
            if(residence==0||remaining is <0 or >4)return false;
            source[ObservedResidence]=checked((int)residence);
            source[ObservedSpentOffset]=4-remaining-query.ManaSpentWhileHolding(source.Id,source.Controller.Id);
            return true;
        }
        private static int Remaining(IPlayable source)
        {
            var query=source.Game.HistoryFacts.Query;
            int paid=query.ManaSpentWhileHolding(source.Id,source.Controller.Id);
            if(source[ObservedResidence]!=0&&source[ObservedResidence]==query.Residences(source.Id,Zone.HAND).LastOrDefault().EntrySequence)
                paid+=source[ObservedSpentOffset];
            return Math.Max(0,4-paid);
        }
        private static bool Ready(IPlayable source) => Remaining(source) == 0;
    }
}
