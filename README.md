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

Whisper to it in the chat, in the original or in the browser: `/w Tet4Bot create`. It obeys the first who tells it to do
something, until that player whispers `release` or has left the server. Then it stays where it is, plays on, and
obeys the next. With `--controller NICKNAME` it obeys nobody else.

| | |
|---|---|
| `create`, `create items` | opens a room, starts each round by itself |
| `join 12` | goes to that room |
| `follow Alice`, `follow` | goes wherever Alice is, or you |
| `leave` | back to the lobby |
| `team 1` | 0 to 3, while waiting; 0 is none |
| `speed 80` | at most so many pieces a minute, 10 or more |
| `status`, `release`, `help` | |

In a room it stays when all others have gone, and starts again as soon as somebody comes in.
As the host it waits six seconds after each round, so that one can leave. What changes the room waits
for the end of the round. It plays No Item and Item without a map, with up to six players and
in teams. Race, Survival, Painting, maps and rooms with a password are still missing.

## How it plays

It falls, turns, holds and locks like a player, no key faster than the picture, 60 in a second. It gets
[the same pieces as the others][shared] if all in the room can share them, else from a bag of its own (`--seed` repeats
one). It looks no further ahead than a player sees. Hold comes back as often and as many next pieces are seen as the best
equipped player of the round has it: five times and two pieces if nobody bought more.

**How it chooses.** For each piece it tries all places that keys can reach, goes on from the best fields with the next
pieces, and takes the move that leads to the best one: [search.py](bot/search.py). Which field is good it has learnt:

- A small neural network, [network.json](bot/network.json), says how many rows a field will still send. It learnt that
  from millions of fields in games of the bot against itself.
- [weights.json](bot/weights.json) finds the fields worth showing to it, and counts a little beside it. These numbers
  come from games against itself, too.

The rest are rules: where a piece can go, what a clear sends, and how well to play against whom.

What it is for is what this game pays for: four rows, T-spins with one to three rows, small ones too, these one after
another, and combos. Other pieces are turned into gaps where that helps the field. An empty field sends nothing of its own
here (0x4e3650), and only a T counts as a spin (0x57d940). The bot still empties the field when it sees a way.

Between moves that are about as good it takes one or another, so no two games are the same.

**How well it plays.** About as well as the others, so that both sides win rounds: [adaptive.py](bot/adaptive.py).

- From the pieces they place and the rows they send it takes their speed and the skill it needs. With less skill it
  looks less far ahead and slips more often.
- In a round, whoever stands higher is pressed less, and it tries harder if that is itself.
- From round to round it tries harder after it has lost and less after it has won. A beginner should win about every other
  round, somebody very strong about one of three.
- Against the strongest it does all it can, as fast as keys and its computer allow, or up to `--speed`.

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
