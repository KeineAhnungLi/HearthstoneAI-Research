using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Auras;
using SabberStoneCore.Conditions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Sawbones
    {
        internal const int DbfId = 126260;
        [StandardCard("JAIL_444", DbfId)]
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            if (Balance3702.Enabled)
            {
                card.SetPrintedCost(6);
                card.SetPrintedStats(6, 3);
            }
            card.ConsumesHistory = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                var ctx = new EffectContext(g, c.Id, s.Id);
                var victims = c.BoardZone.GetAll().Where(m => m.Id != s.Id && !m.Untouchable && !m.IsDead && !m.ToBeDestroyed).ToArray();
                foreach (var minion in victims) minion.Destroy();
                // The draw and mana refresh are part of the battlecry body, before deathrattles resolve.
                int count = victims.Count(m => m.ToBeDestroyed);
                for (int i = 0; i < count; i++)
                {
                    // Authored draw CardDefs need a typed source impact before each draw SHOW.
                    if (g.History) g.PowerHistory.Add(new SabberStoneCore.Kettle.PowerHistoryMetaData {
                        Type = MetaDataType.TARGET, Info = new System.Collections.Generic.List<int> { s.Id }
                    });
                    ctx.Draw(); ctx.RefreshMana(1);
                }
            }) };
        }
    }
}
