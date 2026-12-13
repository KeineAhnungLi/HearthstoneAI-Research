using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using SabberStoneCore.Model;

namespace SabberStoneCore.CardSets.Client
{
    /// <summary>Typed card modules keyed by dbfId, applied after legacy definitions are loaded.</summary>
    public static class EffectModules
    {
        private static readonly Dictionary<int, string> Modules = new Dictionary<int, string>();
        private static readonly IReadOnlyDictionary<int, string> Registry = new ReadOnlyDictionary<int, string>(Modules);
        public static IReadOnlyDictionary<int, string> ByDbfId { get { _ = Cards.Count; return Registry; } }

        internal static void Apply(Dictionary<string, Card> cards)
        {
            void Register(int dbfId, string id, Action<Card> configure = null)
            {
                var card = cards[id];
                if (card.AssetId != dbfId) throw new InvalidOperationException("Effect module identity mismatch: " + id);
                configure?.Invoke(card);
                if (card.Dormant != null) Actions.DormantRules.Validate(card, cards);
                Modules.Add(dbfId, id);
            }
            if (Actions.Balance3702.Enabled) {
                cards.Add(Sets.AmberWarden.TrainingToken, Loader.ClientOverlay.CreateCard(new Loader.ClientOverlay.Definition {
                    CardId = Sets.AmberWarden.TrainingToken, DbfId = Sets.AmberWarden.TrainingTokenDbfId,
                    Name = "Amber Construct", Text = "",
                    Tags = new Dictionary<string, int> {
                        ["199"] = (int)Enums.CardClass.NEUTRAL, ["202"] = (int)Enums.CardType.MINION,
                        ["321"] = 0, ["48"] = 1, ["47"] = 1, ["45"] = 2,
                    }
                }));
                Register(Sets.AmberWarden.TrainingTokenDbfId, Sets.AmberWarden.TrainingToken, card => {
                    card.Implemented = true;
                    card.ExcludeFromLegacyRandomPools = true;
                });
            }
            cards.TryAdd("TIME_716e", Loader.ClientOverlay.CreateCard(new Loader.ClientOverlay.Definition {
                CardId = "TIME_716e", DbfId = 120830, Name = "Slow Motion",
                Text = "Costs (1) more.",
                Tags = new Dictionary<string, int> {
                    ["199"] = (int)Enums.CardClass.WARRIOR, ["202"] = (int)Enums.CardType.ENCHANTMENT,
                    ["183"] = 1957
                }
            }));
            Register(55425, "DRG_075", Sets.VictorNefarius.ConfigureCobaltSpellkin);
            Register(BuildABeast.DbfId, "ICC_828p", BuildABeast.Configure);

            ClassHeroes.Apply(Register);
            Sets.GennCursedKing.RegisterHeroPowers(cards);
            // Native generic discount actors carry their effect through the
            // durable cost overlay; the marker itself adds no second discount.
            // This noncollectible actor is present in the replay card directory but absent from the pinned overlay.
            if (!cards.ContainsKey("CATA_570e"))
                cards.Add("CATA_570e", Loader.ClientOverlay.CreateCard(new Loader.ClientOverlay.Definition {
                    CardId = "CATA_570e", DbfId = 125515, Name = "Morchok", Text = "",
                    Tags = new Dictionary<string, int> {
                        ["202"] = (int)Enums.CardType.ENCHANTMENT,
                        ["183"] = (int)cards["CATA_570"].Set,
                        ["321"] = 0
                    }
                }));
            Register(125515, "CATA_570e", Sets.Morchok.ConfigureDiscount);
            if (Actions.Balance3702.Enabled)
            {
                if (!cards.ContainsKey("ETC_409"))
                    cards.Add("ETC_409", Loader.ClientOverlay.CreateCard(new Loader.ClientOverlay.Definition {
                        CardId = "ETC_409", DbfId = 90543, Name = "The One-Amalgam Band",
                        Text = "<b>Battlecry:</b> Gain a random <b>Bonus Effect</b> for each minion of a different type you've played this game.",
                        Tags = new Dictionary<string, int> {
                            ["183"] = 1809, ["199"] = 12, ["200"] = 26, ["202"] = 4, ["203"] = 5,
                            ["218"] = 1, ["321"] = 1, ["48"] = 7, ["47"] = 6, ["45"] = 6,
                        }
                    }));
                Register(90543,"ETC_409",Sets.OneAmalgamBand.Configure);
            }
            // The historical Nature offer was selected in a 37.0.2 replay.
            // Keep its printed definition available for restoration, outside Standard deck registration.
            if (Actions.Balance3702.Enabled && !cards.ContainsKey("SCH_427"))
            {
                cards.Add("SCH_427", Loader.ClientOverlay.CreateCard(new Loader.ClientOverlay.Definition {
                    CardId = "SCH_427", DbfId = 60016, Name = "Lightning Bloom",
                    Text = "Refresh 2 Mana Crystals.\n<b>Overload:</b> (2)",
                    Tags = new Dictionary<string, int> {
                        ["183"] = 1443, ["199"] = 2, ["202"] = 5, ["203"] = 1,
                        ["215"] = 2, ["321"] = 1, ["476"] = 130, ["1635"] = 4,
                    }
                }));
                Register(60016, "SCH_427", card => {
                    card.Implemented = true;
                    card.ExcludeFromLegacyRandomPools = true;
                    card.Power = new Enchants.Power { PowerTask = EffectSystem.EffectContext.Task(ctx => ctx.RefreshMana(2)) };
                });
            }
            if (Actions.Balance3702.Enabled) {
                if (!cards.ContainsKey("NX2_023"))
                    cards.Add("NX2_023", Loader.ClientOverlay.CreateCard(new Loader.ClientOverlay.Definition {
                        CardId = "NX2_023", DbfId = 86661, Name = "The Purator",
                        Text = "<b>Taunt</b>. <b>Battlecry:</b> If your deck has no Neutral cards, draw a minion of each minion type.",
                        Tags = new Dictionary<string, int> {
                            ["183"] = 1776, ["199"] = 5, ["200"] = 17, ["202"] = 4, ["203"] = 5,
                            ["190"] = 1, ["218"] = 1, ["321"] = 1, ["48"] = 5, ["47"] = 4, ["45"] = 6,
                        }
                    }));
                Register(86661, "NX2_023", card => {
                    card.Implemented = true;
                    card.ExcludeFromLegacyRandomPools = true;
                    card.PoweredUpWhen(Sets.VigilantSentry.NoNeutralCards);
                    card.Power = new Enchants.Power { PowerTask = new Tasks.SimpleTasks.CustomTask((g,c,s,t,stack) => {
                        if (s is not Model.Entities.IPlayable source || !Sets.VigilantSentry.NoNeutralCards(source)) return;
                        var ctx = new EffectSystem.EffectContext(g, c.Id, source.Id, stack: stack);
                        foreach (var race in Sets.MenagerieMug.Types)
                            ctx.DrawWhere(p => p.Card.Type == Enums.CardType.MINION && p.Card.IsRace(race));
                    }) };
                });
            }
            if (Actions.Balance3702.Enabled)
            {
                // Mimiron's historical Discover can produce the Scholomance printing.
                // Register that identity outside the Standard collectible registry.
                if (!cards.ContainsKey("SCH_713"))
                    cards.Add("SCH_713", Loader.ClientOverlay.CreateCard(new Loader.ClientOverlay.Definition {
                        CardId = "SCH_713", DbfId = 60043, Name = "Cult Neophyte",
                        Text = "<b>Battlecry:</b> Your opponent's spells cost (1) more next turn.",
                        Tags = new Dictionary<string, int> {
                            ["183"] = 1443, ["199"] = 12, ["202"] = 4, ["203"] = 3,
                            ["218"] = 1, ["321"] = 1, ["48"] = 2, ["47"] = 3, ["45"] = 2,
                        }
                    }));
                Register(60043, "SCH_713", Sets.CultNeophyte.Configure);
            }
            Register(53189,"GBL_001e",c=>c.Power=new Enchants.Power());
            Register(53198,"GBL_009e",c=>c.Power=new Enchants.Power());
            Register(53190,"GBL_002e",c=>c.Power=new Enchants.Power());
            Register(53194,"GBL_005e",c=>c.Power=new Enchants.Power());
            Register(53195,"GBL_006e",c=>c.Power=new Enchants.Power());
            Register(53191,"GBL_003e",c=>c.Power=new Enchants.Power());
            Register(129389,"GBL_016e",c=>c.Power=new Enchants.Power());
            Register(56113,"Yod_026e",c=>c.Power=new Enchants.Power {
                Enchant = new Enchants.Enchant(Enchants.Effects.Attack_N(0)) { UseScriptTag = true }
            });

            if (cards.TryGetValue("TID_002e", out var empoweredStats)) {
                empoweredStats.Implemented = true;
                empoweredStats.Power = new Enchants.Power { Enchant = new Enchants.Enchant(Enchants.Effects.AttackHealth_N(1)) };
            }
            Sets.LocationCards.Apply(Register);
            // Per-set registries also define the collectible stress corpus.
            void RegisterStandard(int dbfId, string id, Action<Card> configure)
            {
                Register(dbfId, id, configure);
                StandardSets.Record(cards[id]);
            }
            Sets.BECards.Apply(RegisterStandard);
            Sets.CataclysmCards.Apply(RegisterStandard);
            Sets.EmeraldDreamCards.Apply(RegisterStandard);
            Sets.EscapeFromVioletHoldCards.Apply(RegisterStandard);
            Sets.TheLostCityCards.Apply(RegisterStandard);
            Sets.TimeTravelCards.Apply(RegisterStandard);
            // Current CORE cards whose legacy originals are unscripted register like Standard set cards.
            Sets.CoreNeutralACards.Apply(RegisterStandard);
            Sets.CoreNeutralBCards.Apply(RegisterStandard);
            Sets.CorePriestPaladinCards.Apply(RegisterStandard);
            Sets.CoreMageWarriorShamanCards.Apply(RegisterStandard);
            Sets.CoreDemonHunterCards.Apply(RegisterStandard);
            Sets.CoreHunterRogueCards.Apply(RegisterStandard);
            Sets.CoreDruidWarlockCards.Apply(RegisterStandard);
            Sets.CoreDeathKnightCards.Apply(RegisterStandard);

            StandardCardAttribute.Apply(RegisterStandard);

            // Components retain their data and legacy dynamic-card composition, not empty replacement powers.
            foreach (var component in BuildABeast.Components) Register(component.Key, component.Value);
        }
    }
}
