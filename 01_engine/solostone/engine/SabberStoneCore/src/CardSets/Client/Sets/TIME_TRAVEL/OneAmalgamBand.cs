using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class OneAmalgamBand
    {
        internal const GameTag ObservedBonusCount = (GameTag)31276;

        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g,c,s,t,stack) => {
                if (s is Minion minion) BonusEffects.GiveRandom(minion,minion,Count(minion));
            }) };
            card.HistoryDisplay(GameTag.TAG_SCRIPT_DATA_NUM_1,Count);
        }

        private static int Count(IPlayable source)
        {
            if (source[ObservedBonusCount] > 0) return source[ObservedBonusCount];
            var plays = source.Game.HistoryFacts.Query.Plays()
                .Where(play=>play.ControllerId==source.Controller.Id && play.CardType==CardType.MINION);
            return MenagerieMug.DistinctTypeAssignments(plays.Select(play=>play.Races));
        }
    }
}
