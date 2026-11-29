(function(){
let cur=null,newest=0,convs=[],timer=null,sugg=null;
const $=id=>document.getElementById(id);
const L={open:T('Open'),pending:T('Pending'),resolved:T('Resolved')};
const CAT={sales:T('Sales'),technical_support:T('Technical support'),complaint:T('Complaint'),order:T('Orders'),refund:T('Refund'),general:T('General')};
const SENT={positive:['ok',T('Positive')],neutral:['mute',T('Neutral')],negative:['warn',T('Negative')],urgent:['bad',T('Urgent')]};
const INT={purchase_inquiry:T('Purchase inquiry'),product_information:T('Product information'),order_tracking:T('Order tracking'),refund_request:T('Refund request'),technical_assistance:T('Technical assistance'),general_question:T('General question'),greeting_thanks:T('Greeting / thanks')};
const PR={low:T('Low'),normal:T('Normal'),high:T('High'),urgent:T('Urgent')};
function params(){const p=new URLSearchParams();const m={status:'f-status',channel:'f-channel',assignee:'f-assignee',q:'q'};for(const k in m){const v=$(m[k]).value.trim();if(v)p.set(k,v)}if($('f-unread').checked)p.set('unread','1');return p.toString()}
async function loadList(keep){const d=await api('conversations/?'+params());convs=d.results;renderList()}
function renderList(){const el=$('list');if(!convs.length){el.innerHTML='<div class="empty"><i class="bi bi-inbox"></i>'+T('No conversations match')+'</div>';return}
 el.innerHTML=convs.map(c=>`<div class="conv ${c.unread_count?'unread':''} ${cur&&cur.id===c.id?'active':''}" data-id="${c.id}">
 <span class="avatar">${esc(initials(c.customer_name))}</span><div class="flex-grow-1" style="min-width:0"><div class="nm"><span class="text-truncate">${esc(c.customer_name)}</span><small class="text-muted fw-normal">${ago(c.last_message_at)}</small></div>
 <div class="pv">${c.last_direction==='out'?'<i class="bi bi-reply-fill"></i> ':''}${esc(c.last_message_preview)}</div>
 <div class="d-flex gap-1 align-items-center mt-1"><i class="bi ${CHI[c.channel_type]||'bi-chat'} ch-${c.channel_type}"></i>${c.is_demo?'<span class="chip mute">Demo</span>':''}${c.priority==='urgent'||c.priority==='high'?`<i class="bi bi-flag-fill pr-${c.priority}"></i>`:''}${c.sentiment&&SENT[c.sentiment]&&c.sentiment!=='neutral'?`<span class="chip ${SENT[c.sentiment][0]}">${SENT[c.sentiment][1]}</span>`:''}<span class="chip mute">${L[c.status]}</span>${c.unread_count?`<span class="dot ms-auto"></span>`:''}</div></div></div>`).join('')}
$('list').addEventListener('click',e=>{const x=e.target.closest('.conv');if(x)openConv(+x.dataset.id)});
async function openConv(id,quiet){const d=await api('conversations/'+id+'/');const same=cur&&cur.id===id;cur=d;if(!same){sugg=null}history.replaceState(null,'','?c='+id);$('inbox').classList.add('show-thread');render(quiet&&same);const l=convs.find(c=>c.id===id);if(l)l.unread_count=0;renderList()}
function bub(m){const cls=m.direction==='in'?'in':('out'+(m.sender_type==='ai'?' ai':''));
 const st=m.direction==='out'?(m.status==='failed'?`<span title="${esc(m.error)}">⚠ ${T('Failed')}</span>`:m.status==='local'?`<span title="${T('Stored in OmniReply only. The channel is not connected, so nothing was delivered.')}">${T('Not delivered (channel not connected)')}</span>`:'✓ '+T('Sent')):'';
 const att=(m.attachments||[]).map(a=>`<a class="d-block small" style="color:inherit" href="${esc(a.url)}" target="_blank"><i class="bi bi-paperclip"></i> ${esc(a.name)}</a>`).join('');
 return `<div class="bub ${cls}">${esc(m.body)}${att}<div class="meta"><span>${esc(m.author_name||'')}</span><span>${new Date(m.created_at).toLocaleString(LANG==='ar'?'ar-EG-u-nu-latn':undefined,{hour:'2-digit',minute:'2-digit',day:'numeric',month:'short'})}</span>${st}</div></div>`}
function render(keepScroll){const c=cur,w=$('thread-wrap');const keepText=$('msg')?$('msg').value:'';
 const items=[...c.messages.map(m=>({t:m.created_at,h:bub(m)})),...c.notes.map(n=>({t:n.created_at,h:`<div class="note-b"><i class="bi bi-lock-fill"></i> <b>${T('Internal note')}</b> · ${esc(n.author_name)}<br>${esc(n.body)}</div>`}))].sort((a,b)=>a.t<b.t?-1:1);
 const prevScroll=$('thread')?$('thread').scrollTop:0,prevH=$('thread')?$('thread').scrollHeight:0;
 w.innerHTML=`<div class="i-head d-flex align-items-center gap-2 flex-wrap"><button class="icon-btn d-md-none" onclick="document.getElementById('inbox').classList.remove('show-thread')"><i class="bi bi-arrow-left"></i></button>
 <span class="avatar">${esc(initials(c.customer_name))}</span><div class="me-auto"><div class="fw-semibold">${esc(c.customer_name)} ${c.is_demo?'<span class="chip mute">Demo</span>':''}</div><div class="small text-muted"><i class="bi ${CHI[c.channel_type]} ch-${c.channel_type}"></i> ${CHN[c.channel_type]}${c.channel_status.status!=='connected'&&c.channel_status.type!=='webchat'?` · <span class="text-warning">${T('channel not connected: replies are saved locally')}</span>`:''}</div></div>
 <select class="form-select form-select-sm w-auto" id="s-prio">${Object.keys(PR).map(k=>`<option value="${k}" ${c.priority===k?'selected':''}>${PR[k]}</option>`).join('')}</select>
 <select class="form-select form-select-sm w-auto" id="s-assign" ${CAN_ASSIGN?'':'disabled'}><option value="">${T('Unassigned')}</option>${MEMBERS.map(m=>`<option value="${m.id}" ${c.assignee===m.id?'selected':''}>${esc(m.name)}</option>`).join('')}</select>
 ${c.status==='resolved'?`<button class="btn btn-sm btn-ghost" id="b-reopen"><i class="bi bi-arrow-counterclockwise"></i> ${T('Reopen')}</button>`:`<button class="btn btn-sm btn-brand" id="b-resolve"><i class="bi bi-check2-circle"></i> ${T('Resolve')}</button>`}</div>
 <div class="thread" id="thread">${items.map(i=>i.h).join('')}</div>
 <div class="composer"><div id="sugg-box">${sugg?suggHtml():''}</div>
 <div class="d-flex gap-2 mb-2"><button class="btn btn-sm btn-soft" id="b-sugg"><i class="bi bi-stars"></i> ${T('AI reply suggestions')}</button><button class="btn btn-sm btn-ghost" id="b-note"><i class="bi bi-sticky"></i> ${T('Add internal note')}</button><label class="btn btn-sm btn-ghost mb-0"><i class="bi bi-paperclip"></i> <span id="fname">${T('Attach')}</span><input type="file" id="file" multiple hidden></label></div>
 <div class="d-flex gap-2"><textarea id="msg" class="form-control" rows="2" placeholder="${T('Type a reply. AI drafts are never sent without your approval.')}"></textarea><button class="btn btn-brand px-3" id="b-send"><i class="bi bi-send-fill"></i></button></div></div>`;
 $('msg').value=keepText;const th=$('thread');th.scrollTop=keepScroll?prevScroll+(th.scrollHeight-prevH):th.scrollHeight;
 wire();renderSide()}
function suggHtml(){return sugg.suggestions.map((s,i)=>`<div class="sugg" data-i="${i}"><div class="d-flex justify-content-between"><b class="small text-capitalize">${T({professional:'Professional',friendly:'Friendly',short:'Short and direct'}[s.style]||s.style)}</b>${s.needs_human?`<span class="chip warn">${T('Not in knowledge base: needs a human')}</span>`:(s.grounded?`<span class="chip ok">${T('Grounded')}</span>`:'')}</div><div class="small">${esc(s.text)}</div>${s.sources&&s.sources.length?`<div class="small text-muted mt-1"><i class="bi bi-journal-text"></i> ${s.sources.map(x=>esc(x.doc)).join(', ')}</div>`:''}</div>`).join('')+`<div class="small text-muted mb-2">${T('Engine')}: ${esc(sugg.engine)} · ${T('Click a draft to edit it before sending.')}</div>`}
function wire(){const c=cur;
 $('b-send').onclick=async()=>{const t=$('msg').value.trim(),fs=$('file').files;if(!t&&!fs.length)return;const fd=new FormData();fd.append('text',t);[...fs].forEach(f=>fd.append('files',f));$('b-send').disabled=true;try{await api('conversations/'+c.id+'/reply/',{method:'POST',body:fd});sugg=null;await openConv(c.id);loadList()}catch(e){toast(e.message)}$('b-send').disabled=false};
 $('msg').addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey))$('b-send').click()});
 $('file').onchange=()=>{$('fname').textContent=$('file').files.length?$('file').files.length+' '+T('file(s)'):T('Attach')};
 $('b-sugg').onclick=async()=>{$('b-sugg').disabled=true;$('b-sugg').innerHTML='<span class="spinner-border spinner-border-sm"></span>';try{sugg=await api('conversations/'+c.id+'/suggest/',{method:'POST'});await openConv(c.id,true)}catch(e){toast(e.message)}};
 document.querySelectorAll('.sugg').forEach(x=>x.onclick=()=>{$('msg').value=sugg.suggestions[+x.dataset.i].text;$('msg').focus()});
 $('b-note').onclick=async()=>{const t=prompt(T('Internal note (only your team sees this)'));if(t){await api('conversations/'+c.id+'/note/',{method:'POST',body:{body:t}});openConv(c.id,true)}};
 const rs=$('b-resolve')||$('b-reopen');rs.onclick=async()=>{await api('conversations/'+c.id+'/status/',{method:'POST',body:{status:c.status==='resolved'?'open':'resolved'}});await openConv(c.id);loadList()};
 $('s-prio').onchange=async e=>{await api('conversations/'+c.id+'/priority/',{method:'POST',body:{priority:e.target.value}});loadList()};
 $('s-assign').onchange=async e=>{try{await api('conversations/'+c.id+'/assign/',{method:'POST',body:{user:e.target.value||null}});loadList()}catch(x){toast(x.message)}}}
function renderSide(){const c=cur,cu=c.customer_detail,a=c.analysis;const el=$('side-r');
 const sm=a&&a.summary||{};
 el.innerHTML=`<div class="text-center"><span class="avatar mx-auto" style="width:54px;height:54px;font-size:18px">${esc(initials(cu.name))}</span><div class="fw-semibold mt-2">${esc(c.customer_name)}</div><span class="chip">${T(({new:'New',returning:'Returning',vip:'VIP',potential:'Potential',inactive:'Inactive'})[cu.segment])}</span></div>
 <h6>${T('Customer')}</h6>
 <div class="kv"><span>${T('Email')}</span><span class="text-truncate">${esc(cu.email||'–')}</span></div><div class="kv"><span>${T('Phone')}</span><span>${esc(cu.phone||'–')}</span></div><div class="kv"><span>${T('Country')}</span><span>${esc(cu.country||'–')}</span></div><div class="kv"><span>${T('Lifetime value')}</span><span>${Number(cu.lifetime_value).toLocaleString()}</span></div><div class="kv"><span>${T('Conversations')}</span><span>${cu.conversation_count||'–'}</span></div>
 <a class="small" href="/app/customers/${cu.id}/">${T('Open full profile')} →</a>
 <h6>${T('AI insights')}</h6>
 ${a?`<div class="d-flex flex-wrap gap-1 mb-2"><span class="chip">${CAT[a.category]||a.category}</span><span class="chip ${SENT[a.sentiment]?SENT[a.sentiment][0]:'mute'}">${SENT[a.sentiment]?SENT[a.sentiment][1]:a.sentiment}</span><span class="chip mute">${INT[a.intent]||a.intent}</span></div>
 <div class="small"><b>${T('Problem')}:</b> ${esc(sm.problem||'–')}</div><div class="small mt-1"><b>${T('Previous actions')}:</b> ${esc(sm.previous_actions||'–')}</div><div class="small mt-1"><b>${T('Status')}:</b> ${esc(sm.status||'–')}</div><div class="small mt-1"><b>${T('Recommended next step')}:</b> ${esc(sm.next_step||'–')}</div><div class="small text-muted mt-2"><i class="bi bi-cpu"></i> ${esc(a.engine)}</div>`:`<div class="small text-muted">${T('Not analysed yet')}</div>`}
 <button class="btn btn-sm btn-soft mt-2" id="b-an"><i class="bi bi-arrow-repeat"></i> ${T('Re-analyse')}</button>
 <h6>${T('Labels')}</h6><div class="d-flex flex-wrap gap-1">${c.tags.map(t=>`<span class="chip">${esc(t.name)} <a href="#" class="rm-tag" data-n="${esc(t.name)}" style="color:inherit">×</a></span>`).join('')}<a href="#" id="add-tag" class="chip mute">+ ${T('Label')}</a></div>
 ${c.customer_orders.length?`<h6>${T('Orders')}</h6>${c.customer_orders.map(o=>`<div class="kv"><span>${esc(o.number)}</span><span class="chip">${esc(o.status)}</span></div>`).join('')}`:''}
 <h6>${T('Sales')}</h6>${c.customer_leads.map(l=>`<div class="kv"><span class="text-truncate">${esc(l.title)}</span><span class="chip">${esc(l.stage)}</span></div>`).join('')}<button class="btn btn-sm btn-ghost mt-2" id="b-lead"><i class="bi bi-plus-lg"></i> ${T('Create lead')}</button>`;
 $('b-an').onclick=async()=>{$('b-an').disabled=true;await api('conversations/'+c.id+'/analyze/',{method:'POST'});await openConv(c.id,true);loadList()};
 $('add-tag').onclick=async e=>{e.preventDefault();const n=prompt(T('Label name'));if(n){await api('conversations/'+c.id+'/labels/',{method:'POST',body:{name:n}});openConv(c.id,true);loadList()}};
 el.querySelectorAll('.rm-tag').forEach(x=>x.onclick=async e=>{e.preventDefault();await api('conversations/'+c.id+'/labels/',{method:'POST',body:{name:x.dataset.n,remove:1}});openConv(c.id,true)});
 $('b-lead').onclick=async()=>{const t=prompt(T('Lead title'),T('Lead')+': '+c.customer_name);if(!t)return;try{await api('leads/',{method:'POST',body:{customer:c.customer,conversation:c.id,title:t,source:c.channel_type,stage:'new'}});toast(T('Lead created'));openConv(c.id,true)}catch(e){toast(e.message)}}}
async function poll(){try{const d=await api('conversations/poll/?since='+newest);if(newest&&d.newest>newest){await loadList();if(cur&&d.conversations.includes(cur.id))openConv(cur.id,true)}newest=d.newest}catch(e){}}
let dt;['q'].forEach(i=>$(i).addEventListener('input',()=>{clearTimeout(dt);dt=setTimeout(loadList,250)}));
['f-status','f-channel','f-assignee','f-unread'].forEach(i=>$(i).addEventListener('change',loadList));
(async()=>{await loadList();const d=await api('conversations/poll/');newest=d.newest;const id=new URLSearchParams(location.search).get('c');if(id)openConv(+id);else if(convs[0]&&window.innerWidth>767)openConv(convs[0].id);timer=setInterval(poll,4000)})();
})();
