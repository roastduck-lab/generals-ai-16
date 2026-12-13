# -*- coding: utf-8 -*-
"""MiMo bot for generals.io."""

DIRS = {'U': (-1, 0), 'D': (1, 0), 'L': (0, -1), 'R': (0, 1)}
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
NEUTRAL = -1


class Bot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.enemy = 1 - player_id
        self.seed = seed
        self.known = None
        self.city_army = {}
        self.enemy_seen = {}

    def remember(self, obs):
        W, H = obs["width"], obs["height"]
        if self.known is None:
            self.known = [[None] * W for _ in range(H)]
        ter, own, vis = obs["terrain"], obs["owner"], obs["visible"]
        for r in range(H):
            row_k = self.known[r]
            for c in range(W):
                if vis[r][c]:
                    row_k[c] = ter[r][c]
                    if own[r][c] == self.enemy:
                        self.enemy_seen[(r, c)] = obs["step"]
                    else:
                        self.enemy_seen.pop((r, c), None)
                elif row_k[c] is None and ter[r][c] == FOG_OBSTACLE:
                    row_k[c] = FOG_OBSTACLE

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
                dist[r][c] = 0
                q.append((r, c))
        i = 0
        while i < len(q):
            r, c = q[i]; i += 1
            d = dist[r][c] + 1
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = r + dr, c + dc
                if 0 <= nr < H and 0 <= nc < W and dist[nr][nc] is None and not self.blocked(obs, nr, nc, allow_city):
                    dist[nr][nc] = d; q.append((nr, nc))
        return dist

    def step_toward(self, obs, r, c, dist, prefer_pickup=False):
        best = None
        here = dist[r][c]
        for d, (dr, dc) in DIRS.items():
            nr, nc = r + dr, c + dc
            if 0 <= nr < obs["height"] and 0 <= nc < obs["width"] and dist[nr][nc] is not None:
                if here is None or dist[nr][nc] < here:
                    if prefer_pickup:
                        gain = obs["army"][nr][nc] if obs["owner"][nr][nc] == self.me else -obs["army"][nr][nc]
                        key = (-dist[nr][nc], gain)
                    else:
                        key = (-dist[nr][nc],)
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
                    score = 10000
                elif own[nr][nc] == self.enemy:
                    score = 300
                elif t == CITY:
                    score = 150
                else:
                    score = 100
                out.append((score, -a, r, c, d))
        out.sort(reverse=True)
        return out

    def move(self, obs):
        self.remember(obs)
        me, own, arm, ter = self.me, obs["owner"], obs["army"], obs["terrain"]
        H, W, turn = obs["height"], obs["width"], obs["turn"]
        gr, gc = obs["my_general"]

        for r in range(H):
            for c in range(W):
                if obs["visible"][r][c]:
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

        # Return to defend our general
        threat = None
        gen_army = arm[gr][gc]
        for (r, c) in self.enemy_seen:
            if abs(r - gr) + abs(c - gc) <= 6 and arm[r][c] >= 5 and arm[r][c] + 1 >= gen_army:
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
        big_a, big_r, big_c = big

        others = [m for m in caps if (m[2], m[3]) != (big_r, big_c)]
        if others and (turn < 25 or big_a < 14 or obs["step"] % 2 == 0):
            return others[0][2:5]

        if turn >= 15 and big_a >= 12:
            dist = None
            if obs["enemy_general"]:
                dist = self.dist_from(obs, [obs["enemy_general"]], allow_city=True)
            else:
                reach = self.dist_from(obs, [(big_r, big_c)], allow_city=True)
                cities = [(reach[r][c], r, c) for (r, c), a in self.city_army.items()
                          if reach[r][c] is not None and a + 2 < big_a and reach[r][c] <= 12]
                if cities:
                    _, cr, cc = min(cities)
                    dist = self.dist_from(obs, [(cr, cc)], allow_city=True)
                else:
                    if self.enemy_seen:
                        dist = self.dist_from(obs, list(self.enemy_seen.keys()), allow_city=True)
                    else:
                        fog = [(r, c) for r in range(H) for c in range(W) if self.known[r][c] is None]
                        if fog:
                            dist = self.dist_from(obs, fog, allow_city=True)
            if dist:
                d = self.step_toward(obs, big_r, big_c, dist, prefer_pickup=True)
                if d:
                    return (big_r, big_c, d)

        if caps:
            return caps[0][2:5]

        front = [(r, c) for r in range(H) for c in range(W)
                 if own[r][c] != me and not self.blocked(obs, r, c)]
        if front:
            dist = self.dist_from(obs, front)
            d = self.step_toward(obs, big_r, big_c, dist)
            if d:
                return (big_r, big_c, d)
        return None