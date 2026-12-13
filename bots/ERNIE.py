# -*- coding: utf-8 -*-
"""ERNIE tracks terrain, expands early, takes cities, defends its general and concentrates troops for a final push."""

DIRS = {'U': (-1, 0), 'D': (1, 0), 'L': (0, -1), 'R': (0, 1)}
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
NEUTRAL = -1

BIG_MIN = 12      # Minimum size of the main stack before it advances
TURN_MIN = 20     # Earliest turn on which the main stack can advance
CITY_REACH = 16   # Maximum distance the main stack will travel to take a city


class _RNG:
    def __init__(self, s):
        self.s = (int(s) * 2654435761 + 12345) & 0x7FFFFFFF or 1
    def next(self):
        self.s = (self.s * 1103515245 + 12345) & 0x7FFFFFFF
        return self.s
    def randrange(self, n):
        return self.next() % n
    def random(self):
        return self.next() / float(0x7FFFFFFF)
    def choice(self, seq):
        return seq[self.randrange(len(seq))]


class Bot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.seed = seed
        self.rng = _RNG(seed * 31 + player_id + 1)
        self.known = None
        self.enemy_seen = {}
        self.city_army = {}

    def remember(self, obs):
        W, H = obs["width"], obs["height"]
        if self.known is None:
            self.known = [[None] * W for _ in range(H)]
        ter, own, vis = obs["terrain"], obs["owner"], obs["visible"]
        me = self.me
        for r in range(H):
            for c in range(W):
                if vis[r][c]:
                    self.known[r][c] = ter[r][c]
                    if own[r][c] == 1 - me:
                        self.enemy_seen[(r, c)] = obs["step"]
                    else:
                        self.enemy_seen.pop((r, c), None)
                elif self.known[r][c] is None and ter[r][c] == FOG_OBSTACLE:
                    self.known[r][c] = FOG_OBSTACLE
        for r in range(H):
            for c in range(W):
                if vis[r][c]:
                    if ter[r][c] == CITY and own[r][c] == NEUTRAL:
                        self.city_army[(r, c)] = obs["army"][r][c]
                    elif own[r][c] == me:
                        self.city_army.pop((r, c), None)

    def blocked(self, obs, r, c, allow_city=False):
        k = self.known[r][c]
        if k == MOUNTAIN or k == FOG_OBSTACLE:
            return True
        if k == CITY and obs["owner"][r][c] != self.me and not allow_city:
            return True
        return False

    def dist_from(self, obs, targets, allow_city=False):
        W, H = obs["width"], obs["height"]
        dist = [[None] * W for _ in range(H)]
        q = []
        for (r, c) in targets:
            if 0 <= r < H and 0 <= c < W and dist[r][c] is None:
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
        best = None
        here = dist[r][c]
        for d, (dr, dc) in DIRS.items():
            nr, nc = r + dr, c + dc
            if 0 <= nr < obs["height"] and 0 <= nc < obs["width"] and dist[nr][nc] is not None:
                if here is None or dist[nr][nc] < here:
                    if best is None or dist[nr][nc] < best[0]:
                        best = (dist[nr][nc], d)
        return best[1] if best else None

    def step_pickup(self, obs, r, c, dist):
        here = dist[r][c]
        best = None
        for d, (dr, dc) in DIRS.items():
            nr, nc = r + dr, c + dc
            if 0 <= nr < obs["height"] and 0 <= nc < obs["width"] and dist[nr][nc] is not None:
                if here is None or dist[nr][nc] < here:
                    gain = obs["army"][nr][nc] if obs["owner"][nr][nc] == self.me else -obs["army"][nr][nc]
                    key = (-dist[nr][nc], gain)
                    if best is None or key > best[0]:
                        best = (key, d)
        return best[1] if best else None

    def my_tiles(self, obs, min_army=2):
        me, own, arm = self.me, obs["owner"], obs["army"]
        return [(arm[r][c], r, c) for r in range(obs["height"]) for c in range(obs["width"])
                if own[r][c] == me and arm[r][c] >= min_army]

    def capture_moves(self, obs, allow_city):
        me, own, arm, ter = self.me, obs["owner"], obs["army"], obs["terrain"]
        H, W = obs["height"], obs["width"]
        out = []
        for a, r, c in self.my_tiles(obs):
            for d, (dr, dc) in DIRS.items():
                nr, nc = r + dr, c + dc
                if not (0 <= nr < H and 0 <= nc < W) or own[nr][nc] == me:
                    continue
                t = ter[nr][nc]
                if t == MOUNTAIN or a - 1 <= arm[nr][nc]:
                    continue
                if t == CITY and own[nr][nc] == NEUTRAL and not allow_city:
                    continue
                if t == GENERAL:
                    score = 100000
                elif own[nr][nc] == 1 - me:
                    score = 60 + (20 if t == CITY else 0)
                elif t == CITY:
                    score = 50
                else:
                    score = 40
                out.append((score, -a, r, c, d))
        out.sort(reverse=True)
        return out

    def target_dist(self, obs):
        if obs["enemy_general"]:
            return self.dist_from(obs, [obs["enemy_general"]])
        if self.enemy_seen:
            return self.dist_from(obs, list(self.enemy_seen.keys()))
        fog = [(r, c) for r in range(obs["height"]) for c in range(obs["width"]) if self.known[r][c] is None]
        if not fog:
            return None
        gdist = self.dist_from(obs, [obs["my_general"]], allow_city=True)
        best = None
        for p in fog:
            dd = gdist[p[0]][p[1]]
            if dd is not None and (best is None or dd > best[0]):
                best = (dd, p)
        if best:
            return self.dist_from(obs, [best[1]], allow_city=True)
        return self.dist_from(obs, fog)

    def move(self, obs):
        self.remember(obs)
        me = self.me
        H, W = obs["height"], obs["width"]
        own, arm, ter = obs["owner"], obs["army"], obs["terrain"]
        gr, gc = obs["my_general"]
        eg = obs["enemy_general"]

        if eg is not None:
            er, ec = eg
            for d, (dr, dc) in DIRS.items():
                r, c = er - dr, ec - dc
                if 0 <= r < H and 0 <= c < W and own[r][c] == me and arm[r][c] >= 2 and arm[r][c] - 1 > arm[er][ec]:
                    return (r, c, d)

        caps = self.capture_moves(obs, allow_city=True)
        if caps and caps[0][0] >= 100000:
            return caps[0][2:5]
        tiles = self.my_tiles(obs)
        if not tiles:
            return None
        turn = obs["turn"]

        threat = None
        for (r, c) in self.enemy_seen:
            if obs["visible"][r][c] and abs(r - gr) + abs(c - gc) <= 5 and arm[r][c] >= 8 and arm[r][c] > arm[gr][gc]:
                if threat is None or arm[r][c] > threat[0]:
                    threat = (arm[r][c], r, c)
        if threat:
            ta, tr, tc = threat
            for a, r, c in sorted(tiles, reverse=True):
                for d, (dr, dc) in DIRS.items():
                    if (r + dr, c + dc) == (tr, tc) and a - 1 > ta:
                        return (r, c, d)
            gdist2 = self.dist_from(obs, [(gr, gc)], allow_city=True)
            helpers = [(a, r, c) for a, r, c in tiles if (r, c) != (gr, gc) and gdist2[r][c] is not None and gdist2[r][c] <= 8 and a >= 4]
            if helpers:
                a, r, c = max(helpers)
                d = self.step_toward(obs, r, c, gdist2)
                if d:
                    return (r, c, d)

        big = max(tiles)
        others = [m for m in caps if (m[2], m[3]) != (big[1], big[2])]

        if others and (turn < TURN_MIN or big[0] < BIG_MIN):
            return others[0][2:5]

        if turn >= TURN_MIN and big[0] >= BIG_MIN:
            dist = None
            if eg is not None:
                dist = self.dist_from(obs, [eg])
            else:
                reach = self.dist_from(obs, [(big[1], big[2])], allow_city=True)
                cities = [(reach[r][c], r, c) for (r, c), a in self.city_army.items()
                          if reach[r][c] is not None and a + 2 < big[0] and reach[r][c] <= CITY_REACH]
                if cities:
                    _, cr, cc = min(cities)
                    dist = self.dist_from(obs, [(cr, cc)], allow_city=True)
                else:
                    dist = self.target_dist(obs)
            if dist:
                d = self.step_pickup(obs, big[1], big[2], dist)
                if d:
                    return (big[1], big[2], d)

        if caps:
            return caps[0][2:5]

        front = [(r, c) for r in range(H) for c in range(W) if own[r][c] != me and not self.blocked(obs, r, c)]
        if front:
            dist = self.dist_from(obs, front)
            d = self.step_toward(obs, big[1], big[2], dist)
            if d:
                return (big[1], big[2], d)
        return None
