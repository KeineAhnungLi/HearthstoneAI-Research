#region copyright
// SabberStone, Hearthstone Simulator in C# .NET Core
// Copyright (C) 2017-2019 SabberStone Team, darkfriend77 & rnilva
//
// SabberStone is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as
// published by the Free Software Foundation, either version 3 of the
// License.
// SabberStone is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU Affero General Public License for more details.
#endregion
using System;
using SabberStoneCore.Actions;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;

namespace SabberStoneCore.Tasks.SimpleTasks
{
	public enum SummonSide
	{
		// summoning on the last position on the right side
		DEFAULT,

		// summoning left of the minion
		LEFT,

		// summoning right of the minion
		RIGHT,

		// summoning at the last position of the source
		DEATHRATTLE,

		// summoning at a given position in the stack number
		NUMBER,

		// summoning by spell, currently like default
		SPELL,

		// summoning on the right side and left side alternately.
		ALTERNATE
	}

	public class SummonTask : SimpleTask
	{
		private readonly bool _addToStack;
        private readonly bool _useReplacementSlot;
		private readonly int _amount = 1;

		public SummonTask(SummonSide side = SummonSide.DEFAULT, Card card = null, bool removeFromStack = false,
			bool addToStack = false, int amount = 1, bool useReplacementSlot = false)
		{
			Card = card;
			RemoveFromStack = removeFromStack;
			Side = side;
			_addToStack = addToStack;
			_amount = amount;
            _useReplacementSlot = useReplacementSlot;
		}

		public SummonTask(string cardId, SummonSide side = SummonSide.DEFAULT, bool addToStack = false)
		{
			Card = Cards.FromId(cardId);
			RemoveFromStack = false;
			Side = side;
			_addToStack = addToStack;
		}

		public SummonTask(string cardId, int amount, SummonSide side = SummonSide.DEFAULT)
		{
			Card = Cards.FromId(cardId);
			_amount = amount;
			Side = side;
		}

		public Card Card { get; set; }

		public bool RemoveFromStack { get; set; }

		public SummonSide Side { get; set; }

		public override TaskState Process(in Game game, in Controller controller, in IEntity source,
			in IPlayable target,
			in TaskStack stack = null)
		{
            if (Card?.Type == CardType.LOCATION ||
                (Card == null && stack?.Playables.Count > 0 && stack.Playables[0] is BoardObject))
                return TaskState.STOP;
			if (Card == null && stack?.Playables.Count == 0)
				return TaskState.COMPLETE;

			int alternateCount = 0;

			for (int i = 0; i < _amount; ++i)
			{
				if (controller.BoardZone.IsFull)
				{
					if (Card == null && stack?.Playables.Count > 0)
					{
						IPlayable m = stack.Playables[0];
						if (m.Zone == null)
							m.Controller.GraveyardZone.Add(stack.Playables[0]);
					}

					return TaskState.STOP;
				}

				Minion summonEntity = null;
				if (Card != null)
				{
					summonEntity = Entity.FromCard(controller, Card,
						new EntityData
						{
							{GameTag.ZONE, (int) Zone.PLAY},
							{GameTag.DISPLAYED_CREATOR, source.Id}
						}) as Minion;
					if (_addToStack)
						stack.AddPlayable(summonEntity);
				}
				else if (stack?.Playables.Count > 0)
				{
					summonEntity = stack.Playables[0] as Minion;
					if (RemoveFromStack) stack.Playables.Remove(summonEntity);
				}

				if (summonEntity == null)
				{
					if (game.Logging)
					{
						object cause = Card != null ? (object)Card : stack?.Playables.Count > 0 ? stack.Playables[0] : null;
						game.Log(LogLevel.WARNING, BlockType.POWER, "SummonTask",
							$"Cannot summon {cause}. Please Check the implementation of {source}.");
					}

					return TaskState.STOP;
				}

				int summonPosition = GetPosition(in source, Side, stack?.Number ?? 0, ref alternateCount, _useReplacementSlot);

				if (summonPosition > controller.BoardZone.SlotCount)
					summonPosition = controller.BoardZone.SlotCount;

				if (summonEntity.Untouchable)
					controller.BoardZone.Add(summonEntity, summonPosition);
				else
					Generic.SummonBlock.Invoke(game, summonEntity, summonPosition, source);
				if (Balance3702.Enabled && Side == SummonSide.DEATHRATTLE)
					game.RememberDeathrattleSummon(source as Minion ?? (source as Enchantment)?.Target as Minion, summonEntity);
			}

			return TaskState.COMPLETE;
		}

		public static int GetPosition(in IEntity source, in SummonSide side, in int number, ref int alternateCount, bool useReplacementSlot = false)
		{
            BoardObject location = source as BoardObject ?? (source as Enchantment)?.Target as BoardObject;
            if (location != null)
            {
                int position = location.Zone == location.Controller.BoardZone ? location.ZonePosition : location.LastBoardPosition;
                switch (side)
                {
                    case SummonSide.DEFAULT: case SummonSide.SPELL: return -1;
                    case SummonSide.NUMBER: position = number - 1; break;
                    case SummonSide.DEATHRATTLE: position = location.LastBoardPosition; break;
                    case SummonSide.RIGHT: if (location.Zone == location.Controller.BoardZone) position++; break;
                    case SummonSide.ALTERNATE:
                        position += alternateCount % 2 == 0 ? -alternateCount / 2 : alternateCount / 2 + 1;
                        alternateCount++;
                        break;
                }
                return Math.Min(position, source.Controller.BoardZone.SlotCount);
            }
			int summonPosition;

			switch (side)
			{
				case SummonSide.SPELL:
				case SummonSide.DEFAULT:
					return -1;
				case SummonSide.LEFT:
					if (source.Zone.Type == Zone.PLAY)
						summonPosition = ((Minion) source).ZonePosition;
					else
						summonPosition = ((Minion) source).LastBoardPosition;
					break;
				case SummonSide.RIGHT:
					if (source.Zone.Type == Zone.PLAY)
						summonPosition = ((Minion) source).ZonePosition + 1;
					else
						summonPosition = ((Minion) source).LastBoardPosition;
					break;
				case SummonSide.DEATHRATTLE:
                    var host = source as Minion ?? (source as Enchantment)?.Target as Minion;
                    if (host == null) goto default;
                    summonPosition = useReplacementSlot
                        ? DeathContextRules.ReplacementSlot(host) ?? host.LastBoardPosition
                        : host.LastBoardPosition;
                    var board = host.Controller.BoardZone;
					if (Balance3702.Enabled && host.Zone == board)
					{
						summonPosition = host.ZonePosition + 1;
						break;
					}
                    if (host.Zone != board)
                        while (summonPosition >= 0 && summonPosition < board.SlotCount)
                        {
                            var sibling = board.GetSlot(summonPosition);
                            if (!host.Game.IdEntityDic.TryGetValue(sibling[GameTag.DISPLAYED_CREATOR],out var spawner)
                                || spawner != host && (spawner as Enchantment)?.Target != host) break;
                            summonPosition++;
                        }
					break;
				case SummonSide.NUMBER:
					summonPosition = number - 1;
					break;
				case SummonSide.ALTERNATE:
					if (alternateCount % 2 == 0)
						summonPosition = ((Minion) source).ZonePosition - alternateCount / 2;
					else
						summonPosition = ((Minion) source).ZonePosition + alternateCount / 2 + 1;
					alternateCount++;
					break;
				default:
					throw new NotImplementedException();
			}

			if (summonPosition > source.Controller.BoardZone.SlotCount)
				summonPosition = source.Controller.BoardZone.SlotCount;

			return summonPosition;
		}
	}

	public class SummonNumberTask : SimpleTask
	{
		private readonly Card _card;
		private readonly bool _op;

		public SummonNumberTask(string cardId, bool opponent)
		{
			_card = Cards.FromId(cardId);
			_op = opponent;
		}


		public override TaskState Process(in Game game, in Controller controller, in IEntity source, in IPlayable target,
			in TaskStack stack = null)
		{
			if (_op)
				return new SummonOpTask(_card, stack.Number)
					.Process(in game, in controller, in source, in target, in stack);

			return new SummonTask(card: _card, amount: stack.Number)
				.Process(in game, in controller, in source, in target, in stack);
		}
	}
}
