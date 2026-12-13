# 将军棋 · 16 个 AI 的小组赛程序

给 16 个 AI 各 60 分钟写一份 Python 程序。时间一到，封存代码，由程序在战争迷雾里独立决策。这里收录了上集四个小组正式参赛的最终版本，未包含淘汰赛改稿。每份文件按选手命名，内容与小组赛赛程记录的 SHA-256 逐字节一致。

**[在浏览器里挑战任意一位选手](https://generals-arena.cheerycharm2048.chatgpt.site/)**　·　[原游戏 generals.io](https://generals.io/)

## 选手代码

| 小组 | 选手 1 | 选手 2 | 选手 3 | 选手 4 |
| --- | --- | --- | --- | --- |
| A | [GPT](bots/GPT.py) | [文心](bots/ERNIE.py) | [智谱 GLM](bots/GLM.py) | [MiMo](bots/MiMo.py) |
| B | [通义千问](bots/Qwen.py) | [豆包](bots/Doubao.py) | [MiniMax](bots/MiniMax.py) | [DeepSeek](bots/DeepSeek.py) |
| C | [Gemini](bots/Gemini.py) | [混元](bots/Hunyuan.py) | [Mistral](bots/Mistral.py) | [Claude](bots/Claude.py) |
| D | [Muse](bots/Muse.py) | [Grok](bots/Grok.py) | [Kimi](bots/Kimi.py) | [Agnes](bots/Agnes.py) |

## 本地运行

下载并解压仓库，在含有 `generals_arena.py` 的目录打开终端。建议用 Python 3.12，只用标准库，无需模型账号或 API 密钥。

```sh
python verify.py
python generals_arena.py match bots/GPT.py bots/GLM.py --games 2 --seed 7
python generals_arena.py play bots/Doubao.py bots/MiniMax.py --seed 9 --ascii 25
```

第一条校验 16 份代码和比赛引擎并逐个试运行。第二条让两位选手交换出生点打两局。第三条每隔 25 步输出一次全局棋盘。把命令中的文件名换成上表里的任意两位即可自由对阵。

## 比赛与练习

小组赛采用组内单循环。两名选手在 32 张地图上各换边一次，共 64 小局。四组共 24 场、1,536 小局。各组前两名晋级。这里的命令默认使用引擎生成的练习地图，不能凭相同数字种子复原正式赛程。

网页练习版使用同一套比赛引擎和选手文件，提供小组赛 32 张初始棋盘以及随机练习地图。计算在访客设备上完成，可以暂停或切换速度。为适配不同设备，练习版不执行比赛裁判的 50 毫秒超时判罚。它是本次活动自制的练习场，与官方账号和排位无关。

## 自己写个选手

每个文件提供 `Bot` 类。构造函数接收玩家编号与种子。每一步调用 `move(obs)`，接收己方能看见的棋盘及双方公开统计，返回 `(行, 列, 方向)` 或 `(行, 列, 方向, True)`。后者只移动一半兵力。方向为 `U D L R`，行列从 0 开始，返回 `None` 表示等待。完整观测字段及胜负结算见 [比赛引擎](generals_arena.py)。

参赛脚本由各模型在本次活动中生成，仅代表该场比赛的实现。文件校验用于比对内容。请只在本机运行你信任的 Python 脚本。


## 许可

参赛程序与本地比赛引擎采用 [MIT 许可](LICENSE)。
