# -*- coding: utf-8 -*-
"""Agnes - heuristic bot for the generals.io-style arena."""
from collections import deque

DIRLET = {(-1, 0): 'U', (1, 0): 'D', (0, -1): 'L', (0, 1): 'R'}
DV = [(-1, 0), (1, 0), (0, -1), (0, 1)]
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
NEUTRAL = -1


class Bot:
    def __init__(self, player_id, seed=0):
        self.me = player_id
        self.opp = 1 - player_id
        self.seed = seed
        self.known = None
        self.H = 0
        self.W = 0
        self.enemy_pos = {}
        self.city_seen = {}

    # ---------- memory ----------
    def remember(self, obs):
        W, H = obs['width'], obs['height']
        self.W, self.H = W, H
        ter, own, vis, arm = obs['terrain'], obs['owner'], obs['visible'], obs['army']
        if self.known is None:
            self.known = [[None] * W for _ in range(H)]
        step = obs['step']
        for r in range(H):
            kr = self.known[r]
            tr = ter[r]; orr = own[r]; vr = vis[r]; ar = arm[r]
            for c in range(W):
                if vr[c]:
                    kr[c] = tr[c]
                    if tr[c] == CITY:
                        if orr[c] == NEUTRAL:
                            self.city_seen[(r, c)] = ar[c]
                        else:
                            self.city_seen.pop((r, c), None)
                    if orr[c] == self.opp:
                        self.enemy_pos[(r, c)] = step
                    else:
                        self.enemy_pos.pop((r, c), None)
                elif kr[c] is None:
                    kr[c] = FOG_OBSTACLE if tr[c] == FOG_OBSTACLE else FOG

    def passable(self, r, c, own):
        k = self.known[r][c]
        if k is None or k == MOUNTAIN or k == FOG_OBSTACLE:
            return False
        if k == CITY and own[r][c] != self.me:
            return False
        return True

    def bfs(self, targets, own):
        H, W = self.H, self.W
        dist = [[None] * W for _ in range(H)]
        q = deque()
        for (r, c) in targets:
            if 0 <= r < H and 0 <= c < W and dist[r][c] is None:
                dist[r][c] = 0
                q.append((r, c))
        i = 0
        while i < len(q):
            r, c = q[i]; i += 1
            d = dist[r][c] + 1
            for dr, dc in DV:
                nr, nc = r + dr, c + dc
                if 0 <= nr < H and 0 <= nc < W and dist[nr][nc] is None and self.passable(nr, nc, own):
                    dist[nr][nc] = d
                    q.append((nr, nc))
        return dist

    def step_toward(self, obs, dist, r, c):
        own, arm, ter = obs['owner'], obs['army'], obs['terrain']
        a = arm[r][c]
        here = dist[r][c]
        best = None
        for dr, dc in DV:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < self.H and 0 <= nc < self.W):
                continue
            dn = dist[nr][nc]
            if dn is None or (here is not None and dn >= here):
                continue
            if own[nr][nc] == self.me:
                gain = arm[nr][nc]
            else:
                t = ter[nr][nc]
                if t == MOUNTAIN or t == FOG_OBSTACLE:
                    continue
                if a - 1 <= arm[nr][nc]:
                    continue
                gain = -arm[nr][nc]
            key = (-dn, gain)
            if best is None or key > best[0]:
                best = (key, dr, dc)
        return DIRLET[best[1], best[2]] if best else None

    # ---------- main ----------
    def move(self, obs):
        self.remember(obs)
        ter, own, arm = obs['terrain'], obs['owner'], obs['army']
        H, W = self.H, self.W
        turn = obs['turn']
        gr, gc = obs['my_general']
        egg = obs['enemy_general']

        my = []
        for r in range(H):
            for c in range(W):
                if own[r][c] == self.me and arm[r][c] >= 2:
                    my.append((arm[r][c], r, c))
        if not my:
            return None
        my.sort(reverse=True)
        big = my[0]

        # 0) instant win
        for a, r, c in my:
            for dr, dc in DV:
                nr, nc = r + dr, c + dc
                if 0 <= nr < H and 0 <= nc < W and own[nr][nc] == self.opp \
                        and ter[nr][nc] == GENERAL and a - 1 > arm[nr][nc]:
                    return (r, c, DIRLET[dr, dc])

        # 1) defend my general
        threat = None
        ga = arm[gr][gc]
        for (r, c) in self.enemy_pos:
            if obs['visible'][r][c] and own[r][c] == self.opp:
                if abs(r - gr) + abs(c - gc) <= 6 and arm[r][c] >= 4 and arm[r][c] > ga:
                    if threat is None or arm[r][c] > threat[0]:
                        threat = (arm[r][c], r, c)
        if threat:
            ta, tr, tc = threat
            for a, r, c in my:
                for dr, dc in DV:
                    if (r + dr, c + dc) == (tr, tc) and a - 1 > ta:
                        return (r, c, DIRLET[dr, dc])
            tdist = self.bfs([(tr, tc)], own)
            for a, r, c in my:
                if (r, c) == (tr, tc):
                    continue
                if tdist[r][c] is not None and tdist[r][c] <= 12:
                    d = self.step_toward(obs, tdist, r, c)
                    if d:
                        return (r, c, d)

        # 2) attack plan: big stack toward enemy general / enemy / frontier
        attack = None
        if egg and big[0] >= 12:
            pdist = self.bfs([egg], own)
            for a, r, c in my[:4]:
                if pdist[r][c] is None or pdist[r][c] == 0:
                    continue
                d = self.step_toward(obs, pdist, r, c)
                if d:
                    attack = (r, c, d)
                    break
        elif big[0] >= 16:
            if self.enemy_pos:
                tgt = list(self.enemy_pos.keys())
            else:
                tgt = [(r, c) for r in range(H) for c in range(W)
                       if own[r][c] != self.me and self.passable(r, c, own)]
            if tgt:
                pdist = self.bfs(tgt, own)
                for a, r, c in my[:4]:
                    if pdist[r][c] is None or pdist[r][c] == 0:
                        continue
                    d = self.step_toward(obs, pdist, r, c)
                    if d:
                        attack = (r, c, d)
                        break

        # 3) capture moves
        caps = []
        for a, r, c in my:
            src_pen = 1200 if (r, c) == (gr, gc) else (1200 if ter[r][c] == CITY else 0)
            for dr, dc in DV:
                nr, nc = r + dr, c + dc
                if not (0 <= nr < H and 0 <= nc < W) or own[nr][nc] == self.me:
                    continue
                t = ter[nr][nc]
                if t == MOUNTAIN or t == FOG_OBSTACLE:
                    continue
                if a - 1 <= arm[nr][nc]:
                    continue
                if own[nr][nc] == self.opp:
                    score = 6500 + (1500 if t == CITY else 0)
                elif t == CITY:
                    score = 6000
                elif t == GENERAL:
                    score = 4000
                elif t == FOG:
                    score = 950
                else:
                    score = 1150
                unk = 0
                for rr in (nr - 1, nr, nr + 1):
                    for cc in (nc - 1, nc, nc + 1):
                        if 0 <= rr < H and 0 <= cc < W:
                            k = self.known[rr][cc]
                            if k is None or k == FOG:
                                unk += 1
                cost = a * (2 if (t == FOG and a >= 12) else 1)
                score += 40 * unk - src_pen - cost
                caps.append((score, a, r, c, dr, dc))
        caps.sort(reverse=True)

        if attack and (obs['step'] % 4 == 3 or not caps):
            return attack
        if caps:
            return (caps[0][2], caps[0][3], DIRLET[caps[0][4], caps[0][5]])
        if attack:
            return attack

        # 4) no captures: consolidate / explore with the biggest piles
        if self.enemy_pos:
            tgt = list(self.enemy_pos.keys())
        elif egg:
            tgt = [egg]
        else:
            tgt = [(r, c) for r in range(H) for c in range(W)
                   if own[r][c] != self.me and self.passable(r, c, own)]
        if tgt:
            edist = self.bfs(tgt, own)
            for a, r, c in my[:8]:
                if edist[r][c] is None or edist[r][c] == 0:
                    continue
                d = self.step_toward(obs, edist, r, c)
                if d:
                    return (r, c, d)
        return None
