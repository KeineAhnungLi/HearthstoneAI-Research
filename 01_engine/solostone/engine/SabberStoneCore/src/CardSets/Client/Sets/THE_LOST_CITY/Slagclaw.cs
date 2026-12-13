using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Slagclaw
    {
        [StandardCard("TLC_482", 120344)]
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g,c,s,t,stack) => {
                new SummonTask("TLC_249",SummonSide.RIGHT).Process(g,c,s,t,stack);
                new SummonTask("TLC_249",SummonSide.LEFT).Process(g,c,s,t,stack);
                if (g.CurrentEventData is { } meta && meta.EventSource == s)
                {
                    // Kindred is a separate on-play clause. Extra Battlecries
                    // add summons before that clause snapshots the Cinders.
                    if (meta.SlagclawKindredRepeats == 0)
                        meta.SlagclawKindredRepeats = KindredRules.BeginMatchedClause((IPlayable)s);
                    return;
                }
                QueueKindred(c, KindredRules.BeginMatchedClause((IPlayable)s));
            }) };
        }

        internal static void FinishPrimary(Game game, Controller controller)
        {
            if (game.CurrentEventData is not { SlagclawKindredRepeats: > 0 } meta)
                return;
            int repeats = meta.SlagclawKindredRepeats;
            meta.SlagclawKindredRepeats = 0;
            game.TaskQueue.StartEvent();
            QueueKindred(controller, repeats);
            game.ProcessTasks();
            game.TaskQueue.EndEvent();
        }

        private static void QueueKindred(Controller c, int repeats)
        {
            if (repeats == 0) return;
            var cinders = c.BoardZone.Where(m => m.Card.Id == "TLC_249" && m.HasDeathrattle && !m.Untouchable)
                .OrderBy(m => m.OrderOfPlay).ToArray();
            for (int i = 0; i < repeats; i++)
                foreach (var cinder in cinders.Where(m => i == 0 || m.Zone == c.BoardZone && !m.IsDead))
                    cinder.ActivateTask(PowerActivation.DEATHRATTLE, fromDeath: false);
        }
    }
}
