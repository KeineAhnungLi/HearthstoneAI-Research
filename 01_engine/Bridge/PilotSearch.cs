using System.Text.Json;
using HsSim;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.PlayerTasks;

static partial class EngineProtocol
{
    static List<PlayerTask> PilotLegal(Game branch) => Simulation.Legal(branch)
        .Where(task => task.PlayerTaskType != PlayerTaskType.CONCEDE).ToList();

    static string PilotKey(PlayerTask task)
    {
        var view = ActionView(task);
        return string.Join("|", new[] { "kind", "source", "target", "index", "choose", "option" }
            .Select(key => view.GetValueOrDefault(key)?.ToString() ?? ""));
    }

    static (Game branch, string reason) PilotWorld(JsonElement request, int sampleSeed,
        Dictionary<string, object> diagnostic = null, bool strictPublicOrigin = false)
    {
        var actor = game.CurrentPlayer;
        if (eventHost.Waiting || actor.Choice != null || actor.Opponent.SecretZone.Count != 0)
            return (null, "pending_choice_or_hidden_secret");
        var fair = FairBotState.Create(game, actor.PlayerId, sampleSeed, DeckStyle.Tempo,
            new FairOptions { TrackOwnDeck = true, MaterializeOwnDeckTriggers = true });
        var projected = fair.FingerprintGame;
        var enemy = projected.CurrentPlayer.Opponent;
        if (projected.CurrentPlayer.DeckZone.Any(card => card is Unknown))
            return (null, "own_deck_unknown");
        if (!request.GetProperty("prior").TryGetProperty(enemy.BaseClass.ToString(), out var list))
            return (null, "opponent_prior_missing");
        var cards = list.EnumerateArray().Select(item => item.GetString()).ToList();
        // Only the fair projection contributes revealed opponent card identities.
        var revealed = enemy.HandZone.Concat(enemy.BoardZone).Concat(enemy.GraveyardZone)
            .Concat(enemy.SecretZone).Concat(new[] { enemy.Hero.Weapon }.OfType<IPlayable>())
            .Where(card => card is not Unknown)
            .DistinctBy(card => card.Id).ToArray();
        var history = projected.HistoryFacts.Query;
        var publicAppearances = history.Events<HistoryCardFact>().Where(c => c.EntityId != 0 && c.DefinitionKnown
            && c is CardPlayedFact or MinionSummonedFact or MinionDiedFact).ToLookup(c => c.EntityId);
        string Generator(HandEnteredFact f) => publicAppearances[f.SourceId].LastOrDefault(c => c.Sequence <= f.Sequence)
            is HistoryCardFact source ? Cards.FromAssetId(source.DbfId).Id : null;
        var generatedProducts = new Dictionary<string, int>();
        if (diagnostic != null)
        {
            var start = history.Events<TurnStartedFact>().FirstOrDefault();
            var first = start?.Sequence ?? long.MaxValue;
            diagnostic["publicOriginEvents"] = new {
                startMissing = start == null,
                enemyShuffles = history.Shuffles().Count(f => f.DestinationControllerId == enemy.Id && f.Sequence >= first),
                enemyHandEntries = history.HandEntries().Where(f => f.ControllerId == enemy.Id && f.Sequence >= first
                    && f.EntryKind is not (HistoryHandEntryKind.Draw or HistoryHandEntryKind.TurnStartDraw))
                    .GroupBy(f => f.EntryKind.ToString()).ToDictionary(g => g.Key, g => g.Count()),
                generatedBy = history.HandEntries().Where(f => f.ControllerId == enemy.Id && f.Sequence >= first
                    && f.EntryKind == HistoryHandEntryKind.Generated)
                    .GroupBy(f => Generator(f) ?? "unknown")
                    .ToDictionary(g => g.Key, g => g.Count()),
                enemyDiscoveries = history.Discoveries().Count(f => f.ControllerId == enemy.Id),
                enemyTransfers = history.Transfers().Count(f => f.ControllerId == enemy.Id || f.FromControllerId == enemy.Id),
                formsByController = history.FormChanges().GroupBy(f => f.ControllerId == enemy.Id ? "enemy" : "other")
                    .ToDictionary(g => g.Key, g => g.Count()),
                enemyCollectibleSummons = history.Summons().Count(f => f.ControllerId == enemy.Id && f.FromPlayId == 0
                    && f.DefinitionKnown && Cards.FromAssetId(f.DbfId).Collectible)
            };
        }
        if (strictPublicOrigin)
        {
            var firstTurn = history.Events<TurnStartedFact>().FirstOrDefault();
            if (firstTurn == null || history.Shuffles().Any(f => f.DestinationControllerId == enemy.Id && f.Sequence >= firstTurn.Sequence)
                || history.Discoveries().Any(f => f.ControllerId == enemy.Id)
                || history.Transfers().Any(f => f.ControllerId == enemy.Id || f.FromControllerId == enemy.Id)
                || history.FormChanges().Any()
                || history.Summons().Any(f => f.ControllerId == enemy.Id && f.FromPlayId == 0 && f.DefinitionKnown
                    && Cards.FromAssetId(f.DbfId).Collectible))
                return (null, "public_origin_ambiguous");
            var opening = history.HandEntries().Where(f => f.ControllerId == enemy.Id && f.Sequence < firstTurn.Sequence).ToArray();
            var extra = opening.Where(f => f.EntryKind == HistoryHandEntryKind.Generated).ToArray();
            if (projected.FirstPlayer == null)
                return (null, "first_player_unknown");
            if (extra.Length != 0 && !(projected.FirstPlayer.Id != enemy.Id && extra.Length == 1 && extra[0].SourceId == 0
                && opening.Count(f => f.EntryKind == HistoryHandEntryKind.Draw && f.Sequence < extra[0].Sequence) == 4))
                return (null, "nonstandard_opening_hand_generation");
            foreach (var entry in history.HandEntries().Where(f => f.ControllerId == enemy.Id && f.Sequence >= firstTurn.Sequence
                && f.EntryKind is not (HistoryHandEntryKind.Draw or HistoryHandEntryKind.TurnStartDraw)))
            {
                string product = entry.EntryKind == HistoryHandEntryKind.Generated ? PublicHandKnowledge.FixedProduct(Generator(entry)) : null;
                if (product == null || cards.Contains(product))
                    return (null, "public_hand_source_ambiguous");
                generatedProducts[product] = generatedProducts.GetValueOrDefault(product) + 1;
            }
            // No guessing a slot or a private origin. All generated copies must already be accounted for
            // across the fair hand and public zones. Include the second player's pre-turn Coin if applicable.
            foreach (var product in generatedProducts)
            {
                int openingCopies = product.Key == "GAME_005" && projected.FirstPlayer?.Id != enemy.Id ? 1 : 0;
                if (revealed.Count(card => card.Card.Id == product.Key) != product.Value + openingCopies)
                    return (null, "public_generated_copies_unaccounted");
            }
        }
        if (diagnostic != null)
        {
            diagnostic["deck"] = enemy.DeckZone.Count;
            diagnostic["hand"] = enemy.HandZone.Select(card => new { card.Id,
                card = card is Unknown ? null : card.Card.Id }).ToArray();
            diagnostic["revealed"] = revealed.Select(card => new { card.Id, card = card.Card.Id,
                original = strictPublicOrigin ? null : history.KnownOrigin(card.Id, enemy.Id) }).ToArray();
            diagnostic["discoveries"] = projected.HistoryFacts.Query.Discoveries()
                .Where(row => row.ControllerId == enemy.Id && row.EntityIdsKnown)
                .Select(row => new { row.Sequence, row.SelectedEntityIds }).ToArray();
            diagnostic["openingEntries"] = projected.HistoryFacts.Query.HandEntries()
                .Where(row => row.ControllerId == enemy.Id && row.Turn <= 1)
                .Select(row => new { row.Sequence, row.Turn, row.EntityId, entry = row.EntryKind.ToString() }).ToArray();
        }
        foreach (var card in revealed)
        {
            if (!card.Card.Collectible || generatedProducts.ContainsKey(card.Card.Id))
                continue;
            // History has already been projected to the acting player's view.
            // Do not guess a missing origin from whether a card happens to be in the prior.
            bool? original = strictPublicOrigin ? true : history.KnownOrigin(card.Id, enemy.Id);
            if (original == null)
                return (null, "opponent_resource_origin_unknown");
            if (original.Value && !cards.Remove(card.Card.Id))
                return (null, "public_cards_outside_prior");
        }
        int handCount = enemy.HandZone.Count(card => card is Unknown);
        if (diagnostic != null)
        {
            diagnostic["remainingOriginal"] = cards.Count;
            diagnostic["unknownHandSlots"] = handCount;
            diagnostic["knownDeckSlots"] = enemy.DeckZone.Count(card => card is not Unknown);
        }
        if (cards.Count != handCount + enemy.DeckZone.Count || enemy.DeckZone.Any(card => card is not Unknown))
            return (null, "opponent_resource_origin_unknown");
        var random = new Random(sampleSeed);
        random.Shuffle(System.Runtime.InteropServices.CollectionsMarshal.AsSpan(cards));
        var branch = fair.Determinize(cards.Take(handCount).ToArray(), sampleSeed).FingerprintGame;
        var modeledEnemy = branch.CurrentPlayer.Opponent;
        var slots = modeledEnemy.DeckZone.ToArray();
        for (int index = 0; index < slots.Length; index++)
        {
            var definition = Cards.FromId(cards[handCount + index]);
            if (definition == null || definition.ChooseOne)
                return (null, "unsupported_hidden_deck_actor");
            var previous = slots[index];
            var replacement = SabberStoneCore.Model.Entities.Entity.FromCard(modeledEnemy, definition, id: previous.Id);
            modeledEnemy.DeckZone.Remove(previous);
            modeledEnemy.DeckZone.Add(replacement, index);
        }
        branch.SetRandomSeed(sampleSeed);
        return (branch, null);
    }

    static object PilotFork(JsonElement request)
    {
        string key = PilotKey(Legal()[request.GetProperty("index").GetInt32()]);
        var (branch, reason) = PilotWorld(request, request.GetProperty("hidden").GetInt32(), strictPublicOrigin: true);
        if (branch == null)
            return new { available = false, reason };
        var matches = PilotLegal(branch).Where(task => PilotKey(task) == key).ToArray();
        if (matches.Length != 1)
            return new { available = false, reason = "candidate_changed_after_projection" };
        eventHost.Dispose();
        game = branch;
        eventHost = new EventDecisionHost(game);
        game.SetRandomSeed(request.GetProperty("future").GetInt32());
        ActLegal(matches[0]);
        return new { available = true, state = Snapshot() };
    }

    static object PilotSearch(JsonElement request)
    {
        var choices = Legal();
        var indices = request.GetProperty("indices").EnumerateArray().Select(value => value.GetInt32()).ToArray();
        var keys = indices.Select(index => PilotKey(choices[index])).ToArray();
        if (keys.Distinct().Count() != keys.Length)
            return new { available = false, reason = "ambiguous_root_candidates" };
        var rows = new List<object>();
        int owner = game.CurrentPlayer.PlayerId;
        int style = request.TryGetProperty("style", out var config) ? config.GetInt32() : 0;
        foreach (var world in request.GetProperty("samples").EnumerateArray())
        {
            int hidden = world.GetProperty("hidden").GetInt32();
            int future = world.GetProperty("future").GetInt32();
            bool strict = request.TryGetProperty("strictPublicOrigin", out var mode) && mode.GetBoolean();
            var (projected, reason) = PilotWorld(request, hidden, strictPublicOrigin: strict);
            if (projected == null)
                return new { available = false, reason };
            for (int candidate = 0; candidate < indices.Length; candidate++)
            {
                var branch = projected.CloneExact();
                branch.SetRandomSeed(future);
                var matching = PilotLegal(branch).Where(task => PilotKey(task) == keys[candidate]).ToArray();
                if (matching.Length != 1)
                    return new { available = false, reason = "candidate_changed_after_projection" };
                var rng = new Random(future);
                int actions = 0;
                var next = matching[0];
                while (actions < 450)
                {
                    if (!Simulation.Process(branch, next))
                        return new { available = false, reason = "branch_action_failed" };
                    actions++;
                    if (branch.State == State.COMPLETE)
                        break;
                    var legal = PilotLegal(branch);
                    if (legal.Count == 0)
                        break;
                    next = legal.OrderByDescending(task => ReferenceScore(task) + rng.NextDouble() * 2.5
                        + (style == 1 && task.ActionTarget is Minion ? 6 : 0)).First();
                }
                if (branch.State != State.COMPLETE)
                    return new { available = false, reason = "branch_incomplete" };
                string outcome = (branch.Player1.PlayerId == owner ? branch.Player1 : branch.Player2).PlayState.ToString();
                rows.Add(new { candidate = indices[candidate], hidden, future, outcome, actions });
            }
        }
        return new { available = true, rows };
    }

    static object PilotPrivacy(JsonElement request)
    {
        var original = game;
        var enemyBefore = original.CurrentPlayer.Opponent;
        var before = string.Join("|", enemyBefore.DeckZone.Select(card => card.Card.Id));
        var first = PilotSearch(request);
        var replayed = PilotSearch(request);
        var twin = original.CloneExact();
        twin.SetRandomSeed(391007);
        twin.CurrentPlayer.Opponent.DeckZone.Shuffle();
        var after = string.Join("|", twin.CurrentPlayer.Opponent.DeckZone.Select(card => card.Card.Id));
        var handTwin = original.CloneExact();
        var projected = FairBotState.Create(original, original.CurrentPlayer.PlayerId, 391007, DeckStyle.Tempo,
            new FairOptions { TrackOwnDeck = true, MaterializeOwnDeckTriggers = true }).FingerprintGame;
        // Canonicalization renumbers masked entities but preserves their hand slots.
        var hand = handTwin.CurrentPlayer.Opponent.HandZone.Zip(projected.CurrentPlayer.Opponent.HandZone)
            .Where(pair => pair.Second is Unknown).Select(pair => pair.First).ToArray();
        var pair = hand.SelectMany((left, i) => hand.Skip(i + 1).Select(right => (left, right)))
            .FirstOrDefault(pair => pair.left.Card.Id != pair.right.Card.Id
                && pair.left.Card.Type == pair.right.Card.Type && !pair.left.Card.ChooseOne && !pair.right.Card.ChooseOne);
        bool handChanged = pair.left != null;
        if (handChanged)
            (pair.left.Card, pair.right.Card) = (pair.right.Card, pair.left.Card);
        object second, handResult = null;
        try
        {
            game = twin;
            second = PilotSearch(request);
            if (handChanged)
            {
                game = handTwin;
                handResult = PilotSearch(request);
            }
        }
        finally { game = original; }
        string Serialize(object value) => JsonSerializer.Serialize(value, Json);
        return new { privateDeckOrderChanged = before != after, equal = Serialize(first) == Serialize(second),
            privateHandIdentitiesChanged = handChanged, handEqual = handChanged && Serialize(first) == Serialize(handResult),
            repeated = Serialize(first) == Serialize(replayed), result = first };
    }
}
