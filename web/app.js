"use strict";
const token = document.querySelector('meta[name="treehouse-token"]').content;
const byId = (id) => document.getElementById(id);
const names = {human:"Ground Control",gem:"Chipmunk",gpt:"Gray Squirrel"};
const participants = ["gem","gpt"];
let state = null;
let actionPending = false;
let refreshPending = false;
let mode = "mock";
let signature = "";
let localNotice = "";
const dirtyNote = {gem:false,gpt:false};
const dirtyModel = {gem:false,gpt:false};
const dirtyRemember = {gem:false,gpt:false};
const initialized = {gem:false,gpt:false};

function element(tag, cls, text) {
  const item = document.createElement(tag);
  if (cls) item.className = cls;
  if (text !== undefined) item.textContent = text;
  return item;
}
async function request(path, payload) {
  const opts = {headers:{"X-Treehouse-Token":token},cache:"no-store"};
  if (payload) {
    opts.method="POST";
    opts.headers["Content-Type"]="application/json";
    opts.body=JSON.stringify(payload);
  }
  const response = await fetch(path,opts);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Local request failed.");
  return data;
}
function setNotice(message) {
  localNotice=message || "";
  renderNotice();
}
function renderNotice() {
  const error=localNotice || state?.error || state?.vault_error || (state?.uncertain ? "A prior request on this message is uncertain. Resume if stopped, then post a new instruction before asking a squirrel again." : "");
  byId("notice").textContent=error;
  byId("notice").hidden=!error;
}
async function refresh() {
  if (refreshPending) return;
  refreshPending=true;
  try {
    state=await request("/api/state");
    render();
  } catch(error) {
    byId("room-status").textContent="Local server disconnected";
    state=null;
    setNotice("Cannot reach the local room. Restart common_room.py if the server has closed.");
    renderControls();
  } finally {refreshPending=false;}
}
async function act(payload) {
  if (actionPending && payload.action!=="stop") return false;
  const isStop=payload.action==="stop";
  if (!isStop) actionPending=true;
  setNotice("");
  renderControls();
  try {
    await request("/api/action",payload);
    return true;
  } catch(error) {
    setNotice(error.message);
    return false;
  } finally {
    if (!isStop) actionPending=false;
    await refresh();
    renderControls();
  }
}
function renderMessages() {
  const items=state.messages;
  const nextSignature=items.map(item=>item.id).join(",");
  if (signature===nextSignature) return;
  signature=nextSignature;
  const panel=byId("message-panel");
  const wasNearBottom=panel.scrollHeight-panel.scrollTop-panel.clientHeight<100;
  const fragment=document.createDocumentFragment();
  for (const msg of items) {
    const speaker=msg.speaker;
    const wrap=element("article","message "+speaker);
    wrap.append(element("div","avatar "+speaker+"-avatar",speaker==="human"?"GC":speaker==="gem"?"C":"G"));
    const inner=element("div","message-inner");
    const meta=element("div","message-meta");
    meta.append(element("strong","",names[speaker]||speaker));
    if (msg.source!=="human") {
      meta.append(element("span","message-source "+msg.source,msg.source==="live"?"Live":"Simulated"));
      meta.append(element("span","",msg.model||""));
    }
    const date=new Date(msg.created);
    meta.append(element("time","",Number.isNaN(date.valueOf())?"":date.toLocaleTimeString([], {hour:"numeric",minute:"2-digit"})));
    inner.append(meta,element("div","message-body",msg.text));
    wrap.append(inner);
    fragment.append(wrap);
  }
  byId("messages").replaceChildren(fragment);
  byId("empty-state").hidden=items.length>0;
  if(wasNearBottom || items.length===1) panel.scrollTop=panel.scrollHeight;
}
function renderControls() {
  const active=!!state?.active;
  const blocked=!state || state.stopped || state.pending || active || actionPending;
  const last=state?.messages.at(-1);
  byId("post-button").disabled=blocked || !byId("message-input").value.trim();
  byId("message-input").disabled=blocked;
  byId("resume").hidden=!state?.stopped;
  byId("resume").disabled=!state||active||state.pending||actionPending;
  byId("abandon").hidden=!(state?.pending&&!active);
  byId("abandon").disabled=actionPending;
  byId("stop").disabled=!state||state.stopped;
  for (const speaker of participants) {
    const p=state?.participants[speaker];
    byId("reply-"+speaker).disabled=blocked||!last||last.speaker===speaker||!!state?.uncertain||
      (mode==="live"&&!p?.configured)||((p?.context_chars||0)>(state?.max_context||0));
    const card=byId("card-"+speaker);
    for (const btn of card.querySelectorAll("button")) {
      btn.disabled=actionPending||active||!state||(btn.closest(".note-form")&&blocked);
      if(btn.classList.contains("disconnect")&&!p?.configured&&!p?.remembered)btn.disabled=true;
    }
    const note=byId("note-"+speaker);
    note.disabled=blocked;
    byId("remember-"+speaker).disabled=!state?.vault_available||active||actionPending;
  }
  byId("mode-help").textContent=mode==="mock"?"Simulation is free and uses fictional replies. No API calls.":
      "Live: one potentially billable request per turn. The transcript and selected memory will leave this computer.";
}
function render() {
  if(!state) return;
  byId("room-name").textContent=state.room;
  const dot=byId("state-dot");
  const status=byId("room-status");
  dot.className="state-dot";
  if (state.stopped) {
    dot.classList.add("stopped");
    status.textContent=state.active?"Stopped — waiting for in-flight request to settle":"Stopped by Ground Control";
  } else if (state.active) {
    dot.classList.add("busy");
    status.textContent="Waiting for "+names[state.active.speaker]+" · "+state.active.elapsed+"s";
  } else if (state.pending) {
    dot.classList.add("stopped");
    status.textContent="A pending request needs operator review";
  } else {
    status.textContent="Ready · "+state.messages.length+" "+(state.messages.length===1?"message":"messages");
  }
  byId("thinking").hidden=!state.active;
  if(state.active) byId("thinking").querySelector("span").textContent=names[state.active.speaker]+
      (state.stopped?" — reply will be withheld":" is responding…");
  for(const speaker of participants) {
    const p=state.participants[speaker],connection=byId("connection-"+speaker);
    connection.textContent=p.configured?(p.remembered?"Remembered":"Key set"):"Not set";
    connection.classList.toggle("ready",p.configured);
    if(!initialized[speaker]||!dirtyRemember[speaker]){
      byId("remember-"+speaker).checked=p.remembered;
    }
    byId("vault-help-"+speaker).textContent=state.vault_available?
      "Stored for this Windows user only; never in the room database.":"Secure remembering is only supported on Windows.";
    byId("model-"+speaker).textContent=p.model;
    if(!initialized[speaker]||(!dirtyModel[speaker]&&document.activeElement!==byId("model-input-"+speaker))) {
      byId("model-input-"+speaker).value=p.model;
    }
    if(!initialized[speaker]||(!dirtyNote[speaker]&&document.activeElement!==byId("note-"+speaker))) {
      byId("note-"+speaker).value=p.note;
    }
    byId("note-state-"+speaker).textContent=dirtyNote[speaker]?"Unsaved":p.note?"Saved":"";
    initialized[speaker]=true;
  }
  renderMessages();renderNotice();renderControls();
}

byId("message-input").addEventListener("input",renderControls);
byId("message-input").addEventListener("keydown",event=>{
  if((event.ctrlKey||event.metaKey)&&event.key==="Enter"&&!byId("post-button").disabled){
    event.preventDefault();byId("post-form").requestSubmit();
  }
});
byId("post-form").addEventListener("submit",async event=>{
  event.preventDefault();
  const input=byId("message-input");
  if(!input.value.trim())return;
  if(await act({action:"post",text:input.value})) input.value="";
  renderControls();
  if(!input.disabled)input.focus();
});
for(const form of document.querySelectorAll(".config-form")) {
  const speaker=form.dataset.speaker;
  byId("model-input-"+speaker).addEventListener("input",()=>dirtyModel[speaker]=true);
  byId("remember-"+speaker).addEventListener("change",()=>dirtyRemember[speaker]=true);
  form.addEventListener("submit",async event=>{
    event.preventDefault();
    const key=byId("key-"+speaker),model=byId("model-input-"+speaker);
    const ok=await act({action:"configure",speaker,key:key.value,model:model.value,remember:byId("remember-"+speaker).checked});
    key.value="";
    if(ok){dirtyModel[speaker]=false;dirtyRemember[speaker]=false;form.closest("details").open=false;}
  });
}
for(const button of document.querySelectorAll(".disconnect")) {
  button.addEventListener("click",async()=>{
    const speaker=button.dataset.speaker;
    if(state?.participants[speaker]?.remembered&&!window.confirm("Remove this saved API key from Windows Credential Manager?"))return;
    dirtyRemember[speaker]=false;await act({action:"disconnect",speaker});
  });
}
for (const form of document.querySelectorAll(".note-form")) {
  const speaker=form.dataset.speaker,input=byId("note-"+speaker);
  input.addEventListener("input",()=>{dirtyNote[speaker]=true;byId("note-state-"+speaker).textContent="Unsaved";});
  form.addEventListener("submit",async event=>{
    event.preventDefault();
    if(await act({action:"note",speaker,text:input.value})){
      dirtyNote[speaker]=false;byId("note-state-"+speaker).textContent="Saved";await refresh();
    }
  });
}
for(const radio of document.querySelectorAll('input[name="mode"]')){
  radio.addEventListener("change",()=>{mode=radio.value;renderControls();});
}
for(const speaker of participants) {
  byId("reply-"+speaker).addEventListener("click",async()=>{
    if(mode==="live"&&!window.confirm("Send the Common Room transcript and "+names[speaker]+"'s memory to the provider for one potentially billable request?"))return;
    await act({action:"reply",speaker,mode,confirm_live:mode==="live"});
  });
}
byId("stop").addEventListener("click",()=>act({action:"stop"}));
byId("resume").addEventListener("click",()=>act({action:"resume"}));
byId("abandon").addEventListener("click",async()=>{
  if(window.confirm("Only continue if the process that submitted this request is no longer running. Mark the pending attempt uncertain?")) await act({action:"abandon",confirm:true});
});
renderControls();
refresh();
setInterval(refresh,1000);
