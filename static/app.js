"use strict";
const $ = id => document.getElementById(id);
const all = sel => Array.from(document.querySelectorAll(sel));
const show = (el, visible) => el.classList.toggle("hidden",!visible);
const make = (tag, text, cls) => {const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;};
const pill = (text, good) => make("span",text,"tag"+(good===undefined?"":good?" good":" bad"));
let currentPage="request",latestConfig=null, toastTimer;
async function api(path, data){
  const opts=data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)};
  const res=await fetch(path,opts);const result=await res.json();if(!res.ok)throw Error(result.error||"Request failed");return result;
}
function toast(message){$("toast").textContent=message;show($("toast"),true);clearTimeout(toastTimer);toastTimer=setTimeout(()=>show($("toast"),false),4500);}
async function navigate(page){
  currentPage=page;all(".page").forEach(x=>show(x,x.id===page));all("[data-page]").forEach(x=>x.classList.toggle("active",x.dataset.page===page));$("crumb-page").textContent={request:"Request builder",history:"Run history",monitors:"Monitors"}[page];
  try{if(page==="history")await history();if(page==="monitors")await monitors();}catch(e){toast(e.message);}
}
all("[data-page]").forEach(x=>x.addEventListener("click",()=>navigate(x.dataset.page)));
function tab(name){all("[data-tab]").forEach(x=>x.classList.toggle("selected",x.dataset.tab===name));all(".tab-body").forEach(x=>show(x,x.id===name));}
all("[data-tab]").forEach(x=>x.addEventListener("click",()=>tab(x.dataset.tab)));
function reset(){ $("method").value="GET";$("url").value="/mock/health";$("request-body").value="";$("request-headers").value='{"Content-Type":"application/json"}';$("expected").value=200;$("latency").value=1000;$("contains").value="";latestConfig=null;show($("response-content"),false);show($("response-empty"),true);$("response-metrics").replaceChildren();tab("body");}
$("clear").addEventListener("click",reset);
all("[data-mock]").forEach(x=>x.addEventListener("click",()=>{
  reset();$("url").value=x.dataset.mock;$("method").value=x.dataset.method||"GET";$("expected").value=x.dataset.status;if(x.dataset.method==="POST")$("request-body").value='{"name":"Demo item"}';navigate("request");
}));
function config(){return {method:$("method").value,url:$("url").value.trim(),body:$("request-body").value,headers:JSON.parse($("request-headers").value||"{}"),expected_status:Number($("expected").value),max_ms:Number($("latency").value),contains:$("contains").value};}
$("send").addEventListener("click",async()=>{
  $("send").disabled=true;$("send").textContent="Sending…";
  try{
    const cfg=config();const result=await api("/api/run",cfg);latestConfig=cfg;
    show($("response-empty"),false);show($("response-content"),true);
    const metrics=$("response-metrics");metrics.replaceChildren(pill(result.status?String(result.status):"No response",result.passed),pill(result.duration+" ms"),pill(result.passed?"Passed":"Failed",result.passed));
    let body=result.body;try{body=JSON.stringify(JSON.parse(body),null,2);}catch{}$("response-body").textContent=body||"(Empty response)";
    $("response-error").textContent=result.error||"";show($("response-error"),!!result.error);
    $("checks").replaceChildren(...result.checks.map(c=>{const div=make("div",undefined,"check"), details=make("div");details.append(make("strong",c.name),make("small",c.detail));div.append(pill(c.passed?"PASS":"FAIL",c.passed),details);return div;}));
  }catch(e){toast(e.message);}finally{$("send").disabled=false;$("send").textContent="Send request →";}
});
$("url").addEventListener("keydown",e=>{if(e.key==="Enter")$("send").click();});
function row(cells){const tr=make("tr");for(const v of cells){const td=make("td");td.append(v instanceof HTMLElement?v:document.createTextNode(v==null?"—":String(v)));tr.append(td);}return tr;}
function emptyRow(n,message){const tr=make("tr"),td=make("td",message,"table-empty");td.colSpan=n;tr.append(td);return tr;}
function displayDate(v){return v?new Date(v).toLocaleString():"—";}
async function history(){
 const runs=await api("/api/history");
 const pass=runs.filter(x=>x.passed).length;const avg=runs.length?Math.round(runs.reduce((s,x)=>s+x.duration,0)/runs.length):0;
 const cards=[["Total runs",runs.length],["Pass rate",runs.length?Math.round(pass/runs.length*100)+"%":"—"],["Avg. latency",runs.length?avg+" ms":"—"]];
 $("stats").replaceChildren(...cards.map(([label,val])=>{const el=make("div",undefined,"stat");el.append(make("small",label),make("strong",String(val)));return el;}));
 $("history-rows").replaceChildren(...(runs.length?runs.map(x=>row([x.method+" "+x.url,x.status??"—",x.duration+" ms",pill(x.passed?"Passed":"Failed",x.passed),x.source,displayDate(x.created)])):[emptyRow(6,"No runs yet. Send a request to begin.")]));
}
$("refresh-history").addEventListener("click",()=>history().catch(e=>toast(e.message)));
$("monitor-from-request").addEventListener("click",()=>{
 if(!latestConfig)return;if(!["GET","HEAD"].includes(latestConfig.method)){toast("Monitors support read-only checks.");return;}
 $("monitor-name").value="Endpoint check";$("monitor-url").value=latestConfig.url;$("monitor-status").value=latestConfig.expected_status;$("monitor-latency").value=latestConfig.max_ms;$("monitor-contains").value=latestConfig.contains;navigate("monitors");
});
async function monitors(){
 const list=await api("/api/monitors");
 $("monitor-rows").replaceChildren(...(list.length?list.map(m=>{
 const title=make("div");title.append(make("strong",m.name),make("p",m.method+" "+m.url));const actions=make("div");
 for(const [action,label] of [["toggle",m.enabled?"Pause":"Resume"],["delete","Delete"]]){const b=make("button",label,"outline");b.style.marginRight="6px";b.addEventListener("click",async()=>{if(action==="delete"&&!confirm("Delete this monitor?"))return;try{await api("/api/monitors/"+m.id+"/"+action,{});await monitors();}catch(e){toast(e.message);}});actions.append(b);}
 return row([title,m.interval+"s",pill(m.enabled?"Active":"Paused",m.enabled),displayDate(m.last_run),actions]);
 }):[emptyRow(5,"No monitors configured yet.")]));
}
$("add-monitor").addEventListener("click",async()=>{
 try{await api("/api/monitors",{name:$("monitor-name").value,interval:Number($("monitor-interval").value),request:{method:"GET",url:$("monitor-url").value,expected_status:Number($("monitor-status").value),max_ms:Number($("monitor-latency").value),contains:$("monitor-contains").value}});toast("Monitor created.");$("monitor-name").value="";await monitors();}catch(e){toast(e.message);}
});
$("refresh-monitors").addEventListener("click",()=>monitors().catch(e=>toast(e.message)));
setInterval(()=>{if(currentPage==="monitors")monitors().catch(()=>{});},10000);
