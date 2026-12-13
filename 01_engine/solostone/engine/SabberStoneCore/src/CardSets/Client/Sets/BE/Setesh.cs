using System;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Setesh
    {
        internal const int DbfId = 129935;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            if (Balance3702.Enabled)
            {
                card.SetPrintedCost(6);
                card.SetPrintedStats(6, 6);
            }
            card.Power = new Power { PowerTask = ComplexTask.Create(new ArmorTask(20),
                new CustomTask((g, c, s, t, stack) =>
                    Generic.AddEnchantmentBlock(g, Cards.FromId("BE_557e2"), (IPlayable)s, c, 2))) };
        }

        internal static void ConfigureTimer(Card card)
        {
            card.Implemented = true;
            card.Power = new Power { Trigger = new Trigger(TriggerType.TURN_START) {
                SingleTask = new CustomTask((g, c, s, t, stack) => {
                    if (--s[GameTag.TAG_SCRIPT_DATA_NUM_1] > 0) return;
                    int armor = c.Hero.Armor;
                    c.Hero.Armor = 0;
                    ((Enchantment)s).Remove();
                    if (c.BoardZone.IsFull || armor <= 0 && !Balance3702.Enabled) return;
                    // In 37.0.2 the 0/0 token enters play and dies, granting a corpse.
                    // Retail changes the token definition, including its mana cost.
                    // An entity buff would incorrectly reset on silence or returning to hand.
                    var definition = Cards.FromId("BE_561t").WithBaseStats(armor, armor, armor);
                    var golem = (Minion)Entity.FromCard(c, definition);
                    Generic.SummonBlock(g, golem, -1, s);
                    if (armor == 0 && golem.Zone == c.BoardZone)
                        golem.Destroy();
                })
            } };
        }
    }
}
