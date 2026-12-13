# -*- coding: utf-8 -*-
"""
Gemini Generals.io 1v1 Bot (v10)
Championship synthesis:
  - Optimal 25-turn opening (24-25 land)
  - Enemy-core-focused multi-source sweep BFS (finds enemy_gen fast, zero neutral-corner waste)
  - Sideways-pickup spearhead (scoops adjacent friendly stacks & cities while marching!)
  - Always-on general shield + time-constrained closest-big-first emergency defense
  - Exact Dijkstra lethal kill search + realistic fog estimation + base-race calculator
  - Fast high-efficiency city snowball (<=4 big stacks, capped at 3 before enemy_gen found)
  - Priority-aware tactical combat, pre-tick land grabs & endgame land rush
Only uses Python standard library. No I/O, no threads, no subprocesses.
"""

from collections import deque
import heapq

DIRS = (('U', -1, 0), ('D', 1, 0), ('L', 0, -1), ('R', 0, 1))
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
UNKNOWN = -3
NEUTRAL = -1


class Bot:
    def __init__(self, player_id, seed=0):
        self.me = player_id
        self.enemy = 1 - player_id
        self.seed = seed

        self.inited = False
        self.H = 0
        self.W = 0
        self.N = 0
        self.adj = None
        self.coords = None
        self.my_gen = -1
        self.enemy_gen = -1

        # Persistent world model
        self.known_terrain = None
        self.ever_seen = None
        self.mem_owner = None
        self.mem_army = None
        self.last_seen = None
        self.enemy_seen_step = {}
        self.known_cities = set()
        self.enemy_spotted_my_gen = False

        # Economic tracking
        self.prev_enemy_army = 1
        self.enemy_city_est = 0
        self.last_move_was_combat = False

        # Opening & mission state
        self.opening_aborted = False
        self.opening_start_step = 24
        self.mission = None  # None or ("city", target)
        self.last_pos = -1
        self.spear_pos = -1
        self.recent_moves = deque(maxlen=6)

    def _init_map(self, obs):
        self.H = obs["height"]
        self.W = obs["width"]
        self.N = self.H * self.W
        H, W, N = self.H, self.W, self.N

        self.coords = [(i // W, i % W) for i in range(N)]
        adj = [[] for _ in range(N)]
        for r in range(H):
            row_off = r * W
            for c in range(W):
                i = row_off + c
                lst = adj[i]
                if r > 0:
                    lst.append((i - W, 'U'))
                if r + 1 < H:
                    lst.append((i + W, 'D'))
                if c > 0:
                    lst.append((i - 1, 'L'))
                if c + 1 < W:
                    lst.append((i + 1, 'R'))
        self.adj = adj

        gr, gc = obs["my_general"]
        self.my_gen = gr * W + gc
        self.known_terrain = [UNKNOWN] * N
        self.ever_seen = [False] * N
        self.mem_owner = [NEUTRAL] * N
        self.mem_army = [0] * N
        self.last_seen = [-1] * N
        self.known_terrain[self.my_gen] = GENERAL

        ter = obs["terrain"]
        open_nb = 0
        for ni, _ in adj[self.my_gen]:
            nr, nc = self.coords[ni]
            if ter[nr][nc] == EMPTY:
                open_nb += 1
        if open_nb <= 1:
            self.opening_start_step = 20
        elif open_nb == 2:
            self.opening_start_step = 22
        else:
            self.opening_start_step = 24

        self.inited = True

    def _update_memory(self, obs):
        H, W = self.H, self.W
        step = obs["step"]
        ter_grid = obs["terrain"]
        own_grid = obs["owner"]
        arm_grid = obs["army"]
        vis_grid = obs["visible"]

        kt = self.known_terrain
        es = self.ever_seen
        mo = self.mem_owner
        ma = self.mem_army
        ls = self.last_seen
        enemy = self.enemy
        gr, gc = self.coords[self.my_gen]

        is_turn_tick = (step > 0 and step % 2 == 0)
        is_bonus_tick = (step > 0 and step % 50 == 0)
        sc = obs["scores"]
        e_army = sc[enemy]["army"]
        fog_cap = max(18, min(55, e_army // 3))

        idx = 0
        for r in range(H):
            trow = ter_grid[r]
            orow = own_grid[r]
            arow = arm_grid[r]
            vrow = vis_grid[r]
            for c in range(W):
                if vrow[c]:
                    t = trow[c]
                    o = orow[c]
                    a = arow[c]
                    kt[idx] = t
                    es[idx] = True
                    mo[idx] = o
                    ma[idx] = a
                    ls[idx] = step
                    if t == CITY:
                        self.known_cities.add(idx)
                    if o == enemy:
                        self.enemy_seen_step[idx] = step
                        if abs(r - gr) <= 1 and abs(c - gc) <= 1:
                            self.enemy_spotted_my_gen = True
                    elif idx in self.enemy_seen_step:
                        del self.enemy_seen_step[idx]
                else:
                    if kt[idx] == UNKNOWN and trow[c] == FOG_OBSTACLE:
                        kt[idx] = FOG_OBSTACLE
                    if mo[idx] == enemy:
                        if step > 0 and step % 6 == 0 and (kt[idx] == CITY or kt[idx] == GENERAL):
                            if ma[idx] < fog_cap:
                                ma[idx] += 1
                        if is_bonus_tick:
                            ma[idx] += 1
                idx += 1

        eg = obs["enemy_general"]
        if eg is not None:
            egi = eg[0] * W + eg[1]
            if self.enemy_gen == -1:
                self.enemy_gen = egi
                kt[egi] = GENERAL
                mo[egi] = enemy
                if ma[egi] == 0:
                    ma[egi] = max(10, min(30, e_army // 4))

        if is_turn_tick and not is_bonus_tick and not self.last_move_was_combat:
            diff = e_army - self.prev_enemy_army
            if 1 <= diff <= 12:
                self.enemy_city_est = diff - 1
        self.prev_enemy_army = e_army

    def _bfs(self, sources, owner_flat, allow_neutral_city=False, max_dist=999, owned_only=False):
        N = self.N
        dist = [-1] * N
        q = deque()
        for s in sources:
            if dist[s] == -1:
                dist[s] = 0
                q.append(s)
        adj = self.adj
        kt = self.known_terrain
        me = self.me
        while q:
            u = q.popleft()
            du = dist[u]
            if du >= max_dist:
                continue
            nd = du + 1
            for v, _ in adj[u]:
                if dist[v] != -1:
                    continue
                if owned_only:
                    if owner_flat[v] != me:
                        continue
                else:
                    t = kt[v]
                    if t == MOUNTAIN or t == FOG_OBSTACLE:
                        continue
                    if t == CITY and owner_flat[v] == NEUTRAL and not allow_neutral_city:
                        continue
                dist[v] = nd
                q.append(v)
        return dist

    def _dijkstra_attack(self, target, owner_flat, army_flat, allow_neutral_city=False):
        N = self.N
        INF = 10**9
        cost = [INF] * N
        steps = [INF] * N
        nxt = [-1] * N
        me = self.me
        kt = self.known_terrain
        adj = self.adj

        cost[target] = 0
        steps[target] = 0
        pq = [(0, 0, target)]
        while pq:
            c, st, u = heapq.heappop(pq)
            if c > cost[u]:
                continue
            if u == target:
                enter_u = 0
            elif owner_flat[u] == me:
                enter_u = 2
            else:
                enter_u = 3 + army_flat[u] * 2
            nc = c + enter_u
            nst = st + 1
            for v, _ in adj[u]:
                t = kt[v]
                if t == MOUNTAIN or t == FOG_OBSTACLE:
                    continue
                if t == CITY and owner_flat[v] == NEUTRAL and not allow_neutral_city and v != target:
                    continue
                if nc < cost[v] or (nc == cost[v] and nst < steps[v]):
                    cost[v] = nc
                    steps[v] = nst
                    nxt[v] = u
                    heapq.heappush(pq, (nc, nst, v))
        return cost, steps, nxt

    def _dir_to(self, u, v):
        for ni, d in self.adj[u]:
            if ni == v:
                return d
        return None

    def _make_move(self, u, v, half=False):
        d = self._dir_to(u, v)
        if d is None:
            return None
        self.recent_moves.append((u, v))
        r, c = self.coords[u]
        if half:
            return (r, c, d, True)
        return (r, c, d)

    def _hunt_targets(self, owner_flat, dist_me):
        """
        Enemy-core-focused multi-source sweep:
        Once enemy territory is known, strictly focus on unseen tiles immediately behind
        deep enemy territory (within distance <= 7) so our spearhead drives straight to
        enemy_gen instead of wandering into empty neutral corners!
        """
        if self.enemy_gen != -1:
            return [self.enemy_gen]
        H, W, N = self.H, self.W, self.N
        gr, gc = self.coords[self.my_gen]
        min_manh = int((H + W) * 0.42)
        kt = self.known_terrain
        es = self.ever_seen

        dist_e_deep = None
        if self.enemy_seen_step:
            e_scored = []
            for ei in self.enemy_seen_step:
                d_m = dist_me[ei] if dist_me[ei] != -1 else 0
                bonus = 12 if kt[ei] == CITY else 0
                bonus += min(8, self.mem_army[ei] // 4)
                e_scored.append((d_m + bonus, ei))
            e_scored.sort(reverse=True)
            top_e = [ei for _, ei in e_scored[:max(4, len(e_scored) // 3)]]
            dist_e_deep = self._bfs(top_e, owner_flat, allow_neutral_city=True)

        enemy_core_unseen = []
        far_unseen = []
        any_unseen = []
        for i in range(N):
            if es[i]:
                continue
            t = kt[i]
            if t == MOUNTAIN or t == CITY or t == FOG_OBSTACLE:
                continue
            d_me = dist_me[i]
            if d_me == -1:
                continue
            r, c = self.coords[i]
            manh = abs(r - gr) + abs(c - gc)
            sc = d_me * 1.2
            if dist_e_deep is not None and dist_e_deep[i] != -1:
                de = dist_e_deep[i]
                sc += max(-10, 80 - de * 8)
                if de <= 7 and manh >= min_manh - 3:
                    enemy_core_unseen.append((sc, i))
            if manh >= min_manh:
                far_unseen.append((sc, i))
            else:
                any_unseen.append((sc, i))

        pool = enemy_core_unseen if enemy_core_unseen else (far_unseen if far_unseen else any_unseen)
        if pool:
            pool.sort(reverse=True)
            k = max(8, min(28, len(pool) // 2 + 1))
            return [i for _, i in pool[:k]]

        if self.enemy_seen_step:
            return [max(self.enemy_seen_step.keys(), key=lambda ei: dist_me[ei])]
        return [self.N - 1 - self.my_gen]

    def _opening_move(self, obs, owner_flat, army_flat, my_tiles):
        step = obs["step"]
        kt = self.known_terrain
        adj = self.adj
        my_gen = self.my_gen
        gr, gc = self.coords[my_gen]
        cr, cc = self.H * 0.5, self.W * 0.5

        if step < self.opening_start_step:
            return None

        gen_nbs = {ni for ni, _ in adj[my_gen]}

        best_mv = None
        best_key = None
        for a, u in my_tiles:
            if u == my_gen:
                continue
            for v, d in adj[u]:
                if owner_flat[v] != NEUTRAL or kt[v] != EMPTY:
                    continue
                free_deg = 0
                for w, _ in adj[v]:
                    if w != u and owner_flat[w] == NEUTRAL and kt[w] == EMPTY:
                        free_deg += 1
                vr, vc = self.coords[v]
                dist_center = abs(vr - cr) + abs(vc - cc)
                dist_gen = abs(vr - gr) + abs(vc - gc)
                is_gen_nb = 1 if v in gen_nbs else 0
                cont = 1 if u == self.last_pos else 0
                dead_pen = -50 if (free_deg == 0 and a > 2) else (10 if (free_deg == 0 and a == 2) else 0)
                key = (cont, -is_gen_nb, dead_pen, a, -dist_center + dist_gen * 0.5, free_deg)
                if best_key is None or key > best_key:
                    best_key = key
                    best_mv = (u, v, d)

        if best_mv is not None:
            u, v, d = best_mv
            self.last_pos = v
            r, c = self.coords[u]
            return (r, c, d)

        if army_flat[my_gen] >= 2:
            best_g = None
            best_gk = None
            for v, d in adj[my_gen]:
                if owner_flat[v] != NEUTRAL or kt[v] != EMPTY:
                    continue
                free_deg = 0
                for w, _ in adj[v]:
                    if w != my_gen and owner_flat[w] == NEUTRAL and kt[w] == EMPTY:
                        free_deg += 1
                vr, vc = self.coords[v]
                dist_center = abs(vr - cr) + abs(vc - cc)
                key = (1 if free_deg > 0 else 0, free_deg, -dist_center)
                if best_gk is None or key > best_gk:
                    best_gk = key
                    best_g = (my_gen, v, d)
            if best_g is not None:
                u, v, d = best_g
                self.last_pos = v
                r, c = self.coords[u]
                return (r, c, d)

        targets = [i for i in range(self.N) if owner_flat[i] == NEUTRAL and kt[i] == EMPTY]
        if targets and my_tiles:
            dist = self._bfs(targets, owner_flat, allow_neutral_city=False)
            best_t = None
            for a, u in my_tiles:
                if dist[u] != -1:
                    k = (a, -dist[u])
                    if best_t is None or k > best_t[0]:
                        best_t = (k, u)
            if best_t:
                u = best_t[1]
                for v, d in adj[u]:
                    if dist[v] != -1 and dist[v] < dist[u]:
                        self.last_pos = v
                        r, c = self.coords[u]
                        return (r, c, d)
        return None

    def _emergency_defend_gather(self, need_def, max_td, owner_flat, army_flat, my_tiles, dist_to_gen):
        me = self.me
        my_gen = self.my_gen
        adj = self.adj

        d1_tiles = [(a - 1, u) for a, u in my_tiles if u != my_gen and dist_to_gen[u] == 1]
        if d1_tiles:
            d1_tiles.sort(reverse=True)
            if max_td <= 2 or d1_tiles[0][0] >= need_def:
                return self._make_move(d1_tiles[0][1], my_gen)

        dist_own = self._bfs([my_gen], owner_flat, owned_only=True, max_dist=max_td)
        cands = []
        for a, u in my_tiles:
            if u == my_gen:
                continue
            d = dist_own[u]
            if d == -1 or d > max_td:
                continue
            cands.append((a - 1, d, u))

        if not cands:
            return None

        if max_td <= 3:
            cands.sort(key=lambda x: (x[1], -x[0]))
            _, du, u = cands[0]
            best_v = -1
            best_va = -1
            for v, _ in adj[u]:
                if owner_flat[v] == me and dist_own[v] != -1 and dist_own[v] < du:
                    if v == my_gen or army_flat[v] > best_va:
                        best_va = army_flat[v]
                        best_v = v
            if best_v != -1:
                return self._make_move(u, best_v)

        cands.sort(key=lambda x: (-(x[0] / (x[1] + 0.5)), x[1]))
        selected = []
        total = 0
        for avail, d, u in cands:
            selected.append((d, avail, u))
            total += avail
            if total >= need_def + 4:
                break

        if not selected:
            return None

        selected.sort(key=lambda x: (-x[0], -x[1]))
        du, _, u = selected[0]
        best_v = -1
        best_vk = None
        for v, _ in adj[u]:
            if owner_flat[v] == me and dist_own[v] != -1 and dist_own[v] < du:
                vk = (1 if v == my_gen else 0, army_flat[v])
                if best_vk is None or vk > best_vk:
                    best_vk = vk
                    best_v = v
        if best_v != -1:
            return self._make_move(u, best_v)
        return None

    def _gather_move(self, target, need_army, owner_flat, army_flat, my_tiles,
                     max_dist=14, keep_gen_reserve=0, allow_neutral_city=False,
                     min_tile_army=3, max_tiles=8):
        me = self.me
        adj = self.adj
        dist = self._bfs([target], owner_flat, allow_neutral_city=allow_neutral_city, max_dist=max_dist)

        if target != self.my_gen:
            cost_map, steps_map, nxt_map = self._dijkstra_attack(
                target, owner_flat, army_flat, allow_neutral_city=allow_neutral_city
            )
            best_direct = None
            for a, u in my_tiles:
                if u == target or steps_map[u] > max_dist or nxt_map[u] == -1:
                    continue
                avail = a - 1 - (keep_gen_reserve if u == self.my_gen else 0)
                if avail <= 0:
                    continue
                cur = u
                net = avail
                ok = True
                while cur != target and nxt_map[cur] != -1:
                    nx = nxt_map[cur]
                    if nx == target:
                        break
                    if owner_flat[nx] == me:
                        net += army_flat[nx] - 1
                    else:
                        net -= army_flat[nx] + 1
                        if net <= 0:
                            ok = False
                            break
                    cur = nx
                if ok and net >= need_army:
                    key = (-steps_map[u], net)
                    if best_direct is None or key > best_direct[0]:
                        best_direct = (key, u, nxt_map[u])
            if best_direct is not None:
                _, u, v = best_direct
                half = (u == self.my_gen and keep_gen_reserve > 0 and army_flat[u] // 2 >= keep_gen_reserve and (owner_flat[v] == me or army_flat[u] // 2 > army_flat[v]))
                self.spear_pos = v
                return self._make_move(u, v, half=half)

        cands = []
        for a, u in my_tiles:
            if u == target or a < min_tile_army:
                continue
            d = dist[u]
            if d == -1 or d > max_dist:
                continue
            avail = a - 1 - (keep_gen_reserve if u == self.my_gen else 0)
            if avail <= 0:
                continue
            eff = avail / (d + 1.5)
            cands.append((eff, avail, d, u))

        if not cands:
            return None

        cands.sort(reverse=True)
        selected = []
        total = 0
        for eff, avail, d, u in cands[:max_tiles]:
            selected.append((d, avail, u))
            total += avail
            if total >= need_army and len(selected) >= 2:
                break

        if not selected or total < need_army * 0.85:
            return None

        selected.sort(key=lambda x: (-x[0], x[1]))
        for d_u, avail_u, u in selected:
            best_v = -1
            best_vk = None
            for v, _ in adj[u]:
                if dist[v] == -1 or dist[v] >= d_u:
                    continue
                if owner_flat[v] == me:
                    vk = (3, army_flat[v], -dist[v])
                elif v == target:
                    if avail_u > army_flat[v]:
                        vk = (4, -army_flat[v], 0)
                    else:
                        continue
                else:
                    if avail_u <= army_flat[v]:
                        continue
                    vk = (1, -army_flat[v], -dist[v])
                if best_vk is None or vk > best_vk:
                    best_vk = vk
                    best_v = v
            if best_v != -1:
                half = (u == self.my_gen and keep_gen_reserve > 0 and army_flat[u] // 2 >= keep_gen_reserve and (owner_flat[best_v] == me or army_flat[u] // 2 > army_flat[best_v]))
                if half:
                    self.spear_pos = best_v
                return self._make_move(u, best_v, half=half)
        return None

    def _step_pickup(self, u, dist, owner_flat, army_flat, avoid_big_enemy=True, allow_side_scoop=True):
        """
        Step u toward target along dist, WITH sideways friendly-stack scooping:
        if an adjacent friendly stack v (not my_gen) has big army (>= max(10, au*0.3))
        and dist[v] <= dist[u] + 1, scoop it into our spearhead (or merge it into u)!
        """
        me = self.me
        enemy = self.enemy
        du = dist[u]
        au = army_flat[u]

        # Sideways scoop: merge a big adjacent friendly non-general stack into u in 1 step!
        if allow_side_scoop and du != -1 and du >= 2:
            best_scoop = None
            for v, _ in self.adj[u]:
                if v != self.my_gen and owner_flat[v] == me and army_flat[v] >= max(10, au // 3):
                    if dist[v] != -1 and dist[v] >= du and (v, u) not in self.recent_moves:
                        if best_scoop is None or army_flat[v] > best_scoop[0]:
                            best_scoop = (army_flat[v], v)
            if best_scoop is not None:
                # Pull v into u so u stays at the front with combined army!
                return ("scoop", best_scoop[1], u)

        best_v = -1
        best_k = None
        for v, _ in self.adj[u]:
            dv = dist[v]
            if dv == -1 or (du != -1 and dv >= du):
                continue
            if owner_flat[v] == me:
                gain = army_flat[v]
                safe = 1
            else:
                if au - 1 <= army_flat[v]:
                    continue
                gain = -army_flat[v] + (5 if owner_flat[v] == enemy else 2)
                safe = 1
                if avoid_big_enemy:
                    rem = au - 1 - army_flat[v]
                    for w, _ in self.adj[v]:
                        if owner_flat[w] == enemy and army_flat[w] > rem + 2:
                            safe = 0
                            break
            osc = -1 if (v, u) in self.recent_moves else 0
            k = (safe, osc, -dv, gain)
            if best_k is None or k > best_k:
                best_k = k
                best_v = v
        if best_v != -1:
            return ("step", u, best_v)
        return None

    def _best_expansion(self, my_tiles, owner_flat, army_flat, keep_gen_reserve, exclude_u=-1, dist_target=None):
        me = self.me
        enemy = self.enemy
        kt = self.known_terrain
        adj = self.adj
        my_gen = self.my_gen
        best = None
        for a, u in my_tiles:
            if u == exclude_u:
                continue
            if u == my_gen and a - 1 <= keep_gen_reserve:
                continue
            for v, _ in adj[u]:
                ov = owner_flat[v]
                if ov == me:
                    continue
                tv = kt[v]
                if tv == MOUNTAIN or (tv == CITY and ov == NEUTRAL):
                    continue
                if a - 1 <= army_flat[v]:
                    continue
                sc = (200 + (80 if tv == CITY else 0) + min(30, army_flat[v] * 2)) if ov == enemy else 100
                dt = -dist_target[v] if (dist_target is not None and dist_target[v] != -1) else -50
                a_pref = a if ov == enemy else -a
                k = (sc, dt, a_pref)
                if best is None or k > best[0]:
                    best = (k, u, v)
        return (best[1], best[2]) if best is not None else None

    def move(self, obs):
        if not self.inited:
            self._init_map(obs)

        self._update_memory(obs)

        H, W, N = self.H, self.W, self.N
        step = obs["step"]
        turn = obs["turn"]
        me = self.me
        enemy = self.enemy
        has_priority = (step % 2 == me)
        steps_to_tick = 50 - (step % 50)
        kt = self.known_terrain
        adj = self.adj
        my_gen = self.my_gen

        own_grid = obs["owner"]
        arm_grid = obs["army"]
        vis_grid = obs["visible"]
        owner_flat = [NEUTRAL] * N
        army_flat = [0] * N
        vis_flat = [False] * N
        my_tiles = []
        vis_enemies = []
        my_cities_count = 0

        idx = 0
        for r in range(H):
            orow = own_grid[r]
            arow = arm_grid[r]
            vrow = vis_grid[r]
            for c in range(W):
                o = orow[c]
                a = arow[c]
                owner_flat[idx] = o
                army_flat[idx] = a
                vis_flat[idx] = vrow[c]
                if o == me:
                    if a >= 2:
                        my_tiles.append((a, idx))
                    if kt[idx] == CITY:
                        my_cities_count += 1
                elif o == enemy:
                    vis_enemies.append((a, idx))
                idx += 1

        self.last_move_was_combat = False

        if not my_tiles:
            return None

        # ── 0. INSTANT WIN: 1-step enemy general capture ──
        if self.enemy_gen != -1:
            eg = self.enemy_gen
            eg_a = army_flat[eg] if vis_flat[eg] else self.mem_army[eg]
            for a, u in my_tiles:
                for v, d in adj[u]:
                    if v == eg and a - 1 > eg_a:
                        r, c = self.coords[u]
                        return (r, c, d)

        # ── 1. OPTIMAL OPENING (turns 0..24) ──
        if not self.opening_aborted and step < 50:
            if self.enemy_gen != -1:
                self.opening_aborted = True
            elif vis_enemies:
                gr, gc = self.coords[my_gen]
                for a, ei in vis_enemies:
                    er, ec = self.coords[ei]
                    if abs(er - gr) + abs(ec - gc) <= 6:
                        self.opening_aborted = True
                        break
            if not self.opening_aborted:
                return self._opening_move(obs, owner_flat, army_flat, my_tiles)

        my_scores = obs["scores"][me]
        en_scores = obs["scores"][enemy]
        my_army_tot = my_scores["army"]
        en_army_tot = en_scores["army"]
        my_land_tot = my_scores["land"]
        en_land_tot = en_scores["land"]

        # ── 2. GENERAL THREAT ASSESSMENT (No false-panic oscillation!) ──
        dist_to_my_gen = self._bfs([my_gen], owner_flat, allow_neutral_city=False)
        adj_gen_max = max((army_flat[ni] for ni, _ in adj[my_gen] if owner_flat[ni] == me), default=0)
        threats = []
        max_near_enemy_a = 0
        closest_enemy_to_gen = 999
        for a, ei in vis_enemies:
            d = dist_to_my_gen[ei]
            if d == -1:
                continue
            if d < closest_enemy_to_gen:
                closest_enemy_to_gen = d
            if d <= 12 and a > max_near_enemy_a:
                max_near_enemy_a = a
            if d <= 10 and a >= 5:
                gen_at_arr = army_flat[my_gen] + d // 2
                if d >= 4 and adj_gen_max > a + 8 and a < 18:
                    continue
                if a >= gen_at_arr - 1 or (d <= 3 and a >= army_flat[my_gen] - 1):
                    threats.append((d, -(a - gen_at_arr), a, ei))
        for ei, seen_s in self.enemy_seen_step.items():
            if owner_flat[ei] != enemy and step - seen_s <= 4:
                a = self.mem_army[ei]
                d = dist_to_my_gen[ei]
                if d != -1 and d <= 7 and a >= max(10, army_flat[my_gen] + d // 2 - 1):
                    if not (d >= 4 and adj_gen_max > a + 8 and a < 20):
                        threats.append((d, -(a - army_flat[my_gen]), a, ei))

        threats.sort()
        under_threat = len(threats) > 0
        min_threat_d = threats[0][0] if under_threat else 999

        # ── 3. EXACT LETHAL KILL CHECK (wins base race if st < min_threat_d) ──
        if self.enemy_gen != -1:
            eg = self.enemy_gen
            eg_a = army_flat[eg] if vis_flat[eg] else self.mem_army[eg]
            cost_eg, steps_eg, nxt_eg = self._dijkstra_attack(eg, owner_flat, army_flat, allow_neutral_city=False)

            best_kill = None
            for a, u in my_tiles:
                st = steps_eg[u]
                if st >= 999 or nxt_eg[u] == -1:
                    continue
                if under_threat and st >= min_threat_d:
                    continue
                cur = u
                net = a - 1
                ok = True
                while cur != eg and nxt_eg[cur] != -1:
                    nx = nxt_eg[cur]
                    if nx == eg:
                        break
                    if owner_flat[nx] == me:
                        net += army_flat[nx] - 1
                    else:
                        net -= army_flat[nx] + 1
                        if net <= 0:
                            ok = False
                            break
                    cur = nx
                need_at_eg = eg_a + (st // 2) + (2 if vis_flat[eg] else 4)
                if ok and net > need_at_eg:
                    k = (-st, net)
                    if best_kill is None or k > best_kill[0]:
                        best_kill = (k, u, nxt_eg[u])
            if best_kill is not None:
                _, u, v = best_kill
                if owner_flat[v] == enemy:
                    self.last_move_was_combat = True
                self.spear_pos = v
                return self._make_move(u, v)

        # ── 4. EMERGENCY GENERAL DEFENSE ──
        if under_threat:
            td, _, ta, tei = threats[0]
            best_int = None
            for a, u in my_tiles:
                if u == my_gen:
                    continue
                for v, d in adj[u]:
                    if v == tei and a - 1 > ta:
                        if best_int is None or a > best_int[0]:
                            best_int = (a, u, v)
            if best_int is not None:
                self.last_move_was_combat = True
                return self._make_move(best_int[1], best_int[2])

            if td == 1 and army_flat[my_gen] - 1 > ta:
                other_close = any(ei != tei and dist_to_my_gen[ei] != -1 and dist_to_my_gen[ei] <= 2 and ea >= 3
                                  for ea, ei in vis_enemies)
                if not other_close:
                    self.last_move_was_combat = True
                    return self._make_move(my_gen, tei)

            need_def = max(2, ta - (army_flat[my_gen] + td // 2) + 4)
            mv = self._emergency_defend_gather(need_def, min(td, 10), owner_flat, army_flat, my_tiles, dist_to_my_gen)
            if mv is not None:
                return mv

            for a, u in sorted(my_tiles, reverse=True):
                if u == my_gen:
                    continue
                for v, d in adj[u]:
                    if v == tei and a >= 4:
                        self.last_move_was_combat = True
                        return self._make_move(u, v)

        # ── 5. ADAPTIVE GENERAL SHIELD (Light when safe so we win front war; heavy when threatened!) ──
        if self.enemy_spotted_my_gen or closest_enemy_to_gen <= 10:
            needed_res = max(14, max_near_enemy_a - closest_enemy_to_gen // 2 + 3) if closest_enemy_to_gen <= 10 else max(18, en_army_tot // 6)
            keep_gen_reserve = min(army_flat[my_gen] // 2, max(14, needed_res))
        elif turn >= 85:
            keep_gen_reserve = min(army_flat[my_gen] // 4, 12)
        else:
            keep_gen_reserve = 0

        # ── 6. GATHER FOR KILL if enemy_gen is known ──
        if self.enemy_gen != -1:
            eg = self.enemy_gen
            eg_a = army_flat[eg] if vis_flat[eg] else self.mem_army[eg]
            min_a_kill = max(4, turn // 25)
            mv = self._gather_move(
                eg, eg_a + 10, owner_flat, army_flat, my_tiles,
                max_dist=18, keep_gen_reserve=keep_gen_reserve, allow_neutral_city=False,
                min_tile_army=min_a_kill, max_tiles=7
            )
            if mv is not None:
                return mv

        # ── 7. PRIORITY-AWARE HIGH-VALUE 1-STEP CAPTURES ──
        best_hv = None
        for a, u in my_tiles:
            if u == my_gen and a - 1 <= keep_gen_reserve:
                continue
            for v, d in adj[u]:
                if owner_flat[v] == me or kt[v] == MOUNTAIN:
                    continue
                if a - 1 <= army_flat[v]:
                    continue
                score = 0
                if owner_flat[v] == enemy and kt[v] == CITY:
                    score = 650 + army_flat[v]
                elif owner_flat[v] == NEUTRAL and kt[v] == CITY and army_flat[v] <= 32:
                    surv = a - 1 - army_flat[v]
                    en_threat = max((army_flat[w] for w, _ in adj[v] if owner_flat[w] == enemy), default=0)
                    if surv > en_threat:
                        score = 480 - army_flat[v]
                elif owner_flat[v] == enemy:
                    if army_flat[v] >= (6 if has_priority else 8):
                        score = 320 + army_flat[v] * 3 + (50 if has_priority else 0)
                    elif dist_to_my_gen[v] != -1 and dist_to_my_gen[v] <= 5:
                        score = 260 + (6 - dist_to_my_gen[v]) * 15
                if score > 0:
                    key = (score, a)
                    if best_hv is None or key > best_hv[0]:
                        best_hv = (key, u, v)
        if best_hv is not None:
            self.last_move_was_combat = True
            self.spear_pos = best_hv[2]
            return self._make_move(best_hv[1], best_hv[2])

        # ── 8. ENDGAME LAND RUSH (turn >= 725) ──
        if turn >= 725:
            best_cap = None
            for a, u in my_tiles:
                if u == my_gen and a - 1 <= keep_gen_reserve:
                    continue
                for v, d in adj[u]:
                    if owner_flat[v] != me and kt[v] != MOUNTAIN and a - 1 > army_flat[v]:
                        if kt[v] == CITY and owner_flat[v] == NEUTRAL and army_flat[v] > 15:
                            continue
                        sc_v = 100 if owner_flat[v] == enemy else 50
                        k = (sc_v, -army_flat[v], a)
                        if best_cap is None or k > best_cap[0]:
                            best_cap = (k, u, v, a >= 10 and (a // 2) > army_flat[v])
            if best_cap is not None:
                _, u, v, do_half = best_cap
                return self._make_move(u, v, half=do_half)

        # Enemy-core-focused multi-source sweep BFS!
        hunt_targets = self._hunt_targets(owner_flat, dist_to_my_gen)
        dist_hunt = self._bfs(hunt_targets, owner_flat, allow_neutral_city=False)

        big_a, big_u = max(my_tiles)
        if (self.spear_pos != -1 and owner_flat[self.spear_pos] == me
                and army_flat[self.spear_pos] >= max(14, big_a * 0.45)):
            spear_u = self.spear_pos
            spear_a = army_flat[spear_u]
        else:
            spear_a, spear_u = big_a, big_u

        # ── 9. PRE-TICK LAND GRAB (last 6 steps before 25-turn bonus) ──
        if steps_to_tick <= 6:
            exp = self._best_expansion(
                my_tiles, owner_flat, army_flat, keep_gen_reserve,
                exclude_u=(spear_u if spear_a >= 28 else -1), dist_target=dist_hunt
            )
            if exp is not None:
                if owner_flat[exp[1]] == enemy:
                    self.last_move_was_combat = True
                return self._make_move(exp[0], exp[1])

        # ── 10. FAST, HIGH-EFFICIENCY CITY CAPTURE (Adaptive cap vs city-boomers & rushers!) ──
        city_cap = max(3, self.enemy_city_est + 2)
        should_hunt_over_neutral_city = (
            self.enemy_gen == -1 and (
                my_cities_count >= city_cap
                or (my_cities_count >= 2 and my_cities_count > self.enemy_city_est and my_army_tot >= en_army_tot * 1.18)
                or (my_cities_count >= 1 and self.enemy_city_est == 0 and my_army_tot >= en_army_tot * 1.35)
            )
        )

        if self.mission is not None and self.mission[0] == "city":
            ct = self.mission[1]
            if owner_flat[ct] == me or (turn > 680 and owner_flat[ct] == NEUTRAL):
                self.mission = None
            elif owner_flat[ct] == NEUTRAL and should_hunt_over_neutral_city:
                self.mission = None
            elif owner_flat[ct] == NEUTRAL and vis_flat[ct]:
                if any(owner_flat[w] == enemy and army_flat[w] >= 10 for w, _ in adj[ct]):
                    self.mission = None

        if self.mission is None and turn >= 45 and turn <= 680:
            min_a_city = max(6, turn // 22)
            best_city = None
            for ci in self.known_cities:
                if owner_flat[ci] == me:
                    continue
                is_en_city = (owner_flat[ci] == enemy or self.mem_owner[ci] == enemy)
                garr = army_flat[ci] if vis_flat[ci] else self.mem_army[ci]
                if garr <= 0:
                    garr = 45
                if not is_en_city:
                    if should_hunt_over_neutral_city:
                        continue
                    if turn < 70 and garr > 30 and my_land_tot < en_land_tot + 6:
                        continue
                    if vis_flat[ci] and any(owner_flat[w] == enemy and army_flat[w] >= 10 for w, _ in adj[ci]):
                        continue
                    if my_army_tot - garr < max(38, en_army_tot * 0.45):
                        continue
                dist_c = self._bfs([ci], owner_flat, allow_neutral_city=True, max_dist=11)
                cands_c = sorted(
                    (a - 1 - (keep_gen_reserve if u == my_gen else 0), dist_c[u])
                    for a, u in my_tiles
                    if dist_c[u] != -1 and a >= min_a_city
                )
                cands_c.reverse()
                top_sum = sum(x[0] for x in cands_c[:4] if x[0] > 0)
                need_c = garr + (4 if not is_en_city else 8)
                if top_sum >= need_c:
                    min_d = min(x[1] for x in cands_c[:4])
                    d_gen = dist_to_my_gen[ci] if dist_to_my_gen[ci] != -1 else 15
                    c_score = (260 if is_en_city else 0) - garr * 2 - d_gen * 3 - min_d * 2
                    if best_city is None or c_score > best_city[0]:
                        best_city = (c_score, ci)
            if best_city is not None:
                self.mission = ("city", best_city[1])

        if self.mission is not None and self.mission[0] == "city":
            ci = self.mission[1]
            if step % 3 == 0 and my_land_tot < en_land_tot:
                exp = self._best_expansion(
                    my_tiles, owner_flat, army_flat, keep_gen_reserve,
                    exclude_u=spear_u, dist_target=dist_hunt
                )
                if exp is not None:
                    if owner_flat[exp[1]] == enemy:
                        self.last_move_was_combat = True
                    return self._make_move(exp[0], exp[1])

            garr = army_flat[ci] if vis_flat[ci] else self.mem_army[ci]
            if garr <= 0:
                garr = 45
            is_en_city = (self.mem_owner[ci] == enemy)
            need_c = garr + (4 if not is_en_city else 8)
            min_a_city = max(6, turn // 22)
            mv = self._gather_move(
                ci, need_c, owner_flat, army_flat, my_tiles,
                max_dist=11, keep_gen_reserve=keep_gen_reserve, allow_neutral_city=True,
                min_tile_army=min_a_city, max_tiles=4
            )
            if mv is not None:
                return mv
            else:
                self.mission = None

        # ── 11. SIDEWAYS-SCOOP SPEARHEAD HUNT + RELENTLESS EXPANSION ──
        push_thresh = max(14, min(36, 11 + turn // 10))
        spear_ready = (spear_a >= push_thresh and (spear_u != my_gen or spear_a - 1 > keep_gen_reserve))

        want_exp = (step % 2 == 0) if (turn < 105 and self.enemy_gen == -1) else (step % 3 == 0 and self.enemy_gen == -1)
        if want_exp:
            exp = self._best_expansion(
                my_tiles, owner_flat, army_flat, keep_gen_reserve,
                exclude_u=(spear_u if spear_ready else -1), dist_target=dist_hunt
            )
            if exp is not None:
                if owner_flat[exp[1]] == enemy:
                    self.last_move_was_combat = True
                return self._make_move(exp[0], exp[1])

        if spear_ready and dist_hunt[spear_u] != -1:
            res = self._step_pickup(spear_u, dist_hunt, owner_flat, army_flat, avoid_big_enemy=True, allow_side_scoop=True)
            if res is not None:
                kind, u, v = res
                if kind == "scoop":
                    self.spear_pos = v
                    return self._make_move(u, v)
                else:
                    self.spear_pos = v
                    if owner_flat[v] == enemy:
                        self.last_move_was_combat = True
                    half = (u == my_gen and keep_gen_reserve > 0 and spear_a // 2 >= keep_gen_reserve and (owner_flat[v] == me or spear_a // 2 > army_flat[v]))
                    return self._make_move(u, v, half=half)

        # Fallback expansion
        exp = self._best_expansion(
            my_tiles, owner_flat, army_flat, keep_gen_reserve,
            exclude_u=-1, dist_target=dist_hunt
        )
        if exp is not None:
            if owner_flat[exp[1]] == enemy:
                self.last_move_was_combat = True
            return self._make_move(exp[0], exp[1])

        # Gather interior army toward nearest hunt target
        mv = self._gather_move(
            hunt_targets[0], max(24, push_thresh + 8), owner_flat, army_flat, my_tiles,
            max_dist=25, keep_gen_reserve=keep_gen_reserve, allow_neutral_city=False,
            min_tile_army=max(3, turn // 35), max_tiles=8
        )
        if mv is not None:
            return mv

        front = [i for i in range(N) if owner_flat[i] != me and kt[i] != MOUNTAIN and kt[i] != FOG_OBSTACLE and not (kt[i] == CITY and owner_flat[i] == NEUTRAL)]
        if front:
            dist_f = self._bfs(front, owner_flat, allow_neutral_city=False)
            res = self._step_pickup(spear_u, dist_f, owner_flat, army_flat, avoid_big_enemy=False, allow_side_scoop=False)
            if res is not None:
                _, u, v = res
                self.spear_pos = v
                return self._make_move(u, v)

        return None
