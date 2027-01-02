# tet-bot

로봇: a player for Hangame Tetris that is a program, and says so by its nickname. It comes in through the same door as
everybody, with an account, and plays by the messages of the original client.

**Here:** how it chooses a move, plays it and does what it is told. **Not here:** the pieces and what a clear sends ([tet-mino]),
messages ([tet-hgwire]). It knows nothing that other players do not see.

## Run

    pip install git+https://github.com/pie27182/tet-bot            Python 3.11 or later
    tet-bot --host play.example.org friend.example --account tet4bot --nick Tet4Bot

`--host` takes servers that have the same accounts, and the first that is there is used. The bot ends when a connection
is lost, so let whatever starts it start it again, such as systemd with `Restart=always`. `--help` has the rest.

A server of [tet-pcbang](https://github.com/pie27182/tet-pcbang#bots) has `./pcbang bot` for it, and a service.

It makes its account and a password by itself, and keeps that in `~/.config/tet4-bot/credentials/`. For an account that
exists, give the password once in `TET4_BOT_PASSWORD`. A test server on the same computer without TLS needs
`--host 127.0.0.1 --local-plaintext`.

## Talk to it

It is friends with everybody who asks. From your room invite it like any player in the lobby, in the original or in the
browser: it comes, and goes back to the lobby when all others have left that room. If it cannot come it whispers why. Who
is in a room already cannot be invited; the list of friends shows where it is.

The rest it is told by a whisper in the chat: `/w Tet4Bot create`.

| | |
|---|---|
| `create`, `create items` | opens a room of its own and starts each round by itself |
| `leave` | back to the lobby |
| `team 1` | 0 to 3, while waiting; 0 is none |
| `release` | now others can tell it what to do |
| `status`, `help` | |

In a room of its own it stays when all others have gone, and starts again as soon as somebody comes in. It obeys the first
who tells it to do something, until that player whispers `release` or has left the server; then the next. An invitation
does not count as that. With `--controller NICKNAME` it obeys nobody else, and comes to nobody else.

As the host it waits six seconds after each round, so that one can leave. It leaves only after the round. It plays No Item
and Item without a map, with up to six players and in teams. Race, Survival, Painting and maps are still missing.

## How it plays

It falls, turns, holds and locks like a player, no key faster than the picture, 60 in a second. It gets
[the same pieces as the others][shared] if all in the room can share them, else from a bag of its own (`--seed` repeats
one). It looks no further ahead than a player sees. Hold comes back as often and as many next pieces are seen as the best
equipped player of the round has it: five times and two pieces if nobody bought more.

**How it chooses.** For each piece it tries all places that keys can reach, goes on from the best fields with the next
pieces, and takes the move that leads to the best one: [search.py](bot/search.py). Which field is good it has learnt:

- A small neural network, [network.json](bot/network.json), says how many rows a field will still send. It learnt that
  from millions of fields in games of the bot against itself. It knows which pieces the bag still has, as everybody does
  who counts: each bag has one of each.
- [weights.json](bot/weights.json) finds the fields worth showing to it, and counts beside it. It has the numbers of four
  players: a beginner, one that keeps its field tidy, one that builds up for four rows, and one that knows everything.
  With less skill the bot plays like these, or like something between two of them.

The rest are rules: where a piece can go, what a clear sends, and how well to play against whom.

What it is for is what this game pays for: four rows, T-spins with one to three rows, small ones too, these one after
another, and combos. Other pieces are turned into gaps where that helps the field. An empty field sends nothing of its own
here (0x4e3650), and only a T counts as a spin (0x57d940). The bot still empties the field when it sees a way.

When the others stand high it counts more what a move sends at once, and while they stand low it builds. Garbage comes
at once in this game and cannot be countered, so the best defence is to send first.

**What it does not do.** The openers of guides, such as TKI or the DT Cannon. It was tried: a DT Cannon that never fails,
eleven rows with seventeen pieces, won no more often than what the bot does by itself, which is to build up and then
clear row after row, since a combo sends up to four rows with each piece here. To teach the network on 14,000 fields from the
guides of Hard Drop did not make it stronger either.

Between moves that are about as good it takes one or another, so no two games are the same.

**How well it plays.** About as well as the others, so that it wins no more than its share of the rounds, half of them
between two: [adaptive.py](bot/adaptive.py).

- From the pieces they place and what they clear it takes their speed and the skill it needs, before each piece: the
  speed from the last twelve seconds, the rows from the last forty. A clear counts as between two players, since with
  six in the room it sends fewer rows. Team mates do not count.
- It is about a tenth faster than the slowest of the others, and more only if it takes more to send as many rows as the
  strongest. It thinks, then moves and drops, and no two pieces take the same time.
- It does not lose on purpose. With less skill it knows less and looks less far ahead, but makes no mistakes by chance:
  against most players it builds up neatly, and only for beginners it leaves holes, about as many as they do. At every
  skill it takes the rows that it can send, and presses who stands high.
- While it stands higher than the others it tries harder, but never less because it is winning.
- From round to round it tries harder after it has won less than its share, and less after it has won more.
- In the first round with somebody new only they count, so it comes to their level at once. Whoever came last three
  times in a row gets such a round, too, and later less often.
- It does not know who else is a bot. Bots among themselves drive each other on until they play as well and as fast as
  they can, up to `--speed`, but only while everybody in the room comes along. So they do not run away from a player.

| `bot/` | |
|---|---|
| `player.py` | the lobby, rooms, chat and a round |
| `search.py`, `network.json`, `weights.json` | which place is the best |
| `engine.py` | the field, and the keys that bring a piece to its place |
| `adaptive.py` | how strong the others are, and how well to play |
| `items.py` | items |
| `protocol.py`, `credentials.py`, `watched.py` | messages, the password, its field for those who watch |

`pip install ".[test]"`, then `python -m unittest` lets it play on a server of [tet-gate].

A part of [tet-pcbang](https://github.com/pie27182/tet-pcbang), which has the map and [the rules for changes][rules].

[tet-mino]: https://github.com/pie27182/tet-mino
[tet-hgwire]: https://github.com/pie27182/tet-hgwire
[tet-gate]: https://github.com/pie27182/tet-gate
[shared]: https://github.com/pie27182/tet-hgwire/blob/main/PROTOCOL.md#shared-piece-seed-for-capable-clients
[rules]: https://github.com/pie27182/tet-pcbang/blob/main/CONTRIBUTING.md
