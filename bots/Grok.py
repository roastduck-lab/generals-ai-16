# -*- coding: utf-8 -*-
"""Grok: expand with small tiles, sprint a safe stack, garrison against snipes."""

DIRS = (("U", -1, 0), ("D", 1, 0), ("L", 0, -1), ("R", 0, 1))
MOUNTAIN, CITY, GENERAL = 1, 2, 3
FOG_OBSTACLE = -2


class Bot:
    def __init__(self, player_id, seed=0):
        self.me = player_id
        self.known = None
        self.H = self.W = 0
        self.cities = {}
        self.gen_army = 1
        self.gen_turn = 0

    def _boot(self, obs):
        H, W = obs["height"], obs["width"]
        if self.known is None or (H, W) != (self.H, self.W):
            self.H, self.W = H, W
            self.known = [[None] * W for _ in range(H)]

    def _rem(self, obs):
        self._boot(obs)
        ter, own, arm, vis = obs["terrain"], obs["owner"], obs["army"], obs["visible"]
        me = self.me
        eg = obs["enemy_general"]
        for r in range(self.H):
            for c in range(self.W):
                if not vis[r][c]:
                    continue
                self.known[r][c] = ter[r][c]
                if ter[r][c] == CITY and own[r][c] != me:
                    self.cities[(r, c)] = arm[r][c]
                elif ter[r][c] == CITY:
                    self.cities.pop((r, c), None)
        if eg and vis[eg[0]][eg[1]] and own[eg[0]][eg[1]] == 1 - me:
            self.gen_army = arm[eg[0]][eg[1]]
            self.gen_turn = obs["turn"]

    def _ok(self, obs, r, c):
        if r < 0 or c < 0 or r >= self.H or c >= self.W:
            return False
        if obs["visible"][r][c]:
            return obs["terrain"][r][c] != MOUNTAIN
        k = self.known[r][c]
        if k in (MOUNTAIN, FOG_OBSTACLE):
            return False
        if k is None and obs["terrain"][r][c] == FOG_OBSTACLE:
            return False
        return True

    def _ea(self, obs, r, c):
        if obs["owner"][r][c] == self.me:
            return 0
        if obs["visible"][r][c]:
            return obs["army"][r][c]
        eg = obs["enemy_general"]
        if eg and (r, c) == (eg[0], eg[1]):
            return self.gen_army + max(0, (obs["turn"] - self.gen_turn) // 4)
        if self.known[r][c] == CITY:
            return self.cities.get((r, c), 45)
        return 0

    def _bfs(self, obs, targets, power=None):
        dist = [[-1] * self.W for _ in range(self.H)]
        q = []
        tgt = set(targets)
        own = obs["owner"]
        me = self.me
        for r, c in targets:
            if 0 <= r < self.H and 0 <= c < self.W and dist[r][c] < 0:
                dist[r][c] = 0
                q.append((r, c))
        i = 0
        while i < len(q):
            r, c = q[i]
            i += 1
            nd = dist[r][c] + 1
            for _, dr, dc in DIRS:
                nr, nc = r + dr, c + dc
                if nr < 0 or nc < 0 or nr >= self.H or nc >= self.W or dist[nr][nc] >= 0:
                    continue
                if not self._ok(obs, nr, nc):
                    continue
                if power is not None and (nr, nc) not in tgt and own[nr][nc] != me:
                    if self._ea(obs, nr, nc) + 1 >= power:
                        continue
                dist[nr][nc] = nd
                q.append((nr, nc))
        return dist

    def _step(self, obs, r, c, dist, power):
        here = dist[r][c]
        if here is None or here <= 0:
            return None
        own, arm = obs["owner"], obs["army"]
        me = self.me
        best = None
        for d, dr, dc in DIRS:
            nr, nc = r + dr, c + dc
            if nr < 0 or nc < 0 or nr >= self.H or nc >= self.W:
                continue
            nd = dist[nr][nc]
            if nd < 0 or nd >= here:
                continue
            if own[nr][nc] == me:
                gain, ok = arm[nr][nc], True
            else:
                ea = self._ea(obs, nr, nc)
                ok = power - 1 > ea
                gain = -ea
            if not ok:
                continue
            key = (gain >= 0, gain, -nd)
            if best is None or key > best[0]:
                best = (key, d)
        return best[1] if best else None

    def _targets(self, obs, sa, sr, sc):
        eg = obs["enemy_general"]
        if eg:
            return [tuple(eg)]
        own = obs["owner"]
        me = self.me
        if sa >= 22 and self.cities and obs["turn"] >= 22:
            reach = self._bfs(obs, [(sr, sc)], power=sa)
            best = None
            for (r, c), ca in self.cities.items():
                if own[r][c] == me:
                    continue
                rd = reach[r][c]
                if rd >= 0 and ca + 2 < sa and rd <= 12:
                    if best is None or rd < best[0]:
                        best = (rd, (r, c))
            if best:
                return [best[1]]
        enemy = []
        emax = 0
        er = ec = None
        for r in range(self.H):
            for c in range(self.W):
                if own[r][c] == 1 - me:
                    enemy.append((r, c))
                    if obs["visible"][r][c] and obs["army"][r][c] > emax:
                        emax, er, ec = obs["army"][r][c], r, c
        if er is not None and emax >= 8 and sa > emax + 2:
            md = abs(er - obs["my_general"][0]) + abs(ec - obs["my_general"][1])
            if md <= 8:
                return [(er, ec)]
        if enemy:
            return enemy
        gr, gc = obs["my_general"]
        far, near = [], []
        vis = obs["visible"]
        for r in range(self.H):
            for c in range(self.W):
                if own[r][c] == me or not self._ok(obs, r, c):
                    continue
                if self.known[r][c] == CITY or (vis[r][c] and obs["terrain"][r][c] == CITY):
                    continue
                (far if abs(r - gr) + abs(c - gc) >= max(5, (self.H + self.W) // 6) else near).append((r, c))
        return far or near

    def _react(self, obs, sa, sr, sc):
        """If a visible stack can reach a thin general, reinforce or intercept."""
        gr, gc = obs["my_general"]
        own, arm, vis = obs["owner"], obs["army"], obs["visible"]
        me, enemy = self.me, 1 - self.me
        ga = arm[gr][gc]
        threat = None
        for r in range(self.H):
            for c in range(self.W):
                if own[r][c] != enemy or not vis[r][c]:
                    continue
                a = arm[r][c]
                md = abs(r - gr) + abs(c - gc)
                if a >= 8 and md <= 6 and a > ga:
                    if threat is None or (a - md) > threat[0]:
                        threat = (a - md, a, r, c, md)
        if not threat:
            return None
        _s, ta, tr, tc, md = threat
        for d, dr, dc in DIRS:
            rr, cc = tr + dr, tc + dc
            if 0 <= rr < self.H and 0 <= cc < self.W and own[rr][cc] == me and arm[rr][cc] - 1 > ta:
                for dd, ddr, ddc in DIRS:
                    if (ddr, ddc) == (-dr, -dc):
                        return (rr, cc, dd)
        eg = obs["enemy_general"]
        racing = eg and abs(eg[0] - sr) + abs(eg[1] - sc) <= 6 and sa > self.gen_army + 4
        if sa > ta + 1 and not racing and md <= 6:
            dist = self._bfs(obs, [(tr, tc)], power=sa)
            d = self._step(obs, sr, sc, dist, sa)
            if d:
                return (sr, sc, d)
        if md <= 5 and ga < ta:
            dist = self._bfs(obs, [(gr, gc)])
            best = None
            for r in range(self.H):
                for c in range(self.W):
                    if own[r][c] != me or arm[r][c] < 2 or (r, c) == (gr, gc):
                        continue
                    if dist[r][c] <= 0 or dist[r][c] > md + 1:
                        continue
                    d = self._step(obs, r, c, dist, arm[r][c])
                    if d and (best is None or arm[r][c] > best[0]):
                        best = (arm[r][c], r, c, d)
            if best:
                return (best[1], best[2], best[3])
        return None

    def move(self, obs):
        self._rem(obs)
        me = self.me
        enemy = 1 - me
        own, arm, ter, vis = obs["owner"], obs["army"], obs["terrain"], obs["visible"]
        H, W = self.H, self.W
        turn = obs["turn"]
        gr, gc = obs["my_general"]
        eg = obs["enemy_general"]

        sa, sr, sc = -1, gr, gc
        for r in range(H):
            for c in range(W):
                if own[r][c] == me and arm[r][c] > sa:
                    sa, sr, sc = arm[r][c], r, c
        if sa < 2:
            return None

        for r in range(H):
            for c in range(W):
                if own[r][c] != me or arm[r][c] < 2:
                    continue
                for d, dr, dc in DIRS:
                    nr, nc = r + dr, c + dc
                    if 0 <= nr < H and 0 <= nc < W and vis[nr][nc] and own[nr][nc] == enemy and ter[nr][nc] == GENERAL and arm[r][c] - 1 > arm[nr][nc]:
                        return (r, c, d)

        ga = arm[gr][gc]
        for _, dr, dc in DIRS:
            nr, nc = gr + dr, gc + dc
            if not (0 <= nr < H and 0 <= nc < W):
                continue
            if own[nr][nc] == enemy and vis[nr][nc] and arm[nr][nc] >= ga and arm[nr][nc] >= 1:
                ta = arm[nr][nc]
                for d2, dr2, dc2 in DIRS:
                    rr, cc = nr + dr2, nc + dc2
                    if 0 <= rr < H and 0 <= cc < W and own[rr][cc] == me and arm[rr][cc] - 1 > ta:
                        for dd, ddr, ddc in DIRS:
                            if (ddr, ddc) == (-dr2, -dc2):
                                return (rr, cc, dd)
                for d2, dr2, dc2 in DIRS:
                    rr, cc = gr + dr2, gc + dc2
                    if (rr, cc) != (nr, nc) and 0 <= rr < H and 0 <= cc < W and own[rr][cc] == me and arm[rr][cc] >= 2:
                        for dd, ddr, ddc in DIRS:
                            if (rr + ddr, cc + ddc) == (gr, gc):
                                return (rr, cc, dd)

        react = self._react(obs, sa, sr, sc)
        if react:
            return react

        best = None
        for r in range(H):
            for c in range(W):
                if own[r][c] != me or arm[r][c] < 2:
                    continue
                a = arm[r][c]
                spear = (r, c) == (sr, sc) and a >= 8
                for d, dr, dc in DIRS:
                    nr, nc = r + dr, c + dc
                    if not (0 <= nr < H and 0 <= nc < W) or own[nr][nc] == me or not self._ok(obs, nr, nc):
                        continue
                    seen = vis[nr][nc]
                    t = ter[nr][nc] if seen else self.known[nr][nc]
                    if t in (MOUNTAIN, FOG_OBSTACLE):
                        continue
                    ea = self._ea(obs, nr, nc) if seen or t == CITY else 0
                    if eg and (nr, nc) == (eg[0], eg[1]):
                        ea = self._ea(obs, nr, nc)
                    if a - 1 <= ea:
                        continue
                    o = own[nr][nc] if seen else -1
                    if seen and t == GENERAL:
                        score = 10 ** 6
                    elif seen and o == enemy and ea <= 3:
                        score = 600 - ea * 10
                    elif seen and o == enemy and not spear and a > ea + 3:
                        score = 450 - ea * 4
                    elif t == CITY:
                        if spear or a < ea + 6 or turn < 24:
                            continue
                        score = 70
                    elif not seen:
                        if spear and a > 12:
                            continue
                        score = 220
                    else:
                        if spear and a > 12:
                            continue
                        score = 340
                    md = abs(nr - gr) + abs(nc - gc)
                    if turn < 30:
                        score -= md * 0.8
                    key = (score, -a)
                    if best is None or key > best[0]:
                        best = (key, r, c, d)
        if best and best[0][0] >= 200:
            return (best[1], best[2], best[3])

        target = self._targets(obs, sa, sr, sc)
        if not target:
            if best:
                return (best[1], best[2], best[3])
            return None
        dist = self._bfs(obs, target, power=max(sa, 2))
        if dist[sr][sc] < 0:
            dist = self._bfs(obs, target, power=None)

        d = self._step(obs, sr, sc, dist, sa)
        if d and (eg or turn >= 18 or sa >= 8):
            if obs["step"] % 4 == 0 and not (eg and dist[sr][sc] >= 0 and dist[sr][sc] <= 6):
                pull = self._bfs(obs, [(sr, sc)])
                helper = None
                for r in range(H):
                    for c in range(W):
                        if (r, c) == (sr, sc) or own[r][c] != me or arm[r][c] < 5:
                            continue
                        if pull[r][c] <= 0:
                            continue
                        d2 = self._step(obs, r, c, pull, arm[r][c])
                        if d2 and (helper is None or arm[r][c] > helper[0]):
                            helper = (arm[r][c], r, c, d2)
                if helper:
                    return (helper[1], helper[2], helper[3])
            return (sr, sc, d)

        best_g = None
        for r in range(H):
            for c in range(W):
                if own[r][c] != me or arm[r][c] < 2:
                    continue
                if dist[r][c] <= 0:
                    continue
                d2 = self._step(obs, r, c, dist, arm[r][c])
                if not d2:
                    continue
                key = (dist[r][c], arm[r][c])
                if best_g is None or key > best_g[0]:
                    best_g = (key, r, c, d2)
        if best_g:
            return (best_g[1], best_g[2], best_g[3])
        if best:
            return (best[1], best[2], best[3])
        return None
