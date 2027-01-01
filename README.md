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

Whisper to it in the chat, in the original or in the browser: `/w Tet4Bot create`. Only those whom `--controller NICKNAME`
names can do so. If nobody is named it is the first who does, until that player is gone.

| | |
|---|---|
| `create`, `create items` | opens a room, starts each round by itself |
| `join 12` | goes to that room |
| `follow Alice`, `follow` | goes wherever Alice is, or you |
| `leave` | back to the lobby |
| `team 1` | 0 to 3, while waiting; 0 is none |
| `speed 80` | at most so many pieces a minute, 10 to 240 |
| `status`, `release`, `help` | |

In a room it stays when all others have gone, and starts again as soon as somebody comes in.
As the host it waits six seconds after each round, so that one can leave. What changes the room waits
for the end of the round. It plays No Item and Item without a map, with up to six players and
in teams. Race, Survival, Painting, maps and rooms with a password are still missing.

## How it plays

It falls, turns, holds and locks like a player, with a bag of its own (`--seed` repeats one). Hold comes back as often
and as many next pieces are seen as the best equipped player of the round has it: five times and two pieces if nobody
bought more.

**What it looks for.** For each piece it tries all places that keys can reach, goes on from the best fields with the next
pieces, and takes the move that leads to the best one: [search.py](bot/search.py). So it finds what this game pays for:
four rows, T-spins with one to three rows, small ones too, these one after another, and combos. Other pieces that are
turned into a gap are only good for the field, and an empty field brings nothing of its own, as in the original.
What is good or bad is in [weights.json](bot/weights.json), found by letting the bot play against itself.

**How well it plays.** About as well as the others, so that both sides win rounds: [adaptive.py](bot/adaptive.py).

- From the pieces they place and the rows they send it takes their speed and the skill it needs. With less skill it
  looks less far ahead and slips more often.
- In a round, whoever stands higher is pressed less, and it tries harder if that is itself.
- From round to round it tries harder after it has lost and less after it has won. A beginner should win about every other
  round, somebody very strong about one of three.
- Against the strongest it does all it can, up to `--speed`.

| `bot/` | |
|---|---|
| `player.py` | the lobby, rooms, chat and a round |
| `search.py`, `weights.json` | which place is the best |
| `engine.py` | the field, and the keys that bring a piece to its place |
| `adaptive.py` | how strong the others are, and how well to play |
| `items.py` | items |
| `protocol.py`, `credentials.py`, `watched.py` | messages, the password, its field for those who watch |

`pip install ".[test]"`, then `python -m unittest` lets it play on a server of [tet-gate].

A part of [tet-pcbang](https://github.com/pie27182/tet-pcbang), which has the map and [the rules for changes][rules].

[tet-mino]: https://github.com/pie27182/tet-mino
[tet-hgwire]: https://github.com/pie27182/tet-hgwire
[tet-gate]: https://github.com/pie27182/tet-gate
[rules]: https://github.com/pie27182/tet-pcbang/blob/main/CONTRIBUTING.md
