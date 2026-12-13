# -*- coding: utf-8 -*-
"""Hunyuan / generals-arena bot (final).

Private memory of the board + a cheap multi-objective potential field
(expansion frontier, neutral cities, enemy troops, enemy general).  Every
step every legal move is scored: captures, army merges toward high potential,
and defensive reflux.  Big armies get a large weight on positional gain.
The general keeps a growing reserve (insurance against decapitation); surplus
is spent on cities and offensives, and in the endgame army is thrown at enemy
land when behind.  A trivial fallback keeps the bot alive on unexpected input.
"""
from collections import deque

DIRS = (('U', -1, 0), ('D', 1, 0), ('L', 0, -1), ('R', 0, 1))
DELTA = ((-1, 0), (1, 0), (0, -1), (0, 1))
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBST = -1, -2
INF = 9999


class Bot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.seed = seed
        self.ready = False

    def _setup(self, obs):
        H, W = obs["height"], obs["width"]
        self.H, self.W = H, W
        self.known = [[None] * W for _ in range(H)]
        self.mowner = [[-1] * W for _ in range(H)]
        self.marmy = [[0] * W for _ in range(H)]
        self.stamp = [[-1000] * W for _ in range(H)]
        self.cities = {}
        self.enemy_seen = {}
        self.mygen = tuple(obs["my_general"])
        eg = obs["enemy_general"]
        self.eg = tuple(eg) if eg else None
        self.eg_army = 0
        self.P = None
        self.dg = None
        self.field_step = -100
        self.field_eg = None
        self.field_rush = False
        self.last_src = None
        self.last_dst = None
        self.ready = True

    def _observe(self, obs):
        H, W = self.H, self.W
        step = obs["step"]
        e = 1 - self.me
        ter, own, arm, vis = obs["terrain"], obs["owner"], obs["army"], obs["visible"]
        for r in range(H):
            tr, orow, arow, vrow = ter[r], own[r], arm[r], vis[r]
            kr, mo, ma, st = self.known[r], self.mowner[r], self.marmy[r], self.stamp[r]
            for c in range(W):
                if vrow[c]:
                    kr[c] = tr[c]
                    mo[c] = orow[c]
                    ma[c] = arow[c]
                    st[c] = step
                    pos = (r, c)
                    if tr[c] == CITY:
                        self.cities[pos] = (arow[c], orow[c], step)
                    else:
                        self.cities.pop(pos, None)
                    if orow[c] == e:
                        self.enemy_seen[pos] = (arow[c], step)
                    else:
                        self.enemy_seen.pop(pos, None)
                elif kr[c] is None and tr[c] == FOG_OBST:
                    kr[c] = FOG_OBST
        eg = obs["enemy_general"]
        if eg:
            self.eg = tuple(eg)
            if vis[self.eg[0]][self.eg[1]]:
                self.eg_army = arm[self.eg[0]][self.eg[1]]
        if step % 12 == 0 and self.enemy_seen:
            self.enemy_seen = dict((k, v) for k, v in self.enemy_seen.items()
                                   if step - v[1] <= 30)

    def _bfs(self, sources, blocked):
        H, W = self.H, self.W
        dist = [[INF] * W for _ in range(H)]
        q = deque()
        for r, c in sources:
            if 0 <= r < H and 0 <= c < W and dist[r][c] == INF:
                dist[r][c] = 0
                q.append((r, c))
        while q:
            r, c = q.popleft()
            nd = dist[r][c] + 1
            for dr, dc in DELTA:
                nr, nc = r + dr, c + dc
                if 0 <= nr < H and 0 <= nc < W and dist[nr][nc] == INF \
                        and not blocked[nr][nc]:
                    dist[nr][nc] = nd
                    q.append((nr, nc))
        return dist

    def _fields(self, obs, step, rush):
        H, W, me = self.H, self.W, self.me
        known, mo = self.known, self.mowner
        blocked = [[False] * W for _ in range(H)]
        frontier = []
        fog_cells = []
        for r in range(H):
            for c in range(W):
                k = known[r][c]
                if k == MOUNTAIN or k == FOG_OBST or (k == CITY and mo[r][c] != me):
                    blocked[r][c] = True
                elif mo[r][c] != me:
                    frontier.append((r, c))
                    if k is None:
                        fog_cells.append((r, c))
        df = self._bfs(frontier, blocked)
        dg = self._bfs([self.mygen], blocked)

        own, arm = obs["owner"], obs["army"]
        biggest = 1
        for r in range(H):
            for c in range(W):
                if own[r][c] == me and arm[r][c] > biggest:
                    biggest = arm[r][c]

        city_src = [(r, c) for (r, c), (a, o, s) in self.cities.items()
                    if o != me and a + 3 < biggest]
        dcity = self._bfs(city_src, blocked) if city_src else None

        en_src = [(r, c) for (r, c), (a, s) in self.enemy_seen.items()
                  if step - s < 30]
        denemy = self._bfs(en_src, blocked) if en_src else None

        eg_src = None
        Veg = 0.0
        if self.eg:
            eg_src, Veg = [self.eg], (135.0 if rush else 108.0)
        elif fog_cells:
            best = None
            for r, c in fog_cells:
                d = dg[r][c]
                if d < INF and (best is None or d > best[0]):
                    best = (d, (r, c))
            if best and best[0] > 5:
                eg_src, Veg = [best[1]], 46.0
        degg = self._bfs(eg_src, blocked) if eg_src else None

        Vcity = 46.0 if rush else 74.0
        Venemy = 62.0 if rush else 47.0
        P = [[0.0] * W for _ in range(H)]
        for r in range(H):
            dfr, pr = df[r], P[r]
            dcr = dcity[r] if dcity else None
            der = denemy[r] if denemy else None
            dee = degg[r] if degg else None
            for c in range(W):
                p = 20.0 - 0.90 * min(dfr[c], 14)
                if dcr is not None:
                    q = Vcity - 1.45 * min(dcr[c], 60)
                    if q > p: p = q
                if der is not None:
                    q = Venemy - 1.15 * min(der[c], 60)
                    if q > p: p = q
                if dee is not None:
                    q = Veg - (2.0 if self.eg else 1.0) * min(dee[c], 80)
                    if q > p: p = q
                pr[c] = p
        self.P, self.dg = P, dg
        self.field_step, self.field_eg, self.field_rush = step, self.eg, rush

    def move(self, obs):
        try:
            return self._think(obs)
        except Exception:
            return self._fallback(obs)

    def _fallback(self, obs):
        try:
            H, W = obs["height"], obs["width"]
            me, own, arm, ter = obs["me"], obs["owner"], obs["army"], obs["terrain"]
            best = None
            for r in range(H):
                for c in range(W):
                    if own[r][c] != me or arm[r][c] < 2:
                        continue
                    for d, dr, dc in DIRS:
                        nr, nc = r + dr, c + dc
                        if not (0 <= nr < H and 0 <= nc < W):
                            continue
                        if ter[nr][nc] == MOUNTAIN or own[nr][nc] == me:
                            continue
                        if arm[r][c] - 1 > arm[nr][nc]:
                            s = (10000 if ter[nr][nc] == GENERAL else
                                 60 if own[nr][nc] >= 0 else
                                 50 if ter[nr][nc] == CITY else 40)
                            if best is None or s > best[0]:
                                best = (s, r, c, d)
            return (best[1], best[2], best[3]) if best else None
        except Exception:
            return None

    def _think(self, obs):
        if not self.ready:
            self._setup(obs)
        self._observe(obs)
        H, W = self.H, self.W
        me, e = self.me, 1 - self.me
        step, turn = obs["step"], obs["turn"]
        own, arm, ter = obs["owner"], obs["army"], obs["terrain"]
        turns_left = max(0, (obs["max_steps"] - step) // 2)
        sc = obs["scores"]
        my_land, en_land = sc[me]["land"], sc[e]["land"]
        rush = turns_left < 150 and my_land < en_land

        if (self.P is None or step - self.field_step >= 4 or
                self.field_eg != self.eg or self.field_rush != rush):
            self._fields(obs, step, rush)
        P, dg = self.P, self.dg

        gr, gc = self.mygen
        ga = arm[gr][gc]

        # -------------------------------------------------- threat assessment
        danger = 0
        threat_tile = None
        threat_dist = 99
        for r in range(H):
            orow, arow, drow = own[r], arm[r], dg[r]
            for c in range(W):
                if orow[c] == e and arow[c] >= 3:
                    d = drow[c]
                    if d <= 6:
                        eff = arow[c] - max(0, d - 1)
                        if eff > danger:
                            danger, threat_tile, threat_dist = eff, (r, c), d
        stand = 2 if turn < 100 else (turn - 100) // 3
        if stand > 110:
            stand = 110
        need = stand
        if rush:
            need = 10
        if danger:
            need = max(need, min(70, danger + 3))
        pen_cap = 70.0 if rush else 200.0
        pull = danger > ga + 2 and threat_dist <= 5
        urgency = min(4.0, 0.8 + (danger - ga) / 12.0) if pull else 0.0

        # emergency reinforcement against a nearby raid
        if danger and danger + 2 > ga and threat_dist <= 4:
            best_def = None
            best_val = 0
            for d, dr, dc in DIRS:
                r, c = gr + dr, gc + dc
                if 0 <= r < H and 0 <= c < W and own[r][c] == me and arm[r][c] >= 2:
                    a = arm[r][c]
                    for m, half in ((a - 1, False), (a // 2, True) if a >= 4 else (0, False)):
                        if m < 1:
                            continue
                        if ga + m > danger:
                            v = 100.0 - 0.02 * m
                            if v > best_val:
                                best_val, best_def = v, (r, c, d, half)
            if best_def:
                return (best_def[0], best_def[1], best_def[2], True) if best_def[3] \
                    else (best_def[0], best_def[1], best_def[2])

        land_bonus = 0.0
        if my_land < en_land:
            land_bonus = 16.0 if rush else (8.0 if turns_left < 180 else 0.0)

        best_score = 0.35
        best = None
        egpos = self.eg
        lsrc, ldst = self.last_src, self.last_dst

        for r in range(H):
            orow, arow = own[r], arm[r]
            psrow, dgrow = P[r], dg[r]
            for c in range(W):
                if orow[c] != me:
                    continue
                a = arow[c]
                if a < 2:
                    continue
                src = (r, c)
                psrc = psrow[c]
                isgen = src == (gr, gc)
                for d, dr, dc in DIRS:
                    nr, nc = r + dr, c + dc
                    if not (0 <= nr < H and 0 <= nc < W):
                        continue
                    t = ter[nr][nc]
                    if t == MOUNTAIN:
                        continue
                    o = own[nr][nc]
                    A = arm[nr][nc]
                    dst = (nr, nc)
                    dp = P[nr][nc] - psrc
                    moves = ((a - 1, False),)
                    if a >= 4:
                        moves = ((a - 1, False), (a // 2, True))
                    for m, half in moves:
                        if m < 1:
                            continue
                        mc = m if m < 150 else 150
                        w = 0.5 + 0.155 * mc
                        if o == me:
                            val = w * dp + 0.20 * min(m, A) + (2.0 if (A >= 8 and m >= 8) else 0.0)
                            if pull:
                                closer = dgrow[c] - dg[nr][nc]
                                if closer > 0:
                                    val += urgency * closer * (0.9 + 0.08 * mc)
                                if dst == (gr, gc):
                                    val += 26.0 + 1.2 * min(m, 100)
                            elif dst == (gr, gc) and need > ga:
                                val += 8.0 + 0.6 * min(m, 60)
                            if val <= 0.3:
                                continue
                        elif m > A:
                            if o == e:
                                if t == GENERAL or dst == egpos:
                                    self.last_src, self.last_dst = src, dst
                                    return (r, c, d, True) if half else (r, c, d)
                                val = 24.0 + 0.6 * min(A, 120) + (15.0 if t == CITY else 0.0)
                                if t == CITY and m - A < 22:
                                    val -= (22 - (m - A)) * 1.3
                                if threat_tile == dst:
                                    val += 80.0
                                val += land_bonus
                            else:
                                if t == CITY:
                                    val = 38.0 + min(62.0, 0.15 * turns_left) - 0.22 * min(A, 60)
                                    val += 10.0
                                else:
                                    fogc = 0
                                    for rr in (nr - 1, nr, nr + 1):
                                        if 0 <= rr < H:
                                            kr = self.known[rr]
                                            for cc in (nc - 1, nc, nc + 1):
                                                if 0 <= cc < W and kr[cc] is None:
                                                    fogc += 1
                                    val = 12.0 + 0.8 * fogc + land_bonus - 0.3 * min(A, 20)
                                val = max(val, 2.0)
                            val += 0.28 * w * dp
                        else:
                            if o == e and dg[nr][nc] <= 3 and danger and A <= 2 * a:
                                val = 1.0 * m
                            else:
                                continue
                        if isgen:
                            left = ga - m
                            if left < need:
                                pen = (need - left) * 2.0
                                if pen > pen_cap:
                                    pen = pen_cap
                                val -= pen
                        val -= 0.012 * (a if a < 150 else 150)
                        if src == ldst and dst == lsrc:
                            val -= 15.0
                        if val > best_score:
                            best_score = val
                            best = (r, c, d, True) if half else (r, c, d)
        if best:
            self.last_src = (best[0], best[1])
            for dd, ddr, ddc in DIRS:
                if dd == best[2]:
                    self.last_dst = (best[0] + ddr, best[1] + ddc)
                    break
        return best
