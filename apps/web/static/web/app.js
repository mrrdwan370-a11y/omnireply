(function(){
const T=(s)=>(window.I18N&&window.I18N[s])||s;window.T=T;
window.toast=function(m,ms){const d=document.createElement('div');d.textContent=m;document.getElementById('toasts').appendChild(d);setTimeout(()=>d.remove(),ms||3200)};
window.api=async function(path,opts){opts=opts||{};const h={'X-CSRFToken':window.CSRF};let body=opts.body;
 if(body&&!(body instanceof FormData)&&typeof body==='object'){body=JSON.stringify(body);h['Content-Type']='application/json'}
 const r=await fetch('/api/v1/'+path,{method:opts.method||'GET',headers:h,body:body,credentials:'same-origin'});
 let data=null;try{data=await r.json()}catch(e){}
 if(!r.ok){const msg=(data&&(data.detail||Object.values(data)[0]))||('HTTP '+r.status);throw new Error(Array.isArray(msg)?msg[0]:msg)}
 return data};
window.esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
window.ago=function(iso){const s=(Date.now()-new Date(iso))/1000;if(s<60)return T('now');if(s<3600)return Math.floor(s/60)+T('m');if(s<86400)return Math.floor(s/3600)+T('h');return Math.floor(s/86400)+T('d')};
window.CHI={whatsapp:'bi-whatsapp',messenger:'bi-messenger',instagram:'bi-instagram',telegram:'bi-telegram',webchat:'bi-chat-dots-fill',email:'bi-envelope-fill',demo:'bi-play-circle'};
window.CHN={whatsapp:'WhatsApp',messenger:'Messenger',instagram:'Instagram',telegram:'Telegram',webchat:'Web chat',email:'Email',demo:'Demo'};
window.initials=n=>{const p=(n||'?').trim().split(/\s+/);return((p[0]||'?')[0]+((p[1]||'')[0]||'')).toUpperCase()};
const tb=document.getElementById('theme-btn');
function setIcon(){if(tb)tb.innerHTML='<i class="bi '+(document.documentElement.dataset.theme==='dark'?'bi-sun':'bi-moon-stars')+'"></i>'}
setIcon();
if(tb)tb.onclick=async()=>{const t=document.documentElement.dataset.theme==='dark'?'light':'dark';document.documentElement.dataset.theme=t;document.cookie='theme='+t+';path=/;max-age=31536000';setIcon();
 fetch('/app/prefs/',{method:'POST',headers:{'X-CSRFToken':window.CSRF,'Content-Type':'application/json'},body:JSON.stringify({theme:t})})};
// notifications
async function notifs(){if(!document.getElementById('bell'))return;try{const d=await api('notifications/');const b=document.getElementById('bell-n');b.textContent=d.unread;b.classList.toggle('d-none',!d.unread);
 document.getElementById('notif-list').innerHTML=d.results.length?d.results.map(n=>`<a href="${esc(n.link||'#')}" class="d-block p-3 border-bottom text-decoration-none" style="border-color:var(--line)!important;color:var(--ink)"><div class="fw-semibold small">${esc(n.title)}</div><div class="small text-muted text-truncate">${esc(n.body)}</div></a>`).join(''):'<div class="empty">'+T('No notifications')+'</div>'}catch(e){}}
const bell=document.getElementById('bell');if(bell){bell.addEventListener('click',()=>api('notifications/',{method:'POST'}).then(()=>setTimeout(notifs,300)));notifs();setInterval(notifs,45000)}
// unread badge
async function unread(){if(!document.getElementById('nav-unread'))return;try{const d=await api('conversations/poll/');const e=document.getElementById('nav-unread');e.textContent=d.unread;e.classList.toggle('d-none',!d.unread)}catch(e){}}
unread();setInterval(unread,15000);
})();
