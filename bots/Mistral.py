# -*- coding: utf-8 -*-
"""Mistral tracks hidden terrain, expands greedily, gathers troops, defends its general and manages the endgame."""
DIRS = {'U': (-1, 0), 'D': (1, 0), 'L': (0, -1), 'R': (0, 1)}
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
NEUTRAL = -1


class Rng:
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


class _Base:
    def __init__(self, player_id, seed=0):
        self.me = player_id
        self.rng = Rng(seed * 31 + player_id + 1)
        self.known = None
        self.enemy_seen = {}
    def remember(self, obs):
        W, H = obs["width"], obs["height"]
        if self.known is None:
            self.known = [[None] * W for _ in range(H)]
        ter, own, vis = obs["terrain"], obs["owner"], obs["visible"]
        for r in range(H):
            for c in range(W):
                if vis[r][c]:
                    self.known[r][c] = ter[r][c]
                    if own[r][c] == 1 - self.me:
                        self.enemy_seen[(r, c)] = obs["step"]
                    else:
                        self.enemy_seen.pop((r, c), None)
                elif self.known[r][c] is None and ter[r][c] == FOG_OBSTACLE:
                    self.known[r][c] = FOG_OBSTACLE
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
            dist[r][c] = 0; q.append((r, c))
        i = 0
        while i < len(q):
            r, c = q[i]; i += 1
            d = dist[r][c] + 1
            for dr, dc in DIRS.values():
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
                    score = 10000
                elif own[nr][nc] == 1 - me:
                    score = 60 + (20 if t == CITY else 0)
                elif t == CITY:
                    score = 50
                else:
                    score = 40
                out.append((score, -a, r, c, d))
        out.sort(reverse=True)
        return out


class Bot(_Base):
    def __init__(self, player_id, seed=0):
        _Base.__init__(self, player_id, seed)
        self.city_army = {}
    def step_pickup(self, obs, r, c, dist):
        here = dist[r][c]; best = None
        for d, (dr, dc) in DIRS.items():
            nr, nc = r + dr, c + dc
            if 0 <= nr < obs["height"] and 0 <= nc < obs["width"] and dist[nr][nc] is not None:
                if here is None or dist[nr][nc] < here:
                    gain = obs["army"][nr][nc] if obs["owner"][nr][nc] == self.me else -obs["army"][nr][nc]
                    key = (-dist[nr][nc], gain)
                    if best is None or key > best[0]:
                        best = (key, d)
        return best[1] if best else None
    def target_dist(self, obs):
        if obs["enemy_general"]:
            return self.dist_from(obs, [obs["enemy_general"]])
        if self.enemy_seen:
            return self.dist_from(obs, list(self.enemy_seen.keys()))
        fog = [(r, c) for r in range(obs["height"]) for c in range(obs["width"]) if self.known[r][c] is None]
        return self.dist_from(obs, fog) if fog else None
    def move(self, obs):
        self.remember(obs)
        me, own, arm, ter, vis = self.me, obs["owner"], obs["army"], obs["terrain"], obs["visible"]
        H, W, turn = obs["height"], obs["width"], obs["turn"]
        gr, gc = obs["my_general"]
        sc = obs["scores"]
        my_land, my_army = sc[me]["land"], sc[me]["army"]
        en_land, en_army = sc[1 - me]["land"], sc[1 - me]["army"]
        for r in range(H):
            for c in range(W):
                if vis[r][c]:
                    if ter[r][c] == CITY and own[r][c] == NEUTRAL:
                        self.city_army[(r, c)] = arm[r][c]
                    else:
                        self.city_army.pop((r, c), None)
        caps = self.capture_moves(obs, allow_city=True)
        if caps and caps[0][0] >= 10000:
            return caps[0][2:5]
        tiles = self.my_tiles(obs)
        if not tiles:
            return None
        # Intercept a nearby enemy that outnumbers our general or send reinforcements
        threat = None
        for (r, c) in self.enemy_seen:
            if vis[r][c] and abs(r - gr) + abs(c - gc) <= 5 and arm[r][c] >= 8 and arm[r][c] > arm[gr][gc]:
                if threat is None or arm[r][c] > threat[0]:
                    threat = (arm[r][c], r, c)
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
                if d:
                    return (r, c, d)
        big = max(tiles)
        # After turn 700, hold the main stack back if we lead on territory
        late = turn > 700
        ahead_late = late and (my_land > en_land or (my_land == en_land and my_army > en_army))
        others = [m for m in caps if (m[2], m[3]) != (big[1], big[2])]
        if others and (turn < 20 or big[0] < 12 or obs["step"] % 2 == 0):
            return others[0][2:5]
        if turn >= 20 and big[0] >= 12 and not ahead_late:
            dist = None
            if obs["enemy_general"]:
                dist = self.dist_from(obs, [obs["enemy_general"]])
            else:
                reach = self.dist_from(obs, [(big[1], big[2])], allow_city=True)
                cities = [(reach[r][c], r, c) for (r, c), a in self.city_army.items()
                          if reach[r][c] is not None and a + 2 < big[0] and reach[r][c] <= 12]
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
