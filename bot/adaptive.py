"""How fast and how well to play: about as the others do. They are judged by what everybody sees,
the pieces they place, what they clear and how high they stand."""

from collections import OrderedDict, deque
from dataclasses import dataclass, field, replace
from math import exp

WINDOW, LONG = 12, 40               # seconds of a round that count for the speed, and for the rows
GUESS, SURE, SLOW = 2, 5, 40        # so many seconds weighs what was known: a guess, rounds, the rows
PACE, SWIFT = 90, 400               # pieces a minute: of somebody unknown, and when each sends a row
LEAST, BRISK = 28, .5               # it is faster than the others if they are slow
WEAK = .1                           # rows with each piece: for less nobody is taken to be weaker
DANGER = 1                          # how much harder it tries the higher it stands above the others
LESSON = .25                        # what a lost round adds to the effort, and a won one takes
DRIVE, BEHIND = .05, -.4            # added each round that nobody's effort is below; else a lesson off
ALONG, PUSH = 1.1, 4                # the others have become so many times stronger: so many times that
STRONGER = 8                        # how much more the strong count in a room than the weak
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

    def learn(self, seconds, pace, long, attack):
        if seconds:
            self.pace += seconds / (seconds + (SURE if self.rounds else GUESS)) * (pace - self.pace)
            if not self.rounds:             # the speed shows sooner than the rows
                self.attack = self.pace ** 2 / SWIFT
            self.attack += long / (long + SLOW) * (attack - self.attack)
        return self


def together(values):
    """One number for all: near the highest, yet below it. So players that all go by the others,
    such as several bots, do not drive each other on."""
    return (sum(each ** STRONGER for each in values) / len(values)) ** (1 / STRONGER)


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
        self.company, self.drive = set(), 0     # the others, and how far they have driven each other
        self.usual = 0                          # how strong these were

    def begin(self, players, start):
        self.samples = {seat: Sample(name) for seat, name in players.items()}
        self.start = start
        if self.company != set(players.values()):
            self.company, self.drive, self.usual = set(players.values()), 0, 0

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
        attack = together([max(each.attack, WEAK * each.pace) * exp(each.effort) for each in known])
        skill = skill_for(attack * exp(self.drive + DANGER * max(0, -lead)) / pace, sees)
        # What skill cannot do, speed has to.
        return min(limit, pace * max(1, skill)), min(1, skill)

    def finish(self, reports, own_name, now):
        """Only completed matches affect later rounds."""
        ranked = {report.member: report.rank for report in reports
                  if report.rank and not report.left and not report.void}
        if own_name not in ranked:
            return
        behind, known = False, []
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
            known.append(player.attack)
            self.memory[sample.name] = player
            if len(self.memory) > 128:
                self.memory.popitem(last=False)
        if known:
            strong = together(known)
            before = self.usual or strong
            self.usual = (strong + before) / 2
            push = DRIVE * (PUSH if strong > ALONG * before else 1)
            self.drive = bounded(self.drive + (-LESSON if behind else push), -2, 2)
