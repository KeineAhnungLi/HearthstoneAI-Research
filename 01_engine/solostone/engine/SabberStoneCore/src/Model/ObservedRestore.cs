using System;
using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Auras;
using SabberStoneCore.Config;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Loader;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Model.Zones;

namespace SabberStoneCore.Model
{
    // Hand-authored adapter from observations, not an alternate snapshot format.
    public sealed class ObservedCapturedCard { public string CardId=""; public int Upper,Lower; }
    public sealed class ObservedPrepare { public int Paid,Turn,Event; }
    public sealed class ObservedCostEnchantment { public string CardId=""; public int Source,Event; }
    public sealed class ObservedTreasureFiendPair { public int FirstCard,SecondCard,FirstMarker,SecondMarker,DepartedCard,DepartureEvent; }
    public sealed class ObservedTreasureFiendSurvivor
    {
        public int HeldCard,BurnedCard,Marker,FirstDrawEvent,HandEntryEvent,BurnDrawEvent,BurnExitEvent,MarkerEvent,FailedDrawEvent,FatigueEvent;
    }
    public sealed class ObservedEntity
    {
        public int Id;
        public string CardId = "", ImputedCardId = "";
        public bool Hidden;
        public int InitialDeckOwner;
        public int KalecDeckBuffs,KalecDeckSource;
        public ObservedPrepare ObservedPrepare;
        public int VerificationHealthPaymentSource;
        public int VerificationPreparePayment;
        public bool VerificationEliseBattlecry;
        public bool VerificationSpawnBattlecry;
        public bool VerificationRafaamFamily;
        public bool VerificationWarchiefPowered;
        public bool VerificationMindflayerPowered;
        public int VerificationGhuunBudget;
        public int VerificationAmalgamCount;
        public ObservedCostEnchantment[] ObservedCostEnchantments;
        public ObservedTreasureFiendPair[] ObservedTreasureFiendPairs;
        public ObservedTreasureFiendSurvivor[] ObservedTreasureFiendSurvivors;
        public ObservedCapturedCard[] SlimeCapturedCards;
        public int InheritedDeckOwner;
        public int RuleDeckOwner => InitialDeckOwner!=0?InitialDeckOwner:InheritedDeckOwner;
        public int BoardEntryTurn=-1;
        public int VerificationEnteredPlayEvent=-1;
        public int LastOldGodAbilityTurn=-1;
        public int AttachmentOwnerTurns=-1;
        public bool ObservedBroxigarVanished;
        public bool VerificationTemporaryHand;
        public int[] RetainedEntities;
        public bool VerificationOpaqueDeck;
        public int VerificationDeckBottomRank;
        public int VerificationMapSelectedProxy;
        public int VerificationSpellweaverExpiry;
        public Dictionary<GameTag,int> Tags = new Dictionary<GameTag,int>();
        public Dictionary<GameTag,int> DefinitionTags = new Dictionary<GameTag,int>();
        public Dictionary<GameTag,int> DormantCachedTags = new Dictionary<GameTag,int>();
        public int Tag(GameTag tag, int fallback=0) => Tags.TryGetValue(tag,out int n) ? n : DefinitionTags.TryGetValue(tag,out n) ? n : fallback;
    }
    public sealed class ObservedRestoreResult
    {
        public Game Game;
        public readonly List<string> Limitations = new List<string>();
        public readonly List<string> Restored = new List<string>();
        public readonly Dictionary<int,int> EntityMap = new Dictionary<int,int>();
        public readonly List<int> ImputedEntities = new List<int>();
    }
    public sealed class ObservedTurn
    {
        public int Event,Turn,Controller,TurnsTaken,Health,MaxHealth,Armor,Hand,Deck,Board,
            OpposingHealth,OpposingArmor,BaseMana,OpposingBaseMana;
    }
    public sealed class ObservedDeckEvidence
    {
        public int Player;
        public string[] Cards=Array.Empty<string>();
        public bool Complete;
    }
    public sealed class ObservedChoice
    {
        public int Source,Player,Event;
        public int[] Offered=Array.Empty<int>(),Selected=Array.Empty<int>();
    }
    public sealed partial class HistoryFacts
    {
        internal void RestoreObservedInitial(IEnumerable<KeyValuePair<int,int>> entries)
        {
            _initial=entries.ToDictionary(p=>p.Key,p=>p.Value);_initialFrozen=true;
        }
    }
    public partial class Game
    {
        /// <summary>Restore a quiet observed boundary, explicitly reporting absent rule state.
        /// This never runs Battlecries or replays summon/hand-entry actions.</summary>
        internal const GameTag ObservedDeckCthun = (GameTag)31269;
        internal const GameTag ObservedDeckTenCosts = (GameTag)31270;
        public static ObservedRestoreResult RestoreObserved(IReadOnlyList<ObservedEntity> rows,
            int currentPlayer, int turn, int seed, OfflinePoolManifest pools, IReadOnlyList<ObservedTurn> turns=null,
            IReadOnlyList<ObservedChoice> choices=null, ObservedRuleHistory history=null,int initialVerifiedPlayer=0,
            IReadOnlyList<ObservedDeckEvidence> startingDecks=null,bool verificationFixture=false)
        {
            var report = new ObservedRestoreResult();
            var g = new Game(new GameConfig { History=true, Logging=false, RandomSeed=seed,
                Shuffle=false, SkipMulligan=true, ReplayPools=pools, EnableCorpses=true }, setupHeroes:false);
            g.ReplayDrivesAutonomousTurns=verificationFixture;
            g.HydratingObservedState=true;
            report.Game=g; g.OfflinePools=pools; g.CurrentPlayer=currentPlayer==2?g.Player2:g.Player1;
            g.FirstPlayer=turns?.FirstOrDefault(t=>t.Turn==1)?.Controller==3?g.Player2:g.Player1; g.Turn=turn; g.State=State.RUNNING; g.Step=Step.MAIN_ACTION;
            g.NativeTags[GameTag.NEXT_STEP]=(int)Step.MAIN_END;
            g._idIndex=Math.Max(100, rows.Max(e=>e.Id)+1);
            var byId=rows.ToDictionary(e=>e.Id);
            // Restore the live counter before calculating adaptive hand costs.
            if (byId.TryGetValue(g.Id, out var observedGame)
                && observedGame.Tags.TryGetValue(GameTag.NUM_MINIONS_KILLED_THIS_TURN, out int deaths))
                g.NumMinionsKilledThisTurn = deaths;
            var entities=new Dictionary<int,IEntity> { [1]=g, [2]=g.Player1, [3]=g.Player2 };
            Card Find(string id) => string.IsNullOrEmpty(id)?null:Cards.All.FirstOrDefault(c=>c.Id==id);
            var restoredLeylines = new HashSet<int>();
            foreach(var c in new[]{g.Player1,g.Player2}) {
                if(byId.TryGetValue(c.Id,out var row)) {
                    foreach(var tag in row.Tags)c.NativeTags[tag.Key]=tag.Value;
                    if (history?.Version == 1 && history.LeylineUpgrades != null
                        && history.LeylineUpgrades.TryGetValue(c.Id, out var leyline) && leyline != null
                        && LeylineRules.RestoreObserved(c, leyline))
                        restoredLeylines.Add(c.Id);
                    // PowerHistory includes locked crystals in RESOURCES_USED at the turn boundary.
                    // Controller.RemainingMana accounts for OVERLOAD_LOCKED separately.
                    c.UsedMana=Math.Max(0,c.UsedMana-c.OverloadLocked);
                }
                c.PlayState=PlayState.PLAYING;
            }
            if(verificationFixture)
                foreach(var c in new[]{g.Player1,g.Player2}) {
                    var control=rows.Any(row=>row.CardId=="BE_009e2"&&row.Tag(GameTag.ATTACHED)==c.Id
                        &&byId.TryGetValue(row.Tag(GameTag.CREATOR),out var creator)
                        &&(creator.CardId=="BE_009"||row.Tag((GameTag)1284)==132547
                            &&row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1)==creator.Id));
                    if(control) AutonomousTurnRules.RestoreRecordedControl(c);
                }
            foreach(var evidence in startingDecks??Array.Empty<ObservedDeckEvidence>()) {
                if(evidence.Player is not (1 or 2))continue;
                var controller=evidence.Player==1?g.Player1:g.Player2;
                var known=evidence.Cards.Select(Find).Where(definition=>definition!=null).ToList();
                if(evidence.Complete&&known.Count==evidence.Cards.Length)controller.DeckCards=known;
                controller[ObservedDeckCthun]=known.Any(definition=>definition.Id=="BE_013")?1:0;
                controller[ObservedDeckTenCosts]=known.Select(definition=>definition.Cost).Distinct().Count()>=10?1:0;
                report.Restored.Add($"{controller.Id}:starting_deck_evidence:{known.Count}:{evidence.Complete}");
            }
            foreach(var row in rows.OrderBy(e=>e.Id)) {
                if(row.Id<=3)continue;
                int type=row.Tag(GameTag.CARDTYPE),owner=row.Tag(GameTag.CONTROLLER);
                if(type==6||owner<1||owner>2)continue;
                var c=owner==1?g.Player1:g.Player2;
                int observedZone=row.Tag(GameTag.ZONE);
                string id=row.Hidden&&(observedZone==2||observedZone==3
                    ||(observedZone==6||verificationFixture&&observedZone==7)&&!string.IsNullOrEmpty(row.ImputedCardId))
                    ?row.ImputedCardId:row.CardId;
                // The start-of-game reveal came before HIDE_ENTITY. The public clock
                // links the exact same deck entity. Keep its zone, position and hidden flag.
                if (verificationFixture && row.Hidden && observedZone == 2 && row.CardId == "JAIL_860"
                    && row.InitialDeckOwner == owner && type == 4
                    && rows.Any(marker => !marker.Hidden && marker.CardId == "JAIL_860e"
                        && marker.Tag(GameTag.ZONE) == 1 && marker.Tag(GameTag.CONTROLLER) == owner
                        && marker.Tag(GameTag.ATTACHED) == c.Id && marker.Tag(GameTag.CREATOR) == row.Id
                        && marker.Tag(GameTag.CREATOR_DBID) == 126045
                        && marker.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1) is >=1 and <=5))
                {
                    id = row.CardId;
                    report.Restored.Add($"{row.Id}:chef_opening_reveal_link");
                }
                var card=Find(id);
                if(card==null&&id=="SCH_713") {card=Find("CORE_SCH_713");report.Restored.Add($"{row.Id}:core_definition_alias:SCH_713");}
                if(card==null&&(id=="BE_COIN2"||id=="TSC_COIN2"||id=="BE_COIN4"||id=="CATA_COIN1")) {
                    card=Find("GAME_005");report.Restored.Add($"{row.Id}:coin_skin_alias:GAME_005");
                }
                if(card==null&&(id=="JAIL_504tt01"||id=="JAIL_504tt04")) {
                    card=Find(id=="JAIL_504tt01"?"CFM_712_t01":"CFM_712_t04");
                    if(card!=null)report.Restored.Add($"{row.Id}:jade_token_alias:{card.Id}");
                }
                // Hero cosmetics do not change the basic hero rules; class comes from the observed entity.
                if(card==null&&type==3) {
                    var heroClass=(CardClass)row.Tag(GameTag.CLASS);
                    card=Cards.All.FirstOrDefault(x=>x.Type==CardType.HERO&&x.Class==heroClass&&x.Id.Length==7&&x.Id.StartsWith("HERO_"));
                    if(card!=null)report.Restored.Add($"{row.Id}:hero_skin_alias:{card.Id}");
                }
                bool observedBasicPowerSkin = type == 10 &&
                    (row.CardId == "CS2_034_H1" && row.Tag(GameTag.CLASS) == (int)CardClass.MAGE
                    || row.CardId == "CS2_017_HS1" && row.Tag(GameTag.CLASS) == (int)CardClass.DRUID
                    || row.CardId == "CS2_049_H5" && row.Tag(GameTag.CLASS) == (int)CardClass.SHAMAN
                    || row.CardId == "CS2_056_H1" && row.Tag(GameTag.CLASS) == (int)CardClass.WARLOCK
                    || row.CardId == "CS2_102_H3" && row.Tag(GameTag.CLASS) == (int)CardClass.WARRIOR
                    || row.CardId == "DS1h_292_H3" && row.Tag(GameTag.CLASS) == (int)CardClass.HUNTER
                        && row.Tag(GameTag.CREATOR_DBID) == 60335
                        && byId.TryGetValue(row.Tag(GameTag.CREATOR), out var sylvanasSkin)
                        && sylvanasSkin.CardId == "HERO_05c" && sylvanasSkin.Tag(GameTag.CONTROLLER) == owner
                        && sylvanasSkin.Tag(GameTag.ZONE) == (int)Enums.Zone.PLAY
                        && sylvanasSkin.Tag(GameTag.HERO_POWER) == 60336);
                if(type==10&&(observedBasicPowerSkin
                    ||card==null&&row.CardId.StartsWith("HERO_",StringComparison.Ordinal)
                        &&row.Tag(GameTag.CREATOR_DBID)!=CardSets.Client.Sets.GennCursedKing.UpgradedCreatorDbfId)) {
                    var baseHero=Cards.HeroCard((CardClass)row.Tag(GameTag.CLASS));
                    card=Cards.FromAssetId(baseHero[GameTag.HERO_POWER]);
                    report.Restored.Add($"{row.Id}:hero_power_skin_alias:{card.Id}");
                }
                var tags=new EntityData();
                foreach(var tag in row.Tags)if(tag.Key!=GameTag.ATK&&tag.Key!=GameTag.HEALTH&&tag.Key!=GameTag.COST&&tag.Key!=GameTag.DAMAGE)
                    tags[tag.Key]=tag.Value;
                tags.Remove(CompositeLocationRules.ObservedEliseBattlecry);
                tags.Remove(CardSets.Client.Sets.SpawnOfCthun.ObservedBattlecry);
                tags.Remove(PrepareRules.ObservedPayment);
                tags.Remove(CardSets.Client.Sets.TimethiefRafaam.ObservedFamily);
                tags.Remove(CardSets.Client.Sets.TimethiefRafaam.ObservedRafaamPowered);
                if (verificationFixture && observedZone == 3 && c == g.CurrentPlayer
                    && (row.VerificationWarchiefPowered && card?.Id == "TIME_005t4"
                        || row.VerificationMindflayerPowered && card?.Id == "TIME_005t5"))
                    tags[CardSets.Client.Sets.TimethiefRafaam.ObservedRafaamPowered] = 1;
                tags.Remove(CardSets.Client.Sets.Ghuun.VerifiedBattlecryBudget);
                tags.Remove(CardSets.Client.Sets.OneAmalgamBand.ObservedBonusCount);
                if (verificationFixture && observedZone==3 && card?.Id=="BE_287" && row.VerificationGhuunBudget>=6)
                    tags[CardSets.Client.Sets.Ghuun.VerifiedBattlecryBudget]=row.VerificationGhuunBudget;
                if (verificationFixture && observedZone==3 && card?.Id=="ETC_409" && row.VerificationAmalgamCount is >0 and <=8)
                    tags[CardSets.Client.Sets.OneAmalgamBand.ObservedBonusCount]=row.VerificationAmalgamCount;
                if (verificationFixture && row.VerificationRafaamFamily && row.Hidden
                    && observedZone==3 && (card==null || card.Id=="CS2_182"))
                    tags[CardSets.Client.Sets.TimethiefRafaam.ObservedFamily]=1;
                IPlayable p;
                if(card==null) {
                    // A mulligan may leave the original hidden entity in SETASIDE.
                    // Its prior visits are still referenced by the rewind snapshot.
                    // Use the native identity and the unknown face, not a fabricated card.
                    if (verificationFixture && observedZone == (int)Enums.Zone.SETASIDE
                        && row.Hidden && type == 0 && string.IsNullOrEmpty(id)
                        && (row.InitialDeckOwner == 0 || row.InitialDeckOwner == owner)
                        && history?.Facts?.Any(f => f.Entity == row.Id && f.Kind == "residence"
                            && f.Zone == (int)Enums.Zone.HAND && !f.Entered && f.Controller == c.Id) == true)
                    {
                        var detached = new Unknown(c, tags, row.Id);
                        g.IdEntityDic[row.Id] = detached;
                        entities[row.Id] = detached;
                        report.EntityMap[row.Id] = row.Id;
                        report.Restored.Add($"{row.Id}:hidden_setaside_ledger_reference");
                        continue;
                    }
                    if(row.Tag(GameTag.ZONE)!=2&&row.Tag(GameTag.ZONE)!=3) {
                        if(type is 3 or 4 or 5 or 7 or 10 or 39)report.Limitations.Add($"definition_missing:{row.Id}:{row.CardId}");
                        continue;
                    }
                    p=new Unknown(c,tags,row.Id);g.IdEntityDic[p.Id]=p;
                    if(verificationFixture&&row.VerificationOpaqueDeck&&row.Hidden&&observedZone==2)
                        report.Restored.Add($"{row.Id}:opaque_unaccessed_deck_entity");
                    else report.Limitations.Add($"hidden_identity_not_imputed:{row.Id}");
                }
                else {
                    if(row.Hidden)report.ImputedEntities.Add(row.Id);
                    if (card.Id is "DREAM_01" or "DREAM_02" or "DREAM_03" or "DREAM_04" or "DREAM_05"
                        && byId.TryGetValue(row.Tag(GameTag.CREATOR), out var dreamSource)
                        && (dreamSource.CardId, row.Tag((GameTag)1284)) is ("EDR_846", 115090) or ("EDR_001", 113328))
                    {
                        var currentDream = ClientOverlay.Snapshot(card.Id);
                        currentDream.UseBehaviourFrom(card);
                        card = currentDream;
                        report.Restored.Add($"{row.Id}:current_dream_definition");
                    }
                    int top=row.Tag(AssembleRules.FirstHalf),bottom=row.Tag(AssembleRules.SecondHalf);
                    if(card.Type==CardType.MINION&&row.Tag(GameTag.OVERRIDECARDNAME)==46119
                        &&row.Tag(GeneratedDefinitionRules.TextBuilder)==14
                        &&byId.TryGetValue(row.Tag(GameTag.CREATOR),out var quest)&&quest.CardId=="TLC_EVENT_400"
                        &&quest.Tag(GameTag.CONTROLLER)==owner) {
                        int first=row.Tag(GameTag.MODULAR_ENTITY_PART_1),second=row.Tag(GameTag.MODULAR_ENTITY_PART_2);
                        var left=Cards.All.FirstOrDefault(x=>x.AssetId==first);
                        var right=Cards.All.FirstOrDefault(x=>x.AssetId==second);
                        if(left?.Type!=CardType.MINION||right?.Type!=CardType.MINION
                            ||(id!="ICC_828t"&&card!=left&&card!=right))
                            report.Limitations.Add($"storm_zombeast_definition_missing:{row.Id}:{first}:{second}");
                        else {
                            card=Card.CreateZombeastCard(left,right,g.History,eventReward:true);
                            report.Restored.Add($"{row.Id}:storm_zombeast_components:{first}:{second}");
                        }
                    } else if(card.Id=="JAIL_504t3p") {
                        int first=row.Tag(GameTag.MODULAR_ENTITY_PART_1),second=row.Tag(GameTag.MODULAR_ENTITY_PART_2);
                        if(first>0||second>0) {
                            var parts=CardSets.Client.Sets.AyaLotusKingpin.Ingredients.Select(Find).Where(x=>x!=null).ToArray();
                            var topPart=parts.FirstOrDefault(x=>x.AssetId==first);
                            var bottomPart=parts.FirstOrDefault(x=>x.AssetId==second);
                            if(topPart==null||bottomPart==null||topPart==bottomPart)
                                report.Limitations.Add($"potion_effects_missing:{row.Id}:{first}:{second}");
                            else {
                                card=GeneratedDefinitionRules.Potion(topPart,bottomPart);
                                report.Restored.Add($"{row.Id}:recorded_potion_effects:{first}:{second}");
                            }
                        }
                    } else if(CompositeLocationRules.IsBase(card)) {
                        int first=row.Tag(GameTag.MODULAR_ENTITY_PART_1),second=row.Tag(GameTag.MODULAR_ENTITY_PART_2);
                        if(first>0||second>0||row.Tag(GameTag.ZONE)==1) {
                            var composed=CompositeLocationRules.ComposeObserved(card,first,second);
                            if(composed==null)report.Limitations.Add($"elise_location_components_missing:{row.Id}:{first}:{second}");
                            else {
                                card=composed;
                                report.Restored.Add($"{row.Id}:elise_location_components:{first}:{second}");
                            }
                        }
                    } else if(top>1||bottom>1) {
                        // Native transport writes only the replaced half; 1 on offer actors is a UI flag.
                        if(top<=1)top=card.AssetId;if(bottom<=1)bottom=card.AssetId;
                        var upper=Cards.All.FirstOrDefault(x=>x.AssetId==top);var lower=Cards.All.FirstOrDefault(x=>x.AssetId==bottom);
                        Card composed=null;
                        if(AssembleCatalog.Supports(upper)&&AssembleCatalog.Supports(lower)&&AssembleRules.Compatible(upper,lower)) {
                            if(card.Id=="BE_004p"&&AssembleMigrationManifest.Rajh.Contains(upper.Id)
                                &&AssembleMigrationManifest.Rajh.Contains(lower.Id))
                                composed=BasicHeroPowerRules.PassiveDefinition(AssembleCatalog.ComposePower(upper,lower),
                                    AssembleCatalog.Half(upper,true)+AssembleCatalog.Half(lower,false),top,bottom);
                            else if(AssembleCatalog.Supports(card))
                                composed=Card.CreateAssembledCard(card,upper,lower);
                        }
                        if(composed==null)report.Limitations.Add($"assembled_definition_missing:{row.Id}:{top}:{bottom}");
                        else {
                            card=composed;
                            report.Restored.Add($"{row.Id}:assembled_definition:{top}:{bottom}");
                        }
                    }
                    if(card.Id=="BE_055t"&&Cards.All.FirstOrDefault(c=>c.AssetId==row.Tag((GameTag)1078)) is Card originalSpell
                        &&originalSpell.Type==CardType.SPELL)
                        card=card.WithBaseStats(originalSpell.Cost,card.ATK,card.Health);
                    card=ObservedGolemDefinition(card,row.Tag((GameTag)466),row.Tag((GameTag)479),row.Tag((GameTag)3085));
                    if(card.Id=="BE_013t5"&&row.Tag(GameTag.TAG_LAST_KNOWN_COST_IN_HAND)==8
                        &&row.Tag(GameTag.TAG_LAST_KNOWN_ATK_IN_HAND)==8&&row.Tag((GameTag)3085)==8)
                        card=card.WithBaseStats(8,8,8);
                    if(row.DefinitionTags.ContainsKey(GameTag.COST)||row.DefinitionTags.ContainsKey(GameTag.ATK)||row.DefinitionTags.ContainsKey(GameTag.HEALTH)) {
                        card=card.WithBaseStats(
                            row.DefinitionTags.TryGetValue(GameTag.COST,out var baseCost)?baseCost:card.Cost,
                            row.DefinitionTags.TryGetValue(GameTag.ATK,out var baseAttack)?baseAttack:card.ATK,
                            row.DefinitionTags.TryGetValue(GameTag.HEALTH,out var baseHealth)?baseHealth:card.Health);
                        report.Restored.Add($"{row.Id}:native_numeric_definition");
                    }
                    p=Entity.FromCard(c,card,tags,id:row.Id);
                    if (row.CardId == card.Id && card.Shatter is ShatterDefinition family && family.ParentId == card.Id
                        && row.Tags.TryGetValue((GameTag)4239, out int shatters) && shatters == 0
                        && row.Tag((GameTag)4240) == 0
                        && row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1) == card[GameTag.TAG_SCRIPT_DATA_NUM_1]
                        && row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_2) == card[GameTag.TAG_SCRIPT_DATA_NUM_2])
                    {
                        p[ShatterRules.AlreadyCombined] = 1;
                        report.Restored.Add($"{row.Id}:already_combined_shatter_parent");
                    }
                    if(row.VerificationEliseBattlecry&&card.Id=="TLC_100"&&row.Tag(GameTag.ZONE)==3&&c==g.CurrentPlayer) {
                        p[CompositeLocationRules.ObservedEliseBattlecry]=1;
                        report.Restored.Add($"{row.Id}:elise_verified_battlecry");
                    }
                    if(row.VerificationSpawnBattlecry&&card.Id=="BE_014"&&row.Tag(GameTag.ZONE)==3&&c==g.CurrentPlayer) {
                        p[CardSets.Client.Sets.SpawnOfCthun.ObservedBattlecry]=1;
                        report.Restored.Add($"{row.Id}:spawn_verified_battlecry");
                    }
                }
                entities[row.Id]=p;report.EntityMap[row.Id]=p.Id;
                if(p is Hero hero&&row.Tag(GameTag.ZONE)==1){c.Hero=hero;c.HeroId=hero.Id;c.BaseClass=hero.Card.Class;}
            }
            foreach(var c in new[]{g.Player1,g.Player2})if(c.Hero==null)throw new InvalidOperationException("Observed restore requires both heroes");
            foreach(var row in rows.OrderBy(e=>verificationFixture&&e.Tag(GameTag.ZONE)==2&&e.VerificationDeckBottomRank>0
                    ? e.VerificationDeckBottomRank-4 : e.Tag(GameTag.ZONE_POSITION)).ThenBy(e=>e.Id)) {
                if(!entities.TryGetValue(row.Id,out var entity)||!(entity is IPlayable p)||p is Controller)continue;
                int zone=row.Tag(GameTag.ZONE);var c=p.Controller;
                if(zone==1&&p is HeroPower hp) {
                    // Two native slots must not collapse to whichever entity sorts last.
                    bool secondary=row.Tag(BasicHeroPowerRules.SecondaryIndex)>0||c[BasicHeroPowerRules.SecondaryEntity]==hp.Id;
                    if(secondary) {
                        if(c.SecondaryHeroPower!=null&&c.SecondaryHeroPower!=hp)
                            report.Limitations.Add($"secondary_hero_power_ambiguous:{c.Id}:{hp.Id}");
                        else c[BasicHeroPowerRules.SecondaryEntity]=hp.Id;
                    } else if(c.Hero.HeroPower==null)c.Hero.HeroPower=hp;
                    else report.Limitations.Add($"primary_hero_power_ambiguous:{c.Id}:{hp.Id}");
                    continue;
                }
                if(zone==1&&p is Weapon weapon){c.Hero.Weapon=weapon;continue;}
                if(zone==1&&p is Hero restoredHero) {
                    if(!row.Tags.ContainsKey(GameTag.FATIGUE)&&byId.TryGetValue(c.Id,out var playerRow))
                        restoredHero.Fatigue=playerRow.Tag(GameTag.FATIGUE);
                    continue;
                }
                IZone z=zone==1?c.BoardZone:zone==2?c.DeckZone:zone==3?c.HandZone:zone==4?c.GraveyardZone:zone==7?c.SecretZone:c.SetasideZone;
                if(zone==1&&!(p is Minion)&&!(p is BoardObject))continue;
                if(z.IsFull){report.Limitations.Add($"zone_capacity:{row.Id}");continue;}
                if(p is BoardObject location&&zone==1)c.BoardZone.Add(location);
                else if(zone==7 && p is Spell quest && quest.Card.IsQuest)c.SecretZone.Add(quest);
                else {
                    if(zone==1&&p is Minion sleeper&&(row.CardId is "EDR_840t" or "EDR_840t1" or "EDR_840t2" or "EDR_979" or "TIME_063" or "MEND_040" or "EDR_416t" or "TIME_046" or "TLC_253"
                        ||row.CardId=="CORE_BT_156"&&sleeper.Card.Dormant!=null
                        ||row.CardId=="BT_127"&&row.Tag(GameTag.DORMANT)>0))
                    {
                        // The minion constructor clears printed Dormant for a fresh card. Restore
                        // an already sleeping board residence before binding its native timer.
                        if (row.Tag(GameTag.DORMANT) == 1 && sleeper.Card.Id == "CORE_BT_156")
                            sleeper.NativeTags[GameTag.DORMANT] = 1;
                        DormantRules.PrepareObservedEntry(sleeper);
                    }
                    z.MoveTo(p,zone==1?c.BoardZone.SlotCount:z.Count);
                }
            }
            foreach (var row in rows.Where(r => r.CardId is "TLC_632t" or "TLC_632t2"
                && r.Tag(GameTag.ZONE) == (int)Enums.Zone.PLAY))
            {
                // Native replacement carries two entity links to the stored hero power.
                int originalId = row.Tag((GameTag)262);
                if (originalId <= 0 || originalId != row.Tag((GameTag)3)
                    || !byId.TryGetValue(row.Tag(GameTag.CREATOR), out var creator)
                    || creator.CardId != "TLC_632"
                    || row.Tag((GameTag)1284) != 117874
                    || !entities.TryGetValue(row.Id, out var active) || active is not HeroPower sulfuras
                    || !entities.TryGetValue(originalId, out var saved) || saved is not HeroPower replaced
                    || !BasicHeroPowerRules.RestoreSulfurasReplacement(sulfuras, replaced))
                {
                    report.Limitations.Add($"sulfuras_original_hero_power_unresolved:{row.Id}");
                    continue;
                }
                report.Restored.Add($"{row.Id}:sulfuras_original_hero_power:{originalId}");
            }
            foreach(var row in rows.Where(r=>r.CardId=="TLC_241"&&r.Tag(GameTag.ZONE)==1
                &&r.Tag((GameTag)1452)==117953))
                if(entities.TryGetValue(row.Id,out var supplier)&&supplier is Minion ido
                    &&entities.TryGetValue(row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1),out var linked)
                    &&linked is Spell spell&&spell.Card.Id=="TLC_241t"&&spell.Zone==ido.Controller.HandZone
                    &&byId[spell.Id].Tag(GameTag.DISPLAYED_CREATOR)==ido.Id) {
                    Generic.RestoreRetainedSpell(ido,spell);
                    report.Restored.Add($"{row.Id}:ido_retained_spell:{spell.Id}");
                }
            foreach(var c in new[]{g.Player1,g.Player2})if(c.Hero.HeroPower==null)report.Limitations.Add($"hero_power_missing:{c.Id}");
            foreach(var row in rows.Where(r=>r.ObservedBroxigarVanished&&r.Tag(GameTag.ZONE)==6)) {
                if(entities.TryGetValue(row.Id,out var value)&&value is IPlayable original
                    &&original.Card.Id=="TIME_020"&&original.Zone==original.Controller.SetasideZone
                    &&row.InitialDeckOwner==original.Controller.PlayerId) {
                    FabledRules.Vanish(original);
                    report.Restored.Add($"{row.Id}:broxigar_original_vanished");
                }
            }
            // MoveTo hydrates membership without Add's positioning pass. Native
            // ZONE_POSITION is 1-based, but Playable caches a separate 0-based
            // index used by HandZone.Remove. Leaving it at zero can consume the
            // wrong card and make a spent non-first hand card appear reusable.
            foreach(var c in new[]{g.Player1,g.Player2}) {
                int pos=0;foreach(var card in c.HandZone)card.ZonePosition=pos++;
                pos=0;foreach(var card in c.DeckZone)card.ZonePosition=pos++;
                pos=0;foreach(var card in c.BoardZone.Slots){if(card!=null)card.ZonePosition=pos;pos++;}
            }
            // Entity.FromCard's explicit-ID path expects the option entities
            // to be already in Setaside. A native checkpoint can omit those
            // deterministic helpers, or list them after the parent.
            foreach(var p in entities.Values.OfType<IPlayable>().Where(p=>p.ChooseOne||EitherSideRules.Supports(p.Card))) {
                if(p.ChooseOnePlayables is { Length: > 0 } attached&&attached.All(option=>option!=null))continue;
                var definitions=ChooseOneOptions.Resolve(p.Card);
                if(definitions.Length!=2||definitions.Any(definition=>definition==null)) {
                    report.Limitations.Add($"choose_one_definition_missing:{p.Id}:{p.Card.Id}");continue;
                }
                p.ChooseOnePlayables=definitions.Select(definition=>
                    p.Controller.SetasideZone.FirstOrDefault(option=>
                        option.Card.Id==definition.Id&&(option[GameTag.CREATOR]==p.Id||option[GameTag.PARENT_CARD]==p.Id))
                    ??Entity.FromCard(p.Controller,definition,ChooseOneOptions.OptionData(p.Controller,p.Id,p.Card),
                        p.Controller.SetasideZone)).ToArray();
            }
            var coverage=g.RestoreRuleHistory(history,turns,rows,report);
            if (verificationFixture && !coverage.Contains("friendly_hero_combat_count"))
            {
                foreach (var controller in new[] { g.Player1, g.Player2 })
                {
                    // The visible spell's native bucket includes the printed base of two.
                    // Bind it only to this owner and keep contradictory observations unresolved.
                    var buckets = rows.Where(row => !row.Hidden && row.CardId == "JAIL_200"
                        && row.Tag(GameTag.ZONE) == (int)Enums.Zone.HAND
                        && row.Tag(GameTag.CARDTYPE) == (int)CardType.SPELL
                        && row.Tag(GameTag.CONTROLLER) == controller.PlayerId
                        && row.Tags.ContainsKey(GameTag.TAG_SCRIPT_DATA_NUM_1))
                        .Select(row => row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1)).Distinct().ToArray();
                    if (buckets.Length != 1 || buckets[0] < 2) continue;
                    controller[CardSets.Client.Sets.InfestTheScullery.ObservedHeroCombatCount] = buckets[0] - 2;
                    coverage.Add($"friendly_hero_combat_count:{controller.Id}");
                    report.Restored.Add($"hero_combat_bucket_from_scullery:{controller.PlayerId}:{buckets[0]}");
                }
            }
            foreach (int controller in restoredLeylines)
                coverage.Add($"leyline_state:{controller}");
            var treasureMarkers=new HashSet<int>();
            foreach(var row in rows.Where(r=>r.CardId=="BE_EVENT_103"
                &&(r.ObservedTreasureFiendPairs!=null||r.ObservedTreasureFiendSurvivors!=null))) {
                if(!entities.TryGetValue(row.Id,out var entity)||entity is not IPlayable source)continue;
                foreach(var pair in row.ObservedTreasureFiendPairs??Array.Empty<ObservedTreasureFiendPair>()) {
                    if(pair.DepartedCard!=0) {
                        if(verificationFixture && CardSets.Client.Sets.TreasureFiend.RestoreDepartedPair(
                                source,pair,byId,entities,treasureMarkers,report))continue;
                        // Never let a dissolved relation fall through to AttachPair.
                        continue;
                    }
                    if(!entities.TryGetValue(pair.FirstCard,out var a)||a is not IPlayable first
                        ||!entities.TryGetValue(pair.SecondCard,out var b)||b is not IPlayable second
                        ||first.Controller!=second.Controller||first.Zone!=first.Controller.HandZone
                        ||second.Zone!=first.Zone||!byId.TryGetValue(pair.FirstMarker,out var firstMarker)
                        ||!byId.TryGetValue(pair.SecondMarker,out var secondMarker)
                        ||firstMarker.Tag(GameTag.ZONE)!=1||secondMarker.Tag(GameTag.ZONE)!=1)continue;
                    CardSets.Client.Sets.TreasureFiend.AttachPair(source,first,second);
                    treasureMarkers.Add(pair.FirstMarker);
                    treasureMarkers.Add(pair.SecondMarker);
                    report.Restored.Add($"{row.Id}:treasure_fiend_pair:{first.Id}:{second.Id}");
                }
                foreach(var witness in row.ObservedTreasureFiendSurvivors??Array.Empty<ObservedTreasureFiendSurvivor>()) {
                    bool fatigue=witness.BurnedCard==0 && witness.BurnDrawEvent==0 && witness.BurnExitEvent==0
                        && witness.HandEntryEvent<witness.FailedDrawEvent && witness.FailedDrawEvent<witness.FatigueEvent
                        && witness.FatigueEvent<witness.MarkerEvent;
                    bool burned=witness.FatigueEvent==0 && witness.FailedDrawEvent==0 && witness.BurnedCard>0
                        && witness.HandEntryEvent<witness.BurnDrawEvent && witness.BurnDrawEvent<witness.BurnExitEvent
                        && witness.BurnExitEvent<witness.MarkerEvent && witness.HeldCard!=witness.BurnedCard
                        && witness.BurnedCard!=row.Id && byId.ContainsKey(witness.BurnedCard);
                    if(witness.FirstDrawEvent<=0||witness.FirstDrawEvent>=witness.HandEntryEvent||(!fatigue&&!burned)
                        ||!entities.TryGetValue(witness.HeldCard,out var first)||first is not IPlayable held
                        ||held.Controller!=source.Controller||held.Zone!=held.Controller.HandZone
                        ||!byId.TryGetValue(witness.Marker,out var marker)||marker.Hidden||marker.CardId!="BE_EVENT_103e"
                        ||marker.Tag(GameTag.ZONE)!=1||marker.Tag(GameTag.ATTACHED)!=witness.HeldCard
                        ||marker.Tag(GameTag.CREATOR)!=row.Id||marker.Tag(GameTag.CONTROLLER)!=held.Controller.PlayerId
                        ||marker.Tag((GameTag)1284)!=source.Card.AssetId||treasureMarkers.Contains(witness.Marker))continue;
                    var attachment=CardSets.Client.Sets.TreasureFiend.AttachBurnSurvivor(source,held);
                    treasureMarkers.Add(witness.Marker);
                    report.EntityMap[witness.Marker]=attachment.Id;
                    report.Restored.Add(fatigue ? $"{row.Id}:treasure_fiend_fatigue_survivor:{held.Id}"
                        : $"{row.Id}:treasure_fiend_burn_survivor:{held.Id}:{witness.BurnedCard}");
                }
            }
            foreach(var choice in choices??Array.Empty<ObservedChoice>()) {
                if(choice.Player is not (1 or 2)||choice.Selected.Length!=1
                    ||!byId.TryGetValue(choice.Source,out var aya)||aya.CardId!="JAIL_504"
                    ||!byId.TryGetValue(choice.Selected[0],out var coin)
                    ||coin.CardId is not ("JAIL_504t" or "JAIL_504t2" or "JAIL_504t3")
                    ||!choice.Offered.Contains(coin.Id)||Find(coin.CardId) is not Card chosenCoin)continue;
                var owner=choice.Player==1?g.Player1:g.Player2;
                owner[PayloadRules.CoinReplacement]=chosenCoin.AssetId;
                report.Restored.Add($"{owner.Id}:aya_coin_replacement:{coin.CardId}");
            }
            foreach(var c in new[]{g.Player1,g.Player2})
                if(byId.TryGetValue(c.Id,out var controllerRow))CthunRules.RestoreObservedProgress(c,controllerRow);
            var observedYshaarj = new HashSet<int>();
            var observedVoidSoul = new HashSet<int>();
            foreach(var c in new[]{g.Player1,g.Player2}) {
                var souls=c.HandZone.Where(p=>p.Card.Id=="JAIL_732"
                    &&byId[p.Id].Tags.ContainsKey(GameTag.TAG_SCRIPT_DATA_NUM_1)).ToArray();
                var tiers=souls.Select(p=>byId[p.Id].Tag(GameTag.TAG_SCRIPT_DATA_NUM_1)).Distinct().ToArray();
                if(tiers.Length==1&&tiers[0] is >=1 and <=10) {
                    c[CardSets.Client.Sets.VoidSoul.ObservedCastOffset]=tiers[0]-CardSets.Client.Sets.VoidSoul.LedgerTier(c);
                    foreach(var p in c.HandZone.Where(p=>p.Card.Id=="JAIL_732"))observedVoidSoul.Add(p.Id);
                    report.Restored.Add($"{c.Id}:void_soul_observed_tier:{tiers[0]}");
                }
                var visible=c.HandZone.Where(p=>p.Card.Id=="BE_784"&&!report.ImputedEntities.Contains(p.Id)
                    &&byId[p.Id].Tags.ContainsKey(GameTag.TAG_SCRIPT_DATA_NUM_1)).ToArray();
                var remaining=visible.Select(p=>byId[p.Id].Tag(GameTag.TAG_SCRIPT_DATA_NUM_1)).Distinct().ToArray();
                if(remaining.Length==1&&remaining[0]>=0&&remaining[0]<=30) {
                    int paid=CardSets.Client.Sets.YshaarjTitanBane.LedgerPaid(visible[0]);
                    c[CardSets.Client.Sets.YshaarjTitanBane.ObservedManaOffset]=30-remaining[0]-paid;
                    foreach(var p in visible)observedYshaarj.Add(p.Id);
                    report.Restored.Add($"{c.Id}:yshaarj_observed_remaining_mana:{remaining[0]}");
                }
            }
            foreach(var row in rows.Where(r=>r.Tag(GameTag.ZONE)==3)) {
                if(!entities.TryGetValue(row.Id,out var value)||value is not Spell spell||spell.Card.Id!="CAP_805t")continue;
                if(row.SlimeCapturedCards==null) {report.Limitations.Add($"slime_capture_history_missing:{row.Id}");continue;}
                foreach(var captured in row.SlimeCapturedCards) {
                    var definition=Find(captured.CardId);
                    if(definition==null) {report.Limitations.Add($"slime_capture_definition_missing:{row.Id}:{captured.CardId}");continue;}
                    if(captured.Upper>1||captured.Lower>1) {
                        var top=Cards.All.FirstOrDefault(c=>c.AssetId==(captured.Upper>1?captured.Upper:definition.AssetId));
                        var bottom=Cards.All.FirstOrDefault(c=>c.AssetId==(captured.Lower>1?captured.Lower:definition.AssetId));
                        if(!AssembleCatalog.Supports(top)||!AssembleCatalog.Supports(bottom)||!AssembleRules.Compatible(top,bottom)) {
                            report.Limitations.Add($"slime_capture_composition_missing:{row.Id}");continue;
                        }
                        definition=Card.CreateAssembledCard(definition,top,bottom);
                    }
                    Enchantment.GetInstance(spell.Controller,spell,spell,Cards.FromId("CAP_805e")).CapturedCard=definition;
                }
                report.Restored.Add($"{row.Id}:slime_base_definitions:{row.SlimeCapturedCards.Length}");
            }

            // Install zone-scoped subscriptions in the recorded entrance order.
            foreach(var p in entities.Values.OfType<IPlayable>().OrderBy(p =>
                byId.TryGetValue(p.Id,out var origin)?origin.VerificationEnteredPlayEvent:-1)) {
                if(p is Controller||p is Unknown||p[GameTag.SILENCED]!=0)continue;
                var zone=p.Zone?.Type;
                if(p is Minion seer&&seer.Card.Id=="END_022"&&zone==Enums.Zone.PLAY)
                    seer._damage=byId[seer.Id].Tag(GameTag.DAMAGE);
                if(p is Weapon equipped&&equipped.Controller.Hero.Weapon==equipped)zone=Enums.Zone.PLAY;
                if(p is HeroPower activePower&&activePower[GameTag.ZONE]==1
                    &&activePower.Controller.HeroPowers.Contains(activePower))zone=Enums.Zone.PLAY;
                if(p.Card.Id=="BE_055t"&&zone is Enums.Zone.PLAY or Enums.Zone.HAND) {
                    var row=byId[p.Id];
                    var spell=Cards.All.FirstOrDefault(c=>c.AssetId==row.Tag((GameTag)1078));
                    if(spell?.Type==CardType.SPELL&&spell.Implemented) {
                        PayloadRules.StoreCard(p,PayloadRules.WeaponSpell,spell,
                            PayloadPolicy.Copy|PayloadPolicy.Silence|PayloadPolicy.ShowOwner);
                        report.Restored.Add($"{p.Id}:archaedas_related_spell:{spell.Id}");
                    }
                }
                if(p.Card.Id=="MEND_046t"&&zone==Enums.Zone.HAND) {
                    var row=byId[p.Id];
                    int reference=row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1);
                    if(byId.TryGetValue(reference,out var carvedRow)&&!carvedRow.Hidden
                        &&Find(carvedRow.CardId) is Card carved&&carved.Type==CardType.SPELL&&carved.Implemented
                        &&carvedRow.Tag(GameTag.CONTROLLER)==p.Controller.PlayerId
                        &&carvedRow.Tag(GameTag.ZONE) is 5 or 6) {
                        PayloadRules.StoreCard(p,1,carved,PayloadPolicy.Copy|PayloadPolicy.Silence|PayloadPolicy.ShowOwner);
                        report.Restored.Add($"{p.Id}:treant_recorded_spell:{carved.Id}");
                    }
                }
                if(zone==Enums.Zone.PLAY&&!(p is Minion sleeping&&sleeping.IsDormant)) {
                    p.Power?.Trigger?.Activate(p);
                    if(p is Weapon staff&&staff.Card.Id=="TIME_890t"&&staff.Controller.Hero.Weapon==staff)
                        CardSets.Client.Sets.MedivhTheHallowed.ActivateEquippedStaff(staff);
                    else p.Power?.Aura?.Activate(p);
                }
                else if(zone==Enums.Zone.HAND) {
                    p.Power?.Trigger?.Activate(p,TriggerActivation.HAND);
                    if (p.Card.Id == "CORE_RLK_567")
                        HandProgressRules.EnrollHeldForm(p, "RLK_567e2");
                    if(p.Power?.Aura is AdaptiveCostEffect adaptive)adaptive.Activate((Playable)p);
                }
                else if(zone==Enums.Zone.DECK)p.Power?.Trigger?.Activate(p,TriggerActivation.DECK);
                else if(zone==Enums.Zone.SECRET) {
                    if (p is Spell ursol && ursol.Card.Id == "EDR_259e1") {
                        var nativeAura = byId[ursol.Id];
                        int source = nativeAura.Tag(GameTag.CREATOR);
                        int reference = nativeAura.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1);
                        if (nativeAura.Tag((GameTag)1284) == 114868
                            && byId.TryGetValue(source, out var nativeSource) && nativeSource.CardId == "EDR_259"
                            && byId.TryGetValue(reference, out var nativeCapture) && !nativeCapture.Hidden
                            && nativeCapture.Tag(GameTag.CREATOR) == source && nativeCapture.Tag((GameTag)1284) == 114868
                            && entities.TryGetValue(reference, out var candidate) && candidate is Spell captured
                            && captured.Controller == ursol.Controller && captured.Zone == ursol.Controller.SetasideZone
                            && nativeCapture.CardId == captured.Card.Id && captured.Card.Implemented
                            && nativeAura.Tag(GameTag.COST) == captured.Card.Cost && captured[PayloadRules.Owner] == 0) {
                            captured[PayloadRules.Stored] = 1;
                            PayloadRules.Bind(ursol, 1, captured, PayloadPolicy.Copy | PayloadPolicy.ShowOwner);
                            report.Restored.Add($"{ursol.Id}:ursol_captured_spell:{reference}");
                        }
                    }
                    if (SigilRules.IsActive(p) && p.Card.Id == "BE_873") CardSets.Client.Sets.SigilofHatching.Arm(p);
                    if(p is Spell activeQuest && activeQuest.Card.IsQuest && !QuestRules.RestoreObserved(activeQuest))
                        report.Limitations.Add($"quest_turn_latch_missing:{p.Id}:{p.Card.Id}");
                    if(p is Spell objective && ObjectiveRules.IsObjective(p) && !ObjectiveRules.RestoreObserved(objective,byId[p.Id]))
                        report.Limitations.Add($"objective_clock_missing:{p.Id}:{p.Card.Id}");
                    p.Power?.Trigger?.Activate(p);
                    p.Power?.Aura?.Activate(p);
                }
                if(p.ActivatedTrigger!=null)report.Restored.Add($"{p.Id}:intrinsic_trigger:{p.ActivatedTrigger.Type}");
                var observedRow=byId[p.Id];
                bool recordedCounter=observedVoidSoul.Contains(p.Id);
                if (zone == Enums.Zone.PLAY && p is Minion raincaller && !raincaller.IsSilenced
                    && Loader.AssembleSplitRecipes.UpperId(p.Card) == "CATA_487"
                    && observedRow.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1) == 1
                    && raincaller.AppliedEnchantments?.Any(e => e.Card.Id == "CATA_487e1") != true)
                {
                    Enchantment.GetInstance(p.Controller, p, p, Cards.FromId("CATA_487e1")).ExpireAtEndOfTurn();
                    report.Restored.Add($"{p.Id}:raincaller_once_this_turn");
                }

                if (p is Minion ooze && ooze.Card.Id == "BE_734"
                    && observedRow.Tags.TryGetValue(GameTag.ECHOING_OOZE_SPELL, out int oozePending)) {
                    // Keep the one-shot state in one place so copied minions cannot inherit the native marker.
                    ooze.NativeTags.Remove(GameTag.ECHOING_OOZE_SPELL);
                    if (zone == Enums.Zone.PLAY && !ooze.IsSilenced && oozePending == 1
                        && !observedRow.Tags.ContainsKey(GameTag.TAG_SCRIPT_DATA_NUM_1)) {
                        ooze[GameTag.TAG_SCRIPT_DATA_NUM_1] = 1;
                        report.Restored.Add($"{ooze.Id}:observed_ooze_pending_copy");
                    }
                }
                if (p.Card.Id == "JAIL_800hp1" && p is HeroPower mug && p[GameTag.ZONE] == 1
                    && byId.TryGetValue(mug.Controller.Id, out var mugOwner)
                    && CardSets.Client.Sets.MugZee.RestoreMugUnlock(mug, mugOwner.Tag(GameTag.TURN)))
                {
                    recordedCounter = true;
                    report.Restored.Add($"{p.Id}:mug_unlocked_from_native_owner_turn");
                }
                if (p.Card.Id == "EDR_421" && zone == Enums.Zone.PLAY
                    && observedRow.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_1, out int omenDamage)
                    && CardSets.Client.Sets.Omen.RestoreObserved(p, omenDamage))
                {
                    recordedCounter = true;
                    report.Restored.Add($"{p.Id}:recorded_omen_damage:{omenDamage}");
                }
                if(p.Card.Id=="JAIL_800hp2"&&p[GameTag.ZONE]==1
                    &&observedRow.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_1,out int progress)) {
                    // Native emits 4 and then a 5/ready display pulse after the fourth play.
                    // The next minion consumes it and emits 6 followed by reset to 0.
                    int completed=progress==5&&observedRow.Tag(GameTag.FX_DATANUM_1)==1 ? 4 : progress;
                    if(CardSets.Client.Sets.MugZee.RestoreZeeProgress(p,completed)) {
                        recordedCounter=true;
                        report.Restored.Add($"{p.Id}:recorded_zee_progress:{completed}");
                    }
                }
                if(zone==Enums.Zone.HAND&&(!report.ImputedEntities.Contains(p.Id)||p.Card.Id is "BE_287" or "CATA_131" or "CATA_132" or "MEND_100t")
                    &&observedRow.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_1,out int count)) {
                    if(p.Card.Id=="BE_287"&&count>=6) {
                        p[CardSets.Client.Sets.Ghuun.ObservedBudgetOffset]=count-CardSets.Client.Sets.Ghuun.LedgerBudget(p);
                        recordedCounter=true;
                    }
                    if(p.Card.Id=="CATA_131")recordedCounter=CardSets.Client.Sets.FelwoodTreant.RestoreObserved(p,count);
                    if(verificationFixture && p.Card.Id=="CATA_140")
                        recordedCounter=CardSets.Client.Sets.MerithraOfTheDream.RestoreObserved(p,count);
                    if(p.Card.Id=="CATA_132")recordedCounter=CardSets.Client.Sets.Broodwatcher.RestoreObserved(p,count);
                    if(p.Card.Id=="MEND_100t")recordedCounter=CardSets.Client.Sets.CultivatingSprite.RestoreObserved(p,count);
                    if(recordedCounter)report.Restored.Add($"{p.Id}:recorded_card_counter:{count}");
                }
                bool deckOriginsKnown=(p.Card.Id is "JAIL_380" or "EDR_251")&&p.Controller.DeckZone.All(deckCard=>
                    byId.TryGetValue(deckCard.Id,out var observedDeckCard)
                    &&(observedDeckCard.RuleDeckOwner==p.Controller.PlayerId
                        ||(!report.ImputedEntities.Contains(deckCard.Id)
                            ||verificationFixture&&observedDeckCard.CardId==deckCard.Card.Id
                                &&observedDeckCard.ImputedCardId==deckCard.Card.Id)
                        &&deckCard is not Unknown
                        &&(observedDeckCard.RuleDeckOwner!=0||observedDeckCard.Tag(GameTag.CREATOR)>0
                            ||observedDeckCard.Tag(GameTag.DISPLAYED_CREATOR)>0)));
                if (deckOriginsKnown && p.Card.Id=="EDR_251") {
                    // Dragonscale Armaments filters both origin and card type.
                    deckOriginsKnown=p.Controller.DeckZone.All(deckCard=>
                        deckCard is not Unknown && (!report.ImputedEntities.Contains(deckCard.Id)
                            ||verificationFixture && byId[deckCard.Id].CardId==deckCard.Card.Id
                                && byId[deckCard.Id].ImputedCardId==deckCard.Card.Id));
                }
                bool historyOnBoard=zone==Enums.Zone.PLAY&&p.Card.Id!="CAP_806";
                if(p.Card.ConsumesHistory&&!report.ImputedEntities.Contains(p.Id)&&(historyOnBoard||zone==Enums.Zone.HAND||p is HeroPower&&p[GameTag.ZONE]==1)
                    &&!recordedCounter&&!deckOriginsKnown&&!ObservedHistoryReady(p,coverage,turns?.Count>0,initialVerifiedPlayer,observedRow,observedYshaarj)) {
                    if (verificationFixture && p.Card.Id == "EDR_251" && zone == Enums.Zone.HAND) {
                        // The partition is first observed by the spell's draw effect. Keep earlier decisions verifiable.
                        p[CardSets.Client.Sets.DragonscaleArmaments.ObservedPartitionIncomplete] = 1;
                        report.Restored.Add($"{p.Id}:deferred_deck_partition_check:{p.Card.Id}");
                    } else report.Limitations.Add($"historical_rule_state:{p.Id}:{p.Card.Id}");
                }
            }
            foreach(var row in rows.Where(e=>e.Tag(GameTag.CARDTYPE)==6&&e.Tag(GameTag.ATTACHED)>0
                &&e.Tag(GameTag.ZONE)!=5&&e.Tag(GameTag.ZONE)!=4)
                .OrderBy(e=>e.VerificationEnteredPlayEvent).ThenBy(e=>e.Id)) {
                if(treasureMarkers.Contains(row.Id))continue;
                int host=row.Tag(GameTag.ATTACHED),creator=row.Tag(GameTag.CREATOR);
                if(!entities.TryGetValue(host,out var target)) {report.Limitations.Add($"attachment_host_missing:{row.Id}:{host}");continue;}
                // An attachment on a spent card has no active trigger at this decision boundary.
                if(byId.TryGetValue(host,out var hostRow)&&hostRow.Tag(GameTag.ZONE) is 4 or 5)continue;
                IPlayable source=entities.TryGetValue(creator,out var found)?found as IPlayable:null;
                source=source??target as IPlayable??target.Controller.Hero;
                var card=Find(row.CardId);int num1=row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1),num2=row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_2);
                try {
                    if(verificationFixture&&(row.CardId is "EDR_780e" or "EDR_780e1")
                        &&target is Minion twin&&twin.Card.Id=="EDR_780"&&twin.Zone==twin.Controller.BoardZone
                        &&source.Card.Id=="EDR_780"&&creator==source.Id) {
                        var counterparts=rows.Where(other=>other.CardId==(row.CardId=="EDR_780e"?"EDR_780e1":"EDR_780e")
                            &&other.Id!=row.Id&&other.Tag(GameTag.CREATOR)==creator&&other.Tag(GameTag.ATTACHED)!=host
                            &&byId.TryGetValue(other.Tag(GameTag.ATTACHED),out var otherBody)&&otherBody.CardId=="EDR_780")
                            .Take(2).ToArray();
                        if(counterparts.Length==1) {
                            int other=counterparts[0].Tag(GameTag.ATTACHED);
                            var marker=NativeTailRules.AttachIllusion(twin,source,Math.Max(other,host),host>other?1:0,row.CardId=="EDR_780e");
                            report.EntityMap[row.Id]=marker.Id;
                            report.Restored.Add($"{row.Id}:bloodthistle_observed_role");
                            continue;
                        }
                    }
                    if(row.CardId=="CS2_017o"&&source.Card.Id=="HERO_06ebp2"&&target is Hero
                        &&row.Tag(GameTag.TAG_ONE_TURN_EFFECT)!=0
                        &&row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1)==2&&row.Tag(GameTag.CREATOR_DBID)==66928
                        &&source.Controller==target.Controller)card=Find("AT_132_DRUIDe");
                    if(row.CardId=="CS2_017o"&&source.Card.Id=="CATA_190p"&&target is Hero
                        &&row.Tag(GameTag.TAG_ONE_TURN_EFFECT)!=0)card=Find("CATA_190pe");
                    if(row.CardId=="EDR_469e"&&target is Minion sprite&&sprite.Card.Id=="EDR_469"
                        &&host==creator&&sprite.IsDormant&&row.Tag(GameTag.ZONE)==1
                        &&row.Tag(GameTag.CONTROLLER)==sprite.Controller.PlayerId
                        &&row.Tag((GameTag)1284)==sprite.Card.AssetId)
                    {
                        sprite.EnsureDormantCondition();
                        var wakes=sprite.AppliedEnchantments?.Where(e=>e.Card.Id==row.CardId).ToArray();
                        if(wakes?.Length==1&&wakes[0].ActivatedTrigger!=null)
                        {
                            report.EntityMap[row.Id]=wakes[0].Id;
                            report.Restored.Add($"{row.Id}:dormant_sprite_hero_power_trigger");
                            continue;
                        }
                    }
                    if (row.CardId == "CS2_122e" && source is Minion leader
                        && leader.Id == creator && leader.Card.Id is "CORE_CS2_122" or "CS2_122"
                        && row.Tag((GameTag)1284) == leader.Card.AssetId && row.Tag(GameTag.ZONE) == 1
                        && row.Tag(GameTag.CONTROLLER) == leader.Controller.PlayerId
                        && leader.OngoingEffect is Aura && leader.Zone == leader.Controller.BoardZone
                        && !leader.IsDormant && !leader.IsSilenced
                        && target is Minion follower && follower != leader
                        && follower.Controller == leader.Controller && follower.Zone == leader.Zone
                        && !follower.IsDormant)
                    {
                        report.Restored.Add($"{row.Id}:derived_raid_leader_aura");
                        continue;
                    }
                    if (row.CardId == "EDR_480e" && source is Minion goldrinn && goldrinn.Id == creator
                        && goldrinn.Card.Id == "EDR_480" && row.Tag((GameTag)1284) == goldrinn.Card.AssetId
                        && row.Tag(GameTag.ZONE) == 1 && row.Tag(GameTag.CONTROLLER) == goldrinn.Controller.PlayerId
                        && goldrinn.OngoingEffect is Aura beastAura && goldrinn.Zone == goldrinn.Controller.BoardZone
                        && !goldrinn.IsDormant && !goldrinn.IsSilenced && target is Minion beast
                        && beast.Controller == goldrinn.Controller && beast.Zone == goldrinn.Zone && beast.Card.IsRace(Race.BEAST))
                    {
                        beastAura.Update();
                        var marker = beast.AppliedEnchantments?.FirstOrDefault(e => e.Card.Id == row.CardId && e.Creator == goldrinn);
                        if (marker == null) report.Limitations.Add($"goldrinn_aura_marker_missing:{row.Id}");
                        else
                        {
                            report.EntityMap[row.Id] = marker.Id;
                            report.Restored.Add($"{row.Id}:derived_goldrinn_aura");
                        }
                        continue;
                    }
                    if (row.CardId == "VAN_NEW1_027e" && row.Tag((GameTag)1284) == 69679
                        && source is Minion captain && captain.Id == creator && captain.Card.Id == "CORE_NEW1_027"
                        && captain.OngoingEffect is Aura && captain.Zone == captain.Controller.BoardZone && !captain.IsSilenced
                        && target is Minion pirate && pirate != captain && pirate.Zone == captain.Zone
                        && pirate.Controller == captain.Controller && pirate.Card.IsRace(Race.PIRATE)) {
                        report.Restored.Add($"{row.Id}:derived_southsea_captain_aura");
                        continue;
                    }
                    if(row.CardId=="BT_187e2"&&source is Minion kayn&&target is ICharacter affected
                        &&kayn.Id==creator&&kayn.Card.Id is "BT_187" or "CORE_BT_187"
                        &&kayn.Controller==target.Controller&&kayn.Zone==kayn.Controller.BoardZone
                        &&!kayn.IsSilenced&&CombatRules.IgnoresTaunt(affected)) {
                        report.Restored.Add($"{row.Id}:derived_kayn_taunt_aura");
                        continue;
                    }
                    if(row.CardId=="EX1_162o"&&source is Minion wolf&&target is Minion neighbor
                        &&wolf.Card.Id is "EX1_162" or "CORE_EX1_162"&&wolf.OngoingEffect is AdjacentAura
                        &&wolf.Zone==wolf.Controller.BoardZone&&neighbor.Zone==wolf.Zone&&!neighbor.Untouchable
                        &&Math.Abs(wolf.ZonePosition-neighbor.ZonePosition)==1) {
                        report.Restored.Add($"{row.Id}:derived_adjacent_aura_marker");
                        continue;
                    }
                    if (row.CardId == "MEND_501t2e" && target is Controller leylineOwner
                        && restoredLeylines.Contains(leylineOwner.Id) && LeylineRules.CostReduction(leylineOwner) > 0
                        && source.Id == creator && source.Controller == leylineOwner
                        && (source.Card.Id is "MEND_501" or "MEND_505t2")
                        && row.Tag((GameTag)1284) == source.Card.AssetId
                        && row.Tag(GameTag.CONTROLLER) == leylineOwner.PlayerId && row.Tag(GameTag.ZONE) == 1) {
                        report.Restored.Add($"{row.Id}:derived_leyline_discount_marker");
                        continue;
                    }
                    if (verificationFixture && row.CardId == "JAIL_303e" && source is Minion augur
                        && target == augur && creator == augur.Id && augur.Card.Id == "JAIL_303"
                        && augur.Zone == augur.Controller.BoardZone && row.Tag(GameTag.ZONE) == 1
                        && row.Tag(GameTag.CREATOR_DBID) == augur.Card.AssetId
                        && row.Tag(GameTag.CONTROLLER) == augur.Controller.PlayerId && choices != null)
                    {
                        // Choices point at temporary offer proxies. Only a revealed proxy with
                        // both references and an uninterrupted hand visit proves the binding.
                        var reveals = choices.Where(x => x.Source == creator
                            && x.Player == augur.Controller.PlayerId).Take(2).ToArray();
                        if (reveals.Length == 1 && reveals[0].Selected?.Length == 1
                            && reveals[0].Offered.Contains(reveals[0].Selected[0])
                            && byId.TryGetValue(reveals[0].Selected[0], out var offeredCard)
                            && !offeredCard.Hidden && !string.IsNullOrEmpty(offeredCard.CardId)
                            && offeredCard.Tag(GameTag.ZONE) == 6 && offeredCard.Tag(GameTag.CREATOR) == creator
                            && offeredCard.Tag(GameTag.CREATOR_DBID) == augur.Card.AssetId
                            && offeredCard.Tag(GameTag.CONTROLLER) == augur.Controller.PlayerId
                            && offeredCard.Tag(GameTag.LINKED_ENTITY) == offeredCard.Tag((GameTag)1565)
                            && byId.TryGetValue(offeredCard.Tag(GameTag.LINKED_ENTITY), out var realCard)
                            && history?.Facts?.Where(f => f.Kind == "residence" && f.Entity == realCard.Id
                                && f.Zone == (int)Enums.Zone.HAND && f.Event < reveals[0].Event)
                                .OrderBy(f => f.Event).LastOrDefault() is { Entered: true } visit
                            && visit.Controller == augur.Controller.Opponent.Id)
                        {
                            // A witnessed departure permanently invalidates this watch, including
                            // a shuffle back into deck. Retain the actor with no card reference.
                            if (history.Facts.Any(f => f.Kind == "residence" && f.Entity == realCard.Id
                                && f.Zone == (int)Enums.Zone.HAND && !f.Entered && f.Controller == visit.Controller
                                && f.Event > reveals[0].Event))
                            {
                                var spent = Enchantment.GetInstance(augur.Controller, augur, augur, card);
                                report.EntityMap[row.Id] = spent.Id;
                                report.Restored.Add($"{row.Id}:ancient_augur_observed_departure");
                                continue;
                            }
                            if (entities.TryGetValue(realCard.Id, out var boundCard)
                                && boundCard is IPlayable heldByOpponent && heldByOpponent.Controller == augur.Controller.Opponent
                                && heldByOpponent.Zone == heldByOpponent.Controller.HandZone
                                && (realCard.Hidden || realCard.CardId == offeredCard.CardId))
                            {
                                var binding = CardSets.Client.Sets.AncientAugur.Bind(augur, heldByOpponent);
                                report.EntityMap[row.Id] = binding.Id;
                                report.Restored.Add($"{row.Id}:ancient_augur_observed_hand_binding");
                                continue;
                            }
                        }
                    }
                    if (row.CardId is "JAIL_851e" or "JAIL_851e1"
                        && RestoreObservedHolmesWatch(g, row, target, source, card, byId, choices, report)) continue;
                    if(verificationFixture && row.CardId=="BE_EVENT_103e" && target is IPlayable fiendCopy
                        && CardSets.Client.Sets.TreasureFiend.RestoreCopiedMarker(source,fiendCopy,row,byId,report))continue;
                    if ((row.CardId == "BE_771e" && source is Weapon && source.Card.Id == "BE_771"
                          || row.CardId == "BE_EVENT_108e" && source.Card.Id == "BE_EVENT_108")
                        && target is Controller discountOwner && row.Tag(GameTag.ZONE) == 1
                        && source.Id == creator && source.Controller == discountOwner
                        && row.Tag(GameTag.CONTROLLER) == discountOwner.PlayerId
                        && row.Tag((GameTag)1284) == source.Card.AssetId && row.Tag((GameTag)1556) == 1)
                    {
                        var layer = CthunRules.AddPermanentDiscount(discountOwner, source, row.CardId);
                        report.EntityMap[row.Id] = layer.Id;
                        report.Restored.Add($"{row.Id}:permanent_old_god_discount:{row.CardId}");
                        continue;
                    }
                    if(RestoreObservedAttachment(g,row,target,source,card,byId,entities,report))continue;
                    if(row.CardId=="EX1_145e") {
                        // Display child of Preparation's controller aura; do not install a second discount.
                        if(byId.TryGetValue(creator,out var parent)&&parent.CardId=="EX1_145o")report.Restored.Add($"{row.Id}:derived_aura_marker");
                        else report.Limitations.Add($"preparation_parent_missing:{row.Id}");
                        continue;
                    }
                    if(row.CardId=="BE_044e") {
                        if(target.Card[AssembleRules.FirstHalf]>0)report.Restored.Add($"{row.Id}:assembled_marker_bound_to_definition");
                        else report.Limitations.Add($"assembled_payload_missing:{row.Id}");
                        continue;
                    }
                    if(row.CardId=="JAIL_800hp1e") {
                        if (target.Controller.HeroPowers.Any(p => p?.Card.Id == "JAIL_800hp1")
                            && (turns?.Count > 0 || byId[target.Controller.Id].Tag(GameTag.TURN) >= 3))
                            report.Restored.Add($"{row.Id}:mug_discount_from_observed_turn_history");
                        else report.Limitations.Add($"mug_turn_history_missing:{row.Id}");
                        continue;
                    }
                    if(row.CardId=="CAP_407e"&&target is IPlayable preparable) {
                        PrepareRules.RestoreGrant(preparable,source);
                        report.Restored.Add($"{row.Id}:prepare_grant");continue;
                    }
                    if(row.CardId=="RLK_567e2"&&target is IPlayable held) {
                        HandProgressRules.EnrollHeldForm(held,row.CardId);
                        if(held.AppliedEnchantments?.Any(e=>e.Card.Id==row.CardId)==true)report.Restored.Add($"{row.Id}:held_form_and_after_cast_trigger");
                        else report.Limitations.Add($"held_form_not_in_hand:{row.Id}");
                        continue;
                    }
                    if(row.CardId=="TLC_515e") {
                        if(RestoreObservedDeckMap(g,row,target,source,card,byId,entities,choices,report,verificationFixture))continue;
                        report.Limitations.Add($"map_deck_candidate_binding_missing:{row.Id}");continue;
                    }
                    if(row.CardId is "TLC_435e" or "TLC_900e") {
                        var choice=choices?.LastOrDefault(x=>x.Source==creator&&x.Player==target.Controller.PlayerId
                            &&x.Selected.Length==1&&x.Selected[0]==num1);
                        var rejected=choice?.Offered.Except(choice.Selected).ToArray();
                        if(target is not Entities.Controller||source.Card.Id+"e"!=row.CardId||row.Tag(GameTag.TAG_ONE_TURN_EFFECT)==0
                            ||rejected==null||rejected.Length is <1 or >2
                            ||!entities.TryGetValue(num1,out var selected)||selected.Zone!=target.Controller.HandZone) {
                            report.Limitations.Add($"map_choice_relationship_missing:{row.Id}");continue;
                        }
                        bool available=rejected.All(id=>entities.TryGetValue(id,out var option)&&option.Zone==target.Controller.SetasideZone
                            &&!report.ImputedEntities.Contains(id));
                        if(!available&&(!verificationFixture||!RecordedMapOptions(rejected,target.Controller.PlayerId))) {
                            report.Limitations.Add($"map_choice_relationship_missing:{row.Id}");continue;
                        }
                        Generic.AddEnchantmentBlock(g,card,source,target,num1,available?rejected[0]:0);
                        var watch=target.AppliedEnchantments.Last(e=>e.Card.Id==row.CardId);
                        if(available&&rejected.Length==2)watch[GameTag.TAG_SCRIPT_DATA_ENT_1]=rejected[1];
                        if(!available)watch[DiscoverRealRules.ReplayUnknownOptions]=1;
                        watch.ExpireAtEndOfTurn();
                        report.EntityMap[row.Id]=watch.Id;
                        report.Restored.Add($"{row.Id}:"+(available?"map_verified_generated_candidates":"map_watcher_until_hidden_choice"));continue;
                    }
                    if(row.CardId=="TLC_464e") {
                        var choice=choices?.LastOrDefault(x=>x.Source==creator&&x.Player==target.Controller.PlayerId
                            &&x.Selected.Length==1&&x.Selected[0]==num1);
                        var rejected=choice?.Offered.Except(choice.Selected).ToArray();
                        if(choice==null||rejected.Length==0||rejected.Length>2||!entities.TryGetValue(num1,out var watched)
                            ||!(watched is IPlayable watchedCard)||watchedCard.Zone!=target.Controller.HandZone) {
                            report.Limitations.Add($"map_choice_relationship_missing:{row.Id}");continue;
                        }
                        bool available=rejected.All(id=>entities.TryGetValue(id,out var option)&&option.Zone==target.Controller.SetasideZone
                            &&!report.ImputedEntities.Contains(id));
                        if(!available&&(!verificationFixture||!RecordedMapOptions(rejected,target.Controller.PlayerId))) {
                            report.Limitations.Add($"map_choice_relationship_missing:{row.Id}");continue;
                        }
                        var watch=Enchantment.GetInstance(target.Controller,source,target,card);
                        watch[DiscoverRealRules.WatchedEntity]=watchedCard.Id;
                        watch[DiscoverRealRules.WatchedDefinition]=watchedCard.Card.AssetId;
                        watch[DiscoverRealRules.WatchedTurn]=g.Turn;
                        watch[DiscoverRealRules.Residence]=checked((int)g.HistoryFacts.Query.Residences(watchedCard.Id,Enums.Zone.HAND).LastOrDefault().EntrySequence);
                        if(available) {
                            watch[DiscoverRealRules.RetainedFirst]=rejected[0];
                            if(rejected.Length>1)watch[DiscoverRealRules.RetainedSecond]=rejected[1];
                        } else watch[DiscoverRealRules.ReplayUnknownOptions]=1;
                        report.EntityMap[row.Id]=watch.Id;
                        report.Restored.Add($"{row.Id}:"+(available?"map_retained_choices_and_play_watcher":"map_watcher_until_hidden_choice"));continue;
                    }
                    if(row.CardId=="GBL_002e"||row.CardId=="GBL_003e"||row.CardId=="CATA_153e"||row.CardId=="CATA_570e") {
                        // Final native cost/attack is restored below. No invented expiry or callback.
                        if(row.Tag(GameTag.TAG_ONE_TURN_EFFECT)!=0)report.Limitations.Add($"stat_duration_unmapped:{row.Id}");
                        else report.Restored.Add($"{row.Id}:persistent_native_stat_modifier:{row.CardId}");
                        continue;
                    }
                    if (row.CardId == "UNG_999t10e" && row.Tag((GameTag)1284) == 41054
                        && byId.TryGetValue(creator, out var adaptation) && adaptation.CardId == "UNG_999t10"
                        && byId.TryGetValue(row.Tag(GameTag.ATTACHED), out var mistTarget)
                        && mistTarget.Tags.TryGetValue(GameTag.STEALTH, out var stealth) && stealth == 0
                        && mistTarget.Tags.TryGetValue((GameTag)3619, out var temporaryStealth) && temporaryStealth == 0)
                    {
                        report.Restored.Add($"{row.Id}:expired_shrouding_mist_marker");
                        continue;
                    }
                    var genericIds=new[]{"EX1_145o","TIME_218e","CATA_479e","EDR_100t6e","DINO_406e","EDR_100te","RLK_567e2","CATA_563e2","CATA_567e","BE_009t3e","CATA_458e","JAIL_907e","JAIL_907e02","BE_EVENT_101e",
                        "CATA_471e","JAIL_906e","EDR_100t5e","DINO_429e","DREAM_05e","CATA_553e","EDR_970e","TRL_302e","SCH_270e","YOP_001e","UNG_999t10e"};
                    if (row.CardId == "EX1_414e" && target is Minion grommash && source == grommash && host == creator
                        && grommash.Card.Id is "EX1_414" or "CORE_EX1_414"
                        && grommash.Zone == grommash.Controller.BoardZone && !grommash.IsSilenced
                        && row.Tag(GameTag.ZONE) == 1 && row.Tag(GameTag.CONTROLLER) == grommash.Controller.PlayerId
                        && byId.TryGetValue(host, out var injured) && injured.Tag(GameTag.DAMAGE) > 0
                        && grommash.OngoingEffect is EnrageEffect enrage)
                    {
                        grommash._damage = injured.Tag(GameTag.DAMAGE);
                        var attachment = enrage.RestoreObservedSelf(row.CardId);
                        if (attachment == null)
                            report.Limitations.Add($"enrage_marker_binding_missing:{row.Id}");
                        else
                        {
                            report.EntityMap[row.Id] = attachment.Id;
                            report.Restored.Add($"{row.Id}:native_enrage_marker");
                        }
                        continue;
                    }
                    if(row.CardId=="END_022e"&&target is Minion seer&&seer.Card.Id=="END_022") {
                        // The intrinsic enrage aura was activated above; its child
                        // marker is not a second independent +2 spellpower buff.
                        report.Restored.Add($"{row.Id}:derived_enrage_marker");continue;
                    }
                    bool plainEnchant=card?.Power?.Enchant!=null&&card.Power.Trigger==null&&card.Power.Aura==null
                        &&card.Power.PowerTask==null&&card.Power.DeathrattleTask==null;
                    // A directly cast spirit has both a persistent stat modifier and a deathrattle actor.
                    // Transferred spirits need separate evidence for their creator.
                    bool directlyCastSpirit=row.CardId=="EDR_261e"&&source is Spell&&source.Id==creator
                        &&source.Card.Id=="EDR_261"&&row.Tag((GameTag)1284)==source.Card.AssetId
                        &&row.Tag(GameTag.CONTROLLER)==source.Controller.PlayerId&&row.Tag(GameTag.ZONE)==1
                        &&row.Tag(GameTag.TAG_ONE_TURN_EFFECT)==0&&target is Minion spiritHost
                        &&spiritHost.Zone==spiritHost.Controller.BoardZone;
                    bool directlyCastAvatar = row.CardId == "TIME_209t2e" && source is Spell
                        && source.Card.Id == "TIME_209t2" && source.Id == creator
                        && row.Tag((GameTag)1284) == source.Card.AssetId && row.Tag(GameTag.ZONE) == 1
                        && row.Tag(GameTag.TAG_ONE_TURN_EFFECT) == 1 && row.BoardEntryTurn == g.Turn
                        && row.Tag(GameTag.CONTROLLER) == source.Controller.PlayerId
                        && target is ICharacter && target.Controller == source.Controller
                        && (target == source.Controller.Hero || target.Zone == source.Controller.BoardZone);
                    bool directlyCastOverdrive = row.CardId == "BE_553e" && source is Spell
                        && source.Card.Id == "BE_553t" && source.Id == creator
                        && row.Tag((GameTag)1284) == source.Card.AssetId && row.Tag(GameTag.ZONE) == 1
                        && row.Tag(GameTag.TAG_ONE_TURN_EFFECT) == 1 && row.BoardEntryTurn == g.Turn
                        && row.Tag(GameTag.CONTROLLER) == source.Controller.PlayerId
                        && target is Minion boosted && boosted.Controller == source.Controller
                        && boosted.Zone == source.Controller.BoardZone;
                    bool directlyCastSteed = row.CardId == "UNG_952e" && source is Spell
                        && source.Id == creator && source.Card.Id is "CORE_UNG_952" or "UNG_952"
                        && row.Tag((GameTag)1284) == source.Card.AssetId
                        && row.Tag(GameTag.ZONE) == 1 && row.Tag(GameTag.TAG_ONE_TURN_EFFECT) == 0
                        && row.Tag(GameTag.CONTROLLER) == source.Controller.PlayerId
                        && target is Minion steedHost && steedHost.Zone == steedHost.Controller.BoardZone;
                    if(card==null||!genericIds.Contains(row.CardId)&&!plainEnchant&&!directlyCastSpirit&&!directlyCastAvatar&&!directlyCastOverdrive&&!directlyCastSteed) {report.Limitations.Add($"attachment_mapping_missing:{row.Id}:{row.CardId}");continue;}
                    if(row.CardId=="CATA_563e2"||row.CardId=="CATA_567e") {
                        if(!entities.TryGetValue(num1,out var captured)) {report.Limitations.Add($"captured_payload_missing:{row.Id}:{num1}");continue;}
                        num1=captured.Card.AssetId;
                    }
                    if(row.CardId=="WC_042e"&&source==target&&source.Card.Id=="CORE_WC_042"&&num1<1)num1=1;
                    int before=g.NextId; // Reserve a separator; never overlap native IDs.
                    Generic.AddEnchantmentBlock(g,card,source,target,num1,num2);
                    var actor=target.AppliedEnchantments?.LastOrDefault(e=>e.Id>before&&e.Card.Id==card.Id);
                    if(actor!=null) {
                        report.EntityMap[row.Id]=actor.Id;
                        if (row.CardId == "JAIL_101e" && target is Minion recipient
                            && row.Tag((GameTag)1284) == 124003 && row.Tag(GameTag.ZONE) == 1
                            && creator == source.Id && source.Card.Id == "JAIL_101"
                            && row.Tag(GameTag.CONTROLLER) == recipient.Controller.PlayerId)
                            recipient[BonusEffects.State] = 1;
                        if(row.CardId=="CATA_563e2"||row.CardId=="CATA_567e")
                            actor.CapturedCard=entities[row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1)].Card;
                        if(row.CardId=="CATA_567e"&&source?.Card.Id=="CATA_567"&&row.Tag((GameTag)1284)==122963
                            && (HeraldRules.IsSoldier(actor.CapturedCard)
                                || Balance3702.Enabled && ColossalRules.HasScriptedAppendageCost(actor.CapturedCard))
                            &&byId.TryGetValue(row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1),out var payload)
                            &&payload.Tag(GameTag.ZONE)==6&&payload.Tag(GameTag.CONTROLLER)==target.Controller.PlayerId
                            &&payload.Tag((GameTag)1565)==row.Tag(GameTag.ATTACHED)) {
                            int baseMagnitude=actor.CapturedCard[GameTag.TAG_SCRIPT_DATA_NUM_1];
                            int magnitude=payload.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1);
                            int factor=baseMagnitude>0&&magnitude%baseMagnitude==0?magnitude/baseMagnitude:0;
                            if(factor is 1 or 2 or 4) {
                                var stored=PayloadRules.PrepareCard(target.Controller,actor.CapturedCard);
                                var factorTag = HeraldRules.IsSoldier(actor.CapturedCard)
                                    ? HeraldRules.RealizedFactor : ColossalRules.RealizedFactor;
                                stored[factorTag] = factor;
                                actor[GameTag.TAG_SCRIPT_DATA_ENT_1]=stored.Id;
                                PayloadRules.Bind(actor,1,stored,CardSets.Client.Sets.Ascendance.ReturnPayload);
                            }
                        }
                        if(row.Tag(GameTag.TAG_ONE_TURN_EFFECT)!=0)actor.ExpireAtEndOfTurn();
                        report.Restored.Add($"{row.Id}:native_attachment:{actor.Card.Id}:trigger={actor.ActivatedTrigger!=null}:aura={actor.OngoingEffect!=null}");
                    }
                } catch(Exception ex) {report.Limitations.Add($"attachment_restore_error:{row.Id}:{ex.GetType().Name}:{ex.Message}");}
            }
            foreach(var row in rows.Where(e=>e.VerificationEnteredPlayEvent>=0).OrderBy(e=>e.VerificationEnteredPlayEvent)) {
                if(report.EntityMap.TryGetValue(row.Id,out int restoredId)
                    &&g.IdEntityDic.TryGetValue(restoredId,out var restored)&&restored is IPlayable)
                    restored.OrderOfPlay=g.NextOop;
            }
            bool RecordedMapOptions(int[] ids,int owner) => ids.Distinct().Count()==ids.Length&&ids.All(id=>
                byId.TryGetValue(id,out var row)&&row.Tag(GameTag.ZONE)==6&&row.Tag(GameTag.CONTROLLER)==owner);
            foreach(var dreadseed in entities.Values.OfType<Minion>().Where(m=>m.Zone?.Type==Enums.Zone.PLAY
                &&m.IsDormant&&m.Card.Id is "EDR_840t" or "EDR_840t1" or "EDR_840t2"))
                if(DormantRules.SleepGeneration(dreadseed)==0)
                    report.Limitations.Add($"dreadseed_timer_missing:{dreadseed.Id}:{dreadseed.Card.Id}");
            foreach(var row in rows.Where(r=>r.ObservedPrepare!=null&&r.Tag(GameTag.ZONE)==3))
                if(entities.TryGetValue(row.Id,out var preparedEntity)&&preparedEntity is IPlayable prepared) {
                    PrepareRules.RestoreObserved(prepared,row.ObservedPrepare.Paid,row.ObservedPrepare.Turn);
                    report.Restored.Add($"{row.Id}:prepare_from_recorded_payment:{row.ObservedPrepare.Paid}");
                }
            foreach(var row in rows.Where(r=>r.VerificationTemporaryHand&&r.Hidden&&r.Tag(GameTag.ZONE)==3))
                if(entities.TryGetValue(row.Id,out var temporaryEntity)&&temporaryEntity is IPlayable temporary
                    &&temporary is not (HeroPower or Enchantment)&&temporary.Zone==temporary.Controller.HandZone)
                    TemporaryRules.RestoreObserved(temporary);
            if (verificationFixture)
            {
                foreach (var row in rows.Where(r => r.Tag((GameTag)1284) == 69566
                    && r.Tag(GameTag.ZONE) == 3 && r.Tag((GameTag)1565) > 0))
                {
                    int creator = row.Tag(GameTag.CREATOR);
                    if (row.InitialDeckOwner != 0 || row.Tag(GameTag.DISPLAYED_CREATOR) != creator
                        || !entities.TryGetValue(row.Id, out var body) || body is not IPlayable copy || copy is Unknown
                        || !byId.TryGetValue(creator, out var conjurer) || conjurer.CardId != "CORE_EX1_193"
                        || conjurer.Tag(GameTag.CONTROLLER) != copy.Controller.PlayerId
                        || !byId.TryGetValue(row.Tag((GameTag)1565), out var original)
                        || original.InitialDeckOwner != copy.Controller.Opponent.PlayerId
                        || original.Tag(GameTag.CONTROLLER) != copy.Controller.Opponent.PlayerId
                        || (!original.Hidden && original.CardId != copy.Card.Id)) continue;
                    copy[PayloadRules.CopySourceController] = copy.Controller.Opponent.PlayerId;
                    g[PayloadRules.Tracking] |= 2;
                    report.Restored.Add($"{row.Id}:conjurer_opponent_deck_copy:{original.Id}");
                }
                foreach (var row in rows.Where(r => r.Tag((GameTag)1284) == 126055 && r.Tag((GameTag)1565) > 0))
                {
                    if (!entities.TryGetValue(row.Id, out var body) || body is not IPlayable copy || copy is Unknown
                        || !byId.TryGetValue(row.Tag(GameTag.CREATOR), out var azalina) || azalina.CardId != "JAIL_430"
                        || azalina.InitialDeckOwner != copy.Controller.PlayerId || row.InitialDeckOwner != 0
                        || !byId.TryGetValue(row.Tag((GameTag)1565), out var original)
                        || original.InitialDeckOwner != copy.Controller.Opponent.PlayerId
                        || (!original.Hidden && original.CardId != row.CardId)) continue;
                    copy[PayloadRules.CopySourceController] = copy.Controller.Opponent.PlayerId;
                    g[PayloadRules.Tracking] |= 2;
                    report.Restored.Add($"{row.Id}:azalina_opponent_deck_copy:{original.Id}");
                }
                foreach (var row in rows.Where(r => r.Tag((GameTag)1284) == 120477
                    && r.Tag(GameTag.ZONE) == 3 && r.Tag((GameTag)1565) > 0))
                {
                    int creator = row.Tag(GameTag.CREATOR);
                    int originalId = row.Tag((GameTag)1565);
                    if (row.Hidden || row.InitialDeckOwner != 0 || row.Tag(GameTag.LINKED_ENTITY) != originalId
                        || !entities.TryGetValue(row.Id, out var body) || body is not IPlayable copy || copy is Unknown
                        || !byId.TryGetValue(creator, out var fate) || fate.CardId != "TIME_432"
                        || fate.Tag(GameTag.CONTROLLER) != copy.Controller.PlayerId
                        || !byId.TryGetValue(originalId, out var original)
                        || original.InitialDeckOwner != copy.Controller.Opponent.PlayerId
                        || original.Tag(GameTag.CONTROLLER) != copy.Controller.Opponent.PlayerId
                        || (!original.Hidden && original.CardId != row.CardId)
                        || choices?.Any(choice => choice.Source == creator && choice.Player == copy.Controller.PlayerId
                            && choice.Selected.Length == 1 && choice.Selected[0] == row.Id
                            && choice.Offered.Contains(row.Id)) != true) continue;
                    copy[PayloadRules.CopySourceController] = copy.Controller.Opponent.PlayerId;
                    g[PayloadRules.Tracking] |= 2;
                    report.Restored.Add($"#{row.Id}:intertwined_fate_opponent_copy:{originalId}");
                }
                foreach (var row in rows.Where(r => r.Tag(GameTag.ZONE) == 3 && r.Tag(GameTag.POWERED_UP) == 1))
                    if (entities.TryGetValue(row.Id, out var host) && host is IPlayable held
                        && held.Card.Id is "JAIL_432" or "JAIL_433")
                        held[PayloadRules.HeldCopyPlayed] = 1;
            }
            foreach(var row in rows.Where(r=>r.ObservedCostEnchantments!=null&&r.Tag(GameTag.ZONE)==3))
                if(entities.TryGetValue(row.Id,out var discountedEntity)&&discountedEntity is IPlayable discounted) {
                    var evidence=row.ObservedCostEnchantments.Where(x=>x.CardId=="BE_221e2").ToArray();
                    int existing=discounted.AppliedEnchantments?.Count(e=>e.Card.Id=="BE_221e2"
                        ||e.Card.Id=="GBL_002e"&&e.Creator?.Card.Id=="BE_005")??0;
                    foreach(var entry in evidence.Skip(existing)) {
                        var source=entities.TryGetValue(entry.Source,out var creator)?creator as IPlayable:null;
                        if (source?.Card.Id == "BE_005" && discounted is Playable ritualTarget) {
                            CardSets.Client.Sets.RitualOfExcess.ApplyDiscount(source, ritualTarget);
                            report.Restored.Add($"{row.Id}:discount_from_recorded_draw:GBL_002e");
                            continue;
                        }
                        Generic.AddEnchantmentBlock(g,Cards.FromId(entry.CardId),source??discounted.Controller.Hero,discounted);
                        report.Restored.Add($"{row.Id}:discount_from_recorded_draw:{entry.CardId}");
                    }
                }
            foreach(var row in rows.Where(r=>r.VerificationHealthPaymentSource>0&&r.Hidden&&r.Tag(GameTag.ZONE)==3))
                if(entities.TryGetValue(row.Id,out var receiver)&&receiver is Minion generated
                    &&entities.TryGetValue(row.VerificationHealthPaymentSource,out var maker)&&maker is IPlayable source
                    &&source.Card.Id is "CATA_780t" or "CATA_155t" or "CATA_155t1"
                    &&!(generated.AppliedEnchantments?.Any(e=>e.Card.Id=="CATA_155e2")??false)) {
                    var actor=Enchantment.GetInstance(generated.Controller,source,generated,Cards.FromId("CATA_155e2"));
                    actor.ExpireAtEndOfTurn();
                    CostRules.AddPaymentOverride(generated,Costs.CostPaymentKind.Health,g.Turn,actor.Id);
                    report.Restored.Add($"{row.Id}:verified_hidden_health_payment:{source.Id}");
                }
            g.AuraUpdate();
            // Native recorded totals already include enchantments. Preserve installed removal effects,
            // then adjust base values only by the residual: never apply an observed buff twice.
            foreach(var row in rows)if(entities.TryGetValue(row.Id,out var entity)&&entity is Entity e) {
                bool oldGodFreeUsed=e is Minion activeGod&&OldGodRules.Catalog(activeGod.Card.Id).Length!=0
                    &&row.LastOldGodAbilityTurn==turn&&row.Tag(GameTag.EXTRA_ATTACKS_THIS_TURN)>0;
                bool maskedSerpent=e is Minion serpent&&serpent.IsDormant&&serpent.Card.Id=="EDR_840t2"
                    &&!serpent.IsSilenced&&serpent.AppliedEnchantments?.Any(a=>a.Card.Id=="EDR_840t2e1")==true;
                bool maskedGift = e is Minion sleepingGift && sleepingGift.IsDormant && !sleepingGift.IsSilenced
                    && sleepingGift.AppliedEnchantments?.Count(a => a.Card.Id == "EDR_100t13e" && a.Target == sleepingGift) == 1;
                bool CachedGiftKeyword(GameTag tag) => maskedGift && tag is (GameTag.DIVINE_SHIELD or GameTag.WINDFURY)
                    && row.DormantCachedTags.GetValueOrDefault(tag) == 1 && row.Tag(tag) == 0 && e[tag] > 0;
                var restoredGiftKeywords = row.DormantCachedTags.Keys.Where(CachedGiftKeyword).ToHashSet();
                if (e is Minion sleepingFiend && sleepingFiend.Card.Id == "CORE_BT_156" && sleepingFiend.IsDormant
                    && !sleepingFiend.IsSilenced && row.Tag(GameTag.RUSH) == 0 && sleepingFiend.Card[GameTag.RUSH] == 1
                    && sleepingFiend.AppliedEnchantments?.Count(a => a.Card.Id == "BT_737e" && a.Creator == sleepingFiend) == 1)
                {
                    e.NativeTags[GameTag.RUSH] = 1;
                    restoredGiftKeywords.Add(GameTag.RUSH);
                }
                if (e is Minion sleepingGiftBearer && sleepingGiftBearer.IsDormant && !sleepingGiftBearer.IsSilenced
                    && row.DormantCachedTags.GetValueOrDefault(GameTag.REBORN) == 1 && row.Tag(GameTag.REBORN) == 0
                    && sleepingGiftBearer.AppliedEnchantments?.Count(attachment =>
                        attachment.Card.Id == "EDR_100t9e" && attachment.Target == sleepingGiftBearer) == 1)
                {
                    e.NativeTags[GameTag.REBORN] = 1;
                    restoredGiftKeywords.Add(GameTag.REBORN);
                }
                if (e is Minion sleepingReborn && sleepingReborn.IsDormant && !sleepingReborn.IsSilenced
                    && sleepingReborn.AppliedEnchantments?.Any(a => a.Card.Id == "JAIL_850e"
                        && a.Creator?.Card.Id == "JAIL_850") == true)
                {
                    foreach (var tag in new[] { GameTag.REBORN, GameTag.DEATHRATTLE })
                    {
                        if (row.DormantCachedTags.GetValueOrDefault(tag) != 1 || row.Tag(tag) != 0
                            || tag == GameTag.DEATHRATTLE && sleepingReborn.Power?.DeathrattleTask == null)
                            continue;
                        e.NativeTags[tag] = 1;
                        restoredGiftKeywords.Add(tag);
                    }
                }
                foreach(var tag in row.Tags) {
                    if (restoredGiftKeywords.Contains(tag.Key)) continue;
                    if(tag.Key==GameTag.ENTITY_ID||tag.Key==GameTag.ZONE_POSITION||tag.Key==GameTag.ZONE||tag.Key==GameTag.CONTROLLER
                        ||tag.Key==CompositeLocationRules.ObservedEliseBattlecry
                        ||tag.Key==CardSets.Client.Sets.SpawnOfCthun.ObservedBattlecry||tag.Key==PrepareRules.ObservedPayment)continue;
                    // The controller pass has already converted native used mana to the engine's separate counters.
                    if(e is Entities.Controller&&tag.Key==GameTag.RESOURCES_USED)continue;
                    if(e is Entities.Controller controller&&tag.Key is (GameTag.SPELLPOWER_DOUBLE or GameTag.SPELL_HEALING_DOUBLE)) {
                        // The native scalar includes active controller auras. The runtime
                        // reads the source-bound effect and removes it when the staff breaks.
                        controller.NativeTags[tag.Key]=tag.Value-controller.ControllerAuraEffects[tag.Key];
                        continue;
                    }
                    if(maskedSerpent&&tag.Value==0&&tag.Key is GameTag.TAUNT or GameTag.LIFESTEAL) {
                        e.NativeTags.Remove(tag.Key);
                        continue;
                    }
                    e.NativeTags[tag.Key]=tag.Value-(e.AuraEffects?[tag.Key]??0);
                }
                // The runtime deliberately caches numeric and combat attributes separately from
                // NativeTags. Hydration must populate those caches without firing damage/buff events.
                if(e is Playable p) {
                    if (p is Minion band && band.Card.Id=="ETC_409" && band.Zone==band.Controller.BoardZone
                        && row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1)>0 && BonusEffects.Pool.Any(key=>row.Tag(key)!=0))
                        band[BonusEffects.State]=1;
                    if(p is Minion reborn&&reborn.Zone==reborn.Controller.BoardZone
                        &&row.Tag(GameTag.REBORN)==1&&row.Tag(GameTag.HAS_BEEN_REBORN)==1
                        &&((reborn.Card.Id=="CAP_800"&&reborn.AppliedEnchantments?.Any(a=>a.Card.Id=="CAP_801e2")==true)
                           ||reborn.Card.Id is "BE_996" or "JAIL_883")) {
                        // A new Reborn charge leaves the native historical bit set.
                        reborn[GameTag.HAS_BEEN_REBORN]=0;
                        report.Restored.Add($"{reborn.Id}:renewed_reborn_charge");
                    }
                    if(p.Zone==p.Controller.HandZone&&(row.VerificationPreparePayment>0||row.ObservedPrepare?.Paid>0)
                        &&entities.TryGetValue(row.Tag(GameTag.DISPLAYED_CREATOR),out var poster)
                        &&poster is IPlayable grantor&&grantor.Controller==p.Controller&&grantor.Card.Id=="CAP_407") {
                        PrepareRules.RestoreGrant(p,grantor);
                        report.Restored.Add($"{p.Id}:prepare_grant_from_wanted_poster");
                    }
                    if(row.VerificationPreparePayment>0&&row.Hidden&&p is not Unknown&&p.Zone==p.Controller.HandZone
                        &&p.Controller==g.CurrentPlayer&&p[GameTag.PREPARED]==0) {
                        p[GameTag.PREPARE]=1;
                        p[GameTag.DECK_ACTION_COST]=1;
                        p[PrepareRules.ObservedPayment]=row.VerificationPreparePayment;
                        report.Restored.Add($"{p.Id}:verified_prepare_payment:{row.VerificationPreparePayment}");
                    }
                    // Current-turn analysis scalar; it never fabricates the prior
                    // hand-residence ledger. The general historical blocker stays.
                    if(p.Card.Id=="FIR_911"&&row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1) is >=1 and <=3) {
                        p[(GameTag)990201]=row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1);
                        p[(GameTag)990202]=turn;
                        report.Restored.Add($"{p.Id}:current_turn_observed_draw_magnitude");
                    }
                    if(p is Weapon&&row.Tags.TryGetValue(GameTag.HEALTH,out int weaponDurability)
                        &&!row.Tags.ContainsKey(GameTag.DURABILITY))p[GameTag.DURABILITY]=weaponDurability;
                    if(p.Card.Id=="EDR_846"&&!row.Hidden&&p.Zone==p.Controller.HandZone&&row.Tag(GameTag.POWERED_UP)==1) {
                        CostRules.RestoreHeldDreamQualification(p);
                        report.Restored.Add($"{p.Id}:public_held_dream_qualification");
                    }
                    p.IsExhausted=row.Tag(GameTag.EXHAUSTED)!=0;
                    if(p is HeroPower&&p.Card.Id=="JAIL_EVENT_101hp"
                        &&row.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_1,out int powerDamage)&&powerDamage>=2)
                        p[CardSets.Client.Sets.SoulImmolation.Upgrades]=powerDamage-2;
                    bool retainedDeckCost=verificationFixture&&row.Hidden&&p.Zone==p.Controller.DeckZone
                        &&p.AppliedEnchantments?.Any(a=>a.Card.Id=="GBL_003e"
                            &&(a.Creator?.Card.Id=="BE_566" || a.Creator?.Card.Id=="BE_771" && a[(GameTag)1284]==131262)
                            ||a.Card.Id=="GBL_001e"&&a.Creator?.Card.Id=="CATA_190h")==true;
                    // Native publishes an effective deck quote for these cards, but the engine
                    // activates their intrinsic hand discount on entry. Keep restored attachments.
                    bool intrinsicEntryCost=verificationFixture&&row.Hidden&&p.Zone==p.Controller.DeckZone
                        && (p.Card.Id is "JAIL_503" or "JAIL_514"
                            || p.Card.Id == "JAIL_307" && p.Controller.DeckZone.Count >= 26
                                && row.Tag(GameTag.COST) == p.Card.Cost - 2
                                && (p.AppliedEnchantments == null || p.AppliedEnchantments.Count == 0));
                    if(!retainedDeckCost&&!intrinsicEntryCost&&row.Tags.TryGetValue(GameTag.COST,out int cost)&&p.Cost!=cost) {
                        if(p.AppliedEnchantments?.Any(a=>a.Card.Id=="BE_870e")==true)
                            report.Limitations.Add($"elemental_of_madness_cost_mismatch:{p.Id}:{cost}:{p.Cost}");
                        else if (verificationFixture && row.VerificationSpellweaverExpiry == turn
                            && p.Card.Id == "CATA_452" && cost == 0 && p.Zone == p.Controller.HandZone)
                            CostRules.AddModifier(p, EffectOperator.ADD, -p.Cost, expiryTurn: turn);
                        else CostRules.AddModifier(p,EffectOperator.ADD,cost-p.Cost);
                    }
                    if(p is Minion m&&m.Zone==m.Controller.BoardZone&&!m.HasCharge
                        &&(row.BoardEntryTurn==turn||row.Tag(GameTag.DORMANT_AWAKENED_THIS_TURN)!=0
                            ||m.IsRush&&row.Tag(GameTag.ATTACKABLE_BY_RUSH)!=0)) {
                        // Retail can retain EXHAUSTED for a summon that gained Rush afterwards.
                        // The explicit rush-only tag allows a minion target, subject to its attack budget.
                        if(m.IsRush) {
                            m.AttackableByRush=true;
                            if(!g.RushMinions.Contains(m.Id))g.RushMinions.Add(m.Id);
                            if(row.Tag(GameTag.ATTACKABLE_BY_RUSH)!=0&&m.Controller==g.CurrentPlayer
                                &&!m.IsDormant&&row.Tag(GameTag.NUM_ATTACKS_THIS_TURN)<CombatRules.AttackLimit(m)) {
                                m.IsExhausted=false;
                            }
                        } else m.IsExhausted=true;
                    }
                }
                if(e is BoardObject observedLocation) {
                    if(row.Tags.TryGetValue(GameTag.HEALTH,out int durability))observedLocation[GameTag.HEALTH]=durability;
                    observedLocation[GameTag.DAMAGE]=row.Tag(GameTag.DAMAGE);
                    if(observedLocation.Card.Id=="FIR_907"&&row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1) is >=1 and <=4)
                        observedLocation.Location.UsesCompleted=row.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1)-1;
                }
                if(e is Character character) {
                    // Maiev hides the +3/+3 layer in the native sleeping view.
                    int dormantBonus=character is Minion sleeper&&sleeper.IsDormant&&
                        sleeper.AppliedEnchantments?.FirstOrDefault(a=>a.Card.Id=="JAIL_850e") is Enchantment maiev&&
                        sleeper.AppliedEnchantments.Any(a=>a.Card.Id=="JAIL_850e2"&&a.Creator==maiev.Creator)?3:0;
                    if (character is Minion ogre && ogre.Card.Id == "TLC_253" && ogre.IsDormant
                        && ogre.AppliedEnchantments?.Any(a => a.Card.Id == "TLC_253e1" && a.Creator == ogre) == true)
                        dormantBonus += 2 * ogre.AppliedEnchantments.Count(a => a.Card.Id == "TLC_253e2"
                            && (a.Creator == ogre || a.Creator is Enchantment listener
                                && listener.Card.Id == "TLC_253e1" && listener.Target == ogre));
                    bool ogreRitual = character is Minion ritualOgre && ritualOgre.Card.Id == "TLC_253"
                        && ritualOgre.IsDormant && byId.TryGetValue(row.Tag(GameTag.CREATOR), out var spellReceipt)
                        && spellReceipt.CardId == "DINO_426" && row.Tag((GameTag)1284) == 118628
                        && ritualOgre.AppliedEnchantments?.Count(a => a.Card.Id == "DINO_426e" && a.Creator?.Card.Id == "DINO_426") == 1
                        && ritualOgre.AppliedEnchantments.All(a => a.Card.Id is "DINO_426e" or "TLC_253e" or "TLC_253e1" or "TLC_253e2");
                    if (restoredGiftKeywords.Count > 0)
                        report.Restored.Add($"{row.Id}:dormant_preserved_gift_keywords:{restoredGiftKeywords.Count}");
                    if (row.DormantCachedTags.Keys.Any(tag => !restoredGiftKeywords.Contains(tag)
                            && (!ogreRitual && dormantBonus == 0 || tag is not (GameTag.ATK or GameTag.HEALTH))))
                        report.Limitations.Add($"historical_rule_state:dormant_cached_tags_unmapped:{row.Id}");
                    bool preserveRitualLayer = character is Minion patriarch
                        && DormantRules.ShowsPrintedPatriarchStats(patriarch)
                        && row.Tag(GameTag.ATK) == patriarch.Card.ATK && row.Tag(GameTag.HEALTH) == patriarch.Card.Health;
                    if(!preserveRitualLayer && row.Tags.TryGetValue(GameTag.ATK,out int attack)) {
                        int weapon=character is Hero h&&h.Controller==g.CurrentPlayer?(h.Weapon?.AttackDamage??0):0;
                        // A zero shown by the client may floor a fully reconstructed negative value.
                        // Preserve it so that expiring a temporary -Attack layer restores the right total.
                        int baseAttack=character._modifiedATK??character.Card.ATK;
                        int auraAttack=character.AuraEffects?.ATK??0;
                        bool preserveFloor=attack==0&&dormantBonus==0&&baseAttack+auraAttack+weapon<0
                            &&character.AppliedEnchantments?.Any(a=>a.Card.Id=="EDR_970e")==true;
                        if (!preserveFloor) {
                            int effective = ogreRitual ? 2 + dormantBonus
                                : dormantBonus != 0 ? row.DormantCachedTags.GetValueOrDefault(GameTag.ATK, attack + dormantBonus) : attack;
                            character._modifiedATK = effective - auraAttack - weapon;
                        }
                    }
                    if (!preserveRitualLayer && row.Tags.TryGetValue(GameTag.HEALTH, out int health)) {
                        int effective = ogreRitual ? 3 + dormantBonus
                            : dormantBonus != 0 ? row.DormantCachedTags.GetValueOrDefault(GameTag.HEALTH, health + dormantBonus) : health;
                        character._modifiedHealth = effective - (character.AuraEffects?.Health ?? 0);
                    }
                    // Concealment may omit the DAMAGE reset when a minion is shuffled
                    // off the board. Damage belongs to a live board residence.
                    character._damage=character is Minion && row.Hidden
                        && character.Zone==character.Controller.DeckZone ? 0 : row.Tag(GameTag.DAMAGE);
                    // A bounced card's hand/deck actor can retain its old board tag.
                    // A later play starts a fresh attack budget.
                    character._numAttackThisTurn = character.Zone?.Type is Enums.Zone.HAND or Enums.Zone.DECK
                        ? 0 : Math.Max(0, row.Tag(GameTag.NUM_ATTACKS_THIS_TURN) - (oldGodFreeUsed ? 1 : 0));
                    if(character is Minion oldGod&&OldGodRules.Catalog(oldGod.Card.Id).Length!=0&&oldGod.Zone==oldGod.Controller.BoardZone) {
                        int used=0;
                        int[] nativeSlots={3140,3141,3142,4790};
                        int[] recipeSlots=oldGod.Card.Id=="BE_017"?new[]{1,3,0,2}:new[]{0,1,2,3};
                        for(int i=0;i<nativeSlots.Length;i++)
                            if(row.Tag((GameTag)nativeSlots[i])>0)used|=1<<recipeSlots[i];
                        if(oldGodFreeUsed)oldGod.NativeTags[GameTag.EXTRA_ATTACKS_THIS_TURN]=row.Tag(GameTag.EXTRA_ATTACKS_THIS_TURN)-1;
                        OldGodRules.RestoreObservedUse(oldGod,used,oldGodFreeUsed);
                    }
                    if(maskedSerpent)character._modifiedTaunt=null;
                    else if(row.Tags.TryGetValue(GameTag.TAUNT,out int taunt))
                        character._modifiedTaunt=taunt==0&&character is Minion dormant&&dormant.IsDormant
                            &&dormant.Card.Taunt&&!dormant.IsSilenced
                            ? (bool?)null : taunt>0&&!(character.AuraEffects?.Taunt??false);
                    if(row.Tags.TryGetValue(GameTag.STEALTH,out int stealth))character._modifiedStealth=stealth>0;
                    if(row.Tags.TryGetValue(GameTag.IMMUNE,out int immune))character._modifiedImmune=immune>0&&(character.AuraEffects?.Immune??0)==0;
                    // Retail publishes effective Elusive in tag 1211. Some entities
                    // also carry the legacy spell-target flag with a zero value.
                    if (row.Tags.TryGetValue((GameTag)1211, out int elusive)
                        || row.Tags.TryGetValue(GameTag.CANT_BE_TARGETED_BY_SPELLS, out elusive))
                        character._modifiedCantBeTargetedBySpells = elusive == 0
                            && character is Minion elusiveSleeper && elusiveSleeper.IsDormant
                            && elusiveSleeper.Card.CantBeTargetedBySpells && !elusiveSleeper.IsSilenced
                            ? (bool?)null : elusive > 0;
                }
            }
            // Hidden deck entities may not publish CATA_458e until drawn.
            foreach(var row in rows.Where(r=>r.KalecDeckBuffs>0 && r.Tag(GameTag.ZONE)==2)) {
                if(!entities.TryGetValue(row.Id,out var value)||value is not Spell spell)continue;
                int existing=spell.AppliedEnchantments?.Count(e=>e.Card.Id=="CATA_458e")??0;
                var source=entities.TryGetValue(row.KalecDeckSource,out var creator)?creator as IPlayable:spell.Controller.Hero;
                for(int i=existing;i<row.KalecDeckBuffs;i++)Generic.AddEnchantmentBlock(g,Cards.FromId("CATA_458e"),source??spell,spell);
                if(existing<row.KalecDeckBuffs)report.Restored.Add($"{row.Id}:kalec_hidden_deck_spellpower:{row.KalecDeckBuffs-existing}");
            }
            g.AuraUpdate();
            g.CurrentPlayer=currentPlayer==2?g.Player2:g.Player1;g.Step=Step.MAIN_ACTION;g.NativeTags[GameTag.NEXT_STEP]=(int)Step.MAIN_END;
            // This ledger has a known boundary but not the missing prior actions.
            g.HistoryFacts.InvalidateEvidence("Restored observed boundary; prior native history not fully translated.");
            g.HistoryFacts.RestoreObservedInitial(rows.Where(r=>r.RuleDeckOwner>0&&g.IdEntityDic.ContainsKey(r.Id))
                .Select(r=>new KeyValuePair<int,int>(r.Id,r.RuleDeckOwner==1?2:3)));
            g.HydratingObservedState=false;
            return report;
        }

        private static Card ObservedGolemDefinition(Card card,int cost,int attack,int health) =>
            card?.Id=="BE_561t"&&cost>0&&attack==cost&&health==cost
                ?card.WithBaseStats(cost,attack,health):card;
    }
}
