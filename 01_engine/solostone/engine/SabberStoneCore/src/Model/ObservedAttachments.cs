using System;
using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;

namespace SabberStoneCore.Model
{
    public partial class Game
    {
        private static Card ObservedHolmesSelection(Game game, ObservedEntity watch, IPlayable inspector,
            Dictionary<int, ObservedEntity> rows, IReadOnlyList<ObservedChoice> choices)
        {
            if (inspector?.Card.Id != "JAIL_851" || watch.Tag(GameTag.CREATOR) != inspector.Id
                || watch.Tag((GameTag)1284) != inspector.Card.AssetId
                || watch.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1) != inspector.Id
                || watch.Tag(GameTag.ATTACHED) != inspector.Controller.Id
                || watch.Tag(GameTag.CONTROLLER) != inspector.Controller.PlayerId) return null;
            var owner = inspector.Controller;
            int grant = watch.Tag((GameTag)31273), proxyId = watch.Tag((GameTag)4827);
            if (grant <= 0 || !(grant == game.Turn && game.CurrentPlayer == owner
                || grant + 1 == game.Turn && game.CurrentPlayer == owner.Opponent)
                || !rows.TryGetValue(proxyId, out var proxy) || proxy.Hidden || proxy.Tag(GameTag.CREATOR) != inspector.Id
                || proxy.Tag(GameTag.CONTROLLER) != owner.PlayerId || proxy.Tag((GameTag)1284) != inspector.Card.AssetId
                || proxy.Tag(GameTag.LINKED_ENTITY) <= 0) return null;
            if (choices?.Any(c => c.Source == inspector.Id && c.Player == owner.PlayerId
                && c.Selected.Length == 1 && c.Selected[0] == proxyId && c.Offered.Contains(proxyId)) != true) return null;
            return Cards.All.FirstOrDefault(c => c.Id == proxy.CardId);
        }

        private static bool RestoreObservedHolmesWatch(Game game, ObservedEntity row, IEntity target,
            IPlayable source, Card card, Dictionary<int, ObservedEntity> rows, IReadOnlyList<ObservedChoice> choices,
            ObservedRestoreResult report)
        {
            if (row.CardId == "JAIL_851e1") {
                if (target != source || row.Tag(GameTag.CREATOR) != source?.Id
                    || row.Tag((GameTag)1284) != source.Card.AssetId || row.Tag(GameTag.CONTROLLER) != source.Controller.PlayerId
                    || !rows.Values.Any(w => w.CardId == "JAIL_851e" && w.Tag(GameTag.ZONE) == 1
                        && ObservedHolmesSelection(game, w, source, rows, choices) != null)) return false;
                report.Restored.Add($"{row.Id}:inspector_visual_marker");
                return true;
            }
            if (target is not Controller owner || card?.Power?.Trigger == null) return false;
            var chosen = ObservedHolmesSelection(game, row, source, rows, choices);
            if (chosen == null) return false;
            var watch = Enchantment.GetInstance(owner, source, owner, card);
            watch[DiscoverRealRules.WatchedDefinition] = chosen.AssetId;
            watch[DiscoverRealRules.WatchedController] = owner.Opponent.Id;
            watch[DiscoverRealRules.WatchedTurn] = game.HistoryFacts.Query.TurnsTaken(owner.Opponent.Id)
                + (game.CurrentPlayer == owner ? 1 : 0);
            card.Power.Trigger.Activate(watch);
            report.EntityMap[row.Id] = watch.Id;
            report.Restored.Add($"{row.Id}:inspector_selected_definition_watch");
            return true;
        }

        private static bool RestoreObservedDeckMap(Game g,ObservedEntity row,IEntity target,IPlayable source,Card card,
            Dictionary<int,ObservedEntity> rows,Dictionary<int,IEntity> entities,IReadOnlyList<ObservedChoice> choices,
            ObservedRestoreResult report,bool verificationFixture)
        {
            int watchedId=row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1);
            if(target is not Entities.Controller owner||card==null||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)==0
                || !entities.TryGetValue(watchedId,out var held)||held is not IPlayable watched||watched.Zone!=owner.HandZone
                ||source?.Card.Id!="TLC_515"||source.Controller!=owner)return false;
            int creator=row.Tag(GameTag.CREATOR);
            int Physical(int id) => rows.TryGetValue(id,out var proxy)?proxy.Tag(GameTag.LINKED_ENTITY,id):id;
            var choice=choices?.LastOrDefault(c=>c.Source==creator&&c.Player==owner.PlayerId
                &&c.Selected.Length==1&&Physical(c.Selected[0])==watchedId);
            if (choice == null && verificationFixture && row.VerificationMapSelectedProxy > 0)
            {
                if (row.Tag((GameTag)1284) != 117697 || row.Tag(GameTag.ZONE) != 1
                    || row.Tag(GameTag.CONTROLLER) != owner.PlayerId || creator != source.Id
                    || !rows.TryGetValue(row.VerificationMapSelectedProxy, out var receipt) || receipt.Hidden
                    || receipt.Tag(GameTag.CREATOR) != creator || receipt.Tag((GameTag)1284) != 117697
                    || receipt.Tag(GameTag.CONTROLLER) != owner.PlayerId
                    || receipt.Tag(GameTag.LINKED_ENTITY) != watchedId || watched.Card.Id != receipt.CardId)
                    return false;
                int handResidence = checked((int)g.HistoryFacts.Query.Residences(watchedId, Enums.Zone.HAND).LastOrDefault().EntrySequence);
                if (handResidence == 0) return false;
                var opaqueWatch = Enchantment.GetInstance(owner, source, owner, card);
                opaqueWatch[DiscoverRealRules.WatchedEntity] = watchedId;
                opaqueWatch[DiscoverRealRules.WatchedDefinition] = watched.Card.AssetId;
                opaqueWatch[DiscoverRealRules.WatchedTurn] = g.Turn;
                opaqueWatch[DiscoverRealRules.Residence] = handResidence;
                opaqueWatch[DiscoverRealRules.ReplayUnknownOptions] = 1;
                report.EntityMap[row.Id] = opaqueWatch.Id;
                report.Restored.Add($"{row.Id}:cultist_map_native_draw_unrecorded_offers");
                return true;
            }
            if(choice==null)return false;
            var rejectedOptions=choice.Offered.Except(choice.Selected).ToArray();
            if(rejectedOptions.Length is <1 or >2)return false;
            var rejected=rejectedOptions.Select(Physical).ToArray();
            bool available=rejected.Distinct().Count()==rejected.Length&&!rejected.Contains(watchedId)&&!rejected.Any(id=>
                !entities.TryGetValue(id,out var original)||original is not IPlayable picked||picked.Zone!=owner.DeckZone
                ||report.ImputedEntities.Contains(id));
            int definition=watched.Card?.AssetId??0;
            if(report.ImputedEntities.Contains(watchedId)||watched is Unknown) {
                if(!verificationFixture||!rows.TryGetValue(choice.Selected[0],out var selectedProxy)
                    ||selectedProxy.Hidden||selectedProxy.Tag(GameTag.CREATOR)!=creator
                    ||selectedProxy.Tag(GameTag.CONTROLLER)!=owner.PlayerId
                    ||selectedProxy.Tag(GameTag.LINKED_ENTITY)!=watchedId)return false;
                definition=Cards.All.FirstOrDefault(c=>c.Id==selectedProxy.CardId)?.AssetId??0;
                if(definition==0)return false;
            }
            if(!available&&(!verificationFixture||!rejectedOptions.All(id=>rows.TryGetValue(id,out var proxy)
                &&proxy.Tag(GameTag.ZONE)==6&&proxy.Tag(GameTag.CONTROLLER)==owner.PlayerId)))return false;
            int Residence(IPlayable p,Enums.Zone zone) =>
                checked((int)g.HistoryFacts.Query.Residences(p.Id,zone).LastOrDefault().EntrySequence);
            if(Residence(watched,Enums.Zone.HAND)==0
                ||available&&rejected.Any(id=>Residence((IPlayable)entities[id],Enums.Zone.DECK)==0))return false;
            var watch=Enchantment.GetInstance(owner,source,owner,card);
            watch[DiscoverRealRules.WatchedEntity]=watched.Id;
            watch[DiscoverRealRules.WatchedDefinition]=definition;
            watch[DiscoverRealRules.WatchedTurn]=g.Turn;
            watch[DiscoverRealRules.Residence]=Residence(watched,Enums.Zone.HAND);
            if(!available)watch[DiscoverRealRules.ReplayUnknownOptions]=1;
            for(int i=0;available&&i<rejected.Length;i++) {
                var original=(IPlayable)entities[rejected[i]];
                var proxy=Entity.FromCard(owner,original.Card);
                proxy[DiscoverRealRules.BoundEntity]=original.Id;
                proxy[DiscoverRealRules.WatchedDefinition]=original.Card.AssetId;
                proxy[DiscoverRealRules.Residence]=Residence(original,Enums.Zone.DECK);
                owner.SetasideZone.Add(proxy);
                watch[i==0?DiscoverRealRules.RetainedFirst:DiscoverRealRules.RetainedSecond]=proxy.Id;
            }
            report.EntityMap[row.Id]=watch.Id;
            report.Restored.Add($"{row.Id}:"+(available?"cultist_map_verified_physical_candidates":"cultist_map_watch_until_hidden_choice"));
            return true;
        }

        private static bool ObservedFuseCreator(ObservedEntity row, IPlayable source,
            Dictionary<int,ObservedEntity> rows)
        {
            if (row.Tag((GameTag)1284) != source.Card.AssetId) return false;
            if (source.Card.Id == "CAP_101") return true;
            return rows.Values.Any(proxy => proxy.CardId == "CAP_101"
                && proxy.Tag(GameTag.CREATOR) == source.Id
                && proxy.Tag((GameTag)1284) == source.Card.AssetId
                && proxy.Tag(GameTag.CONTROLLER) == source.Controller.PlayerId);
        }

        private static bool RestoreObservedAttachment(Game g,ObservedEntity row,IEntity target,IPlayable source,Card card,
            Dictionary<int,ObservedEntity> rows,Dictionary<int,IEntity> entities,ObservedRestoreResult report)
        {
            int n=row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1),n2=row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_2);
            void Done(string reason,Enchantment actor=null) {
                if(actor!=null)report.EntityMap[row.Id]=actor.Id;
                report.Restored.Add($"{row.Id}:{reason}:{row.CardId}");
            }
            Enchantment Actor(Card definition=null) => Enchantment.GetInstance(
                row.Tag(GameTag.CONTROLLER)==2?g.Player2:g.Player1,source,target,definition??card,n,n2);
            switch(row.CardId) {
                case "MEND_800e": {
                    if (target is not Controller owner || source is not Minion officer
                        || officer.Card.Id != "MEND_800" || officer.Controller != owner
                        || row.Tag(GameTag.CREATOR) != officer.Id || row.Tag(GameTag.CREATOR_DBID) != officer.Card.AssetId
                        || row.Tag(GameTag.CONTROLLER) != owner.PlayerId || row.Tag(GameTag.ZONE) != 1
                        || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0 || card?.Power?.Aura == null) return false;
                    var aura = Actor();
                    card.Power.Aura.Activate(aura);
                    Done("brash_battlemaster_recruit_aura", aura);
                    return true;
                }
                case "TLC_477e":
                case "DINO_417e": {
                    bool saddle = row.CardId == "TLC_477e";
                    if (source is not Spell grant || grant.Card.Id != (saddle ? "TLC_477" : "DINO_417")
                        || row.Tag(GameTag.CREATOR) != grant.Id || row.Tag(GameTag.CREATOR_DBID) != grant.Card.AssetId
                        || row.Tag(GameTag.CONTROLLER) != grant.Controller.PlayerId || row.Tag(GameTag.ZONE) != 1
                        || target is not Minion recipient || recipient.Zone != recipient.Controller.BoardZone
                        || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0 || card?.Power?.Enchant == null
                        || (saddle ? card.Power.DeathrattleTask == null : card.Power.Trigger == null)) return false;
                    // Use the card's own listener; the subsequent native totals pass handles the stat component.
                    Generic.AddEnchantmentBlock(g, card, grant, recipient);
                    Done(saddle ? "threshrider_saddle" : "soulrest_turn_end",
                        recipient.AppliedEnchantments.Last(x => x.Card.Id == row.CardId));
                    return true;
                }
                case "END_018e": {
                    if (source is not Minion acolyte || acolyte.Card.Id != "END_018"
                        || acolyte.Zone != acolyte.Controller.BoardZone || row.Tag(GameTag.CREATOR) != acolyte.Id
                        || row.Tag(GameTag.CREATOR_DBID) != acolyte.Card.AssetId || row.Tag(GameTag.ZONE) != 1
                        || row.Tag(GameTag.CONTROLLER) != acolyte.Controller.PlayerId || card?.AssetId != 121163
                        || target is not Playable handCard || handCard.Zone != acolyte.Controller.HandZone
                        || !rows.TryGetValue(handCard.Id, out var held) || held.Hidden
                        || held.Tag(GameTag.COST) != InfinityRules.Value || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0
                        || rows.Values.Any(other => other.Id != row.Id && other.Tag(GameTag.ZONE) == 1
                            && other.Tag(GameTag.ATTACHED) == handCard.Id)) return false;
                    Done("acolyte_infinite_cost_link", InfinityRules.MarkObservedTarget(acolyte, handCard));
                    return true;
                }
                case "JAIL_876e": {
                    // Restore the granted deathrattle itself. The two random minions
                    // must be picked at death, never when reconstructing the board.
                    if (target is not Minion prisoner || prisoner.Zone != prisoner.Controller.BoardZone
                        || source is not Spell dig || dig.Card.Id != "JAIL_876" || dig.Id != row.Tag(GameTag.CREATOR)
                        || dig.Controller != prisoner.Controller || row.Tag(GameTag.ZONE) != 1
                        || row.Tag(GameTag.CONTROLLER) != prisoner.Controller.PlayerId
                        || row.Tag(GameTag.CREATOR_DBID) != dig.Card.AssetId
                        || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0 || card?.Power?.DeathrattleTask == null)
                        return false;
                    Generic.AddEnchantmentBlock(g, card, dig, prisoner);
                    Done("dig_for_freedom_deathrattle", prisoner.AppliedEnchantments.Last(e => e.Card.Id == row.CardId));
                    return true;
                }
                case "TIME_871e": {
                    int stacks = row.Tag((GameTag)1556);
                    if (target is not Minion heir || source != heir || heir.Card.Id != "TIME_871"
                        || row.Tag(GameTag.ZONE) != 1 || row.Tag(GameTag.CONTROLLER) != heir.Controller.PlayerId
                        || row.Tag((GameTag)1284) != 119780 || stacks is < 1 or > 64
                        || card?.Power?.Enchant == null) return false;
                    for (int index = 0; index < stacks; index++)
                        Generic.AddEnchantmentBlock(g, card, source, heir);
                    Done($"heir_battlecry_affix_layers:{stacks}", heir.AppliedEnchantments.Last(e => e.Card.Id == row.CardId));
                    return true;
                }
                case "ICC_314t1e": {
                    // CORE Frostmourne already summons its ordered KillKey payload.
                    // Installing the legacy enchantment would trigger the summon twice.
                    if (target is not Weapon blade || blade.Card.Id != "CORE_RLK_086"
                        || blade.Controller.Hero.Weapon != blade || source != blade
                        || blade.Id != row.Tag(GameTag.CREATOR) || blade.Card.AssetId != row.Tag(GameTag.CREATOR_DBID)
                        || row.Tag(GameTag.CONTROLLER) != blade.Controller.PlayerId || row.Tag(GameTag.ZONE) != 1
                        || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0 || row.Hidden
                        || !rows.TryGetValue(n, out var soul) || soul.Hidden || string.IsNullOrEmpty(soul.CardId)
                        || soul.Tag(GameTag.ZONE) != 4 || soul.Tag(GameTag.CARDTYPE) != (int)CardType.MINION
                        || !entities.TryGetValue(n, out var slain) || slain is not Minion corpse
                        || corpse.Card.Id != soul.CardId || corpse.Zone != corpse.Controller.GraveyardZone
                        || rows.Values.Count(x => x.CardId == row.CardId && x.Tag(GameTag.ATTACHED) == blade.Id
                            && x.Tag(GameTag.ZONE) == 1 && x.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1) == n) != 1)
                        return false;
                    PayloadRules.StoreCard(blade, DeathContextRules.KillKey, corpse.Card);
                    Done("frostmourne_recorded_combat_kill");
                    return true;
                }
                case "TLC_465e": {
                    if (target is not Minion bearer || bearer.Zone != bearer.Controller.BoardZone
                        || source is not Minion donor
                        || source.Controller != bearer.Controller || row.Tag(GameTag.ZONE) != 1
                        || row.Tag(GameTag.CONTROLLER) != bearer.Controller.PlayerId
                        || row.Tag((GameTag)1284) != donor.Card.AssetId
                        || card?.Power?.DeathrattleTask == null) return false;
                    if (donor.Card.Id != "TLC_465" && !rows.Values.Any(prior =>
                        prior.Id != row.Id && prior.CardId == "TLC_465e"
                        && prior.Tag(GameTag.ATTACHED) == donor.Id
                        && prior.Tag(GameTag.CONTROLLER) == donor.Controller.PlayerId)) return false;
                    Generic.AddEnchantmentBlock(g, card, source, bearer);
                    bearer[BonusEffects.State] = 1;
                    Done("recorded_stranglevine_deathrattle", bearer.AppliedEnchantments.Last(e => e.Card.Id == row.CardId));
                    return true;
                }
                case "TLC_631e": {
                    if (target is not Controller owner || source is not Minion colossus
                        || colossus.Card.Id != "TLC_631t" || colossus.Controller != owner
                        || colossus.Id != row.Tag(GameTag.CREATOR) || row.Tag(GameTag.CONTROLLER) != owner.PlayerId
                        || row.Tag(GameTag.ZONE) != (int)Enums.Zone.PLAY
                        || row.Tag((GameTag)1284) != CardSets.Client.Sets.GorishiColossus.DbfId
                        || card?.AssetId != CardSets.Client.Sets.GorishiColossus.EffectDbfId || n != 0 || n2 != 0)
                        return false;
                    var listener = QuestRules.InstallPlayerEffect(owner, colossus, card);
                    Done("gorishi_colossus_damage_listener", listener);
                    return true;
                }
                case "DMF_511e": {
                    if (target is not Controller owner || source?.Card.Id != "CORE_DMF_511"
                        || source.Id != row.Tag(GameTag.CREATOR) || source.Controller != owner
                        || row.Tag((GameTag)1284) != source.Card.AssetId || row.Tag(GameTag.CONTROLLER) != owner.PlayerId
                        || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 1 || card?.Power?.Aura == null
                        || card.Power.Trigger == null || card[GameTag.TAG_ONE_TURN_EFFECT] != 1) return false;
                    var discount = Actor();
                    card.Power.Aura.Activate(discount);
                    card.Power.Trigger.Activate(discount);
                    Done("foxy_fraud_next_combo_this_turn", discount);
                    return true;
                }
                case "EDR_895e": {
                    // The expiring cycle created the persistent aura, then immediately
                    // removed itself. Only the completed cycle is a valid witness.
                    if (target is not Controller owner || row.Tag(GameTag.CONTROLLER) != owner.PlayerId
                        || row.Tag(GameTag.ZONE) != 1 || row.Tag(GameTag.CREATOR_DBID) != 115265
                        || !rows.TryGetValue(row.Tag(GameTag.CREATOR), out var spentCycle)
                        || spentCycle.CardId != "EDR_895t" || spentCycle.Tag(GameTag.ZONE) != 4
                        || spentCycle.Tag(GameTag.ATTACHED) != owner.Id || spentCycle.Tag(GameTag.CONTROLLER) != owner.PlayerId
                        || !spentCycle.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_1, out var remaining) || remaining != 0
                        || spentCycle.Tag(GameTag.CREATOR_DBID) != 115264 || card?.Power?.Aura == null
                        || !entities.TryGetValue(spentCycle.Tag(GameTag.CREATOR), out var origin)
                        || origin is not Minion aviana || aviana.Card.Id != "EDR_895" || aviana.Controller != owner) return false;
                    var moon = Enchantment.GetInstance(owner, aviana, owner, card);
                    moon[GameTag.CREATOR_DBID] = 115265;
                    card.Power.Aura.Activate(moon);
                    Done("aviana_completed_owner_cycle", moon);
                    return true;
                }
                case "EDR_895t": {
                    if (target is not Controller owner || source?.Card.Id != "EDR_895" || source.Controller != owner
                        || source.Id != row.Tag(GameTag.CREATOR) || row.Tag((GameTag)1284) != source.Card.AssetId
                        || row.Tag(GameTag.CONTROLLER) != owner.PlayerId || n is < 1 or > 3
                        || card?.Power?.Trigger == null) return false;
                    var cycle = Actor();
                    card.Power.Trigger.Activate(cycle);
                    Done("aviana_remaining_owner_starts", cycle);
                    return true;
                }
                case "EDR_234e2": {
                    if (target is not IPlayable held || held.Zone != held.Controller.HandZone
                        || source?.Card.Id != "EDR_234" || source.Controller != held.Controller
                        || source.Id != row.Tag(GameTag.CREATOR) || row.Tag((GameTag)1284) != source.Card.AssetId
                        || row.Tag(GameTag.CONTROLLER) != held.Controller.PlayerId || card?.Power?.Trigger == null
                        || n is < 0 or > 1 || !row.Tags.ContainsKey(GameTag.TAG_SCRIPT_DATA_NUM_1)
                        && !(row.AttachmentOwnerTurns > 0 && row.BoardEntryTurn == g.Turn)) return false;
                    // The native lock counts completed owner ends; LockHand takes the number still due.
                    var restriction = PlayLockRules.LockHand(held, source, row.CardId, 2 - n);
                    Done("emerald_bounty_remaining_hand_lock", restriction);
                    return true;
                }
                case "BE_870e": {
                    if (target is not Spell spell || source?.Card.Id != "BE_870"
                        || source.Id != row.Tag(GameTag.CREATOR)
                        || source.Controller != spell.Controller || row.Tag(GameTag.CONTROLLER) != spell.Controller.PlayerId
                        || row.Tag((GameTag)1284) != source.Card.AssetId || card?.Power == null
                        || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 1 || row.Tag((GameTag)31273) != g.Turn
                        || !rows.TryGetValue(spell.Id, out var spellRow) || spellRow.Tag(GameTag.COST, -1) < 0) return false;
                    bool held = spell.Zone == spell.Controller.HandZone;
                    bool activeObjective = spellRow.Tag(GameTag.COST) == 0
                        && (AuraSpellRules.IsActive(spell) || SigilRules.IsActive(spell) || ObjectiveRules.IsActive(spell));
                    var family = spell.Card.Shatter;
                    bool parked = family != null && spellRow.Tag(GameTag.ZONE) == (int)Enums.Zone.SETASIDE;
                    if (!held && !activeObjective && !parked) return false;
                    bool direct = spellRow.Tag(GameTag.CREATOR) == source.Id
                        && spellRow.Tag((GameTag)1284) == source.Card.AssetId;
                    int splitSource = spellRow.Tag(GameTag.CREATOR);
                    bool inherited = family != null && splitSource != spell.Id
                        && entities.TryGetValue(splitSource, out var ancestor) && ancestor is Spell split
                        && split.Card.Shatter?.ParentId == family.ParentId && split.Controller == spell.Controller
                        && rows.Values.Any(marker => marker.CardId == "BE_870e" && marker.Id != row.Id
                            && marker.Tag(GameTag.ATTACHED) == splitSource && marker.Tag(GameTag.CREATOR) == source.Id
                            && marker.Tag((GameTag)1284) == source.Card.AssetId && marker.Tag((GameTag)31273) == g.Turn);
                    if (!direct && !inherited) return false;
                    var discount = Actor();
                    discount[(GameTag)1284] = source.Card.AssetId;
                    discount.ExpireAtEndOfTurn();
                    CostRules.AddModifier(spell, Enchants.EffectOperator.SET, 0, g.Turn, discount.Id);
                    Done("observed_elemental_of_madness_discount", discount);
                    return true;
                }
                case "TIME_005t8e": {
                    if (target is not Controller owner || source?.Card.Id != "TIME_005t8"
                        || source.Controller != owner || row.Tag(GameTag.CONTROLLER) != owner.PlayerId
                        || row.Tag((GameTag)1284) != source.Card.AssetId
                        || card?.Power?.Aura == null || card.Power.Trigger == null) return false;
                    var discount = Actor();
                    card.Power.Aura.Activate(discount);
                    card.Power.Trigger.Activate(discount);
                    Done("rafaam_family_next_play_discount", discount);
                    return true;
                }
                case "DRG_403e": {
                    if (target is not Controller owner || source?.Card.Id != "CORE_DRG_403"
                        || source.Controller.Opponent != owner || row.Tag((GameTag)1284) != 120433
                        || row.Tag(GameTag.CONTROLLER) != source.Controller.PlayerId || card?.Power?.Aura == null
                        || card.Power.Trigger == null) return false;
                    var tax = Enchantment.GetInstance(owner, source, owner, card);
                    card.Power.Aura.Activate(tax);
                    card.Power.Trigger.Activate(tax);
                    Done("next_hero_power_saboteur_tax", tax);
                    return true;
                }
                case "EDR_889e": {
                    int stacks=row.Tag((GameTag)1556,1);
                    if(target is not Minion||source?.Card.Id!="EDR_889"||target.Controller!=source.Controller
                        ||row.Tag((GameTag)1284)!=115191||stacks is <1 or >1000||card?.Power?.Enchant==null)
                        return false;
                    for(int i=0;i<stacks;i++)Generic.AddEnchantmentBlock(g,card,source,target);
                    Done("petal_peddler_stacked_growth",target.AppliedEnchantments.Last(e=>e.Card.Id==row.CardId));
                    return true;
                }
                case "BE_017t6e": case "EDR_525e": {
                    bool knownGrant=row.CardId=="BE_017t6e"
                        ? target is Minion&&source?.Card.Id=="BE_017"&&row.Tag((GameTag)1284)==128389
                        : target is Weapon&&target==source&&source.Card.Id=="EDR_525"&&row.Tag((GameTag)1284)==114517;
                    if(!knownGrant||target.Controller!=source.Controller||card?.Power?.DeathrattleTask==null)return false;
                    Generic.AddEnchantmentBlock(g,card,source,target);
                    Done("recorded_deathrattle_grant",target.AppliedEnchantments.Last(e=>e.Card.Id==row.CardId));
                    return true;
                }
                case "EDR_495e": {
                    if(target is not Minion||source?.Card.Id!="EDR_495"||card?.Power?.Enchant==null
                        ||row.Tag((GameTag)1284)!=115027)return false;
                    Generic.AddEnchantmentBlock(g,card,source,target);
                    Done("twisted_treant_persistent_attack",target.AppliedEnchantments.Last(e=>e.Card.Id==row.CardId));
                    return true;
                }
                case "CATA_136e": {
                    if (target is not Minion generated || source?.Card.Id != "CATA_136"
                        || generated.Controller != source.Controller || row.Tag((GameTag)1284) != source.Card.AssetId
                        || card?.Power?.Enchant == null) return false;
                    Generic.AddEnchantmentBlock(g, card, source, generated);
                    Done("recorded_azshara_minion_stats", generated.AppliedEnchantments.Last(e => e.Card.Id == row.CardId));
                    return true;
                }
                case "CAP_802e1": {
                    if(target is not IPlayable bearer||bearer.Zone!=bearer.Controller.HandZone
                        ||source?.Card.Id!="CAP_802"||source.Controller!=bearer.Controller
                        ||row.Tag((GameTag)1284)!=127062||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)==0
                        ||card?.Power?.Trigger==null)return false;
                    FollowRules.Grant(source,bearer,"CAP_802e1");
                    var grant=bearer.AppliedEnchantments.Last(e=>e.Card.Id=="CAP_802e1");
                    grant.ExpireAtEndOfTurn();
                    Done("recorded_follow_the_ghosts_handoff",grant);
                    return true;
                }
                case "CATA_216e": {
                    if (target is not Entities.Controller owner || source?.Card.Id != "CATA_216"
                        || source.Controller != owner || row.Tag((GameTag)1284) != 123426
                        || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0 || card == null) return false;
                    Done("persistent_cleansing_cleric_healing", Actor());
                    return true;
                }
                case "TIME_016e": {
                    if (target is not Minion historical || historical.Zone != historical.Controller.HandZone
                        || source?.Card.Id != "TIME_016" || historical.Controller != source.Controller
                        || row.Tag((GameTag)1284) != 119964 || card?.Power?.Enchant == null) return false;
                    Generic.AddEnchantmentBlock(g, card, source, historical);
                    Done("recorded_neon_innovation_stat_grant", historical.AppliedEnchantments.Last(e => e.Card.Id == row.CardId));
                    return true;
                }
                case "EDR_874e": {
                    if (target is not Spell spell || spell.Zone != spell.Controller.HandZone
                        || spell.Card.Id is not ("CS2_008" or "EX1_173")
                        || source?.Card.Id != "EDR_874" || source.Controller != spell.Controller
                        || row.Tag((GameTag)1284) != 116980 || card?.Power?.Enchant == null) return false;
                    Generic.AddEnchantmentBlock(g, card, source, spell);
                    Done("recorded_stellar_balance_spell_damage", spell.AppliedEnchantments.Last(e => e.Card.Id == row.CardId));
                    return true;
                }
                case "CATA_186te": {
                    if (target is not IPlayable adjacent || source?.Card.Id != "CATA_186t"
                        || adjacent.Zone != adjacent.Controller.HandZone || source.Zone != adjacent.Zone
                        || source.OngoingEffect == null || row.Tag((GameTag)1284) != 123782
                        || Math.Abs(source.ZonePosition - adjacent.ZonePosition) != 1) return false;
                    Done("derived_stickybomb_adjacent_hand_cost");
                    return true;
                }
                case "TIME_102e": {
                    if (target is not Minion held || held.Zone != held.Controller.HandZone
                        || source?.Card.Id != "TIME_102" || source.Controller != held.Controller
                        || row.Tag((GameTag)1284) != 121671 || card?.Power?.Trigger == null) return false;
                    Generic.AddEnchantmentBlock(g, card, source, held);
                    Done("recorded_circadiamancer_future_discount", held.AppliedEnchantments.Last(e => e.Card.Id == row.CardId));
                    return true;
                }
                case "JAIL_330e": {
                    if (target is not Minion champion || source != champion || champion.Card.Id != "JAIL_330"
                        || row.Tag((GameTag)1284) != 126620 || n != 0 || n2 != 0) return false;
                    Done("inactive_dalaran_champion_stat_marker");
                    return true;
                }
                case "CAP_101e": {
                    if (target is not IPlayable bearer || source == null || source.Controller != bearer.Controller
                        || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) == 0 || card?.Power?.Trigger == null
                        || !ObservedFuseCreator(row, source, rows)) return false;
                    if (bearer.Zone != bearer.Controller.HandZone) {
                        if (!rows.Values.Any(marker => marker.CardId == "CAP_101e2"
                            && marker.Tag(GameTag.ZONE) == (int)Enums.Zone.GRAVEYARD
                            && marker.Tag(GameTag.CREATOR) == source.Id
                            && marker.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1) == bearer.Id
                            && marker.Tag((GameTag)2747) == bearer.Id)) return false;
                        Done("consumed_follow_the_fuse_hand_marker");
                        return true;
                    }
                    var grant = bearer.AppliedEnchantments?.FirstOrDefault(e => e.Card.Id == "CAP_101e" && e.Creator == source);
                    if (grant == null) {
                        FollowRules.Grant(source, bearer, "CAP_101e");
                        grant = bearer.AppliedEnchantments.Last(e => e.Card.Id == "CAP_101e");
                    }
                    Done("recorded_follow_the_fuse_handoff", grant);
                    return true;
                }
                case "CAP_101e2" when n2 == 127013: {
                    if (target is not Entities.Controller owner || source?.Controller != owner
                        || !ObservedFuseCreator(row, source, rows)
                        || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) == 0
                        || !entities.TryGetValue(n, out var recipient) || recipient is not IPlayable bearer
                        || bearer.Controller != owner) return false;
                    if (bearer.Zone == owner.HandZone
                        && bearer.AppliedEnchantments?.Any(e => e.Card.Id == "CAP_101e" && e.Creator == source) != true)
                        FollowRules.Grant(source, bearer, "CAP_101e");
                    Done("derived_follow_the_fuse_controller_marker");
                    return true;
                }
                case "CAP_101e2": case "CAP_101e3": {
                    if(target is not Entities.Controller owner||source?.Card.Id!="CAP_802"
                        ||source.Controller!=owner||row.Tag((GameTag)1284)!=127062
                        ||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)==0)return false;
                    if(rows.Values.Any(candidate=>candidate.CardId=="CAP_802e1"
                           &&candidate.Tag(GameTag.ATTACHED)==n
                           &&candidate.Tag(GameTag.CREATOR)==source.Id)) {
                        // The hand actor has its own restore and consumption; the
                        // native controller markers may remain after it is gone.
                        Done("derived_follow_the_ghosts_controller_marker");
                        return true;
                    }
                    var sibling = row.CardId=="CAP_101e2" ? "CAP_101e3" : "CAP_101e2";
                    if(!entities.TryGetValue(n,out var recipient)||recipient is not IPlayable handCard
                        ||handCard.Controller!=owner||handCard.Zone!=owner.HandZone
                        ||!rows.Values.Any(candidate=>candidate.CardId==sibling&&candidate.Tag(GameTag.ATTACHED)==owner.Id
                            &&candidate.Tag(GameTag.CREATOR)==source.Id&&candidate.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1)==n
                            &&candidate.Tag(GameTag.ZONE)==1&&candidate.Tag((GameTag)1284)==127062))return false;
                    if(handCard.AppliedEnchantments?.Any(e=>e.Card.Id=="CAP_802e1"&&e.Creator==source)!=true) {
                        FollowRules.Grant(source,handCard,"CAP_802e1");
                        handCard.AppliedEnchantments.Last(e=>e.Card.Id=="CAP_802e1").ExpireAtEndOfTurn();
                    }
                    Done("derived_follow_the_ghosts_controller_marker");
                    return true;
                }
                case "CATA_496e": {
                    if (target is not Minion borrowed
                        || source?.Card.Id != "CATA_496" || source.Controller != borrowed.Controller
                        || row.Tag(GameTag.CREATOR) != source.Id || card == null)
                        return false;
                    if (borrowed.Zone != borrowed.Controller.BoardZone) {
                        // CAP_805 stores physical copies in SETASIDE. Both the minion
                        // and its temporary lease retain the original entity pointers.
                        var copiedFrom = (GameTag)1565;
                        if (borrowed.Zone != borrowed.Controller.SetasideZone
                            || !rows.TryGetValue(borrowed.Id, out var stored)
                            || !rows.TryGetValue(stored.Tag(GameTag.CREATOR), out var capture)
                            || capture.CardId != "CAP_805" || stored.Tag((GameTag)1284) != 127092
                            || !rows.TryGetValue(stored.Tag(copiedFrom), out var original)
                            || original.CardId != stored.CardId || original.Tag(GameTag.ZONE) != (int)Enums.Zone.GRAVEYARD
                            || !rows.TryGetValue(row.Tag(copiedFrom), out var originalLease)
                            || originalLease.CardId != row.CardId || originalLease.Tag(GameTag.ATTACHED) != original.Id
                            || originalLease.Tag(GameTag.CREATOR) != source.Id || row.Tag((GameTag)1284) != source.Card.AssetId)
                            return false;
                    }
                    var lease = Actor();
                    TemporaryRules.ArmControl(lease, source.Controller.Opponent,
                        g.CurrentPlayer == source.Controller ? g.Turn : 0);
                    Done("temporary_control_until_previous_owner_end", lease);
                    return true;
                }
                case "EDR_494e": {
                    if (source is not Minion eater || eater != target || eater.Card.Id != "EDR_494"
                        || !entities.TryGetValue(n, out var remembered) || remembered is not Minion meal
                        || meal.Controller != eater.Controller || meal.Zone != eater.Controller.SetasideZone
                        || !rows.TryGetValue(n, out var mealRow) || mealRow.Hidden || card == null)
                        return false;
                    int attack = mealRow.Tag(GameTag.ATK, meal.Card[GameTag.ATK]);
                    int health = mealRow.Tag(GameTag.HEALTH, meal.Card[GameTag.HEALTH]) - mealRow.Tag(GameTag.DAMAGE);
                    Generic.AddEnchantmentBlock(g, card, eater, eater, attack, health, meal.Id);
                    Done("hungering_ancient_exact_meal", eater.AppliedEnchantments.Last(e => e.Card.Id == row.CardId));
                    return true;
                }
                case "WW_425e":
                    if(target is not Spell gazing||gazing.Zone!=gazing.Controller.HandZone||source.Card.Id!="WW_425"
                        ||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)==0||card==null)return false;
                    var repeat=Actor();
                    repeat[RepeatRules.Charge]=1;
                    repeat.ExpireAtEndOfTurn();
                    Done("stargazing_repeat_this_turn",repeat);return true;
                case "CATA_898e":
                    if(target is not Minion taunting||taunting.Zone!=taunting.Controller.BoardZone
                        ||source is not Minion lancer||lancer.Card.Id!="CATA_898"
                        ||lancer.Controller==taunting.Controller||lancer.Zone!=lancer.Controller.BoardZone
                        ||lancer.OngoingEffect==null||lancer.IsSilenced||lancer.IsDormant)return false;
                    Done("derived_scaled_lancer_taunt");
                    return true;
                case "JAIL_202e":
                    if(target is not Hero spiderlingHero||source is not Minion spiderling
                        ||spiderling.Card.Id!="JAIL_202"||spiderling.Controller!=spiderlingHero.Controller
                        ||spiderling.Zone!=spiderling.Controller.BoardZone||spiderling.IsDormant
                        ||spiderling.IsSilenced||spiderling.OngoingEffect==null||g.CurrentPlayer!=spiderling.Controller)return false;
                    Done("derived_spiderling_hero_attack_aura");return true;
                case "EDR_449e": {
                    if (target is not Playable chosen || chosen.Zone != chosen.Controller.HandZone
                        || source?.Card.Id != "EDR_449p" || source.Id != row.Tag(GameTag.CREATOR)
                        || source.Controller != chosen.Controller || row.Tag((GameTag)1284) != source.Card.AssetId
                        || card == null || !row.Tags.ContainsKey(GameTag.TAG_SCRIPT_DATA_NUM_1) || n < 0
                        || !rows.Values.Any(sibling => sibling.CardId == "GBL_999e"
                            && sibling.Tag(GameTag.ATTACHED) == chosen.Id && sibling.Tag(GameTag.ZONE) == (int)Enums.Zone.PLAY
                            && sibling.Tag(GameTag.CREATOR) == source.Id)) return false;
                    var marker = Actor();
                    marker[(GameTag)1284] = source.Card.AssetId;
                    CostRules.AddModifier(chosen, Enchants.EffectOperator.SUB, n);
                    Done("moon_grant_cost_with_temporary_hand_actor", marker);
                    return true;
                }
                case "GBL_999e":
                    if(target is not IPlayable temporary||temporary.Zone!=temporary.Controller.HandZone
                        ||temporary is Unknown or HeroPower||temporary==temporary.Controller.Hero||card==null)return false;
                    Done("temporary_card_end_of_turn_discard",TemporaryRules.RestoreObserved(temporary));return true;
                case "GBL_016e": {
                    if(target is not Playable increased||source?.Card.Id!="BE_728"||row.Tag((GameTag)1284)!=130285
                        ||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)!=0||card==null)return false;
                    var costIncrease=Actor();
                    costIncrease[(GameTag)1284]=row.Tag((GameTag)1284);
                    CostRules.AddModifier(increased,Enchants.EffectOperator.ADD,1,enchantmentId:costIncrease.Id);
                    Done("recorded_permanent_cost_increase",costIncrease);return true;
                }
                case "END_006e": {
                    var hero=target as Hero??(target as Entities.Controller)?.Hero;
                    if(hero==null||source?.Card.Id!="END_006"||source.Controller!=hero.Controller
                        ||n is <0 or >2||row.Tag((GameTag)1284)!=121063||card?.Power?.Trigger==null)return false;
                    bool ownerTurn=g.CurrentPlayer==hero.Controller;
                    if(n==0&&!ownerTurn)return false;
                    // Retail increments this actor at turn end. SoloStone spends a future grant at turn start.
                    int remaining=3-n-(ownerTurn?1:0);
                    Enchantment timer=null;
                    if(remaining>0) {
                        timer=Enchantment.GetInstance(hero.Controller,source,hero.Controller,card,remaining);
                        card.Power.Trigger.Activate(timer);
                    }
                    if(ownerTurn)Enchants.Effects.Attack_N(3).ApplyTo(hero,true);
                    Done("chronikar_remaining_hero_attack_turns",timer);return true;
                }
                case "END_012e":
                    if(target is not Weapon infinite||source!=infinite||infinite.Card.Id!="END_012"
                        ||infinite.Controller.Hero.Weapon!=infinite||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)==0)return false;
                    InfinityRules.GrantWeapon(infinite);
                    Done("infinite_weapon_attack_current_turn",infinite.AppliedEnchantments.Last(e=>e.Card.Id==row.CardId));
                    return true;
                case "JAIL_890e": {
                    if(target is not Minion captiveHandCard||captiveHandCard.Zone!=captiveHandCard.Controller.HandZone
                        ||source is not Minion captor||captor.Card.Id!="JAIL_890"||captor.IsSilenced
                        ||captor.IsDormant||captor.Zone!=captor.Controller.BoardZone||captor.OngoingEffect==null)return false;
                    Done("derived_captive_nathrezim_cost_aura");return true;
                }
                case "OG_044e":
                    if(target is not Entities.Controller chooser||source is not Minion fandral
                        ||fandral.Card.Id!="CORE_OG_044"||fandral.Controller!=chooser||fandral.IsSilenced
                        ||fandral.IsDormant||fandral.Zone!=chooser.BoardZone||fandral.OngoingEffect==null)return false;
                    Done("derived_fandral_choose_both_aura");return true;
                case "CATA_134e":
                    if(target is not Minion treantHost||treantHost.Zone!=treantHost.Controller.BoardZone
                        ||source?.Card.Id is not ("CATA_134" or "CATA_134t2")||card?.Power?.DeathrattleTask==null)return false;
                    Done("wildwood_treant_deathrattle",Actor());return true;
                case "EDR_847e": {
                    if(target is not Entities.Controller discipleOwner||source?.Card.Id!="EDR_847"
                        ||source.Controller!=discipleOwner||card==null)return false;
                    var blessing=Actor();
                    CostRules.AddNextHeroPowerRule(discipleOwner,setCost:0,enchantmentId:blessing.Id);
                    Done("dreambound_next_hero_power_free",blessing);return true;
                }
                case "MAW_014e2": {
                    if(target is not Entities.Controller prosecuted||source?.Card.Id!="MAW_014"
                        ||source.Controller.Opponent!=prosecuted||card?.Power?.Trigger==null)return false;
                    var restriction=Enchantment.GetInstance(prosecuted,source,prosecuted,card);
                    card.Power.Trigger.Activate(restriction);
                    Done("prosecutor_hand_edge_restriction",restriction);return true;
                }
                case "CATA_530e": {
                    if (target is not Hero hero || source?.Id != row.Tag(GameTag.CREATOR)
                        || source.Card.Id != "CATA_530" || source.Controller != hero.Controller
                        || hero != hero.Controller.Hero || card?.Power?.Enchant == null
                        || row.Tag((GameTag)1284) != 122848) return false;
                    var lifesteal = Actor();
                    lifesteal.ExpireAtEndOfTurn();
                    card.Power.Enchant.ActivateTo(hero);
                    Done("fel_infusion_lifesteal_until_end_of_turn", lifesteal);
                    return true;
                }
                case "END_025e": {
                    if(target is not Entities.Controller flameOwner||source?.Card.Id!="END_025"
                        ||source.Controller!=flameOwner||source.Zone!=flameOwner.GraveyardZone
                        ||card?.Power?.Trigger==null||n is not (0 or 1)||row.Tag((GameTag)1284)!=121188)return false;
                    var flame=Actor();
                    card.Power.Trigger.Activate(flame);
                    Done("eternal_firebolt_scheduled_return",flame);return true;
                }
                case "CATA_307e": {
                    var protector=target is Entities.Controller blessed ? blessed.Hero : target as Hero;
                    if(protector==null||source?.Card.Id!="CATA_307"||source.Controller!=protector.Controller
                        ||card==null)return false;
                    var blessing=Enchantment.GetInstance(protector.Controller,source,protector,card);
                    Done("alexstrasza_full_health_damage_trigger",blessing);return true;
                }
                case "MEND_040e2":
                    if(target is not Minion burrowed||source!=burrowed||!burrowed.IsDormant
                        ||burrowed.Card.Dormant?.ConditionId!=row.CardId||burrowed.Card.Dormant.AwakenCondition==null)return false;
                    var burrow=Actor();
                    DormantRules.RestoreObservedCondition(burrowed,burrow);
                    Done("ash_worm_board_full_wake_condition",burrow);return true;
                case "CATA_897e3":
                    if(target is not Minion hoarder||hoarder.Card.Id!="CATA_897"||source!=hoarder
                        ||card?.Power?.DeathrattleTask==null||!entities.TryGetValue(n,out var discarded)
                        ||discarded is not IPlayable item||item is Unknown||item.Zone!=item.Controller.GraveyardZone
                        ||item.Controller!=hoarder.Controller)return false;
                    var gemstone=Actor();
                    gemstone.CapturedCard=item.Card;
                    Done("gemstone_discarded_payload",gemstone);return true;
                case "CATA_591e": {
                    // This is a replacement for the normal start-of-turn draw, not a minion trigger.
                    if (target is not Controller owner || source is not Minion geddon
                        || geddon.Card.Id != "CATA_591" || geddon.Id != row.Tag(GameTag.CREATOR)
                        || row.Tag(GameTag.CREATOR_DBID) != 123321 || geddon.Controller != owner
                        || row.Tag(GameTag.ZONE) != 1 || row.Tag(GameTag.CONTROLLER) != owner.PlayerId
                        || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0 || card?.Power?.PowerTask == null
                        || owner.AppliedEnchantments?.Any(e=>e.Card.Id=="CATA_591e")==true)
                        return false;
                    var replacement = Actor();
                    Done("geddon_normal_draw_replacement",replacement);
                    return true;
                }
                case "FIR_928e3": {
                    // Only the visible holder and its current countdown are restored, never a new +3/+3.
                    if (target is not Minion held || held.Zone != held.Controller.HandZone
                        || source is not Minion keeper || keeper.Card.Id != "FIR_928"
                        || row.Tag(GameTag.CREATOR) != keeper.Id || row.Tag(GameTag.CREATOR_DBID) != 115653
                        || row.Tag(GameTag.ZONE) != 1 || row.Tag(GameTag.CONTROLLER) != held.Controller.PlayerId
                        || held.Controller != keeper.Controller || card?.Power?.Trigger == null
                        || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0 || n2 is < 1 or > 3) return false;
                    var timer = CardSets.Client.Sets.KeeperOfFlame.AttachTimer(held,keeper,n2);
                    Done("keeper_of_flame_owner_end_countdown",timer);
                    return true;
                }
                case "JAIL_860e": {
                    if(target is not Entities.Controller owner||source?.Card.Id!="JAIL_860"||n<1||n>5)return false;
                    if(n==5&&owner.BaseMana>=10) {
                        Done("chef_clock_completed");return true;
                    }
                    var clock=Actor();
                    // The first owner turn leaves the native counter at 1.
                    // Later owner turns advance it before checking for five.
                    int turns= g.HistoryFacts.Query.TurnsTaken(owner.Id);
                    bool beforeFirstEnd=turns==0||turns==1&&g.CurrentPlayer==owner;
                    TurnQueueRules.Arm(clock,owner,n==1&&beforeFirstEnd?5:Math.Max(1,5-n),atEnd:true);
                    clock.Power.Trigger.Activate(clock);
                    Done("chef_clock_remaining_owner_turns",clock);return true;
                }
                case "GAME_004":
                    if(target is not Entities.Controller&&target is not Hero)return false;
                    Done("player_turn_timer_ui_marker");return true;
                case "GBL_013e": {
                    if (target is not Spell discovered || discovered.Zone != discovered.Controller.HandZone
                        || source is not BoardObject ruins || ruins.Card.Id != "TLC_100t3"
                        || CompositeLocationRules.SpellDiscount(ruins.Card) != 7
                        || ruins.Controller != discovered.Controller || row.Tag(GameTag.CONTROLLER) != discovered.Controller.PlayerId
                        || row.Tag(GameTag.ZONE) != (int)Enums.Zone.PLAY || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0
                        || row.Tag((GameTag)1284) != 117759
                        || !rows.TryGetValue(row.Tag(GameTag.ATTACHED), out var host)
                        || host.Hidden || host.Tag(GameTag.CREATOR) != row.Tag(GameTag.CREATOR)
                        || host.Tag((GameTag)1284) != 117759) return false;
                    CostRules.AddModifier(discovered, Enchants.EffectOperator.SUB, 7);
                    Done("elise_runic_carving_seven");
                    return true;
                }
                case "GBL_008e": {
                    int discount=CompositeLocationRules.SpellDiscount(source.Card);
                    if(target is not Spell spell||spell.Zone!=spell.Controller.HandZone||discount==0
                        ||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)!=0)return false;
                    CostRules.AddModifier(spell,Enchants.EffectOperator.SUB,discount);
                    Done("elise_discovered_spell_discount");return true;
                }
                case "UNG_999t2e": {
                    if(target is not Minion plantHost||source?.Card.Id!="UNG_999t2"||card?.Power?.DeathrattleTask==null)return false;
                    Generic.AddEnchantmentBlock(g,card,source,plantHost);
                    Done("adapt_living_spores",plantHost.AppliedEnchantments.Last(e=>e.Card.Id==row.CardId));return true;
                }
                case "BE_009e2": {
                    if(!g.ReplayDrivesAutonomousTurns||target is not Entities.Controller owner
                        ||source==null||source.Controller!=owner
                        ||source.Card.Id!="BE_009"&&(row.Tag((GameTag)1284)!=132547||n!=source.Id)
                        ||row.Tag(GameTag.CONTROLLER)!=owner.PlayerId)return false;
                    Done("recorded_autonomous_turn", Actor());
                    return true;
                }
                case "BE_852e": {
                    if(target is not Entities.Controller owner||source?.Card.Id!="BE_852"
                        ||source.Controller!=owner||card?.Power?.Trigger==null)return false;
                    var watch=Actor();
                    card.Power.Trigger.Activate(watch);
                    Done("ammunae_deathrattle_copy_trigger",watch);
                    return true;
                }
                case "BE_557e2": {
                    if(source?.Card.Id!="BE_557"||target is not (Hero or Entities.Controller)||target.Controller!=source.Controller)return false;
                    var owner=target.Controller;
                    if(n<1||n>2) {
                        n=row.AttachmentOwnerTurns>0?2-(owner[GameTag.TURN]-row.AttachmentOwnerTurns):0;
                    }
                    if(n<1||n>2){report.Limitations.Add($"setesh_clock_missing:{row.Id}");return true;}
                    var timer=Enchantment.GetInstance(owner,source,owner,card,n);
                    card.Power.Trigger.Activate(timer);
                    Done("setesh_remaining_owner_turns",timer);return true;
                }
                case "RLK_706e3": {
                    if (target is not Controller owner || source is not Minion mograine
                        || mograine.Card.Id != "CORE_RLK_706" || row.Tag(GameTag.CREATOR) != mograine.Id
                        || row.Tag(GameTag.CREATOR_DBID) != CardSets.Client.Sets.AlexandrosMograine.DbfId
                        || row.Tag(GameTag.CONTROLLER) != owner.PlayerId || row.Tag(GameTag.ZONE) != (int)Enums.Zone.PLAY
                        || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0 || card?.Power?.Trigger == null)
                        return false;
                    // The player owns the listener, including after the
                    // battlecry's source leaves play or loses its abilities.
                    var effect = Actor();
                    card.Power.Trigger.Activate(effect);
                    Done("mograine_player_end_turn_damage",effect);
                    return true;
                }
                case "FIR_919e": {
                    if(target is not Entities.Controller owner||source?.Card.Id!="FIR_919"
                        ||source.Controller!=owner||card?.Power?.Trigger==null)return false;
                    var timer=Actor();
                    card.Power.Trigger.Activate(timer);
                    Done("phoenix_end_of_turn_return",timer);return true;
                }
                case "FIR_921e": {
                    if(target is not Entities.Controller owner||source==null||source.Controller!=owner
                        ||source.Card.Id!="FIR_927"&&row.Tag((GameTag)1284)!=115656
                        ||row.Tag((GameTag)451)!=2||row.AttachmentOwnerTurns<=0
                        ||owner[GameTag.TURN]!=row.AttachmentOwnerTurns)return false;
                    TemporaryRules.NextTurnMana(owner);
                    Done("emberscarred_whelp_next_turn_mana");return true;
                }
                case "EDR_483e": {
                    if (target is not Controller owner || source?.Card.Id != "EDR_483" || source.Controller != owner
                        || row.Tag(GameTag.CREATOR) != source.Id || row.Tag((GameTag)1284) != source.Card.AssetId
                        || row.Tag(GameTag.CONTROLLER) != owner.PlayerId || card?.Power?.Trigger == null
                        || n is < 0 or > 1 || !row.Tags.ContainsKey(GameTag.TAG_SCRIPT_DATA_NUM_1)
                        && !(row.AttachmentOwnerTurns > 0 && row.AttachmentOwnerTurns == owner[GameTag.TURN])) return false;
                    // The client counts owner starts already observed. The engine decrements starts still due.
                    var timer=Enchantment.GetInstance(owner,source,owner,card,2-n);
                    card.Power.Trigger.Activate(timer);
                    Done("fractured_power_remaining_owner_starts",timer);return true;
                }
                case "CATA_215e": {
                    if(target is not IPlayable locked||locked.Zone!=locked.Controller.HandZone
                        ||source?.Card.Id!="CATA_215"||source.Id!=row.Tag(GameTag.CREATOR)
                        ||row.BoardEntryTurn<1||g.Turn-row.BoardEntryTurn is <0 or >2)return false;
                    bool ownerActive=g.CurrentPlayer==locked.Controller;
                    bool IsOwnerTurn(int turn) => (g.Turn-turn)%2==0?ownerActive:!ownerActive;
                    int remaining=IsOwnerTurn(row.BoardEntryTurn)?2:1;
                    for(int turn=row.BoardEntryTurn;turn<g.Turn;turn++)if(IsOwnerTurn(turn))remaining--;
                    if(remaining<1)return false;
                    var restriction=PlayLockRules.LockHand(locked,source,row.CardId,remaining);
                    Done("daze_remaining_hand_lock",restriction);return true;
                }
                case "JAIL_987e": {
                    if (target is not IPlayable locked || locked.Zone != locked.Controller.HandZone
                        || source?.Card.Id != "JAIL_987" || source.Controller != locked.Controller
                        || row.Tag((GameTag)1284) != 126938 || row.Tag(GameTag.CONTROLLER) != locked.Controller.PlayerId)
                        return false;
                    var restriction = PlayLockRules.LockHand(locked, source, row.CardId, 0);
                    Done("unplayed_low_security_wing_reward", restriction);
                    return true;
                }
                case "BE_784e": {
                    if((source?.Card.Id!="BE_784"||target!=source)
                        &&(source?.Card.Id!="TIME_021"||target is not Hero))return false;
                    Generic.AddEnchantmentBlock(g,card,source,target);
                    Done("titan_bane_immunity_until_owner_start",target.AppliedEnchantments.Last(e=>e.Card.Id==row.CardId));
                    return true;
                }
                case "BE_250e": {
                    if(source?.Card.Id!="BE_250"||target is not (Hero or Entities.Controller)||source.Controller!=target.Controller)return false;
                    var watcher=Enchantment.GetInstance(target.Controller,source,target.Controller,card);
                    Done("discs_draw_replacement",watcher);return true;
                }
                case "CATA_180e": {
                    if(target is not Entities.Controller owner||source?.Card.Id!="CATA_180")return false;
                    var costRule=Actor();
                    CostRules.AddNextCardRule(owner,Costs.CostPaymentKind.Health,CardType.MINION,Race.MURLOC,
                        maxEffectiveCost:3,enchantmentId:costRule.Id);
                    Done("warloc_next_murloc_health_cost",costRule);return true;
                }
                case "TLC_450e": {
                    if(target is not Entities.Controller owner||source?.Card.Id!="TLC_450")return false;
                    var costRule=Actor();
                    CostRules.AddNextTemporaryRule(owner,2,costRule.Id);
                    Done("spelunker_next_card_temporary_mana",costRule);return true;
                }
                case "BE_209e2": {
                    if (target is not Controller owner || source == null || card?.AssetId != 132273
                        || row.Tag(GameTag.ZONE) != 1 || row.Tag(GameTag.CONTROLLER) != owner.PlayerId
                        || row.Tag((GameTag)1284) != 131240) return false;
                    var provedSource = source.Card.Id == "BE_209" && source.Controller == owner
                        || g.ReplayDrivesAutonomousTurns && g.HistoryFacts.Query.Plays().Any(f =>
                            f.EntityId == source.Id && f.ControllerId == owner.Id && f.DefinitionKnown && f.DbfId == 131240);
                    if (!provedSource) return false;
                    var layer = Actor();
                    layer[(GameTag)1284] = 131240;
                    Done("neptulon_elemental_entry_setter", layer);
                    return true;
                }
                case "MEND_803e": {
                    if(target is not Entities.Controller||source?.Card.Id!="MEND_803")return false;
                    var aura=Actor();aura.Power.Aura.Activate(aura);
                    Done("emboldening_blade_silver_hand_aura",aura);return true;
                }
                case "NEW_1308e": {
                    string map=source?.Card.Id;
                    if(map is not ("TLC_515" or "TLC_464" or "TLC_435" or "TLC_900")
                        ||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)==0||source.Controller!=target.Controller
                        ||!rows.Values.Any(r=>r.CardId==map+"e"&&r.Tag(GameTag.CREATOR)==source.Id
                            &&r.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1)==target.Id
                            &&(r.Tag(GameTag.ZONE)==1&&target.Zone==target.Controller.HandZone
                                ||r.Tag(GameTag.ZONE)==4&&target.Zone!=target.Controller.HandZone)))return false;
                    Done("map_watched_card_display_marker");return true;
                }
                case "BE_784t4e": {
                    if(target is not Entities.Controller||source?.Card.Id is not ("BE_784" or "BE_784t4")
                        ||target.Controller!=source.Controller||card?.Power?.Aura==null)return false;
                    var domain=Actor();
                    card.Power.Aura.Activate(domain);
                    card.Power.Trigger.Activate(domain);
                    Done("yshaarj_next_card_domain",domain);return true;
                }
                case "GBL_011e": {
                    if(!rows.TryGetValue(row.Tag(GameTag.CREATOR),out var domain)||domain.CardId!="BE_784t4e"
                        ||domain.Tag(GameTag.ZONE)!=1||domain.Tag(GameTag.ATTACHED)!=target.Controller.Id
                        ||domain.Tag(GameTag.CONTROLLER)!=target.Controller.PlayerId)return false;
                    Done("derived_yshaarj_domain_child");return true;
                }
                case "CAP_106e":
                    // Cannonmaster.Fire counts live, unsilenced Crowleys directly.
                    // Retail's controller aura marker must not grant a second shot bonus.
                    if(source?.Card.Id=="CAP_106") {Done("crowley_derived_live_board_aura");return true;}
                    return false;
                case "CAP_805e":
                    // Native player marker represents the capture; execution data is
                    // attached to the corresponding returned spell, as the engine expects.
                    if(row.SlimeCapturedCards==null) {report.Limitations.Add($"slime_capture_history_missing:{row.Id}");return true;}
                    Done("slime_capture_bound_to_spell");return true;
                case "JAIL_430e1": // Azalina's copied-deck tooltip; no ongoing callback.
                    Done("starting_deck_visual_marker");return true;
                case "TLC_835e": // Hero's permanent max-health set, native HEALTH hydrated below.
                    if(target is Hero){Done("hero_max_health_native_total");return true;}return false;
                case "CATA_154e":
                    if(source is not Minion sinestra||source.Id!=row.Tag(GameTag.CREATOR)||source.Card.Id!="CATA_154"
                        ||sinestra.Zone!=sinestra.Controller.BoardZone||sinestra.IsSilenced||sinestra.IsDormant
                        ||target.Controller!=sinestra.Controller||target is not (Entities.Controller or Hero))
                        return false;
                    Done("derived_sinestra_repeat_aura");return true;
                case "TIME_064e":
                    if(target is not Entities.Controller deiosOwner||source is not Minion deios
                        ||source.Card.Id!="TIME_064"||source.Id!=row.Tag(GameTag.CREATOR)||source.Controller!=deiosOwner
                        ||deios.Zone!=deiosOwner.BoardZone||deios.IsSilenced||deios.IsDormant||deios.OngoingEffect==null)return false;
                    Done("derived_deios_repeat_aura");return true;
                case "TIME_716e":
                    if(rows.TryGetValue(row.Tag(GameTag.CREATOR),out var parent)&&parent.CardId=="TIME_716e3") {
                        Done("derived_tax_child");return true;
                    }return false;
                case "CATA_497e":case "TIME_057e":case "TIME_618e":case "TIME_618e2":
                    Done("durable_rule_marker",Actor());return true;
                case "ICC_706e":
                    // Permanent hand tax: retain a bound cost layer, not a mutable global definition.
                    if(target is Playable taxed) {
                        CostRules.AddModifier(taxed,Enchants.EffectOperator.ADD,2);
                        Done("persistent_cost_layer");return true;
                    }return false;
                case "SCH_713e":case "TIME_716e3":case "TLC_439e2":case "CAP_404e": {
                    var tax=Actor();tax.CancelEndOfTurnExpiry();
                    card.Power.Aura.Activate(tax);Done("opponent_turn_tax_and_expiry",tax);return true;
                }
                case "BE_009t1e": {
                    if(target is not Entities.Controller caster||source?.Card.Id!="BE_009"
                        ||source.Controller!=caster||caster!=g.CurrentPlayer||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)==0
                        ||row.Tag((GameTag)1284)!=132547)return false;
                    var effect=Actor();
                    effect[RepeatRules.Charge]=1;
                    effect.ExpireAtEndOfTurn();
                    Done("yogg_next_spell_this_turn",effect);
                    return true;
                }
                case "EDR_464e2": {
                    const int tyrande = CardSets.Client.Sets.Tyrande.DbfId;
                    int creator = row.Tag(GameTag.CREATOR);
                    if (target is not Entities.Controller owner || source?.Id != creator
                        || source.Controller != owner || card == null || !rows.TryGetValue(creator, out var origin)
                        || (source.Card.AssetId != tyrande && origin.Tag((GameTag)4572) != tyrande
                            && origin.Tag((GameTag)4573) != tyrande)
                        || (row.Tag((GameTag)1284) != tyrande && row.Tag((GameTag)1284) != source.Card.AssetId)
                        || n is <0 or >3)
                    {
                        report.Limitations.Add($"repeat_charge_missing:{row.Id}");
                        return true;
                    }
                    // Native script data counts completed charges. The engine stores remaining ones.
                    int remaining = 3 - n;
                    if (remaining == 0)
                    {
                        Done("spent_tyrande_repeat_marker");
                        return true;
                    }
                    var effect = Actor();
                    effect[GameTag.TAG_SCRIPT_DATA_NUM_1] = remaining;
                    effect[RepeatRules.Charge] = 1;
                    Done("remaining_repeat_charges", effect);
                    return true;
                }
                case "BE_337e2": {
                    // Native format has one actor per unconsumed school, SDN1 is the school enum.
                    if(n<1||n>7){report.Limitations.Add($"repeat_school_missing:{row.Id}");return true;}
                    var effect=Actor();effect[RepeatRules.Charge]=1;effect[RepeatRules.SchoolMask]=1<<n;
                    Done("remaining_school_repeat",effect);return true;
                }
                case "BE_337e": {
                    if (target is not Spell held || held.Zone != held.Controller.HandZone
                        || !rows.TryGetValue(row.Tag(GameTag.CREATOR), out var watcher)
                        || watcher.CardId != "BE_337e2" || watcher.Tag(GameTag.ZONE) != 1
                        || watcher.Tag(GameTag.ATTACHED) != held.Controller.Id
                        || watcher.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1) != held.Card[GameTag.SPELL_SCHOOL]
                        || row.Tag((GameTag)1284) != 131039 || watcher.Tag((GameTag)1284) != 131010
                        || !rows.TryGetValue(watcher.Tag(GameTag.CREATOR), out var caster) || caster.CardId != "BE_337")
                        return false;
                    Done("derived_school_repeat_hand_badge");
                    return true;
                }
                case "BE_221e":case "BE_222e":case "BE_223e": {
                    var effect=Actor();effect[RepeatRules.Payload]=1;Done("next_shadow_spell_payload",effect);return true;
                }
                case "BE_221e1": {
                    if (target is not IPlayable held || held.Zone!=held.Controller.HandZone
                        || !rows.TryGetValue(row.Tag(GameTag.CREATOR), out var watcher)
                        || watcher.Tag(GameTag.ATTACHED)!=held.Controller.Id || watcher.Tag(GameTag.ZONE)!=1
                        || !(watcher.CardId=="BE_221e" && row.Tag((GameTag)1284)==130556
                            || watcher.CardId=="BE_223e" && row.Tag((GameTag)1284)==130718))
                        return false;
                    Done("derived_shadow_payload_hand_badge");
                    return true;
                }
                case "BE_801e": {
                    if (target is not Spell drawn || drawn.Zone != drawn.Controller.HandZone
                        || drawn.Card[GameTag.SPELL_SCHOOL] != 4 || source?.Card.Id != "BE_801"
                        || source.Id != row.Tag(GameTag.CREATOR) || source.Controller != drawn.Controller
                        || row.Tag((GameTag)1284) != source.Card.AssetId || card == null) return false;
                    RepeatRules.Mark(drawn, source, "BE_801e");
                    Done("observed_efflorescence_repeat", drawn.AppliedEnchantments.Last(e => e.Card.Id == row.CardId));
                    return true;
                }
                case "BE_257e": {
                    if(!entities.TryGetValue(n,out var held)||held is not IPlayable handCard) {
                        report.Limitations.Add($"thaw_hand_link_missing:{row.Id}:{n}");return true;
                    }
                    if(handCard.Zone!=handCard.Controller.HandZone){Done("thaw_link_no_longer_in_hand");return true;}
                    Generic.AddEnchantmentBlock(g,card,source,handCard);
                    Done("thaw_linked_hand_trigger",handCard.AppliedEnchantments.Last(e=>e.Card.Id==card.Id));return true;
                }
                case "JAIL_122e5": {
                    // Retail SDN1 points to the played Millhouse entity; our actor stores one
                    // summon per granted effect. Never interpret that entity ID as a repeat count.
                    if(n!=row.Tag(GameTag.CREATOR)){report.Limitations.Add($"manastorm_source_link_unresolved:{row.Id}");return true;}
                    var actor=Actor();actor[GameTag.TAG_SCRIPT_DATA_NUM_1]=1;
                    card.Power.Trigger.Activate(actor);Done("manastorm_after_spell_trigger",actor);return true;
                }
                case "TIME_606e": {
                    if(source.OngoingEffect is SabberStoneCore.Auras.ConditionalHeroPowerCostAura) {
                        Done("derived_hero_power_cost_aura");return true;
                    }
                    return false;
                }
                case "JAIL_509e": {
                    if(n2==0){Done("overdraw_hook_empty_queue",Actor());return true;}
                    if(row.RetainedEntities==null||row.RetainedEntities.Length!=n2) {
                        report.Limitations.Add($"retained_overdraw_membership_missing:{row.Id}:{n2}");return true;
                    }
                    return RestoreRetained(126701,"retained_overdraw");
                }
                case "JAIL_719e2":return RestoreRetained(1,"void_queue");
                case "TLC_603e3": {
                    if(!entities.ContainsKey(n)){report.Limitations.Add($"draw_discard_link_missing:{row.Id}:{n}");return true;}
                    Generic.AddEnchantmentBlock(g,Cards.FromId("TLC_603e"),source,target,n);
                    Done("drawn_entity_deathrattle_link",target.AppliedEnchantments.Last(e=>e.Card.Id=="TLC_603e"));return true;
                }
                case "JAIL_887t2e": {
                    int linked=row.Tag((GameTag)2655);
                    if(!entities.TryGetValue(linked,out var retained)||retained.Card==null) {
                        report.Limitations.Add($"discard_payload_identity_missing:{row.Id}:{linked}");return true;
                    }
                    PayloadRules.StoreCard(target,126497,retained.Card);Done("retained_discard_definition");return true;
                }
                case "EDR_950e": {
                    if(target is not Playable heldCard||heldCard.Zone?.Type is not (Enums.Zone.HAND or Enums.Zone.PLAY)
                        ||source.Card.Id!="EDR_950"||source.Controller!=heldCard.Controller)return false;
                    var discount=Actor();discount.ExpireAtEndOfTurn();
                    CostRules.AddModifier(heldCard,Enchants.EffectOperator.SUB,1,g.Turn,discount.Id);
                    Done("lookout_draw_discount_current_turn",discount);return true;
                }
                case "SCH_158e2":
                    // The controller's Illidari Studies aura already supplies its hand child.
                    if(rows.TryGetValue(row.Tag(GameTag.CREATOR),out var outcastAura)&&outcastAura.CardId=="YOP_001e") {
                        Done("derived_outcast_discount_marker");return true;
                    }
                    return false;
                case "BE_EVENT_100e": case "BE_EVENT_101e": {
                    if(target is not Entities.Controller || row.Tag(GameTag.TAG_ONE_TURN_EFFECT)==0) return false;
                    var restriction=Actor();restriction.ExpireAtEndOfTurn();
                    Done("arrival_current_turn_restriction",restriction);return true;
                }
                case "GBL_001e" when target.Zone?.Type == Enums.Zone.SETASIDE:
                case "VAN_GBL_001e" when target.Zone?.Type == Enums.Zone.SETASIDE: {
                    // Retained/copied entities preserve two independent links, one for the card
                    // and one for its price. The copied card's creator need not be the discount source.
                    var copiedFrom = (GameTag)1565;
                    bool alakir = row.CardId == "VAN_GBL_001e";
                    if (target is not Minion held || source == null || held.Controller != source.Controller
                        || source.Card.Id != (alakir ? "CATA_153" : "CATA_190h")
                        || row.Tag(GameTag.CREATOR_DBID) != (alakir ? 125442 : 125467)
                        || row.Tag(GameTag.CREATOR) != source.Id || row.Tag(GameTag.ZONE) != 1
                        || row.Tag(GameTag.CONTROLLER) != source.Controller.PlayerId || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0
                        || !rows.TryGetValue(held.Id, out var saved) || saved.Tag(GameTag.COST) != 1
                        || saved.Tag(GameTag.LAST_AFFECTED_BY) != source.Id
                        || !rows.TryGetValue(saved.Tag(GameTag.CREATOR), out var keeper)
                        || keeper.Tag(GameTag.CONTROLLER) != held.Controller.PlayerId
                        || (keeper.CardId, saved.Tag(GameTag.CREATOR_DBID)) is not
                            (("JAIL_509e", 126701) or ("TLC_515", 117697) or ("JAIL_890", 127155))
                        || !rows.TryGetValue(saved.Tag(copiedFrom), out var prior)
                        || !rows.TryGetValue(row.Tag(copiedFrom), out var priorPrice)
                        || prior.Id == held.Id || priorPrice.Id == row.Id
                        || prior.Tag(GameTag.CONTROLLER) != held.Controller.PlayerId
                        || priorPrice.Tag(GameTag.CONTROLLER) != held.Controller.PlayerId) return false;
                    // A deck copy can have two intentionally opaque parents. They are not
                    // proof of identity and are never populated from the held copy.
                    bool opaqueDeckPair = keeper.CardId == "TLC_515" && string.IsNullOrEmpty(prior.CardId)
                        && string.IsNullOrEmpty(priorPrice.CardId) && prior.Tag(GameTag.ZONE) == 2
                        && prior.Tag(GameTag.DISPLAYED_CREATOR) == source.Id && priorPrice.Tag(GameTag.ZONE) == 1;
                    // The retained card and its own price are both public. Its parent price
                    // can still be masked while both cards are in SETASIDE. Never infer the
                    // parent's identity or modifier from that child.
                    bool opaqueRetainedPrice = !alakir && keeper.CardId == "JAIL_509e"
                        && keeper.Tag(GameTag.ATTACHED) == held.Controller.Id && keeper.Tag(GameTag.ZONE) == 1
                        && saved.Tag(GameTag.ZONE) == 6 && !saved.Hidden && !row.Hidden
                        && (prior.Tag(GameTag.ZONE) == 6 || prior.Tag(GameTag.ZONE) == 3
                            && prior.Tag(GameTag.ZONE_POSITION) is >= 1 and <= 10)
                        && prior.CardId == saved.CardId
                        && prior.Tag(GameTag.COST) == 1 && prior.Tag(GameTag.CARDTYPE) == (int)CardType.MINION
                        && priorPrice.Hidden && string.IsNullOrEmpty(priorPrice.CardId)
                        && priorPrice.Tag(GameTag.ZONE) == 1 && priorPrice.Tag(GameTag.ATTACHED) == 0
                        && priorPrice.Tag(GameTag.CREATOR) == 0 && priorPrice.Tag(GameTag.CREATOR_DBID) == 0
                        && prior.Id != priorPrice.Id && prior.Id != row.Id && priorPrice.Id != held.Id;
                    if (!opaqueDeckPair && !opaqueRetainedPrice && (prior.CardId != saved.CardId || priorPrice.CardId != row.CardId
                        || priorPrice.Tag(GameTag.ATTACHED) != prior.Id || priorPrice.Tag(GameTag.CREATOR) != source.Id
                        || priorPrice.Tag(GameTag.CREATOR_DBID) != row.Tag(GameTag.CREATOR_DBID))) return false;
                    var price = Actor(Cards.FromId("GBL_001e"));
                    price[GameTag.CREATOR_DBID] = row.Tag(GameTag.CREATOR_DBID);
                    CostRules.AddModifier(held, Enchants.EffectOperator.SET, 1, enchantmentId: price.Id);
                    Done("copied_setaside_generated_price", price);
                    return true;
                }
                case "VAN_GBL_001e": {
                    const int alakirRecipe = 125442;
                    if (target is not Minion generated || generated.Zone != generated.Controller.HandZone
                        || source == null || generated.Controller != source.Controller
                        || row.Tag((GameTag)1284) != alakirRecipe || row.Tag(GameTag.CREATOR) != source.Id
                        || !rows.TryGetValue(generated.Id, out var generatedRow)
                        || generatedRow.Tag(GameTag.CREATOR) != source.Id
                        || source.Card.Id != "CATA_153" && generatedRow.Tag((GameTag)1284) != alakirRecipe)
                        return false;
                    var price = Actor(Cards.FromId("GBL_001e"));
                    price[(GameTag)1284] = alakirRecipe;
                    CostRules.AddModifier(generated, Enchants.EffectOperator.SET, 1, enchantmentId: price.Id);
                    Done("recorded_alakir_generated_price", price);
                    return true;
                }
                case "GBL_006e": {
                    if (source is Minion shokk && shokk.Card.Id == "TLC_830t" && shokk.Id == row.Tag(GameTag.CREATOR)
                        && row.Tag(GameTag.CREATOR_DBID) == 117673 && row.Tag(GameTag.ZONE) == 1
                        && row.Tag(GameTag.CONTROLLER) == shokk.Controller.PlayerId && row.Tag(GameTag.TAG_ONE_TURN_EFFECT) == 0
                        && target is Minion beastChoice && beastChoice.Controller == shokk.Controller
                        && beastChoice.Zone == shokk.Controller.HandZone && beastChoice.Card.IsRace(Race.BEAST)
                        && beastChoice.Card.ATK is 8 or 6 or 4 && rows.TryGetValue(beastChoice.Id, out var picked)
                        && picked.Tag(GameTag.CREATOR) == shokk.Id && picked.Tag(GameTag.CREATOR_DBID) == 117673
                        && !picked.Hidden && picked.CardId == beastChoice.Card.Id && card?.AssetId == 53195)
                    {
                        Done("shokk_discovered_beast_cost_two", CardSets.Client.Sets.ShokkJungleTyrant.AttachPrice(beastChoice, shokk));
                        return true;
                    }
                    if (source is not Spell nab || nab.Card.Id != "JAIL_225" || row.Tag(GameTag.CREATOR) != nab.Id
                        || row.Tag(GameTag.CREATOR_DBID) != nab.Card.AssetId || row.Tag(GameTag.ZONE) != 1
                        || row.Tag(GameTag.CONTROLLER) != nab.Controller.PlayerId || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0
                        || target is not Minion copy || copy.Controller != nab.Controller
                        || copy.Zone?.Type is not (Enums.Zone.DECK or Enums.Zone.HAND)
                        || !rows.TryGetValue(copy.Id, out var copyRow) || copyRow.Tag(GameTag.CREATOR) != nab.Id
                        || copyRow.Tag(GameTag.CREATOR_DBID) != nab.Card.AssetId
                        || copyRow.CardId != copy.Card.Id || card?.AssetId != 53195) return false;
                    Done("nab_copy_cost_two", CardSets.Client.Sets.Nab.AttachPrice(copy, nab));
                    return true;
                }
                case "GBL_001e":case "GBL_009e": {
                    bool deathwing=row.CardId=="GBL_001e";
                    if (deathwing && source is Spell relic && relic.Card.Id == "TLC_334"
                        && target is Spell chosen && chosen.Zone == relic.Controller.HandZone
                        && row.Tag(GameTag.CREATOR) == relic.Id && row.Tag(GameTag.CREATOR_DBID) == relic.Card.AssetId
                        && row.Tag(GameTag.CONTROLLER) == relic.Controller.PlayerId && row.Tag(GameTag.ZONE) == 1
                        && row.Tag(GameTag.TAG_ONE_TURN_EFFECT) == 0 && rows.TryGetValue(chosen.Id, out var choice)
                        && choice.Tag(GameTag.CREATOR) == relic.Id && choice.Tag(GameTag.CREATOR_DBID) == relic.Card.AssetId) {
                        Done("relic_of_kings_one_cost_spell", CardSets.Client.Sets.RelicOfKings.AttachPrice(chosen, relic));
                        return true;
                    }
                    if (deathwing && source.Card.Id=="JAIL_448" && source.Id==row.Tag(GameTag.CREATOR)
                        && row.Tag((GameTag)1284)==126482 && target is Minion reduce
                        && reduce.Zone?.Type is (Enums.Zone.HAND or Enums.Zone.DECK)) {
                        Done("karov_set_cost_until_play",CardSets.Client.Sets.KarovtheBroken.AttachOneCost(reduce,source));
                        return true;
                    }
                    if(target is not Playable priced||target.Card.Type!=CardType.MINION
                        ||source.Id!=row.Tag(GameTag.CREATOR)
                        ||(deathwing?source.Card.Id is not ("CATA_190h" or "CATA_140"):source.Card.Id is not ("TLC_432" or "BE_722"))
                        ||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)!=0
                        ||priced.Zone?.Type is not (Enums.Zone.HAND or Enums.Zone.DECK))return false;
                    var layer=Actor();
                    if(row.Tag((GameTag)1284)>0)layer[(GameTag)1284]=row.Tag((GameTag)1284);
                    CostRules.AddModifier(priced,Enchants.EffectOperator.SET,deathwing?1:0,enchantmentId:layer.Id);
                    Done("recorded_set_cost_attachment",layer);return true;
                }
                case "GBL_004e": {
                    if (target is Spell generated && source?.Card.Id == "CATA_474"
                        && source.Controller == generated.Controller && row.Tag((GameTag)1284) == 123112
                        && row.Tag(GameTag.TAG_ONE_TURN_EFFECT) == 0) {
                        Done("spearheart_sentry_generated_spell_discount",
                            CardSets.Client.Sets.SpearheartSentry.AttachDiscount(generated, source));
                        return true;
                    }
                    if(target is Playable frozenDraw&&frozenDraw.Zone==frozenDraw.Controller.HandZone
                        &&source.Controller==frozenDraw.Controller&&CardSets.Client.Sets.FetidDevourer.IsForm(source.Card.Id)
                        &&source.Card[GameTag.COST_FROST]>0&&row.Tag((GameTag)1284)==source.Card.AssetId) {
                        Done("fetid_devourer_draw_discount",CardSets.Client.Sets.FetidDevourer.AttachDrawDiscount(frozenDraw,source));
                        return true;
                    }
                    if(target is not Playable beast||beast.Zone!=beast.Controller.HandZone
                        ||beast.Card.Id!="ICC_828t"||source?.Card.Id!="TLC_EVENT_400"
                        ||source.Controller!=beast.Controller||row.Tag((GameTag)1284)!=120648)return false;
                    Done("storm_zombeast_play_discount",CardSets.Client.BuildABeast.AttachStormDiscount(beast,source));
                    return true;
                }
                case "ICC_828e":
                    // A native component marker describes part of the already-composed definition.
                    if(target.Card.Id=="ICC_828t"&&source==target
                        &&(row.Tag((GameTag)1284)==target.Card[GameTag.MODULAR_ENTITY_PART_1]
                           ||row.Tag((GameTag)1284)==target.Card[GameTag.MODULAR_ENTITY_PART_2])) {
                        Done("storm_zombeast_composed_marker");
                        return true;
                    }
                    return false;
                case "CATA_570e": {
                    if(target is not Playable discounted||source?.Card.Id!="CATA_570"
                        ||card==null||n is <1 or >10||row.Tag((GameTag)1284)!=123006)return false;
                    var layer=Actor();
                    CostRules.AddModifier(discounted,Enchants.EffectOperator.SUB,n,enchantmentId:layer.Id);
                    Done("morchok_remaining_drawn_discount",layer);
                    return true;
                }
                case "GBL_005e": {
                    if (target is not Minion returned || returned.Zone != returned.Controller.HandZone
                        || source?.Card.Id != "CORE_EX1_611" || source.Id != row.Tag(GameTag.CREATOR)
                        || source.Controller != returned.Controller.Opponent || row.Tag(GameTag.CONTROLLER) != source.Controller.PlayerId
                        || row.Tag((GameTag)1284) != 69604 || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 0 || card == null)
                        return false;
                    var trapCost = Actor();
                    trapCost[(GameTag)1284] = 69604;
                    CostRules.AddModifier(returned, Enchants.EffectOperator.ADD, 2, enchantmentId: trapCost.Id);
                    Done("freezing_trap_return_cost", trapCost);
                    return true;
                }
                case "TLC_823e1": {
                    if (target is not Controller owner || source is not Spell spell || spell.Card.Id != "TLC_823"
                        || spell.Controller != owner || row.Tag(GameTag.CREATOR) != spell.Id
                        || row.Tag(GameTag.CREATOR_DBID) != spell.Card.AssetId || row.Tag(GameTag.CONTROLLER) != owner.PlayerId
                        || row.Tag(GameTag.ZONE) != 1 || row.Tag(GameTag.TAG_ONE_TURN_EFFECT) != 1
                        || card?.Power?.Aura == null || card.Power.Trigger == null) return false;
                    Generic.AddEnchantmentBlock(g, card, spell, owner);
                    Done("cower_in_fear_next_beast", owner.AppliedEnchantments.Last(e => e.Card.Id == row.CardId));
                    return true;
                }
                case "GBL_002e": case "GBL_003e": {
                    if(target is not Playable discounted||card==null||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)!=0)return false;
                    if (row.CardId == "GBL_002e" && row.Tag(GameTag.CREATOR_DBID) == 118270) {
                        // The live parent is the only source of -2. Reinstalling its child
                        // as a permanent scalar would keep it beyond the first Beast.
                        if (discounted is not Minion beast || beast.Zone != beast.Controller.HandZone
                            || !beast.IsRace(Race.BEAST) || row.Tag(GameTag.CONTROLLER) != beast.Controller.PlayerId
                            || !rows.TryGetValue(row.Tag(GameTag.CREATOR), out var aura)
                            || aura.CardId != "TLC_823e1" || aura.Tag(GameTag.ZONE) != 1
                            || aura.Tag(GameTag.CREATOR_DBID) != 117580 || aura.Tag(GameTag.ATTACHED) != beast.Controller.Id
                            || aura.Tag(GameTag.CONTROLLER) != beast.Controller.PlayerId) return false;
                        Done("cower_in_fear_aura_owned_discount");
                        return true;
                    }
                    if(row.CardId=="GBL_002e"&&source?.Card.Id=="EDR_270"
                        &&row.Tag((GameTag)1284)==115080&&discounted.Card.Type==CardType.SPELL
                        &&discounted.Zone==discounted.Controller.HandZone&&source.Controller==discounted.Controller) {
                        var discount=Cards.FromId("EDR_270e");
                        var hornLayer=Enchantment.GetInstance(discounted.Controller,source,discounted,discount);
                        discount.Power.Enchant.ActivateTo(discounted);
                        Done("horn_of_plenty_persistent_discount",hornLayer);
                        return true;
                    }
                    var layer=Actor();
                    if (row.Tag((GameTag)1284)>0) layer[(GameTag)1284]=row.Tag((GameTag)1284);
                    // The corresponding Dark Gift enchant already carries this discount.
                    if (row.CardId == "GBL_002e" && source?.Card.Id == "EDR_100t2"
                        && source.Id == row.Tag(GameTag.CREATOR) && row.Tag((GameTag)1284) == 113798
                        && source.Controller == discounted.Controller
                        && rows.Values.Count(gift => gift.CardId == "EDR_100t2e"
                            && gift.Tag(GameTag.ZONE) == 1 && gift.Tag(GameTag.ATTACHED) == row.Tag(GameTag.ATTACHED)
                            && gift.Tag(GameTag.CREATOR) == source.Id && gift.Tag((GameTag)1284) == 113798
                            && gift.Tag(GameTag.CONTROLLER) == row.Tag(GameTag.CONTROLLER)) == 1)
                    {
                        Done("derived_dark_gift_discount_marker",layer);
                        return true;
                    }
                    CostRules.AddModifier(discounted,Enchants.EffectOperator.ADD,row.CardId=="GBL_002e"?-2:-1,
                        enchantmentId:layer.Id);
                    Done("persistent_native_cost_layer",layer);return true;
                }
                case "TLC_467e": {
                    if (target is not Spell spell || spell.Zone != spell.Controller.HandZone
                        || spell.Card[GameTag.SPELL_SCHOOL] != 7 || source?.Id != row.Tag(GameTag.CREATOR)
                        || source.Card.Id != "TLC_467" || source.Controller != spell.Controller
                        || card == null || row.Tag((GameTag)1284) != 118277) return false;
                    var payment = Actor();
                    CostRules.AddPaymentOverride(spell, Costs.CostPaymentKind.Health, enchantmentId: payment.Id);
                    Done("whispering_stone_fel_spell_health_payment", payment);
                    return true;
                }
                case "CATA_155e2": {
                    if(target is not Playable minionCard||target.Zone?.Type is not (Enums.Zone.HAND or Enums.Zone.PLAY)
                        ||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)==0)return false;
                    var payment=Actor();payment.ExpireAtEndOfTurn();
                    if(target.Zone?.Type==Enums.Zone.HAND)
                        CostRules.AddPaymentOverride(minionCard,Costs.CostPaymentKind.Health,g.Turn,payment.Id);
                    Done("onyxia_current_turn_health_payment",payment);return true;
                }
                case "TIME_615e": {
                    if(target is not Playable bloodCost||bloodCost.Zone!=bloodCost.Controller.HandZone
                        ||source?.Card.Id!="TIME_615"||source.Controller!=bloodCost.Controller
                        ||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)==0||row.Tag((GameTag)1284)!=121014)return false;
                    var payment=Actor();
                    payment.ExpireAtEndOfTurn();
                    CostRules.AddPaymentOverride(bloodCost,Costs.CostPaymentKind.Health,g.Turn,payment.Id);
                    Done("forgotten_millennium_current_turn_health_payment",payment);
                    return true;
                }
                case "TIME_706e3": {
                    if (target is not Controller owner || source?.Card.Id != "TIME_706" || source.Controller != owner
                        || source.Id != row.Tag(GameTag.CREATOR) || row.Tag((GameTag)1284) != 120774
                        || row.Tag(GameTag.ZONE) != 1 || row.Tag(GameTag.CONTROLLER) != owner.PlayerId || card == null)
                        return false;
                    if (row.RetainedEntities == null || row.RetainedEntities.Length > owner.HandZone.Capacity
                        || row.RetainedEntities.Distinct().Count() != row.RetainedEntities.Length
                        || row.RetainedEntities.Any(id => id == source.Id || !entities.TryGetValue(id, out var original)
                            || original is not IPlayable playable || playable is Unknown || playable.Controller != owner
                            || playable.Zone != owner.SetasideZone))
                    {
                        report.Limitations.Add($"fins_retained_originals_unverified:{row.Id}");
                        return true;
                    }
                    var escrow = Actor();
                    TemporaryRules.RestoreFinsEscrow(escrow, row.RetainedEntities.Select(id => (IPlayable)entities[id]).ToArray());
                    Done("fins_saved_hand", escrow);
                    return true;
                }
                case "TIME_706e2": {
                    if (target is not IPlayable copy || source?.Card.Id != "TIME_706" || source.Controller != copy.Controller
                        || source.Id != row.Tag(GameTag.CREATOR) || row.Tag((GameTag)1284) != 120774
                        || row.Tag(GameTag.ZONE) != 1 || row.Tag(GameTag.CONTROLLER) != copy.Controller.PlayerId
                        || row.Tag((GameTag)1745) != 1 || !rows.TryGetValue(copy.Id, out var body)
                        || body.Tag(GameTag.CREATOR) != source.Id || body.Tag((GameTag)1284) != 120774)
                        return false;
                    var escrow = copy.Controller.AppliedEnchantments?.FirstOrDefault(e => e.Card.Id == "TIME_706e3" && e.Creator == source);
                    if (escrow == null) return false;
                    if (copy.Zone == copy.Controller.HandZone)
                        TemporaryRules.RestoreFinsCopy(copy, escrow);
                    Done("fins_copy_marker");
                    return true;
                }
                case "TIME_050e":
                    if(target is not Minion hourglass||hourglass!=source||hourglass.Card.Id!="TIME_050"
                        ||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)!=0)return false;
                    // The native totals are hydrated once; this actor records the already applied swap.
                    Done("hourglass_materialized_swap",Actor());return true;
                case "TIME_063e1":
                case "BT_737e":
                case "JAIL_997e3":
                case "JAIL_850e":
                case "EDR_416te":
                case "EDR_979e":
                case "TIME_046e":
                case "TIME_058e":
                case "EDR_840t1e": case "EDR_840t1e1": case "EDR_840t2e1": {
                    if(target is not Minion sleeping||!sleeping.IsDormant)return false;
                    if(row.CardId=="JAIL_850e") {
                        if(source?.Card.Id!="JAIL_850")return false;
                    } else if(row.CardId=="JAIL_997e3") {
                        if(source?.Card.Id!="JAIL_997"||source.Id!=row.Tag(GameTag.CREATOR))return false;
                    } else if(row.CardId=="TIME_058e") {
                        if(source?.Card.Id!="TIME_058"||source.Controller!=sleeping.Controller
                            ||row.Tag((GameTag)1284)!=120964)return false;
                    } else if(row.CardId!="TIME_046e"&&sleeping.Card.Dormant?.ConditionId!=row.CardId)return false;
                    // Native 451 is total duration, 453 is completed owner-turn ticks.
                    int remaining=row.Tag((GameTag)451)-row.Tag((GameTag)453);
                    if(remaining<1){report.Limitations.Add($"dormant_timer_unresolved:{row.Id}");return true;}
                    var actor=Actor();DormantRules.RestoreObserved(sleeping,actor,remaining);
                    Done("dormant_timer_and_wake_state",actor);return true;
                }
                case "EDR_489e1": {
                    if (target is not Entities.Controller paymentOwner || source?.Card.Id != "EDR_489"
                        || source.Controller != paymentOwner || source.Id != row.Tag(GameTag.CREATOR)
                        || row.Tag(GameTag.CONTROLLER) != paymentOwner.PlayerId
                        || row.Tag(GameTag.ZONE) != 1 || row.Tag((GameTag)1284) != 115203
                        || card?.AssetId != 116678) return false;
                    Done("agamaggan_pending_health_payment", Actor());
                    return true;
                }
                case "TLC_253e2": {
                    int layers = row.Tag((GameTag)1556);
                    int listenerId = row.Tag(GameTag.CREATOR);
                    if (layers <= 1 || layers > 64 || target is not Minion ogre || ogre.Card.Id != "TLC_253"
                        || source?.Controller != ogre.Controller || row.Tag((GameTag)1284) != 126033
                        || row.Tag(GameTag.ZONE) != 1 || row.Tag(GameTag.CONTROLLER) != ogre.Controller.PlayerId
                        || !rows.TryGetValue(listenerId, out var listenerRow) || listenerRow.CardId != "TLC_253e1"
                        || listenerRow.Tag((GameTag)1284) != 118254
                        || listenerRow.Tag(GameTag.ATTACHED) != row.Tag(GameTag.ATTACHED)
                        || card?.Power?.Enchant == null) return false;
                    Enchantment layer = null;
                    for (int i = 0; i < layers; i++) {
                        Generic.AddEnchantmentBlock(g, card, source, ogre);
                        layer = ogre.AppliedEnchantments.Last(e => e.Card.Id == row.CardId);
                    }
                    Done("petrified_ogre_coalesced_buff", layer);
                    return true;
                }
                case "TLC_253e":
                case "TLC_253e1": {
                    if (target is not Minion ogre || source != ogre || !ogre.IsDormant
                        || ogre.IsSilenced || ogre.Zone != ogre.Controller.BoardZone
                        || row.Tag((GameTag)1284) != 118254 || card == null) return false;
                    var definition = ogre.Card.Dormant;
                    if (row.CardId == definition?.ConditionId && definition.Turns == null) {
                        var condition = Actor();
                        DormantRules.RestoreObservedCondition(ogre, condition);
                        Done("petrified_ogre_wake_condition", condition);
                        return true;
                    }
                    if (row.CardId != definition?.WhileDormantId || card.Power?.Trigger == null) return false;
                    var dormantListener = Actor();
                    DormantRules.RestoreObservedListener(ogre, dormantListener);
                    Done("petrified_ogre_turn_start", dormantListener);
                    return true;
                }
                case "TIME_063e2":case "EDR_979e2": {
                    if(target is not Minion sleeping||source!=sleeping||sleeping.Card.Dormant?.WhileDormantId!=row.CardId
                        ||!sleeping.IsDormant||sleeping.IsSilenced)return false;
                    var listener=Actor();DormantRules.RestoreObservedListener(sleeping,listener);
                    Done("recorded_while_dormant_trigger",listener);return true;
                }
            }
            return false;

            bool RestoreRetained(int key,string kind) {
                if(row.RetainedEntities==null){report.Limitations.Add($"{kind}_membership_missing:{row.Id}");return true;}
                if(row.RetainedEntities.Any(id=>!entities.TryGetValue(id,out var e)||e is not IPlayable||e.Card==null||e.Zone?.Type!=Enums.Zone.SETASIDE)) {
                    report.Limitations.Add($"{kind}_hidden_identity_missing:{row.Id}");return true;
                }
                var ledger=Actor();int order=0;
                foreach(int id in row.RetainedEntities) {
                    var retained=(IPlayable)entities[id];retained.Zone.Remove(retained);
                    PayloadRules.Retain(ledger,key,retained);retained[PayloadRules.Value]=++order;
                    ledger.Controller.SetasideZone.Add(retained);
                }
                ledger.Power.Trigger?.Activate(ledger);Done(kind+"_physical_entities",ledger);return true;
            }
        }
    }
}
