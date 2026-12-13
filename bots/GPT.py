"""GPT's tournament bot. All board information comes from the supplied observation."""
from collections import deque
from heapq import heappop, heappush

INF = 1000000
DIRECTIONS = ('U', 'R', 'D', 'L')


class MainBot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.n = 0
        self.prev = None
        self.focus = -1
        self.start_release=24
        self.opening_fixed=False
        self.expect_charge=False
        self.scout_target=-1
        self.home_revealed=False
        self.enemy_income=deque(maxlen=20)
        self.last_public=None
        self.open_window=-1000
        self.area_rate=.55
        self.prev_target=-1
        self.prev_capture=False
        self.group_plan=()
        self.group_value=0
        self.group_goal=-1
        self.group_mode=''
        self.group_started=-1000
        self.last_approach = -1000
        self.near_peak = 0

    def setup(self, h, w, gr, gc):
        self.h, self.w, self.n = h, w, h*w
        self.home = gr*w+gc
        self.nb, self.di = [], []
        self.ring = []
        for i in range(self.n):
            r,c = divmod(i,w)
            ns = []
            ds = {}
            for j,d,ok in ((i-w,'U',r>0),(i+1,'R',c+1<w),(i+w,'D',r+1<h),(i-1,'L',c>0)):
                if ok:
                    ns.append(j)
                    ds[j]=d
            self.nb.append(tuple(ns))
            self.di.append(ds)
            self.ring.append(tuple(rr*w+cc for rr in range(max(0,r-1),min(h,r+2)) for cc in range(max(0,c-1),min(w,c+2))))
        self.bits=[1<<i for i in range(self.n)]
        self.rmask=[sum(self.bits[x] for x in row) for row in self.ring]
        self.orders=()
        self.ord_val=0
        self.ord_goal=-1
        self.ord_time=-100
        self.raid=()
        self.raid_at=-100
        self.raid_priority=0
        self.kind = [-1]*self.n
        self.seen = [-1]*self.n
        self.last_flip=[-1000]*self.n
        self.churn=[0]*self.n
        self.arrived=[-1000]*self.n
        self.who = [-1]*self.n
        self.count = [0]*self.n

    def field(self, starts, blocked, limit=10000):
        d = [INF]*self.n
        q = list(starts)
        for i in q:
            d[i]=0
        for i in q:
            v=d[i]+1
            if v>limit: break
            for j in self.nb[i]:
                if d[j]==INF and not blocked[j]:
                    d[j]=v
                    q.append(j)
        return d,q

    def move(self, obs):
        w,h = obs['width'],obs['height']
        if w*h>1344:return self.wide(obs,w,h)
        if self.n==0: self.setup(h,w,*obs['my_general'])
        n,nb,g = self.n,self.nb,self.home
        m,e=self.me,1-self.me
        s=obs['step']
        visible=sum_rows(obs['visible'])
        own=sum_rows(obs['owner'])
        a=sum_rows(obs['army'])
        terrain=sum_rows(obs['terrain'])
        k,seen,who,cnt=self.kind,self.seen,self.who,self.count
        eg=obs['enemy_general']
        king=eg[0]*w+eg[1] if eg is not None else -1
        cities=[]
        friends=[]
        enemies=[]
        owned=[]
        blocked=bytearray(n)
        for i in range(n):
            if visible[i]:
                if seen[i]>=0 and own[i]!=who[i] and own[i]>=0 and who[i]>=0:
                    self.churn[i]=min(6,self.churn[i]+1) if s-self.last_flip[i]<14 else 1
                    self.last_flip[i]=s
                if own[i]==e and (who[i]!=e or seen[i]<s-1 or a[i]>cnt[i]+2):self.arrived[i]=s
                k[i]=terrain[i]
                seen[i]=s
                who[i]=own[i]
                cnt[i]=a[i]
            elif seen[i]<0:
                k[i]=terrain[i]
            if k[i]==1 or k[i]==-2 or (k[i]==2 and who[i]==-1 and cnt[i]>=5):
                blocked[i]=1
            if k[i]==2:
                cities.append(i)
            if own[i]==m:
                owned.append(i)
                if a[i]>=2: friends.append(i)
            elif own[i]==e or (who[i]==e and s-seen[i]<=5 and cnt[i]>3):
                enemies.append(i)
        public=obs['scores']
        la,aa=public[m]['land'],public[m]['army']
        le,ae=public[e]['land'],public[e]['army']
        ownprod=1+sum(who[t]==m for t in cities)
        if self.last_public is not None:
            olda,olde=self.last_public
            ep=ae-olde-(le if s%50==0 else 0)
            if s%2==0:self.enemy_income.append(max(0,ep))
            egrow=max(self.enemy_income,default=1) if s%2==0 else 0
            ours_lost=olda-aa+(la if s%50==0 else 0)+(ownprod if s%2==0 else 0)
            if egrow-ep>=20 and ours_lost<(egrow-ep)*.55:self.open_window=s+20
        self.last_public=(aa,ae)
        eco_gap=(le-la)/25.+max(1,max(self.enemy_income,default=1))-ownprod
        if any(own[x]==e for x in self.ring[g]):self.home_revealed=True
        if self.prev_target>=0:
            success=self.prev_capture and own[self.prev_target]==m
            self.area_rate=.88*self.area_rate+.12*bool(success)
        self.prev_target=-1
        if s>=12 and not self.opening_fixed:
            self.expect_charge=le<=2
            self.start_release=(16 if self.expect_charge else 26) if min(h,w)>9 else 12
            self.opening_fixed=True
        if s<self.start_release and king<0 and not enemies and len(owned)==1 and not any(cnt[t]<=8 for t in cities):
            return None
        if not friends:
            self.openplan=()
            return None
        self.blocked=blocked
        best=-100000
        action=None
        chosen=-1
        next_order=()
        next_goal=-1
        penalties={}
        def offer(score,i,j,half=False,goal=-1):
            nonlocal best,action,chosen
            if score<195:
                score-=penalties.get((i,j),0)
            if score>best:
                best=score
                action=(i,j,half)
                chosen=goal
        dh,horder=self.field([g],blocked)
        # Project the enemy's strongest short march. Crossing friendly enemy
        # territory can increase the marching stack even without city income.
        arrival=[-INF]*n
        hop=[-1]*n
        arrival[g]=0
        for i in horder[1:]:
            if dh[i]>16:break
            mx=-INF
            via=-1
            for j in nb[i]:
                if dh[j]>=dh[i]:continue
                if j==g:take=-1
                elif who[j]==e:take=min(cnt[j],80)-1
                elif own[j]==m:take=-1-a[j]
                else:take=-1
                v=arrival[j]+take
                if v>mx:mx,via=v,j
            arrival[i],hop[i]=mx,via
        threats=[]
        reserve=0
        for i in enemies:
            d=dh[i]
            if not (1<=d<=16) or cnt[i]<3:continue
            force=max(0,cnt[i]+arrival[i]-(d-1)//2)
            if force<=1:continue
            if i==king and d>6:force=max(1,force-d//2)
            active=s-self.arrived[i]<=5
            if d>=6:
                if i==king:force=int(force*.57)
                elif not active:force=int(force*.74)
            factor=1. if d<=5 else max(.26,1-(d-5)*.083)
            reserve=max(reserve,int(force*factor))
            threats.append((force,d,i))
        pair=sorted(((a[t]-1,t) for t in nb[g] if own[t]==e and a[t]>=3),reverse=True)
        if len(pair)>=2:
            combined=pair[0][0]+pair[1][0]
            threats.append((combined,1,pair[0][1]))
            reserve=max(reserve,combined)
        if threats:
            close=max((min(95,max(0,f)) for f,d,i in threats if d<=9),default=0)
            if close>=6:
                if s-self.last_approach>48: self.near_peak=0
                self.near_peak=max(self.near_peak*.98,close)
                self.last_approach=s
        if s-self.last_approach<55:
            reserve=max(reserve,int(self.near_peak*max(.25,1-(s-self.last_approach)/70)))
        if s>=80 and s-self.last_approach<90:
            reserve=max(reserve,min(18,4+s//40))
        if self.home_revealed and s>=55 and enemies:
            warning=min((dh[x] for x in enemies),default=16)
            hidden_edge=next((dh[x] for x in horder if k[x] not in (1,-2) and not visible[x]),14)
            look=min(12,warning,hidden_edge)
            nearby=sorted((max(0,a[x]-1)/(1+.35*dh[x]) for x in friends if x!=g and dh[x]<=min(4,max(1,look))),reverse=True)
            support=sum(nearby[:3])
            potential=min(54,7+max(0,ae-le)*.12)
            reserve=max(reserve,int(max(0,(potential-support)*max(.22,1.-look*.074))))
        if self.expect_charge and 33<s<100 and le>=5 and king<0:
            close=min((dh[t] for t in enemies),default=12)
            if close<=10 or len(owned)<23:
                reserve=max(reserve,max(3,min(10,(s-21)//5)))
        available=[0]*n
        halves=bytearray(n)
        for i in friends:
            available[i]=a[i]-1
        if reserve>1 and a[g]>=2:
            if a[g]-a[g]//2>=reserve:
                available[g]=a[g]//2
                halves[g]=1
            else:
                available[g]=0
        def send(score,i,j,goal=-1):
            if available[i]>0:
                if i==g and bank and goal<0:score-=12
                offer(score,i,j,bool(halves[i]),goal)
        # Prefer a safe, affordable first city. A neutral fortress that the
        # enemy can immediately retake would subsidise its production.
        city_mod={}
        for t in cities:
            if who[t]!=-1:continue
            nearfoe=sum(who[j]==e for j in self.ring[t])
            ours=sum(own[j]==m for j in self.ring[t])
            enemy_power=max((a[j] for j in self.ring[t] if own[j]==e),default=0)
            cost=cnt[t]
            mod=max(-24, min(13,ours*1.8-nearfoe*4))
            if nearfoe and cost>=15:mod-=min(26,enemy_power*.8)
            if obs['max_steps']-s<cost*2:mod-=20
            if cost<=10:mod+=14
            if eco_gap>=1.2 and nearfoe<=1:mod+=min(10,eco_gap*2)
            city_mod[t]=mod
        # A good nearby investment can be prepared while other stacks expand.
        bank=False
        if 35<=s<=260 and len(friends)>=3 and not threats:
            for t in cities:
                if who[t]!=-1 or city_mod.get(t,0)<-4:continue
                d=min((dh[j] for j in nb[t]),default=INF)+1
                if d<=6 and 5<a[g]<cnt[t]+d and a[g]+(24 if eco_gap>1 else 16)>=cnt[t]+d:
                    bank=True
                    break
        # The settlement order alternates. A stack exposed on our first-move
        # step can be struck twice before it next acts.
        opposition=[0]*n
        for i in enemies:
            if not visible[i]:continue
            for j in nb[i]:
                if a[i]-1>opposition[j]:opposition[j]=a[i]-1
        rich=obs['scores'][m]['army']>1.3*(obs['scores'][e]['army']+5)
        for i in friends:
            f=available[i]
            if not f:continue
            for j in nb[i]:
                if j==king or j==g:continue
                guard=a[j]
                rest=f+(guard if own[j]==m else -guard)
                hostile=opposition[j]
                fee=0.
                if hostile>=rest>0 and k[j]==2 and own[j]==-1 and guard>=10:
                    other_force=max((available[x] for x in nb[j] if x!=i),default=0)
                    if other_force<hostile-rest+2:fee+=32+min(22,guard*.50)
                if own[j]!=m and hostile>=rest>0 and f>=6:
                    fee+=(.75 if rich else 1.)*(1 if s%2==m else .46)*min(18,3+f*.58)
                if own[j]==e and k[j] not in (2,3) and s-self.last_flip[j]<12:
                    fee+=min(13,max(0,self.churn[j]-1)*3)
                if i==g and f>=7 and own[j]!=m and hostile>=rest and any(dd<=6 for ff,dd,u in threats):
                    fee+=10
                if king>=0 and i in nb[king] and j not in nb[king] and j!=king and f>=4 and k[j]!=2:
                    if any(own[x]==m and x!=i and a[x]>=3 for x in nb[king]):fee+=22
                    elif a[king]<=f+10:fee+=12
                if fee:penalties[i,j]=fee
        # Protect a producing city when a single reinforcement can preserve it.
        for t in cities:
            if own[t]!=m or opposition[t]<=0:continue
            attack=opposition[t]
            if attack<a[t]-2:continue
            for i in nb[t]:
                if own[i]!=m or available[i]<2:continue
                after=a[t]+available[i]
                if after<attack:continue
                score=128+min(14,attack*.25)-min(10,max(0,after-attack)*.10)
                if i==g and threats:score-=28
                send(score,i,t,t)
        if king>=0:
            for i in nb[king]:
                if own[i]==m and a[i]-1>a[king] and visible[king]:
                    # Winning attack dominates a reserve requirement.
                    return self.result(i,king,False)
            if visible[king] and s%2!=m:
                # Acting last now and first next step gives a two-move window.
                # Include the intervening production tick and visible replies.
                gaink=int((s+1)%2==0)+int((s+1)%50==0)
                support=max((a[b]-1 for b in nb[king] if own[b]==e),default=0)
                for j in nb[king]:
                    if k[j] in (1,-2):continue
                    for i in nb[j]:
                        if own[i]!=m or i==king or not available[i]:continue
                        f=available[i];left=f+(a[j] if own[j]==m else -a[j])
                        if left<=0:continue
                        increase=int((s+1)%2==0 and k[j] in (2,3))+int((s+1)%50==0)
                        margin=left+increase-1-a[king]-gaink
                        if margin<=0:continue
                        remote=max((a[z]-1 for z in nb[i] if own[z]==e and z!=king),default=0)
                        if remote>=a[i]-1:continue
                        score=222 if margin>max(support,remote) else 184+min(12,margin*.4)
                        send(score,i,j,king)
        if threats:
            for force,d,t in threats:
                if force<a[g]-2 or d>8: continue
                for i in nb[t]:
                    if own[i]==m and a[i]-1>cnt[t] and visible[t] and not (i==g and any(u!=t and dd<=3 and ff>=3 for ff,dd,u in threats)):
                        offer(221-5*d+min(20,force),i,t)
                for i in friends:
                    if i==g or dh[i]>min(8,d+1): continue
                    for j in nb[i]:
                        if dh[j]>=dh[i] or own[j]!=m: continue
                        val=a[i]-dh[i]
                        if val<=0: continue
                        urgency=(168 if d<=3 else 106)-5*d
                        if force<a[g]: urgency-=30
                        score=urgency+min(36,val*1.5)-6*dh[i]
                        if j==g and d==1: score+=70
                        send(score,i,j,g)
        # Defend against a sustained line of attack. A single long convoy
        # can defend better than several local one-soldier transfers.
        last=self.prev
        if threats or (s-self.last_approach<28 and a[g]<self.near_peak*.82):
            horizon=10
            severity=0
            for force,d,t in threats:
                if d>14:continue
                gap=force-a[g]
                if gap>=-max(4,force*.27):
                    severity=max(severity,(116 if d<=5 else 96)+min(31,max(0,gap))-max(0,d-5)*2)
                    horizon=min(horizon,d)
                if d>12 or cnt[t]<6 or (d>=7 and s-self.arrived[t]>4):continue
                path=[t]
                cur=t
                for _ in range(min(4,d)):
                    cur=hop[cur]
                    if cur<0:break
                    path.append(cur)
                for off,j in enumerate(path):
                    if j==g:continue
                    for i in nb[j]:
                        if own[i]!=m or i==g:continue
                        f=a[i]-1
                        if f<2:continue
                        if own[j]==e and f<=a[j] and off>0:continue
                        if off==0:
                            if f>cnt[t]:
                                val=(129 if d<=6 or gap>=2 else 95)+min(30,cnt[t])-(0 if s%2==m else 15)
                            elif s%2==m and d<=5 and gap>=-2 and f>=min(7,cnt[t]*.45):
                                val=132+min(16,f)
                            else:continue
                        else:
                            if f<min(5,cnt[t]*.45):continue
                            val=81+min(24,f*.9)+(11 if own[j]==e else 0)-off*4
                            if gap>0 and d<=8:val+=30
                            if i in path and own[j]==m:val-=12
                        if last==(j,i):val-=19
                        send(val,i,j,g)
            if threats:
                relevant=sorted(((force-a[g]+max(0,8-d),force,d,t) for force,d,t in threats if 3<=d<=12 and force>=max(7,a[g]*.65) and (d<7 or s-self.arrived[t]<=5)),reverse=True)
                if relevant:
                    _,force,d,t=relevant[0]
                    line=t
                    for eta in range(1,min(d,6)):
                        line=hop[line]
                        if eta<2 or line<0 or line==g:continue
                        # Reach the predicted line before the moving stack.
                        # Capturing its occupied road denies a possible pickup.
                        dist,order=self.field([line],blocked,eta)
                        val=[-INF]*n; nxt=[-1]*n
                        val[line]=0
                        for x in order[1:]:
                            rx=dist[x]; hi=-INF;via=-1
                            for y in nb[x]:
                                if dist[y]!=rx-1:continue
                                delta=(a[y] if own[y]==m else -a[y])-1
                                estimate=val[y]+delta
                                if estimate>hi:hi,via=estimate,y
                            val[x],nxt[x]=hi,via
                            if x==g or own[x]!=m or via<0 or available[x]<3:continue
                            deliver=available[x]+hi
                            if deliver<max(4,cnt[t]*.42):continue
                            if own[via]!=m and available[x]<=a[via]:continue
                            score=(137 if force>=a[g]-1 else 106)+min(21,deliver*.48)-rx*3-eta*.6
                            if own[line]==e:score+=6
                            if last==(via,x):score-=21
                            send(score,x,via,g)
            if s-self.last_approach<28 and a[g]<self.near_peak*.82:
                severity=max(severity,84+min(17,self.near_peak*.82-a[g]))
            if severity>0:
                # Cumulative pickups available on the best friendly path home.
                pickups=[-INF]*n
                destep=[-1]*n
                pickups[g]=0
                for i in horder[1:]:
                    d=dh[i]
                    if d>min(12,horizon+1):break
                    if own[i]!=m:continue
                    mx=-INF
                    via=-1
                    for j in nb[i]:
                        if dh[j]<d and pickups[j]>mx:mx,via=pickups[j],j
                    if via<0:continue
                    pile=max(0,a[i]-1)
                    pickups[i]=mx+pile
                    destep[i]=via
                    if pile<1:continue
                    delivery=mx+pile
                    if d>horizon:continue
                    score=severity+min(35,delivery*1.4/(1+d*.18))-d*1.9
                    if delivery<=2:score-=12
                    if last==(via,i):score-=19
                    send(score,i,via,g)
        frontier=[i for i in range(n) if not blocked[i] and own[i]!=m and any(own[j]==m for j in nb[i])]
        df,_=self.field(frontier,blocked)
        # Count never-seen neighbours to value useful scouting.
        enemy_sight=any(who[i]==e for i in enemies) or king>=0
        enemy_marks=[i for i in range(n) if who[i]==e and not blocked[i] and (s-seen[i]<65 or i==king)]
        de,_=self.field([king] if king>=0 else enemy_marks,blocked) if enemy_marks or king>=0 else ([INF]*n,[])
        last=self.prev
        remain=obs['max_steps']-s
        # Flexible expansion and interception. Weak isolated tiles can take land
        # while economic centres keep accumulating.
        for i in friends:
            f=available[i]
            if not f: continue
            for j in nb[i]:
                if k[j]==1 or k[j]==-2: continue
                back=last==(j,i)
                if own[j]==m:
                    if df[j]<df[i] and f>=2:
                        score=26+min(14,f*.46)-min(18,df[j]*1.9)+min(6,a[j]*.18)
                        if de[j]<de[i] and f>=7: score+=5
                        if back: score-=26
                        if i==g or k[i]==2: score-=4
                        send(score,i,j)
                    continue
                foe=own[j]==e
                if f<=a[j]: continue
                scouts=sum(seen[x]<0 for x in self.ring[j])
                onward=sum(not blocked[x] and own[x]!=m for x in nb[j])
                # Long before a land pulse a cheap capture has time to pay back.
                score=43+min(4,onward)*1.6+scouts*(2.7 if king<0 else .5)
                if foe: score+=17+min(18,a[j]*1.5)
                if k[j]==2: score+=83 if foe else 62+city_mod.get(j,0)
                if i==g or k[i]==2:
                    score-=5 if s>25 else 2
                if f>=2 and onward: score+=2
                if de[j]<de[i] and f>=5: score+=6
                if not enemy_sight and dh[j]<INF: score+=min(9,dh[j]*.56)
                if any(own[x]==e and a[x]>f-a[j]+1 for x in nb[j]):
                    score-=min(17,f*.8)
                if f>5 and not onward: score-=8
                if remain<60: score+=12
                send(score,i,j)
        # Evaluate connected sequences of captures, so a useful transit move
        # can beat repeatedly walking a lone soldier across the interior.
        if remain>0:
            ranks=[]
            for i in friends:
                f=available[i]
                if f<2: continue
                if df[i]>7: continue
                v=min(14,f)*1.1-min(7,df[i])*3
                if de[i]<8:v+=2
                if last and last[1]==i:v+=3
                ranks.append((v,i))
            ranks.sort(reverse=True)
            depth=6 if s<180 else 5
            choose=ranks[:10]
            # A state tracks its own visited cells; a path cannot collect
            # troops from the same friendly cell more than once.
            wave=[]
            for _,i in choose:
                for j in nb[i]:
                    if blocked[j] or (own[j]!=m and available[i]<=a[j]):continue
                    wave.append((i,j,j,available[i],1<<i,0.0))
            scale=(1,.82,.67,.55,.45,.37)
            maxscores={}
            for l in range(depth):
                following=[]
                for start,first,j,power,used,value in wave:
                    ally=own[j]==m
                    rest=power+(a[j] if ally else -a[j])
                    if rest<=0:continue
                    if ally:
                        gain=1+min(6,a[j]*.31)
                        if j==g and reserve>2:gain-=13
                    else:
                        scouts=sum(seen[x]<0 for x in self.ring[j]) if l<2 else 0
                        gain=13+(6 if own[j]==e else 0)+min(4,scouts)*.50
                        if k[j]==2:gain+=15
                        if k[j]==3:gain+=100
                        if l<2 and any(own[x]==e and a[x]>rest for x in nb[j]):
                            gain-=min(10,rest*.6)
                    if l==0:
                        if last==(j,start): gain-=6
                        if start==g and s>=35:gain-=2.5
                        if k[start]==2:gain-=2
                    value+=gain*scale[l]
                    key=(start,first)
                    if value>maxscores.get(key,-1000):maxscores[key]=value
                    if l+1<depth and rest>=2:
                        mask=used|(1<<j)
                        for x in nb[j]:
                            if mask>>x&1 or blocked[x]:continue
                            if own[x]!=m and rest-1<=a[x]:continue
                            following.append((start,first,x,rest-1,mask,value))
                if len(following)>38:
                    following.sort(key=lambda z:z[5]+min(12,z[3])*.19+(3 if own[z[2]]!=m else 0),reverse=True)
                    wave=following[:38]
                else:wave=following
                if not wave:break
            for (i,j),v in maxscores.items():
                # About 67 for six neutral captures. Enemy land has double
                # value in the endgame area tie-break.
                score=34+v*.57
                if df[j]<df[i]:score+=1
                if de[j]<de[i] and available[i]>=8:score+=3
                if dh[j]<INF and not enemy_sight:score+=min(4,dh[j]*.19)
                if own[j]==m and last==(j,i):score-=11
                if own[j]!=m and remain<60:score+=9
                send(score,i,j)
        # Shortest path to a strategic target. Among equally fast routes,
        # choose the one with the lowest army requirement, including pickups.
        targets=[]
        if king>=0: targets.append((king,True))
        def city_rank(t):
            tr,tc=divmod(t,w)
            return (0 if who[t]==e else 5)+min(abs(tr-i//w)+abs(tc-i%w) for i in friends)+cnt[t]*.05
        if remain>25:
            unowned=[t for t in cities if who[t]!=m]
            if len(unowned)>4: unowned=sorted(unowned,key=city_rank)[:4]
            targets.extend((t,False) for t in unowned)
        for t,is_king in targets:
            foe=who[t]==e
            dest=cnt[t]
            if is_king and not visible[t]:
                dest+=min(24,(s-seen[t])//2)
            radius=32 if is_king else 13
            dist,order=self.field([t],blocked,radius)
            need=[INF]*n
            nxt=[-1]*n
            need[t]=dest+1
            for i in order[1:]:
                d=dist[i]
                step_need=INF
                pick=-1
                for j in nb[i]:
                    if dist[j]!=d-1: continue
                    v=need[j]
                    if v<step_need:
                        step_need,pick=v,j
                if pick<0: continue
                nxt[i]=pick
                if own[i]==m:
                    gain=a[i]-1
                    if i==g and reserve>1: gain=min(gain,available[g])-1
                    need[i]=max(1,step_need-gain)
                else:
                    toll=cnt[i] if who[i]!=-1 or k[i]==2 else 0
                    need[i]=step_need+1+toll
            for i in friends:
                d=dist[i]
                if not 0<d<=radius or not available[i]: continue
                j=nxt[i]
                if j<0: continue
                f=available[i]
                if own[j]!=m and f<=a[j]: continue
                surplus=f-need[j]
                if surplus<0:
                    # Assemble a stack without counting troops twice on its planned route.
                    if surplus>=-max(40, dest//2) and (i==g or k[i]==2 or a[i]>=6):
                        for b in nb[i]:
                            if own[b]!=m or available[b]<2 or dist[b]<d: continue
                            added=available[b]
                            after=surplus+added
                            if after<0 and added<max(3,-surplus//4): continue
                            score=(111 if is_king else 96+city_mod.get(t,0))-2.4*d+min(12,added*.28)+max(-32,min(0,after)*1.3)
                            if b==g: score-=12
                            if last==(i,b): score-=29
                            send(score,b,i,t)
                    continue
                if is_king:
                    cushion=min(13,d//2+1)
                    score=178-min(77,d*3)+min(16,surplus*.35)
                    if surplus<cushion and d>1: score-=34
                else:
                    score=(135 if foe else 105+city_mod.get(t,0))-3.2*d+min(8,surplus*.22)
                    if not foe and remain<180: score-=22
                    if not foe and s<85: score-=12
                    if not foe and d>1 and any(own[x]==e and a[x]>=f for x in nb[j]): score-=56
                if last==(j,i): score-=19
                if self.focus==t: score+=4
                send(score,i,j,t)
        # Search backwards for economical assault routes, allowing detours
        # to recruit friendly stacks. Bits mark the cells already on the path.
        strategic=[]
        if king>=0: strategic.append((king,True))
        strategic.extend((t,False) for t in sorted((t for t in cities if who[t]!=m),key=lambda t:abs(t//w-g//w)+abs(t%w-g%w))[:4])
        guesses=set()
        if king<0 and s>=65:
            unknowns=[i for i in range(n) if seen[i]<0 and k[i]==-1]
            if unknowns:
                # Enemy ownership near unexplored ground increases its priority.
                # Once few candidates remain, their value rises substantially.
                den=len(unknowns)
                def prospect(i):
                    near=min((de[j] for j in self.ring[i]),default=30) if enemy_marks else 10
                    return min(30,dh[i])*.44-min(22,near)*1.3+sum(seen[j]<0 and k[j]==-1 for j in self.ring[i])*.54
                if den<=26 or (enemy_marks and s>=85):
                    ranked=sorted(unknowns,key=prospect,reverse=True)
                    targets_guess=[]
                    for t in ranked:
                        if len(targets_guess)>=2:break
                        if all(abs(t//w-u//w)+abs(t%w-u%w)>4 for u in targets_guess):
                            targets_guess.append(t)
                    for t in targets_guess:
                        # An adjacent square sees the candidate even when the
                        # shortest direct approach crosses a fortified city.
                        candidates=[u for u in self.ring[t] if not blocked[u] and own[u]!=m and dh[u]<INF]
                        if not candidates:continue
                        q=min(candidates,key=lambda u:dh[u]+(min(20,cnt[u]) if who[u]==e else 0)-sum(seen[j]<0 and k[j]==-1 for j in self.ring[u])*.50)
                        if q not in guesses:
                            guesses.add(q)
                            strategic.append((q,False))
        # Continue a feasible march when intermediate changes leave it intact.
        if self.orders and s-self.ord_time<=12:
            route=self.orders
            t=self.ord_goal
            if len(route)>=2 and own[route[0]]==m and own[t]!=m and (t==king or t in guesses or k[t]==2):
                ii,jj=route[:2]
                power=available[ii]
                okay=True
                for pos,x in enumerate(route[1:]):
                    if pos:power-=1
                    power+=(a[x] if own[x]==m else -(cnt[x] if who[x]==e or k[x]==2 else 0))
                    if power<=0:okay=False;break
                if okay and available[ii]>0:
                    val=self.ord_val+3
                    if val>best:
                        send(val,ii,jj,t)
                        if chosen==t:
                            next_order=route
                            next_goal=t
        highest=max(a[i] for i in friends)
        for t,is_king in strategic:
            guess=t in guesses
            fort=(max(1,cnt[t]) if guess else cnt[t])+(min(14,(s-seen[t])//2) if is_king and not visible[t] else 0)
            friendly_front=min((abs(t//w-i//w)+abs(t%w-i%w) for i in owned),default=99)
            if not is_king and not guess and (friendly_front>6 or (highest<fort*.47 and s<110) or remain<30):continue
            if is_king and friendly_front>18:continue
            if guess and friendly_front>19:continue
            cap=20 if is_king or guess else 13
            states=[(t,fort+1,1<<t,(t,))]
            local_best=-1000
            for depth in range(1,cap+1):
                nodes={}
                for j,need,mask,trail in states:
                    for i in nb[j]:
                        if mask>>i&1 or blocked[i]:continue
                        if own[i]==m:
                            excess=available[i]-need
                            if excess>=0:
                                if is_king:
                                    rating=190-3.0*depth+min(18,excess*.25)
                                    if depth>1 and excess<depth*.6:rating-=25
                                elif guess:
                                    rating=(145 if den<=14 else 111 if den<=36 else 98)-depth*2.4+min(15,excess*.6)
                                    if den>36 and depth>8:rating-=9
                                else:
                                    rating=(146 if who[t]==e else 112+city_mod.get(t,0))-3.25*depth+min(9,excess*.23)
                                    if not enemy_sight and depth>6 and s<65:rating-=16
                                    if remain<150 and who[t]!=e:rating-=25
                                if t==self.focus:rating+=3
                                if last==(j,i):rating-=16
                                if depth>1 and own[j]!=m and any(own[b]==e and a[b]>available[i]-a[j]+1 for b in nb[j]):
                                    rating-=17
                                if rating>best:
                                    send(rating,i,j,t)
                                    if chosen==t and action is not None and action[:2]==(i,j):
                                        next_order=(i,)+trail
                                        next_goal=t
                                local_best=max(local_best,rating)
                            if i==g and reserve>=3:
                                nxt_need=max(1,need+reserve-a[i]+2)
                            else:nxt_need=max(1,need+1-a[i])
                        else:
                            cost=cnt[i] if who[i]==e or k[i]==2 else 0
                            nxt_need=need+cost+1
                        old=nodes.get(i)
                        if old is None or old[0]>nxt_need:
                            nodes[i]=(nxt_need,mask|1<<i,(i,)+trail)
                if not nodes:break
                if local_best>(173 if is_king else 102) and depth>=3:break
                if len(nodes)>22:
                    keys=sorted(nodes,key=lambda i:nodes[i][0]+(0 if own[i]==m else 3)+.25*(abs(i//w-g//w)+abs(i%w-g%w)))[:22]
                else:keys=nodes
                states=[(i,nodes[i][0],nodes[i][1],nodes[i][2]) for i in keys]
        # Move field armies through the enemy's position to reveal its capital.
        if king<0 and enemy_marks:
            marks=set()
            for i in enemy_marks:
                for j in self.ring[i]:
                    if seen[j]<0 and not blocked[j]: marks.add(j)
            if not marks:
                marks={i for i in enemy_marks if not (visible[i] and own[i]==m)}
            if marks:
                lead,_=self.field(sorted(marks),blocked)
                for i in friends:
                    f=available[i]
                    if f<6 or lead[i]<1 or lead[i]>=INF: continue
                    for j in nb[i]:
                        if lead[j]>=lead[i] or (own[j]!=m and f<=a[j]): continue
                        after=f+(a[j] if own[j]==m else -a[j])
                        if after<lead[j]+3: continue
                        score=60-min(16,lead[i]*.65)+min(18,after*.33)+(7 if own[j]==e else 0)
                        if i==g: score-=11
                        if last==(j,i): score-=30
                        send(score,i,j)
        # Every previously seen non-capital square is ruled out. Scouts
        # look for clusters of remaining candidates near observed enemy land.
        if king<0 and s>=22:
            scouting=[]
            if enemy_marks:
                # Enemy territory and stacks give an approximate direction,
                # including when a visible raider later leaves sight.
                near_enemy=de
            else:
                near_enemy=None
            for t in range(n):
                if seen[t]>=0 or k[t]!=-1 or dh[t]>=INF:continue
                if near_enemy is not None:
                    v=35-min(20,near_enemy[t])*2.2+min(24,dh[t])*.42
                else:
                    v=min(26,dh[t])*.52
                if t==self.focus:v+=2
                # A location that reveals several unknown tiles is more useful.
                v+=sum(seen[j]<0 and k[j]==-1 for j in self.ring[t])*.70
                scouting.append((v,t))
            if scouting:
                scouting.sort(reverse=True)
                tops=[]
                high=scouting[0][0]
                for v,t in scouting:
                    if v<high-5 or len(tops)>=6:break
                    if all(abs(t//w-z//w)+abs(t%w-z%w)>=3 for z in tops):
                        tops.append(t)
                dsc,ordsc=self.field(tops,blocked)
                gather=[-INF]*n
                direction=[-1]*n
                for i in ordsc:
                    dd=dsc[i]
                    if dd==0:
                        gather[i]=0
                        continue
                    if dd>23:break
                    mx=-INF;via=-1
                    for j in nb[i]:
                        if dsc[j]>=dd:continue
                        tower=min(9,a[j]) if own[j]==m else -min(55,cnt[j]) if who[j]==e else 0
                        value=gather[j]+tower-1
                        if value>mx:mx,via=value,j
                    gather[i],direction[i]=mx,via
                for i in friends:
                    j=direction[i]
                    if j<0 or not available[i]:continue
                    if own[j]!=m and available[i]<=a[j]:continue
                    ahead=available[i]+gather[i]
                    if ahead<1 or (available[i]<3 and own[j]!=m):continue
                    dd=dsc[i]
                    score=(84 if near_enemy is not None else 65)-min(24,dd*1.25)+min(18,max(0,ahead)*.55)
                    if own[j]==e:score+=5
                    if self.open_window>=s and enemy_marks:score+=8
                    if i==g and threats:score-=17
                    if own[j]==m and available[i]<5:score-=7
                    if any(own[x]==e and a[x]>available[i]+(a[j] if own[j]==m else -a[j])+1 for x in nb[j]):score-=20
                    if last==(j,i):score-=27
                    send(score,i,j)
        # Search forward for raids. Count only new information on each proposed
        # path, and allow a route to cross our own land to pick up a field army.
        if king<0 or s>65:
            old=self.raid
            cached=False
            if len(old)>=2 and 0<s-self.raid_at<=3:
                ii,jj=old[:2]
                if own[ii]==m and available[ii]>0 and (own[jj]==m or available[ii]>a[jj]):
                    if not (ii==g and threats):
                        send(self.raid_priority-1,ii,jj,-2)
                        cached=True
            if not cached and (s>=12 or len(owned)>=4):
                bits,rmask=self.bits,self.rmask
                unknown=likely=0
                for i in range(n):
                    if seen[i]<0 and k[i]==-1:
                        unknown|=bits[i]
                        if (enemy_marks and de[i]<=7) or (not enemy_marks and dh[i]<INF and dh[i]>(h+w)*.36):
                            likely|=bits[i]
                ringfog=[mask&unknown for mask in rmask]
                # Passive stacks often sit one or two cells behind the line.
                # Include both immediately ready sources and the best reserves.
                source_scores=[]
                for i in friends:
                    f=available[i]
                    if f<=0:continue
                    toward=(min(20,de[i]) if enemy_marks else min(16,df[i]))
                    rating=min(27,f)*.80-min(16,df[i])*1.3-toward*.45
                    if self.prev and self.prev[1]==i:rating+=4
                    if i==g and reserve>2:rating-=3
                    if f>=2:source_scores.append((rating,i))
                source_scores.sort(reverse=True)
                sources=[i for v,i in source_scores[:9]]
                if king>=0:
                    for i in sorted(friends,key=lambda i:de[i])[:2]:
                        if available[i]>1 and i not in sources:sources.append(i)
                danger=[0]*n
                for t in enemies:
                    if not visible[t]:continue
                    f=cnt[t]-1
                    for j in nb[t]:
                        if f>danger[j]:danger[j]=f
                sea=bool(enemy_marks)
                weight=(1.32 if sea else .66) if king<0 else .08
                if sea and king<0 and s>200:weight=1.66
                factors=(1.,.97,.94,.90,.86,.82,.78,.74,.70,.66,.62,.58,.54,.50)
                winning_score=-9999.
                selected=()
                # A small number of distinct landing squares survives each ply.
                # Replanning after three moves keeps the predictions short-lived.
                wave=[(0.,0.,i,available[i]+1,bits[i],0,(i,)) for i in sources]
                for dep in range(12):
                    front={}
                    gamma=factors[dep]
                    for _,val,i,army,mask,saw,path in wave:
                        first=(dep==0)
                        f=army-1
                        if f<=0:continue
                        for j in nb[i]:
                            bj=bits[j]
                            if mask&bj or k[j] in (1,-2):continue
                            ally=own[j]==m
                            enemy=who[j]==e
                            guard=a[j] if visible[j] else cnt[j] if (enemy or k[j]==2) else 0
                            left=f+(a[j] if ally else -guard)
                            if left<=0:continue
                            if ally:
                                gain=-.8+min(5.5,(a[j]-1)*.25)
                                if j==g and reserve>=3:gain-=7
                            else:
                                gain=4.0 if enemy else 2.5
                                if enemy:gain+=min(6,guard*.30)
                                if k[j]==2:
                                    gain+=(27 if enemy else 19)-min(12,guard*.17)
                                if j==king:gain+=120
                            light=ringfog[j]&~saw
                            if light:
                                gain+=weight*(nbits(light)*1.25+nbits(light&likely)*1.75)
                            if king>=0:
                                if de[j]<de[i]:gain+=2.7 if de[j]>=3 else 4
                                elif de[j]>de[i]:gain-=1.4
                            elif enemy_marks and de[i]<INF:
                                if de[j]<de[i]:gain+=1.
                            if danger[j]>=left and not ally and dep<4:
                                gain-=min(11,left*.65)*(1 if dep<2 else .60)
                            if first:
                                if self.prev==(j,i):gain-=8
                                if i==g and s>32:gain-=3 if not threats else 7
                                if k[i]==2:gain-=2
                            nv=val+gain*gamma
                            np=path+(j,)
                            rank=nv+min(24,left)*.22
                            merit=37+nv*.93
                            if king>=0 and j==king and left>dep*.5:merit=218-dep*3
                            if merit>winning_score:
                                winning_score,selected=merit,np
                            if left<=1 or j==king:continue
                            prior=front.get(j)
                            if prior is None or rank>prior[0]:
                                front[j]=(rank,nv,j,left,mask|bj,saw|light,np)
                    if not front:break
                    wave=sorted(front.values(),reverse=True)[:29]
                if selected:
                    i,j=selected[:2]
                    # The reconnaissance objective does not override an urgent
                    # defence solely because a distant region is unexplored.
                    if not (king>=0 and selected[-1]==king):
                        winning_score=min(122 if sea else 84,winning_score)
                    if self.open_window>=s and sea and king<0:winning_score+=6
                    if winning_score>best:
                        self.raid=selected
                        self.raid_at=s
                        self.raid_priority=winning_score
                    send(winning_score,i,j,-2)
        if king>=0 and visible[king]:
            adjacent=sorted(((available[i],i) for i in nb[king] if own[i]==m and available[i]>0),reverse=True)
            if len(adjacent)>=2 and adjacent[0][0]+adjacent[1][0]>a[king]+2:
                guard=max((a[j]-1 for j in nb[king] if own[j]==e),default=0)
                if sum(x[0] for x in adjacent)>a[king]+max(2,guard):
                    f,i=adjacent[0]
                    send(202,i,king,king)
        # A multi-branch collection can fund a city or a decisive attack when
        # no single marching stack can do so within the same number of moves.
        group=()
        group_target=-1;group_mode=''
        if self.group_plan and s-self.group_started<=26:
            aa,bb=self.group_plan[0];tt=self.group_goal;mode=self.group_mode
            valid=(own[aa]==m and available[aa]>0 and not blocked[bb] or
                   own[aa]==m and available[aa]>0 and bb==tt)
            if valid and own[bb]!=m and available[aa]<=a[bb]:valid=False
            if valid and mode=='scout' and king>=0:valid=False
            if valid and own[tt]==m:valid=False
            if valid and mode=='city' and who[tt]==-1 and city_mod.get(tt,0)<-18:valid=False
            if valid:
                val=self.group_value+7
                if val>best:
                    send(val,aa,bb,tt)
                    group=self.group_plan;group_target=tt;group_mode=mode
            else:self.group_plan=()
        if not group and s>=38 and (s%4==0 or (king>=0 and s%2==0)) and best<190:
            jobs=[]
            if king>=0:
                jobs.append((king,'king',cnt[king]+(min(18,(s-seen[king])//2) if not visible[king] else 0),0))
            cityjobs=[]
            for t in cities:
                if who[t]==m:continue
                mod=city_mod.get(t,0) if who[t]==-1 else 16
                if mod<=-15:continue
                near=min((dh[j] for j in nb[t]),default=INF)
                if near>=INF:continue
                cost=cnt[t]
                rating=mod-cost*.26-min(40,near)*.65
                cityjobs.append((rating,t,mod))
            for _,t,mod in sorted(cityjobs,reverse=True)[:2]:
                jobs.append((t,'city',cnt[t],mod))
            if king<0:
                candidates=list(guesses)
                if not candidates and s>=40:
                    unknown=[i for i in range(n) if seen[i]<0 and k[i]==-1 and dh[i]<INF]
                    if unknown:
                        gr,gc=divmod(g,w)
                        # The unseen region on the far side is a scouting prior.
                        # Its rank is revised as land and enemy positions appear.
                        fr=(h-1)*.50+((h-1)*.50-gr)*.61
                        fc=(w-1)*.50+((w-1)*.50-gc)*.61
                        def pri(i):
                            r,cc=divmod(i,w)
                            return .42*(abs(fr-r)+abs(fc-cc))+.58*(min(de[i],22) if enemy_marks else 0)+.13*abs(dh[i]-(h+w)*.44)
                        t=min(unknown,key=pri)
                        close=[j for j in self.ring[t] if own[j]!=m and not blocked[j] and dh[j]<INF]
                        if close:candidates=[min(close,key=lambda j:dh[j]+(a[j] if own[j]==e else 0))]
                if candidates:
                    t=min(candidates,key=lambda j:dh[j]+(cnt[j]*.22 if who[j]==e else 0))
                    jobs.append((t,'scout',max(1,cnt[t]),3 if enemy_marks else -9))
            for t,mode,fort,bonus in jobs:
                val,seq=self.formation(t,mode,fort,bonus,obs,own,a,who,cnt,available,halves,blocked,dh)
                if not seq or val<=best:continue
                aa,bb=seq[0]
                if own[aa]!=m or not available[aa] or (own[bb]!=m and available[aa]<=a[bb]):continue
                send(val,aa,bb,t)
                if action and action[:2]==(aa,bb) and chosen==t:
                    group=seq;group_target=t;group_mode=mode
        # Maintain land income while a speculative expedition is assembling.
        # A cheap flank capture is particularly valuable just before a land pulse.
        ours,other=obs['scores'][m],obs['scores'][e]
        area_diff=other['land']-ours['land']
        pressure=any(d<=4 and f>=max(4,a[g]-3) for f,d,t in threats)
        until=50-(s%50)
        if not pressure and s>=12 and best<174:
            early=s<310
            goal_rate=(.69 if s<150 else .53 if s<300 else .32)
            if eco_gap>1.4 and la<le:goal_rate+=.045
            if area_diff>6:goal_rate+=min(.15,area_diff*.004)
            elif area_diff<-20:goal_rate-=.10
            if remain<100:goal_rate=.79
            if until<=11:goal_rate+=.08
            deficit=goal_rate-self.area_rate
            if deficit>-.035 or remain<45:
                subsidy= min(140,97+max(0,deficit)*59+(8 if until<=10 else 0)+min(11,max(0,area_diff)*.22))
                if remain<65:subsidy+=14
                for i in friends:
                    f=available[i]
                    if not f:continue
                    for j in nb[i]:
                        if own[j]==m or blocked[j] or f<=a[j]:continue
                        foe=own[j]==e
                        exposed=max((a[x]-1 for x in nb[j] if own[x]==e and x!=king),default=0)
                        if exposed>f-a[j] and (not foe or f>5):continue
                        if k[j]==2 and who[j]==-1 and cnt[j]>=14:continue
                        fee=0
                        if i==g or k[i]==2:fee=10 if f<15 else 14
                        if self.group_plan and (i==self.group_plan[0][0] or j==self.group_goal):fee+=6
                        if king>=0 and de[i]<6:fee+=10
                        free=sum(k[x] not in (1,-2) and own[x]!=m and not blocked[x] for x in nb[j])
                        merit=subsidy-fee+min(3,free)*1.0+(9 if foe else 0)
                        if s<220 and seen[j]>=0:merit+=min(4,sum(seen[x]<0 for x in self.ring[j])*.7)
                        if foe:merit+=min(5,a[j]*.5)
                        if f>9 and free==0:merit-=8
                        if not foe and enemy_marks and de[j]<de[i]:merit+=2
                        if last==(j,i):merit-=8
                        send(merit,i,j)
        if not getattr(self,'opening_done',False) and king<0 and s<235 and not pressure and best<178 and remain>70:
            # Choose a forward scouting lane from visible facts. Travelling on
            # a slightly longer route can avoid a well-defended enemy square.
            cand=[i for i in range(n) if seen[i]<0 and k[i]==-1 and dh[i]<INF]
            if cand:
                gr,gc=divmod(g,w)
                tr=(h-1)*.5+((h-1)*.5-gr)*.68
                tc=(w-1)*.5+((w-1)*.5-gc)*.68
                def prob(t):
                    r1,c1=divmod(t,w)
                    v=-.57*(abs(r1-tr)+abs(c1-tc))+.16*min(30,dh[t])
                    v-=.34*max(0,dh[t]-abs(r1-gr)-abs(c1-gc)-3)
                    v+=.40*sum(seen[j]<0 and k[j]==-1 for j in self.ring[t])
                    if enemy_marks:v-=1.28*min(de[t],22)
                    if t==self.scout_target:v+=2.4
                    return v
                t=max(cand,key=prob);self.scout_target=t
                starts=[x for x in self.ring[t] if not blocked[x] and own[x]!=m]
                travel=[INF]*n;step_to=[-1]*n; q=[]
                for x in starts:travel[x]=0;heappush(q,(0,x))
                while q:
                    dd,j=heappop(q)
                    if dd!=travel[j]:continue
                    toll=(9 if own[j]==m else 11)
                    if who[j]==e:toll+=min(120,3*cnt[j]) if s-seen[j]<=15 else min(35,cnt[j])
                    toll+=min(23,opposition[j]//2)
                    val=dd+toll
                    for x in nb[j]:
                        if blocked[x] or val>=travel[x]:continue
                        travel[x]=val;step_to[x]=j;heappush(q,(val,x))
                for i in friends:
                    f=available[i];j=step_to[i]
                    if j<0 or not f or (own[j]!=m and f<=a[j]):continue
                    if i==g and f<5 and s<100:continue
                    if f<3 and travel[i]>42:continue
                    after=f+(a[j] if own[j]==m else -a[j])
                    if after<2 and travel[j]>24 and not any(seen[x]<0 for x in self.ring[j]):continue
                    cur=i;power=f+1;reach=0
                    for v in range(7):
                        y=step_to[cur]
                        if y<0:break
                        power+=-1+(a[y] if own[y]==m else -(cnt[y] if who[y]==e else 0))
                        if power<=0:break
                        reach+=1;cur=y
                    score=(145 if s<=78 else 125 if s<=126 else 105)-min(40,travel[i]*.105)
                    score+=min(14,f*.6)+min(8,reach)+min(4,max(0,power)*.15)
                    if last and last[1]==i:score+=5
                    if own[j]!=m:score+=3
                    if i==g and threats:score-=21
                    if reach<3 and step_to[cur]>=0:score-=12
                    if last==(j,i):score-=28
                    if opposition[j]>=after and f>=4:score-=16
                    if self.area_rate<.36 and own[j]==m and s>60:score-=14
                    send(score,i,j)
        if remain<=18 and not pressure and best<184:
            for i in friends:
                if not available[i]:continue
                for j in nb[i]:
                    if own[j]==m or k[j] in (1,-2) or available[i]<=a[j]:continue
                    foe=own[j]==e
                    surviving=available[i]-a[j]
                    score=(165 if foe else 147)+min(6,surviving*.18)
                    if opposition[j]>=surviving and remain>1:score-=11
                    if i==g and threats:score-=25
                    send(score,i,j)
        checked=self.secure_action(s,k,own,a,action)
        if checked!=action:
            action=checked
            chosen=-1
            group=();next_order=();self.group_plan=()
        if action is None:
            self.focus=-1
            return None
        i,j,half=action
        if group and group[0]==(i,j) and chosen==group_target:
            if group!=self.group_plan:
                self.group_started=s
                self.group_value=best
            self.group_plan=group[1:]
            self.group_goal=group_target
            self.group_mode=group_mode
        elif self.group_plan and s-self.group_started>12:
            self.group_plan=()
        if next_order and next_order[:2]==(i,j) and next_goal==chosen:
            same=self.orders==next_order
            self.orders=next_order[1:]
            self.ord_goal=next_goal
            if not same:
                self.ord_time=s
                self.ord_val=best
        else:
            self.orders=()
        self.focus=chosen
        if chosen==-2 and self.raid[:2]==(i,j):
            self.raid=self.raid[1:]
        else:
            self.raid=()
        self.prev_target=j
        self.prev_capture=own[j]!=m
        self.prev=(i,j)
        return self.result(i,j,half)

    def formation(self,t,mode,fort,bonus,obs,own,a,who,cnt,available,halves,blocked,dh):
        # Build one approach route and a short tree of friendly transfers.
        # Each included branch is moved from its leaves inward exactly once.
        nb,n,g,m=self.nb,self.n,self.home,self.me
        s=obs['step']
        radius=25 if mode=='king' else 17
        dist,order=self.field([t],blocked,radius)
        req=[INF]*n; parent=[-1]*n
        req[t]=fort+1
        for i in order[1:]:
            depth=dist[i]; val=INF; to=-1
            for j in nb[i]:
                if dist[j]!=depth-1:continue
                z=req[j]
                if z<val:val,to=z,j
            if to<0:continue
            parent[i]=to
            if own[i]==m:
                req[i]=max(1,val+1-a[i])
                if i==g and halves[i]:
                    req[i]=max(req[i],2*val-a[i]+2)
                if i==g and not available[i] and a[i]>1:req[i]+=a[i]
            else:req[i]=val+1+(cnt[i] if who[i]==1-m or self.kind[i]==2 else 0)
        roots=[]
        for i in order[1:]:
            if own[i]!=m:continue
            j=parent[i]
            if j<0 or (i==g and not available[i]):continue
            d=dist[i]
            support=sum(min(48,available[b]) for b in self.ring[i] if own[b]==m)
            if support<=1:continue
            missing=req[j]-available[i]
            # A reachable direct push is already considered by the fast planner.
            if missing<=0 and mode in ('king','city'):continue
            key=d*.95+max(0,missing-min(60,support)*.62)*.42-min(24,support)*.10
            roots.append((key,i))
        roots.sort()
        best=-INF; orders=()
        for _,i in roots[:4]:
            road=[i];cur=i
            while cur!=t and parent[cur]>=0 and len(road)<=radius:
                cur=parent[cur];road.append(cur)
            if road[-1]!=t:continue
            banned=set(road[1:])
            candidates=[i]; parents={i:-1};levels={i:0}
            for node in candidates:
                lev=levels[node]
                if lev>=5 or (node==g and node!=i and (halves[g] or not available[g])):continue
                for b in nb[node]:
                    if b in parents or b in banned or own[b]!=m:continue
                    if b==g and not available[b]:continue
                    parents[b]=node; levels[b]=lev+1;candidates.append(b)
            pool={i}; total=available[i]
            wanted=req[road[1]]
            if mode=='king':wanted+=min(14,dist[i]//2+1)
            elif mode=='scout':wanted+=min(18,5+s//70)
            else:wanted+=2
            budget=13 if mode=='king' else 8 if mode=='city' else 6
            while total<wanted and len(pool)-1<budget:
                winner=(); efficiency=0.
                spare=budget-len(pool)+1
                for b in candidates[1:]:
                    if b in pool or not available[b]:continue
                    chain=[];gain=0;node=b
                    while node not in pool:
                        chain.append(node)
                        gain+=available[node]
                        node=parents[node]
                    length=len(chain)
                    if length>spare:continue
                    weight=(min(wanted-total,gain)+.12*min(25,gain))/length
                    if weight>efficiency:
                        efficiency=weight;winner=chain
                if not winner:break
                for b in winner:pool.add(b);total+=available[b]
            if total<wanted:continue
            if i==g and halves[g]:total=available[i]+(total-available[i])//2
            if total<req[road[1]]:continue
            gathers=len(pool)-1
            duration=gathers+dist[i]
            if mode=='king':
                rating=195-duration*2.5+min(10,(total-wanted)*.15)
            elif mode=='city':
                rating=128+bonus-duration*2.8+min(5,(total-wanted)*.15)
            else:
                rating=117+bonus-duration*1.9+min(9,(total-wanted)*.3)
            if mode!='king' and gathers>=4 and s<85:rating-=10
            if rating<=best:continue
            # Move weak remote donors first. Cities have time to grow behind them.
            seq=[(b,parents[b]) for b in sorted(pool-{i},key=lambda x:(-levels[x],a[x],x))]
            seq.extend(zip(road,road[1:]))
            if not seq:continue
            best,orders=rating,tuple(seq)
        return best,orders
    def secure_action(self,s,k,o,a,act):
        # If we move first this step, the opponent moves twice before our next
        # action. Check visible captures of our capital in that exact order.
        m=self.me;e=1-m;g=self.home;nb=self.nb
        if s%2!=m:return act
        adj=nb[g]
        ring=set(adj)
        for x in adj:ring.update(nb[x])
        ring.discard(g)
        if not any(o[x]==e and a[x]>=2 for x in ring):return act
        def add_growth(x):
            return int((s+1)%2==0 and k[x] in (2,3))+int((s+1)%50==0)
        kg=add_growth(g)
        def risk():
            capital=a[g]
            worst=-INF
            for x in adj:
                if k[x] in (1,-2):continue
                if o[x]==e:
                    first=max(0,a[x]-1)
                    worst=max(worst,first-capital,first+add_growth(x)-capital-kg)
                    if first:
                        for y in adj:
                            if y!=x and o[y]==e:
                                worst=max(worst,first+max(0,a[y]+add_growth(y)-1)-capital-kg)
                for y in nb[x]:
                    if o[y]!=e or a[y]<2:continue
                    left=(a[y]-1)+(a[x] if o[x]==e else -a[x])
                    if left>0:worst=max(worst,left+add_growth(x)-1-capital-kg)
            return worst
        def try_move(action):
            if action is None:return risk()
            i,j,half=action;src=a[i];dst=a[j];who=o[j]
            moving=src//2 if half else src-1
            a[i]-=moving
            if who==m:a[j]+=moving
            elif moving>dst:o[j]=m;a[j]=moving-dst
            else:a[j]=dst-moving
            value=risk()
            a[i]=src;a[j]=dst;o[j]=who
            return value
        baseline=try_move(act)
        if baseline<=0:return act
        best=baseline; chosen=act
        idle=risk()
        if idle<best:best,chosen=idle,None
        for j in ring|{g}:
            if k[j] in (1,-2):continue
            for i in nb[j]:
                if o[i]!=m or a[i]<2:continue
                for half in ((False,True) if i==g and a[i]>2 else (False,)):
                    cand=(i,j,half);loss=try_move(cand)
                    if loss<best:
                        best,chosen=loss,cand
        return chosen

    def wide(self,obs,w,h):
        # Large boards use a bounded number of distance fields. This keeps
        # local decisions responsive when an imported board has many cities.
        n=w*h
        if n>6000:return self.extreme(obs,w,h)
        m=self.me;e=1-m;s=obs['step']
        gr,gc=obs['my_general'];g=gr*w+gc
        if not hasattr(self,'wide_nb'):
            neighbors=[]
            for i in range(n):
                r,c=divmod(i,w)
                neighbors.append(tuple(x for x,ok in ((i-w,r>0),(i+1,c+1<w),(i+w,r+1<h),(i-1,c>0)) if ok))
            self.wide_nb=neighbors
            self.wide_kind=[-1]*n;self.wide_last=[-1]*n;self.wide_count=[0]*n
        nb=self.wide_nb;k=self.wide_kind;last=self.wide_last;cnt=self.wide_count
        own=sum_rows(obs['owner']);a=sum_rows(obs['army']);vis=sum_rows(obs['visible'])
        terrain=sum_rows(obs['terrain'])
        eg=obs['enemy_general'];king=eg[0]*w+eg[1] if eg is not None else -1
        pals=[]; foes=[]; cities=[]; dark=[];block=bytearray(n)
        for i in range(n):
            if vis[i]:
                k[i]=terrain[i];last[i]=s;cnt[i]=a[i]
            elif last[i]<0:k[i]=terrain[i]
            if k[i] in (1,-2) or (k[i]==2 and own[i]==-1 and cnt[i]>=5):block[i]=1
            if own[i]==m and a[i]>=2:pals.append(i)
            if own[i]==e:foes.append(i)
            if k[i]==2 and own[i]!=m:cities.append(i)
            if k[i]==-1 and last[i]<0:dark.append(i)
        if not pals:return None
        def field(starts,rad):
            dist=[INF]*n; queue=list(starts)
            for x in queue:dist[x]=0
            for x in queue:
                v=dist[x]+1
                if v>rad:break
                for y in nb[x]:
                    if not block[y] and dist[y]==INF:dist[y]=v;queue.append(y)
            return dist,queue
        def answer(i,j,half=False):
            self.prev=(i,j)
            r,c=divmod(i,w)
            direction='R' if j==i+1 and j//w==r else 'L' if j==i-1 and j//w==r else 'U' if j<i else 'D'
            return (r,c,direction,True) if half else (r,c,direction)
        if king>=0 and vis[king]:
            for i in nb[king]:
                if own[i]==m and a[i]-1>a[king]:return answer(i,king)
        hd,_=field([g],13)
        hold=max((max(0,a[x]-hd[x])*max(.30,1.-.057*hd[x]) for x in foes if hd[x]<=12),default=0)
        f=[0]*n;half=bytearray(n)
        for i in pals:f[i]=a[i]-1
        if hold>=2:
            if a[g]-a[g]//2>=hold:f[g]=a[g]//2;half[g]=1
            else:f[g]=0
        best=-INF;act=None
        def send(v,i,j):
            nonlocal best,act
            if self.prev==(j,i):v-=10
            if v>best:best=v;act=(i,j)
        front=set()
        for i in pals:
            if f[i]<=0:continue
            for j in nb[i]:
                if k[j] in (1,-2):continue
                if own[j]!=m:
                    if not block[j]:front.add(j)
                    if f[i]<=a[j]:continue
                    v=47+(16 if own[j]==e else 0)+(70 if k[j]==2 else 0)+min(8,a[j]*.5)
                    if any(last[z]<0 for z in nb[j]):v+=3
                    send(v,i,j)
                elif i!=g and hold>=a[g]-1 and hd[j]<hd[i] and hd[i]<=9:
                    send(108+min(40,f[i])-4*hd[i],i,j)
        targets=[]
        if king>=0:targets.append((king,175))
        if cities:
            cities.sort(key=lambda t:(0 if own[t]==e else 8)+cnt[t]*.24+abs(t//w-gr)*.45+abs(t%w-gc)*.45)
            targets.append((cities[0],111))
        if king<0 and dark:
            if foes:
                x=max(foes,key=lambda j:abs(j//w-gr)+abs(j%w-gc))
                tr,tc=divmod(x,w)
            else:tr,tc=(h-1)*.78-gr*.56,(w-1)*.78-gc*.56
            t=min(dark,key=lambda j:abs(j//w-tr)+abs(j%w-tc)-min(25,abs(j//w-gr)+abs(j%w-gc))*.22)
            targets.append((t,77))
        for t,base in targets:
            dist,queue=field([t],52 if t==king else 32)
            req=[INF]*n; req[t]=1+(cnt[t] if k[t] in (2,3) else 0)
            for i in queue[1:]:
                d=dist[i];cost=INF;to=-1
                for j in nb[i]:
                    if dist[j]<d and req[j]<cost:cost,to=req[j],j
                if to<0:continue
                if own[i]==m:
                    req[i]=max(1,cost+1-a[i])
                    if f[i]>0 and (own[to]==m or f[i]>a[to]) and (f[i]>=cost or base==77):
                        score=base-d*1.6+min(14,max(0,f[i]-cost)*.4)
                        if base==77 and f[i]<3:score-=15
                        send(score,i,to)
                else:req[i]=cost+1+(cnt[i] if own[i]==e or k[i]==2 else 0)
        if front:
            fd,_=field(front,14)
            for i in pals:
                if f[i]<2 or fd[i]<=1 or fd[i]>=INF:continue
                for j in nb[i]:
                    if own[j]==m and fd[j]<fd[i]:send(36+min(13,f[i]*.5)-fd[i],i,j)
        return answer(act[0],act[1],bool(half[act[0]])) if act else None

    def extreme(self,obs,w,h):
        # Avoid allocating board-sized search structures on exceptionally large
        # inputs. Revisit known sources and scan a different strip each step.
        m=self.me;s=obs['step'];n=w*h;g=tuple(obs['my_general']);king=obs['enemy_general']
        o,a,k=obs['owner'],obs['army'],obs['terrain']
        if not hasattr(self,'large_sources'):self.large_sources={g}
        known=self.large_sources
        for p in range(s*503%n,min(n,s*503%n+503)):
            r,c=divmod(p,w)
            if o[r][c]==m:known.add((r,c))
        for center in ([g,tuple(king)] if king else [g]):
            rr,cc=center
            for r,c in ((rr-1,cc),(rr+1,cc),(rr,cc-1),(rr,cc+1)):
                if 0<=r<h and 0<=c<w and o[r][c]==m:known.add((r,c))
        sources=list(known)
        if len(sources)>512:
            start=(s*257)%len(sources)
            sources=(sources+sources)[start:start+510]+[g]
            if self.prev and isinstance(self.prev[0],tuple):sources.append(self.prev[1])
        if king:
            kr,kc=king
            sources.extend((r,c) for r,c in ((kr-1,kc),(kr+1,kc),(kr,kc-1),(kr,kc+1)) if 0<=r<h and 0<=c<w and o[r][c]==m)
        if len(known)>2400:
            self.large_sources=known=set(sources)
        gr,gc=g;best=-INF;mv=None
        orient=king or (h-1-gr,w-1-gc)
        for r,c in sources:
            if o[r][c]!=m:known.discard((r,c));continue
            if a[r][c]<2:continue
            power=a[r][c]-1
            for rr,cc,d in ((r-1,c,'U'),(r,c+1,'R'),(r+1,c,'D'),(r,c-1,'L')):
                if not (0<=rr<h and 0<=cc<w) or k[rr][cc] in (1,-2):continue
                ally=o[rr][cc]==m
                if not ally and power<=a[rr][cc]:continue
                if king and (rr,cc)==tuple(king):return (r,c,d)
                v=12 if ally else 43+(16 if o[rr][cc]==1-m else 0)+(68 if k[rr][cc]==2 else 0)
                old=abs(r-orient[0])+abs(c-orient[1])
                nd=abs(rr-orient[0])+abs(cc-orient[1])
                v+=(old-nd)*(8 if king else 4)+min(12,power*.35)
                if ally:v+=min(16,a[rr][cc]*.45)
                if (rr,cc)==g and any(0<=gr+x<h and 0<=gc+y<w and o[gr+x][gc+y]==1-m and a[gr+x][gc+y]>=a[gr][gc] for x,y in ((1,0),(-1,0),(0,1),(0,-1))):v+=100
                if self.prev==((rr,cc),(r,c)):v-=31
                if v>best:best=v;mv=(r,c,d);dest=(rr,cc)
        if mv:
            known.add(dest);self.prev=(mv[:2],dest)
        return mv

    def result(self,i,j,half):
        r,c=divmod(i,self.w)
        return (r,c,self.di[i][j],True) if half else (r,c,self.di[i][j])


def sum_rows(rows):
    return [v for row in rows for v in row]


try:
    nbits=int.bit_count
except AttributeError:
    def nbits(x):
        return bin(x).count('1')


class ScoutOpening:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.n = 0
        self.prev = None
        self.focus = -1
        self.last_approach = -1000
        self.near_peak = 0

    def setup(self, h, w, gr, gc):
        self.h, self.w, self.n = h, w, h*w
        self.home = gr*w+gc
        self.nb, self.di = [], []
        self.ring = []
        for i in range(self.n):
            r,c = divmod(i,w)
            ns = []
            ds = {}
            for j,d,ok in ((i-w,'U',r>0),(i+1,'R',c+1<w),(i+w,'D',r+1<h),(i-1,'L',c>0)):
                if ok:
                    ns.append(j)
                    ds[j]=d
            self.nb.append(tuple(ns))
            self.di.append(ds)
            self.ring.append(tuple(rr*w+cc for rr in range(max(0,r-1),min(h,r+2)) for cc in range(max(0,c-1),min(w,c+2))))
        self.kind = [-1]*self.n
        self.seen = [-1]*self.n
        self.who = [-1]*self.n
        self.count = [0]*self.n

    def field(self, starts, blocked, limit=10000):
        d = [INF]*self.n
        q = list(starts)
        for i in q:
            d[i]=0
        for i in q:
            v=d[i]+1
            if v>limit: break
            for j in self.nb[i]:
                if d[j]==INF and not blocked[j]:
                    d[j]=v
                    q.append(j)
        return d,q

    def move(self, obs):
        w,h = obs['width'],obs['height']
        if self.n==0: self.setup(h,w,*obs['my_general'])
        n,nb,g = self.n,self.nb,self.home
        m,e=self.me,1-self.me
        s=obs['step']
        visible=sum_rows(obs['visible'])
        own=sum_rows(obs['owner'])
        a=sum_rows(obs['army'])
        terrain=sum_rows(obs['terrain'])
        k,seen,who,cnt=self.kind,self.seen,self.who,self.count
        eg=obs['enemy_general']
        king=eg[0]*w+eg[1] if eg is not None else -1
        cities=[]
        friends=[]
        enemies=[]
        owned=[]
        blocked=bytearray(n)
        for i in range(n):
            if visible[i]:
                k[i]=terrain[i]
                seen[i]=s
                who[i]=own[i]
                cnt[i]=a[i]
            elif seen[i]<0:
                k[i]=terrain[i]
            if k[i]==1 or k[i]==-2 or (k[i]==2 and who[i]==-1 and cnt[i]>=5):
                blocked[i]=1
            if k[i]==2:
                cities.append(i)
            if own[i]==m:
                owned.append(i)
                if a[i]>=2: friends.append(i)
            elif own[i]==e or (who[i]==e and s-seen[i]<=5 and cnt[i]>3):
                enemies.append(i)
        if king<0 and s<28 and len(owned)==1 and not enemies and not any(cnt[t]<=8 for t in cities):
            return None
        if not friends: return None
        self.blocked=blocked
        best=-100000
        action=None
        chosen=-1
        def offer(score,i,j,half=False,goal=-1):
            nonlocal best,action,chosen
            if score>best:
                best=score
                action=(i,j,half)
                chosen=goal
        dh,horder=self.field([g],blocked)
        # Project the enemy's strongest short march. Crossing friendly enemy
        # territory can increase the marching stack even without city income.
        arrival=[-INF]*n
        hop=[-1]*n
        arrival[g]=0
        for i in horder[1:]:
            if dh[i]>16:break
            mx=-INF
            via=-1
            for j in nb[i]:
                if dh[j]>=dh[i]:continue
                if j==g:take=-1
                elif who[j]==e:take=min(cnt[j],80)-1
                elif own[j]==m:take=-1-a[j]
                else:take=-1
                v=arrival[j]+take
                if v>mx:mx,via=v,j
            arrival[i],hop[i]=mx,via
        threats=[]
        reserve=0
        for i in enemies:
            d=dh[i]
            if not (1<=d<=16) or cnt[i]<3:continue
            force=max(0,cnt[i]+arrival[i]-(d-1)//2)
            if force<=1:continue
            if i==king and d>6:force=max(1,force-d//2)
            factor=1. if d<=5 else max(.33,1-(d-5)*.075)
            reserve=max(reserve,int(force*factor))
            threats.append((force,d,i))
        if threats:
            close=max((min(95,max(0,f)) for f,d,i in threats if d<=9),default=0)
            if close>=6:
                if s-self.last_approach>48: self.near_peak=0
                self.near_peak=max(self.near_peak*.98,close)
                self.last_approach=s
        if s-self.last_approach<55:
            reserve=max(reserve,int(self.near_peak*max(.25,1-(s-self.last_approach)/70)))
        if s>=80 and s-self.last_approach<90:
            reserve=max(reserve,min(18,4+s//40))
        available=[0]*n
        halves=bytearray(n)
        for i in friends:
            available[i]=a[i]-1
        if reserve>1 and a[g]>=2:
            if a[g]-a[g]//2>=reserve:
                available[g]=a[g]//2
                halves[g]=1
            else:
                available[g]=0
        def send(score,i,j,goal=-1):
            if available[i]>0:
                offer(score,i,j,bool(halves[i]),goal)
        if king>=0:
            for i in nb[king]:
                if own[i]==m and a[i]-1>a[king] and visible[king]:
                    # Winning attack dominates a reserve requirement.
                    return self.result(i,king,False)
        if threats:
            for force,d,t in threats:
                if force<a[g]-2 or d>8: continue
                for i in nb[t]:
                    if own[i]==m and a[i]-1>cnt[t] and visible[t]:
                        offer(221-5*d+min(20,force),i,t)
                for i in friends:
                    if i==g or dh[i]>min(8,d+1): continue
                    for j in nb[i]:
                        if dh[j]>=dh[i] or own[j]!=m: continue
                        val=a[i]-dh[i]
                        if val<=0: continue
                        urgency=(168 if d<=3 else 106)-5*d
                        if force<a[g]: urgency-=30
                        score=urgency+min(36,val*1.5)-6*dh[i]
                        if j==g and d==1: score+=70
                        send(score,i,j,g)
        # Defend against a sustained line of attack. A single long convoy
        # can defend better than several local one-soldier transfers.
        last=self.prev
        if threats or (s-self.last_approach<28 and a[g]<self.near_peak*.82):
            horizon=10
            severity=0
            for force,d,t in threats:
                if d>14:continue
                gap=force-a[g]
                if gap>=-max(4,force*.27):
                    severity=max(severity,(116 if d<=5 else 96)+min(31,max(0,gap))-max(0,d-5)*2)
                    horizon=min(horizon,d)
                if d>12 or cnt[t]<6:continue
                path=[t]
                cur=t
                for _ in range(min(4,d)):
                    cur=hop[cur]
                    if cur<0:break
                    path.append(cur)
                for off,j in enumerate(path):
                    if j==g:continue
                    for i in nb[j]:
                        if own[i]!=m or i==g:continue
                        f=a[i]-1
                        if f<2:continue
                        if own[j]==e and f<=a[j] and off>0:continue
                        if off==0:
                            if f>cnt[t]:
                                val=132+min(30,cnt[t])-(0 if s%2==m else 15)
                            elif s%2==m and d<=5 and gap>=-2 and f>=min(7,cnt[t]*.45):
                                val=132+min(16,f)
                            else:continue
                        else:
                            if f<min(5,cnt[t]*.45):continue
                            val=81+min(24,f*.9)+(11 if own[j]==e else 0)-off*4
                            if gap>0 and d<=8:val+=30
                            if i in path and own[j]==m:val-=12
                        if last==(j,i):val-=19
                        send(val,i,j,g)
            if s-self.last_approach<28 and a[g]<self.near_peak*.82:
                severity=max(severity,84+min(17,self.near_peak*.82-a[g]))
            if severity>0:
                # Cumulative pickups available on the best friendly path home.
                pickups=[-INF]*n
                destep=[-1]*n
                pickups[g]=0
                for i in horder[1:]:
                    d=dh[i]
                    if d>min(12,horizon+1):break
                    if own[i]!=m:continue
                    mx=-INF
                    via=-1
                    for j in nb[i]:
                        if dh[j]<d and pickups[j]>mx:mx,via=pickups[j],j
                    if via<0:continue
                    pile=max(0,a[i]-1)
                    pickups[i]=mx+pile
                    destep[i]=via
                    if pile<1:continue
                    delivery=mx+pile
                    if d>horizon:continue
                    score=severity+min(35,delivery*1.4/(1+d*.18))-d*1.9
                    if delivery<=2:score-=12
                    if last==(via,i):score-=19
                    send(score,i,via,g)
        frontier=[i for i in range(n) if not blocked[i] and own[i]!=m and any(own[j]==m for j in nb[i])]
        df,_=self.field(frontier,blocked)
        # Count never-seen neighbours to value useful scouting.
        enemy_sight=any(who[i]==e for i in enemies) or king>=0
        enemy_marks=[i for i in range(n) if who[i]==e and not blocked[i] and (s-seen[i]<65 or i==king)]
        de,_=self.field([king] if king>=0 else enemy_marks,blocked) if enemy_marks or king>=0 else ([INF]*n,[])
        last=self.prev
        remain=obs['max_steps']-s
        # Flexible expansion and interception. Weak isolated tiles can take land
        # while economic centres keep accumulating.
        for i in friends:
            f=available[i]
            if not f: continue
            for j in nb[i]:
                if k[j]==1 or k[j]==-2: continue
                back=last==(j,i)
                if own[j]==m:
                    if df[j]<df[i] and f>=2:
                        score=26+min(14,f*.46)-min(18,df[j]*1.9)+min(6,a[j]*.18)
                        if de[j]<de[i] and f>=7: score+=5
                        if back: score-=26
                        if i==g or k[i]==2: score-=4
                        send(score,i,j)
                    continue
                foe=own[j]==e
                if f<=a[j]: continue
                scouts=sum(seen[x]<0 for x in self.ring[j])
                onward=sum(not blocked[x] and own[x]!=m for x in nb[j])
                # Long before a land pulse a cheap capture has time to pay back.
                score=43+min(4,onward)*1.6+scouts*(2.7 if king<0 else .5)
                if foe: score+=17+min(18,a[j]*1.5)
                if k[j]==2: score+=83 if foe else 62
                if i==g or k[i]==2:
                    score-=5 if s>25 else 2
                if f>=2 and onward: score+=2
                if de[j]<de[i] and f>=5: score+=6
                if not enemy_sight and dh[j]<INF: score+=min(9,dh[j]*.56)
                if any(own[x]==e and a[x]>f-a[j]+1 for x in nb[j]):
                    score-=min(17,f*.8)
                if f>5 and not onward: score-=8
                if remain<60: score+=12
                send(score,i,j)
        # Evaluate connected sequences of captures, so a useful transit move
        # can beat repeatedly walking a lone soldier across the interior.
        if remain>0:
            ranks=[]
            for i in friends:
                f=available[i]
                if f<2: continue
                if df[i]>7: continue
                v=min(14,f)*1.1-min(7,df[i])*3
                if de[i]<8:v+=2
                if last and last[1]==i:v+=3
                ranks.append((v,i))
            ranks.sort(reverse=True)
            depth=6 if s<180 else 5
            choose=ranks[:10]
            # A state tracks its own visited cells; a path cannot collect
            # troops from the same friendly cell more than once.
            wave=[]
            for _,i in choose:
                for j in nb[i]:
                    if blocked[j] or (own[j]!=m and available[i]<=a[j]):continue
                    wave.append((i,j,j,available[i],1<<i,0.0))
            scale=(1,.82,.67,.55,.45,.37)
            maxscores={}
            for l in range(depth):
                following=[]
                for start,first,j,power,used,value in wave:
                    ally=own[j]==m
                    rest=power+(a[j] if ally else -a[j])
                    if rest<=0:continue
                    if ally:
                        gain=1+min(6,a[j]*.31)
                        if j==g and reserve>2:gain-=13
                    else:
                        scouts=sum(seen[x]<0 for x in self.ring[j]) if l<2 else 0
                        gain=13+(6 if own[j]==e else 0)+min(4,scouts)*.50
                        if k[j]==2:gain+=15
                        if k[j]==3:gain+=100
                        if l<2 and any(own[x]==e and a[x]>rest for x in nb[j]):
                            gain-=min(10,rest*.6)
                    if l==0:
                        if last==(j,start): gain-=6
                        if start==g and s>=35:gain-=2.5
                        if k[start]==2:gain-=2
                    value+=gain*scale[l]
                    key=(start,first)
                    if value>maxscores.get(key,-1000):maxscores[key]=value
                    if l+1<depth and rest>=2:
                        mask=used|(1<<j)
                        for x in nb[j]:
                            if mask>>x&1 or blocked[x]:continue
                            if own[x]!=m and rest-1<=a[x]:continue
                            following.append((start,first,x,rest-1,mask,value))
                if len(following)>38:
                    following.sort(key=lambda z:z[5]+min(12,z[3])*.19+(3 if own[z[2]]!=m else 0),reverse=True)
                    wave=following[:38]
                else:wave=following
                if not wave:break
            for (i,j),v in maxscores.items():
                # About 67 for six neutral captures. Enemy land has double
                # value in the endgame area tie-break.
                score=34+v*.57
                if df[j]<df[i]:score+=1
                if de[j]<de[i] and available[i]>=8:score+=3
                if dh[j]<INF and not enemy_sight:score+=min(4,dh[j]*.19)
                if own[j]==m and last==(j,i):score-=11
                if own[j]!=m and remain<60:score+=9
                send(score,i,j)
        # Shortest path to a strategic target. Among equally fast routes,
        # choose the one with the lowest army requirement, including pickups.
        targets=[]
        if king>=0: targets.append((king,True))
        def city_rank(t):
            tr,tc=divmod(t,w)
            return (0 if who[t]==e else 5)+min(abs(tr-i//w)+abs(tc-i%w) for i in friends)+cnt[t]*.05
        if remain>25:
            unowned=[t for t in cities if who[t]!=m]
            if len(unowned)>4: unowned=sorted(unowned,key=city_rank)[:4]
            targets.extend((t,False) for t in unowned)
        for t,is_king in targets:
            foe=who[t]==e
            dest=cnt[t]
            if is_king and not visible[t]:
                dest+=min(24,(s-seen[t])//2)
            radius=32 if is_king else 13
            dist,order=self.field([t],blocked,radius)
            need=[INF]*n
            nxt=[-1]*n
            need[t]=dest+1
            for i in order[1:]:
                d=dist[i]
                step_need=INF
                pick=-1
                for j in nb[i]:
                    if dist[j]!=d-1: continue
                    v=need[j]
                    if v<step_need:
                        step_need,pick=v,j
                if pick<0: continue
                nxt[i]=pick
                if own[i]==m:
                    gain=a[i]-1
                    if i==g and reserve>1: gain=min(gain,available[g])-1
                    need[i]=max(1,step_need-gain)
                else:
                    toll=cnt[i] if who[i]!=-1 or k[i]==2 else 0
                    need[i]=step_need+1+toll
            for i in friends:
                d=dist[i]
                if not 0<d<=radius or not available[i]: continue
                j=nxt[i]
                if j<0: continue
                f=available[i]
                if own[j]!=m and f<=a[j]: continue
                surplus=f-need[j]
                if surplus<0:
                    # Assemble a stack without counting troops twice on its planned route.
                    if surplus>=-max(40, dest//2) and (i==g or k[i]==2 or a[i]>=6):
                        for b in nb[i]:
                            if own[b]!=m or available[b]<2 or dist[b]<d: continue
                            added=available[b]
                            after=surplus+added
                            if after<0 and added<max(3,-surplus//4): continue
                            score=(111 if is_king else 96)-2.4*d+min(12,added*.28)+max(-32,min(0,after)*1.3)
                            if b==g: score-=12
                            if last==(i,b): score-=29
                            send(score,b,i,t)
                    continue
                if is_king:
                    cushion=min(13,d//2+1)
                    score=178-min(77,d*3)+min(16,surplus*.35)
                    if surplus<cushion and d>1: score-=34
                else:
                    score=(135 if foe else 105)-3.2*d+min(8,surplus*.22)
                    if not foe and remain<180: score-=22
                    if not foe and s<85: score-=12
                    if not foe and d>1 and any(own[x]==e and a[x]>=f for x in nb[j]): score-=56
                if last==(j,i): score-=19
                if self.focus==t: score+=4
                send(score,i,j,t)
        # Search backwards for economical assault routes, allowing detours
        # to recruit friendly stacks. Bits mark the cells already on the path.
        strategic=[]
        if king>=0: strategic.append((king,True))
        strategic.extend((t,False) for t in sorted((t for t in cities if who[t]!=m),key=lambda t:abs(t//w-g//w)+abs(t%w-g%w))[:4])
        highest=max(a[i] for i in friends)
        for t,is_king in strategic:
            fort=cnt[t]+(min(14,(s-seen[t])//2) if is_king and not visible[t] else 0)
            friendly_front=min((abs(t//w-i//w)+abs(t%w-i%w) for i in owned),default=99)
            if not is_king and (friendly_front>6 or (highest<fort*.47 and s<110) or remain<30):continue
            if is_king and friendly_front>18:continue
            cap=18 if is_king else 12
            states=[(t,fort+1,1<<t)]
            local_best=-1000
            for depth in range(1,cap+1):
                nodes={}
                for j,need,mask in states:
                    for i in nb[j]:
                        if mask>>i&1 or blocked[i]:continue
                        if own[i]==m:
                            excess=available[i]-need
                            if excess>=0:
                                if is_king:
                                    rating=190-3.0*depth+min(18,excess*.25)
                                    if depth>1 and excess<depth*.6:rating-=25
                                else:
                                    rating=(146 if who[t]==e else 112)-3.25*depth+min(9,excess*.23)
                                    if not enemy_sight and depth>6 and s<65:rating-=16
                                    if remain<150 and who[t]!=e:rating-=25
                                if t==self.focus:rating+=3
                                if last==(j,i):rating-=16
                                if depth>1 and own[j]!=m and any(own[b]==e and a[b]>available[i]-a[j]+1 for b in nb[j]):
                                    rating-=17
                                send(rating,i,j,t)
                                local_best=max(local_best,rating)
                            if i==g and reserve>=3:
                                nxt_need=max(1,need+reserve-a[i]+2)
                            else:nxt_need=max(1,need+1-a[i])
                        else:
                            cost=cnt[i] if who[i]==e or k[i]==2 else 0
                            nxt_need=need+cost+1
                        old=nodes.get(i)
                        if old is None or old[0]>nxt_need:
                            nodes[i]=(nxt_need,mask|1<<i)
                if not nodes:break
                if local_best>(173 if is_king else 102) and depth>=3:break
                if len(nodes)>22:
                    keys=sorted(nodes,key=lambda i:nodes[i][0]+(0 if own[i]==m else 3)+.25*(abs(i//w-g//w)+abs(i%w-g%w)))[:22]
                else:keys=nodes
                states=[(i,nodes[i][0],nodes[i][1]) for i in keys]
        # Move field armies through the enemy's position to reveal its capital.
        if king<0 and enemy_marks:
            marks=set()
            for i in enemy_marks:
                for j in self.ring[i]:
                    if seen[j]<0 and not blocked[j]: marks.add(j)
            if not marks:
                marks={i for i in enemy_marks if not (visible[i] and own[i]==m)}
            if marks:
                lead,_=self.field(sorted(marks),blocked)
                for i in friends:
                    f=available[i]
                    if f<6 or lead[i]<1 or lead[i]>=INF: continue
                    for j in nb[i]:
                        if lead[j]>=lead[i] or (own[j]!=m and f<=a[j]): continue
                        after=f+(a[j] if own[j]==m else -a[j])
                        if after<lead[j]+3: continue
                        score=60-min(16,lead[i]*.65)+min(18,after*.33)+(7 if own[j]==e else 0)
                        if i==g: score-=11
                        if last==(j,i): score-=30
                        send(score,i,j)
        # Every previously seen non-capital square is ruled out. Scouts
        # look for clusters of remaining candidates near observed enemy land.
        if king<0 and s>=22:
            scouting=[]
            if enemy_marks:
                # Enemy territory and stacks give an approximate direction,
                # including when a visible raider later leaves sight.
                near_enemy=de
            else:
                near_enemy=None
            for t in range(n):
                if seen[t]>=0 or k[t]!=-1 or dh[t]>=INF:continue
                if near_enemy is not None:
                    v=35-min(20,near_enemy[t])*2.2+min(24,dh[t])*.42
                else:
                    v=min(26,dh[t])*.52
                if t==self.focus:v+=2
                # A location that reveals several unknown tiles is more useful.
                v+=sum(seen[j]<0 and k[j]==-1 for j in self.ring[t])*.70
                scouting.append((v,t))
            if scouting:
                scouting.sort(reverse=True)
                tops=[]
                high=scouting[0][0]
                for v,t in scouting:
                    if v<high-5 or len(tops)>=6:break
                    if all(abs(t//w-z//w)+abs(t%w-z%w)>=3 for z in tops):
                        tops.append(t)
                dsc,ordsc=self.field(tops,blocked)
                gather=[-INF]*n
                direction=[-1]*n
                for i in ordsc:
                    dd=dsc[i]
                    if dd==0:
                        gather[i]=0
                        continue
                    if dd>23:break
                    mx=-INF;via=-1
                    for j in nb[i]:
                        if dsc[j]>=dd:continue
                        tower=min(9,a[j]) if own[j]==m else -min(55,cnt[j]) if who[j]==e else 0
                        value=gather[j]+tower-1
                        if value>mx:mx,via=value,j
                    gather[i],direction[i]=mx,via
                for i in friends:
                    j=direction[i]
                    if j<0 or not available[i]:continue
                    if own[j]!=m and available[i]<=a[j]:continue
                    ahead=available[i]+gather[i]
                    if ahead<1 or (available[i]<3 and own[j]!=m):continue
                    dd=dsc[i]
                    score=(84 if near_enemy is not None else 65)-min(24,dd*1.25)+min(18,max(0,ahead)*.55)
                    if own[j]==e:score+=5
                    if i==g and threats:score-=17
                    if own[j]==m and available[i]<5:score-=7
                    if any(own[x]==e and a[x]>available[i]+(a[j] if own[j]==m else -a[j])+1 for x in nb[j]):score-=20
                    if last==(j,i):score-=27
                    send(score,i,j)
        if s<300 and king<0 and not any(d<=4 and force>=max(4,a[g]-1) for force,d,t in threats):
            poss=[i for i in range(n) if seen[i]<0 and k[i]==-1 and dh[i]<INF]
            if poss:
                gr,gc=divmod(g,w)
                ur=(h-1)*.5+((h-1)*.5-gr)*.66
                uc=(w-1)*.5+((w-1)*.5-gc)*.66
                def value(t):
                    r1,c1=divmod(t,w)
                    val=-.62*(abs(r1-ur)+abs(c1-uc))+.16*min(dh[t],30)
                    val+=.40*sum(seen[j]<0 for j in self.ring[t])
                    if enemy_marks:val-=1.3*min(de[t],22)
                    if getattr(self,'rush_to',-1)==t:val+=2.3
                    return val
                dest=max(poss,key=value);self.rush_to=dest
                close=[j for j in self.ring[dest] if own[j]!=m and not blocked[j]]
                travel,order=self.field(close,blocked)
                gain=[0]*n;nextstep=[-1]*n
                for i in order:
                    dd=travel[i]
                    if dd==0:continue
                    if dd>40:break
                    hi=-INF
                    for j in nb[i]:
                        if travel[j]>=dd:continue
                        val=gain[j]-1+(min(22,a[j]) if own[j]==m else -min(38,cnt[j]) if who[j]==e else 0)
                        if val>hi:hi=val;nextstep[i]=j
                    gain[i]=hi
                for i in friends:
                    j=nextstep[i];f=available[i]
                    if j<0 or not f or (own[j]!=m and f<=a[j]):continue
                    if f<3 and travel[i]>3:continue
                    if i==g and f<6 and s<95:continue
                    after=f+(a[j] if own[j]==m else -a[j])
                    score=111-min(38,travel[i]*1.38)+min(23,f*.73)+min(9,max(-14,gain[i]+f)*.42)
                    if i==g and threats:score-=17
                    if own[j]==e:score+=5
                    if own[j]!=m:score+=4
                    if any(own[x]==e and a[x]>after+2 for x in nb[j]):score-=24
                    if last and last[1]==i:score+=7
                    if last==(j,i):score-=28
                    send(score,i,j)
        if action is None:
            self.focus=-1
            return None
        i,j,half=action
        self.focus=chosen
        self.prev=(i,j)
        return self.result(i,j,half)

    def result(self,i,j,half):
        r,c=divmod(i,self.w)
        return (r,c,self.di[i][j],True) if half else (r,c,self.di[i][j])



class Bot:
    def __init__(self,player_id,seed):
        self.player=player_id
        self.seed=seed
        self.main=MainBot(player_id,seed)
        self.scout=None
        self.choice=None
        self.exposed=False

    def move(self,obs):
        s=obs['step'];h,w=obs['height'],obs['width']
        if h*w>1344:return self.main.move(obs)
        if self.choice is None and s>=12:
            self.choice=bool(s<=18 and min(h,w)>9 and obs['scores'][1-self.player]['land']<=2 and obs['enemy_general'] is None)
            if self.choice:self.scout=ScoutOpening(self.player,self.seed)
        if self.choice:
            r,c=obs['my_general']
            self.exposed=self.exposed or any(obs['owner'][rr][cc]==1-self.player for rr in range(max(0,r-1),min(h,r+2)) for cc in range(max(0,c-1),min(w,c+2)))
            foe=obs['scores'][1-self.player]
            done=s>=148 or (s>=70 and obs['enemy_general'] is not None) or (s>=54 and foe['land']<6)
            if not done:return self.scout.move(obs)
            p,q=self.main,self.scout
            if not p.n:p.setup(h,w,r,c)
            if q is not None and q.n:
                p.kind,p.seen,p.who,p.count=q.kind,q.seen,q.who,q.count
                p.prev=q.prev;p.last_approach=q.last_approach;p.near_peak=q.near_peak
            # The public-score observations may be many turns apart here.
            # Resume per-turn production estimates with a fresh baseline.
            p.last_public=None
            p.enemy_income.clear()
            p.open_window=-1000
            p.prev_target=-1
            if q is not None and q.n:
                for idx,owner in enumerate(p.who):
                    if owner==1-self.player and p.seen[idx]>=s-1:p.arrived[idx]=s-1
            p.home_revealed=p.home_revealed or self.exposed
            p.opening_done=True;p.opening_fixed=True;p.expect_charge=False
            p.start_release=0
            self.choice=False
            self.scout=None
        return self.main.move(obs)
