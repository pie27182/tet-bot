"""Chooses a place for a piece: tries the pieces that can be seen, one after another, and goes on
with the best fields each time.

A field is one number with 16 bits for each row, from below: three of wall, the ten columns,
three of wall; and three rows of floor. So all places of a piece are found at once."""

import json
import random
from heapq import nlargest
from math import inf
from operator import itemgetter, mul
from pathlib import Path
from time import monotonic
from typing import NamedTuple

import mino

ROW, LEFT, FLOOR, ROWS, SEEN = 16, 3, 3, 32, mino.ROWS - mino.SKY
BASE = FLOOR * ROW


def every_row(bits, rows=ROWS):
    return sum(bits << BASE + ROW * row for row in range(rows))


CELLS, WALLS = every_row(0x1FF8), every_row(0xE007) | (1 << BASE) - 1
ALL, PAIRS, CARRY = CELLS | WALLS, every_row(0x0FF8), every_row(0x2000)
ORIGINS = (1 << BASE + ROW * (ROWS - 4)) - 1
SPAWN, FREE_ROWS = 1 << (18 + FLOOR) * ROW + 3 + LEFT, 17
T, O, I, HALF = 0, 1, 2, (2, 5, 6)              # HALF: turned twice, the same cells again
CLOSER, RULE = 3, .6        # the network sees so many times the width; what the weights still count
SHADE = 4                   # the most by which a move is misjudged, in the unit of weights.json
WEIGHTS = json.loads(Path(__file__).with_name("weights.json").read_text())
NETWORK = json.loads(Path(__file__).with_name("network.json").read_text())
COLUMNS = [every_row(1 << LEFT + x) for x in range(10)]
ONE_OF = {kind: tuple(float(kind == each) for each in range(7)) for kind in (None, *range(7))}


def shifts(kind):
    return [[(3 - y) * ROW + x for x, y in cells] for cells in mino.BOXES[kind]]


def turns(kind):
    """For each rotation and both ways to turn: the new one, and the step of each try."""
    return [[((turn + way) % 4, [(v - y) * ROW + x - u for (x, y), (u, v) in
                                zip(mino.PLACES[kind][turn], mino.PLACES[kind][(turn + way) % 4])])
             for way in (1, 3)] for turn in range(4)] if kind != O else [[]]


SHIFTS = [shifts(kind)[:1 if kind == O else 4] for kind in range(7)]
SHAPES = [[sum(1 << shift for shift in each) for each in turned] for turned in SHIFTS]
TURNS = [turns(kind) for kind in range(7)]


def pack(rows):
    """A field from rows of cells, the lowest last."""
    return WALLS | sum(1 << BASE + ROW * y + LEFT + x
                       for y, row in enumerate(list(reversed(rows))[:ROWS])
                       for x, cell in enumerate(row) if cell)


def height(field):
    return max(0, ((field & CELLS).bit_length() + ROW - 1) // ROW - FLOOR)


def fallen(at, fit):
    """These places and all below them."""
    for step in (16, 32, 64, 128, 256):
        at |= at >> step & fit
        fit &= fit >> step
    return at


def places(field, kind, start=None):
    """(rotation, place, spin) wherever the piece can come to rest, from the top or from where it is."""
    fits = []
    for cells in SHIFTS[kind]:
        taken = 0
        for shift in cells:
            taken |= field >> shift
        fits.append(ORIGINS & ~taken)
    turn, place = start or (0, SPAWN)
    if not fits[turn] & place:
        return
    new, seen = [0] * len(fits), [0] * len(fits)
    small = full = None
    top = height(field)
    if not start and top <= FREE_ROWS:          # all can be done above the stack, then it falls
        new = [fit & 0xFFFF << (top + FLOOR) * ROW for fit in fits]
    else:
        new[turn] = place
    if kind == T:
        small, full = [0] * 4, [0] * 4
        a, b, c, d = field >> 3 * ROW, field >> 3 * ROW + 2, field >> ROW, field >> ROW + 2
        corners = a & b & (c | d) | c & d & (a | b)
    while any(new):
        for turn, at in enumerate(new):
            if not at:
                continue
            new[turn], fit = 0, fits[turn]
            at |= seen[turn]
            while True:
                at = fallen(at, fit)
                more = at | (at << 1 | at >> 1) & fit
                if more == at:
                    break
                at = more
            fresh, seen[turn] = at & ~seen[turn], at
            for to, tries in TURNS[kind][turn]:
                left, fit = fresh, fits[to]
                for number, step in enumerate(tries, 1):
                    there = (left << step if step >= 0 else left >> -step) & fit
                    if there:
                        new[to] |= there & ~seen[to]
                        if kind == T:
                            (small if number in (2, 3) and to != 2 else full)[to] |= there & corners
                        left &= ~(there >> step if step >= 0 else there << -step)
                        if not left:
                            break
    for turn, at in enumerate(seen):
        if turn > 1 and kind in HALF:
            step = min(SHIFTS[kind][turn]) - min(SHIFTS[kind][turn - 2])
            at &= ~(seen[turn - 2] >> step if step >= 0 else seen[turn - 2] << -step)
        at &= ~(fits[turn] << ROW)
        while at:
            place = at & -at
            at ^= place
            yield turn, place, (2 if full[turn] & place else bool(small[turn] & place)) if small else 0


def put(field, shape, place):
    """The field with the piece in it, and how many rows were full."""
    field |= shape * place
    lines, row = 0, (place.bit_length() - 1) // ROW * ROW
    for at in range(row + 3 * ROW, max(row, BASE) - 1, -ROW):
        if field >> at & 0xFFFF == 0xFFFF:
            below = (1 << at) - 1
            field = field & below | field >> ROW & ~below | WALLS
            lines += 1
    return field, lines


def features(field):
    """What is good or bad about a field, in the order of the weights."""
    cells = field & CELLS
    covered = cells
    for step in (16, 32, 64, 128, 256):
        covered |= covered >> step
    covered &= CELLS
    top = height(field)
    holes = over = covered ^ cells
    if holes:
        for step in (16, 32, 64, 128, 256):
            over |= over << step
    steps = (covered ^ covered >> 1) & PAIRS
    walled = covered | WALLS
    wells = ~walled & walled << 1 & walled >> 1 & CELLS
    empty = field ^ ALL
    bar = empty >> ROW
    above = field >> 2 * ROW
    slots = (empty & field << 1 & field >> 1 & bar & bar << 1 & bar >> 1 & empty >> 2 * ROW
             & (above << 1 ^ above >> 1) & CELLS)
    ready = [0, 0, 0]
    while slots:
        tip = slots & -slots
        slots ^= tip
        bit = tip.bit_length() - 1
        row = bit // ROW * ROW
        ready[((field | tip) >> row & 0xFFFF == 0xFFFF)
              + ((field | tip * 7 << ROW - 1) >> row + ROW & 0xFFFF == 0xFFFF)] += 1
    return (holes.bit_count(), ((holes + CELLS) & CARRY).bit_count(), (cells & over).bit_count(),
            steps.bit_count(), (steps & steps >> ROW & steps >> 2 * ROW).bit_count(),
            top, max(0, top - 8), max(0, top - 12),
            ((field ^ field >> 1) & (PAIRS | PAIRS >> 1 | PAIRS << 1)).bit_count() - 2 * (ROWS - top),
            wells.bit_count(), (wells & wells >> ROW & wells >> 2 * ROW).bit_count(),
            ready[1], ready[2], covered.bit_count())


def learnt(field, known, *others):
    """The rows that a field will send from now on, as the network learnt it from games of the bot
    against itself. known: its features()."""
    covered = field & CELLS
    for step in (16, 32, 64, 128, 256):
        covered |= covered >> step
    values = (*known, *[(covered & column).bit_count() for column in COLUMNS], *others, 1)
    *layers, last = NETWORK                     # of weights for each neuron, the last one added
    for layer in layers:
        values = [max(0, sum(map(mul, weights, values))) for weights in layer]
        values.append(1)
    return sum(map(mul, last[0], values))


def taste(skill):
    """What counts for who has so much skill, 0 to 1, and how far it thinks. weights.json has it of
    four players, others are in between: a beginner, who does not mind holes; one that keeps its field
    tidy and clears what there is; one that builds up for four rows; and one that knows everything."""
    at = min(2, int(skill * 3))
    part = skill * 3 - at

    def between(four):
        return four[at] + part * (four[at + 1] - four[at])

    weights = {name: between(four) for name, four in WEIGHTS.items() if name != "field"}
    return weights, [between(four) for four in WEIGHTS["field"].values()]       # as features()


def pressure(foe):
    """How much to press opponents that stand so high. Who stands low survives what comes, so
    there is time to build. Measured against the same search without it, at the same speed: 52 to 56
    of 100 rounds won between two, 57 to 59 between four."""
    return min(2, max(0, (foe - 8) / 4))


class State(NamedTuple):
    field: int
    held: int | None = None
    swaps: float = inf                          # how often the held piece may still come back
    combo: int = 0
    again: bool = False                         # the last clear was four rows or a T-spin


class Move(NamedTuple):
    hold: bool                                  # first
    kind: int
    turn: int
    place: int
    spin: int

    def cells(self):
        """As (column, row), the rows from above, 0 the first that is seen."""
        at = self.place.bit_length() - 1
        return {((at + shift) % ROW - LEFT, SEEN - 1 + FLOOR - (at + shift) // ROW)
                for shift in SHIFTS[self.kind][self.turn]}


def choose(state, queue, *, left=range(7), start=None, players=2, seconds=0, sees=2, skill=1, press=0,
           until=inf, random=random):
    """The best move for the first piece of the queue, or None if there is no place for it.
    left: what the bag still has after the queue; start: where the first piece is by now, with its
    rotation, x and y; sees: how many next pieces one sees here; skill: what the player knows, 0 to 1;
    press: how much more the rows count that are sent soon; until: the time.monotonic() after which
    no further piece is tried."""
    W, of_field = taste(skill)
    width, depth = round(W["width"]), int(W["depth"] + random.random())     # now and then it looks further
    of_row, of_attack, of_combo, of_chain = W["row"], W["attack"], W["combo"], W["chain"]
    of_held, network = {T: W["T held"], I: W["I held"]}, W["network"]
    sent = [mino.sent(kind, players, seconds) for kind in range(16)]
    by_combo = [mino.sent_by_combo(row, players, seconds) for row in range(11)]
    swap = W["swap"] if state.swaps < inf else 0
    at = start and (start.rotation, 1 << (SEEN - 1 - start.y) * ROW + start.x + LEFT)
    more = 1 + min(6, max(0, int(seconds - 45) // 15)) / 10     # how much more a clear sends by now
    bags = [{*left}]                                            # what it has after each of the queue
    for kind in queue[:0:-1]:
        bags.insert(0, {kind} if len(bags[0]) == 7 else {kind, *bags[0]})
    bags = [[float(kind in bag) for kind in range(7)] for bag in bags]
    going, best = [(0, 0, None, state, 0)], None    # what it has brought, pieces used, first move,
                                                    # now, and the rows sent
    for ahead in range(min(depth, len(queue))):
        reached = {}
        for gained, used, first, now, rows in going:
            field, held, swaps, combo, again = now
            options = []
            piece = queue[used] if used < len(queue) else None      # None: not seen yet
            if piece is not None:
                options.append((piece, held, swaps, used + 1, gained, False))
            if held is None and used + 1 < len(queue):
                options.append((queue[used + 1], piece, swaps, used + 2, gained, True))
            elif held is not None and swaps and held != piece:
                options.append((held, piece, swaps - 1, used + 1, gained + swap, True))
            for kind, kept, left, after, before, hold in options:
                for turn, place, spin in places(field, kind, None if ahead or hold else at):
                    there, lines = put(field, SHAPES[kind][turn], place)
                    gain, row, chain, brought = before, 0, again, rows
                    if lines:
                        row, chain = combo + 1, lines == 4 or spin > 0
                        sends = sent[mino.kind(lines, spin, again)] + by_combo[min(row, 10)]
                        brought += sends
                        gain += of_row * lines + of_attack * sends + (there == WALLS and W["empty"])
                    if kind == T and not (lines and spin):
                        gain += W["T wasted"]
                    if not ahead:
                        first = Move(hold, kind, turn, place, spin)
                        gain += SHADE * random.random()
                    then = State(there, kept, left, row, chain)
                    before_it = reached.get((then, after))
                    if before_it is None:
                        known = features(there)
                        worth = (sum(map(mul, of_field, known)) + of_combo * min(row, 10)
                                 + of_chain * chain + of_held.get(kept, 0))
                    elif before_it[0] < gain:
                        known, worth = before_it[-2:]
                    else:
                        continue
                    reached[then, after] = gain, after, first, then, brought, known, worth
        if not reached:
            break
        # The weights find those worth a closer look, then the network judges, too.
        ranked = []
        for each in nlargest(width * CLOSER, reached.values(), key=lambda each: each[0] + each[-1]):
            gain, used, _, now, rows, known, worth = each
            score = (1 - network + RULE * network) * (gain + worth) / of_attack + press * rows
            if network:
                score += network * ((1 - RULE) * rows + learnt(
                    now.field, known, min(now.combo, 10), now.again, min(now.swaps, 6), sees > 2,
                    more, *ONE_OF[now.held], *ONE_OF[queue[used] if used < len(queue) else None],
                    *bags[min(used, len(bags) - 1)]))
            ranked.append((score, each[:5]))
        ranked = nlargest(width, ranked, key=itemgetter(0))
        best, going = ranked[0][1][2], [each for _, each in ranked]
        if monotonic() > until:
            break
    return best
