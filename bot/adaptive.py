"""How fast and how well to play: about as the others do. They are judged by what everybody sees,
the pieces they place, the rows they send and how high they stand."""

from collections import OrderedDict, deque
from dataclasses import dataclass, field, replace
from math import exp

WINDOW = 20                         # seconds of a round that count
GUESS, SURE = 4, 10                 # so many seconds weighs what was known before: nothing, or rounds
PACE, ATTACK = 60, 15               # of somebody unknown, in a minute
LEAD = .8                           # who stands higher is pressed less, by this at most
LESSON = .25                        # what a lost round adds to the effort
WINS, STRONG = (.45, .65), 100      # rounds to win: against a beginner, and who sends so many rows
# Rows sent with each piece by skill, from 0 to 1, if it sees two next pieces or six: measured.
ROWS = {2: (0, .06, .36, .51, .53), 6: (.01, .15, .53, .75, .79)}
SLIPS, SHADE = 32, 1                # in the unit of weights.json: a beginner's, and anybody's


def bounded(value, low=0.0, high=1.0):
    return min(high, max(low, value))


@dataclass
class Sample:
    """An opponent in this round."""
    name: str
    placed: deque = field(default_factory=lambda: deque(maxlen=128))
    garbage: deque = field(default_factory=lambda: deque(maxlen=128))
    stopped: float | None = None

    def rates(self, start, now):
        """Seconds watched, then pieces and rows in a minute."""
        end = now if self.stopped is None else self.stopped
        since = max(start, end - WINDOW)
        seconds = end - since
        if seconds < 3:
            return 0, 0, 0
        pieces = sum(since <= at <= end for at in self.placed)
        rows = sum(lines for at, lines in self.garbage if since <= at <= end)
        return seconds, pieces * 60 / seconds, rows * 60 / seconds


@dataclass
class Opponent:
    """What is known of a player from earlier rounds."""
    pace: float = PACE
    attack: float = ATTACK
    effort: float = 0               # more than 0: needs more than it seems
    rounds: int = 0

    def learn(self, seconds, pace, attack):
        if seconds:
            share = seconds / (seconds + (SURE if self.rounds else GUESS))
            self.pace += share * (pace - self.pace)
            self.attack += share * (attack - self.attack)
        return self


def skill_for(rows, sees=6):
    """The skill that sends so many rows with each piece; more than 1 if none does."""
    known = ROWS[sees]
    for at, (low, high) in enumerate(zip(known, known[1:])):
        if rows < high:
            return (at + max(0, (rows - low) / (high - low))) / (len(known) - 1)
    return rows / known[-1]


def manner(skill):
    """How a skill thinks: what choose() in search.py takes."""
    return dict(width=round(2 + 14 * skill ** 2), depth=round(1 + 6 * skill),
                slips=SHADE + SLIPS * (1 - skill) ** 2)


class Adaptation:
    def __init__(self):
        self.memory = OrderedDict()
        self.samples = {}
        self.start = 0.0

    def begin(self, players, start):
        self.samples = {seat: Sample(name) for seat, name in players.items()}
        self.start = start

    def rival(self, seats, now):
        """The strongest of these, as far as one can tell by now."""
        known = []
        for seat in seats:
            sample = self.samples[seat]
            before = self.memory.get(sample.name, Opponent())
            known.append(replace(before).learn(*sample.rates(self.start, now)))
        return max(known, key=lambda each: each.attack * exp(each.effort), default=Opponent())

    def target(self, seats, now, limit, lead=0, sees=6):
        """Pieces a minute and skill, 0 to 1. lead: how much higher the others stand than the bot,
        as a part of the field; sees: how many next pieces it sees."""
        rival = self.rival(seats, now)
        pace = bounded(rival.pace, 10, limit)
        skill = skill_for(rival.attack * exp(rival.effort - LEAD * lead) / pace, sees)
        # What skill cannot do, speed has to.
        return min(limit, pace * max(1, skill)), min(1, skill)

    def finish(self, reports, own_name, now):
        """Only completed matches affect later rounds."""
        ranked = {report.member: report.rank for report in reports
                  if report.rank and not report.left and not report.void}
        if own_name not in ranked:
            return
        for sample in self.samples.values():
            if sample.name not in ranked or not sample.placed:
                continue
            player = self.memory.pop(sample.name, Opponent())
            player.learn(*sample.rates(self.start, now))
            if ranked[sample.name] < ranked[own_name]:
                player.effort += LESSON
            elif ranked[sample.name] > ranked[own_name]:
                # So many lessons the other way that it wins about as often as it should.
                wins = WINS[0] + (WINS[1] - WINS[0]) * bounded(player.attack / STRONG)
                player.effort -= LESSON * (1 - wins) / wins
            player.effort = bounded(player.effort, -2, 2)
            player.rounds += 1
            self.memory[sample.name] = player
            if len(self.memory) > 128:
                self.memory.popitem(last=False)
