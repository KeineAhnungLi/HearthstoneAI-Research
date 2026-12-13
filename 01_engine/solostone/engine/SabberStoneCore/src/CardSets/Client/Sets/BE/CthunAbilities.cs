using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Actions;
namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class CthunAbilities
    {
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            if (!Balance3702.Enabled) return;
            switch (card.Id)
            {
                case "BE_013t1": card.Text = "Split 6 damage among random enemies.@Split 24 damage among random enemies."; break;
                case "BE_013t2": card.Text = "Two random other allies gain +2/+2.@Two random other allies gain +8/+8."; break;
                case "BE_013t4": card.Text = "Summon a pair of 2/2 Taunts.@Summon a pair of 8/8 Taunts."; break;
                case "BE_013t5": card.SetPrintedStats(2, Balance3702.CthunFanaticHealth); break;
            }
        }
        internal static void ConfigureDomain(Card card)
        {
            Configure(card);
            card.Power = new Power { Enchant = new Enchant(Effects.Attack_N(2), Effects.Health_N(Balance3702.CthunDomainHealth)) };
        }
    }
}
