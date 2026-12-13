# -*- coding: utf-8 -*-
"""DeepSeek tournament bot for generals.io."""
from collections import deque
import random

DIRS = {'U': (-1, 0), 'D': (1, 0), 'L': (0, -1), 'R': (0, 1)}
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
NEUTRAL = -1


class Bot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.rng = random.Random(seed * 131 + player_id * 17 + 7)
        self.known = None
        self.explored = None
        self.enemy_seen = {}
        self.city_army = {}
        self.enemy_general_army = 1

    def remember(self, obs):
        H, W = obs['height'], obs['width']
        if self.known is None:
            self.known = [[None] * W for _ in range(H)]
            self.explored = [[False] * W for _ in range(H)]
        ter, own, vis, arm = obs['terrain'], obs['owner'], obs['visible'], obs['army']
        me = self.me
        for r in range(H):
            for c in range(W):
                if vis[r][c]:
                    self.known[r][c] = ter[r][c]
                    self.explored[r][c] = True
                    if own[r][c] == 1 - me:
                        self.enemy_seen[(r, c)] = (obs['step'], arm[r][c])
                    else:
                        self.enemy_seen.pop((r, c), None)
                elif self.known[r][c] is None:
                    self.known[r][c] = FOG_OBSTACLE if ter[r][c] == FOG_OBSTACLE else EMPTY
        eg = obs.get('enemy_general')
        if eg is not None:
            r, c = eg
            self.known[r][c] = GENERAL
            if vis[r][c]:
                self.enemy_general_army = arm[r][c]

    def is_blocked(self, obs, r, c, allow_city=False):
        k = self.known[r][c]
        if k == MOUNTAIN or k == FOG_OBSTACLE:
            return True
        if k == CITY:
            if obs['owner'][r][c] == self.me:
                return False
            return not allow_city
        return False

    def bfs(self, obs, targets, allow_city=False):
        H, W = obs['height'], obs['width']
        dist = [[None] * W for _ in range(H)]
        q = []
        for r, c in targets:
            if 0 <= r < H and 0 <= c < W:
                dist[r][c] = 0
                q.append((r, c))
        head = 0
        while head < len(q):
            r, c = q[head]
            head += 1
            nd = dist[r][c] + 1
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = r + dr, c + dc
                if 0 <= nr < H and 0 <= nc < W and dist[nr][nc] is None:
                    if not self.is_blocked(obs, nr, nc, allow_city):
                        dist[nr][nc] = nd
                        q.append((nr, nc))
        return dist

    def step_toward(self, obs, r, c, dist):
        here = dist[r][c]
        if here is None:
            return None
        best_dir = None
        best_d = None
        for d, (dr, dc) in DIRS.items():
            nr, nc = r + dr, c + dc
            if 0 <= nr < obs['height'] and 0 <= nc < obs['width']:
                nd = dist[nr][nc]
                if nd is not None and nd < here:
                    if best_d is None or nd < best_d:
                        best_d = nd
                        best_dir = d
        return best_dir

    def step_pickup(self, obs, r, c, dist):
        here = dist[r][c]
        if here is None:
            return None
        best = None
        for d, (dr, dc) in DIRS.items():
            nr, nc = r + dr, c + dc
            if 0 <= nr < obs['height'] and 0 <= nc < obs['width']:
                nd = dist[nr][nc]
                if nd is not None and nd < here:
                    gain = obs['army'][nr][nc] if obs['owner'][nr][nc] == self.me else -obs['army'][nr][nc]
                    key = (nd, -gain)
                    if best is None or key < best[0]:
                        best = (key, d)
        return best[1] if best else None

    def my_tiles(self, obs, min_army=2, exclude_general=False):
        me, own, arm = self.me, obs['owner'], obs['army']
        H, W = obs['height'], obs['width']
        gr, gc = obs['my_general']
        out = []
        for r in range(H):
            for c in range(W):
                if own[r][c] == me and arm[r][c] >= min_army:
                    if exclude_general and (r, c) == (gr, gc):
                        continue
                    out.append((arm[r][c], r, c))
        return out

    def capture_moves(self, obs, tiles=None, allow_city=True):
        me, own, arm, ter = self.me, obs['owner'], obs['army'], obs['terrain']
        H, W = obs['height'], obs['width']
        if tiles is None:
            tiles = self.my_tiles(obs)
        out = []
        for a, r, c in tiles:
            for d, (dr, dc) in DIRS.items():
                nr, nc = r + dr, c + dc
                if not (0 <= nr < H and 0 <= nc < W):
                    continue
                if own[nr][nc] == me:
                    continue
                if ter[nr][nc] == MOUNTAIN:
                    continue
                if a - 1 <= arm[nr][nc]:
                    continue
                t = ter[nr][nc]
                if t == GENERAL:
                    score = 1000000
                elif own[nr][nc] == 1 - me:
                    score = 80 + (30 if t == CITY else 0)
                elif t == CITY:
                    if not allow_city:
                        continue
                    margin = (a - 1) - arm[nr][nc]
                    score = 60 + min(80, margin)
                else:
                    fg = 0
                    for dr2, dc2 in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        rr, cc = nr + dr2, nc + dc2
                        if 0 <= rr < H and 0 <= cc < W:
                            if own[rr][cc] != me and ter[rr][cc] != MOUNTAIN:
                                fg += 1
                    score = 40 + fg * 0.5
                out.append((score, -a, self.rng.random() * 0.0001, r, c, d))
        out.sort(reverse=True)
        return out

    def find_threat(self, obs):
        gr, gc = obs['my_general']
        gen_army = obs['army'][gr][gc]
        me = self.me
        own, arm = obs['owner'], obs['army']
        threats = []
        for (r, c), (st, old_army) in self.enemy_seen.items():
            if not obs['visible'][r][c] or own[r][c] != 1 - me:
                continue
            a = arm[r][c]
            d = abs(r - gr) + abs(c - gc)
            if d <= 1 and a >= gen_army + 2:
                score = 1000 - d * 10 + a
            elif d <= 3 and a >= gen_army + d + 2:
                score = 500 - d * 10 + a
            elif d <= 5 and a >= gen_army + d + 3:
                score = 200 - d * 10 + a
            else:
                continue
            threats.append((score, a, r, c))
        threats.sort(reverse=True)
        return threats[0] if threats else None

    def defend(self, obs, tiles):
        gr, gc = obs['my_general']
        threat = self.find_threat(obs)
        if threat is None:
            return None
        _, ta, tr, tc = threat
        for a, r, c in sorted(tiles, reverse=True):
            if (r, c) == (gr, gc):
                continue
            for d, (dr, dc) in DIRS.items():
                if (r + dr, c + dc) == (tr, tc):
                    if a - 1 > ta:
                        return (r, c, d)
        gdist = self.bfs(obs, [(gr, gc)], allow_city=True)
        helpers = []
        for a, r, c in tiles:
            if (r, c) == (gr, gc):
                continue
            if gdist[r][c] is not None and gdist[r][c] <= 8 and a >= 2:
                helpers.append((a, r, c))
        if helpers:
            helpers.sort(key=lambda x: (gdist[x[1]][x[2]], -x[0]))
            a, r, c = helpers[0]
            d = self.step_toward(obs, r, c, gdist)
            if d:
                return (r, c, d)
        return None

    def target_dist(self, obs):
        eg = obs.get('enemy_general')
        if eg is not None:
            return self.bfs(obs, [eg])
        if self.enemy_seen:
            pts = [(r, c) for (r, c), v in self.enemy_seen.items()]
            return self.bfs(obs, pts)
        fog = []
        H, W = obs['height'], obs['width']
        for r in range(H):
            for c in range(W):
                if not self.explored[r][c] and self.known[r][c] != FOG_OBSTACLE and self.known[r][c] != MOUNTAIN:
                    fog.append((r, c))
        if fog:
            return self.bfs(obs, fog)
        return None

    def move(self, obs):
        self.remember(obs)
        H, W = obs['height'], obs['width']
        me = self.me
        own, arm, ter = obs['owner'], obs['army'], obs['terrain']
        turn = obs['turn']
        gr, gc = obs['my_general']

        for r in range(H):
            for c in range(W):
                if obs['visible'][r][c]:
                    if ter[r][c] == CITY and own[r][c] == NEUTRAL:
                        self.city_army[(r, c)] = arm[r][c]
                    else:
                        self.city_army.pop((r, c), None)

        tiles = self.my_tiles(obs)
        if not tiles:
            return None
        big = max(tiles)

        caps = self.capture_moves(obs, tiles, allow_city=True)
        if caps and caps[0][0] >= 1000000:
            return (caps[0][3], caps[0][4], caps[0][5])

        mv = self.defend(obs, tiles)
        if mv is not None:
            return mv

        others = [m for m in caps if (m[3], m[4]) != (big[1], big[2])]
        if others and (turn < 25 or big[0] < 12 or obs['step'] % 2 == 0):
            return (others[0][3], others[0][4], others[0][5])

        if turn >= 25 and big[0] >= 12:
            eg = obs.get('enemy_general')
            if eg is not None:
                gdist = self.bfs(obs, [eg])
                dd = gdist[big[1]][big[2]]
                if dd is not None and big[0] > self.enemy_general_army + dd + 2:
                    d = self.step_pickup(obs, big[1], big[2], gdist)
                    if d:
                        return (big[1], big[2], d)
                reach = self.bfs(obs, [(big[1], big[2])], allow_city=True)
                cities = []
                for (r, c), a in self.city_army.items():
                    if reach[r][c] is not None and a + 2 < big[0] and reach[r][c] <= 12:
                        cities.append((reach[r][c], r, c))
                if cities:
                    _, cr, cc = min(cities)
                    cdist = self.bfs(obs, [(cr, cc)], allow_city=True)
                    d = self.step_pickup(obs, big[1], big[2], cdist)
                    if d:
                        return (big[1], big[2], d)
            else:
                reach = self.bfs(obs, [(big[1], big[2])], allow_city=True)
                cities = []
                for (r, c), a in self.city_army.items():
                    if reach[r][c] is not None and a + 2 < big[0] and reach[r][c] <= 12:
                        cities.append((reach[r][c], r, c))
                if cities:
                    _, cr, cc = min(cities)
                    cdist = self.bfs(obs, [(cr, cc)], allow_city=True)
                    d = self.step_pickup(obs, big[1], big[2], cdist)
                    if d:
                        return (big[1], big[2], d)
                dist = self.target_dist(obs)
                if dist:
                    d = self.step_pickup(obs, big[1], big[2], dist)
                    if d:
                        return (big[1], big[2], d)

        if caps:
            return (caps[0][3], caps[0][4], caps[0][5])

        front = [(r, c) for r in range(H) for c in range(W)
                 if own[r][c] != me and not self.is_blocked(obs, r, c)]
        if front:
            dist = self.bfs(obs, front)
            d = self.step_toward(obs, big[1], big[2], dist)
            if d:
                return (big[1], big[2], d)
        return None
