using System;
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
    internal static class AyaLotusKingpin
    {
        internal static readonly string[] Ingredients = { "CFM_621t2", "CFM_621t3", "CFM_621t4", "CFM_621t5",
            "CFM_621t6", "CFM_621t8", "CFM_621t9", "CFM_621t10", "CFM_621t37" };
        internal static OfflinePoolFilter Demons => OfflinePoolFilter.Random(type: CardType.MINION, race: Race.DEMON);
        [OfflinePool("JAIL_504", 125989)]
        internal static PoolRequirement[] Pools() => new[] { new PoolRequirement("kabal-potion-demon", Demons, new[] { "ROGUE" }) };

        [StandardCard("JAIL_504", 125989)]
        internal static void Configure(Card card)
        {
            Mark(card);
            card.Entourage = new[] { "JAIL_504t", "JAIL_504t2", "JAIL_504t3", "JAIL_504t3p" };
            card.Power = new Power { PowerTask = new DecisionBattlecryTask("client/JAIL_504/v1",
                new DiscoverThenContinueTask("JAIL_504t", "JAIL_504t2", "JAIL_504t3"),
                new CustomTask((g,c,s,t,stack) => {
                    var chosen = stack.Playables.Last().Card;
                    c[PayloadRules.CoinReplacement] = chosen.AssetId;
                    foreach (var held in c.HandZone.ToArray()) PayloadRules.ReplaceCoin(held);
                    for (int i = 0; i < 3; i++) Generic.DrawCard(c, chosen);
                })) };
        }

        internal static Controller FirstPlayer(Game game, Controller ordinary)
        {
            bool first = game.Player1.DeckCards.Any(c => c.Id == "JAIL_504");
            bool second = game.Player2.DeckCards.Any(c => c.Id == "JAIL_504");
            return first == second ? ordinary : first ? game.Player2 : game.Player1;
        }
        [StandardCard("JAIL_504t", 127152)]
        internal static void Jade(Card card)
        {
            Mark(card); card.Power = new Power { PowerTask = ComplexTask.Create(new TempManaTask(1), ComplexTask.SummonJadeGolem(SummonSide.DEFAULT)) };
        }
        [StandardCard("JAIL_504t2", 127153)]
        internal static void Grimy(Card card)
        {
            Mark(card); card.Power = new Power { PowerTask = ComplexTask.Create(new TempManaTask(1),
                new CustomTask((g,c,s,t,stack) => {
                    var enemies = c.Opponent.BoardZone.Where(m => !m.Untouchable && !m.IsDead).ToArray();
                    if (enemies.Length != 0) new DamageTask(2, EntityType.TARGET, true).Process(g,c,s,enemies[g.Random.Next(enemies.Length)]);
                })) };
        }
        [StandardCard("JAIL_504t3", 127154)]
        internal static void Kabal(Card card)
        {
            Mark(card); card.Entourage = new[] { "JAIL_504t3p" };
            card.Power = new Power { PowerTask = ComplexTask.Create(new TempManaTask(1), new CustomTask((g,c,s,t,stack) => {
                GeneratePotion(c,(IPlayable)s);
            })) };
        }
        internal static void GeneratePotion(Controller owner, IPlayable source)
        {
            var game=owner.Game;
            var candidates=Ingredients.Select(Cards.FromId).ToList();
            Card PickIngredient() {
                int? recorded=game.AnalysisPoolPick?.Invoke(source,131327,candidates);
                int sampled=game.Random.Next(candidates.Count);
                var part=candidates[recorded??sampled];
                candidates.Remove(part);
                return part;
            }
            Generic.DrawCard(owner,GeneratedDefinitionRules.Potion(PickIngredient(),PickIngredient()));
        }
        [StandardCard("JAIL_504t3p", 131327)]
        internal static void Potion(Card card) { Mark(card); card.Entourage = Ingredients; }

        [StandardCard("CFM_621t2", 41590)]
        [StandardCard("CFM_621t3", 41589)]
        [StandardCard("CFM_621t4", 41588)]
        [StandardCard("CFM_621t5", 41587)]
        [StandardCard("CFM_621t6", 41586)]
        [StandardCard("CFM_621t8", 41584)]
        [StandardCard("CFM_621t9", 41583)]
        [StandardCard("CFM_621t10", 41582)]
        [StandardCard("CFM_621t37", 42068)]
        internal static void Ingredient(Card card)
        {
            Mark(card);
            switch (card.Id)
            {
                case "CFM_621t10":
                    card.Power = new Power { PowerTask = new CustomTask((g,c,s,t,stack) => {
                        // A failed Netherbloom summon completes without suppressing the second ingredient.
                        if (!c.BoardZone.IsFull)
                            new SummonTask("CFM_621_m4").Process(g,c,s,t,stack);
                    }) }; break;
                case "CFM_621t6":
                    card.Power = new Power { PowerTask = new CustomTask((g,c,s,t,stack) => {
                        foreach (var minion in c.BoardZone.GetAll())
                        {
                            Generic.AddEnchantmentBlock(g, Cards.FromId("CFM_621e"), (IPlayable)s, minion);
                            // Felbloom and Goldthorn share a death boundary. Only clear a
                            // lethal mark from damage dealt by this same potion.
                            if (s.Card.Id=="JAIL_504t3p" && minion.Health>0 && minion.ToBeDestroyed
                                && minion.HistoryDeathSourceId==s.Id && minion.HistoryDeathDamageSequence>0
                                && minion.PendingHistoryDeathCause==HistoryDeathCause.SpellOrEffect)
                            {
                                minion.ToBeDestroyed=false;
                                g.DeadMinions.Remove(minion);
                                minion.ClearHistoryDeathCause();
                            }
                        }
                    }) }; break;
                case "CFM_621t9":
                    card.Power = new Power { PowerTask = new CustomTask((g,c,s,t,stack) => {
                        var candidates = OfflineCardPools.RandomCandidates(g, Demons, c.HeroClass, 125989, PoolDestination.Hand);
                        if (candidates.Count == 0) return;
                        int? recorded = g.AnalysisPoolPick?.Invoke(s, 41583, candidates);
                        int sampled = g.Random.Next(candidates.Count);
                        Generic.DrawCard(c, candidates[recorded ?? sampled]);
                    }) }; break;
                case "CFM_621t5":
                    card.Power = new Power { PowerTask = new CustomTask((g,c,s,t,stack) => {
                        var enemies = c.Opponent.BoardZone.Where(m => !m.Untouchable && !m.IsDead).ToArray();
                        if (enemies.Length == 0) return;
                        int sampled = g.Random.Next(enemies.Length);
                        var recorded = g.AnalysisTargets?.Invoke(s, enemies, 1);
                        g.Facts.Freeze(enemies[recorded?[0] ?? sampled],s);
                    }) }; break;
                case "CFM_621t37":
                    card.Power=new Power { PowerTask=new CustomTask((g,c,s,t,stack)=>{
                        if(c.BoardZone.IsFull)return;
                        var deaths=g.HistoryFacts.Query.Deaths()
                            .Where(fact=>fact.ControllerId==c.Id)
                            .Select(fact=>fact.Definition.Materialize()).Where(definition=>definition.Type==CardType.MINION)
                            .ToArray();
                        if(deaths.Length==0)return;
                        int? recorded=g.AnalysisPoolPick?.Invoke(s,42068,deaths);
                        int sampled=g.Random.Next(deaths.Length);
                        var minion=(Minion)Entity.FromCard(c,deaths[recorded??sampled]);
                        Generic.SummonBlock(g,minion,-1,s);
                    })}; break;
            }
        }
        [StandardCard("CFM_621_m4", 42071)]
        [StandardCard("CFM_621e", 42058)]
        internal static void Dependency(Card card) => Mark(card);
        private static void Mark(Card card) { card.Implemented = true; card.ExcludeFromLegacyRandomPools = true; }
    }
}
