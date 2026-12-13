using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class CthunEyeOfTheEmpire
    {
        [StandardCard("BE_013",132339)]
        internal static void Configure(Card card)
        {
            _ = CthunRules.OnBoardRecipe;
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            if (Balance3702.Enabled)
                card.Text = "Old God. Using all four C'Thun abilities enables four times their power on this minion.";
        }
        [StandardCard("BE_013t6",134968)]
        internal static void Glare(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            if (Balance3702.Enabled)
                card.Text = "Deal 5 damage to an enemy minion with Lifesteal.@Deal 20 damage to an enemy minion with Lifesteal.";
        }
        [StandardCard("BE_013t2e2",132341)]
        internal static void Domain(Card card) {
            card.Implemented = true; card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { Enchant = new Enchant(Effects.Attack_N(2 * Balance3702.CthunMultiplier),
                Effects.Health_N(Balance3702.CthunDomainHealth * Balance3702.CthunMultiplier)) };
        }
    }
}
