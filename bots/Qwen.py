# -*- coding: utf-8 -*-
"""Qwen generals.io bot: fog memory + BFS, relentless free expansion, opportunistic cities,
timed general strike, precise defense. Aggression-first doctrine."""
DIRS = {'U': (-1, 0), 'D': (1, 0), 'L': (0, -1), 'R': (0, 1)}
DL = list(DIRS.items())
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2


class Bot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.en = 1 - player_id
        self.known = None
        self.last_enemy = {}
        self.city_army = {}
        self.eg_army = 0
        self.eg_turn = -1

    def remember(self, obs):
        H, W = obs['height'], obs['width']
        if self.known is None:
            self.known = [[None] * W for _ in range(H)]
        ter, own, arm, vis = obs['terrain'], obs['owner'], obs['army'], obs['visible']
        step = obs['step']
        for r in range(H):
            for c in range(W):
                if vis[r][c]:
                    self.known[r][c] = ter[r][c]
                    if own[r][c] == self.en:
                        self.last_enemy[(r, c)] = (step, arm[r][c])
                        if ter[r][c] == GENERAL:
                            self.eg_army = arm[r][c]
                            self.eg_turn = obs['turn']
                        if ter[r][c] == CITY:
                            self.city_army[(r, c)] = arm[r][c]
                        else:
                            self.city_army.pop((r, c), None)
                    else:
                        self.last_enemy.pop((r, c), None)
                        if ter[r][c] == CITY and own[r][c] != self.me:
                            self.city_army[(r, c)] = arm[r][c]
                        else:
                            self.city_army.pop((r, c), None)
                elif self.known[r][c] is None and ter[r][c] == FOG_OBSTACLE:
                    self.known[r][c] = FOG_OBSTACLE

    def passable(self, r, c, own, allow=()):
        k = self.known[r][c]
        if k == MOUNTAIN or k == FOG_OBSTACLE:
            return False
        if k == CITY and own[r][c] != self.me and (r, c) not in allow:
            return False
        return True

    def dist_from(self, obs, targets, allow=()):
        H, W = obs['height'], obs['width']
        own = obs['owner']
        dist = [[-1] * W for _ in range(H)]
        q = []
        for (r, c) in targets:
            if 0 <= r < H and 0 <= c < W:
                dist[r][c] = 0
                q.append((r, c))
        i = 0
        while i < len(q):
            r, c = q[i]; i += 1
            d = dist[r][c] + 1
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = r + dr, c + dc
                if 0 <= nr < H and 0 <= nc < W and dist[nr][nc] < 0 and self.passable(nr, nc, own, allow):
                    dist[nr][nc] = d
                    q.append((nr, nc))
        return dist

    def step_toward(self, obs, r, c, dist, pickup=True, safe=True):
        own, arm, ter = obs['owner'], obs['army'], obs['terrain']
        H, W = obs['height'], obs['width']
        here = dist[r][c]
        a = arm[r][c]
        best = None
        for d, (dr, dc) in DL:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < H and 0 <= nc < W):
                continue
            nd = dist[nr][nc]
            if nd < 0 or (here >= 0 and nd >= here):
                continue
            if safe and own[nr][nc] != self.me and arm[nr][nc] >= a - 1 and (
                    own[nr][nc] == self.en or ter[nr][nc] == CITY or ter[nr][nc] == GENERAL):
                continue
            gain = arm[nr][nc] if (pickup and own[nr][nc] == self.me) else 0
            key = (-nd, gain)
            if best is None or key > best[0]:
                best = (key, d)
        if best:
            return best[1]
        for d, (dr, dc) in DL:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < H and 0 <= nc < W):
                continue
            nd = dist[nr][nc]
            if nd < 0 or (here >= 0 and nd > here):
                continue
            if safe and own[nr][nc] != self.me and arm[nr][nc] >= a - 1 and (
                    own[nr][nc] == self.en or ter[nr][nc] == CITY or ter[nr][nc] == GENERAL):
                continue
            if own[nr][nc] == self.me:
                key = (-nd, arm[nr][nc])
                if best is None or key > best[0]:
                    best = (key, d)
        return best[1] if best else None

    def eg_estimate(self, obs):
        eg = obs['enemy_general']
        if eg is None:
            return None
        er, ec = eg
        if obs['visible'][er][ec]:
            return obs['army'][er][ec]
        total = obs['scores'][self.en]['army']
        if self.eg_turn >= 0:
            return min(self.eg_army + (obs['turn'] - self.eg_turn), total)
        return total

    def move(self, obs):
        self.remember(obs)
        H, W = obs['height'], obs['width']
        me, en = self.me, self.en
        own, arm, ter, vis = obs['owner'], obs['army'], obs['terrain'], obs['visible']
        turn, step = obs['turn'], obs['step']
        gr, gc = obs['my_general']
        eg = obs['enemy_general']
        my_score = obs['scores'][me]
        en_score = obs['scores'][en]

        tiles = [(arm[r][c], r, c) for r in range(H) for c in range(W)
                 if own[r][c] == me and arm[r][c] >= 2]
        if not tiles:
            return None
        tiles.sort(reverse=True)
        big_a, br, bc = tiles[0]
        g_a = arm[gr][gc]

        # 1) immediate win
        if eg and vis[eg[0]][eg[1]] and own[eg[0]][eg[1]] == en:
            er, ec = eg
            for a, r, c in tiles:
                for d, (dr, dc) in DL:
                    if (r + dr, c + dc) == (er, ec) and a - 1 > arm[er][ec]:
                        return (r, c, d)

        # 2) defense: precise threat = can capture general now, or strong stack adjacent
        threats = []
        for r in range(max(0, gr - 3), min(H, gr + 4)):
            for c in range(max(0, gc - 3), min(W, gc + 4)):
                if own[r][c] == en and vis[r][c]:
                    aa = arm[r][c]
                    dd = abs(r - gr) + abs(c - gc)
                    if dd <= 3 and (aa - 1 > g_a or (dd <= 2 and aa >= 3 and aa >= g_a)):
                        threats.append((aa, dd, r, c))
        if threats:
            threats.sort(reverse=True)
            ta, td, tr, tc = threats[0]
            kill = None
            for a, r, c in tiles:
                for d, (dr, dc) in DL:
                    if (r + dr, c + dc) == (tr, tc) and a - 1 > ta:
                        isgen = (r == gr and c == gc)
                        key = (0 if isgen else 1, a)
                        if kill is None or key > kill[0]:
                            kill = (key, r, c, d, isgen)
            if kill:
                if not kill[4]:
                    return (kill[1], kill[2], kill[3])
                other = any(vis[r][c] and own[r][c] == en and (r, c) != (tr, tc)
                            and abs(r - gr) + abs(c - gc) <= 5
                            for r in range(H) for c in range(W))
                if not other:
                    return (kill[1], kill[2], kill[3])
            if td == 1 and ta - 1 > g_a:
                best = None
                for a, r, c in tiles:
                    if (r, c) == (gr, gc):
                        continue
                    for d, (dr, dc) in DL:
                        if (r + dr, c + dc) == (gr, gc):
                            if best is None or a > best[0]:
                                best = (a, r, c, d)
                if best:
                    return (best[1], best[2], best[3])
            if td <= 2 and ta > g_a:
                gd = self.dist_from(obs, [(gr, gc)], allow={(gr, gc)})
                helpers = [(a, r, c) for a, r, c in tiles
                           if (r, c) != (gr, gc) and 0 <= gd[r][c] <= 8 and a >= 4]
                if helpers:
                    a, r, c = max(helpers)
                    d = self.step_toward(obs, r, c, gd)
                    if d:
                        return (r, c, d)

        # 3) strategic target
        endgame = step >= 1440
        behind = my_score['land'] < en_score['land'] or (
            my_score['land'] == en_score['land'] and my_score['army'] < en_score['army'])
        attack = False
        adist = None
        if eg:
            est = self.eg_estimate(obs)
            adist = self.dist_from(obs, [eg])
            d = adist[br][bc]
            if d >= 0:
                need = est + 4 + d // 2
                if big_a > need or big_a > en_score['army'] + 2:
                    attack = True
                if endgame and behind and big_a > est * 0.6 + 4:
                    attack = True
        city_target = None
        if not attack:
            allow = set()
            for (cr, cc), g in self.city_army.items():
                if own[cr][cc] != me and big_a > g + 3:
                    allow.add((cr, cc))
            if allow:
                reach = self.dist_from(obs, [(br, bc)], allow=allow)
                best = None
                for (cr, cc) in allow:
                    d = reach[cr][cc]
                    if 0 <= d <= 18:
                        g = self.city_army[(cr, cc)]
                        val = d + g * 0.15 - (6 if own[cr][cc] == en else 0)
                        if best is None or val < best[0]:
                            best = (val, cr, cc)
                if best:
                    city_target = (best[1], best[2])

        # 4) capture moves
        caps = []
        for a, r, c in tiles:
            is_gen = (r == gr and c == gc)
            is_big = (r == br and c == bc)
            for d, (dr, dc) in DL:
                nr, nc = r + dr, c + dc
                if not (0 <= nr < H and 0 <= nc < W):
                    continue
                t = ter[nr][nc]
                if t == MOUNTAIN:
                    continue
                o = own[nr][nc]
                if o == me:
                    continue
                ta = arm[nr][nc]
                if a - 1 <= ta:
                    continue
                if t == GENERAL:
                    continue
                if t == CITY:
                    if o == en:
                        score = 95 - ta * 0.5
                    elif a - 1 > ta + 2:
                        score = 75 - ta * 0.3
                    else:
                        continue
                elif o == en:
                    score = 34 - ta * 0.8
                    if ta > a * 0.5:
                        score -= 12
                else:
                    open_n = 0
                    unk = 0
                    for dr2, dc2 in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        rr, cc2 = nr + dr2, nc + dc2
                        if 0 <= rr < H and 0 <= cc2 < W:
                            k = self.known[rr][cc2]
                            if k is None:
                                unk += 1
                                open_n += 1
                            elif k != MOUNTAIN and k != FOG_OBSTACLE and own[rr][cc2] != me:
                                open_n += 1
                    score = 22 + open_n * 2 + unk * 1.5
                    if is_big and a > 20 and turn >= 15:
                        score -= 10
                if is_gen and turn > 15 and t != CITY:
                    score -= 18
                caps.append((score, a, r, c, d))
        caps.sort(key=lambda x: (-x[0], x[1]))

        # 5) act
        if attack and adist is not None:
            decisive = big_a > self.eg_estimate(obs) + 10
            if not decisive and step % 2 == 0 and caps:
                alt = [m for m in caps if (m[2], m[3]) != (br, bc) and m[0] >= 20]
                if alt:
                    return alt[0][2:5]
            d = self.step_toward(obs, br, bc, adist)
            if d:
                return (br, bc, d)
        if city_target:
            if step % 2 == 0 and caps:
                alt = [m for m in caps if (m[2], m[3]) != (br, bc) and m[0] >= 20]
                if alt:
                    return alt[0][2:5]
            cdist = self.dist_from(obs, [city_target], allow={city_target})
            d = self.step_toward(obs, br, bc, cdist)
            if d:
                return (br, bc, d)
        if caps:
            return caps[0][2:5]

        # 6) march biggest stack to frontier / enemy / unknown
        mover = (big_a, br, bc)
        if turn > 30 and (br, bc) == (gr, gc):
            others = [t for t in tiles if (t[1], t[2]) != (gr, gc)]
            if others and others[0][0] >= big_a * 0.4:
                mover = others[0]
        ma, mr, mc = mover
        targets = []
        for r in range(H):
            for c in range(W):
                k = self.known[r][c]
                if k is None:
                    targets.append((r, c))
                elif k != MOUNTAIN and k != FOG_OBSTACLE and own[r][c] != me and k != CITY:
                    targets.append((r, c))
        if not targets and self.last_enemy:
            targets = list(self.last_enemy.keys())
        if targets:
            fd = self.dist_from(obs, targets)
            d = self.step_toward(obs, mr, mc, fd)
            if d:
                return (mr, mc, d)
        gd = self.dist_from(obs, [(gr, gc)], allow={(gr, gc)})
        d = self.step_toward(obs, mr, mc, gd)
        if d and (mr, mc) != (gr, gc):
            return (mr, mc, d)
        return None