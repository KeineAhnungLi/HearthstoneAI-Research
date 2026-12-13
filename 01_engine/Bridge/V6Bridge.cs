// V6 experiment transport. Only the generated copy of Bridge includes this file.
using System.Security.Cryptography;
using System.Text.Json;
using HsSim;
using SabberStoneCore.Actions;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Model.Zones;

static partial class EngineProtocol
{
    sealed record V6Digests(string Deck, string[] Each, string Inventory, int[] Counts);
    sealed record V6Slot(Game Source, EventDecisionHost Host, Dictionary<string,object>[] Events,
        V6Digests Decks, bool[][] Locked, string[] LegalKeys, long Draws);
    static V6Slot v6;

    static void V6Allow(string command)
    {
        if (v6 == null) return;
        if (command is "v6_restore" or "v6_load" or "ai_state" or "state" or "public_minions" or "catalog") return;
        if (!ReferenceEquals(v6.Source,game) &&
            command is "v6_finish" or "act" or "plan_preview" or "ai_turn_preview" or "ai_guard" or "ai_lethal") return;
        throw new InvalidOperationException("Restore the V6 checkpoint or load a working branch first");
    }

    static string V6Hash(object value) =>
        Convert.ToHexString(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(value))).ToLowerInvariant();

    // Output audit commitments, never card IDs, card names, or a draw sequence.
    static V6Digests V6Inspect(Game source)
    {
        var decks=new[]{source.Player1.DeckZone,source.Player2.DeckZone};
        var rows=decks.Select(zone=>zone.Select(c=>new {
            id=c.Id, card=c.Card.Id, asset=c.Card.AssetId,
            attached=c.AppliedEnchantments?.Select(e=>new {id=e.Id, card=e.Card.Id}).ToArray()
        }).ToArray()).ToArray();
        var perDeck=rows.Select(cards=>V6Hash(cards)).ToArray();
        return new(V6Hash(perDeck),perDeck,
            V6Hash(rows.Select(cards=>cards.OrderBy(c=>c.id).ToArray()).ToArray()),
            rows.Select(cards=>cards.Length).ToArray());
    }

    static object V6Reply(V6Digests data, bool[][] locked) => new {
        state=Snapshot(), deckDigest=data.Deck, deckDigests=data.Each,
        inventoryDigest=data.Inventory, counts=data.Counts,
        lockedCounts=locked.Select(a=>a.Count(x=>x)).ToArray()
    };

    static object V6Mark(JsonElement request)
    {
        if (v6!=null || game==null || faulted || verificationOnly || observedRestore!=null || replay!=null
            || game.State==State.COMPLETE || game.Rewind!=null || eventHost==null || eventHost.Waiting
            || game.Player1.Choice!=null || game.Player2.Choice!=null
            || request.GetProperty("revision").GetInt32()!=revision)
            throw new InvalidOperationException("Expected an ordinary current action state");
        var keys=Legal().Select(Simulation.TaskKey).ToArray();
        if (keys.Length==0) throw new InvalidOperationException("No live actions");
        var decks=V6Inspect(game);
        var locks=decks.Counts.Select(n=>new bool[n]).ToArray();
        if (request.TryGetProperty("knownPositions",out var fixedSlots)) {
            if (fixedSlots.GetArrayLength()!=2) throw new ArgumentException("Expected two lists of known positions");
            for (int side=0; side<2; side++) {
                foreach (var position in fixedSlots[side].EnumerateArray()) {
                    int p=position.GetInt32();
                    if (p<0 || p>=locks[side].Length || locks[side][p])
                        throw new ArgumentException("Invalid or repeated top-relative position");
                    locks[side][p]=true;
                }
            }
        }
        var result=V6Reply(decks,locks);
        // Keep the real object, its RNG and its host untouched. Only clones run.
        v6=new(game,eventHost,events.ToArray(),decks,locks,keys,game.VerificationRandomDrawCount);
        return result;
    }

    // DeckZone.Shuffle implements Fisher-Yates by swapping existing references,
    // without a zone move, triggers, or an insert/remove. Its bound descends n..1.
    // Restrict the swap destinations to the remaining free slots. A pinned card
    // is never swapped, including at intermediate stages.
    static void V6Permute(Game branch, DeckZone deck, bool[] locked, Util.DeepCloneableRandom rng)
    {
        var before=deck.ToArray();
        int n=before.Length, call=0, cursor=0;
        if (n!=locked.Length || deck.DrawWithRandom) throw new InvalidOperationException("Unsupported draw order");
        var free=Enumerable.Range(0,n).Where(i=>!locked[n-1-i]).ToArray();
        branch.SetAnalysisRandomChoice(bound=>{
            int i=call++;
            if (bound!=n-i) throw new InvalidOperationException("Unexpected shuffle algorithm");
            if (locked[n-1-i]) return 0;
            if (free[cursor]!=i) throw new InvalidOperationException("Bad free position");
            int destination=free[rng.Next(cursor,free.Length)];
            cursor++;
            return destination-i;
        });
        try { deck.Shuffle(); }
        finally { branch.SetAnalysisRandomChoice(null); }
        if (call!=n || cursor!=free.Length) throw new InvalidOperationException("Incomplete permutation");
        var after=deck.ToArray();
        for (int i=0;i<n;i++)
            if (locked[n-1-i] && !ReferenceEquals(before[i],after[i]))
                throw new InvalidOperationException("A known deck position changed");
    }

    static void V6Switch(Game active, EventDecisionHost host)
    {
        if (!ReferenceEquals(v6.Host,eventHost)) eventHost?.Dispose();
        game=active;
        eventHost=host;
        events.Clear();
        events.AddRange(v6.Events);
        planTemplate=null;
        planSource=null;
        planRevision=-1;
        faulted=false;
        revision++;
    }

    static object V6Load(JsonElement request)
    {
        if (v6==null) throw new InvalidOperationException("No V6 checkpoint");
        long deckSeed=request.GetProperty("deckSeed").GetInt64();
        long futureSeed=request.GetProperty("futureSeed").GetInt64();
        var branch=v6.Source.CloneExact(history:false);
        if (V6Inspect(branch).Deck!=v6.Decks.Deck)
            throw new InvalidOperationException("Deck changed during clone");
        var ordering=new Util.DeepCloneableRandom(deckSeed);
        V6Permute(branch,branch.Player1.DeckZone,v6.Locked[0],ordering);
        V6Permute(branch,branch.Player2.DeckZone,v6.Locked[1],ordering);
        branch.SetRandomSeed(futureSeed);
        var decks=V6Inspect(branch);
        if (decks.Inventory!=v6.Decks.Inventory || branch.VerificationRandomDrawCount!=0
            || !GuardLegal(branch).Select(Simulation.TaskKey).SequenceEqual(v6.LegalKeys))
            throw new InvalidOperationException("Deck inventory, future RNG or legal actions changed");
        V6Switch(branch,new EventDecisionHost(branch));
        return V6Reply(decks,v6.Locked);
    }

    static object V6Restore()
    {
        var slot=v6 ?? throw new InvalidOperationException("No V6 checkpoint");
        V6Switch(slot.Source,slot.Host);
        v6=null;
        var data=V6Inspect(game);
        if (data.Deck!=slot.Decks.Deck || game.VerificationRandomDrawCount!=slot.Draws
            || !Legal().Select(Simulation.TaskKey).SequenceEqual(slot.LegalKeys))
            throw new InvalidOperationException("Source checkpoint changed");
        return V6Reply(data,slot.Locked);
    }

    // This is intentionally NOT a neural policy or the stochastic FinishRollout.
    static object V6Finish()
    {
        if (game==null || faulted || observedRestore!=null || verificationOnly || replay!=null)
            throw new InvalidOperationException("No usable reference rollout");
        var indices=new List<int>();
        while (game.State!=State.COMPLETE && indices.Count<500) {
            var choices=Legal();
            if (choices.Count==0) break;
            int best=0;
            double highest=ReferenceScore(choices[0]);
            for (int i=1;i<choices.Count;i++) {
                double score=ReferenceScore(choices[i]);
                if (score>highest) { best=i;highest=score; }
            }
            ActLegal(choices[best]);
            indices.Add(best);
        }
        return new {completed=game.State==State.COMPLETE,turn=game.Turn,actions=indices.Count,
            results=new[]{game.Player1.PlayState.ToString(),game.Player2.PlayState.ToString()},indices};
    }
}
