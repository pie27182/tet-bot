import asyncio
import json
import os
import random
import time
import unittest
from collections import deque
from math import inf
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

import mino

from bot import items
from bot.adaptive import Adaptation, manner, skill_for
from bot.credentials import (credential_path, load_password, password_for, save_password)
from bot.player import Bot, OUT, START
from bot.engine import Bag, Board, Falling, GameRandom, Placement
from bot.protocol import (SHARED_BAG, Failure, confirmed_piece_seed,
                             json_request, send_json)
from bot.search import ONE_OF, SHAPES, Move, State, choose, features, learnt, pack, places, put
from bot.watched import LAYOUT, field

from .support import ServerTest


def drawn(*lines):
    """A field with these lowest rows."""
    return Board(Board().rows[:-len(lines)] + tuple(tuple(int(cell == "#") for cell in line)
                                                    for line in lines))


class EngineTest(unittest.TestCase):
    def test_desktop_game_rng(self):
        rng = GameRandom(1)
        self.assertEqual([rng.below(32768) for _ in range(5)], [41, 18467, 6334, 26500, 19169])

    def test_seeded_bag_matches_the_desktop_runtime_trace(self):
        bag = Bag(0)
        pieces = []
        for i in range(28):
            if i in (11, 16):
                bag.random.next()
            pieces.append(str(bag.next()))
        self.assertEqual("".join(pieces), "3451620153264036201546142530")
        self.assertIsNone(confirmed_piece_seed(b"T4Q?\0\0\0\0"))
        confirmed = confirmed_piece_seed(b"T4Q!\0\0\0\0")
        self.assertEqual(confirmed, 0)
        shared = Bag(confirmed)
        self.assertEqual("".join(str(shared.next()) for _ in range(10)), "3451620153")

    def test_marked_cells_rotate_and_can_be_collected(self):
        falling = Placement(0, rotation=1, x=3, y=12)
        cells = falling.wire({(1, 0): 0x13})["_2"]
        self.assertEqual(cells[6], 0x13)
        board = Board().with_piece(falling, {(1, 0): 0x13})
        self.assertEqual(board.rows[33][5], 0x13)
        self.assertEqual(items.effect(board, 5).rows[33][5], 0x0B)
        self.assertEqual(items.effect(board, 17).rows, Board().rows)

    def test_follow_refreshes_room_list_and_navigates_to_target(self):
        bot = Bot(["127.0.0.1"], 1, "bot", "Tet4Bot", tls=False)
        bot.follow = "captain"
        bot.channel_fields = dict(game_id="TET4", sub_id="arena", channel_id="channel")

        class Lobby:
            def __init__(self):
                self.sent = []

            def say(self, name, **fields):
                self.sent.append((name, fields))

        bot.lobby = Lobby()
        bot.refresh_rooms_if_due()
        self.assertEqual(bot.lobby.sent[0][0], "Channel_GetRoomListToS")

        bot.rooms = {12: SimpleNamespace(
            room=12, state=True, options="N000MNN", private=False,
            playing=False, limit=6,
            players=[SimpleNamespace(member="captain")],
        )}
        bot.navigate()
        self.assertEqual(bot.pending, "join")
        self.assertEqual(bot.lobby.sent[-1], (
            "Channel_GameJoinRoomToS",
            dict(member="Tet4Bot", room=12),
        ))

    def test_follow_explains_waiting_and_ineligible_rooms(self):
        bot = Bot(["127.0.0.1"], 1, "bot", "Tet4Bot", tls=False)
        bot.online_members = {"captain", "John1"}
        with self.assertRaises(Failure) as raised:
            bot.act("follow", ["john"], "owner")
        self.assertIn("Did you mean John1?", str(raised.exception))
        reply = bot.act("follow", ["captain"], "owner")
        self.assertIn("will join when they enter an eligible room", reply)
        self.assertIn("waiting for a room", bot.act("status", [], "owner"))

        bot.rooms = {7: SimpleNamespace(
            room=7, state=True, options="R000MNN", private=False,
            playing=False, limit=6,
            players=[SimpleNamespace(member="captain")],
        )}
        reply = bot.act("follow", ["captain"], "owner")
        self.assertIn("cannot enter room 7", reply)
        self.assertIn("No Item", reply)
        self.assertIn("room 7:", bot.act("status", [], "owner"))

        bot.rooms[7].options = "N000MNN"
        reply = bot.act("follow", ["captain"], "owner")
        self.assertIn("will join room 7", reply)
        self.assertIn("room 7)", bot.act("status", [], "owner"))

    def test_leave_waits_only_for_an_active_round(self):
        class Lobby:
            def __init__(self):
                self.sent = []

            def say(self, name, **fields):
                self.sent.append((name, fields))

        class Game:
            def __init__(self):
                self.sent = []

            def say(self, name, **fields):
                self.sent.append((name, fields))

        bot = Bot(["127.0.0.1"], 1, "bot", "Tet4Bot", tls=False)
        bot.lobby, bot.game = Lobby(), Game()
        bot.follow = "captain"
        bot.round_active = False
        assert bot.act("leave", [], "owner") == "Leaving for the lobby."
        assert bot.target == 0 and bot.leaving
        assert bot.game.sent == [("Room_ExitRoomToS", {"member": "Tet4Bot"})]
        bot.leaving = False
        bot.game.sent.clear()
        bot.follow = "captain"
        bot.round_active = True
        reply = bot.act("leave", [], "owner")
        assert "after the current round" in reply
        assert bot.target == 0 and not bot.leaving
        assert bot.game.sent == []

    def test_it_has_no_limit_and_starts_rounds_by_itself(self):
        bot = Bot(["127.0.0.1"], 1, "bot", "Tet4Bot", tls=False)
        self.assertEqual((bot.ppm, bot.auto_start), (inf, True))

    def test_generated_password_is_private_saved_and_reused(self):
        old = os.environ.pop("TET4_BOT_PASSWORD", None)
        try:
            with TemporaryDirectory() as directory:
                password, register, should_save = password_for(
                    "play.example.org", "bot4test", root=directory)
                self.assertTrue(register and should_save)
                self.assertGreaterEqual(len(password), 24)
                path = save_password("play.example.org", "bot4test", password,
                                     root=directory)
                self.assertEqual(path, credential_path("play.example.org", "bot4test",
                                                       root=directory))
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(load_password("play.example.org", "bot4test",
                                               root=directory), password)
                again = password_for("play.example.org", "bot4test", root=directory)
                self.assertEqual(again, (password, False, False))
                other = save_password("play.example.org", "bot5test", "another-password",
                                      root=directory)
                self.assertNotEqual(other, path)
                self.assertEqual(load_password("play.example.org", "bot4test",
                                               root=directory), password)
                os.environ["TET4_BOT_PASSWORD"] = "env-password"
                self.assertEqual(password_for("play.example.org", "bot4test",
                                              root=directory),
                                 ("env-password", False, True))
        finally:
            os.environ.pop("TET4_BOT_PASSWORD", None)
            if old is not None:
                os.environ["TET4_BOT_PASSWORD"] = old

    def test_hold_swaps_the_piece_and_preserves_the_queue(self):
        bot = Bot(["127.0.0.1"], 1, "bot", "Tet4Bot", tls=False)
        bot.round_bag = Bag(7)
        bot.preview = deque(bot.round_bag.next() for _ in range(10))
        bot.upcoming = bot.preview.popleft()
        first, after_first, held = bot.upcoming, bot.preview[0], 4
        self.assertEqual(bot.hold_piece(0), first)
        self.assertEqual((bot.held, bot.upcoming), (0, after_first))
        self.assertEqual(bot.hold_piece(held), 0)
        self.assertEqual((bot.held, bot.upcoming), (held, after_first))

    def test_seed_and_search_are_repeatable(self):
        first, second = Bag(7), Bag(7)
        order = [first.next() for _ in range(14)]
        self.assertEqual(order, [second.next() for _ in range(14)])
        self.assertEqual(set(order[:7]), set(range(7)))
        self.assertEqual(set(order[7:]), set(range(7)))
        state = State(pack(Board().rows))
        self.assertEqual(choose(state, order[:5], width=5), choose(state, order[:5], width=5))

    def test_the_search_finds_all_places_a_player_can_reach(self):
        chance = random.Random(1)
        for _ in range(60):
            heights = [chance.randrange(chance.choice((2, 6, 18))) for _ in range(10)]
            board = Board(Board().rows[:20] + tuple(
                tuple(int(20 - y <= heights[x] and chance.random() < .8) for x in range(10))
                for y in range(20))).cleared()[0]
            kind = chance.choice((0, 0, 1, 2, 3, 4, 5, 6))
            start = Placement(kind)
            by_keys, found = {}, {}
            for piece, _, spin in board.scored_paths(start, spins=True):
                cells = frozenset((piece.x + x, piece.y + y) for x, y in piece.cells)
                by_keys[cells] = max(spin, by_keys.get(cells, 0))
            for way in (None, (0, 1 << 21 * 16 + 6)):
                for turn, place, spin in places(pack(board.rows), kind, way):
                    cells = frozenset(Move(False, kind, turn, place, spin).cells())
                    found[cells] = max(spin, found.get(cells, 0))
                self.assertEqual(found, by_keys)

    def play(self, board, queue, **options):
        """The field after the first move, steered by keys; its rows and spin."""
        move = choose(State(pack(board.rows)), queue, **options)
        falling = Falling(move.kind)
        *keys, last = board.keys(falling, move.cells(), move.spin)
        for key in keys:
            self.assertFalse(falling.step(board, .033, 0, key))
        self.assertTrue(falling.step(board, .033, 0, last))
        self.assertEqual({(falling.piece.x + x, falling.piece.y + y) for x, y in falling.piece.cells},
                         move.cells())
        self.assertEqual(board.spin(falling.piece, falling.turn), move.spin)
        return *board.lock(falling.piece), move.spin

    def test_it_makes_a_spin_double(self):
        _, lines, spin = self.play(drawn(".....#....", "###...####", "####.#####",
                                         "#########.", "#########."), [0])
        self.assertEqual((lines, spin), (2, 2))

    def test_it_makes_a_spin_triple(self):
        _, lines, spin = self.play(drawn("..#.......", "...#######", "##.#######", "#..#######",
                                         "##.#######"), [0])
        self.assertEqual((lines, spin), (3, 2))

    def test_it_makes_four_rows_and_an_empty_field(self):
        after, lines, _ = self.play(drawn(*["####.#####"] * 4), [2])
        self.assertEqual((lines, after.rows), (4, Board().rows))

    def test_it_finishes_a_perfect_clear_opener(self):
        state, queue = State(pack(drawn("###....###", "###...####", "###..#####",
                                        "###...####").rows)), [0, 2, 1]
        while queue and state.field != pack(Board().rows):
            move = choose(state, queue, width=16)
            if move.hold and state.held is None:
                state = state._replace(held=queue.pop(0))
            elif move.hold:
                queue[0], state = state.held, state._replace(held=queue[0])
            queue.pop(0)
            state = state._replace(field=put(state.field, SHAPES[move.kind][move.turn], move.place)[0])
        self.assertEqual(state.field, pack(Board().rows))

    def test_the_network_knows_a_good_field(self):
        good, bad = drawn("###.######", "###.######"), drawn("###.######", ".#######..", "#.#.###.##")
        good, bad = (learnt(pack(board.rows), features(pack(board.rows)), 0, False, 5, False, 1,
                            *ONE_OF[None], *ONE_OF[0]) for board in (good, bad))
        self.assertGreater(good, bad)

    def test_it_does_not_always_play_the_same(self):
        state, queue = State(pack(Board().rows)), [1, 5, 6]
        moves = {choose(state, queue, random=random.Random(seed), **manner(1)) for seed in range(20)}
        self.assertGreater(len(moves), 1)
        # But never leaves the better move for a much worse one.
        ready = State(pack(drawn(*["####.#####"] * 4).rows))
        for seed in range(20):
            move = choose(ready, [2, 5, 6], random=random.Random(seed), **manner(1))
            self.assertEqual(put(ready.field, SHAPES[2][move.turn], move.place)[1], 4)

    def test_it_sees_no_more_than_a_player(self):
        bot = Bot(["127.0.0.1"], 1, "bot", "Tet4Bot", tls=False)
        bot.upcoming, *rest = (bot.bag.next() for _ in range(10))
        bot.preview = deque(rest)
        self.assertEqual(bot.seen(), [bot.upcoming, rest[0]])
        bot.sees = 6
        self.assertEqual(bot.seen(), [bot.upcoming, *rest[:5]])

    def test_hold_only_as_often_as_allowed(self):
        state = State(pack(drawn(*["####.#####"] * 4).rows), held=2, swaps=1)
        self.assertTrue(choose(state, [1, 5, 6], depth=1).hold)
        self.assertFalse(choose(state._replace(swaps=0), [1, 5, 6], depth=1).hold)

    def test_the_field_for_those_who_watch(self):
        board = Board().rise((3,))
        shown = LAYOUT.unpack(field(2, board, Placement(1, 0, 3, -1), {}, 2, deque([0] * 9), None, [5]))
        mark, _, first, seat, cells, piece, x, y, following, hold, items_, count, last = shown
        self.assertEqual((mark, first, seat, x, y, count, last), (b"HOC2", 1, 2, 3, -1, 1, 1))
        self.assertEqual(cells, bytes(190) + bytes([15] * 3 + [0] + [15] * 6))
        self.assertEqual((sum(map(bool, piece)), following[:16].count(5), hold), (4, 4, bytes(16)))

    def test_it_plays_as_well_as_the_other(self):
        adaptive = Adaptation()
        adaptive.begin({1: "quiet", 2: "fast"}, start=0)
        adaptive.samples[1].placed.extend(range(0, 20, 4))
        adaptive.samples[2].placed.extend(at / 2 for at in range(40))
        pace, skill = adaptive.target({2}, now=20, limit=240)
        adaptive.samples[2].garbage.extend([(7, 4), (13, 5), (19, 4)])
        self.assertGreater(adaptive.target({2}, now=20, limit=240)[1], skill)
        slow, weak = adaptive.target({1}, now=20, limit=240)
        self.assertGreater(pace, slow)
        self.assertEqual(adaptive.target({2}, now=20, limit=42)[0], 42)
        # Who is about to lose is pressed less, and the bot tries harder if it is itself.
        self.assertLess(adaptive.target({2}, now=20, limit=240, lead=.5)[1],
                        adaptive.target({2}, now=20, limit=240, lead=-.5)[1])

    def test_speed_has_to_do_what_skill_cannot(self):
        adaptive = Adaptation()
        adaptive.begin({1: "strong"}, start=0)
        adaptive.samples[1].placed.extend(at / 2 for at in range(40))
        adaptive.samples[1].garbage.extend((at, 6) for at in range(20))
        pace, skill = adaptive.target({1}, now=20, limit=240)
        self.assertEqual(skill, 1)
        self.assertGreater(pace, 120)
        self.assertEqual(adaptive.target({1}, now=20, limit=150), (150, 1))

    def test_it_learns_from_round_to_round(self):
        def result(name, rank, void=False):
            return SimpleNamespace(member=name, rank=rank, left=False, void=void)

        adaptive = Adaptation()
        for _ in range(2):
            adaptive.begin({1: "quiet", 2: "fast"}, start=0)
            adaptive.samples[1].placed.extend(range(0, 20, 4))
            adaptive.samples[2].placed.extend(range(20))
            adaptive.finish([result("fast", 1), result("bot", 2), result("quiet", 3)], "bot", 20)
        fast, quiet = adaptive.memory["fast"], adaptive.memory["quiet"]
        self.assertGreater(fast.effort, 0)
        self.assertLess(quiet.effort, 0)
        self.assertGreater(fast.pace, quiet.pace)
        adaptive.begin({0: "quiet", 1: "fast"}, start=100)
        self.assertGreater(adaptive.target({1}, 100, 240), adaptive.target({0}, 100, 240))
        adaptive.finish([result("fast", 2), result("bot", 1, void=True)], "bot", 110)
        self.assertEqual(adaptive.memory["fast"].rounds, 2)

    def test_more_skill_thinks_more_and_slips_less(self):
        less, more = manner(skill_for(.1)), manner(skill_for(.3))
        self.assertLess(less["width"] * less["depth"], more["width"] * more["depth"])
        self.assertGreater(less["slips"], more["slips"])

    def test_gravity_and_lock_use_time(self):
        board = Board()
        live = Falling(1)
        self.assertFalse(live.step(board, .2, 0))
        self.assertEqual(live.piece.y, -2)
        self.assertFalse(live.step(board, .9, 0))
        self.assertFalse(live.step(board, .11, 0))
        self.assertEqual(live.piece.y, -1)
        live.piece = board.landing(live.piece)
        self.assertFalse(live.step(board, .01, 0))
        self.assertFalse(live.step(board, .49, 0))
        self.assertTrue(live.step(board, .02, 0))

    def test_normal_attack_tables(self):
        self.assertEqual(mino.sent(3, 2, 10), 4)
        self.assertEqual(mino.sent(4, 2, 75), 6)
        self.assertEqual(mino.sent_by_combo(5, 6, 10), 1)


class BotTest(ServerTest):
    async def eventually(self, predicate):
        async with asyncio.timeout(7):
            while not predicate():
                await asyncio.sleep(.035)

    @staticmethod
    def pieces(bot):
        """The first that it got; one may be on hold by now."""
        first = [] if bot.held is None else [bot.held]
        return [*first, bot.falling.piece.kind, bot.upcoming, *bot.preview][:11]

    async def test_real_server_chat_follow_and_game(self):
        controller = await self.player("captain")
        stranger = await self.player("stranger")
        room = await controller.create_room(options="N000MNN", limit=3)
        bot = Bot([self.host], 1, "botaccount", "Tet4Bot", ["captain"], tls=False)
        bot.auto_start = False
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: room in bot.rooms and bot.whisper)
        tell = await self.whispering("captain")
        (await self.whispering("stranger"))("leave")
        await asyncio.sleep(.15)
        self.assertIsNone(bot.target)
        for line in "!bot leave", "leave":                  # the chat is not for it
            controller.lobby.say("Chatting_HanChatStringToS", chat=dict(text=dict(message=line)))
        tell("follow")                                      # whoever says so
        await self.eventually(lambda: bot.room_id == room and bot.seat is not None)
        await asyncio.sleep(.55)
        tell("speed 80")
        await self.eventually(lambda: bot.ppm == 80)
        await asyncio.sleep(.55)
        tell("speed 120")
        await self.eventually(lambda: bot.ppm == 120)
        await stranger.join_room(room)
        controller.room.say("Room_OrderTypeLetsGameStartTetris",
                            players=["captain", "Tet4Bot", "", "", "", ""], teams=[0] * 6)
        await controller.room.hear(START)
        piece = await controller.room.hear("Room_OrderTypePolyMinoPutTetris")
        self.assertEqual((piece.seat, sum(bool(cell) for cell in piece._2)), (1, 4))
        board = await stranger.room.hear("Room_OrderTypeBasicDataTetris")
        self.assertEqual((board.seat, len(board._7), len(board._8)), (1, 200, 200))
        self.assertEqual((board.to, board.combo), (2, 0))
        controller.room.say("Room_OrderTypeGarbageSendTetris", seat=0, _1=2, _2=4, _3=2)
        risen = await controller.room.hear("Room_OrderTypeLineUpTetris")
        self.assertEqual((risen._2, risen._3, risen._4), (1, 4, 2))
        self.assertEqual(bot.board.rows[-1], (15, 15, 15, 15, 0, 15, 15, 15, 15, 15))
        await controller.die()
        done = await controller.room.hear(OUT)
        self.assertEqual(done.seat, 1)
        await self.eventually(lambda: not bot.round_active)
        tell("leave")
        await self.eventually(lambda: bot.room_id is None)
        self.assertFalse(running.done())

    async def test_the_first_server_that_is_there(self):
        bot = Bot(["127.9.9.9", self.host], None, "botaccount", "Tet4Bot", tls=False)
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: bot.whisper)
        self.assertEqual(self.online("botaccount").name, "Tet4Bot")

    async def test_team_item_round_filters_friendly_garbage_and_applies_enemy_item(self):
        captain, sidekick = await self.in_room("captain", "sidekick")
        bot = Bot([self.host], 1, "botaccount", "Tet4Bot", ["captain"], tls=False)
        bot.auto_start = False
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: 1 in bot.rooms and bot.whisper)
        (await self.whispering("captain"))("join 1")
        await self.eventually(lambda: bot.seat == 2)
        captain.room.say("Room_OrderTypeTeamSetAutoTetris", seat=2, team=1)
        team = await captain.room.hear("Room_OrderTypeChangeTeamTetris")
        self.assertEqual((team.seat, team.team), (2, 1))
        captain.room.say("Room_AlterRoomToS", title="room", options="Y010MNN")   # as the client's
        await self.eventually(lambda: bot.room_options.startswith("Y01"))
        captain.room.say("Room_OrderTypeLetsGameStartTetris",
                         players=["captain", "sidekick", "Tet4Bot", "", "", ""],
                         teams=[2, 1, 1, 0, 0, 0])
        await self.eventually(lambda: bot.round_active and bot.item_round)
        self.assertIn(2, bot.players)
        sidekick.room.say("Room_OrderTypeGarbageSendTetris", seat=1, _1=3, _2=4, _3=2)
        await captain.room.hear("Room_OrderTypeGarbageSendTetris")
        captain.room.say("Room_OrderTypeItemUseTetris", seat=0, _1=2, _2=0, _4=1)
        applied = await captain.room.hear("Room_OrderTypeItemApplyTetris")
        risen = await captain.room.hear("Room_OrderTypeLineUpTetris")
        self.assertEqual((applied.seat, applied._1, risen._2, risen._4), (2, 0, 2, 2))
        self.assertEqual(sum(map(any, bot.board.rows)), 2)


    async def test_it_stays_in_its_room_for_whoever_comes(self):
        captain, guest = await self.player("captain"), await self.player("guest")
        room = await captain.create_room(options="N000MNN", limit=3)
        bot = Bot([self.host], None, "botaccount", "Tet4Bot", ["captain"], tls=False)
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: room in bot.rooms and bot.whisper)
        (await self.whispering("captain"))(f"join {room}")
        await self.eventually(lambda: bot.seat == 1)
        captain.room.say("Room_ExitRoomToS", member="captain")
        await captain.room.hear("Room_DeleteMemberToC")
        captain.lobby.close()
        await self.eventually(lambda: "captain" not in bot.online_members)
        self.assertEqual((bot.room_id, bot.room_host, len(bot.members)), (room, "Tet4Bot", 1))
        for command in "leave", "follow", "release":
            (await self.whispering("guest"))(command)
        await guest.join_room(room)
        with mock.patch("bot.player.ROUND_PAUSE", 2):       # time to leave before the next round
            await guest.room.hear(START)
            await guest.die(seat=0)
            await guest.room.hear("Room_OrderTypeLetsGameEndTetrisToC")
            over = time.monotonic()
            await guest.room.hear(START)
            self.assertGreater(time.monotonic() - over, 1.8)
        guest.room.say("Room_ExitRoomToS", member="guest")
        await self.eventually(lambda: len(bot.members) == 1 and not bot.round_active)
        self.assertEqual((bot.room_id, bot.target, bot.follow), (room, None, None))

    async def test_follow_moves_with_target_between_rooms(self):
        controller = await self.player("captain")
        bot = Bot([self.host], 1, "botaccount", "Tet4Bot", ["captain"], tls=False)
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: bot.whisper)
        room = await controller.create_room(options="N000MNN", limit=3)
        (await self.whispering("captain"))("follow captain")
        await self.eventually(lambda: bot.room_id == room and bot.seat is not None)
        controller.room.say("Room_ExitRoomToS", member="captain")
        await controller.room.hear("Room_DeleteMemberToC")
        next_room = await controller.create_room(options="N000MNN", limit=3)
        self.assertNotEqual(next_room, room)
        await self.eventually(lambda: bot.room_id == next_room and bot.seat is not None)
        self.assertEqual(bot.follow, "captain")

    async def test_adaptive_model_learns_between_rounds(self):
        controller = await self.player("captain")
        room = await controller.create_room(options="N000MNN", limit=2)
        bot = Bot([self.host], 1, "botaccount", "Tet4Bot", ["captain"], tls=False, speed=120, seed=0)
        bot.auto_start = False
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: room in bot.rooms and bot.whisper)
        tell = await self.whispering("captain")
        tell("status")
        self.assertIn("adaptive", await tell.answer())
        await asyncio.sleep(.55)
        tell(f"join {room}")
        await self.eventually(lambda: bot.room_id == room and bot.seat == 1)
        async def start():
            controller.room.say("Room_OrderTypeLetsGameStartTetris",
                                players=["captain", "Tet4Bot", "", "", "", ""], teams=[0] * 6)
            await controller.room.hear(START)
            await self.eventually(lambda: bot.round_active)

        await start()
        _, skill = bot.adaptive_target(time.monotonic())
        board = Board()
        piece = board.landing(Placement(1))
        controller.room.say("Room_OrderTypePolyMinoPutTetris", seat=0, **piece.wire())
        await self.eventually(lambda: len(bot.adaptation.samples[0].placed) == 1)
        async with asyncio.timeout(7):
            while (answer := await controller.room.hear("Room_OrderTypePolyMinoPutTetris")).seat != 1:
                pass
        self.assertEqual(sum(map(bool, answer._2)), 4)
        after, _ = board.lock(piece)
        second = after.landing(Placement(2))
        controller.room.say("Room_OrderTypePolyMinoPutTetris", seat=0, **second.wire())
        await self.eventually(lambda: len(bot.adaptation.samples[0].placed) == 2)
        await controller.die()
        await self.eventually(lambda: not bot.round_active)
        self.assertEqual(bot.adaptation.memory["captain"].rounds, 1)
        expected = Bag(bot.random.state)
        await start()
        await self.eventually(lambda: len(bot.preview) == 9)
        self.assertEqual(self.pieces(bot),
                         [expected.next() for _ in range(11)])
        self.assertLess(bot.adaptive_target(time.monotonic())[1], skill)

    async def test_bot_can_host_a_round_with_a_confirmed_shared_bag(self):
        controller = await self.player("captain")
        controller.room_capability = SHARED_BAG
        bot = Bot([self.host], 1, "botaccount", "Tet4Bot", ["captain"], tls=False)
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: bot.whisper)
        (await self.whispering("captain"))("create")
        await self.eventually(lambda: bot.room_id is not None and bot.seat == 0)
        await controller.join_room(bot.room_id)
        reply = await controller.room.hear(START)
        self.assertEqual(reply.players[:2], ["Tet4Bot", "captain"])
        self.assertEqual(reply.map, "노맵")
        seed = confirmed_piece_seed(reply.cells)
        self.assertIsNotNone(seed)
        await self.eventually(lambda: len(bot.preview) == 9)
        expected = Bag(seed)
        self.assertEqual(self.pieces(bot),
                         [expected.next() for _ in range(11)])

    async def test_host_auto_starts_when_any_second_player_is_ready(self):
        controller = await self.player("captain")
        guest = await self.player("guest")
        bot = Bot([self.host], 1, "botaccount", "Tet4Bot", ["captain"], tls=False)
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: bot.whisper)
        tell = await self.whispering("captain")
        tell("create")
        await self.eventually(lambda: bot.room_id is not None and bot.seat == 0)
        while await tell.answer() != f"I joined room {bot.room_id}.":
            pass
        await guest.join_room(bot.room_id)
        started = await guest.room.hear(START)
        self.assertEqual(started.players[:2], ["Tet4Bot", "guest"])

    async def test_invitation_makes_the_bot_join_without_a_command(self):
        controller = await self.player("captain")
        room = await controller.create_room(options="N000MNN", limit=3)
        bot = Bot([self.host], 1, "botaccount", "Tet4Bot", ["captain"], tls=False)
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: "Tet4Bot" in bot.online_members and bot.whisper)
        controller.lobby.say("Channel_InviteGameToMemberToS", room=room, message="join",
                             target="Tet4Bot")
        await self.eventually(lambda: bot.room_id == room and bot.seat == 1)

    async def test_unrestricted_bot_locks_to_first_valid_command_and_releases(self):
        alice = await self.player("alice")
        bob = await self.player("bobby")
        bot = Bot([self.host], 1, "botaccount", "Tet4Bot", tls=False)
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: "bobby" in bot.online_members)

        tells = {player: await self.whispering(player.account) for player in (alice, bob)}

        async def send(player, message, reply_start):
            tells[player](message)
            while not (await tells[player].answer()).startswith(reply_start):
                pass

        await send(alice, "status", "Tet4 Bot:")
        self.assertIsNone(bot.controller)
        await asyncio.sleep(.55)
        await send(alice, "speed absurd", "Set a speed")
        self.assertIsNone(bot.controller)
        await send(bob, "speed 80", "bobby now controls")
        await send(alice, "speed 30", "bobby currently controls")
        self.assertEqual((bot.controller, bot.ppm), ("bobby", 80))
        await asyncio.sleep(.55)
        await send(bob, "release", "Control released")
        self.assertIsNone(bot.controller)
        await send(alice, "create", "alice now controls")
        await self.eventually(lambda: bot.room_id and bot.seat == 0)
        alice.lobby.close()
        await self.eventually(lambda: bot.controller is None)
        self.assertIsNotNone(bot.room_id)
        await asyncio.sleep(.55)
        await send(bob, "speed 70", "bobby now controls")
        self.assertEqual((bot.controller, bot.ppm), ("bobby", 70))

    async def whispering(self, account):
        """Says something to the bot, as /w does in the original and in the browser."""
        _, writer, reply = await json_request(self.host, False, op="login", name=account,
                                              password="test-pass-1")
        writer.close()
        reader, writer, _ = await json_request(self.host, False, op="friends", name=account,
                                               ticket=reply["ticket"])
        self.addCleanup(writer.close)

        def tell(text):
            send_json(writer, op="whisper", name="Tet4Bot", text=text)

        async def answer():
            async with asyncio.timeout(5):
                while (event := json.loads(await reader.readline())).get("event") != "whisper":
                    pass
            return event["text"]

        tell.answer = answer
        return tell

    @staticmethod
    async def stop(task):
        task.cancel()
        results = await asyncio.gather(task, return_exceptions=True)
        if not isinstance(results[0], asyncio.CancelledError):
            raise results[0] or AssertionError("Bot stopped early")
