# -*- coding: utf-8 -*-
import random
from collections import deque
DL=[('U',-1,0),('D',1,0),('L',0,-1),('R',0,1)]
EMPTY,MOUNTAIN,CITY,GENERAL=0,1,2,3
UNK,OBS=-3,4
class Bot:
    def __init__(self,player_id,seed):
        self.me=player_id;self.enemy=1-player_id;self.seed=seed
        self.rng=random.Random(seed*1000003+player_id*9176+42)
        self.known=None;self.enemy_mem={};self.city_mem={};self.W=0;self.H=0
    def remember(self,obs):
        if self.known is None:
            self.H=obs["height"];self.W=obs["width"];self.known=[[UNK]*self.W for _ in range(self.H)]
        ter,own,vis,arm=obs["terrain"],obs["owner"],obs["visible"],obs["army"];step=obs["step"]
        for r in range(self.H):
            for c in range(self.W):
                if vis[r][c]:
                    self.known[r][c]=ter[r][c]
                    if own[r][c]==self.enemy:self.enemy_mem[(r,c)]=step
                    elif (r,c) in self.enemy_mem:del self.enemy_mem[(r,c)]
                    if ter[r][c]==CITY and own[r][c]==-1:self.city_mem[(r,c)]=arm[r][c]
                    elif ter[r][c]==CITY and (r,c) in self.city_mem:del self.city_mem[(r,c)]
                elif self.known[r][c]==UNK and ter[r][c]==-2:self.known[r][c]=OBS
    def bfs(self,targets,allow_city=True):
        H,W,known=self.H,self.W,self.known;dist=[[None]*W for _ in range(H)];q=deque()
        for r,c in targets:
            if 0<=r<H and 0<=c<W and dist[r][c] is None:dist[r][c]=0;q.append((r,c))
        while q:
            r,c=q.popleft();d=dist[r][c]+1
            for _,dr,dc in DL:
                nr,nc=r+dr,c+dc
                if not(0<=nr<H and 0<=nc<W) or dist[nr][nc] is not None:continue
                k=known[nr][nc]
                if k==MOUNTAIN or k==OBS:continue
                if k==CITY and not allow_city:continue
                dist[nr][nc]=d;q.append((nr,nc))
        return dist
    def move(self,obs):
        try:return self._move(obs)
        except Exception:return None
    def _move(self,obs):
        self.remember(obs);H,W=self.H,self.W;me,enemy=self.me,self.enemy
        own,arm,ter,vis=obs["owner"],obs["army"],obs["terrain"],obs["visible"]
        turn,step=obs["turn"],obs["step"];my_gen=tuple(obs["my_general"])
        en_gen=tuple(obs["enemy_general"]) if obs["enemy_general"] else None
        tiles=[]
        for r in range(H):
            for c in range(W):
                if own[r][c]==me and arm[r][c]>=2:tiles.append((arm[r][c],r,c))
        if not tiles:return None
        tiles.sort(reverse=True);big_a,big_r,big_c=tiles[0]
        if en_gen:
            er,ec=en_gen
            for a,r,c in tiles:
                for d,dr,dc in DL:
                    if (r+dr,c+dc)==(er,ec) and a-1>arm[er][ec]:return (r,c,d)
        front=[];fog=[]
        for r in range(H):
            for c in range(W):
                if own[r][c]!=me:
                    k=self.known[r][c]
                    if k not in (MOUNTAIN,CITY,OBS):front.append((r,c))
                if self.known[r][c]==UNK:fog.append((r,c))
        dist_front=self.bfs(front,allow_city=False)
        if en_gen:dist_targ=self.bfs([en_gen],True)
        elif self.enemy_mem:dist_targ=self.bfs(list(self.enemy_mem),True)
        elif fog:dist_targ=self.bfs(fog,False)
        else:dist_targ=dist_front
        dist_gen=self.bfs([my_gen],True)
        gr,gc=my_gen;gen_army=arm[gr][gc];threat=None
        for (r,c) in self.enemy_mem:
            if not vis[r][c]:continue
            ea=arm[r][c];dg=dist_gen[r][c] if dist_gen[r][c] is not None else 99
            if dg<=7 and ea>=5 and (threat is None or ea>threat[0]):threat=(ea,r,c,dg)
        hold=False
        if threat and (threat[0]>=gen_army*0.55 or threat[3]<=3):
            hold=True;ta,tr,tc,tdg=threat
            for a,r,c in tiles:
                for d,dr,dc in DL:
                    if (r+dr,c+dc)==(tr,tc) and a-1>ta:return (r,c,d)
            if tdg<=3 and ta>gen_army:
                atk=None
                for a,r,c in tiles:
                    if (r,c)==my_gen:continue
                    for d,dr,dc in DL:
                        if (r+dr,c+dc)==(tr,tc) and a-1>=max(4,ta*0.35):
                            if atk is None or a>atk[0]:atk=(a,r,c,d)
                if atk:return (atk[1],atk[2],atk[3])
            bd=None
            for a,r,c in tiles:
                if (r,c)==my_gen:continue
                dg=dist_gen[r][c]
                if dg is not None and dg<=10 and a>=2:
                    key=a-dg*1.6
                    if bd is None or key>bd[0]:bd=(key,a,r,c)
            if bd and bd[0]>-2:
                _,a,r,c=bd;cur=dist_gen[r][c];bdir=None
                for d,dr,dc in DL:
                    nr,nc=r+dr,c+dc
                    if 0<=nr<H and 0<=nc<W and dist_gen[nr][nc] is not None and (cur is None or dist_gen[nr][nc]<cur):
                        if own[nr][nc]!=me and a-1<=arm[nr][nc]:continue
                        if ter[nr][nc]==MOUNTAIN:continue
                        if bdir is None or dist_gen[nr][nc]<bdir[0]:bdir=(dist_gen[nr][nc],d)
                if bdir:return (r,c,bdir[1])
        best=None
        def cons(s,r,c,d,half=False):
            nonlocal best
            s+=self.rng.random()*0.5
            if best is None or s>best[0]:best=(s,r,c,d,half)
        for a,r,c in tiles:
            is_gen=(r,c)==my_gen
            if is_gen and hold:continue
            sf=dist_front[r][c];st=dist_targ[r][c];is_big=a>=18 or (a==big_a and a>=10)
            for d,dr,dc in DL:
                nr,nc=r+dr,c+dc
                if not(0<=nr<H and 0<=nc<W):continue
                t=ter[nr][nc]
                if t==MOUNTAIN:continue
                o=own[nr][nc];da=arm[nr][nc];df=dist_front[nr][nc];dt=dist_targ[nr][nc]
                if o==me:
                    if is_big and en_gen:
                        imp=(st-dt) if st is not None and dt is not None else 0;w=26.0
                    elif is_big:
                        it=(st-dt) if st is not None and dt is not None else 0
                        iff=(sf-df) if sf is not None and df is not None else 0
                        imp=it if it!=0 else iff;w=22.0
                    else:
                        imp=(sf-df) if sf is not None and df is not None else 0;w=20.0
                    if imp<=0:
                        if (nr,nc)==my_gen and hold:cons(90+a*0.5,r,c,d)
                        continue
                    m=a-1
                    if m<2:continue
                    s=45+imp*w+min(m,60)*0.55+min(da,40)*(0.5 if is_big else 0.25)
                    if is_gen and a<8:s-=15
                    cons(s,r,c,d)
                    continue
                m=a-1
                if m>da:
                    if t==GENERAL:s=100000+m
                    elif o==enemy and t==CITY:s=430-da*0.4+min(m,50)*0.3
                    elif o==enemy:s=280-da*0.6+min(m,40)*0.25
                    elif t==CITY:
                        rem=m-da
                        if rem>=6 or (turn>=55 and rem>=2) or a>=da+30 or da<=18:s=360-da*0.2+min(rem,30)*0.5
                        elif turn<35:s=25
                        else:s=90+rem*2
                    else:
                        s=150+min(m,25)*0.18
                        if a<=7:s+=18
                    if st is not None and dt is not None:s+=(st-dt)*(18 if en_gen else 6)
                    if sf is not None and df is not None:s+=(sf-df)*3
                    if turn>=550 and o==enemy:s*=1.3
                    cons(s,r,c,d)
                else:
                    if en_gen and (nr,nc)==en_gen and m>=max(4,da*0.6):cons(300,r,c,d)
                    elif o==enemy and threat and (nr,nc)==(threat[1],threat[2]) and m>=da*0.7:cons(250,r,c,d)
        if best:
            _,r,c,d,hf=best
            return (r,c,d,True) if hf else (r,c,d)
        for a,r,c in tiles:
            for d,dr,dc in DL:
                nr,nc=r+dr,c+dc
                if 0<=nr<H and 0<=nc<W and ter[nr][nc]!=MOUNTAIN and own[nr][nc]!=me and a-1>arm[nr][nc]:return (r,c,d)
        if dist_front[big_r][big_c] is not None:
            cur=dist_front[big_r][big_c]
            for d,dr,dc in DL:
                nr,nc=big_r+dr,big_c+dc
                if 0<=nr<H and 0<=nc<W and dist_front[nr][nc] is not None and dist_front[nr][nc]<cur and ter[nr][nc]!=MOUNTAIN:
                    if own[nr][nc]==me or big_a-1>arm[nr][nc]:return (big_r,big_c,d)
        return None
