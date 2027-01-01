# tet-bot

로봇: a player for Hangame Tetris that is a program, and says so by its nickname. It comes in through the same door as
everybody, with an account, and plays by the messages of the original client.

**Here:** how it chooses a move, plays it and follows the chat. **Not here:** the pieces and what a clear sends ([tet-mino]),
messages ([tet-hgwire]). It knows nothing that other players do not see.

## Run

    pip install git+https://github.com/pie27182/tet-bot            Python 3.11 or later
    tet-bot --host play.example.org friend.example --account tet4bot --nick Tet4Bot

`--host` takes servers that have the same accounts, and the first that is there is used. The bot ends when a connection
is lost, so let whatever starts it start it again, such as systemd with `Restart=always`. `--help` has the rest.

It makes its account and a password by itself, and keeps that in `~/.config/tet4-bot/credentials/`. For an account that
exists, give the password once in `TET4_BOT_PASSWORD`. A test server on the same computer without TLS needs
`--host 127.0.0.1 --local-plaintext`.

## Talk to it

Whisper a command to it, or write `!bot create` into the chat. The first who does so controls it, or only those whom
`--controller NICKNAME` names.

| | |
|---|---|
| `create`, `create items` | opens a room, starts each round by itself |
| `join 12`, `follow Alice` | goes to that room, or wherever Alice is |
| `leave` | back to the lobby |
| `team 1` | 0 to 3, while waiting; 0 is none |
| `speed 80` | at most so many pieces a minute, 10 to 120 |
| `status`, `release`, `help` | |

What changes the room waits for the end of the round. It plays No Item and Item without a map, with up to six players and
in teams. Race, Survival, Painting, maps and rooms with a password are still missing.

## How it plays

It falls, turns, holds and locks like a player, with a bag of its own (`--seed` repeats one). It guesses from the last 15
seconds how strong the others are, and plays as fast and as hard as that, but not above `--speed`.

Who chooses the moves:

- [Cold Clear](https://github.com/MinusKelvin/cold-clear), if it is there: `cargo build --release -p cc-tbp` in its folder
  beside this one; or `cc-tbp` on the `PATH`, `TET4_BOT_ENGINE`, `--engine`. It is much stronger, and plays without items
  only.
- Else a small neural network, in plain Python.

| `bot/` | |
|---|---|
| `player.py` | the lobby, rooms, chat and a round |
| `engine.py`, `model.py`, `tetris-dqn.f32` | the places that a piece can reach, and which one the network takes |
| `tbp.py` | Cold Clear, by the Tetris Bot Protocol |
| `adaptive.py` | how strong the others are |
| `items.py` | items |
| `protocol.py`, `credentials.py`, `watched.py` | messages, the password, its field for those who watch |

`pip install ".[test]"`, then `python -m unittest` lets it play on a server of [tet-gate].

**To let something else choose,** make it speak the [Tetris Bot Protocol](https://github.com/tetris-bot-protocol/tbp-spec) and
give it as `--engine`. Every move is checked: only what a player could do is played.

The network is that of [nuno-faria/tetris-ai](https://github.com/nuno-faria/tetris-ai), its weights without the training,
under the [MIT license](bot/tetris-dqn.LICENSE). Cold Clear is MPL-2.0 and not included.

A part of [tet-pcbang](https://github.com/pie27182/tet-pcbang), which has the map and [the rules for changes][rules].

[tet-mino]: https://github.com/pie27182/tet-mino
[tet-hgwire]: https://github.com/pie27182/tet-hgwire
[tet-gate]: https://github.com/pie27182/tet-gate
[rules]: https://github.com/pie27182/tet-pcbang/blob/main/CONTRIBUTING.md
