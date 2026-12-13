using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Soletos
    {
        [StandardCard("TLC_817t3", 118551)]
        internal static void Life(Card card) => Configure(card, true, false);
        [StandardCard("TLC_817t4", 118552)]
        internal static void Death(Card card) => Configure(card, false, true);
        [StandardCard("TLC_817t5", 119879)]
        internal static void Cycle(Card card) => Configure(card, true, true);
        private static void Configure(Card card, bool life, bool death)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power {
                PowerTask = life ? new CustomTask((g, c, s, t, stack) => {
                    if (s is IPlayable original && !c.BoardZone.IsFull)
                    {
                        int slot = original.Zone == c.BoardZone ? original.ZonePosition + 1 : c.BoardZone.SlotCount;
                        Generic.Copy(c, original, original, Zone.PLAY, zonePosition: slot);
                    }
                }) : null,
                DeathrattleTask = death ? new CustomTask((g,c,s,t,stack) => {
                    var enemies = c.Opponent.BoardZone.GetAll(m=>!m.IsDead).Cast<IPlayable>()
                        .Prepend(c.Opponent.Hero).Where(e=>e is ICharacter character && !character.IsDead).ToArray();
                    if (enemies.Length==0) return;
                    var targets = new TaskStack { Playables = enemies };
                    new RandomTask(1,EntityType.STACK).Process(g,c,s,t,targets);
                    new DamageTask(5,EntityType.STACK).Process(g,c,s,t,targets);
                }) : null
            };
        }
    }
}
