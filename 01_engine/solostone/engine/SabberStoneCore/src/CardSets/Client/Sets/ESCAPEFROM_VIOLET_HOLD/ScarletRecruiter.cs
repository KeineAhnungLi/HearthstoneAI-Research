using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class ScarletRecruiter
    {
        internal const int DbfId = 127319;
        // Summon the first recruit to the right and the second to the left when the source survives.
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                int amount = System.Math.Min(2, c.BoardZone.FreeSpace);
                if (amount == 0) return;
                var pool = c.DeckZone.GetAll().OfType<Minion>().Where(m => m.Cost <= 2).ToArray();
                if (pool.Length == 0) return;
                int count = System.Math.Min(amount, pool.Length);
                var observed = g.AnalysisTargets?.Invoke(s, pool, count);
                var picks = observed == null ? pool.ChooseNElements(count, g.Random)
                    : observed.Select(index => pool[index]);
                if (pool.Length > amount) g.OnRandomHappened(true);
                var summoned = new List<Minion>();
                foreach (var minion in picks)
                {
                    if (c.BoardZone.IsFull) break;
                    bool sourceInPlay = s.Zone == c.BoardZone;
                    IPlayable anchor = sourceInPlay ? (IPlayable)s : summoned.LastOrDefault(m => m.Zone == c.BoardZone);
                    int position = anchor == null ? c.BoardZone.SlotCount
                        : Enumerable.Range(0, c.BoardZone.SlotCount).First(i => c.BoardZone.GetSlot(i) == anchor)
                            + (sourceInPlay && summoned.Count == 1 ? 0 : 1);
                    c.DeckZone.Remove(minion);
                    Generic.SummonBlock(g, minion, position, s);
                    summoned.Add(minion);
                }
                foreach (var minion in summoned.Where(m => m.Zone == c.BoardZone))
                    Generic.AddEnchantmentBlock(g, Cards.FromId("JAIL_516e"), (IPlayable)s, minion);
            }) };
        }

        internal static void ConfigureBuff(Card card)
        {
            card.Implemented = true;
            card.Power = new Power { Enchant = new Enchant(Effects.Rush) };
        }
    }
}
