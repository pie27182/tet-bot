"""How fast and how well to play: about as the others do. They are judged by what everybody sees,
the pieces they place, what they clear and how high they stand."""

from collections import OrderedDict, deque
from dataclasses import dataclass, field, replace
from math import exp

WINDOW = 12                         # seconds of a round that count
GUESS, SURE = 2, 5                  # so many seconds weighs what was known before: nothing, or rounds
PACE, SWIFT = 120, 400              # pieces a minute: of somebody unknown, and when each sends a row
LEAST, BRISK = 45, .5               # it is faster than the others if they are slow
LEAD = 1.5                          # who stands higher is pressed less, by this at most
LESSON = .25                        # what a lost round adds to the effort, and a won one takes
DRIVE, BEHIND = .1, -.4             # added each round that nobody's effort is below; else a lesson off
STRONGER = 8                        # how much more the strong count in a room than the weak
# Rows sent with each piece by skill, from 0 to 1, if it sees two next pieces or six: measured.
ROWS = {2: (.076, .185, .339, .47, .50), 6: (.116, .243, .505, .7, .75)}
SLIPS, SHADE = 76, 4                # in the unit of weights.json: a beginner's, and anybody's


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
        """Seconds watched, then pieces and rows in a minute."""
        end = now if self.stopped is None else self.stopped
        since = max(start, end - WINDOW)
        seconds = end - since
        if seconds < 3:
            return 0, 0, 0
        pieces = sum(since <= at <= end for at in self.placed)
        rows = sum(lines for at, lines in self.sent if since <= at <= end)
        return seconds, pieces * 60 / seconds, rows * 60 / seconds


@dataclass
class Opponent:
    """What is known of a player from earlier rounds."""
    pace: float = PACE
    attack: float = PACE ** 2 / SWIFT
    effort: float = 0               # more than 0: needs more than it seems
    rounds: int = 0

    def learn(self, seconds, pace, attack):
        if seconds:
            self.pace += seconds / (seconds + (SURE if self.rounds else GUESS)) * (pace - self.pace)
            if not self.rounds:             # the speed shows sooner than the rows
                self.attack = self.pace ** 2 / SWIFT
            self.attack += seconds / (seconds + SURE) * (attack - self.attack)
        return self


def together(values):
    """One number for all: near the highest, yet below it. So players that all go by the others,
    such as several bots, do not drive each other on."""
    return (sum(each ** STRONGER for each in values) / len(values)) ** (1 / STRONGER)


def skill_for(rows, sees=6):
    """The skill that sends so many rows with each piece; more than 1 if none does, and down to
    -0.5 for who sends nothing."""
    known = ROWS[sees]
    if rows < known[0]:
        return (rows / known[0] - 1) / 2
    for at, (low, high) in enumerate(zip(known, known[1:])):
        if rows < high:
            return (at + (rows - low) / (high - low)) / (len(known) - 1)
    return rows / known[-1]


def manner(skill):
    """How a skill thinks: what choose() in search.py takes."""
    able = max(0, skill)
    return dict(width=round(2 + 14 * able ** 2), depth=round(1 + 6 * able), greed=able,
                slips=SHADE + SLIPS * (1 - skill) ** 2)


class Adaptation:
    def __init__(self):
        self.memory = OrderedDict()
        self.samples = {}
        self.start = 0.0
        self.company, self.drive = set(), 0     # the others, and how far they have driven each other

    def begin(self, players, start):
        self.samples = {seat: Sample(name) for seat, name in players.items()}
        self.start = start
        if self.company != set(players.values()):
            self.company, self.drive = set(players.values()), 0

    def target(self, seats, now, limit, lead=0, sees=6):
        """Pieces a minute and skill, 0 to 1. lead: how much higher the others stand than the bot,
        as a part of the field; sees: how many next pieces it sees."""
        known = []
        for seat in seats:
            sample = self.samples[seat]
            before = self.memory.get(sample.name, Opponent())
            known.append(replace(before).learn(*sample.rates(self.start, now)))
        known = known or [Opponent()]
        pace = together([each.pace for each in known])
        pace = min(limit, max(pace, LEAST + BRISK * pace))
        attack = together([each.attack * exp(each.effort) for each in known]) * exp(self.drive - LEAD * lead)
        skill = skill_for(attack / pace, sees)
        # What skill cannot do, speed has to.
        return min(limit, pace * max(1, skill)), min(1, skill)

    def finish(self, reports, own_name, now):
        """Only completed matches affect later rounds."""
        ranked = {report.member: report.rank for report in reports
                  if report.rank and not report.left and not report.void}
        if own_name not in ranked:
            return
        behind = False
        for sample in self.samples.values():
            if sample.name not in ranked or not sample.placed:
                continue
            player = self.memory.pop(sample.name, Opponent())
            player.learn(*sample.rates(self.start, now))
            lost, won = ranked[sample.name] < ranked[own_name], ranked[sample.name] > ranked[own_name]
            player.effort += LESSON * (lost - won)
            player.effort = bounded(player.effort, -2, 2)
            behind |= player.effort < BEHIND
            player.rounds += 1
            self.memory[sample.name] = player
            if len(self.memory) > 128:
                self.memory.popitem(last=False)
        self.drive = bounded(self.drive + (-LESSON if behind else DRIVE), -2, 2)
