"use strict";
const $ = id => document.getElementById(id);
const paths = {
  search:"M20.5 20.5 16 16 M18 10.5a7.5 7.5 0 1 1-15 0a7.5 7.5 0 1 1 15 0",
  folder:"M3 7v-2a1 1 0 0 1 1-1h5l3 3h8a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7M3 10h18",
  down:"m6 9 6 6 6-6", fold:"m6 12 6-6 6 6m-12 6 6-6 6 6",
  eye:"M2 12Q12-5 22 12Q12 29 2 12M15 12a3 3 0 1 1-6 0a3 3 0 1 1 6 0",
  hidden:"M4 4l16 16M8 6q8-3 14 6l-3 4m-3 2Q8 21 2 12l3-4",
  refresh:"M20 5v6h-6M20 11a8 8 0 1 0-2 7", close:"M6 6l12 12M6 18 18 6",
  more:"M5 12h.1M12 12h.1M19 12h.1",
  pin:"m14 3 7 7-4 1-4 5v4L4 11h4l5-4 1-4M9 15l-6 6",
  shield:"m12 2 8.5 4v5c0 5-5 9-8.5 11C8 20 3.5 16 3.5 11V6L12 2m-4 9 3 3 5-5",
  reply:"M7 19l-3 2 1-5a9 8.5 0 1 1 5 4l-3-1M9.5 9a2.5 2.5 0 1 1 4 2l-1.5 1v1m0 3h.01",
  running:"M12 21a9 9 0 1 1 9-9", wave:"M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4",
  done:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6",
  bell:"M4 17h16l-2-4V9a6 6 0 1 0-12 0v4l-2 4m6 3q2 2 4 0",
  stop:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M10 10h4v4h-4z",
  grip:"M10 7h.1M10 12h.1M10 17h.1M15 7h.1M15 12h.1M15 17h.1"
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
  const path = document.createElementNS(svg.namespaceURI,"path");
  svg.setAttribute("viewBox","0 0 24 24");
  svg.setAttribute("aria-hidden","true");
  path.setAttribute("d",paths[name]);
  if (name === "more" || name === "grip") path.setAttribute("stroke-width", "3");
  svg.append(path);
  return svg;
}
function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}
function button(title, callback, cls, glyph) {
  const b = el("button",cls);
  b.title = title;
  b.setAttribute("aria-label", title);
  b.onclick = callback;
  if (glyph) b.append(icon(glyph));
  return b;
}
for (const node of document.querySelectorAll("[data-icon]")) {
  node.append(icon(node.dataset.icon));
  if (node.title) node.setAttribute("aria-label", node.title);
}
const send = (op, fields={}) => window.webkit.messageHandlers.pulse.postMessage({op,...fields});
const labels = ["全部","待处理","运行中","已结束"];
const client = r=>r.provider==="Claude Code" && ["桌面版","VS Code","终端"].includes(r.source) ? "Claude "+r.source : r.provider;
const systemDark = matchMedia("(prefers-color-scheme: dark)");
const prefs = {theme:"system", privacy:false, reduce:false, quiet:false, pins:[], folded:false};
let state = {rows:[], projects:[], selected:null, alerts:[], max_days:0, keep_active:false};
let loaded=false, tab=0, layout="", page="panel", currentAlert, toastTimer, lastTip="";
let draft, pending, search="", lastRender="";
function save() { send("prefs",{value:JSON.stringify({type:"prefs",...prefs})}); }
function toast(message) {
  $("toast").textContent=message;
  $("toast").hidden=false;
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>{$("toast").hidden=true;},2700);
}
function applyLook() {
  document.documentElement.classList.toggle("dark",prefs.theme==="dark" || (prefs.theme==="system" && systemDark.matches));
  document.body.classList.toggle("reduce",reducedMotion());
  document.body.classList.toggle("quiet",prefs.quiet);
  if (reducedMotion() || prefs.quiet) delete mail.dataset.mail;
  if (reducedMotion()) {
    for (const node of document.querySelectorAll(".entering")) node.classList.remove("entering");
  }
  $("theme").value=prefs.theme;
  $("quiet").checked=prefs.quiet;
  $("reduce").checked=prefs.reduce;
  $("private").replaceChildren(icon(prefs.privacy?"hidden":"eye"));
  $("private").title=prefs.privacy?"显示名称 ⌘I":"隐藏名称 ⌘I";
  $("query").placeholder=prefs.privacy?"搜索会话编号":"搜索会话、项目或来源";
  $("private").setAttribute("aria-label",$("private").title);
}
systemDark.addEventListener("change",applyLook);
motionPreference.addEventListener("change",applyLook);
function receive64(encoded) {
  const raw = Uint8Array.from(atob(encoded), c=>c.charCodeAt(0));
  const data = JSON.parse(new TextDecoder().decode(raw));
  let selectedAlert = currentAlert;
  if (data.type==="prefs") {
    for (const k of Object.keys(prefs)) if (typeof prefs[k]===typeof data[k]) prefs[k]=data[k];
    if (!Array.isArray(prefs.pins)) prefs.pins=[];
    applyLook();
  } else if (data.type==="message") {
    if (data.error && pending) pending.failed=true;
    toast(data.text);
    return;
  } else if (data.type==="snapshot") {
    const previous = new Set(state.alerts.map(a => a.token));
    const incoming = data.alerts.some(a => !previous.has(a.token));
    if (!loaded || (incoming && !data.error)) playMail(loaded);
    if (incoming) selectedAlert = data.alerts[0].token;
    state=data;
    loaded=true;
    if (pending && pending.ticket===data.ticket) {
      if (!pending.failed) page="panel";
      pending=null;
      if (page==="picker") updatePicker();
      if (page==="sources") updateSources();
    }
  }
  render(selectedAlert);
}
function disconnected() {
  state.error="监听已断开，点刷新重新连接";
  pending=null;
  if (page==="picker") updatePicker();
  if (page==="sources") updateSources();
  render();
}
function show(which) { page=which; render(); }
function setFolded(value) {
  prefs.folded=value;
  $("toast").hidden=true;
  if (value) endSearch();
  save();
  show("panel");
}
function switchTab(n) { tab=n; $("rows").scrollTop=0; render(); }
function count(rows,n) { return n?rows.filter(r=>r.group===n).length:rows.length; }
function title(r) { return prefs.privacy?"会话 "+r.id.slice(-6):r.title||"未命名会话"; }
function ago(stamp) {
  const minutes=Math.max(0,Math.floor((Date.now()/1000-stamp)/60));
  return !stamp?"":minutes<1?"刚刚":minutes<60?minutes+" 分钟前":minutes<1440?Math.floor(minutes/60)+" 小时前":Math.floor(minutes/1440)+" 天前";
}
function act(op,row) { send(op,{id:row.id,token:row.token}); }
function rowView(r,pinned) {
  const style = ({
    "待审批":["shield","orange"],"核实审批":["shield","orange"],"权限检查":["shield","orange"],
    "待回复":["reply","purple"],"待确认":["reply","purple"],"运行中":["running","blue"],"重连中":["running","blue"],
    "本轮结束":["done","green"],
    "失败":["stop","red"],"已中断":["stop","gray"]
  })[r.status] || ["wave","gray"];
  const row = el("div","row");
  const open = button(title(r)+" · "+r.status,()=>act("open",r),"go");
  const badge = el("i","badge "+style.join(" "));
  badge.append(icon(style[0]));
  const text = el("div","description");
  text.append(el("span","",title(r)),el("small","",[client(r),prefs.privacy?"":r.project,ago(r.updated)].filter(Boolean).join("  ·  ")));
  if (r.provider==="Antigravity") open.title="打开 Agent Manager 后按 ⌘K 搜索会话";
  open.append(badge,text,el("span",style[1],r.status==="本轮结束"&&!["DSH","Antigravity"].includes(r.provider)?"已完成":r.status));
  row.append(open,button(pinned?"取消置顶":"置顶",()=>{
    prefs.pins=pinned?prefs.pins.filter(id=>id!==r.id):[r.id,...prefs.pins].slice(0,500);
    save(); render();
  },pinned?"pin active":"pin","pin"));
  return row;
}
function empty(target,text,pose="") {
  const block=el("div","empty");
  if (pose) {
    const picture = el("div","art");
    picture.dataset.pose = pose;
    if (!reducedMotion() && !prefs.quiet) picture.classList.add("entering");
    picture.append(artwork(pose === "friends" ? "friends" : "paws"));
    block.append(picture);
  } else block.append(icon("wave"));
  block.append(el("span","",text));
  target.append(block);
}
function renderList() {
  const rows=state.rows.filter(r=>!search || [title(r),prefs.privacy?"":r.project+" "+r.provider].join(" ").toLowerCase().includes(search)
    || (!prefs.privacy && [r.provider,client(r)].some(label=>label.replaceAll(" ","").toLowerCase().includes(search.replaceAll(" ","")))));
  $("tabs").replaceChildren(...labels.map((label,n)=>{
    const b=button(label,()=>switchTab(n),n===tab?"active":"");
    b.append(label,el("small","",count(rows,n)));
    return b;
  }));
  const list=$("rows"), scroll=list.scrollTop;
  const groups=new Map([[-1,[]],[1,[]],[2,[]],[3,[]],[0,[]]]);
  const pins=new Map(prefs.pins.map((id,i)=>[id,i]));
  for (const row of rows) if (!tab || row.group===tab)
    groups.get(pins.has(row.id)?-1:row.group).push(row);
  if (![...groups.values()].some(group => group.length)) {
    const pendingOnly = tab === 1 && !search;
    let text = "暂无匹配的会话";
    if (!loaded && !state.error) text = "正在读取本机会话";
    else if (pendingOnly) text = "暂无待处理事项";
    else if (!state.projects.length && !search) text = "暂无会话，可在「…」中选择会话来源";
    let pose = "";
    if (loaded && !state.error) pose = search ? "search" : pendingOnly ? "friends" : "";
    const current = list.querySelector(".empty");
    if (current && current.textContent === text && (current.querySelector(".art")?.dataset.pose || "") === pose) return;
    list.replaceChildren();
    empty(list,text,pose);
    return;
  }
  groups.get(-1).sort((a,b)=>pins.get(a.id)-pins.get(b.id));
  list.replaceChildren();
  for (const [group,items] of groups) {
    if (!items.length) continue;
    const box=el("div","group");
    for (const row of items) box.append(rowView(row,group===-1));
    list.append(box);
  }
  list.scrollTop=scroll;
}
function setupCounts() {
  const handle=el("i","handle");
  handle.title="拖动胶囊";
  handle.append(icon("grip"));
  $("counts").replaceChildren(handle);
  for (const [n,glyph] of [[1,"bell"],[2,"wave"],[3,"done"],[0,"down"]]) {
    const b=button(labels[n],()=>{tab=n; setFolded(false);},"",glyph);
    if (n) b.append(el("span"));
    $("counts").append(b);
  }
}
function renderIsland(alerts, selected) {
  $("counts").querySelectorAll("span").forEach((label,index) => {
    const value = state.error ? "–" : String(count(state.rows,index+1));
    if (label.textContent === value) return;
    label.textContent = value;
    label.parentNode.classList.toggle("busy",index === 1 && Number(value) > 0);
    animateIn(label);
  });
  const alert = alerts.find(a => a.token === selected) || alerts[0];
  const fresh = !!alert && currentAlert !== alert.token;
  currentAlert = alert?.token;
  $("alert").hidden = $("light").hidden = !alert;
  syncPuppy(fresh);
  if (!alert) return;
  const row = state.rows.find(r => r.token === alert.token);
  const body = $("alertBody");
  body.firstElementChild.textContent = row.status+" · "+title(row);
  body.lastElementChild.textContent = prefs.privacy ? client(row) : client(row)+" · "+row.project;
  body.onclick = () => act("open",alert);
  $("dismiss").onclick = () => act("dismiss",alert);
  $("next").hidden = alerts.length < 2;
  $("next").onclick = () => renderIsland(alerts, alerts[(alerts.indexOf(alert)+1)%alerts.length].token);
  if (fresh) {
    const tone = {"待回复":"purple","本轮结束":"green","失败":"red","已中断":"red"};
    $("light").className = tone[row.status] || "orange";
    animateIn($("light"));
    animateIn($("alert"));
  }
}
function render(selectedAlert=currentAlert) {
  const alerts=prefs.quiet||state.error?[]:state.alerts.filter(a=>state.rows.some(r=>r.token===a.token));
  const mode=prefs.folded?(alerts.length?"card":"mini"):"panel";
  const changed = layout !== mode;
  if (changed) {
    send("layout",{value:mode, animate:loaded && !reducedMotion()});
    layout = mode;
    overMail = false;
    if (!prefs.folded) {
      currentAlert = null;
      syncPuppy();
    }
  }
  if (prefs.folded || page !== "panel") {
    delete mail.dataset.mail;
    $("panel").classList.remove("entering");
    overMail = false;
  }
  for (const id of ["panel","picker","menu","sources","island"]) $(id).hidden=(prefs.folded?"island":page)!==id;
  if (changed && loaded) animateIn(prefs.folded ? $("shell") : $("panel"));
  const tip=state.error||"Puppy · 待处理 "+count(state.rows,1)+" · 运行中 "+count(state.rows,2);
  if (tip!==lastTip) { send("tooltip",{value:tip}); lastTip=tip; }
  if (prefs.folded) {renderIsland(alerts,selectedAlert); return;}
  const key=JSON.stringify([state.rows,state.projects.length,state.selected,state.error,state.max_days,tab,search,prefs.privacy,prefs.pins,loaded,Math.floor(Date.now()/60000)]);
  if (key!==lastRender) {lastRender=key; renderList();}
  $("scopeLabel").textContent=(state.selected?"已选 "+state.selected.length+" 项":"全部项目")+(state.max_days?" · "+state.max_days+" 天":"");
  $("chooseSources").disabled=!loaded||!!pending;
  const sources=state.sources||[];
  $("sourceSummary").textContent=sources.length>2?"已启用 "+sources.length+" 个":sources.join(" · ");
  if (page==="sources") {
    const hidden=sources.map(name=>[name,(state.source_counts?.[name]||0)-state.rows.filter(r=>r.provider===name).length])
      .filter(([,n])=>n>0).map(([name,n])=>name+" "+n+" 条");
    $("hiddenSources").hidden=!hidden.length;
    $("hiddenSources").textContent="时间筛选已隐藏 "+hidden.join("、")+"。将会话时间改为「不限」即可查看。";
  }
  $("status").textContent=state.error||state.warning||(!loaded?"正在连接…":(prefs.quiet?"勿扰中":"监听中")+"  ·  "+(state.selected||state.projects).length+" 个项目");
  $("status").classList.toggle("offline",!!state.error||!!state.warning||!loaded);
  $("status").title=state.notice||"";
}
function startSearch() {
  if (prefs.folded) setFolded(false);
  show("panel"); $("searchbar").hidden=false; $("query").focus();
}
function endSearch() { $("searchbar").hidden=true; $("query").value=search=""; render(); }
function privacy() {
  prefs.privacy=!prefs.privacy;
  applyLook(); save(); endSearch();
}
const presets=[0,1,3,7,30];
function pick() {
  if (prefs.folded) setFolded(false);
  if (pending) return;
  draft={projects:state.projects,keys:new Set(state.selected||[]),custom:!presets.includes(state.max_days),days:state.max_days};
  $("filter").value="";
  $("filter").disabled=prefs.privacy;
  $("filter").placeholder=prefs.privacy?"已隐藏项目名":"搜索项目";
  $("all").checked=state.selected===null;
  $("keep").checked=state.keep_active;
  $("days").value=state.max_days||7;
  show("picker"); projectList();
}
function updatePicker() {
  const days=draft.days;
  const valid=Number.isInteger(days) && days>=(draft.custom?1:0) && days<=9999;
  const all=$("all").checked;
  $("customLine").hidden=!draft.custom;
  $("rangeLabel").textContent=!valid?"请输入 1–9999":days?"近 "+days+" 天":"不限";
  $("summary").textContent=all?"监控全部项目":"已选 "+draft.keys.size+" 个项目";
  $("apply").disabled=!!pending||!valid||(!all&&!draft.keys.size);
  $("apply").textContent=pending?"保存中…":"应用";
  $("ranges").replaceChildren(...[...presets,-1].map(n=>{
    const label=n<0?"自定义":n?n+" 天":"不限";
    const b=button(label,()=>{
      draft.custom=n<0;
      draft.days=n<0?Number($("days").value):n;
      updatePicker();
      if (draft.custom) $("days").focus();
    },(draft.custom?n<0:n===days)?"active":"");
    b.textContent=label;
    return b;
  }));
}
function selectAll() {draft.keys=new Set(draft.projects.map(p=>p.key)); $("all").checked=false;}
function projectList() {
  const list=$("projects"), y=list.scrollTop;
  list.replaceChildren();
  const needle=$("filter").value.trim().toLowerCase();
  draft.projects.forEach((p,i)=>{
    const name=prefs.privacy?"项目 "+(i+1):p.label;
    if (needle && !name.toLowerCase().includes(needle)) return;
    const row=el("label","line"), check=el("input");
    check.type="checkbox"; check.checked=$("all").checked||draft.keys.has(p.key);
    check.onchange=()=>{
      if ($("all").checked) selectAll();
      if (check.checked) draft.keys.add(p.key); else draft.keys.delete(p.key);
      updatePicker();
    };
    const label=el("span","project",name);
    if (!prefs.privacy) label.title=p.hint||name;
    row.append(check,label,el("small","",p.count+" 条"));
    list.append(row);
  });
  if (!list.childElementCount) empty(list,"没有匹配的项目");
  list.scrollTop=y; updatePicker();
}
$("filter").oninput=projectList;
$("days").oninput=()=>{draft.days=Number($("days").value);updatePicker();};
$("all").onchange=()=>{if (!$("all").checked) selectAll(); projectList();};
$("pickCurrent").onclick=()=>{selectAll();projectList();};
$("clear").onclick=()=>{$("all").checked=false; draft.keys.clear();projectList();};
$("apply").onclick=()=>{
  pending={ticket:String(Date.now())};
  send("select",{keys:$("all").checked?null:[...draft.keys],max_days:draft.days,
    keep_active:$("keep").checked,ticket:pending.ticket});
  updatePicker();
};
$("scope").onclick=pick;
const sourceChecks=[...document.querySelectorAll("#sources input")];
function updateSources() {
  const valid=sourceChecks.some(box=>box.checked);
  $("applySources").disabled=!valid||!!pending;
  $("applySources").textContent=pending?"保存中…":valid?"应用":"请至少选择一个来源";
}
$("chooseSources").onclick=()=>{
  for (const box of sourceChecks) box.checked=state.sources.includes(box.value);
  updateSources();
  show("sources");
};
for (const box of sourceChecks) box.onchange=updateSources;
$("closeSources").onclick=()=>show("menu");
$("applySources").onclick=()=>{
  pending={ticket:String(Date.now())};
  send("sources",{sources:sourceChecks.filter(box=>box.checked).map(box=>box.value),ticket:pending.ticket});
  tab=0;
  updateSources();
};
$("more").onclick=()=>show("menu");
$("closePicker").onclick=$("closeMenu").onclick=()=>show("panel");
$("query").oninput=()=>{search=$("query").value.trim().toLowerCase();render();};
$("search").onclick=()=>$("searchbar").hidden?startSearch():endSearch();
$("endSearch").onclick=endSearch;
$("refresh").onclick=()=>send("refresh");
$("fold").onclick=()=>setFolded(true);
$("private").onclick=privacy;
$("hide").onclick=()=>{show("panel");send("hide");};
$("exit").onclick=()=>send("exit");
for (const key of ["theme","quiet","reduce"]) $(key).onchange=()=>{
  prefs[key]=key==="theme"?$(key).value:$(key).checked;
  applyLook(); save(); render();
};
document.addEventListener("keydown",event=>{
  if (event.isComposing) return;
  if (event.key==="Escape") {
    event.preventDefault();
    if (page!=="panel") show("panel");
    else if (!$("searchbar").hidden) endSearch();
    else setFolded(!prefs.folded);
  }
  if (!event.metaKey) return;
  const action={f:startSearch,p:pick,r:()=>send("refresh"),i:()=>{show("panel");privacy();},q:()=>send("exit")}[event.key.toLowerCase()];
  if (action) { event.preventDefault(); action(); }
});
setupCounts();
applyLook(); render(); send("ready");
