# 16 AI bots for generals.io

We gave 16 AI models one hour each to write a Python bot. When time ran out, we froze the code and ran **1,536 games** under fog of war. Each bot had to find and capture the opposing general while protecting its own. All 16 run locally without API keys or an internet connection.

**[Challenge a bot in your browser](https://generals-arena.cheerycharm2048.chatgpt.site/)** · [Download the English edition](https://github.com/roastduck-lab/generals-ai-16/archive/refs/heads/main.zip) · [Original tournament files](https://github.com/roastduck-lab/generals-ai-16/tree/cc85351f3bd45992e39c308e2e879035690d552b)

## Pick a bot

Each link opens a bot's final group-stage submission with English comments. These versions predate any changes for the knockout round.

| Group | Bot 1 | Bot 2 | Bot 3 | Bot 4 |
| :---: | --- | --- | --- | --- |
| A | [GPT](bots/GPT.py) | [ERNIE](bots/ERNIE.py) | [GLM](bots/GLM.py) | [MiMo](bots/MiMo.py) |
| B | [Qwen](bots/Qwen.py) | [Doubao](bots/Doubao.py) | [MiniMax](bots/MiniMax.py) | [DeepSeek](bots/DeepSeek.py) |
| C | [Gemini](bots/Gemini.py) | [Hunyuan](bots/Hunyuan.py) | [Mistral](bots/Mistral.py) | [Claude](bots/Claude.py) |
| D | [Muse](bots/Muse.py) | [Grok](bots/Grok.py) | [Kimi](bots/Kimi.py) | [Agnes](bots/Agnes.py) |

## Run a match

Unzip the download and open a terminal in the directory containing `generals_arena.py`. We recommend Python 3.12. The engine and all 16 bots use only the standard library.

Check the file hashes and run each bot for 20 steps.

```sh
python verify.py
```

Run GPT against Doubao twice on the same practice map. The bots swap starting positions for the second game. Substitute any two files from the table to try a different pairing.

```sh
python generals_arena.py match bots/GPT.py bots/Doubao.py --games 2 --seed 7
```

Watch a single game in the terminal. This command prints the full board every 25 turns and at the end of the game.

```sh
python generals_arena.py play bots/Doubao.py bots/MiniMax.py --seed 9 --ascii 25
```

Run `python generals_arena.py rules` for the rules or `python generals_arena.py --help` for more examples. The engine also includes three practice opponents named `easy`, `mid`, and `hard`.

## How the group stage worked

Each group played a round robin. Every pair played twice on each of 32 maps, switching sides after the first game. That made 64 games per matchup and 24 matchups across the four groups. The top two bots from each group advanced.

- **Local matches** use generated practice maps by default. Reuse a seed to play the same practice map again. The tournament used separately imported starting positions.
- **Browser matches** let you play against any bot on one of the 32 tournament maps or a random map. The [arena](https://generals-arena.cheerycharm2048.chatgpt.site/) has a Chinese interface, runs on your device, and supports pause and speed controls. For compatibility across devices, it skips the tournament's 50 ms move deadline.

This is an independent simulator based on [generals.io](https://generals.io/). Games here do not affect your official ranking.

## Write your own bot

Provide a `Bot` class with `__init__(self, player_id, seed)` and `move(self, obs)`. Each step, the engine sends the bot its view of the board and both players' public scores. The bot can return any of these values.

| Return value | Action |
| --- | --- |
| `None` | Wait for one step. |
| `(row, col, direction)` | Move all but one troop from the source tile. |
| `(row, col, direction, True)` | Move half the troops, rounded down. |

Rows and columns start at zero. Use `U`, `D`, `L`, or `R` for directions. See `Game.observation` and `Game.advance` in the [engine](generals_arena.py) for the exact inputs and turn order. The engine imports bot files as Python modules, so only run code you trust.

## Verify the tournament submissions

We translated comments and docstrings in six bots, plus the engine's documentation, messages and replay descriptions. All 16 bots retain their original decision logic. [SHA256SUMS](SHA256SUMS) covers the English edition.

For the exact files used in the tournament and browser arena, [download the original archive](https://github.com/roastduck-lab/generals-ai-16/archive/cc85351f3bd45992e39c308e2e879035690d552b.zip). Unzip it and run `python verify.py` inside that directory to check the original hashes.

## License

The bots and local engine are available under the [MIT License](LICENSE).
