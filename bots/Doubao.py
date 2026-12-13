# -*- coding: utf-8 -*-
"""Doubao generals.io-style arena bot.

Standard library only.  It remembers explored terrain, expands with local
forces, keeps a concentrated main stack, captures cities when affordable, and
switches to a direct general attack once the strike is credible.
"""

DIRS = {'U': (-1, 0), 'D': (1, 0), 'L': (0, -1), 'R': (0, 1)}
DIR_LIST = tuple(DIRS.items())
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
NEUTRAL = -1


class Bot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.seed = seed
        self.known = None
        self.city_army = {}
        self.enemy_seen = {}

    def remember(self, obs):
        H, W = obs['height'], obs['width']
        if self.known is None:
            self.known = [[None] * W for _ in range(H)]
        ter, own, vis, arm = obs['terrain'], obs['owner'], obs['visible'], obs['army']
        for r in range(H):
            for c in range(W):
                if vis[r][c]:
                    self.known[r][c] = ter[r][c]
                    if ter[r][c] == CITY and own[r][c] != self.me:
                        self.city_army[(r, c)] = arm[r][c]
                    else:
                        self.city_army.pop((r, c), None)
                    if own[r][c] == 1 - self.me:
                        self.enemy_seen[(r, c)] = obs['step']
                    else:
                        self.enemy_seen.pop((r, c), None)
                elif self.known[r][c] is None and ter[r][c] == FOG_OBSTACLE:
                    self.known[r][c] = FOG_OBSTACLE

    def inside(self, obs, r, c):
        return 0 <= r < obs['height'] and 0 <= c < obs['width']

    def estimated_defense(self, obs, r, c):
        if obs['visible'][r][c]:
            return obs['army'][r][c]
        return self.city_army.get((r, c), 0)

    def army_blocked(self, obs, r, c, strength):
        t = self.known[r][c]
        if t in (MOUNTAIN, FOG_OBSTACLE):
            return True
        if strength is not None and t == CITY and obs['owner'][r][c] != self.me:
            if strength - 1 <= self.estimated_defense(obs, r, c):
                return True
        return False

    def bfs(self, obs, targets, strength=None):
        H, W = obs['height'], obs['width']
        dist = [[None] * W for _ in range(H)]
        q = []
        for r, c in targets:
            if self.inside(obs, r, c) and dist[r][c] is None and not self.army_blocked(obs, r, c, strength):
                dist[r][c] = 0
                q.append((r, c))
        head = 0
        while head < len(q):
            r, c = q[head]
            head += 1
            nd = dist[r][c] + 1
            for _, (dr, dc) in DIR_LIST:
                nr, nc = r + dr, c + dc
                if not self.inside(obs, nr, nc) or dist[nr][nc] is not None:
                    continue
                if self.army_blocked(obs, nr, nc, strength):
                    continue
                dist[nr][nc] = nd
                q.append((nr, nc))
        return dist

    def my_tiles(self, obs, minimum=2):
        own, arm = obs['owner'], obs['army']
        return [(arm[r][c], r, c)
                for r in range(obs['height'])
                for c in range(obs['width'])
                if own[r][c] == self.me and arm[r][c] >= minimum]

    def capture_moves(self, obs):
        own, arm, ter = obs['owner'], obs['army'], obs['terrain']
        out = []
        for a, r, c in self.my_tiles(obs):
            for d, (dr, dc) in DIR_LIST:
                nr, nc = r + dr, c + dc
                if not self.inside(obs, nr, nc) or own[nr][nc] == self.me:
                    continue
                t = ter[nr][nc]
                if t == MOUNTAIN or t == FOG_OBSTACLE or a - 1 <= arm[nr][nc]:
                    continue
                if t == GENERAL:
                    score = 100000
                elif t == CITY and own[nr][nc] == 1 - self.me:
                    score = 300
                elif own[nr][nc] == 1 - self.me:
                    score = 180 + min(60, arm[nr][nc])
                elif t == CITY:
                    score = 120
                else:
                    score = 40
                out.append((score, a - arm[nr][nc], a, r, c, d))
        out.sort(reverse=True)
        return out

    def safe_step(self, obs, r, c, dist, prefer_pickup=True):
        if dist is None or dist[r][c] is None:
            return None
        own, arm, ter = obs['owner'], obs['army'], obs['terrain']
        best = None
        for d, (dr, dc) in DIR_LIST:
            nr, nc = r + dr, c + dc
            if not self.inside(obs, nr, nc) or dist[nr][nc] is None:
                continue
            if dist[r][c] is not None and dist[nr][nc] >= dist[r][c]:
                continue
            if ter[nr][nc] in (MOUNTAIN, FOG_OBSTACLE):
                continue
            moving = arm[r][c] - 1
            if ter[nr][nc] == CITY and own[nr][nc] != self.me:
                if moving <= self.estimated_defense(obs, nr, nc):
                    continue
            if ter[nr][nc] == GENERAL and own[nr][nc] != self.me and moving <= arm[nr][nc]:
                continue
            gain = arm[nr][nc] if (prefer_pickup and own[nr][nc] == self.me) else 0
            key = (dist[nr][nc], gain)
            if best is None or key > best[0]:
                best = (key, d)
        return None if best is None else best[1]

    def defense_move(self, obs, tiles):
        gr, gc = obs['my_general']
        arm, vis = obs['army'], obs['visible']
        threat = None
        for (r, c), last in self.enemy_seen.items():
            if obs['step'] - last > 12:
                continue
            if abs(r - gr) + abs(c - gc) <= 5 and vis[r][c]:
                if arm[r][c] >= 8 and arm[r][c] > arm[gr][gc]:
                    if threat is None or arm[r][c] > threat[0]:
                        threat = (arm[r][c], r, c)
        if threat is None:
            return None
        _, tr, tc = threat
        for a, r, c in sorted(tiles, reverse=True):
            for d, (dr, dc) in DIR_LIST:
                nr, nc = r + dr, c + dc
                if (nr, nc) == (tr, tc) and a - 1 > obs['army'][nr][nc]:
                    return (r, c, d)
        gdist = self.bfs(obs, [(gr, gc)])
        helpers = [(a, r, c) for a, r, c in tiles
                   if (r, c) != (gr, gc) and gdist[r][c] is not None and gdist[r][c] <= 10 and a >= 4]
        if helpers:
            a, r, c = max(helpers)
            d = self.safe_step(obs, r, c, gdist, False)
            if d:
                return (r, c, d)
        return None

    def front_targets(self, obs):
        return [(r, c) for r in range(obs['height']) for c in range(obs['width'])
                if obs['owner'][r][c] != self.me and
                self.known[r][c] not in (MOUNTAIN, FOG_OBSTACLE)]

    def choose_objective(self, obs, big):
        H, W, turn = obs['height'], obs['width'], obs['turn']
        br, bc = big[1], big[2]
        strength = big[0]
        eg = obs['enemy_general']
        my_score, enemy_score = obs['scores'][self.me], obs['scores'][1 - self.me]

        def usable(dist):
            return dist is not None and dist[br][bc] is not None

        if eg is not None:
            credible = (strength >= max(28, turn + 8) or
                        (my_score['army'] >= enemy_score['army'] and strength >= 22))
            if credible or turn >= 450:
                dist = self.bfs(obs, [eg], strength)
                if usable(dist):
                    return dist

        if turn >= 18:
            reach = self.bfs(obs, [(br, bc)], strength)
            choices = []
            for (r, c), garrison in self.city_army.items():
                d = reach[r][c]
                if d is not None and d <= 18 and strength > garrison + 2:
                    choices.append((d, r, c))
            if choices:
                _, r, c = min(choices)
                dist = self.bfs(obs, [(r, c)], strength)
                if usable(dist):
                    return dist

        recent = [p for p, t in self.enemy_seen.items() if obs['step'] - t <= 25]
        if recent:
            dist = self.bfs(obs, recent, strength)
            if usable(dist):
                return dist

        fog = [(r, c) for r in range(H) for c in range(W) if self.known[r][c] is None]
        if fog:
            dist = self.bfs(obs, fog, strength)
            if usable(dist):
                return dist

        return self.bfs(obs, self.front_targets(obs), strength)

    def reinforce_move(self, obs, big):
        br, bc = big[1], big[2]
        H, W = obs['height'], obs['width']
        dist = [[None] * W for _ in range(H)]
        dist[br][bc] = 0
        q = [(br, bc)]
        head = 0
        while head < len(q):
            r, c = q[head]
            head += 1
            for _, (dr, dc) in DIR_LIST:
                nr, nc = r + dr, c + dc
                if (self.inside(obs, nr, nc) and dist[nr][nc] is None and
                        obs['owner'][nr][nc] == self.me):
                    dist[nr][nc] = dist[r][c] + 1
                    q.append((nr, nc))
        candidates = [(a, d, r, c) for a, r, c in self.my_tiles(obs, 3)
                      if (r, c) != (br, bc) for d in [dist[r][c]] if d is not None]
        if not candidates:
            return None
        candidates.sort(reverse=True)
        _, _, r, c = candidates[0]
        d = self.safe_step(obs, r, c, dist, False)
        return None if d is None else (r, c, d)

    def move(self, obs):
        try:
            self.remember(obs)
            caps = self.capture_moves(obs)
            if caps and caps[0][0] >= 100000:
                return (caps[0][3], caps[0][4], caps[0][5])

            tiles = self.my_tiles(obs)
            if not tiles:
                return None
            big = max(tiles)

            defense = self.defense_move(obs, tiles)
            if defense is not None:
                return defense

            non_main_caps = [x for x in caps if (x[3], x[4]) != (big[1], big[2])]
            if non_main_caps and (obs['turn'] < 60 or big[0] < 16 or obs['step'] % 2 == 0):
                x = non_main_caps[0]
                return (x[3], x[4], x[5])

            if big[0] >= 6:
                dist = self.choose_objective(obs, big)
                d = self.safe_step(obs, big[1], big[2], dist, True)
                if d is not None:
                    return (big[1], big[2], d)

            if caps:
                x = caps[0]
                return (x[3], x[4], x[5])

            reinforcement = self.reinforce_move(obs, big)
            if reinforcement is not None:
                return reinforcement
            return None
        except Exception:
            return None
