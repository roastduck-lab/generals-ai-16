# -*- coding: utf-8 -*-
"""GLM bot for generals-style arena. Standard library only."""
DIRS = {'U': (-1, 0), 'D': (1, 0), 'L': (0, -1), 'R': (0, 1)}
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
NEUTRAL = -1


class Bot:
    def __init__(self, player_id, seed=0):
        self.me = player_id
        self.known = None
        self.enemy_seen = {}
        self.city_army = {}
        self.eg_army = None
        self.eg_seen_step = 0

    def remember(self, obs):
        W, H = obs["width"], obs["height"]
        if self.known is None:
            self.known = [[None] * W for _ in range(H)]
        ter, own, vis, arm, step = obs["terrain"], obs["owner"], obs["visible"], obs["army"], obs["step"]
        for r in range(H):
            trow, orow, vrow, arow = ter[r], own[r], vis[r], arm[r]
            krow = self.known[r]
            for c in range(W):
                if vrow[c]:
                    krow[c] = trow[c]
                    if orow[c] == 1 - self.me:
                        self.enemy_seen[(r, c)] = step
                        if trow[c] == GENERAL:
                            self.eg_army = arow[c]
                            self.eg_seen_step = step
                        self.city_army.pop((r, c), None)
                    else:
                        self.enemy_seen.pop((r, c), None)
                        if trow[c] == CITY and orow[c] == NEUTRAL:
                            self.city_army[(r, c)] = arow[c]
                        else:
                            self.city_army.pop((r, c), None)
                elif krow[c] is None and trow[c] == FOG_OBSTACLE:
                    krow[c] = FOG_OBSTACLE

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
                    dist[nr][nc] = d
                    q.append((nr, nc))
        return dist

    def step_toward(self, obs, r, c, dist, army=0):
        best = None
        here = dist[r][c]
        for d, (dr, dc) in DIRS.items():
            nr, nc = r + dr, c + dc
            if not (0 <= nr < obs["height"] and 0 <= nc < obs["width"]):
                continue
            nd = dist[nr][nc]
            if nd is None:
                continue
            if here is not None and nd >= here and nd != 0:
                continue
            o = obs["owner"][nr][nc]
            a = obs["army"][nr][nc]
            if o == 1 - self.me and a >= army - 1 and obs["terrain"][nr][nc] != GENERAL:
                continue
            gain = a if o == self.me else -a
            key = (-nd, gain)
            if best is None or key > best[0]:
                best = (key, d)
        return best[1] if best else None

    def my_tiles(self, obs, min_army=2):
        me, own, arm = self.me, obs["owner"], obs["army"]
        return [(arm[r][c], r, c) for r in range(obs["height"]) for c in range(obs["width"])
                if own[r][c] == me and arm[r][c] >= min_army]

    def capture_moves(self, obs):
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
                if t == GENERAL:
                    score = 100000
                elif own[nr][nc] == 1 - me:
                    score = 60 + (25 if t == CITY else 0) + min(arm[nr][nc], 30)
                elif t == CITY:
                    score = 55
                else:
                    score = 50
                out.append((score, -a, r, c, d))
        out.sort(reverse=True)
        return out

    def march(self, obs, big, targets, allow_city=False):
        dist = self.dist_from(obs, targets, allow_city)
        d = self.step_toward(obs, big[1], big[2], dist, big[0])
        if d:
            return (big[1], big[2], d)
        return None

    def target_dist(self, obs):
        if obs["enemy_general"]:
            return self.dist_from(obs, [obs["enemy_general"]])
        if self.enemy_seen:
            return self.dist_from(obs, list(self.enemy_seen.keys()))
        fog = [(r, c) for r in range(obs["height"]) for c in range(obs["width"]) if self.known[r][c] is None]
        return self.dist_from(obs, fog) if fog else None

    def move(self, obs):
        self.remember(obs)
        me, own, arm, ter = self.me, obs["owner"], obs["army"], obs["terrain"]
        H, W, turn, step = obs["height"], obs["width"], obs["turn"], obs["step"]
        gr, gc = obs["my_general"]
        eg = obs["enemy_general"]

        caps = self.capture_moves(obs)
        if caps and caps[0][0] >= 100000:
            return caps[0][2:5]
        tiles = self.my_tiles(obs)
        if not tiles:
            return None
        big = max(tiles)

        # enemy adjacency to my general
        near_gen = any(obs["visible"][r][c] and abs(r - gr) + abs(c - gc) <= 2
                       for (r, c) in self.enemy_seen)

        # --- defense ---
        threat = None
        for (r, c) in list(self.enemy_seen):
            if obs["visible"][r][c] and abs(r - gr) + abs(c - gc) <= 6 and arm[r][c] >= 6:
                if threat is None or arm[r][c] > threat[0]:
                    threat = (arm[r][c], r, c)
        if threat:
            ta, tr, tc = threat
            for a, r, c in sorted(tiles, reverse=True):
                for d, (dr, dc) in DIRS.items():
                    if (r + dr, c + dc) == (tr, tc) and a - 1 > ta:
                        return (r, c, d)
            gdist = self.dist_from(obs, [(gr, gc)], allow_city=True)
            helpers = [(a, r, c) for a, r, c in tiles
                       if (r, c) != (gr, gc) and gdist[r][c] is not None and gdist[r][c] <= 10 and a >= 4]
            if helpers:
                a, r, c = max(helpers)
                d = self.step_toward(obs, r, c, gdist, a)
                if d:
                    return (r, c, d)
            if not (big[1] == gr and big[2] == gc):
                d = self.step_toward(obs, big[1], big[2], gdist, big[0])
                if d:
                    return (big[1], big[2], d)

        others = [m for m in caps if (m[2], m[3]) != (big[1], big[2])]
        endgame = turn > 660

        # never drain the general while an enemy stands next to it
        if near_gen:
            others = [m for m in others if (m[2], m[3]) != (gr, gc)] or others[:0]
            if others:
                return others[0][2:5]

        if eg is not None:
            if self.eg_army is not None:
                est = self.eg_army + (step - self.eg_seen_step) // 2
            else:
                est = turn + 5
            gd = self.dist_from(obs, [eg])
            dist_eg = gd[big[1]][big[2]]
            if dist_eg is not None and big[0] >= est + dist_eg + 4:
                mv = self.march(obs, big, [eg])
                if mv:
                    return mv

        # --- expansion ---
        if others and (turn < 20 or big[0] < 14 or step % 2 == 0 or endgame):
            return others[0][2:5]

        # --- main army: gather / march ---
        if turn >= 12 and big[0] >= 12 and not endgame:
            if eg is not None and big[0] < 60:
                dist = self.dist_from(obs, [(gr, gc)], allow_city=True)
                pools = [(dist[r][c], r, c) for a, r, c in tiles
                         if (r, c) != (big[1], big[2]) and a >= 6 and dist[r][c] is not None and dist[r][c] <= 15]
                if pools:
                    mv = self.march(obs, big, [min(pools)[1:]], allow_city=True)
                    if mv:
                        return mv
            dist = None
            if eg is not None:
                dist = self.dist_from(obs, [eg])
            else:
                reach = self.dist_from(obs, [(big[1], big[2])], allow_city=True)
                cities = [(reach[r][c], r, c) for (r, c), a in self.city_army.items()
                          if reach[r][c] is not None and a + 2 < big[0] and reach[r][c] <= 12]
                if cities:
                    dist = self.dist_from(obs, [min(cities)[1:]], allow_city=True)
                else:
                    dist = self.target_dist(obs)
            if dist:
                d = self.step_toward(obs, big[1], big[2], dist, big[0])
                if d:
                    return (big[1], big[2], d)

        if caps:
            return caps[0][2:5]
        front = [(r, c) for r in range(H) for c in range(W) if own[r][c] != me and not self.blocked(obs, r, c)]
        if front:
            dist = self.dist_from(obs, front)
            d = self.step_toward(obs, big[1], big[2], dist, big[0])
            if d:
                return (big[1], big[2], d)
        return None
