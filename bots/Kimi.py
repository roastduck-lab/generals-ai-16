# -*- coding: utf-8 -*-
"""Kimi: remembered-terrain BFS, economic expansion and selective general defense."""
from collections import deque
DIRS={'U':(-1,0),'D':(1,0),'L':(0,-1),'R':(0,1)}
EMPTY,MOUNTAIN,CITY,GENERAL=0,1,2,3
FOG_OBSTACLE=-2
class Bot:
 def __init__(self,player_id,seed=0):
  self.me=player_id;self.known=None;self.enemy_seen={};self.city_army={}
 def remember(self,obs):
  W,H=obs['width'],obs['height']
  if self.known is None:self.known=[[None]*W for _ in range(H)]
  ter,own,vis=obs['terrain'],obs['owner'],obs['visible']
  for r in range(H):
   for c in range(W):
    if vis[r][c]:
     self.known[r][c]=ter[r][c]
     if own[r][c]==1-self.me:self.enemy_seen[(r,c)]=obs['step']
     else:self.enemy_seen.pop((r,c),None)
    elif self.known[r][c] is None and ter[r][c]==FOG_OBSTACLE:self.known[r][c]=FOG_OBSTACLE
 def blocked(self,obs,r,c,allow_city=False):
  k=self.known[r][c]
  if k==MOUNTAIN or k==FOG_OBSTACLE:return True
  if k==CITY and obs['owner'][r][c]!=self.me and not allow_city:return True
  return False
 def dist_from(self,obs,targets,allow_city=False):
  W,H=obs['width'],obs['height'];dist=[[None]*W for _ in range(H)];q=[]
  for r,c in targets:dist[r][c]=0;q.append((r,c))
  i=0
  while i<len(q):
   r,c=q[i];i+=1;d=dist[r][c]+1
   for dr,dc in DIRS.values():
    nr,nc=r+dr,c+dc
    if 0<=nr<H and 0<=nc<W and dist[nr][nc] is None and not self.blocked(obs,nr,nc,allow_city):dist[nr][nc]=d;q.append((nr,nc))
  return dist
 def step_toward(self,obs,r,c,dist):
  best=None;here=dist[r][c]
  for d,(dr,dc) in DIRS.items():
   nr,nc=r+dr,c+dc
   if 0<=nr<obs['height'] and 0<=nc<obs['width'] and dist[nr][nc] is not None:
    if here is None or dist[nr][nc]<here:
     if best is None or dist[nr][nc]<best[0]:best=(dist[nr][nc],d)
  return best[1] if best else None
 def step_pickup(self,obs,r,c,dist):
  here=dist[r][c];best=None
  for d,(dr,dc) in DIRS.items():
   nr,nc=r+dr,c+dc
   if 0<=nr<obs['height'] and 0<=nc<obs['width'] and dist[nr][nc] is not None:
    if here is None or dist[nr][nc]<here:
     gain=obs['army'][nr][nc] if obs['owner'][nr][nc]==self.me else -obs['army'][nr][nc];key=(-dist[nr][nc],gain)
     if best is None or key>best[0]:best=(key,d)
  return best[1] if best else None
 def my_tiles(self,obs,min_army=2):
  me,own,arm=self.me,obs['owner'],obs['army']
  return [(arm[r][c],r,c) for r in range(obs['height']) for c in range(obs['width']) if own[r][c]==me and arm[r][c]>=min_army]
 def capture_moves(self,obs,allow_city):
  me,own,arm,ter=self.me,obs['owner'],obs['army'],obs['terrain'];out=[]
  for a,r,c in self.my_tiles(obs):
   for d,(dr,dc) in DIRS.items():
    nr,nc=r+dr,c+dc
    if not(0<=nr<obs['height'] and 0<=nc<obs['width']) or own[nr][nc]==me:continue
    t=ter[nr][nc]
    if t==MOUNTAIN or a-1<=arm[nr][nc]:continue
    if t==CITY and own[nr][nc]==-1 and not allow_city:continue
    if t==GENERAL:score=10000
    elif own[nr][nc]==1-me:score=60+(20 if t==CITY else 0)+min(0.5,a*0.001)
    elif t==CITY:score=50
    else:score=40
    out.append((score,-a,r,c,d))
  out.sort(reverse=True);return out
 def target_dist(self,obs):
  if obs['enemy_general']:return self.dist_from(obs,[obs['enemy_general']])
  if self.enemy_seen:return self.dist_from(obs,list(self.enemy_seen.keys()))
  fog=[(r,c) for r in range(obs['height']) for c in range(obs['width']) if self.known[r][c] is None]
  return self.dist_from(obs,fog) if fog else None
 def move(self,obs):
  self.remember(obs);me,own,arm,ter=self.me,obs['owner'],obs['army'],obs['terrain'];H,W,turn=obs['height'],obs['width'],obs['turn'];gr,gc=obs['my_general']
  for r in range(H):
   for c in range(W):
    if obs['visible'][r][c]:
     if ter[r][c]==CITY and own[r][c]==-1:self.city_army[(r,c)]=arm[r][c]
     else:self.city_army.pop((r,c),None)
  caps=self.capture_moves(obs,allow_city=True)
  if caps and caps[0][0]>=10000:return caps[0][2:5]
  tiles=self.my_tiles(obs)
  if not tiles:return None
  # Local defense, with an earlier recall when an economic lead is worth protecting.
  threat=None;threat_key=None
  scores=obs['scores'];ahead=scores[me]['land']>=scores[1-me]['land'] and scores[me]['army']>=scores[1-me]['army']*0.9
  for (r,c) in self.enemy_seen:
   if obs['visible'][r][c]:
    md=abs(r-gr)+abs(c-gc);ea=arm[r][c];ga=arm[gr][gc]
    danger=(md<=5 and ea>=8 and ea>ga) or (ahead and md<=10 and ea>=30 and ea>ga)
    if danger:
     key=(ea-md*2,ea)
     if threat_key is None or key>threat_key:threat_key=key;threat=(ea,r,c)
  if threat:
   ta,tr,tc=threat
   for a,r,c in sorted(tiles,reverse=True):
    for d,(dr,dc) in DIRS.items():
     if (r+dr,c+dc)==(tr,tc) and a-1>ta:return (r,c,d)
   gdist=self.dist_from(obs,[(gr,gc)],allow_city=True);helpers=[(a,r,c) for a,r,c in tiles if (r,c)!=(gr,gc) and gdist[r][c] is not None and gdist[r][c]<=8 and a>=4]
   if helpers:
    a,r,c=max(helpers);d=self.step_toward(obs,r,c,gdist)
    if d:return (r,c,d)
  big=max(tiles);others=[m for m in caps if (m[2],m[3])!=(big[1],big[2])]
  # Three economic moves per strategic move; full tempo once the enemy general is found.
  if others and not obs['enemy_general'] and (turn<20 or big[0]<12 or obs['step']%4!=1):return others[0][2:5]
  if turn>=20 and big[0]>=12:
   dist=None
   if obs['enemy_general']:
    dist=self.dist_from(obs,[obs['enemy_general']])
    if dist[big[1]][big[2]] is None:dist=self.dist_from(obs,[obs['enemy_general']],allow_city=True)
   else:
    reach=self.dist_from(obs,[(big[1],big[2])],allow_city=False);cities=[(reach[r][c],r,c) for (r,c),a in self.city_army.items() if reach[r][c] is not None and a+2<big[0] and reach[r][c]<=12]
    if cities:_,cr,cc=min(cities);dist=self.dist_from(obs,[(cr,cc)],allow_city=False)
    else:dist=self.target_dist(obs)
   if dist:
    d=self.step_pickup(obs,big[1],big[2],dist)
    if d:return (big[1],big[2],d)
  if caps:return caps[0][2:5]
  front=[(r,c) for r in range(H) for c in range(W) if own[r][c]!=me and not self.blocked(obs,r,c)]
  if front:
   dist=self.dist_from(obs,front);d=self.step_toward(obs,big[1],big[2],dist)
   if d:return (big[1],big[2],d)
  return None
