"""The field of a round, and a piece that is steered through it with a player's keys."""

from collections import deque
from dataclasses import dataclass

import mino

WIDTH, HEIGHT, HIDDEN = mino.COLS, mino.ROWS - mino.SKY, mino.SKY
EMPTY = (0,) * WIDTH
TON = 7
LOOKAHEAD = 10                        # ten queued pieces at CTetMatrix +0x54..+0x78
# The pieces of tet-mino. The bot keeps the O as it comes, and the ten tons never turn.
PIECES = tuple((tuple(turns[0]),) if kind == 1 else tuple(map(tuple, turns))
               for kind, turns in enumerate(mino.BOXES[:TON])) + (
    (tuple((x, y) for y in range(2) for x in range(4)),),)
COLORS = (*mino.TILES[:TON], 49)
SIDES = (3, 0, 4, 3, 3, 3, 3, 0)


@dataclass(frozen=True)
class Placement:
    kind: int
    rotation: int = 0
    x: int = 3
    y: int = -2

    @property
    def cells(self):
        return PIECES[self.kind][self.rotation]

    def colored(self, marks):
        marked = {}
        for (x, y), value in marks.items():
            for _ in range(self.rotation):
                x, y = SIDES[self.kind] - 1 - y, x
            marked[x, y] = value
        return ((x, y, marked.get((x, y), COLORS[self.kind])) for x, y in self.cells)

    def wire(self, marks=None):
        result = [0] * 16
        for x, y, cell in self.colored(marks or {}):
            result[y * 4 + x] = cell
        return dict(_1=self.kind, _2=result, _3=self.x & 0xFFFFFFFF, _4=self.y & 0xFFFFFFFF)


class Board:
    def __init__(self, rows=None):
        self.rows = tuple(rows) if rows is not None else (EMPTY,) * (HEIGHT + HIDDEN)

    def free(self, x, y):
        return 0 <= x < WIDTH and -HIDDEN <= y < HEIGHT and not self.rows[y + HIDDEN][x]

    def fits(self, piece):
        return all(self.free(piece.x + x, piece.y + y) for x, y in piece.cells)

    def lock(self, piece):
        return self.with_piece(piece, {}).cleared()

    def with_piece(self, piece, marks):
        field = [list(row) for row in self.rows]
        for x, y, cell in piece.colored(marks):
            field[piece.y + y + HIDDEN][piece.x + x] = cell
        return Board(tuple(map(tuple, field)))

    def with_cells(self, left, top, box):
        """With a piece as a message has it: sixteen cells in rows of four."""
        field = [list(row) for row in self.rows]
        for at, cell in enumerate(box):
            x, y = left + at % 4, top + at // 4 + HIDDEN
            if cell and 0 <= x < WIDTH and 0 <= y < len(field):
                field[y][x] = cell
        return Board(tuple(map(tuple, field)))

    def height(self):
        return len(self.rows) - next((y for y, row in enumerate(self.rows) if any(row)), len(self.rows))

    def cleared(self):
        filled = sum(all(row) for row in self.rows)
        rows = (EMPTY,) * filled + tuple(row for row in self.rows if not all(row))
        return Board(rows), filled

    def rise(self, columns):
        rows = self.rows
        for hole in columns:
            rows = rows[1:] + (tuple(0 if col == hole else mino.GARBAGE for col in range(WIDTH)),)
        return Board(rows)

    def control(self, piece, action):
        kind, rotation, x, y = piece.kind, piece.rotation, piece.x, piece.y
        if action in ("left", "right", "down"):
            dx, dy = {"left": (-1, 0), "right": (1, 0), "down": (0, 1)}[action]
            moved = Placement(kind, rotation, x + dx, y + dy)
            return moved if self.fits(moved) else None
        return self.rotate(piece, action)[0]

    def rotate(self, piece, action):
        kind, rotation, x, y = piece.kind, piece.rotation, piece.x, piece.y
        if not SIDES[kind]:
            return None, 0
        turn = (rotation + (1 if action == "cw" else -1)) % 4
        centers = mino.PLACES[kind]
        for kick, ((u, v), (nu, nv)) in enumerate(zip(centers[rotation], centers[turn]), 1):
            moved = Placement(kind, turn, x + u - nu, y + v - nv)
            if self.fits(moved):
                return moved, kick
        return None, 0

    def spin(self, piece, kick):
        if piece.kind != 0 or not kick:
            return 0
        corners = sum(not self.free(piece.x + x, piece.y + y)
                      for x, y in ((0, 0), (2, 0), (0, 2), (2, 2)))
        return (1 if kick in (2, 3) and piece.rotation != 2 else 2) if corners >= 3 else 0

    def landing(self, piece):
        while below := self.control(piece, "down"):
            piece = below
        return piece

    def scored_paths(self, start, spins=False, last_turn=0):
        if not self.fits(start):
            return
        spins = spins and start.kind == 0
        queue, seen, stops = deque([(start, ())]), {start}, {}
        drops = {}
        while queue:
            piece, keys = queue.popleft()
            path, landing = [], piece
            while landing not in drops:
                path.append(landing)
                below = self.control(landing, "down")
                if below is None:
                    break
                landing = below
            landing = drops.get(landing, landing)
            drops.update(dict.fromkeys(path, landing))
            stops.setdefault((landing, 0), keys + ("drop",))
            if spins and piece == start and landing == start and (spin := self.spin(start, last_turn)):
                stops.setdefault((start, spin), keys + ("drop",))
            for action in ("left", "right", "cw", "ccw", "down"):
                kick = 0
                if spins and action in ("cw", "ccw"):
                    moved, kick = self.rotate(piece, action)
                else:
                    moved = self.control(piece, action)
                if kick and (spin := self.spin(moved, kick)) and self.control(moved, "down") is None:
                    stops.setdefault((moved, spin), keys + (action, "drop"))
                if moved is not None and moved not in seen:
                    seen.add(moved)
                    queue.append((moved, keys + (action,)))
        for (piece, spin), keys in stops.items():
            yield piece, keys, spin


    def keys(self, falling, cells, spin, before=()):
        """The keys that bring the piece there: those from before, if they still do."""
        def there(piece):
            return {(piece.x + x, piece.y + y) for x, y in piece.cells} == cells

        piece, turn = falling.piece, falling.turn
        for key in before[:-1]:
            if key in ("cw", "ccw"):
                moved, kick = self.rotate(piece, key)
            else:
                moved, kick = self.control(piece, key), 0
            if moved:
                piece, turn = moved, kick
        down = self.landing(piece)
        if before and there(down) and self.spin(down, turn if down == piece else 0) == spin:
            return before
        ways = [(got == spin, -len(keys), keys) for piece, keys, got in
                self.scored_paths(falling.piece, spins=True, last_turn=falling.turn) if there(piece)]
        return max(ways)[2] if ways else ()


class Falling:
    """One piece driven by timed inputs and the desktop's fall and lock clocks."""

    def __init__(self, kind):
        self.piece = Placement(kind)
        self.age = self.fall = self.lock = self.resets = 0
        self.lowest = 0
        self.grounded = self.active = False
        self.turn = 0

    def step(self, board, seconds, level, action=None):
        piece = self.piece
        self.age += seconds
        if action == "drop":
            self.piece = board.landing(piece)
            if piece != self.piece:
                self.turn = 0
            return True
        if action and action != "down":
            if action in ("cw", "ccw"):
                moved, kick = board.rotate(piece, action)
            else:
                moved, kick = board.control(piece, action), 0
            if moved:
                piece = self.piece = moved
                self.turn = kick
                if self.grounded and self.resets < 15:
                    self.resets += 1
                    self.lock = 0
            elif action == "ccw":
                self.turn = 5
        if not self.active:
            if action == "down":
                self.active = True
            else:
                self.active = self.age >= .2
                return False
        down = board.control(piece, "down")
        if down is None:
            # The O's vertical matrix offset depends on its rotation; this bot keeps O unrotated.
            row = piece.y + 1
            if not self.grounded and row > self.lowest:
                self.lowest, self.lock, self.resets = row, 0, 0
            else:
                self.lock += seconds
            self.grounded = True
            return self.lock >= .5 or self.resets >= 15
        self.grounded = False
        self.fall += seconds
        interval = mino.fall(level) / 1000
        if self.fall >= interval or action == "down":
            self.piece, self.fall = down, 0
            self.turn = 0
        return False

    def lift(self, board):
        while not board.fits(self.piece):
            piece = self.piece
            if piece.y <= -HIDDEN:
                return False
            self.piece = Placement(piece.kind, piece.rotation, piece.x, piece.y - 1)
        return True


class GameRandom:
    """Microsoft C runtime rand, used by the desktop's local game (0x4e7840)."""

    def __init__(self, seed):
        self.state = seed & 0xFFFFFFFF

    def next(self):
        self.state = (214013 * self.state + 2531011) & 0xFFFFFFFF
        return (self.state >> 16) & 0x7FFF

    def below(self, limit):
        return self.next() % limit


class Bag:
    def __init__(self, seed):
        self.random = GameRandom(seed)
        self.available = []

    def reset(self):
        """Discard the previous matrix's bag without reseeding the CRT."""
        self.available.clear()

    def next(self):
        if not self.available:
            self.available = list(range(TON))
        return self.available.pop(self.random.below(len(self.available)))
