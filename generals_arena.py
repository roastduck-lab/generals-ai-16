#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
generals_arena.py  ——  将军棋 AI 竞技场（按 generals.io 规则自制的本地模拟器）

只依赖 Python 3.8+ 标准库，单文件即可运行。完整说明见 README.md。

常用命令：
  python generals_arena.py selftest 你的口令          # 自检，输出校验码
  python generals_arena.py match my_bot.py mid        # 我的脚本对中档陪练，默认 40 局
  python generals_arena.py match my_bot.py hard --games 100 --seed 7
  python generals_arena.py play  my_bot.py hard --seed 3 --ascii 25   # 看一局的文字回放
  python generals_arena.py rules                      # 打印规则摘要

脚本接口（详见 README.md 与 my_bot.py）：
  class Bot:
      def __init__(self, player_id, seed): ...
      def move(self, obs): return None 或 (r, c, 方向) 或 (r, c, 方向, True)   # True = 只走一半兵力
"""
import sys, os, time, json, hashlib, importlib.util, traceback

VERSION = "1.1"

# ───────────────────────────── 常量 ─────────────────────────────
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3      # 看得见的地形
FOG, FOG_OBSTACLE = -1, -2                       # 看不见：普通迷雾 / 迷雾里的障碍（山或城，无法区分）
NEUTRAL = -1                                     # owner：中立或看不见
DIRS = {'U': (-1, 0), 'D': (1, 0), 'L': (0, -1), 'R': (0, 1)}

MAX_STEPS = 1600          # 每回合 2 步，一局最多 800 回合
MOVE_TIME_LIMIT = 0.05    # 每步思考上限 50 毫秒，超时这一步作废
INIT_TIME_LIMIT = 1.0     # Bot.__init__ 上限 1 秒


# ───────────────────────────── 可复现随机数 ─────────────────────────────
class Rng:
    """xorshift64*：不依赖 random 模块，任何 Python 版本结果一致。"""
    def __init__(self, seed):
        s = (int(seed) * 0x9E3779B97F4A7C15 + 0x1234567) & 0xFFFFFFFFFFFFFFFF
        self.s = s or 0x2545F4914F6CDD1D
    def next(self):
        s = self.s
        s ^= (s >> 12); s ^= (s << 25) & 0xFFFFFFFFFFFFFFFF; s ^= (s >> 27)
        self.s = s
        return (s * 0x2545F4914F6CDD1D) & 0xFFFFFFFFFFFFFFFF
    def randrange(self, n):
        return (self.next() >> 11) % n
    def random(self):
        return (self.next() >> 11) / float(1 << 53)
    def choice(self, seq):
        return seq[self.randrange(len(seq))]
    def shuffle(self, seq):
        for i in range(len(seq) - 1, 0, -1):
            j = self.randrange(i + 1)
            seq[i], seq[j] = seq[j], seq[i]


# ───────────────────────────── 地图生成 ─────────────────────────────
def generate_map(seed):
    """返回 (W, H, terrain, army, generals)。两座王城之间保证有不经过山和城的通路。"""
    rng = Rng(seed * 7919 + 13)
    for _ in range(200):
        W, H = 16 + rng.randrange(7), 16 + rng.randrange(7)
        terrain = [[EMPTY] * W for _ in range(H)]
        army = [[0] * W for _ in range(H)]
        for r in range(H):
            for c in range(W):
                if rng.random() < 0.20:
                    terrain[r][c] = MOUNTAIN
        ncity = W * H // 60 + rng.randrange(3)
        placed = 0
        while placed < ncity:
            r, c = rng.randrange(H), rng.randrange(W)
            if terrain[r][c] == EMPTY:
                terrain[r][c] = CITY; army[r][c] = 40 + rng.randrange(11); placed += 1
        free = [(r, c) for r in range(H) for c in range(W) if terrain[r][c] == EMPTY]
        need = int((W + H) * 0.45)
        for _try in range(60):
            g0, g1 = rng.choice(free), rng.choice(free)
            if abs(g0[0] - g1[0]) + abs(g0[1] - g1[1]) < need:
                continue
            seen = {g0}; q = [g0]
            while q:
                r, c = q.pop()
                for dr, dc in DIRS.values():
                    nr, nc = r + dr, c + dc
                    if 0 <= nr < H and 0 <= nc < W and (nr, nc) not in seen and terrain[nr][nc] == EMPTY:
                        seen.add((nr, nc)); q.append((nr, nc))
            if g1 in seen and len(seen) >= len(free) * 0.6:
                terrain[g0[0]][g0[1]] = GENERAL; terrain[g1[0]][g1[1]] = GENERAL
                army[g0[0]][g0[1]] = 1; army[g1[0]][g1[1]] = 1
                return W, H, terrain, army, [g0, g1]
    raise RuntimeError("地图生成失败，请换一个种子")


def load_official_map(path):
    """Read the initial board from Replay Utils or the published v13 1v1 archive schema."""
    try:
        with open(path, encoding="utf-8-sig") as file:
            replay = json.load(file)
        if not isinstance(replay, dict) or replay.get("version") not in (5, 6, 7, 13):
            raise ValueError("需要 Replay Utils v5–v7 或公开 1v1 数据集 v13 格式的 .gioreplay JSON")
        width, height = replay["mapWidth"], replay["mapHeight"]
        if not all(type(size) is int and size > 0 for size in (width, height)):
            raise ValueError("地图尺寸无效")
        generals, cities, mountains = (replay[name] for name in ("generals", "cities", "mountains"))
        garrisons = replay["cityArmies"]
        if len(generals) != 2 or len(replay["usernames"]) != 2:
            raise ValueError("需要两名玩家、两座王城的 1v1 回放")
        teams = replay.get("teams")
        if teams and (len(teams) != 2 or teams[0] == teams[1]):
            raise ValueError("两名玩家必须属于不同阵营")
        if len(cities) != len(garrisons) or any(type(n) is not int or n < 0 for n in garrisons):
            raise ValueError("城市与守军数量不匹配或守军无效")
        occupied = generals + cities + mountains
        if any(type(pos) is not int or not 0 <= pos < width * height for pos in occupied):
            raise ValueError("地图格位越界")
        if len(set(occupied)) != len(occupied):
            raise ValueError("地图地形格位重叠")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit("无法导入官方地图 %s：%s" % (path, error))

    terrain = [[EMPTY] * width for _ in range(height)]
    army = [[0] * width for _ in range(height)]
    for pos in mountains:
        row, col = divmod(pos, width)
        terrain[row][col] = MOUNTAIN
    for pos, garrison in zip(cities, garrisons):
        row, col = divmod(pos, width)
        terrain[row][col] = CITY
        army[row][col] = garrison
    starts = [divmod(pos, width) for pos in generals]
    for row, col in starts:
        terrain[row][col] = GENERAL
        army[row][col] = 1
    return width, height, terrain, army, starts


# ───────────────────────────── 对局引擎 ─────────────────────────────
class Game:
    """两人对局。玩家编号 0 和 1。"""
    def __init__(self, seed, swap=False, board=None):
        self.seed = seed
        if board is None:
            board = generate_map(seed)
        self.W, self.H, terrain, army, gens = board
        self.terrain = [row[:] for row in terrain]
        self.army = [row[:] for row in army]
        self.start_terrain = terrain
        self.start_army = army
        if swap:
            gens = [gens[1], gens[0]]
        self.generals = gens
        self.owner = [[NEUTRAL] * self.W for _ in range(self.H)]
        for p, (r, c) in enumerate(gens):
            self.owner[r][c] = p
        self.step = 0
        self.winner = None          # 0 / 1 / -1(平局)
        self.reason = ""
        self.seen_general = [False, False]     # seen_general[p]：玩家 p 是否已发现对方王城
        self.events = []
        self.moves = []             # 每步两个玩家的原始走法，用于回放
        self.last_ok = [True, True]

    # —— 视野与观测 ——
    def _visible(self, p):
        W, H, owner = self.W, self.H, self.owner
        vis = [[False] * W for _ in range(H)]
        for r in range(H):
            row = owner[r]
            for c in range(W):
                if row[c] == p:
                    for rr in (r - 1, r, r + 1):
                        if 0 <= rr < H:
                            vr = vis[rr]
                            for cc in (c - 1, c, c + 1):
                                if 0 <= cc < W:
                                    vr[cc] = True
        return vis

    def observation(self, p):
        W, H = self.W, self.H
        vis = self._visible(p)
        ter = [[0] * W for _ in range(H)]; own = [[NEUTRAL] * W for _ in range(H)]; arm = [[0] * W for _ in range(H)]
        e = 1 - p
        for r in range(H):
            for c in range(W):
                t = self.terrain[r][c]
                if vis[r][c]:
                    ter[r][c] = t; own[r][c] = self.owner[r][c]; arm[r][c] = self.army[r][c]
                else:
                    ter[r][c] = FOG_OBSTACLE if t in (MOUNTAIN, CITY) else FOG
        er, ec = self.generals[e]
        if vis[er][ec] and not self.seen_general[p] and self.terrain[er][ec] == GENERAL:
            self.seen_general[p] = True
            self.events.append((self.step, "P%d 发现了对方王城 (%d,%d)" % (p, er, ec)))
        return {
            "step": self.step, "turn": self.step // 2, "max_steps": MAX_STEPS,
            "width": W, "height": H, "me": p,
            "terrain": ter, "owner": own, "army": arm, "visible": vis,
            "my_general": tuple(self.generals[p]),
            "enemy_general": tuple(self.generals[e]) if self.seen_general[p] else None,
            "scores": self.scores(), "last_move_ok": self.last_ok[p],
        }

    def scores(self):
        s = [{"land": 0, "army": 0}, {"land": 0, "army": 0}]
        for r in range(self.H):
            for c in range(self.W):
                o = self.owner[r][c]
                if o >= 0:
                    s[o]["land"] += 1; s[o]["army"] += self.army[r][c]
        return s

    # —— 走子 ——
    def _apply(self, p, mv):
        """执行一步；返回是否合法。不合法的走法等于原地不动。"""
        try:
            if mv is None:
                return True
            r, c, d = int(mv[0]), int(mv[1]), str(mv[2]).upper()
            half = bool(mv[3]) if len(mv) > 3 else False
            dr, dc = DIRS[d]
        except Exception:
            return False
        if not (0 <= r < self.H and 0 <= c < self.W) or self.owner[r][c] != p or self.army[r][c] < 2:
            return False
        nr, nc = r + dr, c + dc
        if not (0 <= nr < self.H and 0 <= nc < self.W) or self.terrain[nr][nc] == MOUNTAIN:
            return False
        a = self.army[r][c]
        moving = a // 2 if half else a - 1
        if moving < 1:
            return False
        self.army[r][c] = a - moving
        to = self.owner[nr][nc]
        if to == p:
            self.army[nr][nc] += moving
        elif moving > self.army[nr][nc]:
            self.army[nr][nc] = moving - self.army[nr][nc]
            self.owner[nr][nc] = p
            t = self.terrain[nr][nc]
            if t == CITY:
                self.events.append((self.step, "P%d 占领城市 (%d,%d)" % (p, nr, nc)))
            if t == GENERAL and to >= 0:
                self.events.append((self.step, "P%d 攻陷对方王城 (%d,%d)" % (p, nr, nc)))
                self.winner = p; self.reason = "攻陷王城"
        else:
            self.army[nr][nc] -= moving
        return True

    def advance(self, mv0, mv1):
        """双方各走一步，然后结算增兵。先后手每步轮换。"""
        mvs = [mv0, mv1]
        first = self.step % 2
        for p in (first, 1 - first):
            if self.winner is None:
                self.last_ok[p] = self._apply(p, mvs[p])
        self.moves.append([_mv_json(mv0), _mv_json(mv1)])
        self.step += 1
        if self.winner is None:
            if self.step % 2 == 0:                       # 每回合：王城和已占城市 +1
                for r in range(self.H):
                    for c in range(self.W):
                        if self.owner[r][c] >= 0 and self.terrain[r][c] in (CITY, GENERAL):
                            self.army[r][c] += 1
            if self.step % 50 == 0:                      # 每 25 回合：所有己方格子 +1
                for r in range(self.H):
                    for c in range(self.W):
                        if self.owner[r][c] >= 0:
                            self.army[r][c] += 1
            if self.step >= MAX_STEPS:
                s = self.scores()
                k0, k1 = (s[0]["land"], s[0]["army"]), (s[1]["land"], s[1]["army"])
                self.winner = 0 if k0 > k1 else 1 if k1 > k0 else -1
                self.reason = "步数用尽，比占地（再比兵力）"

    def ascii(self):
        """上帝视角的字符地图：# 山，· 空地，城市/王城/兵力用字母和数字。"""
        out = []
        for r in range(self.H):
            row = []
            for c in range(self.W):
                t, o, a = self.terrain[r][c], self.owner[r][c], self.army[r][c]
                if t == MOUNTAIN: cell = " ## "
                else:
                    tag = "ab"[o] if o >= 0 else "."
                    if t == GENERAL: tag = tag.upper() if o >= 0 else "G"
                    mark = "*" if t == CITY else " "
                    cell = "%s%s%2s" % (mark, tag, a if a < 100 else "99") if (o >= 0 or t == CITY) else "  . "
                row.append(cell)
            out.append("".join(row))
        return "\n".join(out)

    def state_digest(self):
        h = hashlib.sha256()
        h.update(json.dumps([self.step, self.winner, self.owner, self.army], separators=(",", ":")).encode())
        return h.hexdigest()


def _mv_json(mv):
    try:
        if mv is None: return None
        return [int(mv[0]), int(mv[1]), str(mv[2]).upper(), bool(mv[3]) if len(mv) > 3 else False]
    except Exception:
        return "invalid"


# ───────────────────────────── 陪练共用工具 ─────────────────────────────
class _Base:
    """陪练的公共部分：记住见过的地形，提供寻路。你的脚本可以参考，但不必照抄。"""
    def __init__(self, player_id, seed=0):
        self.me = player_id
        self.rng = Rng(seed * 31 + player_id + 1)
        self.known = None           # 记忆中的地形：None 未知 / EMPTY / MOUNTAIN / CITY / GENERAL
        self.enemy_seen = {}        # 见过的敌方格子 -> 最后一次看到的步数

    def remember(self, obs):
        W, H = obs["width"], obs["height"]
        if self.known is None:
            self.known = [[None] * W for _ in range(H)]
        ter, own, vis = obs["terrain"], obs["owner"], obs["visible"]
        for r in range(H):
            for c in range(W):
                if vis[r][c]:
                    self.known[r][c] = ter[r][c]
                    if own[r][c] == 1 - self.me: self.enemy_seen[(r, c)] = obs["step"]
                    else: self.enemy_seen.pop((r, c), None)
                elif self.known[r][c] is None and ter[r][c] == FOG_OBSTACLE:
                    self.known[r][c] = FOG_OBSTACLE

    def blocked(self, obs, r, c, allow_city=False):
        k = self.known[r][c]
        if k == MOUNTAIN or k == FOG_OBSTACLE: return True
        if k == CITY and obs["owner"][r][c] != self.me and not allow_city: return True
        return False

    def dist_from(self, obs, targets, allow_city=False):
        """从一组目标格出发的 BFS 距离图（不可达为 None）。"""
        W, H = obs["width"], obs["height"]
        dist = [[None] * W for _ in range(H)]
        q = []
        for (r, c) in targets:
            dist[r][c] = 0; q.append((r, c))
        i = 0
        while i < len(q):
            r, c = q[i]; i += 1
            d = dist[r][c] + 1
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = r + dr, c + dc
                if 0 <= nr < H and 0 <= nc < W and dist[nr][nc] is None and not self.blocked(obs, nr, nc, allow_city):
                    dist[nr][nc] = d; q.append((nr, nc))
        return dist

    def step_toward(self, obs, r, c, dist):
        """从 (r,c) 沿距离图往目标走一步，返回方向字母或 None。"""
        best = None
        here = dist[r][c]
        for d, (dr, dc) in DIRS.items():
            nr, nc = r + dr, c + dc
            if 0 <= nr < obs["height"] and 0 <= nc < obs["width"] and dist[nr][nc] is not None:
                if here is None or dist[nr][nc] < here:
                    if best is None or dist[nr][nc] < best[0]:
                        best = (dist[nr][nc], d)
        return best[1] if best else None

    def my_tiles(self, obs, min_army=2):
        me, own, arm = self.me, obs["owner"], obs["army"]
        return [(arm[r][c], r, c) for r in range(obs["height"]) for c in range(obs["width"])
                if own[r][c] == me and arm[r][c] >= min_army]

    def capture_moves(self, obs, allow_city):
        """所有“走一步就能占下一个非己方格子”的走法：(得分, r, c, 方向)。"""
        me, own, arm, ter = self.me, obs["owner"], obs["army"], obs["terrain"]
        H, W = obs["height"], obs["width"]
        out = []
        for a, r, c in self.my_tiles(obs):
            for d, (dr, dc) in DIRS.items():
                nr, nc = r + dr, c + dc
                if not (0 <= nr < H and 0 <= nc < W) or own[nr][nc] == me: continue
                t = ter[nr][nc]
                if t == MOUNTAIN or a - 1 <= arm[nr][nc]: continue
                if t == CITY and own[nr][nc] == NEUTRAL and not allow_city: continue
                if t == GENERAL: score = 10000
                elif own[nr][nc] == 1 - me: score = 60 + (20 if t == CITY else 0)
                elif t == CITY: score = 50
                else: score = 40
                out.append((score, -a, r, c, d))
        out.sort(reverse=True)
        return out


class EasyBot(_Base):
    """入门档：随机走，能占格子时偏向占格子。"""
    def move(self, obs):
        self.remember(obs)
        caps = self.capture_moves(obs, allow_city=True)
        if caps and self.rng.random() < 0.6:
            s, _, r, c, d = self.rng.choice(caps)
            return (r, c, d)
        tiles = self.my_tiles(obs)
        if not tiles: return None
        a, r, c = self.rng.choice(tiles)
        dirs = [d for d, (dr, dc) in DIRS.items()
                if 0 <= r + dr < obs["height"] and 0 <= c + dc < obs["width"] and obs["terrain"][r + dr][c + dc] != MOUNTAIN]
        return (r, c, self.rng.choice(dirs)) if dirs else None


class MidBot(_Base):
    """中档：贪心扩张；攒出一支大军后直扑敌方（知道王城就打王城，否则往最近见过的敌方格子或未知区域走）。"""
    def target_dist(self, obs):
        if obs["enemy_general"]:
            return self.dist_from(obs, [obs["enemy_general"]])
        if self.enemy_seen:
            return self.dist_from(obs, list(self.enemy_seen.keys()))
        fog = [(r, c) for r in range(obs["height"]) for c in range(obs["width"]) if self.known[r][c] is None]
        return self.dist_from(obs, fog) if fog else None

    def move(self, obs):
        self.remember(obs)
        caps = self.capture_moves(obs, allow_city=obs["turn"] > 40)
        if caps and caps[0][0] >= 10000:
            return caps[0][2:5]
        tiles = self.my_tiles(obs)
        if not tiles: return None
        big = max(tiles)
        if big[0] >= 14 + obs["turn"] // 8:                      # 大军出动
            dist = self.target_dist(obs)
            if dist:
                d = self.step_toward(obs, big[1], big[2], dist)
                if d: return (big[1], big[2], d)
        if caps:                                                 # 扩张：优先打敌人，其次占空地
            return caps[0][2:5]
        # 没有可占的格子：把最大的一堆兵往最近的非己方格子挪
        front = [(r, c) for r in range(obs["height"]) for c in range(obs["width"])
                 if obs["owner"][r][c] != self.me and not self.blocked(obs, r, c)]
        if front:
            dist = self.dist_from(obs, front)
            d = self.step_toward(obs, big[1], big[2], dist)
            if d: return (big[1], big[2], d)
        return None


class HardBot(MidBot):
    """高档：在中档基础上加四件事——主力沿途收编兵力；主动攻打打得下的中立城市；
    王城受到明显威胁时回防；知道对方王城后集中主力直取。"""
    def __init__(self, player_id, seed=0):
        _Base.__init__(self, player_id, seed)
        self.city_army = {}

    def step_pickup(self, obs, r, c, dist):
        """和 step_toward 一样往目标走，但在同样近的走法里优先经过己方兵多的格子（顺路收编）。"""
        here = dist[r][c]; best = None
        for d, (dr, dc) in DIRS.items():
            nr, nc = r + dr, c + dc
            if 0 <= nr < obs["height"] and 0 <= nc < obs["width"] and dist[nr][nc] is not None:
                if here is None or dist[nr][nc] < here:
                    gain = obs["army"][nr][nc] if obs["owner"][nr][nc] == self.me else -obs["army"][nr][nc]
                    key = (-dist[nr][nc], gain)
                    if best is None or key > best[0]: best = (key, d)
        return best[1] if best else None

    def move(self, obs):
        self.remember(obs)
        me, own, arm, ter = self.me, obs["owner"], obs["army"], obs["terrain"]
        H, W, turn = obs["height"], obs["width"], obs["turn"]
        gr, gc = obs["my_general"]
        for r in range(H):
            for c in range(W):
                if obs["visible"][r][c]:
                    if ter[r][c] == CITY and own[r][c] == NEUTRAL: self.city_army[(r, c)] = arm[r][c]
                    else: self.city_army.pop((r, c), None)
        caps = self.capture_moves(obs, allow_city=True)
        if caps and caps[0][0] >= 10000:
            return caps[0][2:5]
        tiles = self.my_tiles(obs)
        if not tiles: return None

        # 1) 回防：王城 5 格内出现 8 兵以上、且比王城兵多的敌军
        threat = None
        for (r, c) in self.enemy_seen:
            if obs["visible"][r][c] and abs(r - gr) + abs(c - gc) <= 5 and arm[r][c] >= 8 and arm[r][c] > arm[gr][gc]:
                if threat is None or arm[r][c] > threat[0]: threat = (arm[r][c], r, c)
        if threat:
            ta, tr, tc = threat
            for a, r, c in sorted(tiles, reverse=True):
                for d, (dr, dc) in DIRS.items():
                    if (r + dr, c + dc) == (tr, tc) and a - 1 > ta:
                        return (r, c, d)
            gdist = self.dist_from(obs, [(gr, gc)], allow_city=True)
            helpers = [(a, r, c) for a, r, c in tiles if (r, c) != (gr, gc) and gdist[r][c] is not None and gdist[r][c] <= 8 and a >= 4]
            if helpers:
                a, r, c = max(helpers)
                d = self.step_toward(obs, r, c, gdist)
                if d: return (r, c, d)

        big = max(tiles)
        others = [m for m in caps if (m[2], m[3]) != (big[1], big[2])]
        # 2) 平时一半的步数留给扩张（用主力以外的格子）
        if others and (turn < 20 or big[0] < 12 or obs["step"] % 2 == 0):
            return others[0][2:5]
        if turn >= 20 and big[0] >= 12:
            dist = None
            if obs["enemy_general"]:                              # 3) 直取王城
                dist = self.dist_from(obs, [obs["enemy_general"]])
            else:
                reach = self.dist_from(obs, [(big[1], big[2])], allow_city=True)
                cities = [(reach[r][c], r, c) for (r, c), a in self.city_army.items()
                          if reach[r][c] is not None and a + 2 < big[0] and reach[r][c] <= 12]
                if cities:                                        # 4) 打得下的城市
                    _, cr, cc = min(cities)
                    dist = self.dist_from(obs, [(cr, cc)], allow_city=True)
                else:
                    dist = self.target_dist(obs)
            if dist:
                d = self.step_pickup(obs, big[1], big[2], dist)
                if d: return (big[1], big[2], d)
        if caps:
            return caps[0][2:5]
        front = [(r, c) for r in range(H) for c in range(W) if own[r][c] != me and not self.blocked(obs, r, c)]
        if front:
            dist = self.dist_from(obs, front)
            d = self.step_toward(obs, big[1], big[2], dist)
            if d: return (big[1], big[2], d)
        return None


BUILTIN = {"easy": EasyBot, "mid": MidBot, "hard": HardBot}


# ───────────────────────────── 加载与对局 ─────────────────────────────
def load_bot_class(spec):
    """spec 是陪练名（easy/mid/hard）或一个 .py 文件路径（文件里要有 class Bot）。"""
    if spec in BUILTIN:
        return BUILTIN[spec], spec
    path = os.path.abspath(spec)
    if not os.path.exists(path):
        raise SystemExit("找不到脚本：%s（陪练可选 easy / mid / hard）" % spec)
    name = "userbot_%s" % hashlib.sha256(path.encode()).hexdigest()[:8]
    sp = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(mod)
    if not hasattr(mod, "Bot"):
        raise SystemExit("%s 里没有 class Bot" % spec)
    return mod.Bot, os.path.basename(path)


def make_bot(cls, pid, seed):
    for args in ((pid, seed), (pid,), ()):
        try:
            return cls(*args)
        except TypeError:
            continue
    raise SystemExit("无法创建 Bot：__init__ 应为 (self, player_id, seed)")


def run_game(cls_a, cls_b, seed, swap=False, enforce_time=True, log=None, ascii_every=0, board=None):
    """cls_a 始终是我们关心的一方。swap=False 时它是 P0，swap=True 时它是 P1（并交换出生点）。
    返回 dict：winner_is_a(True/False/None), steps, reason, stats, game。"""
    g = Game(seed, board=board)
    a_pid = 1 if swap else 0
    classes = [cls_b, cls_a] if swap else [cls_a, cls_b]
    stats = [{"illegal": 0, "errors": 0, "overtime": 0, "t_sum": 0.0, "t_max": 0.0, "first_error": ""} for _ in range(2)]
    bots = []
    for p in range(2):
        t0 = time.perf_counter()
        try:
            bots.append(make_bot(classes[p], p, seed))
        except SystemExit:
            raise
        except Exception:
            bots.append(None); stats[p]["errors"] += 1; stats[p]["first_error"] = traceback.format_exc(limit=3)
        if enforce_time and time.perf_counter() - t0 > INIT_TIME_LIMIT:
            stats[p]["overtime"] += 1
    if log:
        log("地图种子 %d，大小 %dx%d，P0 王城 %s，P1 王城 %s" % (seed, g.W, g.H, g.generals[0], g.generals[1]))
    ev_i = 0
    while g.winner is None:
        mvs = [None, None]
        for p in range(2):
            obs = g.observation(p)
            if bots[p] is None: continue
            t0 = time.perf_counter()
            try:
                mv = bots[p].move(obs)
            except Exception:
                mv = None; stats[p]["errors"] += 1
                if not stats[p]["first_error"]: stats[p]["first_error"] = "第 %d 步：%s" % (g.step, traceback.format_exc(limit=3))
            dt = time.perf_counter() - t0
            stats[p]["t_sum"] += dt
            if dt > stats[p]["t_max"]: stats[p]["t_max"] = dt
            if enforce_time and dt > MOVE_TIME_LIMIT:
                stats[p]["overtime"] += 1; mv = None
            mvs[p] = mv
        g.advance(mvs[0], mvs[1])
        for p in range(2):
            if not g.last_ok[p]: stats[p]["illegal"] += 1
        if log:
            while ev_i < len(g.events):
                s, text = g.events[ev_i]; ev_i += 1
                log("  回合 %3d  %s" % (s // 2, text))
            if g.step % 50 == 0 or g.winner is not None:
                sc = g.scores()
                log("回合 %3d | P0 占地 %3d 兵力 %4d | P1 占地 %3d 兵力 %4d" % (g.step // 2, sc[0]["land"], sc[0]["army"], sc[1]["land"], sc[1]["army"]))
            if ascii_every and (g.step % (ascii_every * 2) == 0 or g.winner is not None):
                log(g.ascii()); log("")
    res = None if g.winner == -1 else (g.winner == a_pid)
    if log:
        log("结束：%s，原因：%s，共 %d 回合" % ("平局" if g.winner == -1 else "P%d 获胜" % g.winner, g.reason, g.step // 2))
    return {"winner_is_a": res, "steps": g.step, "reason": g.reason, "stats": stats, "a_pid": a_pid, "game": g}


def replay_dict(g, name0, name1):
    return {"version": VERSION, "seed": g.seed, "width": g.W, "height": g.H,
            "terrain": g.start_terrain, "start_army": g.start_army,
            "generals": [list(x) for x in g.generals], "players": [name0, name1], "moves": g.moves,
            "winner": g.winner, "reason": g.reason, "steps": g.step}


# ───────────────────────────── 命令行 ─────────────────────────────
def _opt(argv, name, default, cast=int):
    if name in argv:
        i = argv.index(name)
        try:
            v = cast(argv[i + 1])
        except Exception:
            raise SystemExit("参数 %s 需要一个值" % name)
        del argv[i:i + 2]
        return v
    return default

def _flag(argv, name):
    if name in argv:
        argv.remove(name); return True
    return False


def cmd_match(argv):
    games = _opt(argv, "--games", 40); seed0 = _opt(argv, "--seed", 1)
    official_dir = _opt(argv, "--official-maps", "", str)
    rdir = _opt(argv, "--save-replays", "", str); no_time = _flag(argv, "--no-time-limit")
    if len(argv) < 2:
        raise SystemExit("用法：match <脚本A> <脚本B> [--games 40] [--seed 1] [--official-maps 目录] [--save-replays 目录] [--no-time-limit]")
    cls_a, name_a = load_bot_class(argv[0]); cls_b, name_b = load_bot_class(argv[1])
    games += games % 2
    boards = {}
    if official_dir:
        if not os.path.isdir(official_dir):
            raise SystemExit("官方地图目录不存在：%s" % official_dir)
        paths = sorted(name for name in os.listdir(official_dir) if name.endswith(".gioreplay"))
        if len(paths) != games // 2:
            raise SystemExit("本场需要 %d 张官方地图，目录中找到 %d 张" % (games // 2, len(paths)))
        seen = set()
        for i, name in enumerate(paths):
            board = load_official_map(os.path.join(official_dir, name))
            signature = json.dumps(board, separators=(",", ":"))
            if signature in seen:
                raise SystemExit("官方地图重复：%s" % name)
            seen.add(signature)
            boards[i] = board
    w = l = d = 0; steps = 0; lost = []
    agg = {"illegal": 0, "errors": 0, "overtime": 0, "t_sum": 0.0, "t_max": 0.0, "moves": 0, "first_error": ""}
    t0 = time.time()
    for i in range(games // 2):
        for swap in (False, True):
            seed = seed0 + i
            r = run_game(cls_a, cls_b, seed, swap=swap, enforce_time=not no_time, board=boards.get(i))
            st = r["stats"][r["a_pid"]]
            for k in ("illegal", "errors", "overtime", "t_sum"): agg[k] += st[k]
            agg["t_max"] = max(agg["t_max"], st["t_max"]); agg["moves"] += r["steps"]
            if st["first_error"] and not agg["first_error"]: agg["first_error"] = "[种子 %d%s] %s" % (seed, " 换边" if swap else "", st["first_error"])
            steps += r["steps"]
            if r["winner_is_a"] is True: w += 1
            elif r["winner_is_a"] is False:
                l += 1; lost.append("%d%s" % (seed, "s" if swap else ""))
            else: d += 1
            if rdir and r["winner_is_a"] is not True:
                os.makedirs(rdir, exist_ok=True)
                n0, n1 = (name_b, name_a) if swap else (name_a, name_b)
                with open(os.path.join(rdir, "seed%d%s.json" % (seed, "_swap" if swap else "")), "w", encoding="utf-8") as f:
                    json.dump(replay_dict(r["game"], n0, n1), f, separators=(",", ":"))
    n = w + l + d
    print("%s 对 %s：%d 局（%d 张图，每张换边各打一次）" % (name_a, name_b, n, n // 2))
    print("  胜 %d  负 %d  平 %d   胜率 %.1f%%   平均 %.0f 回合   用时 %.1f 秒" % (w, l, d, 100.0 * (w + 0.5 * d) / n, steps / 2.0 / n, time.time() - t0))
    print("  %s 的运行情况：非法走法 %d 次，抛异常 %d 次，超时 %d 次，平均每步 %.2f 毫秒，最慢一步 %.1f 毫秒"
          % (name_a, agg["illegal"], agg["errors"], agg["overtime"], 1000 * agg["t_sum"] / max(1, agg["moves"]), 1000 * agg["t_max"]))
    if agg["first_error"]:
        print("  第一次异常：\n" + agg["first_error"])
    if lost:
        print("  输掉的对局（种子，带 s 表示换边）：" + " ".join(lost[:40]) + (" ..." if len(lost) > 40 else ""))
        ex = lost[0]
        replay_seed = int(ex.rstrip("s"))
        map_option = ""
        if official_dir:
            path = os.path.join(official_dir, paths[replay_seed - seed0]).replace(os.sep, "/")
            map_option = ' --official-map "%s"' % path
        swap_option = " --swap" if ex.endswith("s") else ""
        print("  复盘其中一局：python generals_arena.py play %s %s --seed %d%s%s"
              % (argv[0], argv[1], replay_seed, map_option, swap_option))


def cmd_play(argv):
    seed = _opt(argv, "--seed", 1); swap = _flag(argv, "--swap"); every = _opt(argv, "--ascii", 0)
    official_map = _opt(argv, "--official-map", "", str)
    out = _opt(argv, "--log", "", str); rfile = _opt(argv, "--save-replay", "", str); no_time = _flag(argv, "--no-time-limit")
    if len(argv) < 2:
        raise SystemExit("用法：play <脚本A> <脚本B> [--seed 1] [--official-map 文件] [--swap] [--ascii 25] [--log 文件] [--save-replay 文件] [--no-time-limit]")
    cls_a, name_a = load_bot_class(argv[0]); cls_b, name_b = load_bot_class(argv[1])
    lines = []
    def log(s):
        lines.append(s); print(s)
    n0, n1 = (name_b, name_a) if swap else (name_a, name_b)
    log("P0 = %s，P1 = %s（字符地图里 a/A 是 P0，b/B 是 P1，大写是王城，* 是城市，## 是山）" % (n0, n1))
    board = load_official_map(official_map) if official_map else None
    r = run_game(cls_a, cls_b, seed, swap=swap, enforce_time=not no_time, log=log, ascii_every=every, board=board)
    for p in range(2):
        st = r["stats"][p]
        log("P%d 运行情况：非法走法 %d，异常 %d，超时 %d，最慢一步 %.1f 毫秒" % (p, st["illegal"], st["errors"], st["overtime"], 1000 * st["t_max"]))
        if st["first_error"]: log("P%d 第一次异常：\n%s" % (p, st["first_error"]))
    if out:
        with open(out, "w", encoding="utf-8") as f: f.write("\n".join(lines) + "\n")
    if rfile:
        with open(rfile, "w", encoding="utf-8") as f: json.dump(replay_dict(r["game"], n0, n1), f, separators=(",", ":"))


def selftest_code(nonce):
    """用口令派生种子，实际打 4 局陪练对局，把终局状态做哈希。只有真的运行了代码才能得到正确结果。"""
    base = int(hashlib.sha256(("generals-arena|" + VERSION + "|" + str(nonce)).encode("utf-8")).hexdigest()[:8], 16) % 1000000
    h = hashlib.sha256()
    pairs = [(MidBot, HardBot), (HardBot, EasyBot)]
    for i in range(4):
        r = run_game(pairs[i % 2][0], pairs[i % 2][1], base + i, swap=(i >= 2), enforce_time=False)
        h.update(("%d|%d|%s|" % (base + i, r["steps"], r["game"].state_digest())).encode())
    return "ARENA-%s-%s" % (VERSION, h.hexdigest()[:12].upper())


def cmd_selftest(argv):
    nonce = argv[0] if argv else "default"
    t0 = time.time()
    code = selftest_code(nonce)
    print("Python %s" % sys.version.split()[0])
    print("口令：%s" % nonce)
    print("校验码：%s" % code)
    print("用时 %.1f 秒。请把上面三行原样回报给主办方。" % (time.time() - t0))


RULES = """规则摘要（完整版见 README.md）
1. 地图有山、中立城市和双方王城。本地生成的练习图每边 16~22 格；导入的官方地图沿用原棋盘。
2. 一局最多 {MAX_STEPS} 步，每 2 步算 1 回合。每步每方最多走一次：把一格的兵推到上下左右相邻的一格。
3. 走子时原地留 1 个兵，其余全部移动；也可以只走一半（向下取整）。兵力不足 2 的格子不能走。
4. 走进己方格子：兵力相加。走进别人的或中立的格子：兵多于对方则占领，剩余为差值；否则对方减去你的兵。
5. 每回合结束，王城和你占的城市各 +1 兵；每 25 回合，你的所有格子各 +1 兵。
6. 你只能看见自己格子周围一圈（含斜角）。看不见的山和城都显示为“迷雾障碍”，分不出是哪种。
7. 占领对方王城立即获胜。{MAX_STEPS} 步打完则比占地，再比总兵力，都相同算平局。
8. 每步思考上限 50 毫秒，超时或抛异常这一步作废；非法走法等于原地不动。""".format(MAX_STEPS=MAX_STEPS)


def main():
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__); return
    cmd, rest = argv[0], argv[1:]
    if cmd == "match": cmd_match(rest)
    elif cmd == "play": cmd_play(rest)
    elif cmd == "selftest": cmd_selftest(rest)
    elif cmd == "rules": print(RULES)
    else:
        raise SystemExit("未知命令 %s。可用：match / play / selftest / rules" % cmd)


if __name__ == "__main__":
    main()
