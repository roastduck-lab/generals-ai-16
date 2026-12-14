"use strict";
const get=async (name,type="text")=>{
  const res=await fetch(name);
  if(!res.ok)throw new Error(name+" ("+res.status+")");
  return res[type]();
};
const bytes=async path=>new Uint8Array(await get(path,"arrayBuffer"));
const boot=async()=>{
  importScripts("./runtime/pyodide.js");
  const indexURL=new URL("./runtime/",self.location.href).href;
  const [py,meta,archive,boards,bridge]=await Promise.all([
    loadPyodide({indexURL}),get("entries.json","json"),bytes("generals-ai-16.zip"),bytes("boards.json"),get("match.py")
  ]);
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",archive)),n=>n.toString(16).padStart(2,"0")).join("");
  if(hash!==meta.sha256)throw Error("代码包版本不一致，请刷新页面");
  py.FS.writeFile("source.zip",archive);
  py.FS.writeFile("boards.json",boards);
  py.runPython(bridge);
  return {begin:py.globals.get("start"),step:py.globals.get("tick")};
};
let bridge;
function failure(e){console.error(e);postMessage({kind:"error",message:String(e.message||e).slice(0,160)});}
onmessage=async({data})=>{
  try{
    if(!bridge)bridge=boot();
    const game=await bridge;
    if(data.kind==="warm"){postMessage({kind:"ready"});return;}
    const body=data.kind==="begin"?
      game.begin(data.name,data.seed,data.board,data.swap?1:0):
      game.step(JSON.stringify(data.move??null));
    postMessage({kind:data.kind,id:data.id,frame:JSON.parse(body)});
  }catch(e){failure(e)}
};

