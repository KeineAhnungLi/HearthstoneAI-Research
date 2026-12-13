using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Model.Effects;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class BashanaRunetotem
    {
        internal const int DbfId = 123493;
        internal static bool BlocksTreantPlay(IPlayable treant) =>
            treant.Card.Id == "MEND_046t" && treant.Zone == treant.Controller.HandZone
            && PayloadRules.Entries(treant, 1).FirstOrDefault() is Spell retained
            && retained.Card.MustHaveTargetToPlay && !retained.ChooseOne
            && !retained.ValidPlayTargets.Any(target =>
                target.Id != treant.Id && !target.IsDead && !target.Card.Untouchable
                && !(target is Minion minion && minion.IsDormant)
                && (target.Controller == treant.Controller || !target.CantBeTargetedByOpponents));

        internal static void Configure(Card card)
        {
            card.Implemented = true; card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                int count = System.Math.Min(3, c.HandZone.FreeSpace); if (count == 0) return;
                var pool = OfflineCardPools.Candidates(g, c.BaseClass, CataclysmPools.NatureSpell(), DbfId);
                var tuples = new List<Card[]>();
                foreach (var first in pool)
                foreach (var second in pool)
                foreach (var third in pool)
                    if (first.Cost + second.Cost + third.Cost == 12)
                        tuples.Add(new[] { first, second, third });
                if (tuples.Count == 0) return;
                var chosen = tuples[g.Random.Next(tuples.Count)]; g.OnRandomHappened(true);
                // Only the generated Treants that fit enter the hand. Hand
                // space does not change the 12-cost distribution.
                foreach (var spell in chosen.Take(count))
                {
                    var treant = Entity.FromCard(c, Cards.FromId("MEND_046t"),
                        new EntityData { [GameTag.DISPLAYED_CREATOR] = s.Id });
                    // The client's text builder reads tag 2 as an ENTITY id (GetEntity(id).GetName()) once, when the
                    // Treant enters the hand, so the owner-visible carved entity must exist before the hand phase.
                    var carved = PayloadRules.StoreCard(treant, 1, spell,
                        PayloadPolicy.Copy | PayloadPolicy.Silence | PayloadPolicy.ShowOwner);
                    treant[GameTag.TAG_SCRIPT_DATA_NUM_1] = carved.Id;
                    Generic.AddHandPhase(c, treant);
                }
            }) };
        }
        internal static void ConfigureTreant(Card card)
        {
            card.Implemented = true; card.HistoryDisplay(GameTag.TAG_SCRIPT_DATA_NUM_1, PayloadRules.FirstReference);
            card.Power = new Power { PowerTask = new DecisionBattlecryTask("client/MEND_046t/v1",
                new SelectEntityThenContinueTask(new SelectorSpec(SelectorSource.RetainedSpellBoard,
                    SelectorSide.Both, includeHeroes: true)),
                new CustomTask((g, c, s, t, stack) => {
                    if (PayloadRules.Entries(s, 1).FirstOrDefault() is not Spell carved) return;
                    int selected = g.Resolution.CurrentEffect?.LastSelectionEntityId ?? 0;
                    IPlayable target = g.IdEntityDic.TryGetValue(selected, out var chosen) ? chosen as IPlayable : null;
                    if (carved.NeedsTargetList && !carved.ChooseOne && target == null) return;
                    var spell = Entity.FromCard(c, carved.Card, new EntityData { [GameTag.DISPLAYED_CREATOR] = s.Id });
                    var cast = new TaskStack(); cast.AddPlayable(spell);
                    var play = target != null
                        ? new PlayTask(PlayType.SPELL, EntityType.TARGET, journalChoices: true)
                        : new PlayTask(PlayType.SPELL, true, journalChoices: true);
                    play.Process(g, c, s, target, cast);
                })) };
        }
    }
}
