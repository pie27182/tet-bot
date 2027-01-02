import asyncio
import json
import math
import os
import random
import time
import unittest
from collections import deque
from math import inf
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

import mino

from bot import items
from bot.adaptive import ROWS, Adaptation, skill_for
from bot.credentials import (credential_path, load_password, password_for, save_password)
from bot.player import Bot, OUT, START, can_play, team_for
from bot.engine import Bag, Board, Falling, GameRandom, Placement
from bot.protocol import (SHARED_BAG, Failure, confirmed_piece_seed,
                             json_request, send_json)
from bot.search import (ONE_OF, SHAPES, Move, State, choose, features, learnt, pack, places, pressure, put,
                        taste)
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

    def test_leave_waits_only_for_an_active_round(self):
        bot = Bot(["127.0.0.1"], 1, "bot", "Tet4Bot", tls=False)
        with self.assertRaises(Failure):
            bot.act("leave", [], "owner")
        bot.game = object()
        self.assertEqual(bot.act("leave", [], "owner"), "Leaving for the lobby.")
        bot.round_active = True
        self.assertIn("after the current round", bot.act("leave", [], "owner"))
        self.assertTrue(bot.leaving)

    def test_it_says_why_it_does_not_come(self):
        bot = Bot(["127.0.0.1"], 1, "bot", "Tet4Bot", tls=False)
        bot.rooms = {7: SimpleNamespace(options="R000MNN"), 8: SimpleNamespace(options="N000MNN")}
        self.assertIn("No Item", bot.refusal("bobby", 7))
        self.assertIsNone(bot.refusal("bobby", 8))
        bot.controllers = {"alice"}
        self.assertIn("belong", bot.refusal("bobby", 8))
        self.assertIsNone(bot.refusal("alice", 8))
        bot.pending = "create"
        self.assertIn("another room", bot.refusal("alice", 8))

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
        self.assertEqual(*(choose(state, order[:5], random=random.Random(1)) for _ in range(2)))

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

    def test_it_sends_now_when_the_other_stands_high(self):
        """Two rows now, or wait for the I that makes four of it? By the first two pieces."""
        self.assertEqual([pressure(foe) for foe in (0, 8, 12, 20)], [0, 0, 1, 2])
        chance, sent = random.Random(3), {0: 0, 2: 0}
        for seed in range(40):
            rows = [(0,) * 10] * 12 + [tuple(int(x != 4 and chance.random() < .97) for x in range(10))] * 8
            pieces = [chance.randrange(7) for _ in range(5)]
            for press in sent:
                queue, state = list(pieces), State(pack(rows), None, 5)
                for _ in range(2):
                    state, lines, spin = self.move(state, queue, press=press, random=random.Random(seed))
                    sent[press] += mino.sent(mino.kind(lines, spin, False), 2, 0)
        self.assertGreater(sent[2], sent[0])

    def move(self, state, queue, **options):
        """The bot's next one: the state after it, its rows and spin. The queue goes on."""
        move = choose(state, queue[:3], **options)
        held = state.held
        if move.hold:
            held = queue[0]
            if state.held is None:
                queue.pop(0)
        queue.pop(0)
        there, lines = put(state.field, SHAPES[move.kind][move.turn], move.place)
        return state._replace(field=there, held=held), lines, move.spin

    def test_it_makes_four_rows_and_an_empty_field(self):
        after, lines, _ = self.play(drawn(*["####.#####"] * 4), [2])
        self.assertEqual((lines, after.rows), (4, Board().rows))

    def test_it_finishes_a_perfect_clear_opener(self):
        state, queue = State(pack(drawn("###....###", "###...####", "###..#####",
                                        "###...####").rows), held=3, swaps=0), [0, 2, 1]
        while queue and state.field != pack(Board().rows):
            state, *_ = self.move(state, queue)
        self.assertEqual(state.field, pack(Board().rows))

    def test_the_network_knows_a_good_field(self):
        good, bad = drawn("###.######", "###.######"), drawn("###.######", ".#######..", "#.#.###.##")
        good, bad = (learnt(pack(board.rows), features(pack(board.rows)), 0, False, 5, False, 1,
                            *ONE_OF[None], *ONE_OF[0]) for board in (good, bad))
        self.assertGreater(good, bad)

    def test_it_does_not_always_play_the_same(self):
        state, queue = State(pack(Board().rows)), [1, 5, 6]
        moves = {choose(state, queue, random=random.Random(seed)) for seed in range(20)}
        self.assertGreater(len(moves), 1)
        # But never leaves the better move for a much worse one.
        ready = State(pack(drawn(*["####.#####"] * 4).rows))
        for seed in range(20):
            move = choose(ready, [2, 5, 6], random=random.Random(seed), skill=seed / 19)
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
        self.assertTrue(choose(state, [1, 5, 6], skill=0).hold)
        self.assertFalse(choose(state._replace(swaps=0), [1, 5, 6], skill=0).hold)

    def test_the_field_for_those_who_watch(self):
        board = Board().rise((3,))
        shown = LAYOUT.unpack(field(2, board, Placement(1, 0, 3, -1), {}, 2, deque([0] * 9), None, [5]))
        mark, _, first, seat, cells, piece, x, y, following, hold, items_, count, last = shown
        self.assertEqual((mark, first, seat, x, y, count, last), (b"HOC2", 1, 2, 3, -1, 1, 1))
        self.assertEqual(cells, bytes(190) + bytes([15] * 3 + [0] + [15] * 6))
        self.assertEqual((sum(map(bool, piece)), following[:16].count(5), hold), (4, 4, bytes(16)))

    def test_it_plays_as_well_as_the_other(self):
        def against(pieces, sent=(), limit=240, lead=0):
            adaptive = Adaptation()
            adaptive.begin({1: "other"}, start=0)
            adaptive.samples[1].placed.extend(20 * at / pieces for at in range(pieces))
            adaptive.samples[1].sent.extend(sent)
            return adaptive.target({1}, now=20, limit=limit, lead=lead)

        rows = [(7, 4), (13, 5), (19, 4)]
        self.assertGreater(against(40)[0], against(20)[0])
        self.assertGreater(against(40, rows)[1], against(40)[1])
        self.assertEqual(against(40, limit=42)[0], 42)
        # It tries harder while it is about to lose, and does not let go while it is about to win.
        even, danger, ahead = (against(40, rows, lead=lead) for lead in (0, -.5, .5))
        self.assertGreater(danger, even)
        self.assertEqual(ahead, even)

    def test_it_does_not_play_by_fits_and_starts(self):
        adaptive, before = Adaptation(), None
        adaptive.begin({1: "even"}, start=0)
        for now in range(60):
            adaptive.samples[1].placed.extend((now, now + .5))
            if now % 9 == 4:
                adaptive.samples[1].sent.append((now, 5))
            target = adaptive.target({1}, now + .5, limit=600)
            if now > 15:
                self.assertAlmostEqual(target[0] / before[0], 1, delta=.1)
                self.assertAlmostEqual(target[1], before[1], delta=.1)
            before = target

    def test_speed_has_to_do_what_skill_cannot(self):
        adaptive = Adaptation()
        adaptive.begin({1: "strong"}, start=0)
        adaptive.samples[1].placed.extend(at / 2 for at in range(40))
        adaptive.samples[1].sent.extend((at, 6) for at in range(20))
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
        self.assertGreater(fast.pace, quiet.pace)
        self.assertGreater(fast.effort, 0)                      # it has not won
        adaptive.begin({0: "quiet", 1: "fast"}, start=100)
        self.assertGreater(adaptive.target({1}, 100, 240), adaptive.target({0}, 100, 240))
        adaptive.finish([result("fast", 2), result("bot", 1, void=True)], "bot", 110)
        self.assertEqual(adaptive.memory["fast"].rounds, 2)

    def rounds(self, people, bots, count):
        """Plays rounds of half a minute without fields: who sends more rows is more likely to win.
        people: what each places in a minute, and the rows with each piece. How often each has won, and
        what the bots do in the end."""
        chance, won = random.Random(count), dict.fromkeys([*people, *bots], 0)
        for _ in range(count):
            does = dict(people)
            for own, bot in bots.items():
                bot.begin({seat: name for seat, name in enumerate(won) if name != own}, start=0)
            for now in range(30):
                for own, bot in bots.items():
                    pace, skill = bot.target(bot.samples, now, limit=600)
                    does[own] = pace, ROWS[2][round(6 * skill)]
                for bot in bots.values():
                    for sample in bot.samples.values():
                        pace, rows = does[sample.name]
                        sample.placed.extend([now] * (int(pace * (now + 1) / 60) - int(pace * now / 60)))
                        sample.sent.append((now, rows * pace / 60))
            places = sorted(does, key=lambda name: -math.prod(does[name]) * chance.lognormvariate(0, .25))
            won[places[0]] += 1
            reports = [SimpleNamespace(member=name, rank=rank, left=False, void=False)
                       for rank, name in enumerate(places, 1)]
            for own, bot in bots.items():
                bot.finish(reports, own, 30)
        return won, {name: does[name] for name in bots}

    def test_bots_drive_each_other_on_only_until_somebody_comes(self):
        for count in (2, 3, 5):
            bots = {f"bot{number}": Adaptation() for number in range(count)}
            _, does = self.rounds({}, bots, 14)
            self.assertGreater(min(pace for pace, _ in does.values()), 400)
            # Somebody new is met at once at that speed, and after many rounds still is.
            for turns in (1, 20):
                won, does = self.rounds({"guest": (90, .3)}, bots, turns)
                for pace, _ in does.values():
                    self.assertAlmostEqual(pace, 95, delta=15)
            self.assertIn(won["guest"], range(1, 12))
            _, does = self.rounds({"pro": (170, .45)}, bots, 1)
            self.assertGreater(min(pace for pace, _ in does.values()), 150)

    def test_who_is_always_last_gets_a_round_and_the_strong_the_others(self):
        bot, people = Adaptation(), {"strong": (150, .45), "weak": (40, .1)}
        self.rounds(people, {"bot": bot}, 3)
        self.assertEqual(bot.memory["weak"].last, 3)
        for strong in (False, True, True):
            pace, rows = self.rounds(people, {"bot": bot}, 1)[1]["bot"]
            self.assertEqual(pace * rows > 30, strong)

    def build(self, skill, pieces=80, seed=5):
        """Alone, without garbage: how many pieces make a hole, the rows and the fours."""
        chance, bag = random.Random(seed), Bag(seed)
        state, queue, holes, clears = State(pack(Board().rows)), [], 0, []
        for _ in range(pieces):
            queue += [bag.next() for _ in range(4 - len(queue))]
            before = features(state.field)[0]
            state, lines, _ = self.move(state, queue, random=chance, skill=skill)
            holes += features(state.field)[0] > before
            clears.append(lines)
        return holes, sum(clears), clears.count(4)

    def test_it_builds_up_without_holes(self):
        """Who is no beginner leaves hardly any, and who knows a little more builds for four rows."""
        holes, rows, _ = self.build(1 / 3)
        self.assertLess(holes, 8)
        self.assertGreater(rows, 24)
        holes, _, fours = self.build(2 / 3)
        self.assertLess(holes, 5)
        self.assertGreater(fours, 2)

    def test_who_knows_more_thinks_further(self):
        beginner, other = taste(skill_for(.05)), taste(skill_for(.3))
        self.assertLess(beginner[0]["width"] * beginner[0]["depth"], other[0]["width"] * other[0]["depth"])
        self.assertGreater(beginner[1][0], other[1][0])             # minds holes less

    def test_it_counts_the_pieces_of_a_bag(self):
        bot = Bot(["127.0.0.1"], 1, "bot", "Tet4Bot", tls=False)
        order = [Bag(9)]
        order = [order[0].next() for _ in range(40)]
        bot.round_bag = Bag(9)
        for _ in range(10):
            bot.draw()
        bot.upcoming = bot.preview.popleft()
        for come in range(1, 20):
            bot.advance_piece()
            for bot.sees in (2, 6):
                known = come + bot.sees
                self.assertEqual(bot.left(), set(order[known:known + 7 - known % 7]))

    def test_who_may_play_whom_and_where_somebody_new_goes(self):
        for teams in ([0, 0], [1, 2], [1, 1, 2], [0, 1], [0, 1, 2], [0, 0, 3], [1, 2, 3, 3]):
            self.assertTrue(can_play(teams), teams)
        for teams in ([], [0], [1], [1, 1], [0, 1, 1], [0, 1, 2, 2]):
            self.assertFalse(can_play(teams), teams)
        self.assertEqual([team_for(teams, own) for teams, own in (
            ([0, 0], 0), ([2, 0], 2), ([3, 0], 3), ([1, 1, 2, 0], 1), ([1, 2, 0], 2), ([1, 3, 0], 0))],
            [0, 3, 1, 2, 2, 1])

    def test_three_times_a_good_item_helps_nobody_else(self):
        bot, said = Bot(["127.0.0.1"], 1, "bot", "Tet4Bot", tls=False), []
        wire = SimpleNamespace(say=lambda name, **fields: said.append((name, fields.get("_1"))))
        bot.seat, bot.players, bot.board = 0, {0, 1, 2}, Board()
        bot.effects[22] = inf
        bot.inventory = [10]
        bot.use_item(wire)
        self.assertEqual([to for name, to in said if name == "Room_OrderTypeItemUseTetris"], [0])
        bot.inventory = [0]
        bot.use_item(wire)
        self.assertEqual({to for name, to in said if name == "Room_OrderTypeItemUseTetris"}, {0, 1, 2})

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

    def test_it_moves_at_once_when_its_piece_already_lies(self):
        """A slow one thinks for a while first, but here the piece would lock before it has moved."""
        async def place(kind):
            bot = Bot(["127.0.0.1"], 1, "bot", "Tet4Bot", tls=False)
            bot.seat, bot.players, bot.fields = 0, {0, 1}, {1: Board()}
            bot.board, bot.falling = drawn(*["####......"] * 20), Falling(kind)
            for _ in range(10):
                bot.draw()
            bot.upcoming = bot.preview.popleft()
            bot.adaptive_target = lambda now: (40, 1)
            self.assertTrue(await bot.place(None, bot.falling, False, 0))
            self.assertGreater(bot.falling.piece.y, 14)

        async def all_of_them():
            await asyncio.gather(*map(place, range(7)))

        with mock.patch("bot.player.triangular", return_value=1):
            asyncio.run(all_of_them())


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

    async def test_real_server_chat_invitation_and_game(self):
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
        for line in "!bot leave", "leave":                  # the chat is not for it
            controller.lobby.say("Chatting_HanChatStringToS", chat=dict(text=dict(message=line)))
        self.invite(controller, room)
        await self.eventually(lambda: bot.room_id == room and bot.seat is not None)
        tell("leave")
        await controller.room.hear("Room_DeleteMemberToC")
        await self.eventually(lambda: bot.room_id is None)
        self.invite(controller, room)
        await self.eventually(lambda: bot.room_id == room and bot.seat is not None)
        controller.room.say("Room_OrderTypeTeamSetAutoTetris", seat=1, team=3)
        await controller.room.hear("Room_OrderTypeChangeTeamTetris")
        await stranger.join_room(room)
        shown = await stranger.room.hear("Room_OrderTypeBasicDataTetris")
        self.assertEqual((shown.seat, shown.to, shown._1, shown._3), (1, 2, 0, 3))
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
        self.invite(captain, 1)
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


    async def test_it_stays_in_its_own_room_for_whoever_comes(self):
        captain, guest = await self.player("captain"), await self.player("guest")
        bot = Bot([self.host], None, "botaccount", "Tet4Bot", tls=False)
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: "captain" in bot.online_members and bot.whisper)
        (await self.whispering("captain"))("create")
        await self.eventually(lambda: bot.seat == 0)
        captain.lobby.close()
        await self.eventually(lambda: bot.controller is None)
        await guest.join_room(bot.room_id)
        with mock.patch("bot.player.ROUND_PAUSE", 2):       # time to leave before the next round
            await guest.room.hear(START)
            await guest.die(seat=1)
            await guest.room.hear("Room_OrderTypeLetsGameEndTetrisToC")
            over = time.monotonic()
            await guest.room.hear(START)
            self.assertGreater(time.monotonic() - over, 1.8)
        guest.room.say("Room_ExitRoomToS", member="guest")
        await self.eventually(lambda: len(bot.members) == 1 and not bot.round_active)
        await asyncio.sleep(1.5)
        self.assertEqual((bot.room_id, bot.room_host), (1, "Tet4Bot"))

    async def test_an_invitation_lasts_until_all_others_have_gone(self):
        alice, bob = await self.in_room("alice", "bobby", options="N000MNN")
        bot = Bot([self.host], 1, "botaccount", "Tet4Bot", tls=False)
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: "bobby" in bot.online_members and bot.whisper)
        for player in alice, bob, alice:                    # all may ask, as soon as it is free
            self.invite(player, 1)
            answer = await player.lobby.hear("Channel_ResponseInviteGameToC")
            self.assertEqual((answer.member, answer.answer), ("Tet4Bot", 0))
            await self.eventually(lambda: bot.seat == 2)
            self.assertIsNone(bot.controller)
            (await self.whispering("bobby"))("leave")
            await self.eventually(lambda: bot.room_id is None)
            bot.release_control()
            bot.cooldown.clear()
        self.invite(alice, 1)
        await self.eventually(lambda: bot.seat == 2)
        alice.room.say("Room_ExitRoomToS", member="alice")
        await bob.room.hear("Room_DeleteMemberToC")
        await asyncio.sleep(1.5)
        self.assertEqual(bot.room_id, 1)
        bob.room.say("Room_ExitRoomToS", member="bobby")
        await self.eventually(lambda: bot.room_id is None)
        self.assertNotIn(1, self.lobby.rooms)

    async def test_it_is_friends_with_everybody_and_says_why_it_does_not_come(self):
        early, late = await self.player("early"), await self.player("later")
        await self.account(op="register", name="botaccount", password="test-pass-2")
        bot = Bot([self.host], 1, "botaccount", "Tet4Bot", tls=False)
        running = asyncio.create_task(bot.run("test-pass-2"))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: "later" in bot.online_members and bot.whisper)
        tells = {name: await self.whispering(name) for name in ("early", "later")}
        for tell in tells.values():
            tell("", op="add")
            self.assertEqual((await tell.hear("friend"))["name"], "Tet4Bot")
        room = await late.create_room(options="R000MNN")
        await self.eventually(lambda: room in bot.rooms)
        self.invite(late, room)
        self.assertIn("No Item", await tells["later"].answer())
        self.assertIsNone(bot.room_id)
        room = await early.create_room(options="N000MNN", limit=1)
        self.invite(early, room)
        self.assertIn("full", await tells["early"].answer())
        self.assertIsNone(bot.pending)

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
        self.invite(controller, room)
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

    async def test_in_a_full_room_it_knows_who_is_strong(self):
        """Four rows send fewer to each the more there are. That is no reason to play worse."""
        people = [await self.player(name) for name in ("captain", "guest", "third", "fourth")]
        room = await people[0].create_room(options="N000MNN", limit=6)
        for each in people[1:]:
            await each.join_room(room)
        bot = Bot([self.host], 1, "botaccount", "Tet4Bot", tls=False)
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: room in bot.rooms and bot.whisper)
        self.invite(people[0], room)
        await self.eventually(lambda: bot.seat == 4)
        people[0].room.say("Room_OrderTypeLetsGameStartTetris",
                           players=["captain", "guest", "third", "fourth", "Tet4Bot", ""], teams=[1, 2, 0, 3, 0, 0])
        await self.eventually(lambda: bot.round_active)
        self.assertEqual(bot.adaptation.samples.keys(), {0, 1, 2, 3})
        people[1].room.say("Room_OrderTypeCheckCollapseTetris", seat=1, _1=0, _2=3)
        people[1].room.say("Room_OrderTypeComboTetris", seat=1, _1=4, _2=1)
        people[1].room.say("Room_OrderTypeGarbageSendTetris", seat=1, _1=3, _2=0, _3=3)
        sent = bot.adaptation.samples[1].sent
        await self.eventually(lambda: len(sent) == 2)
        self.assertEqual([rows for _, rows in sent], [4, 2])
        self.assertLess(mino.sent(3, 5, 0), 4)

    async def test_as_the_host_it_fills_the_teams(self):
        captain = await self.player("captain")
        bot = Bot([self.host], 1, "botaccount", "Tet4Bot", ["captain"], tls=False)
        running = asyncio.create_task(bot.run("test-pass-2", register=True))
        self.addAsyncCleanup(self.stop, running)
        await self.eventually(lambda: bot.whisper)
        tell = await self.whispering("captain")
        tell("create")
        await self.eventually(lambda: bot.seat == 0)
        await asyncio.sleep(.55)
        tell("team 1")
        await self.eventually(lambda: bot.teams == {0: 1})
        await captain.join_room(bot.room_id)
        given = await captain.room.hear("Room_OrderTypeTeamSetAutoTetris")
        self.assertEqual((given.seat, given.team), (1, 2))
        captain.room.say("Room_OrderTypeChangeTeamTetris", seat=1, team=2)
        self.assertEqual((await captain.room.hear(START)).teams[:2], [1, 2])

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
        await send(alice, "team 1", "Join a room")
        self.assertIsNone(bot.controller)
        await send(bob, "create", "bobby now controls")
        await self.eventually(lambda: bot.seat == 0)
        await send(alice, "leave", "bobby currently controls")
        self.assertEqual(bot.controller, "bobby")
        await asyncio.sleep(.55)
        await send(bob, "leave", "Leaving")
        await self.eventually(lambda: bot.room_id is None)
        await asyncio.sleep(.55)
        await send(bob, "release", "Control released")
        self.assertIsNone(bot.controller)
        await send(alice, "create", "alice now controls")
        await self.eventually(lambda: bot.room_id and bot.seat == 0)
        alice.lobby.close()
        await self.eventually(lambda: bot.controller is None)
        self.assertIsNotNone(bot.room_id)
        await asyncio.sleep(.55)
        await send(bob, "team 2", "bobby now controls")
        self.assertEqual((bot.controller, bot.teams), ("bobby", {0: 2}))

    @staticmethod
    def invite(player, room):
        player.lobby.say("Channel_InviteGameToMemberToS", member=player.name, room=room,
                         message="Would you play with me?", target="Tet4Bot")

    async def whispering(self, account):
        """Says something to the bot, as /w does in the original and in the browser."""
        _, writer, reply = await json_request(self.host, False, op="login", name=account,
                                              password="test-pass-1")
        writer.close()
        reader, writer, _ = await json_request(self.host, False, op="friends", name=account,
                                               ticket=reply["ticket"])
        self.addCleanup(writer.close)

        def tell(text, op="whisper"):
            send_json(writer, op=op, name="Tet4Bot", text=text)

        async def hear(kind):
            async with asyncio.timeout(5):
                while True:
                    line = (await reader.readline()).strip()
                    if line and (event := json.loads(line)).get("event") == kind:
                        return event

        async def answer():
            return (await hear("whisper"))["text"]

        tell.hear, tell.answer = hear, answer
        return tell

    @staticmethod
    async def stop(task):
        task.cancel()
        results = await asyncio.gather(task, return_exceptions=True)
        if not isinstance(results[0], asyncio.CancelledError):
            raise results[0] or AssertionError("Bot stopped early")
