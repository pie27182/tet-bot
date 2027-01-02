"""How fast and how well to play: about as the others do. They are judged by what everybody sees,
the pieces they place, what they clear and how high they stand."""

from collections import OrderedDict, deque
from dataclasses import dataclass, field, replace
from math import exp, log

WINDOW, LONG = 12, 40               # seconds of a round that count for the speed, and for the rows
GUESS, SURE, SLOW = 2, 5, 40        # so many seconds weighs what was known: a guess, rounds, the rows
PACE, SWIFT = 90, 400               # pieces a minute: of somebody unknown, and when each sends a row
LEAST, WEAK = 30, .06               # nobody is taken to be slower, or to send less with each piece
STRONGER, HASTE = 6, .8             # how much more the strong count; how much of that speed rows need
HARDER, ALONG = .15, .5             # how much more it wants than the others, and of what they have grown
FASTER = .6                         # so much of this is speed
GROWN, SETTLE = 1.15, .1            # so much faster they drive each other on; else this changes the usual
DANGER = 1                          # how much harder it tries the higher it stands above the others
LESSON = .5                         # the effort between a lost round and a won one
PATIENCE, CARE = 3, .1              # who is last so often gets a round, and then it tries less hard
# Rows sent with each piece by skill, from 0 to 1, if it sees two next pieces or six: measured.
ROWS = {2: (.07, .1, .15, .28, .43, .49, .54), 6: (.11, .19, .26, .37, .46, .7, .76)}


def bounded(value, low=0.0, high=1.0):
    return min(high, max(low, value))


@dataclass
class Sample:
    """An opponent in this round. sent: when, and how many rows that would be between two players:
    the more there are, the fewer does the same clear send."""
    name: str
    placed: deque = field(default_factory=lambda: deque(maxlen=256))
    sent: deque = field(default_factory=lambda: deque(maxlen=256))
    stopped: float | None = None

    def rates(self, start, now):
        """Seconds watched and pieces in a minute, then the same for the rows, which come seldom."""
        end = now if self.stopped is None else self.stopped
        seconds, long = min(WINDOW, end - start), min(LONG, end - start)
        if seconds < 3:
            return 0, 0, 0, 0
        pieces = sum(end - seconds <= at <= end for at in self.placed)
        rows = sum(lines for at, lines in self.sent if end - long <= at <= end)
        return seconds, pieces * 60 / seconds, long, rows * 60 / long


@dataclass
class Opponent:
    """What is known of a player from earlier rounds."""
    pace: float = PACE
    attack: float = PACE ** 2 / SWIFT
    effort: float = 0               # more than 0: needs more than it seems
    rounds: int = 0
    usual: "Opponent" = None        # as it plays in this company while nobody drives it on
    last: int = 0                   # so many rounds in a row nobody was behind it
    waits: int = 0                  # and so often a round was for it

    def learn(self, seconds, pace, long, attack):
        if seconds:
            self.pace += seconds / (seconds + (SURE if self.rounds else GUESS)) * (pace - self.pace)
            self.pace = max(LEAST, self.pace)
            if not self.rounds:             # the speed shows sooner than the rows
                self.attack = self.pace ** 2 / SWIFT
            self.attack += long / (long + SLOW) * (attack - self.attack)
            self.attack = max(WEAK * self.pace, self.attack)
        return self


def mean(values):
    return exp(sum(map(log, values)) / len(values))


def strongest(values):
    """Near the highest, yet below it."""
    return (sum(each ** STRONGER for each in values) / len(values)) ** (1 / STRONGER)


def grown(everybody, what):
    """How many times more than usual all of them do, in pace or attack."""
    return max(1, min(getattr(each, what) / getattr(each.usual or each, what) for each in everybody))


def together(some, everybody):
    """The pace and the attack of some of those in the round. At first it is their mean. Then the
    strongest count, but with no more rows than usual unless everybody sends more by now; and the
    slowest, unless so many rows need more speed. So players that go by each other, such as several
    bots, do not drive each other on while somebody does not come along."""
    paces, attacks = [each.pace for each in some], [each.attack for each in some]
    if not any(each.usual for each in some):
        return mean(paces), mean(attacks)
    usual = strongest([(each.usual or each).attack for each in some])
    attack = min(strongest(attacks), usual * grown(everybody, "attack"))
    return bounded(HASTE * (attack * SWIFT) ** .5, min(paces), max(paces)), attack


def skill_for(rows, sees=6):
    """The skill that sends so many rows with each piece, 0 to 1; more than 1 if none does."""
    known = ROWS[sees]
    for at, (low, high) in enumerate(zip(known, known[1:])):
        if rows < high:
            return max(0, at + (rows - low) / (high - low)) / (len(known) - 1)
    return rows / known[-1]


class Adaptation:
    def __init__(self):
        self.memory = OrderedDict()
        self.samples = {}
        self.start = 0.0
        self.company = self.rivals = set()      # the others, and who alone counts in this round, if any

    def begin(self, players, start):
        """Somebody new gets a round in which nobody else counts, and so does who is always the last, or
        the weakest when somebody has gone. All that go by the others come to its level in it. Who
        does not stays as strong, and counts again after it."""
        self.samples = {seat: Sample(name) for seat, name in players.items()}
        self.start = start
        names = set(players.values())
        known = {name: self.memory[name] for name in names if name in self.memory}
        if names != self.company:
            weakest = min(names, key=lambda name: known.get(name, Opponent()).attack, default=None)
            self.rivals = names - self.company or {weakest}
            self.company = names
            for each in known.values():
                each.waits = 0
        else:
            self.rivals = {name for name, each in known.items() if each.last >= PATIENCE * (1 + each.waits)}
            for name, each in known.items():
                each.waits += name in self.rivals
                each.effort -= CARE * bool(self.rivals)
        if self.rivals:
            for name, each in known.items():
                each.usual, each.last = None, 0
                if name not in self.rivals:
                    self.memory[name] = Opponent(effort=each.effort, waits=each.waits)

    def target(self, seats, now, limit, lead=0, sees=6):
        """Pieces a minute and skill, 0 to 1. lead: how much higher the others stand than the bot,
        as a part of the field; sees: how many next pieces it sees."""
        known = {}
        for seat, sample in self.samples.items():
            before = self.memory.get(sample.name, Opponent())
            known[seat] = replace(before).learn(*sample.rates(self.start, now))
        some = ([each for seat, each in known.items() if self.samples[seat].name in self.rivals]
                or [known[seat] for seat in seats] or [Opponent()])
        everybody = [*known.values()] or some
        pace, attack = together(some, everybody)
        harder = HARDER + ALONG * log(grown(everybody, "pace"))
        pace = min(limit, pace * exp(FASTER * harder))
        effort = sum(each.effort for each in some) / len(some)
        skill = skill_for(attack * exp(harder + effort + DANGER * max(0, -lead)) / pace, sees)
        # What skill cannot do, speed has to.
        return min(limit, pace * max(1, skill)), min(1, skill)

    def finish(self, reports, own_name, now):
        """Only completed matches affect later rounds."""
        ranked = {report.member: report.rank for report in reports
                  if report.rank and not report.left and not report.void}
        if own_name not in ranked:
            return
        known = {}
        for sample in self.samples.values():
            if sample.name in ranked and sample.placed:
                player = self.memory.pop(sample.name, Opponent()).learn(*sample.rates(self.start, now))
                player.rounds += 1
                known[sample.name] = self.memory[sample.name] = player
        if not known:
            return
        while len(self.memory) > 128:
            self.memory.popitem(last=False)
        ranks = {ranked[own_name], *map(ranked.get, known)}     # one for each team
        lesson = LESSON * (1 / len(ranks) - (ranked[own_name] == min(ranks)))
        calm = grown(known.values(), "pace") < GROWN
        for name, each in known.items():
            each.effort = bounded(each.effort + lesson, -2, 2)
            each.last = each.last + 1 if ranked[name] == max(ranks) else 0
            if not each.usual:
                each.usual = replace(each)
            elif calm:
                each.usual.pace += SETTLE * (each.pace - each.usual.pace)
                each.usual.attack += SETTLE * (each.attack - each.usual.attack)
