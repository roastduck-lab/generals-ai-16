# -*- coding: utf-8 -*-
"""MiniMax tournament bot for generals.io.

Remember terrain and city garrisons. Score moves and defend the general when
enemies approach. Once the main stack is large enough, head for the enemy
general and collect troops en route. Other stacks expand or join the main stack.
"""

import heapq
import time

DIRS = {'U': (-1, 0), 'D': (1, 0), 'L': (0, -1), 'R': (0, 1)}
DLIST = (('U', -1, 0), ('D', 1, 0), ('L', 0, -1), ('R', 0, 1))
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2

ATT_BASE = 16        # Attack threshold = ATT_BASE + turn // ATT_DIV
ATT_DIV = 8
HUNT_MIN = 12
GATHER_MIN = 4
CITY_REACH = 12
RESERVE = 10         # Keep these troops behind when moving from the general
MARCH_SCORE = 75
GATHER_BASE = 30
GATHER_K = 0.5
GATHER_N = 4
TIME_BUDGET = 0.030


class Bot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.enemy = 1 - player_id
        self.seed = seed
        self.known = None
        self.city_army = {}
        self.enemy_seen = {}
        self.egen = None
        self.t0 = 0.0

    # ---------- Map memory ----------
    def upd(self, obs):
        H, W = obs["height"], obs["width"]
        if self.known is None:
            self.known = [[None] * W for _ in range(H)]
        known = self.known
        ter, own, arm, vis = obs["terrain"], obs["owner"], obs["army"], obs["visible"]
        me, en = self.me, self.enemy
        es = self.enemy_seen
        step = obs["step"]
        for r in range(H):
            kr = known[r]
            vr = vis[r]
            for c in range(W):
                if vr[c]:
                    t = ter[r][c]
                    kr[c] = t
                    o = own[r][c]
                    if o == en:
                        es[(r, c)] = (step, arm[r][c])
                    elif o == me:
                        es.pop((r, c), None)
                    if t == CITY and o != me:
                        self.city_army[(r, c)] = arm[r][c]
        if obs["enemy_general"]:
            self.egen = tuple(obs["enemy_general"])

    # ---------- Distance maps ----------
    def bfs(self, obs, sources):
        H, W = obs["height"], obs["width"]
        known = self.known
        dist = [[None] * W for _ in range(H)]
        q = []
        for (r, c) in sources:
            if dist[r][c] is None:
                dist[r][c] = 0
                q.append((r, c))
        i = 0
        while i < len(q):
            r, c = q[i]
            i += 1
            d = dist[r][c] + 1
            for _, dr, dc in DLIST:
                nr, nc = r + dr, c + dc
                if 0 <= nr < H and 0 <= nc < W and dist[nr][nc] is None:
                    k = known[nr][nc]
                    if k == MOUNTAIN or k == FOG_OBSTACLE:
                        continue
                    dist[nr][nc] = d
                    q.append((nr, nc))
        return dist

    def enter_cost(self, obs, r, c, power):
        k = self.known[r][c]
        if k == MOUNTAIN or k == FOG_OBSTACLE:
            return None
        own, arm, vis, ter = obs["owner"], obs["army"], obs["visible"], obs["terrain"]
        if not vis[r][c]:
            return 1.6
        o = own[r][c]
        if o == self.me:
            a = arm[r][c]
            return 1.0 - min(a, 25) * 0.04 if a < 25 else 0.0
        a = arm[r][c]
        if ter[r][c] == CITY or ter[r][c] == GENERAL:
            if a + 1 >= power:
                return None
            return 1.0 + a * 0.5
        return 1.0 + a

    def dijkstra(self, obs, targets, power):
        H, W = obs["height"], obs["width"]
        dist = [[None] * W for _ in range(H)]
        heap = []
        for (r, c) in targets:
            if dist[r][c] is None:
                dist[r][c] = 0.0
                heap.append((0.0, r, c))
        heapq.heapify(heap)
        while heap:
            d, r, c = heapq.heappop(heap)
            if d > dist[r][c]:
                continue
            ec = self.enter_cost(obs, r, c, power)
            if ec is None:
                continue
            nd = d + ec
            for _, dr, dc in DLIST:
                nr, nc = r + dr, c + dc
                if 0 <= nr < H and 0 <= nc < W:
                    cur = dist[nr][nc]
                    if cur is None or nd < cur:
                        dist[nr][nc] = nd
                        heapq.heappush(heap, (nd, nr, nc))
        return dist

    def step_along(self, obs, r, c, dist, power):
        H, W = obs["height"], obs["width"]
        own, arm, vis, ter = obs["owner"], obs["army"], obs["visible"], obs["terrain"]
        best = None
        here = dist[r][c]
        for d, dr, dc in DLIST:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < H and 0 <= nc < W):
                continue
            dn = dist[nr][nc]
            if dn is None or not vis[nr][nc] or ter[nr][nc] == MOUNTAIN:
                continue
            if own[nr][nc] != self.me and arm[nr][nc] + 1 >= power:
                continue
            if here is not None and dn > here + 1e-9:
                continue
            key = (dn, -arm[nr][nc] if own[nr][nc] == self.me else 0)
            if best is None or key < best[0]:
                best = (key, d)
        return best[1] if best else None

    # ---------- Move selection ----------
    def move(self, obs):
        self.t0 = time.perf_counter()
        try:
            return self.think(obs)
        except Exception:
            return self.simple(obs)

    def simple(self, obs):
        """Take an available tile if the main search fails or runs out of time."""
        try:
            me = self.me
            own, arm, ter = obs["owner"], obs["army"], obs["terrain"]
            H, W = obs["height"], obs["width"]
            best = None
            for r in range(H):
                for c in range(W):
                    a = arm[r][c]
                    if own[r][c] != me or a < 2:
                        continue
                    for d, dr, dc in DLIST:
                        nr, nc = r + dr, c + dc
                        if not (0 <= nr < H and 0 <= nc < W):
                            continue
                        if own[nr][nc] == me or ter[nr][nc] == MOUNTAIN or ter[nr][nc] < 0:
                            continue
                        if a - 1 > arm[nr][nc]:
                            s = 3 if ter[nr][nc] == GENERAL else 2 if ter[nr][nc] == CITY else 1
                            if best is None or s > best[0]:
                                best = (s, r, c, d)
            if best:
                return (best[1], best[2], best[3])
        except Exception:
            pass
        return None

    def think(self, obs):
        self.upd(obs)
        H, W = obs["height"], obs["width"]
        me, en = self.me, self.enemy
        own, arm, ter, vis = obs["owner"], obs["army"], obs["terrain"], obs["visible"]
        turn = obs["turn"]
        gen = tuple(obs["my_general"])
        known = self.known

        mine = []
        enemy_tiles = []
        for r in range(H):
            orow = own[r]
            for c in range(W):
                o = orow[c]
                if o == me:
                    if arm[r][c] >= 2:
                        mine.append((arm[r][c], r, c))
                elif o == en and vis[r][c]:
                    enemy_tiles.append((arm[r][c], r, c))
        if not mine:
            return None
        mine.sort(reverse=True)
        main_a, mr, mc = mine[0]
        egen = self.egen
        attack = main_a >= ATT_BASE + turn // ATT_DIV

        # ---- Distance to our general and nearby threats ----
        dgen = self.bfs(obs, [gen])
        gen_a = arm[gen[0]][gen[1]]
        enemy_close = False
        near_army = 0
        threat = None
        for a, r, c in enemy_tiles:
            dg = dgen[r][c]
            if dg is None or dg > 8:
                continue
            near_army += a
            if dg <= 4:
                enemy_close = True
            if dg <= 5 and a >= 3 and (a >= gen_a - 3 or a * 2 >= gen_a):
                if threat is None or a > threat[0]:
                    threat = (a, r, c)
        gen_guard = enemy_close or (near_army > 0 and gen_a <= 12 + 2 * near_army)

        # ---- 1. Capture the enemy general ----
        if egen is not None and vis[egen[0]][egen[1]] and own[egen[0]][egen[1]] == en:
            best = None
            for a, r, c in mine:
                if abs(r - egen[0]) + abs(c - egen[1]) == 1 and a - 1 > arm[egen[0]][egen[1]]:
                    if best is None or a > best[0]:
                        best = (a, r, c)
            if best:
                _, r, c = best
                for d, dr, dc in DLIST:
                    if (r + dr, c + dc) == egen:
                        return (r, c, d)

        # ---- Known neutral and enemy cities ----
        cities = []
        for (r, c), g in self.city_army.items():
            if own[r][c] == me:
                continue
            if vis[r][c]:
                cities.append((r, c, arm[r][c], own[r][c] == en))
            else:
                cities.append((r, c, g + 4, False))

        # ---- 2. Candidate captures ----
        caps = []
        for a, r, c in mine:
            is_gen = (r, c) == gen
            for d, dr, dc in DLIST:
                nr, nc = r + dr, c + dc
                if not (0 <= nr < H and 0 <= nc < W):
                    continue
                o = own[nr][nc]
                if o == me or not vis[nr][nc]:
                    continue
                t = ter[nr][nc]
                if t == MOUNTAIN:
                    continue
                ta = arm[nr][nc]
                if a - 1 <= ta:
                    continue
                dg = dgen[nr][nc]
                near_gen = dg is not None and dg <= 2
                if t == GENERAL and o == en:
                    s = 1e9
                elif is_gen and enemy_close:
                    # Under threat, move from the general only if we can capture the approaching stack and keep a reserve
                    if o == en and a - 1 - ta >= 6:
                        s = 150
                    else:
                        continue
                elif t == CITY:
                    if is_gen and gen_guard:
                        continue
                    s = 110 if o == en else 90
                elif o == en:
                    if is_gen and gen_guard and a - 1 - ta < 5:
                        continue
                    if not near_gen and a - 1 < 2 * ta + 3:
                        continue
                    s = 62 - ta * 0.6 + (120 if near_gen else 0)
                else:
                    if is_gen and gen_guard:
                        continue
                    s = 40 - ta * 1.5
                    if a <= 3:
                        s += 3
                    elif a <= 6:
                        s += 1
                    elif a > 12:
                        s -= min(a - 12, 30) * 0.3
                caps.append((s, r, c, d))
        caps.sort(reverse=True)
        if caps and caps[0][0] >= 10000:
            return caps[0][1:4]

        # ---- 3. Return to defend the general ----
        if threat is not None:
            ta, tr, tc = threat
            for s, r, c, d in caps:
                if (r + DIRS[d][0], c + DIRS[d][1]) == (tr, tc):
                    return (r, c, d)
            helpers = [(a, r, c) for a, r, c in mine
                       if (r, c) != gen and a >= 3 and dgen[r][c] is not None and dgen[r][c] <= 9]
            if helpers:
                a, r, c = helpers[0]
                dist = self.dijkstra(obs, [gen], a)
                d = self.step_along(obs, r, c, dist, a)
                if d:
                    return (r, c, d)
            if (mr, mc) != gen and main_a >= 8:
                dist = self.dijkstra(obs, [gen], main_a)
                d = self.step_along(obs, mr, mc, dist, main_a)
                if d:
                    return (mr, mc, d)

        # ---- 4. Move directly toward a city we can take ----
        if cities:
            cand = None
            for (cr, cc, g, e) in cities:
                cd = self.bfs(obs, [(cr, cc)])
                for a, r, c in mine[:6]:
                    if a < HUNT_MIN or a - 1 <= g + 1:
                        continue
                    if (r, c) == gen and (gen_guard or a - 1 <= g + 1 + RESERVE):
                        continue
                    dd = cd[r][c]
                    if dd is None or dd > CITY_REACH:
                        continue
                    if attack and dd > 3:
                        continue          # Skip distant cities when the main stack is ready to advance
                    key = (dd - (6 if e else 0), -a)
                    if cand is None or key < cand[0]:
                        cand = (key, r, c, a, cd, g)
            if cand is not None and (not caps or caps[0][0] < 88):
                _, r, c, a, cd, g = cand
                d = self.step_along(obs, r, c, cd, g + 2)
                if d:
                    return (r, c, d)

        if caps and caps[0][0] >= 88:
            return caps[0][1:4]

        # ---- 5. Score attacks, expansion and troop gathering together ----
        cands = []
        if attack:
            cands.append((MARCH_SCORE, 0, mr, mc, main_a))
        for s, r, c, d in caps:
            cands.append((s, 1, r, c, d))
        if len(mine) > 1:
            for a, r, c in mine[1:GATHER_N]:
                if a < GATHER_MIN or ((r, c) == gen and gen_guard):
                    continue
                cands.append((GATHER_BASE + min(a, 40) * GATHER_K, 2, r, c, a))
        cands.sort(key=lambda x: -x[0])
        for s, kind, r, c, x in cands[:3]:
            if kind == 1:
                return (r, c, x)
            if time.perf_counter() - self.t0 > TIME_BUDGET:
                break
            if kind == 0:
                if egen is not None:
                    target = [egen]
                elif self.enemy_seen:
                    target = list(self.enemy_seen.keys())
                else:
                    target = [(rr, cc) for rr in range(H) for cc in range(W) if known[rr][cc] is None]
                    if not target:
                        target = [gen]
                dist = self.dijkstra(obs, target, x)
                d = self.step_along(obs, r, c, dist, x)
                if d:
                    return (r, c, d)
            else:
                dist = self.dijkstra(obs, [(mr, mc)], x)
                d = self.step_along(obs, r, c, dist, x)
                if d:
                    return (r, c, d)
        if caps:
            return caps[0][1:4]

        # ---- 6. Fallback. Move the largest stack toward the nearest tile we do not own ----
        if time.perf_counter() - self.t0 > TIME_BUDGET:
            return None
        front = [(r, c) for r in range(H) for c in range(W)
                 if known[r][c] is None or (vis[r][c] and own[r][c] != me and ter[r][c] != MOUNTAIN)]
        if front:
            dist = self.bfs(obs, front)
            for a, r, c in mine:
                d = self.step_along(obs, r, c, dist, a)
                if d:
                    return (r, c, d)
        return None
