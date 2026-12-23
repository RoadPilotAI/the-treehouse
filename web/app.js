"use strict";
const token = document.querySelector('meta[name="treehouse-token"]').content;
const byId = (id) => document.getElementById(id);
const cards = new Map();
let state = null;
let actionPending = false;
let refreshPending = null;
let mode = "mock";
let liveApproved = false;
let signature = "";
let localNotice = "";
let disconnected = false;
let draftId = null; // Re-used if the same draft is re-sent, so it is recorded once.
let limitDirty = false;

function element(tag, cls, text) {
  const item = document.createElement(tag);
  if (cls) item.className = cls;
  if (text !== undefined) item.textContent = text;
  return item;
}
const theme = (id) => id === "gem" || id === "gpt" || id === "human" ? id : "other";
const initial = (name) => (Array.from(name.trim())[0] || "?").toUpperCase();
const person = (id) => state?.participants.find((p) => p.id === id);
const messageId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");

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
  const error=localNotice || state?.vault_error || (state?.cycle?.notices || []).join(" ");
  byId("notice").textContent=error;
  byId("notice").hidden=!error;
}
function refresh() {
  refreshPending ||= (async () => {
    try {
      state=await request("/api/state");
      if(disconnected){disconnected=false;localNotice="";}
      render();
    } catch(error) {
      byId("room-status").textContent="Local server disconnected";
      state=null;
      disconnected=true;
      setNotice("Cannot reach the local room. Restart common_room.py if the server has closed.");
      renderControls();
    } finally {refreshPending=null;}
  })();
  return refreshPending;
}
async function act(payload) {
  const isStop=payload.action==="stop";
  if (actionPending && !isStop) return false;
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
    await refreshPending;
    await refresh();
    renderControls();
  }
}

function field(form, id, labelText, control) {
  const label=element("label","",labelText);
  label.htmlFor=control.id=id;
  form.append(label,control);
  return control;
}
function section(card, title, formClass) {
  const details=element("details"),form=element("form",formClass);
  details.append(element("summary","",title),form);
  card.append(details);
  return form;
}
function actions(form, ...items) {
  const row=element("div","form-actions");
  row.append(...items);
  form.append(row);
}
function button(text, cls, type="submit") {
  const item=element("button",cls,text);
  item.type=type;
  return item;
}

function buildCard(id) {
  const card=element("section","participant-card");
  const head=element("div","participant");
  const avatar=element("div","avatar "+theme(id)+"-avatar");
  avatar.setAttribute("aria-hidden","true");
  const info=element("div","participant-info"),title=element("h3"),subtitle=element("p");
  info.append(title,subtitle);
  const badge=element("span","connection");
  head.append(avatar,info,badge);
  card.append(head);
  const c={card,avatar,title,subtitle,badge,dirty:new Set(),forms:[]};

  const settings=section(card,"Participant settings","config-form");
  c.alias=field(settings,"alias-"+id,"Display name",element("input"));
  c.alias.maxLength=40;
  c.provider=field(settings,"provider-"+id,"AI provider",element("select"));
  c.instructions=field(settings,"instructions-"+id,"Individual instructions",element("textarea"));
  c.instructions.rows=3;
  c.instructions.maxLength=6000;
  const activeLabel=element("label","remember-option");
  c.active=element("input");
  c.active.type="checkbox";
  activeLabel.append(c.active," Active in the room");
  settings.append(activeLabel);
  actions(settings,button("Save settings"));

  const config=section(card,"API connection","config-form");
  c.key=field(config,"key-"+id,"API key",element("input"));
  c.key.type="password";
  c.key.autocomplete="off";
  c.model=field(config,"model-input-"+id,"Model ID",element("input"));
  const remember=element("label","remember-option");
  c.remember=element("input");
  c.remember.type="checkbox";
  remember.append(c.remember," Remember on this computer");
  c.vaultHelp=element("p","vault-help");
  config.append(remember,c.vaultHelp);
  c.disconnect=button("Forget key","link-button disconnect","button");
  actions(config,button("Set connection"),c.disconnect);

  const memory=section(card,"Participant memory","note-form");
  c.note=element("textarea");
  c.note.rows=4;
  c.note.maxLength=6000;
  c.note.setAttribute("aria-label","Private memory");
  memory.append(c.note);
  c.noteState=element("span","note-state");
  actions(memory,button("Save memory"),c.noteState);
  c.forms=[settings,config,memory];

  for (const name of ["alias","provider","instructions","active","model","remember","note"]) {
    c[name].addEventListener("input",()=>{
      c.dirty.add(name);
      if(name==="note") c.noteState.textContent="Unsaved";
    });
  }
  const clean=(...names)=>names.forEach((name)=>c.dirty.delete(name));
  settings.addEventListener("submit",async event=>{
    event.preventDefault();
    const before=person(id);
    if(c.provider.value!==before.provider && (before.configured||before.remembered) &&
       !window.confirm("Changing provider removes this participant's saved API key. Continue?")) return;
    if(await act({action:"participant",speaker:id,alias:c.alias.value,provider:c.provider.value,
                  instructions:c.instructions.value,active:c.active.checked})) {
      clean("alias","provider","instructions","active","model");
      settings.closest("details").open=false;
      render();
    }
  });
  config.addEventListener("submit",async event=>{
    event.preventDefault();
    const ok=await act({action:"configure",speaker:id,key:c.key.value,model:c.model.value,remember:c.remember.checked});
    c.key.value="";
    if(ok){clean("model","remember");config.closest("details").open=false;render();}
  });
  c.disconnect.addEventListener("click",async()=>{
    if(person(id)?.remembered&&!window.confirm("Remove this saved API key from Windows Credential Manager?"))return;
    clean("remember");
    await act({action:"disconnect",speaker:id});
  });
  memory.addEventListener("submit",async event=>{
    event.preventDefault();
    if(await act({action:"note",speaker:id,text:c.note.value})){clean("note");render();}
  });
  byId("participant-list").append(card);
  return c;
}

function fillProviders(select) {
  if (select.options.length) return;
  for (const [value,label] of Object.entries(state.providers)) select.append(new Option(label,value));
}
function sync(c, name, value) {
  const control=c[name];
  if (c.dirty.has(name) || document.activeElement===control) return;
  if (control.type==="checkbox") control.checked=value;
  else if (control.value!==value) control.value=value;
}
function renderParticipants() {
  const speaking=state.cycle?.running ? state.cycle.speaker : null;
  for (const p of state.participants) {
    if (!cards.has(p.id)) cards.set(p.id,buildCard(p.id));
    const c=cards.get(p.id);
    fillProviders(c.provider);
    c.card.id="card-"+p.id;
    c.card.classList.toggle("considering",speaking===p.id);
    c.card.classList.toggle("inactive",!p.active);
    c.avatar.textContent=initial(p.alias);
    c.title.textContent=p.alias;
    c.subtitle.textContent=p.provider_label+" · "+p.model;
    c.badge.textContent=speaking===p.id?"Considering…":!p.active?"Inactive":p.configured?(p.remembered?"Remembered":"Key set"):"Not set";
    c.badge.classList.toggle("busy",speaking===p.id);
    c.badge.classList.toggle("ready",speaking!==p.id&&p.active&&p.configured);
    c.key.placeholder="Enter "+p.provider_label+" key";
    c.note.placeholder="Private context only "+p.alias+" receives";
    c.vaultHelp.textContent=state.vault_available?
      "Stored for this Windows user only; never in the room database.":"Secure remembering is only supported on Windows.";
    for (const name of ["alias","provider","instructions","active","model","note"]) sync(c,name,p[name]);
    sync(c,"remember",p.remembered);
    if (!c.dirty.has("note")) c.noteState.textContent=p.note?"Saved":"";
  }
  fillProviders(byId("add-provider"));
}

function renderMessages() {
  const items=state.messages;
  const nextSignature=JSON.stringify(items.map(item=>[item.id,item.name]));
  if (signature===nextSignature) return;
  signature=nextSignature;
  const panel=byId("message-panel");
  const wasNearBottom=panel.scrollHeight-panel.scrollTop-panel.clientHeight<100;
  const fragment=document.createDocumentFragment();
  for (const msg of items) {
    const kind=theme(msg.speaker);
    const wrap=element("article","message "+kind);
    wrap.append(element("div","avatar "+kind+"-avatar",kind==="human"?"GC":initial(msg.name)));
    const inner=element("div","message-inner");
    const meta=element("div","message-meta");
    meta.append(element("strong","",msg.name));
    if (msg.source!=="human") {
      meta.append(element("span","message-source "+msg.source,msg.source==="live"?"Live":"Simulated"));
      meta.append(element("span","",[state.providers[msg.provider],msg.model].filter(Boolean).join(" · ")));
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
  const running=!!state?.cycle?.running;
  const quiet=!state || running || actionPending;
  byId("post-button").disabled=!state||actionPending||!byId("message-input").value.trim();
  byId("message-input").disabled=!state;
  byId("resume").hidden=!state?.stopped;
  byId("resume").disabled=quiet;
  byId("stop").disabled=!state||state.stopped;
  byId("limit-input").disabled=quiet;
  for (const [id,c] of cards) {
    const p=person(id);
    for (const form of c.forms) for (const control of form.elements) control.disabled=quiet;
    if(!p?.configured&&!p?.remembered) c.disconnect.disabled=true;
    if(!state?.vault_available) c.remember.disabled=true;
  }
  for (const control of byId("add-form").elements) control.disabled=quiet;
  byId("mode-help").textContent=mode==="mock"?"Simulation is free and uses fictional replies. No API calls.":
      "Live: each message can make up to "+(state?.limit??6)+" potentially billable requests. The transcript and each participant's memory leave this computer.";
}

function statusText() {
  const cycle=state.cycle, count=state.messages.length;
  if (cycle?.running) {
    const name=person(cycle.speaker)?.alias;
    return name ? name+" is considering · turn "+cycle.used+" of "+cycle.limit+" · "+cycle.elapsed+"s" : "Conversation underway";
  }
  if (state.stopped) return "Stopped. Send a message to continue.";
  if (cycle?.outcome==="limit") return "Conversation limit reached ("+cycle.limit+" turns). Send a message to continue.";
  if (cycle?.outcome==="passed") return "Everyone has passed. The floor is yours.";
  if (cycle?.outcome==="unavailable") return "No participant was able to respond.";
  if (cycle?.outcome==="error") return "The conversation stopped because of a local error.";
  return "Ready · "+count+" "+(count===1?"message":"messages");
}
function render() {
  if(!state) return;
  byId("room-name").textContent=state.room;
  const dot=byId("state-dot");
  const running=!!state.cycle?.running;
  dot.className="state-dot"+(running?" busy":state.stopped?" stopped":"");
  const text=statusText();
  if (byId("room-status").textContent!==text) byId("room-status").textContent=text;
  const speaker=person(state.cycle?.speaker);
  byId("thinking").hidden=!(running&&speaker);
  if(speaker) byId("thinking").querySelector("span").textContent=speaker.alias+" is considering…";
  if (!limitDirty && document.activeElement!==byId("limit-input")) byId("limit-input").value=state.limit;
  renderParticipants();renderMessages();renderNotice();renderControls();
}

byId("message-input").addEventListener("input",()=>{draftId=null;renderControls();});
byId("message-input").addEventListener("keydown",event=>{
  if((event.ctrlKey||event.metaKey)&&event.key==="Enter"&&!byId("post-button").disabled){
    event.preventDefault();byId("post-form").requestSubmit();
  }
});
byId("post-form").addEventListener("submit",async event=>{
  event.preventDefault();
  const input=byId("message-input"),text=input.value;
  if(!text.trim()||actionPending)return;
  draftId ||= messageId();
  if(await act({action:"send",text,mode,confirm_live:mode==="live"&&liveApproved,client_id:draftId})) {
    if(input.value===text) input.value="";
    draftId=null;
  }
  renderControls();
  input.focus();
});
byId("add-form").addEventListener("submit",async event=>{
  event.preventDefault();
  if(await act({action:"add_participant",alias:byId("add-alias").value,provider:byId("add-provider").value})){
    byId("add-alias").value="";
    event.target.closest("details").open=false;
  }
});
byId("limit-input").addEventListener("input",()=>{limitDirty=true;});
byId("limit-input").addEventListener("change",async()=>{
  await act({action:"limit",value:Number(byId("limit-input").value)});
  limitDirty=false;
  byId("limit-input").blur();
  render();
});
for(const radio of document.querySelectorAll('input[name="mode"]')){
  radio.addEventListener("change",()=>{
    if(radio.value==="live"&&!liveApproved) {
      liveApproved=window.confirm("In Live mode every message you send can start several potentially billable provider requests, without asking each time. The room transcript, and each participant's own instructions and memory, are sent to that participant's provider. Switch to Live?");
      if(!liveApproved){document.querySelector('input[name="mode"][value="mock"]').checked=true;return;}
    }
    mode=radio.value;
    renderControls();
  });
}
byId("stop").addEventListener("click",()=>act({action:"stop"}));
byId("resume").addEventListener("click",()=>act({action:"resume"}));
renderControls();
refresh();
setInterval(refresh,1000);
