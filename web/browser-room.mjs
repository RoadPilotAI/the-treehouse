import {CHAT,freshState,startRound,prepare,finishTurn,stopRound,saveParticipant} from "./browser-state.mjs";
const $ = id => document.getElementById(id);
const KEY="treehouse-browser-room-v1";
let s, selected=null, readOnly=false;
function notice(value=""){$("notice").textContent=value;$("notice").hidden=!value;}
try {
  const raw=localStorage.getItem(KEY);
  s=raw?JSON.parse(raw):freshState();
  if(s.version!==1||!Array.isArray(s.participants)||!Array.isArray(s.messages)||!Array.isArray(s.rounds))throw Error();
}catch{ s=freshState(); readOnly=true; notice("Saved room could not be loaded. Export or clear the browser's site data before starting again."); }
function mutate(fn){
  if(readOnly){notice("This tab is read-only. Reload to continue.");return false;}
  const copy=structuredClone(s);
  try{
    fn(copy);
    copy.revision++;
    localStorage.setItem(KEY,JSON.stringify(copy));
    s=copy;
    notice();
    render();
    return true;
  }catch(e){notice(e.message||"Could not save local room.");return false;}
}
window.addEventListener("storage",event=>{
  if(event.key===KEY){readOnly=true;render();notice("Another Browser Room tab changed this room. Reload before making any changes.");}
});
function el(tag,cls,text){
  const e=document.createElement(tag);
  if(cls)e.className=cls;
  if(text!==undefined)e.textContent=text;
  return e;
}
function button(text,cls,handler,disabled=false){
  const b=el("button",cls,text);b.type="button";b.disabled=disabled;b.addEventListener("click",handler);return b;
}
function link(url,text="Open chat ↗"){
  const a=el("a","chat-link",text);a.href=url;a.target="_blank";a.rel="noopener noreferrer";return a;
}
function active(){return s.round?.status==="open";}
function render(){
  const open=active(), blind=s.round?.mode==="blind";
  $("send").disabled=open||readOnly;
  $("stop").disabled=!open||readOnly;
  $("reset").disabled=open||readOnly;
  $("add-details").hidden=open||readOnly;
  for(const e of document.querySelectorAll('input[name="mode"]'))e.disabled=open||readOnly;
  const turns=s.round?.turns||[];
  const remaining=turns.filter(t=>t.status==="pending").length;
  $("status").textContent=open?(blind?"Independent round":"Shared round")+" · "+remaining+" remaining":
    s.round?.status==="complete"?"Round complete · send to continue":
    s.round?.status==="stopped"?"Round stopped · send to continue":"Ready";
  $("dot").className="state-dot"+(open?" busy":s.round?.status==="stopped"?" stopped":"");
  $("participants").replaceChildren();
  for(const [i,p] of s.participants.entries()){
    const t=turns.find(t=>t.id===p.id);
    const card=el("div","participant-card");
    const line=el("div","participant");
    const avatar=el("div","avatar "+["gpt-avatar","gem-avatar","other-avatar"][i%3],p.name.slice(0,1).toUpperCase());
    const info=el("div","participant-info");info.append(el("h3","",p.name),el("p","","GPT Instant · manual"));
    const status=el("span","connection"+(t?.status==="answered"?" ready":""),open?(t?.status==="answered"&&blind?"Collected":t?.status||"Ready"):"Manual");
    line.append(avatar,info,status);card.append(line);
    const actions=el("div","card-actions");actions.append(link(open&&blind?CHAT:p.url,open&&blind?"Fresh chat ↗":"Open chat ↗"));
    actions.append(button(t?.prompt?"View prompt":"Prepare prompt","secondary",()=>{
      let old=selected;
      if(old && old.id!==p.id && $("reply").value.trim()&&!confirm("Discard the unrecorded pasted reply?"))return;
      if(mutate(copy=>prepare(copy,p.id))){
        selected={id:p.id,round:s.round.id};
        if(old?.id!==p.id || old?.round!==s.round.id)$("reply").value="";
        renderTurn();
      }
    },!open||t?.status!=="pending"||readOnly));
    card.append(actions);
    if(!open){
      const details=el("details");details.append(el("summary","","Participant settings"));
      const f=el("form","config-form");
      const fields=[["Display name",p.name,"input",40],["Role",p.role,"textarea",1000],["Conversation URL",p.url,"input",250]];
      const inputs=fields.map(([label,value,tag,max])=>{
        const l=el("label","",label),input=el(tag);input.value=value;input.maxLength=max;l.append(input);f.append(l);return input;
      });
      const save=el("button","","Save settings");save.disabled=readOnly;f.append(save);
      f.addEventListener("submit",e=>{e.preventDefault();mutate(copy=>saveParticipant(copy,p.id,...inputs.map(x=>x.value)));});
      details.append(f);card.append(details);
    }
    $("participants").append(card);
  }
  const messages=$("messages");messages.replaceChildren();
  $("empty-state").hidden=s.messages.length>0;
  for(const m of s.messages){
    const human=m.source==="human";
    const row=el("article","message "+(human?"human":"gpt"));
    row.append(el("div","avatar "+(human?"human-avatar":"gpt-avatar"),human?"GC":m.name.slice(0,1)));
    const inner=el("div","message-inner"),meta=el("div","message-meta");
    meta.append(el("strong","",m.name),el("span","message-source",human?"Human":"Manually imported"),el("time","",new Date(m.at).toLocaleTimeString([],{hour:"numeric",minute:"2-digit"})));
    inner.append(meta,el("div","message-body",m.text));row.append(inner);messages.append(row);
  }
  $("message-panel").scrollTop=$("message-panel").scrollHeight;
  renderTurn();
}
function renderTurn(){
  const t=active()&&selected&&selected.round===s.round.id?s.round.turns.find(t=>t.id===selected.id&&t.status==="pending"):null;
  $("turn-panel").hidden=!t;
  if(!t){selected=null;return;}
  $("turn-name").textContent=t.name+(s.round.mode==="blind"?" · independent":" · shared");
  $("prompt").value=t.prompt;
  // Independent means a fresh chat, not the participant's existing transcript.
  $("open-chat").href=s.round.mode==="blind"?CHAT:s.participants.find(p=>p.id===t.id).url;
  $("open-chat").textContent=s.round.mode==="blind"?"Open fresh chat ↗":"Open ChatGPT tab ↗";
  $("record").disabled=readOnly;
  $("pass").disabled=readOnly;
}
$("post-form").addEventListener("submit",e=>{
  e.preventDefault();
  const mode=document.querySelector('input[name="mode"]:checked').value;
  if(mutate(copy=>startRound(copy,$("message-input").value,mode)))$("message-input").value="";
});
$("message-input").addEventListener("keydown",e=>{if(e.ctrlKey&&e.key==="Enter"&&!$("send").disabled){e.preventDefault();$("post-form").requestSubmit();}});
$("add-form").addEventListener("submit",e=>{
  e.preventDefault();
  if(mutate(copy=>saveParticipant(copy,null,$("new-name").value,$("new-role").value,CHAT)))e.target.reset();
});
$("copy").addEventListener("click",async()=>{
  try{await navigator.clipboard.writeText($("prompt").value);notice("Prompt copied. Paste it into the selected ChatGPT tab.");}
  catch{$("prompt").focus();$("prompt").select();notice("Clipboard unavailable. Copy the selected prompt manually.");}
});
function record(pass){
  if(!selected)return;
  const {id,round}=selected;
  if(mutate(copy=>finishTurn(copy,id,round,$("reply").value,pass))){selected=null;$("reply").value="";renderTurn();}
}
$("record").addEventListener("click",()=>record(false));
$("pass").addEventListener("click",()=>record(true));
$("close-turn").addEventListener("click",()=>{if($("reply").value.trim()&&!confirm("Discard the unrecorded pasted reply?"))return;selected=null;$("reply").value="";renderTurn();});
$("stop").addEventListener("click",()=>{if(confirm("Stop this round? Unfinished turns will be cancelled.")){mutate(stopRound);$("reply").value="";}});
$("export").addEventListener("click",()=>{
  const url=URL.createObjectURL(new Blob([JSON.stringify(s,null,2)],{type:"application/json"}));
  const a=el("a");a.href=url;a.download="treehouse-browser-room-"+new Date().toISOString().slice(0,10)+".json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
});
$("reset").addEventListener("click",()=>{
  if(!confirm("Clear the current transcript and round records? Export first if you want to keep them. Participant settings will remain."))return;
  mutate(copy=>{copy.messages=[];copy.rounds=[];copy.round=null;});
});
for(const input of document.querySelectorAll('input[name="mode"]'))input.addEventListener("change",()=>{
  $("mode-help").textContent=input.value==="blind"?"Open a fresh chat for each participant; choose Instant and paste the identical task prompt. Replies stay hidden from the room until all are recorded.":"Shared replies are visible immediately. Prepare each next prompt after recording the previous reply.";
});
render();
