const PAL=['#5b5bf0','#8b5cf6','#0ea5e9','#16a34a','#f59e0b','#e11d48'];
const _ch={};
function mk(id,cfg){const el=document.getElementById(id);if(!el)return;if(_ch[id])_ch[id].destroy();_ch[id]=new Chart(el,cfg)}
async function loadCharts(days){
 const d=await api('analytics/?days='+days),c=d.charts,dark=document.documentElement.dataset.theme==='dark',tc=dark?'#a5aed0':'#64748b',gc=dark?'#222a49':'#eef0f6';
 Chart.defaults.color=tc;Chart.defaults.font.family=getComputedStyle(document.body).fontFamily;
 const scales={x:{grid:{display:false}},y:{beginAtZero:true,grid:{color:gc},ticks:{precision:0}}};
 mk('c-msgs',{type:'line',data:{labels:c.labels,datasets:[{label:T('Inbound'),data:c.inbound,borderColor:PAL[0],backgroundColor:'rgba(91,91,240,.12)',fill:true,tension:.35},{label:T('Outbound'),data:c.outbound,borderColor:PAL[3],backgroundColor:'rgba(22,163,74,.08)',fill:true,tension:.35}]},options:{plugins:{legend:{position:'bottom'}},scales}});
 mk('c-ch',{type:'doughnut',data:{labels:c.channels.map(x=>CHN[x.type]||x.type),datasets:[{data:c.channels.map(x=>x.count),backgroundColor:['#25d366','#0084ff','#e1306c','#229ed9','#8b5cf6','#f59e0b','#94a3b8'],borderWidth:0}]},options:{cutout:'62%',plugins:{legend:{position:'bottom'}}}});
 const sl={positive:T('Positive'),neutral:T('Neutral'),negative:T('Negative'),urgent:T('Urgent')};
 mk('c-sent',{type:'bar',data:{labels:Object.keys(c.sentiment).map(k=>sl[k]),datasets:[{data:Object.values(c.sentiment),backgroundColor:['#16a34a','#94a3b8','#f59e0b','#e11d48'],borderRadius:8}]},options:{plugins:{legend:{display:false}},scales}});
 mk('c-ag',{type:'bar',data:{labels:c.agents.map(a=>a.name),datasets:[{label:T('Resolved'),data:c.agents.map(a=>a.resolved),backgroundColor:PAL[3],borderRadius:6},{label:T('Open'),data:c.agents.map(a=>a.open),backgroundColor:PAL[0],borderRadius:6}]},options:{plugins:{legend:{position:'bottom'}},scales}});
 const SL={new:T('New Lead'),contacted:T('Contacted'),interested:T('Interested'),negotiation:T('Negotiation'),won:T('Won'),lost:T('Lost')};
 mk('c-sales',{type:'bar',data:{labels:c.sales.map(s=>SL[s.stage]),datasets:[{label:T('Leads'),data:c.sales.map(s=>s.count),backgroundColor:['#94a3b8','#0ea5e9','#8b5cf6','#f59e0b','#16a34a','#e11d48'],borderRadius:8}]},options:{indexAxis:'y',plugins:{legend:{display:false}},scales:{x:{beginAtZero:true,ticks:{precision:0},grid:{color:gc}},y:{grid:{display:false}}}}});
 window.__analytics=d;if(window.onAnalytics)window.onAnalytics(d)}
