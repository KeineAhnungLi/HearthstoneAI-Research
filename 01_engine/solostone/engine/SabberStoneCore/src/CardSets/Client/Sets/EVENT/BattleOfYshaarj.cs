using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Conditions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Kettle;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    // 37.2.0, Battle of Y'Shaarj. Only the three cards available from December 1.
    internal static class BattleOfYshaarj
    {
        [StandardCard("BE_EVENT_106", 132663)]
        internal static void ArcaneSeal(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new DecisionSpellTask("event/BE_EVENT_106/v1",
                new ManaCrystalEmptyTask(1),
                new ConditionTask(EntityType.SOURCE, new SelfCondition(source =>
                    source.Controller.DeckZone.Any(p => p.Card.Id == "BE_013"))),
                new FlagTask(false, EffectContext.Task(_ => TaskState.STOP)),
                CthunRules.ExternalAbility("event/BE_EVENT_106/ability")) };
        }

        private static bool HasArmor(IPlayable source) => source.Controller.Hero.Armor >= 3;

        [StandardCard("BE_EVENT_107", 132533)]
        internal static void RemnantOfTheEmpire(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.PoweredUpWhen(HasArmor);
            // Test and pay on each actual Battlecry, never when enumerating play actions.
            card.Power = new Power { PowerTask = new DecisionBattlecryTask("event/BE_EVENT_107/v1",
                new ConditionTask(EntityType.SOURCE, new SelfCondition(HasArmor)),
                new FlagTask(false, EffectContext.Task(_ => TaskState.STOP)),
                new CustomTask((g,c,s,t,stack) => c.Hero.Armor -= 3),
                CthunRules.ExternalAbility("event/BE_EVENT_107/ability")) };
        }

        [StandardCard("BE_EVENT_108", 132536)]
        internal static void WhispersOfTheOldGods(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g,c,s,t,stack) => {
                var held = c.HandZone.Where(p => p.Card[(GameTag)4754] != 0).ToArray();
                var before = held.Select(p => p.Cost).ToArray();
                CthunRules.AddPermanentDiscount(c, (IPlayable)s, "BE_EVENT_108e");
                for (int i=0; i<held.Length; i++)
                    if (g.History && held[i].Cost != before[i])
                        g.PowerHistory.Add(PowerHistoryBuilder.TagChange(held[i].Id, GameTag.COST, held[i].Cost));
                Generic.Draw(c);
                if (g.State == State.RUNNING && !c.Hero.IsDead && !c.Opponent.Hero.IsDead)
                    Generic.Draw(c);
            }) };
        }

        [StandardCard("BE_EVENT_108e", 134972)]
        [StandardCard("BE_771e", 136883)]
        internal static void PermanentModifier(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power();
        }
    }
}
