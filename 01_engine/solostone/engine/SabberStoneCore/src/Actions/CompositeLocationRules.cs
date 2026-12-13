using System;
using System.Linq;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.Actions
{
    /// <summary>Immutable ordered location recipes; the existing effect frame owns all suspended state.</summary>
    public static class CompositeLocationRules
    {
        internal const GameTag ObservedEliseBattlecry = (GameTag)31271;
        public static OfflinePoolFilter Spells => OfflinePoolFilter.Discover(CardType.SPELL);
        public static bool Eligible(Controller c) => c[Game.ObservedDeckTenCosts]!=0
            || c.DeckCards.Select(card => card.Cost).Distinct().Count() >= 10;
        public static string[] Components(int tier) => Enumerable.Range(1, tier == 1 ? 6 : 7)
            .Select(n => "TLC_100t" + tier + n).ToArray();
        private static Card Part(IEntity source, GameTag tag) => source.Card[tag] == 0 ? null : Cards.FromAssetId(source.Card[tag]);
        private static int Kind(Card part) => part == null ? 0 : part.Id[part.Id.Length - 1] - '0';
        private static int Tier(Card body) => body.Id[body.Id.Length - 1] - '0';
        private static bool FriendlyTarget(Controller c, IPlayable target) => target == null || target is Minion m
            && m.Controller == c && m.Zone == c.BoardZone && !m.IsDormant && !m.Untouchable && !m.ToBeDestroyed;

        internal static bool IsBase(Card card) => card.Id is "TLC_100t1" or "TLC_100t2" or "TLC_100t3";

        internal static bool HasSummonComponent(IEntity source) => IsBase(source.Card)
            && (Kind(Part(source, GameTag.MODULAR_ENTITY_PART_1)) is 5 or 7
                || Kind(Part(source, GameTag.MODULAR_ENTITY_PART_2)) is 5 or 7);

        internal static int SpellDiscount(Card card)
        {
            if(!IsBase(card))return 0;
            int tier=Tier(card);
            int spellPart=Cards.FromId("TLC_100t"+tier+"3").AssetId;
            return card[GameTag.MODULAR_ENTITY_PART_1]==spellPart||card[GameTag.MODULAR_ENTITY_PART_2]==spellPart
                ? tier==1?1:tier==2?4:7 : 0;
        }

        internal static Card ComposeObserved(Card body, int firstId, int secondId)
        {
            var parts = Components(Tier(body)).Select(Cards.FromId).ToArray();
            var first = parts.FirstOrDefault(part => part.AssetId == firstId);
            var second = parts.FirstOrDefault(part => part.AssetId == secondId);
            return first != null && second != null && firstId != secondId ? Compose(body, first, second) : null;
        }

        public static Card Compose(Card body, Card first, Card second)
        {
            if (!IsBase(body))
                throw new ArgumentException("Unknown composite location base.");
            var allowed = Components(Tier(body));
            if (first == null || second == null || first.Id == second.Id || !allowed.Contains(first.Id) || !allowed.Contains(second.Id))
                throw new ArgumentException("Composite location requires two distinct matching components.");
            var result = body.Clone();
            result.Tags[GameTag.MODULAR_ENTITY_PART_1] = first.AssetId;
            result.Tags[GameTag.MODULAR_ENTITY_PART_2] = second.AssetId;
            result.Tags[GameTag.DEATHRATTLE] = Kind(first) == 1 || Kind(second) == 1 ? 1 : 0;
            result.Text = first.Text + " " + second.Text;
            var kinds = new[] { Kind(first), Kind(second) };
            result.Power = new Power {
                LocationActivation = new LocationActivation {
                    Task = body.Power.LocationActivation.Task,
                    Target = kinds.Contains(7) ? LocationTargetKind.Minion : LocationTargetKind.None,
                    TargetCondition = body.Power.LocationActivation.TargetCondition,
                    RequiresFreeSlot = kinds.All(kind => kind is 5 or 7)
                },
                DeathrattleTask = body.Power.DeathrattleTask
            };
            return result;
        }

        private static bool GrantsNextSpellPower(Enchantment effect)
            => effect.Card.Id is "TLC_100t12e" or "TLC_100t22e" or "TLC_100t32e";

        public static int PendingSpellPower(Controller controller)
            => controller.AppliedEnchantments?.Where(GrantsNextSpellPower)
                .Sum(e => e.Card.Power.Enchant.Effects.OfType<Effect>()
                    .Where(effect => effect.Tag == GameTag.SPELLPOWER && effect.Operator == EffectOperator.ADD)
                    .Sum(effect => effect.Value)) ?? 0;

        internal static void ApplyNextSpell(Spell spell)
        {
            var c = spell.Controller;
            foreach (var effect in c.AppliedEnchantments?.Where(GrantsNextSpellPower).ToArray() ?? Array.Empty<Enchantment>())
            {
                effect.Remove();
                Generic.AddEnchantmentBlock(spell.Game, effect.Card, effect, spell);
            }
        }

        public static void ConfigureBase(Card card)
        {
            card.Implemented = true; card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power {
                LocationActivation = new LocationActivation {
                    TargetCondition = FriendlyTarget,
                    Task = StateTaskList.Suspendable("navigator/location/" + card.Id + "/v1",
                        new DiscoverThenContinueTask(FirstOffers, DiscoverRealRules.PrepareDiscover),
                        new CustomTask(First),
                        new DiscoverThenContinueTask(SecondOffers, DiscoverRealRules.PrepareDiscover),
                        new CustomTask(Second))
                },
                DeathrattleTask = new CustomTask(Death)
            };
        }
        private static Card[] FirstOffers(Game g, Controller c, IEntity s, TaskStack stack) => Offers(g, c, s, GameTag.MODULAR_ENTITY_PART_1);
        private static Card[] SecondOffers(Game g, Controller c, IEntity s, TaskStack stack) => Offers(g, c, s, GameTag.MODULAR_ENTITY_PART_2);
        private static Card[] Offers(Game g, Controller c, IEntity s, GameTag tag) => Kind(Part(s, tag)) != 3
            ? Array.Empty<Card>() : AssembleRules.Take(g, OfflineCardPools.Candidates(g, c.HeroClass, Spells, 117762, PoolDestination.Other, OfflineCardPools.PrintedClassMask(s.Card)).ToList(), 3);
        private static void First(Game g, Controller c, IEntity s, IPlayable t, TaskStack stack) => Execute(g, c, s, t, stack, Part(s, GameTag.MODULAR_ENTITY_PART_1));
        private static void Second(Game g, Controller c, IEntity s, IPlayable t, TaskStack stack) => Execute(g, c, s, t, stack, Part(s, GameTag.MODULAR_ENTITY_PART_2));
        private static void Execute(Game g, Controller c, IEntity s, IPlayable t, TaskStack stack, Card part)
        {
            int tier = Tier(s.Card), scale = tier == 1 ? 1 : tier == 2 ? 2 : 4;
            switch (Kind(part))
            {
                case 2:
                    Enchantment.GetInstance(c, (IPlayable)s, c, Cards.FromId(part.Id + "e"));
                    break;
                case 3:
                    var chosen = stack.Playables?.LastOrDefault();
                    if (chosen == null) break;
                    CostRules.AddModifier((Playable)chosen, EffectOperator.SUB, SpellDiscount(s.Card));
                    Generic.AddHandPhase(c, c.SetasideZone.Remove(chosen));
                    break;
                case 4:
                    foreach (var character in c.BoardZone.GetAll().Cast<IPlayable>().Append(c.Hero).ToArray())
                        Generic.AddEnchantmentBlock(g, Cards.FromId(part.Id + "e2"), (IPlayable)s, character);
                    break;
                case 5:
                    if(s is not BoardObject location)break;
                    for (int i = 0; i < scale && !c.BoardZone.IsFull; i++) {
                        // On the last charge the location is removed before
                        // summoning. Use its recorded slot as the center.
                        int slot = location.Zone == c.BoardZone
                            ? location.ZonePosition + (i % 2 == 0 ? 1 : 0)
                            : Math.Clamp(location.LastBoardPosition + stack.Number3, 0, c.BoardZone.SlotCount);
                        int occupied = c.BoardZone.Count;
                        new SummonTask(SummonSide.NUMBER, Cards.FromId("TLC_101t")).Process(g, c, s, null, new TaskStack { Number = slot + 1 });
                        if (location.Zone != c.BoardZone && c.BoardZone.Count > occupied) stack.Number3++;
                    }
                    break;
                case 6: c.Hero.Armor += scale * 3; break;
                case 7:
                    if (t == null || !FriendlyTarget(c, t) || c.BoardZone.IsFull) break;
                    int copyPosition = s is BoardObject reflection
                        ? reflection.Zone == c.BoardZone ? reflection.ZonePosition+1
                            : Math.Clamp(reflection.LastBoardPosition + stack.Number3, 0, c.BoardZone.SlotCount)
                        : c.BoardZone.SlotCount;
                    var copy = Generic.Copy(c, s, t, Zone.PLAY, zonePosition: copyPosition, preserveBoardMinionState: true,
                        initialize: result => Generic.AddEnchantmentBlock(result.Game, Cards.FromId(part.Id + "e"), (IPlayable)s, result));
                    if (s.Zone != c.BoardZone && copy?.Zone == c.BoardZone) stack.Number3++;
                    break;
            }
        }
        private static void Death(Game g, Controller c, IEntity s, IPlayable t, TaskStack stack)
        {
            foreach (var part in new[] { Part(s, GameTag.MODULAR_ENTITY_PART_1), Part(s, GameTag.MODULAR_ENTITY_PART_2) })
                if (Kind(part) == 1)
                {
                    var enemies = c.Opponent.BoardZone.GetAll().Cast<ICharacter>().Append(c.Opponent.Hero).ToArray();
                    using var wave = g.History ? g.PowerHistory.DamageWave(enemies.Length) : null;
                    foreach (var enemy in enemies)
                        Generic.DamageCharFunc((IPlayable)s, enemy, Tier(s.Card) * 2 - 1, false);
                }
        }
    }
}
