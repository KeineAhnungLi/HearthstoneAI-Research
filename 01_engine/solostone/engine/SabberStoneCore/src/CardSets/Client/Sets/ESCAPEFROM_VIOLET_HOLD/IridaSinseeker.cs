using System;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class IridaSinseeker
    {
        internal const int DbfId = 126211;
        internal static void Configure(Card card)
        {
            card.Implemented = true; card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                var deck = c.DeckZone.Reverse().ToArray(); if (deck.Length <= 1) return;
                var survivor = deck[g.Random.Next(deck.Length)]; g.OnRandomHappened(true);
                var ledger = Enchantment.GetInstance(c, (IPlayable)s, c, Cards.FromId("JAIL_719e2"));
                ledger.Power.Trigger.Activate(ledger);
                foreach (var card in deck.Where(card => card.Id != survivor.Id))
                {
                    c.DeckZone.Remove(card);
                    PayloadRules.Retain(ledger,1,card);
                    c.SetasideZone.Add(card);
                }
            }) };
        }
        internal static void ConfigureVoid(Card card)
        {
            card.Implemented = true;
            card.Power = new Power { Trigger = new Trigger(TriggerType.TURN_START) {
                SingleTask = new CustomTask((g, c, s, t, stack) => {
                    // Imported replay queues carry explicit observed return order.
                    // Unannotated live payloads keep their existing entity order.
                    var entries=PayloadRules.Entries(s, 1);
                    foreach (var entry in entries.OrderBy(e=>e[PayloadRules.Value]>0 ? e[PayloadRules.Value] : int.MaxValue)
                                                .ThenBy(e=>e.Id).Take(2))
                    {
                        entry[PayloadRules.Owner]=0;entry[PayloadRules.Key]=0;entry[PayloadRules.Stored]=0;entry[PayloadRules.Value]=0;
                        Generic.AddHandPhase(c,c.SetasideZone.Remove(entry));
                    }
                    if (PayloadRules.Entries(s, 1).Length == 0) ((Enchantment)s).Remove();
                })
            } };
        }
    }
}
