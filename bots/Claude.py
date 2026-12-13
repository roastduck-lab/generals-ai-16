# -*- coding: utf-8 -*-
"""Claude tournament bot. Uses only the standard library and the data in obs."""

P = {
    'res_frac': 0.12,     # General reserve as a fraction of the enemy mobile force
    'res_min': 4,
    'atk_frac': 0.2,     # Share of our mobile force required for the main stack to advance
    'atk_min': 8,
    'gather_eff': 0.25,   # Minimum troops gained per step when gathering
    'city_dist': 9,
    'city_turn': 40,
    'def_margin': 3,
    'def_range': 12,
    'exp_slack': 0,
    'est_cap': 8,
    'main_every': 2,
    'swarm_min': 3,
    'split_min': 16,
    'hunt_min': 6,
    'hunt_range': 10,
    'open_turn': 50,
    'exp_maxd': 6,
    'exp_window': 16,
}


class Bot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.en = 1 - player_id
        self.ready = False

    # ------------------------------------------------------------ setup
    def _setup(self, obs):
        W, H = obs["width"], obs["height"]
        self.W, self.H = W, H
        N = self.N = W * H
        nb = []
        for i in range(N):
            r, c = divmod(i, W)
            l = []
            if r > 0: l.append(i - W)
            if r < H - 1: l.append(i + W)
            if c > 0: l.append(i - 1)
            if c < W - 1: l.append(i + 1)
            nb.append(l)
        self.nb = nb
        self.tm = [-1] * N          # Last known terrain (-1 unknown, 0 empty, 1 mountain, 2 city, 3 general, 4 hidden obstacle)
        self.seen = [False] * N
        self.eown = [False] * N     # Tiles last seen under enemy control
        self.earmy = [0] * N
        self.cityarmy = {}
        self.prev_mine = [False] * N
        self.main = -1
        self.attack = False
        self.last = -1
        self.contact = False
        self.eg_army = 0
        self.eg_step = 0
        gr, gc = obs["my_general"]
        self.g = gr * W + gc
        self.ready = True

    def _mv(self, i, j, half=False):
        W = self.W
        d = j - i
        ch = 'U' if d == -W else 'D' if d == W else 'L' if d == -1 else 'R'
        self.last = j
        if half:
            return (i // W, i % W, ch, True)
        return (i // W, i % W, ch)

    def _bfs(self, srcs, block, only=None):
        N = self.N
        nb = self.nb
        dist = [-1] * N
        q = []
        for s in srcs:
            if dist[s] < 0:
                dist[s] = 0
                q.append(s)
        k = 0
        if only is None:
            while k < len(q):
                i = q[k]; k += 1
                d = dist[i] + 1
                for j in nb[i]:
                    if dist[j] < 0 and not block[j]:
                        dist[j] = d
                        q.append(j)
        else:
            while k < len(q):
                i = q[k]; k += 1
                d = dist[i] + 1
                for j in nb[i]:
                    if dist[j] < 0 and only[j] and not block[j]:
                        dist[j] = d
                        q.append(j)
        return dist

    # ------------------------------------------------------------ main
    def move(self, obs):
        try:
            return self._move(obs)
        except Exception:
            return None

    def _move(self, obs):
        if not self.ready:
            self._setup(obs)
        me, en = self.me, self.en
        N, nb = self.N, self.nb
        own = [x for row in obs["owner"] for x in row]
        arm = [x for row in obs["army"] for x in row]
        vis = [x for row in obs["visible"] for x in row]
        ter = [x for row in obs["terrain"] for x in row]
        tm, seen, eown, earmy = self.tm, self.seen, self.eown, self.earmy
        cityarmy = self.cityarmy
        step = obs["step"]
        turn = step // 2
        g = self.g
        prev = self.prev_mine
        mine = [False] * N
        for i in range(N):
            if vis[i]:
                t = ter[i]
                tm[i] = t
                seen[i] = True
                o = own[i]
                if o == en:
                    eown[i] = True
                    earmy[i] = arm[i]
                    self.contact = True
                else:
                    eown[i] = False
                    if o == me:
                        mine[i] = True
                if t == 2 and o == -1:
                    cityarmy[i] = arm[i]
                elif i in cityarmy:
                    del cityarmy[i]
            else:
                if tm[i] == -1 and ter[i] == -2:
                    tm[i] = 4
                if prev[i]:
                    eown[i] = True
                    earmy[i] = 2
                    self.contact = True
        self.prev_mine = mine
        eg = -1
        if obs["enemy_general"]:
            eg = obs["enemy_general"][0] * self.W + obs["enemy_general"][1]
            if vis[eg]:
                self.eg_army = arm[eg]
                self.eg_step = step
            eown[eg] = True
        sc = obs["scores"]
        my_army, my_land = sc[me]["army"], sc[me]["land"]
        en_army, en_land = sc[en]["army"], sc[en]["land"]
        garmy = arm[g]

        # Passable tiles
        block = [False] * N
        blockD = [False] * N
        for i in range(N):
            t = tm[i]
            if t == 1 or t == 4:
                block[i] = True
                blockD[i] = True
            elif t == 2 and not mine[i]:
                block[i] = True
                if not eown[i]:
                    blockD[i] = True

        # 1) Capture the enemy general
        if eg >= 0 and vis[eg] and own[eg] == en:
            best = -1
            for j in nb[eg]:
                if mine[j] and arm[j] - 1 > arm[eg] and (best < 0 or arm[j] > arm[best]):
                    best = j
            if best >= 0:
                self.tag='kill'; return self._mv(best, eg)

        # 2) Reinforce our general
        dG = self._bfs([g], blockD)
        threat = None
        for i in range(N):
            if vis[i] and own[i] == en and arm[i] >= 2:
                d = dG[i]
                if 0 < d <= P['def_range']:
                    danger = arm[i] - (d - 1) - (garmy + d // 2)
                    if danger > -(P['def_margin'] + 0.25 * garmy) and (threat is None or danger > threat[0]):
                        threat = (danger, i, d)
        if threat:
            _, t, d = threat
            ae = arm[t]
            best = -1
            for j in nb[t]:
                if mine[j] and j != g and arm[j] - 1 > ae and (best < 0 or arm[j] > arm[best]):
                    best = j
            if best >= 0:
                self.tag='defkill'; return self._mv(best, t)
            best = -1
            for j in nb[t]:
                if mine[j] and j != g and arm[j] >= P['swarm_min'] and (best < 0 or arm[j] > arm[best]):
                    best = j
            if best >= 0:
                self.tag = 'swarm'
                return self._mv(best, t)
            best = None
            for j in range(N):
                if mine[j] and j != g and arm[j] >= 2 and 0 < dG[j]:
                    key = (arm[j] - 3 * max(0, dG[j] - d), -dG[j])
                    if best is None or key > best[0]:
                        best = (key, j)
            if best and best[0][0] >= 3:
                j = best[1]
                bk = None
                for k in nb[j]:
                    if dG[k] >= 0 and dG[k] < dG[j]:
                        if mine[k]:
                            key = (2, arm[k])
                        elif arm[j] - 1 > arm[k] and not block[k]:
                            key = (1, -arm[k])
                        else:
                            continue
                        if bk is None or key > bk[0]:
                            bk = (key, k)
                if bk:
                    self.tag='defgather'; return self._mv(j, bk[1])

        # Reserve troops at the general
        danger_pool = max(0, en_army - en_land)
        if self.contact or turn >= 60:
            reserve = max(P['res_min'], int(P['res_frac'] * danger_pool))
        else:
            reserve = 0

        # Check that the main stack is still available
        main = self.main
        if main < 0 or not mine[main] or arm[main] < 4 or main == g:
            main = -1
            self.attack = False
        self.main = main

        # 2b) Intercept large enemy stacks in our territory
        ht = -1
        for i in range(N):
            if vis[i] and own[i] == en and arm[i] >= P['hunt_min'] and (ht < 0 or arm[i] > arm[ht]):
                ht = i
        if ht >= 0:
            hm = -1
            for i in range(N):
                if mine[i] and i != g and arm[i] - 1 > arm[ht] and (hm < 0 or arm[i] > arm[hm]):
                    hm = i
            if hm >= 0:
                dh = self._bfs([ht], block)
                # Choose the closest stack strong enough to intercept
                bm = -1
                for i in range(N):
                    if mine[i] and i != g and arm[i] - 1 > arm[ht] + 1 and dh[i] > 0:
                        if bm < 0 or dh[i] < dh[bm] or (dh[i] == dh[bm] and arm[i] > arm[bm]):
                            bm = i
                if bm >= 0 and dh[bm] <= P['hunt_range']:
                    mv = self._advance(bm, arm, mine, own, vis, block, eg, turn, step, [ht])
                    if mv:
                        self.tag = 'hunt'
                        return mv

        def do_expand(only1=False, loose=False):
            # 3c) Expand into empty neutral tiles
            neut = [i for i in range(N) if not mine[i] and not block[i] and not eown[i] and own[i] == -1]
            if neut:
                dN = self._bfs(neut, block, mine)
                slack = P['exp_slack']
                cand = None
                for i in range(N):
                    if not mine[i]:
                        continue
                    d = dN[i]
                    if d < 1:
                        continue
                    a = arm[i]
                    half = False
                    if i == g:
                        if reserve:
                            if a // 2 < reserve or a - a // 2 < reserve:
                                continue
                            half = True
                            mvn = a // 2
                        else:
                            mvn = a - 1
                    else:
                        if self.attack and i == main:
                            continue
                        mvn = a - 1
                    if mvn < 1 or (not loose and (mvn < d + slack * (d - 1) or d > P['exp_maxd'])):
                        continue
                    key = (1 if i == self.last else 0, 1 if d == 1 else 0, mvn - d)
                    if cand is None or key > cand[0]:
                        cand = (key, i, d, half, mvn)
                if cand:
                    _, i, d, half, mvn = cand
                    bk = None
                    for k in nb[i]:
                        if d == 1:
                            if mine[k] or block[k] or eown[k] or own[k] != -1:
                                continue
                            if mvn <= arm[k]:
                                continue
                            # Favor tiles far from our general with many unexplored neighbors
                            unk = 0
                            for q in nb[k]:
                                if not mine[q] and not block[q]:
                                    unk += 1
                            key = (dG[k] if dG[k] >= 0 else 0, unk)
                        else:
                            if not mine[k] or dN[k] < 0 or dN[k] >= d:
                                continue
                            key = (arm[k], 0)
                        if bk is None or key > bk[0]:
                            bk = (key, k)
                    if bk:
                        self.tag='expand'; return self._mv(i, bk[1], half)

            return None

        # Focus on expansion in the opening
        if turn < P['open_turn']:
            mv = do_expand()
            if mv:
                return mv
            if step % 50 >= 2 and turn >= 25:
                return do_expand(False, True)
            return None

        # Select the main stack
        if main < 0:
            bsel = -1
            for i in range(N):
                if mine[i] and i != g and arm[i] >= 2 and (bsel < 0 or arm[i] > arm[bsel]):
                    bsel = i
            main = bsel
        else:
            for i in range(N):
                if mine[i] and i != g and arm[i] > arm[main] * 1.5:
                    main = i
        self.main = main
        self.attack = main >= 0 and arm[main] >= P['atk_min']

        # If the general has far more troops, send half out as the new main stack
        big_e = 0
        for i in range(N):
            if eown[i]:
                ea = arm[i] if vis[i] else earmy[i]
                if ea > big_e and self.tm[i] != 3:
                    big_e = ea
        keep = max(P['res_min'], int(P['res_frac'] * danger_pool), big_e // 2)
        split = None
        if garmy >= P['split_min'] and garmy - garmy // 2 >= keep and (main < 0 or garmy // 2 > arm[main]):
            split = True

        def main_act():
            if split:
                mv = self._advance(g, arm, mine, own, vis, block, eg, turn, step, None, True)
                if mv:
                    self.tag = 'split'
                    return mv
            if self.attack:
                return self._advance(main, arm, mine, own, vis, block, eg, turn, step)
            return None

        def cheap():
            best = None
            for i in range(N):
                if not mine[i]:
                    continue
                a = arm[i]
                if a < 2 or i == g or (self.attack and i == main):
                    continue
                for j in nb[i]:
                    if own[j] == en and a - 1 > arm[j]:
                        t = tm[j]
                        val = 100 if t == 3 else 30 if t == 2 else 2
                        key = (val, -arm[j], -a)
                        if best is None or key > best[0]:
                            best = (key, i, j)
            if best:
                self.tag = 'cheap'
                return self._mv(best[1], best[2])
            return None

        rush = False
        if eg >= 0 and self.attack:
            est = arm[eg] if vis[eg] else self.eg_army + min(P['est_cap'], (step - self.eg_step) // 2)
            if arm[main] - 1 > est + 2:
                rush = True
        if rush or step % P['main_every'] == 0:
            mv = main_act()
            if mv:
                return mv
        mv = cheap()
        if mv:
            return mv
        mv = do_expand(True)
        if mv:
            return mv
        mv = main_act()
        if mv:
            return mv
        mv = do_expand()
        if mv:
            return mv
        if main >= 0:
            mv = self._gather(main, arm, mine, block, g, 0)
            if mv:
                return mv
        return do_expand(False, True)

    # ------------------------------------------------------------ gather
    def _gather(self, main, arm, mine, block, g, reserve):
        N, nb = self.N, self.nb
        dM = self._bfs([main], block, mine)
        best = None
        for j in range(N):
            if not mine[j] or j == main:
                continue
            d = dM[j]
            if d < 1:
                continue
            a = arm[j]
            if j == g:
                if not reserve or a - a // 2 < reserve + 2:
                    continue
                mvn = a // 2
            else:
                mvn = a - 1
            if mvn < 1:
                continue
            eff = mvn / float(d)
            if eff < P['gather_eff']:
                continue
            key = (1 if j == self.last else 0, eff)
            if best is None or key > best[0]:
                best = (key, j)
        if not best:
            return None
        j = best[1]
        bk = None
        for k in nb[j]:
            if mine[k] and 0 <= dM[k] < dM[j]:
                if bk is None or arm[k] > arm[bk]:
                    bk = k
        if bk is None:
            return None
        self.tag='gather'; return self._mv(j, bk, j == g)

    # ------------------------------------------------------------ advance
    def _advance(self, main, arm, mine, own, vis, block, eg, turn, step, force=None, half=False):
        N, nb = self.N, self.nb
        tm, eown, earmy = self.tm, self.eown, self.earmy
        a = arm[main]
        if half:
            a = a // 2 + 1
        if a < 2:
            return None
        en = self.en
        tsets = []
        if eg >= 0:
            est = arm[eg] if vis[eg] else self.eg_army + min(P['est_cap'], (step - self.eg_step) // 2)
            if a - 1 > est:
                tsets.append([eg])
        if turn >= P['city_turn']:
            cs = [c for c, ca in self.cityarmy.items() if ca + 1 < a]
            if cs:
                dm = self._bfs([main], block)
                bc = None
                for c in cs:
                    dd = -1
                    for k in nb[c]:
                        if dm[k] >= 0 and (dd < 0 or dm[k] + 1 < dd):
                            dd = dm[k] + 1
                    if 0 < dd <= P['city_dist'] and (bc is None or dd < bc[0]):
                        bc = (dd, c)
                if bc:
                    tsets.append([bc[1]])
        E = []
        for i in range(N):
            if eown[i] and i != eg:
                ea = arm[i] if vis[i] else earmy[i]
                if tm[i] == 2 and ea + 1 >= a:
                    continue
                E.append(i)
        if E:
            tsets.append(E)
        if eg < 0:
            g = self.g
            W = self.W
            gr, gc = divmod(g, W)
            need = int((self.W + self.H) * 0.45)
            U = [i for i in range(N) if not self.seen[i] and tm[i] == -1]
            far = [i for i in U if abs(i // W - gr) + abs(i % W - gc) >= need]
            if far:
                tsets.append(far)
            if U:
                tsets.append(U)
        elif not E:
            tsets.append([eg])
        if force:
            tsets = [force]
        for T in tsets:
            dT = self._bfs(T, block)
            d0 = dT[main]
            if d0 <= 0:
                continue
            bk = None
            for k in nb[main]:
                dk = dT[k]
                if dk < 0 or dk >= d0:
                    continue
                if tm[k] == 1 or tm[k] == 4:
                    continue
                if mine[k]:
                    key = (1, arm[k])
                else:
                    ak = arm[k] if vis[k] else (earmy[k] if eown[k] else 0)
                    if a - 1 <= ak:
                        continue
                    key = (1, 0.5 - ak) if own[k] == en or eown[k] else (0, 0)
                if bk is None or key > bk[0]:
                    bk = (key, k)
            if bk:
                self.main = bk[1]
                self.tag='adv'; return self._mv(main, bk[1], half)
        return None
