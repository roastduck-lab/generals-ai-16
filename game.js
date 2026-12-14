"use strict";
const $=id=>document.getElementById(id);
const board=$("map"), ctx=board.getContext("2d");
const names={ERNIE:"文心",Doubao:"豆包",Qwen:"通义千问",Hunyuan:"混元",GLM:"智谱 GLM"};
const display=id=>names[id]||id;
const grid={GPT:[0,120,47],ERNIE:[1,379,71],GLM:[2,624,52],MiMo:[3,867,62],Qwen:[4,120,374],MiniMax:[5,377,377],DeepSeek:[6,625,372],Doubao:[7,874,369],Mistral:[8,127,694],Gemini:[9,374,703],Claude:[10,625,697],Hunyuan:[11,873,691],Muse:[12,124,1016],Kimi:[13,376,1019],Agnes:[14,622,1015],Grok:[15,879,1022]};
const motion={U:[-1,0],R:[0,1],D:[1,0],L:[0,-1]};
const speeds=[1000,500,250,167];
const paceText=ms=>["0.5 倍","1 倍","2 倍","3 倍"][speeds.indexOf(ms)];
const mapName=n=>n?"小组赛 "+String(n).padStart(2,"0")+" 号图":"随机练习图";
const el=(tag,text="",cls="")=>{const node=document.createElement(tag);if(text)node.textContent=text;node.className=cls;return node};
function portrait(name,full=false){
 const [i,x,y]=grid[name],w=full?250:99,h=full?287:w;
 const ox=full?i%4*250:Math.max(i%4*250,x-50),oy=full?Math.floor(i/4)*320:Math.max(Math.floor(i/4)*320,y-48);
 const frame=el("span","","art"+(full?"":" avatar"));
 frame.style.setProperty("--x",(-ox*100/w)+"%");
 frame.style.setProperty("--y",(-oy*100/h)+"%");
 frame.style.setProperty("--size",(100000/w)+"%");
 const img=el("img");img.alt="";img.src="roster.png";frame.append(img);return frame;
}
let groups={},seats=[],chosen="GPT",ready=false,wantStart=false,worker,loadTimer;
let id=0,ms=500,game=null,frame=null,paused=false,busy=false,timer=null,point,half=false,queue=[],unit=0,ended=false;
function choose(name){
 if(game||!seats.includes(name))return;
 chosen=name;
 for(const btn of document.querySelectorAll(".seat")){
   btn.setAttribute("aria-pressed",btn.dataset.name===name);
   if(btn.dataset.name===name)$("badge").textContent=btn.dataset.group+" 组";
 }
 $("chosen").textContent=display(name);
 $("figure").replaceChildren(portrait(name,true));
 $("start").textContent=wantStart?"准备开局…":"开始对战";
}
function setup(list){
 groups=list;seats=Object.values(list).flat();
 const colors=["#8ad8ca","#f0c57c","#c9b6fb","#94bbef"];
 $("groups").replaceChildren();
 Object.entries(groups).forEach(([key,ids],index)=>{
   const col=el("section","","group");col.style.setProperty("--tone",colors[index]);
   col.append(el("h2",key+" 组"));
   for(const name of ids){
     const b=el("button","","seat");b.dataset.name=name;b.dataset.group=key;
     b.append(portrait(name),el("span",display(name),"label"));b.onclick=()=>choose(name);col.append(b);
   }
   $("groups").append(col);
 });
 choose("GPT");
}
$("board").add(new Option("随机小组赛","-1"));
for(let i=1;i<=32;i++)$("board").add(new Option(mapName(i),i));
$("board").add(new Option(mapName(0),"0"));
$("random").onclick=()=>{const pool=seats.filter(n=>n!==chosen);if(pool.length)choose(pool[Math.floor(Math.random()*pool.length)])};
function error(e){
 console.error(e);
 clearTimeout(timer);clearTimeout(loadTimer);
 worker?.terminate();worker=null;busy=false;ready=false;wantStart=false;
 $("status").textContent="加载失败，请用系统浏览器重试。";$("status").parentElement.classList.remove("ready");
 $("start").disabled=false;$("start").textContent="开始对战";$("retry").hidden=false;
 if(game){paused=true;show("对局运行中断","请检查网络或换用新版浏览器。",[["重新加载",()=>location.reload()],["返回选人",()=>{home();boot()}]])}
}
async function boot(){
 if(worker)worker.terminate();
 $("status").textContent="首次加载约 14 MB，准备中…";$("retry").hidden=true;
 clearTimeout(loadTimer);
 loadTimer=setTimeout(()=>{if(!ready){$("retry").hidden=false;$("status").textContent="加载较慢，可以重试。"}},25000);
 try{
   const data=await (await fetch("entries.json")).json();
   if(!seats.length)setup(data.groups);
   worker=new Worker("runner.js");
   worker.onerror=error;
   worker.onmessage=({data})=>{
     if(data.kind==="error"){error(data.message);return}
     if(data.kind==="ready"){
       clearTimeout(loadTimer);ready=true;$("retry").hidden=true;$("status").textContent="已就绪 · 无需登录";$("status").parentElement.classList.add("ready");
       if(wantStart)begin();return;
     }
     if(data.id!==id||!game)return;
     busy=false;frame=data.frame;
     if(data.kind==="begin"){
       document.body.classList.add("playing");$("lobby").hidden=true;$("arena").hidden=false;
       window.scrollTo(0,0);point=frame.my_general.slice();$("enemyName").textContent=display(game.name);
       $("mapTitle").textContent=mapName(game.board);
       resize();board.focus({preventScroll:true});
       $("pause").textContent="暂停";$("speed").textContent=paceText(ms);
       if(document.hidden||$("guide").open)pause();
     }
     if(frame.winner!==null){
       ended=true;paused=true;queue=[];point=null;
       $("pause").textContent="战报";$("quit").textContent="换对手";setControls(false);
       paint();report();return;
     }
     if(!frame.last_move_ok&&lastIssued){
       queue=[];point=frame.owner[lastIssued[0]][lastIssued[1]]===0?lastIssued.slice(0,2):frame.my_general.slice();
     }
     paint();
     if(!paused)planTick();
   };
   worker.postMessage({kind:"warm"});
 }catch(e){error(e)}
}
function setControls(enabled){
 for(const btn of document.querySelectorAll(".controls:not(.endctrl) button,.pad button,#speed"))btn.disabled=!enabled;
}
function begin(repeat=false){
 if(!ready){
   if(!$("retry").hidden)boot();
   wantStart=true;$("start").disabled=true;$("start").textContent="准备开局…";return;
 }
 wantStart=false;clearTimeout(timer);id++;paused=false;busy=true;ended=false;frame=null;half=false;point=null;queue=[];lastIssued=null;
 setControls(true);$("quit").textContent="结束对局";$("overlay").hidden=true;
 if(!repeat){
   const n=Number($("board").value);
   game={name:chosen,board:n<0?1+Math.floor(Math.random()*32):n,seed:Math.floor(Math.random()*1e7)+1,swap:Math.random()<.5};
   ms=Number($("pace").value);
 }
 $("start").disabled=true;$("start").textContent="准备开局…";
 worker.postMessage({kind:"begin",id,...game});
}
let lastIssued=null;
function planTick(){
 clearTimeout(timer);
 if(!game||!frame||paused||busy||ended)return;
 timer=setTimeout(()=>{
   if(!game||!frame||paused||busy||ended)return;
   busy=true;lastIssued=queue.shift()||null;
   worker.postMessage({kind:"step",move:lastIssued,id});
 },ms);
}
function home(){
 clearTimeout(timer);id++;game=frame=point=null;queue=[];paused=busy=ended=false;
 document.body.classList.remove("playing");$("arena").hidden=true;$("lobby").hidden=false;$("overlay").hidden=true;
 $("start").disabled=false;choose(chosen);window.scrollTo(0,0);
}
function show(title,sub,options){
 $("overlay").hidden=false;$("outcome").textContent=title;$("summary").textContent=sub;$("choices").replaceChildren();
 for(const [s,action] of options){const b=el("button",s);b.onclick=action;$("choices").append(b)}
}
function report(){
 const outcome=frame.winner===0?"你赢了！":frame.winner===1?display(game.name)+" 获胜":"平局";
 show(outcome,frame.reason+" · "+frame.step+" 步",[["再战同一局",()=>begin(true)],["换对手",home],["看终局",()=>{$("overlay").hidden=true}]]);
}
function pause(){
 if(!frame||ended)return;
 paused=true;clearTimeout(timer);$("pause").textContent="继续";
 show("已暂停",display(game.name)+" · "+mapName(game.board),[["继续对战",resume],["重新开始",()=>confirmQuit(true)],["换对手",()=>confirmQuit(false)]]);
}
function resume(){if(!frame||ended)return;paused=false;$("overlay").hidden=true;$("pause").textContent="暂停";planTick();board.focus({preventScroll:true})}
function confirmQuit(repeat){
 if(ended){home();return}
 if(!frame)return;
 pause();show(repeat?"重新开始这局？":"结束这局对战？","当前进度不会保留。",[["继续对战",resume],[repeat?"重开":"结束对局",()=>repeat?begin(true):home()]]);
}
$("pause").onclick=()=>ended?report():paused?resume():pause();
$("quit").onclick=()=>confirmQuit(false);
$("speed").onclick=()=>{ms=speeds[(speeds.indexOf(ms)+1)%speeds.length];$("speed").textContent=paceText(ms);planTick()};
$("retry").onclick=boot;$("start").onclick=()=>begin();
$("rules").onclick=()=>{if(frame&&!ended)pause();$("guide").showModal()};
document.addEventListener("visibilitychange",()=>{if(document.hidden&&frame&&!paused)pause()});
function canMove(){return frame&&!ended&&!paused&&!$("guide").open}
function goHome(){if(!canMove())return;point=frame.my_general.slice();half=false;paint()}
function toggleHalf(){if(!canMove())return;half=!half;paint()}
function undo(clear){
 if(!canMove()||!queue.length)return;
 let item=clear?queue[0]:queue.at(-1);
 if(clear)queue=[];else queue.pop();
 point=item.slice(0,2);half=false;paint();
}
$("general").onclick=goHome;$("half").onclick=toggleHalf;$("undo").onclick=()=>undo(false);$("clear").onclick=()=>undo(true);
function place(r,c){return r>=0&&r<frame.height&&c>=0&&c<frame.width}
function move(d){
 if(!canMove()||!point||queue.length>=64)return;
 const [r,c]=point,[y,x]=motion[d];
 if(!place(r+y,c+x)||frame.terrain[r+y][c+x]===1)return;
 queue.push([r,c,d,half]);point=[r+y,c+x];half=false;paint();
}
for(const btn of document.querySelectorAll(".pad button"))btn.onclick=()=>move(btn.dataset.dir);
document.addEventListener("keydown",ev=>{
 if(!frame||ev.ctrlKey||ev.altKey||ev.metaKey||$("guide").open)return;
 const k=ev.key.toLowerCase(),d={arrowleft:"L",a:"L",arrowright:"R",d:"R",arrowup:"U",w:"U",arrowdown:"D",s:"D"}[k];
 if(d){ev.preventDefault();move(d)}
 else if(k===" "||k==="escape"){ev.preventDefault();if(!ev.repeat)$("pause").click()}
 else if(k==="q")undo(true);else if(k==="e")undo(false);else if(k==="g")goHome();else if(k==="z"&&!ev.repeat)toggleHalf()
});
function cell(e){
 const b=board.getBoundingClientRect();
 return [Math.floor((e.clientY-b.top)/b.height*frame.height),Math.floor((e.clientX-b.left)/b.width*frame.width)]
}
function direct(r,c){return Object.keys(motion).find(d=>point[0]+motion[d][0]===r&&point[1]+motion[d][1]===c)}
let drag=null;
board.onpointerdown=e=>{
 if(!canMove()||!e.isPrimary)return;
 e.preventDefault();board.setPointerCapture(e.pointerId);
 const [r,c]=cell(e);if(!place(r,c))return;
 drag={r,c,same:r===point[0]&&c===point[1],moved:false};
 const d=direct(r,c);
 if(e.button===2&&frame.owner[r][c]===0){point=[r,c];half=true;drag.same=false;paint();return}
 if(d){move(d)}else if(frame.owner[r][c]===0&&!drag.same){point=[r,c];half=false;paint()}
 else if(!drag.same){drag=null}
};
board.oncontextmenu=e=>e.preventDefault();
board.onpointermove=e=>{
 if(!drag||!canMove()||!e.isPrimary)return;
 const [r,c]=cell(e);if(!place(r,c)||r===drag.r&&c===drag.c)return;
 drag.moved=true;
 if(r===point[0]||c===point[1]){
   for(let i=0;i<8&&(r!==point[0]||c!==point[1]);i++){
     const before=point;move(r<point[0]?"U":r>point[0]?"D":c<point[1]?"L":"R");
     if(point===before)break;
   }
 }
 drag.r=r;drag.c=c;
};
board.onpointerup=e=>{if(e.isPrimary&&drag?.same&&!drag.moved)toggleHalf();drag=null};
board.onpointercancel=()=>drag=null;board.onlostpointercapture=()=>drag=null;
const palettes=[["#aa8df0","#7554b0"],["#fa87a7","#c13a68"],["#a7b6be","#8197a0"],["#7d929f","#546c7d"]];
let tileLayers=[];
function polygon(points,fill,edge,width=1.2){
 ctx.beginPath();points.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));ctx.closePath();
 if(fill){ctx.fillStyle=fill;ctx.fill()}
 if(edge){ctx.strokeStyle=edge;ctx.lineWidth=width;ctx.stroke()}
}
function line(x,y,xx,yy,col,w){ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(xx,yy);ctx.lineWidth=w;ctx.strokeStyle=col;ctx.stroke()}
function crown(ghost){
 ctx.save();ctx.translate(23,ghost?23:11);ctx.scale(ghost?.97:.75,ghost?.97:.75);
 const gold="#ffdc79";
 polygon([[-14,-6],[-7,0],[0,-9],[7,0],[14,-6],[10,6],[-10,6]],gold,"#572e36",1.4);
 line(-9,8,9,8,"#572e36",4);line(-9,8,9,8,gold,2.4);
 for(let [x,y] of [[-14,-6],[0,-9],[14,-6]]){ctx.beginPath();ctx.arc(x,y,1.9,0,Math.PI*2);ctx.fillStyle=gold;ctx.fill()}
 ctx.restore();
}
function castle(){
 ctx.save();ctx.translate(23,11);ctx.scale(.83,.83);
 polygon([[-12,8],[-10,4],[-10,-4],[-12,-5],[-12,-10],[-8,-10],[-8,-6],[-3,-6],[-3,-10],[3,-10],[3,-6],[8,-6],[8,-10],[12,-10],[12,-5],[10,-4],[10,4],[12,8],[4,8],[4,1],[0,-1],[-4,1],[-4,8]],"#fff3df","#1a3343",1.5);
 ctx.restore()
}
function hills(){
 ctx.save();ctx.translate(23,23);ctx.scale(1.24,1.24);
 polygon([[-15,10],[-5,-10],[0,-1],[5,-8],[15,10]],"#4f6071","#324454",1.25);
 polygon([[-13,8],[-5,-8],[-4,1],[-8,4]],"#cad8dd");polygon([[-2,6],[5,-6],[6,1],[3,2]],"#98afb8");
 ctx.restore()
}
function resize(){
 if(!frame)return;
 const small=matchMedia("(max-width:955px)").matches&&!matchMedia("(max-height:570px) and (orientation:landscape)").matches;
 const reserved=$("field").getBoundingClientRect().top+window.scrollY + (small?Math.max(154,$("tools").offsetHeight+22):20);
 const width=$("field").clientWidth;
 const scale=Math.min(width/frame.width,Math.max(218,window.innerHeight-reserved)/frame.height,51);
 const ratio=Math.min(3,devicePixelRatio||1);
 unit=Math.round(scale*ratio);
 board.style.width=scale*frame.width+"px";board.style.height=scale*frame.height+"px";
 board.width=unit*frame.width;board.height=unit*frame.height;
 ctx.setTransform(unit/46,0,0,unit/46,0,0);
 tileLayers=palettes.map(([a,b])=>{const g=ctx.createLinearGradient(0,0,7,46);g.addColorStop(0,a);g.addColorStop(1,b);return g});
 paint();
}
window.addEventListener("resize",resize);
function paint(){
 if(!frame||!unit)return;
 const {scores,owner,army,terrain,step,height,width,enemy_general:known}=frame;
 $("turn").textContent="第 "+Math.floor(step/2)+" 回合";
 $("myArmy").textContent=scores[0].army+" 兵";$("myLand").textContent=scores[0].land+" 块地";
 $("theirArmy").textContent=scores[1].army+" 兵";$("theirLand").textContent=scores[1].land+" 块地";
 $("pending").textContent=queue.length?"排队 "+queue.length+" 步":"";
 $("half").setAttribute("aria-pressed",String(half));
 $("hint").textContent=ended?"已揭开全图":!frame.last_move_ok?"上一步没走成，已清空队列":half?"下一步派出一半兵力":known?"发现敌方王城，留意金冠":step<6?"等王城有 2 个兵就能出发":"选中紫色格，点相邻格行军";
 ctx.fillStyle="#0c202a";ctx.fillRect(0,0,46*width,46*height);ctx.lineJoin="round";ctx.lineCap="round";
 for(let r=0;r<height;r++)for(let c=0;c<width;c++){
   const t=terrain[r][c],p=owner[r][c],a=army[r][c];
   ctx.save();ctx.translate(c*46,r*46);
   if(t<0){
     ctx.fillStyle="#243e4d";ctx.fillRect(1,1,44,44);
     if(known?.[0]===r&&known?.[1]===c)crown(true);
     else if(t===-2){ctx.fillStyle="#506976";ctx.fillRect(17,17,12,12)}
   }else{
     ctx.fillStyle=tileLayers[p===-1?(t===1||t===2?3:2):p];ctx.fillRect(1,1,44,44);
     line(3,2,43,2,"rgba(255,255,255,.2)",1.1);
     if(t===1)hills();if(t===2)castle();if(t===3){ctx.strokeStyle="#ffdb79";ctx.lineWidth=2.6;ctx.strokeRect(2,2,42,42);crown(false)}
     if(a>0||p>=0||t===2){
       const special=t===2||t===3;
       ctx.fillStyle="#fffdf5";ctx.textAlign="center";ctx.textBaseline="middle";
       ctx.font="bold "+(special?21:24)+"px Arial,sans-serif";
       ctx.strokeStyle="rgba(26,24,39,.75)";ctx.lineWidth=2.4;
       ctx.strokeText(a,23,special?32:24,41);ctx.fillText(a,23,special?32:24,41);
     }
   }
   ctx.restore();
 }
 for(const [r,c,d,h] of queue){
   const [dy,dx]=motion[d],color=h?"#ffda72":"#eef1ff";
   ctx.save();ctx.translate(c*46+23,r*46+23);ctx.rotate(Math.atan2(dy,dx));
   line(9,0,33,0,"#283444",6);line(9,0,33,0,color,3.5);polygon([[28,-7],[40,0],[28,7]],color,"#263441");ctx.restore();
 }
 if(point&&!ended){
   const [r,c]=point;ctx.save();ctx.translate(c*46,r*46);ctx.strokeStyle="#152632";ctx.lineWidth=6;ctx.strokeRect(2,2,42,42);
   ctx.strokeStyle=half?"#ffd568":"#faffff";ctx.lineWidth=3.5;ctx.strokeRect(2,2,42,42);ctx.restore()
 }
}
boot();

