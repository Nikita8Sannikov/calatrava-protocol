'use strict';
const STATE_URL = 'https://raw.githubusercontent.com/Nikita8Sannikov/calatrava-protocol/tournament-data/state.json';
const AGENTS = {
  baseline: {name:'Baseline', desc:'ИИ · индикаторы + память', color:'#8aade2'},
  withNews: {name:'With News', desc:'ИИ · индикаторы + память + новости', color:'#c7a2e0'},
  buyAndHold: {name:'Hold BTC', desc:'Бездельник · хранение биткоина', color:'#e2ae62'},
  cash: {name:'Cash', desc:'Пассивное хранение USDT', color:'#7dc9a7'},
};
const ASSETS = {USDT:'#75c2a5',BTCUSDT:'#d8a75f',ETHUSDT:'#8aade2',SOLUSDT:'#b49add'};
const KEYS = Object.keys(AGENTS);
const $ = id => document.getElementById(id);
const nfmt = (v, digits=2) => Number.isFinite(v) ? v.toLocaleString('ru-RU',{minimumFractionDigits:digits,maximumFractionDigits:digits}) : '—';
const signed = (v, digits=3) => Number.isFinite(v) ? `${v>0?'+':v<0?'−':''}${nfmt(Math.abs(v),digits)}%` : '—';
const priceFmt = v => nfmt(v,2);
const sats = v => nfmt(v*1e8,0);
const dateFmt = (v, opts={}) => { const d=new Date(v); return Number.isFinite(d.getTime())?new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Belgrade',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit',...opts}).format(d):'—'; };
const isoFmt = v => dateFmt(v,{year:'numeric'});
const el = (tag, cls, value) => { const e=document.createElement(tag); if(cls)e.className=cls; if(value!==undefined)e.textContent=String(value); return e; };
const add=(p,...children)=>{p.append(...children);return p;};
const set=(id,text)=>{$(id).textContent=text;};
const tint=(node,v)=>{node.classList.toggle('positive',v>0);node.classList.toggle('negative',v<0);};
const swatch=color=>{const x=el('span','swatch');x.style.setProperty('--agent',color);return x;};
const cleanSymbol=s=>typeof s==='string'?s.replace(/USDT$/,''):'';
const safeUrl=value=>{try{const u=new URL(value);return ['https:','http:'].includes(u.protocol)?u.href:null;}catch{return null;}};
let state=null, localMode=false, busy=false, failed=false, metric='pnlBtcPct', range='all', visible=new Set(KEYS), limit=40, lastChart=null;
function validate(s){
  if(!s || s.version!==2 || !s.settings || !Number.isFinite(s.initialUSDT) || s.initialUSDT<=0 || !Number.isFinite(s.startedAt) || s.startedAt<=0 || !Number.isFinite(s.settings.initialBTC) || s.settings.initialBTC<=0 || !Number.isFinite(s.settings.intervalMinutes) || s.settings.intervalMinutes<=0 || !Number.isFinite(s.settings.durationMs) || s.settings.durationMs<=0 || !Array.isArray(s.history))throw new Error('Неподдерживаемая структура state.json. Нужна версия турнира 2.');
  if(!s.history.length)throw new Error('В турнире пока нет сохранённых раундов.');
  let last=-Infinity;
  for(const h of s.history){
    if(!Number.isFinite(Date.parse(h.at))||!Number.isInteger(h.slot)||h.slot<=last||!h.stats||!h.markets||!Number.isFinite(h.markets.BTCUSDT?.price)||h.markets.BTCUSDT.price<=0)throw new Error('Некорректная история раундов.');
    for(const k of KEYS){const a=h.stats[k];if(!a||!['equity','equityBTC','pnlPct','pnlBtcPct','cash','fees','slippageCost','maxDrawdownPct','maxDrawdownBtcPct','buys','sells'].every(f=>Number.isFinite(a[f]))||!a.positions)throw new Error('Нет статистики участника '+k);}
    last=h.slot;
  }
  return s;
}
function notice(text,kind='info'){const n=$('notice');n.hidden=!text;n.textContent=text||'';n.dataset.kind=kind;}
function status(text,kind){set('connectionText',text);$('connection').dataset.status=kind;}
function health(){
  if(!state)return;
  const last=state.history.at(-1), now=Date.now(), end=state.startedAt+state.settings.durationMs, age=now-Date.parse(last.at), period=state.settings.intervalMinutes*60000;
  if(localMode){status('Локальный JSON','idle');notice('Просмотр загруженного файла. Для возврата к данным GitHub нажми «Обновить».');}
  else if(failed){status('Нет связи','error');notice('Не удалось обновить данные. Показана последняя успешно загруженная версия.','error');}
  else if(now>=end){status('Срок завершён','idle');notice('Расчётный срок турнира истёк. Показаны результаты последнего сохранённого раунда; итоговая переоценка на момент окончания может отсутствовать.');}
  else if(age>2*period){status('Данные устарели','error');notice(`Последний раунд сохранён ${dateFmt(last.at)}. Прошло более двух интервалов — проверь GitHub Actions.`,'error');}
  else {status('Данные получены','ok');notice('');}
  if(localMode||failed||now>=end||age>2*period)return;
  // This is a data freshness check, not proof that the next scheduled run will execute.
}
async function refresh(){
  if(busy)return;busy=true;localMode=false;$('refresh').disabled=true;
  if(!state)status('Подключение','idle');
  try{
    const r=await fetch(`${STATE_URL}?t=${Date.now()}`,{cache:'no-store',signal:AbortSignal.timeout(20000)});
    if(!r.ok)throw new Error(`HTTP ${r.status}`);
    const next=validate(await r.json());
    const changed=!state||next.lastSlot!==state.lastSlot||next.startedAt!==state.startedAt||next.history.length!==state.history.length||failed||$('connection').dataset.status==='idle';
    state=next;failed=false;
    if(changed||$('dashboard').hidden)render();
    health();
  }catch(err){failed=true;status('Нет связи','error');if(state)health();else notice(`Не удалось загрузить state.json (${err.message}). Проверь ветку tournament-data или открой сохранённый JSON вручную.`,'error');}
  finally{busy=false;$('refresh').disabled=false;}
}
function ranked(last){const field=$('rankMetric').value;return KEYS.slice().sort((a,b)=>last.stats[b][field]-last.stats[a][field]);}
function ranks(order,last){let prior,rank=1;return Object.fromEntries(order.map((k,i)=>{const v=last.stats[k][$('rankMetric').value];if(i&&Math.abs(v-prior)>1e-9)rank=i+1;prior=v;return[k,rank];}));}
function renderMetrics(){
  const h=state.history,last=h.at(-1), s=state.settings, end=state.startedAt+s.durationMs;
  set('initialSats',`${sats(s.initialBTC)} sats`);set('initialUsd',`${nfmt(state.initialUSDT,4)} USDT на старте`);
  const order=ranked(last), r=ranks(order,last), leaders=order.filter(k=>r[k]===1), best=last.stats[order[0]], field=$('rankMetric').value;
  set('leaderName',leaders.length>1?'Ничья':AGENTS[order[0]].name);set('leaderDetail',`${signed(best[field])} ${field==='pnlBtcPct'?'BTC':'USDT'}${leaders.length>1?' · '+leaders.map(k=>AGENTS[k].name).join(' / '):''}`);tint($('leaderDetail'),best[field]);
  const total=Math.ceil(s.durationMs/(s.intervalMinutes*60000)), gaps=Math.max(0,last.slot-h[0].slot+1-h.length);
  set('rounds',`${h.length} / ~${total}`);$('progressFill').style.width=`${Math.min(100,100*h.length/total)}%`;set('progressText',`До ${dateFmt(end)} · пропущено слотов: ${gaps}`);
  const btc=last.markets.BTCUSDT.price;set('btcPrice',`${priceFmt(btc)}`);const change=(btc/state.initialBTCPrice-1)*100;set('btcChange',`${signed(change,2)} с начала турнира`);tint($('btcChange'),change);
  set('updated',`Последний раунд ${isoFmt(last.at)}`);
}
function actionChip(action,symbol){const a=String(action||'—');return el('span',`action ${['BUY','SELL','HOLD'].includes(a)?a.toLowerCase():''}`,`${a}${symbol?' '+cleanSymbol(symbol):''}`);}
function statLine(label,value,cls=''){return add(el('div','stat-line'),el('span','',label),el('strong',cls,value));}
function renderAgents(){
  const last=state.history.at(-1), order=ranked(last), ranksMap=ranks(order,last), root=$('agents');root.replaceChildren();
  for(const k of order){const a=AGENTS[k],v=last.stats[k],d=last.decisions?.[k],o=last.outcomes?.[k];const card=el('article','panel agent');card.style.setProperty('--agent',a.color);
    const name=add(el('div','agent-name'),swatch(a.color),el('span','',a.name));
    add(card,add(el('div','agent-top'),name,el('span','rank',`#${ranksMap[k]}`)),el('div','agent-desc',a.desc));
    const eq=el('div','agent-equity',nfmt(v.equity,4));add(eq,el('small','',' USDT'));card.append(eq);
    const p1=el('span','',`${signed(v.pnlPct)} USDT`),p2=el('span','',`${signed(v.pnlBtcPct)} BTC`);tint(p1,v.pnlPct);tint(p2,v.pnlBtcPct);card.append(add(el('div','agent-pnl mono'),p1,p2));
    const allocation=[['USDT',v.cash],...Object.keys(ASSETS).filter(x=>x!=='USDT').map(s=>[s,(v.positions[s]||0)*(last.markets[s]?.price||0)])];const sum=allocation.reduce((acc,a)=>acc+a[1],0),bar=el('div','asset-bar'),labels=el('div','allocation-labels');
    for(const [sym,amount] of allocation){const pct=sum>0?100*amount/sum:0;if(pct<=0)continue;const segment=el('span');segment.style.width=`${pct}%`;segment.style.background=ASSETS[sym];segment.title=`${sym}: ${nfmt(pct,2)}%`;bar.append(segment);const dot=el('i');dot.style.background=ASSETS[sym];labels.append(add(el('span'),dot,document.createTextNode(`${sym==='USDT'?sym:cleanSymbol(sym)} ${nfmt(pct,1)}%`)));}
    add(card,bar,labels,add(el('div','agent-stats'),statLine('BTC-эквивалент',`${sats(v.equityBTC)} sats`),statLine('Макс. просадка USDT',nfmt(v.maxDrawdownPct,3)+'%'),statLine('Макс. просадка BTC',nfmt(v.maxDrawdownBtcPct,3)+'%'),statLine('Покупки / продажи',`${v.buys} / ${v.sells}`),statLine('Комиссии',`${nfmt(v.fees,4)} USDT`),statLine('Проскальзывание',`${nfmt(v.slippageCost,4)} USDT`)));
    const box=add(el('div','decision-box'),actionChip(d?.action||o?.action,d?.symbol||o?.symbol));if(o?.outcome)box.append(el('div','footnote',outcomeLabel(o.outcome)));box.append(el('p','',d?.reason||o?.reason||'Решение отсутствует'));card.append(box);root.append(card);
  }
}
function outcomeLabel(s){if(s==='simulated fill')return 'Виртуальная сделка исполнена';if(s==='HOLD')return 'Без сделки';if(s?.startsWith('skipped'))return 'Пропущено: баланс / минимум ордера';return s||'Нет результата';}
const NS='http://www.w3.org/2000/svg';
function svgEl(tag,attrs={},text){const node=document.createElementNS(NS,tag);for(const [k,v] of Object.entries(attrs))node.setAttribute(k,String(v));if(text!==undefined)node.textContent=String(text);return node;}
function chartValue(stats){const v=stats[metric];return metric==='equityBTC'?v*1e8:v;}
function baseValue(){return metric==='equityBTC'?state.settings.initialBTC*1e8:metric==='equity'?state.initialUSDT:0;}
function chartFormat(v){if(metric==='equityBTC')return nfmt(v,0)+' sats';if(metric==='equity')return nfmt(v,4)+' USDT';return signed(v,3);}
function axisFormat(v,step){const digits=metric==='equityBTC'?0:Math.min(6,Math.max(0,Math.ceil(-Math.log10(Math.max(step,1e-9)))+1));return nfmt(v,digits)+(metric.startsWith('pnl')?'%':'');}
function niceStep(span){const raw=span/4,pow=10**Math.floor(Math.log10(raw)),n=raw/pow;return (n<=1?1:n<=2?2:n<=2.5?2.5:n<=5?5:10)*pow;}
function renderLegend(){const root=$('legend');root.replaceChildren();for(const k of KEYS){const b=add(el('button'),swatch(AGENTS[k].color),document.createTextNode(AGENTS[k].name));b.type='button';b.setAttribute('aria-pressed',String(visible.has(k)));b.addEventListener('click',()=>{if(visible.has(k)){if(visible.size===1)return;visible.delete(k);}else visible.add(k);renderLegend();renderChart();});root.append(b);}}
function renderChart(){
  if(!state)return;const svg=$('chart'),wrap=$('chartWrap'), history=state.history,last=history.at(-1), end=Date.parse(last.at), cutoff=range==='all'?-Infinity:end-Number(range)*3600000;
  const start={at:new Date(state.startedAt).toISOString(),initial:true,stats:Object.fromEntries(KEYS.map(k=>[k,{equity:state.initialUSDT,equityBTC:state.settings.initialBTC,pnlPct:0,pnlBtcPct:0}]))};
  // The initial and first post-trade marks may share a timestamp. Keep both points without inventing elapsed time.
  const all=[start,...history], data=all.filter(h=>Date.parse(h.at)>=cutoff);const width=Math.max(300,Math.round(wrap.clientWidth||960)),height=width<500?245:310,left=width<500?56:72,right=15,top=15,bottom=height-36;
  svg.setAttribute('viewBox',`0 0 ${width} ${height}`);svg.replaceChildren();$('chartTooltip').hidden=true;
  const vals=data.flatMap(h=>[...visible].map(k=>chartValue(h.stats[k])));let min=Math.min(...vals),max=Math.max(...vals);if(max-min<1e-10){const pad=metric==='equityBTC'?10:metric==='equity'?.05:.05;min-=pad;max+=pad;}const pad=(max-min)*.1;const step=niceStep(max-min+2*pad);min=Math.floor((min-pad)/step)*step;max=Math.ceil((max+pad)/step)*step;
  const timeMin=Date.parse(data[0].at),timeMax=Date.parse(data.at(-1).at),xs=t=>timeMin===timeMax?(left+width-right)/2:left+(t-timeMin)/(timeMax-timeMin)*(width-left-right),ys=v=>bottom-(v-min)/(max-min)*(bottom-top);
  for(let i=0;i<=Math.round((max-min)/step);i++){const v=min+i*step,y=ys(v);svg.append(svgEl('line',{x1:left,y1:y,x2:width-right,y2:y,stroke:'#30363e','stroke-width':1,'stroke-dasharray':'3 5'}),svgEl('text',{x:left-8,y:y+3.5,'text-anchor':'end',fill:'#929aa5','font-size':10,'font-family':'monospace'},axisFormat(Math.abs(v)<step*1e-9?0:v,step)));}
  if(baseValue()>=min&&baseValue()<=max)svg.append(svgEl('line',{x1:left,y1:ys(baseValue()),x2:width-right,y2:ys(baseValue()),stroke:'#78746b','stroke-width':1,'stroke-dasharray':'5 5',opacity:.8}));
  const tickCount=timeMax===timeMin?1:width<500?3:5;
  for(let i=0;i<tickCount;i++){const t=tickCount===1?timeMin:timeMin+(timeMax-timeMin)*i/(tickCount-1);svg.append(svgEl('text',{x:xs(t),y:height-9,'text-anchor':tickCount===1?'middle':i===0?'start':i===tickCount-1?'end':'middle',fill:'#929aa5','font-size':10,'font-family':'monospace'},dateFmt(t)));}
  for(const k of visible){const points=data.map(h=>[xs(Date.parse(h.at)),ys(chartValue(h.stats[k]))]);const path=points.map(([x,y],i)=>`${i?'L':'M'}${x.toFixed(2)},${y.toFixed(2)}`).join(' ');svg.append(svgEl('path',{d:path,fill:'none',stroke:AGENTS[k].color,'stroke-width':2,'stroke-linejoin':'round','stroke-linecap':'round'}));const [x,y]=points.at(-1);svg.append(svgEl('circle',{cx:x,cy:y,r:3.3,fill:AGENTS[k].color,stroke:'#181b20','stroke-width':1}));}
  const cross=svgEl('line',{x1:0,x2:0,y1:top,y2:bottom,stroke:'#969daa','stroke-dasharray':'3 4',visibility:'hidden'});svg.append(cross);lastChart={data,xs,timeMin,timeMax,left,right,width,height,cross};
  set('chartRange',`${dateFmt(data[0].at)} — ${dateFmt(data.at(-1).at)} · ${data.filter(x=>!x.initial).length} раунд(ов)`);
}
function chartHover(e){if(!lastChart)return;const {data,xs,width,cross}=lastChart,rect=$('chart').getBoundingClientRect();const x=(e.clientX-rect.left)*width/rect.width;let best=data.at(-1),dist=Infinity;for(const h of data){const d=Math.abs(xs(Date.parse(h.at))-x);if(d<=dist){best=h;dist=d;}}const px=xs(Date.parse(best.at));cross.setAttribute('x1',px);cross.setAttribute('x2',px);cross.setAttribute('visibility','visible');const tip=$('chartTooltip');tip.replaceChildren(el('div','muted mono',`${best.initial?'Старт · ':''}${dateFmt(best.at)}`));for(const k of visible){tip.append(add(el('div','tooltip-row'),swatch(AGENTS[k].color),el('span','',AGENTS[k].name),el('strong','mono',chartFormat(chartValue(best.stats[k])))));}tip.hidden=false;tip.style.top='5px';tip.style.left=`${Math.max(0,Math.min(rect.width-tip.offsetWidth,px*rect.width/width+10))}px`;}
function renderMarkets(){const root=$('markets'),last=state.history.at(-1);root.replaceChildren();set('marketSource',String(state.settings.marketSource||'—').toUpperCase());for(const sym of ['BTCUSDT','ETHUSDT','SOLUSDT']){const m=last.markets[sym];if(!m)continue;const c=m.candles||[],old=c.length>=17?c[c.length-17]?.[4]:null,latest=c.at(-1)?.[4],change=old>0&&Number.isFinite(latest)?(latest/old-1)*100:NaN;const changeEl=el('div','market-meta',`4ч (закрытые свечи): ${signed(change,2)}`);tint(changeEl,change);const title=add(el('div'),el('div','market-name',`${cleanSymbol(sym)} / USDT`),changeEl);const value=add(el('div','market-price',priceFmt(m.price)),el('small','',`Bid ${priceFmt(m.bid)} · Ask ${priceFmt(m.ask)}`));root.append(add(el('div','market-row'),title,value));}}
function renderNews(){const root=$('news'),news=state.history.at(-1).news||{},items=Array.isArray(news.items)?news.items:[];root.replaceChildren();set('newsStatus',news.status?`${news.status.toUpperCase()} · ${items.length}`:'—');if(!items.length){root.append(el('p','empty','В последнем раунде новостей не было.'));return;}for(const item of items){const url=safeUrl(item.url),title=url?el('a','',item.title||url):el('span','news-title',item.title||'Без заголовка');if(url){title.href=url;title.target='_blank';title.rel='noopener noreferrer';}root.append(add(el('div','news-row'),title,el('div','news-meta',`${url?new URL(url).hostname:'Источник не указан'} · ${dateFmt(item.published_date)}`)));}}
function historyRows(){const rows=[];for(let i=state.history.length-1;i>=0;i--){const h=state.history[i];for(const k of KEYS){const d=h.decisions?.[k],o=h.outcomes?.[k];if(!d&&!o)continue;rows.push({h,k,d,o,round:i+1});}for(const error of h.errors||[])rows.push({h,error:String(error),round:i+1,k:KEYS.find(k=>String(error).startsWith(k+':'))});}return rows;}
function renderHistory(){const root=$('history'),all=historyRows(),a=$('agentFilter').value,f=$('actionFilter').value;const rows=all.filter(r=>(a==='all'||a===r.k)&&(f==='all'||(f==='error'?r.error:f==='fill'?r.o?.outcome==='simulated fill':f==='skipped'?r.o?.outcome?.startsWith('skipped')||(r.o?.reason||'').includes('Paired inference failed'):(r.d?.action||r.o?.action)===f)));root.replaceChildren();set('historyCount',`${state.history.length} раунд(ов) · ${all.filter(r=>r.o?.outcome==='simulated fill').length} исполненных сделок · ${all.filter(r=>r.error).length} ошибок`);
  for(const r of rows.slice(0,limit)){const tr=el('tr'),time=add(el('td'),el('div','mono',dateFmt(r.h.at)),el('div','muted',`Раунд ${r.round}`)),agent=el('td');if(r.k)agent.append(add(el('span','agent-name'),swatch(AGENTS[r.k].color),el('span','',AGENTS[r.k].name)));else agent.textContent='Система';const d=r.d,o=r.o,action=el('td'),volume=el('td','',o?.outcome==='simulated fill'?nfmt(o.valueUSDT,4):'—'),reason=el('td','',r.error||d?.reason||o?.reason||'—');if(r.error)action.append(el('span','negative','Ошибка'));else{action.append(actionChip(d?.action||o?.action,d?.symbol||o?.symbol));action.append(el('div','market-meta',outcomeLabel(o?.outcome)));if(d?.action!==o?.action&&o?.action)action.append(el('div','market-meta',`Фактически: ${o.action}`));if(o?.reason&&o.reason!==d?.reason&&o?.outcome==='HOLD'&&o.action!==d?.action)reason.append(el('div','market-meta',o.reason));}if(o?.outcome==='simulated fill')volume.append(el('div','market-meta',`${nfmt(o.quantity,8)} ${cleanSymbol(o.symbol)} @ ${nfmt(o.executionPrice,4)}`));add(tr,time,agent,action,volume,reason);root.append(tr);}
  if(!rows.length){const tr=el('tr'),td=el('td','empty','Нет событий по выбранному фильтру.');td.colSpan=5;tr.append(td);root.append(tr);}set('historyShown',`Показано ${Math.min(limit,rows.length)} / ${rows.length}`);$('more').hidden=rows.length<=limit;
}
function renderSettings(){const s=state.settings,h=state.history,last=h.at(-1),root=$('settings');const entries=[['Модель',`${s.provider} / ${s.model}`],['Рынок',s.marketSource],['Интервал',`${s.intervalMinutes} мин`],['Длительность',`${nfmt(s.durationMs/86400000,0)} дней`],['Начало',isoFmt(state.startedAt)],['Плановое окончание',isoFmt(state.startedAt+s.durationMs)],['Лимит покупки',`${nfmt(s.stake,2)} USDT`],['Комиссия',`${nfmt(s.fee*100,2)}%`],['Проскальзывание',`${nfmt(s.slippage*100,2)}% + bid/ask`],['Версия симулятора',s.version],['Начальная цена BTC',`${nfmt(state.initialBTCPrice,2)} USDT`],['Последний слот',String(last.slot)]];root.replaceChildren(...entries.map(([k,v])=>add(el('div','system-item'),el('span','',k),el('strong','',v??'—'))));const errors=h.flatMap(x=>(x.errors||[]).map(e=>({at:x.at,error:e}))).slice(-5).reverse(),box=$('errorList');box.hidden=!errors.length;box.replaceChildren(el('strong','','Последние ошибки API'));for(const e of errors)box.append(el('p','',`${dateFmt(e.at)} — ${e.error}`));}
function render(){ $('dashboard').hidden=false;renderMetrics();renderLegend();renderChart();renderAgents();renderMarkets();renderNews();renderHistory();renderSettings(); }
for(const k of KEYS){const option=el('option','',AGENTS[k].name);option.value=k;$('agentFilter').append(option);}
$('refresh').addEventListener('click',refresh);
$('loadFile').addEventListener('click',()=>$('fileInput').click());
$('fileInput').addEventListener('change',async()=>{const f=$('fileInput').files[0];if(!f)return;try{state=validate(JSON.parse(await f.text()));localMode=true;failed=false;limit=40;render();health();}catch(err){notice('Не удалось открыть файл: '+err.message,'error');}finally{$('fileInput').value='';}});
$('metricToggle').addEventListener('click',e=>{const b=e.target.closest('button[data-metric]');if(!b)return;metric=b.dataset.metric;for(const x of $('metricToggle').querySelectorAll('button'))x.setAttribute('aria-pressed',String(x===b));renderChart();});
$('rangeToggle').addEventListener('click',e=>{const b=e.target.closest('button[data-range]');if(!b)return;range=b.dataset.range;for(const x of $('rangeToggle').querySelectorAll('button'))x.setAttribute('aria-pressed',String(x===b));renderChart();});
$('rankMetric').addEventListener('change',()=>{if(state){renderMetrics();renderAgents();}});
for(const id of ['agentFilter','actionFilter'])$(id).addEventListener('change',()=>{limit=40;if(state)renderHistory();});
$('more').addEventListener('click',()=>{limit+=40;renderHistory();});
$('chart').addEventListener('pointermove',chartHover);$('chart').addEventListener('pointerleave',()=>{$('chartTooltip').hidden=true;lastChart?.cross.setAttribute('visibility','hidden');});
new ResizeObserver(()=>{if(state)renderChart();}).observe($('chartWrap'));
setInterval(()=>{if(!localMode&&!document.hidden)refresh();},60000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!localMode)refresh();});
refresh();
