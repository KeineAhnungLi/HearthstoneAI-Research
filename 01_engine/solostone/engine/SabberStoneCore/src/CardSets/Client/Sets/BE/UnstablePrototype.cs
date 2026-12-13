using SabberStoneCore.Conditions;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class UnstablePrototype
    {
        internal const int DbfId = 131236;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            if (Balance3702.Enabled)
                card.Text = "<b>Reborn</b>. <b>Deathrattle:</b> The minions in your hand gain 1 Attack.";
            // Game.ResolveReborns creates the fresh one-Health entity after deathrattle resolution.
            card.Power = new Power { DeathrattleTask = ComplexTask.Create(
                new IncludeTask(EntityType.HAND),
                new FilterStackTask(SelfCondition.IsMinion),
                new AddEnchantmentTask("BE_207e", EntityType.STACK)) };
        }

        internal static void ConfigureBuff(Card card)
        {
            card.Implemented = true;
            card.Power = new Power { Enchant = Balance3702.Enabled
                ? new Enchant(Effects.Attack_N(1)) : new Enchant(Effects.AttackHealth_N(1)) };
        }
    }
}
