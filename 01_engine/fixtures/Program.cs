using SabberStoneCore.Actions;
using SabberStoneCore.Config;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.PlayerTasks;

static void Check(bool value, string why)
{
    if (!value) throw new Exception(why);
    Console.WriteLine("OK " + why);
}
static Controller Start(int maxMana=10)
{
    var g = new Game(new GameConfig {
        RandomSeed=3, StartPlayer=1, Shuffle=false, SkipMulligan=true, History=true,
        Player1Deck=Enumerable.Repeat(Cards.FromId("CS2_182"),30).ToList(),
        Player2Deck=Enumerable.Repeat(Cards.FromId("CS2_182"),30).ToList()});
    g.StartGame();
    g.Player1.BaseMana=maxMana;
    return g.Player1;
}
static void Play(Controller p, string id)
{
    var src = Generic.DrawCard(p,Cards.FromId(id));
    var task = p.Options().First(t=>t.PlayerTaskType==PlayerTaskType.PLAY_CARD && t.Source?.Id==src.Id);
    Check(p.Game.Process(task),"legal play "+id);
}
static bool Menu(Controller p) => p.Choice?.Choices.Select(id=>p.Game.IdEntityDic[id].Card.Id)
    .SequenceEqual(new[]{"BE_013t1","BE_013t2","BE_013t3","BE_013t4"}) == true;

Check(new[]{"BE_EVENT_106","BE_EVENT_107","BE_EVENT_108","BE_EVENT_108e","BE_771e"}.All(id=>Cards.FromId(id).Implemented),
      "37.2 event definitions");
var active=OfflinePoolPolicy.LoadMeta("black-empire").BuildManifest(new[]{"TIME_052"});
var retired=OfflinePoolPolicy.LoadMeta("violet-hold").BuildManifest();
foreach(string cid in new[]{"BE_EVENT_106","BE_EVENT_107","BE_EVENT_108"}) {
    var card=Cards.FromId(cid);
    Check(OfflineCardPools.Candidates(active,card.Class,OfflinePoolFilter.Discover(card.Type),132347).Any(c=>c.Id==cid)
        && !OfflineCardPools.Candidates(active,card.Class,OfflinePoolFilter.Discover(card.Type),card.AssetId).Any(c=>c.Id==cid)
        && !retired.Standard.Any(m=>m.CardId==cid), "black-empire discover, self-exclusion and violet-hold isolation "+cid);
}
Check(!active.Standard.Any(m=>m.CardId is "BE_EVENT_104" or "BE_EVENT_105" or "BE_771e" or "BE_EVENT_108e"),
      "unreleased cards and non-collectibles not in standard pool");
Check(Balance3702.Id=="37.2.2-standard-260263-candidate1",Balance3702.Id);
var seal=Start(4);
seal.DeckZone.Add(Entity.FromCard(seal,Cards.FromId("BE_013")),0);
Play(seal,"BE_EVENT_106");
Check(seal.BaseMana==5 && seal.RemainingMana==0 && Menu(seal),"gain empty crystal then choose if Cthun in deck");
var empty=Start(4);
Generic.DrawCard(empty,Cards.FromId("BE_013"));
Play(empty,"BE_EVENT_106");
Check(empty.BaseMana==5 && empty.RemainingMana==0 && empty.Choice==null,"Cthun in hand does not qualify");
var latest = args[0]=="latest";
int yoggCost = latest?10:9;
int hooktailCost = latest?6:5;
int elementalHealth = latest?1:2;
var g = new Game(new GameConfig {
    RandomSeed=3, StartPlayer=1, Shuffle=false, SkipMulligan=true, History=true,
    Player1Deck=Enumerable.Repeat(Cards.FromId("CS2_182"),30).ToList(),
    Player2Deck=Enumerable.Repeat(Cards.FromId("CS2_182"),30).ToList()
});
g.StartGame();
var p = g.Player1;
foreach (var (id,cost) in new[]{("BE_009",yoggCost),("TIME_713",hooktailCost)}) {
    var hand = Generic.DrawCard(p,Cards.FromId(id));
    p.BaseMana=cost-1;
    Check(!p.Options().Any(t=>t.PlayerTaskType==PlayerTaskType.PLAY_CARD && t.Source?.Id==hand.Id), $"{id} unavailable at {cost-1}");
    p.BaseMana=cost;
    Check(p.Options().Any(t=>t.PlayerTaskType==PlayerTaskType.PLAY_CARD && t.Source?.Id==hand.Id), $"{id} available at {cost}");
}
var manifest=OfflinePoolPolicy.LoadMeta("black-empire").BuildManifest(new[]{"TIME_052"});
Check(manifest.Standard.Single(m=>m.CardId=="BE_009").Cost==yoggCost,"Yogg uses same cost in pool and hand");
Check(manifest.Standard.Single(m=>m.CardId=="TIME_713").Cost==hooktailCost,"Hooktail uses same cost in pool and hand");
var weapon=Generic.DrawCard(p,Cards.FromId("BE_349"));
Check(g.Process(p.Options().Single(t=>t.PlayerTaskType==PlayerTaskType.PLAY_CARD && t.Source?.Id==weapon.Id)),"equip Eyemaul");
var minion=(Minion)Entity.FromCard(p,Cards.FromId("CS2_182"));
Generic.SummonBlock(g,minion,-1,null);
minion.IsExhausted=false;
Check(g.Process(p.Options().Single(t=>t.PlayerTaskType==PlayerTaskType.MINION_ATTACK && t.Source?.Id==minion.Id && t.Target?.Id==p.Opponent.Hero.Id)),"friendly minion attacks");
Check(!p.BoardZone.Any(m=>m.Card.Id=="BE_349t"),"minion attack creates no Elementals");
Check(g.Process(HeroAttackTask.Any(p,p.Opponent.Hero)),"friendly hero attacks");
Check(p.BoardZone.Count(m=>m.Card.Id=="BE_349t" && m.AttackDamage==2 && m.Health==elementalHealth && m[GameTag.RUSH] == 1)==2,$"two 2/{elementalHealth} Rush Elementals");
