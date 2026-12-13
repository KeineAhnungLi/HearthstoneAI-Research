using System;
using System.Linq;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;

namespace SabberStoneCore.Model
{
    public partial class Game
    {
        private const GameTag VyranothOpaqueMember = (GameTag)32650;
        private const GameTag VyranothOpaqueSize = (GameTag)32651;
        private const GameTag VyranothOpaqueMinions = (GameTag)32652;

        public void InstallVerificationVyranothCohort(int player, int[] entities, int minions)
        {
            var owner = player switch { 1 => Player1, 2 => Player2, _ => throw new ArgumentOutOfRangeException(nameof(player)) };
            var ids = entities.ToHashSet();
            var members = owner.DeckZone.Where(entity => ids.Contains(entity.Id)).ToArray();
            if (ids.Count == 0 || ids.Count != entities.Length || members.Length != ids.Count
                || members.Any(entity => entity is not Unknown) || minions < 0 || minions > ids.Count)
                throw new InvalidOperationException("Invalid opaque Vyranoth cohort");
            foreach (var member in members)
                member.NativeTags[VyranothOpaqueMember] = 1;
            owner.NativeTags[VyranothOpaqueSize] = ids.Count;
            owner.NativeTags[VyranothOpaqueMinions] = minions;
        }

        internal static int VerificationVyranothDeckMinions(Controller owner)
        {
            if (!owner.NativeTags.TryGetValue(VyranothOpaqueSize, out var size))
                return 0;
            var members = owner.DeckZone.Where(entity => entity.NativeTags.ContainsKey(VyranothOpaqueMember)).ToArray();
            if (members.Length != size || members.Any(entity => entity is not Unknown))
                throw new InvalidOperationException("Opaque Vyranoth cohort changed during verification");
            return owner.NativeTags[VyranothOpaqueMinions];
        }
    }
}
