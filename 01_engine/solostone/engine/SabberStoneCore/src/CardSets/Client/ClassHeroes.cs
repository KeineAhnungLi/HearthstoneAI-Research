using System;
using System.Collections.Generic;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client
{
    // Demon Hunter (HERO_10) and Death Knight (HERO_11) heroes and basic powers. The hero cards are
    // kept out of the legacy random pools so existing random effects, and recorded games that used them,
    // draw exactly the same cards as before.
    internal static class ClassHeroes
    {
        private static void ArmorUp(Card card)
        {
            card.Power = new Power { PowerTask = new ArmorTask(2) };
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
        }

        internal static void Apply(Action<int, string, Action<Card>> register)
        {
            register(61924, "CS2_102_H4", ArmorUp);
            register(2830, "CS2_102_H1", ArmorUp);
            register(46115, "CS2_101_H2", card => {
                card.SetPlayRequirements(new Dictionary<PlayReq,int> {{PlayReq.REQ_NUM_MINION_SLOTS,1}});
                card.Power = new Power { PowerTask = new SummonTask("CS2_101t") };
                card.Implemented = true;
                card.ExcludeFromLegacyRandomPools = true;
            });
            register(39791, "CS2_034_H2", card => {
                card.SetPlayRequirements(new Dictionary<PlayReq,int> {{PlayReq.REQ_TARGET_TO_PLAY,0}});
                card.Power = new Power { PowerTask = new DamageTask(1, EntityType.TARGET) };
                card.Implemented = true;
                card.ExcludeFromLegacyRandomPools = true;
            });
            register(78065, "HERO_11", card => {
                card.Implemented = true;
                card.ExcludeFromLegacyRandomPools = true;
            });
            register(78162, "HERO_11bp", card => {
                card.SetPlayRequirements(new Dictionary<PlayReq, int> { { PlayReq.REQ_NUM_MINION_SLOTS, 1 } });
                // Default summon appends using BoardZone's mixed minion/location slot count.
                card.Power = new Power { PowerTask = new SummonTask("HERO_11bpt") };
                card.Implemented = true;
                card.ExcludeFromLegacyRandomPools = true;
            });
            register(56550, "HERO_10", card => {
                card.Implemented = true;
                // Explicit hero selection must not expand legacy basic-power Discover.
                card.ExcludeFromLegacyRandomPools = true;
            });
            register(60224, "HERO_10bp", card => {
                card.Power = new Power { PowerTask = new AddEnchantmentTask("HERO_10bpe", EntityType.HERO) };
                card.Implemented = true;
            });
            register(56723, "HERO_10bpe", card => {
                card.Power = new Power { Enchant = new Enchant(Effects.Attack_N(1)) { IsOneTurnEffect = true } };
                card.Implemented = true;
            });
        }
    }
}
