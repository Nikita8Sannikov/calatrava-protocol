/* Read-only dashboard for the independent v0.37 state; never sends orders. */
'use strict';
(() => {
  const URL='https://raw.githubusercontent.com/Nikita8Sannikov/calatrava-protocol/tournament-data/finalists.json';
  const root=document.getElementById('finalistsContent'), summary=document.getElementById('finalistsSummary');
  if(!root||!summary)return;
  const names={'cross-baseline':'EMA Cross · original','cross-optimized':'EMA Cross · Optuna','band-baseline':'EMA Band · original','band-optimized':'EMA Band · Optuna','volatility-baseline':'Volatility EMA · original','volatility-optimized':'Volatility EMA · Optuna','adaptive-baseline':'Adaptive · original','adaptive-optimized':'Adaptive · Optuna','holdBTC-baseline':'Hold BTC','holdUSDT-baseline':'Hold USDT','band-stop5':'EMA Band + Stop5','band-vol2-stop5':'EMA Band + Vol2 + Stop5','volatility-stop5':'Volatility EMA + Stop5','volatility-vol2-stop5':'Volatility EMA + Vol2 + Stop5'};
  const finite=Number.isFinite, num=(n,d=2)=>finite(n)?n.toLocaleString('ru-RU',{minimumFractionDigits:d,maximumFractionDigits:d}):'—';
  const signed=n=>`${n>0?'+':''}${num(n,3)}%`, date=t=>new Date(t).toLocaleString('ru-RU',{timeZone:'Europe/Belgrade'});
  const el=(tag,cls,txt)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(txt!==undefined)e.textContent=txt;return e;};
  const add=(parent,...kids)=>{parent.append(...kids);return parent;};
  const svg=(tag,attrs)=>{const e=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v));return e;};
  let state=null,busy=false,selected='band-optimized';
  function validate(q){
    if(q?.version!=='finalists-live-v1'||q.intervalMs!==900000||q.initialBTC!==.0011||!finite(q.initialUSDT)||q.initialUSDT<=0||!finite(q.startedAt)||!finite(q.durationMs)||!Array.isArray(q.configs)||q.configs.length!==14||new Set(q.configs.map(x=>x.id)).size!==14||!q.configs.every(p=>Object.hasOwn(names,p.id))||!Array.isArray(q.history)||!q.history.length||!Array.isArray(q.events)||!finite(q.missedSlots)||!q.history.every(h=>Array.isArray(h)&&h.length===18&&h.every(finite))||!q.configs.every(p=>['equity','pnlPct','maxDrawdownPct','cash','btc','fees','buys','sells','skips','riskExits'].every(k=>finite(q.stats?.[p.id]?.[k]))))throw Error('Некорректное состояние Finalists');
    return q;
  }
  function publish(status){
    globalThis.calatravaFinalists={state,status};
    document.dispatchEvent(new Event('calatrava-finalists-update'));
  }
  function draw(q,chart,legend){
    const colors=['#e09591','#e2ae62','#80c6a5'];
    const ids=[selected,'holdBTC-baseline','holdUSDT-baseline'].filter((k,i,a)=>a.indexOf(k)===i);
    const cols=ids.map(k=>4+q.configs.findIndex(p=>p.id===k));
    const first=q.history[0],last=q.history.at(-1),stride=Math.max(1,Math.ceil(q.history.length/500));
    const h=q.history.filter((_,i)=>i%stride===0||i===q.history.length-1);
    const lo=Math.min(0,...h.flatMap(x=>cols.map(c=>100*(x[c]/q.initialUSDT-1)))),hi=Math.max(0,...h.flatMap(x=>cols.map(c=>100*(x[c]/q.initialUSDT-1))));
    const scale=Math.max(hi-lo,.1),low=lo-scale*.1,high=hi+scale*.1, y=v=>210-180*(v-low)/(high-low),x=t=>65+875*(t-first[1])/Math.max(1,last[1]-first[1]);
    chart.replaceChildren();legend.replaceChildren();
    for(let i=0;i<5;i++){
      const v=low+(high-low)*i/4,yy=y(v);chart.append(svg('line',{x1:65,x2:940,y1:yy,y2:yy,stroke:'currentColor',opacity:.15}));
      const label=svg('text',{x:58,y:yy+4,fill:'currentColor','text-anchor':'end','font-size':12});label.textContent=num(v,1)+'%';chart.append(label);
    }
    if(low<=0&&high>=0)chart.append(svg('line',{x1:65,x2:940,y1:y(0),y2:y(0),stroke:'currentColor',opacity:.35,'stroke-dasharray':'5 4'}));
    cols.forEach((c,i)=>{
      const pts=h.map(row=>[x(row[1]),y(100*(row[c]/q.initialUSDT-1))]);
      if(pts.length>1)chart.append(svg('polyline',{points:pts.map(p=>p.join(',')).join(' '),stroke:colors[i],fill:'none','stroke-width':2,'stroke-linejoin':'round'}));
      const p=pts.at(-1);chart.append(svg('circle',{cx:p[0],cy:p[1],r:3,fill:colors[i]}));
      const l=el('span','',ids[i]===selected&& !ids[i].startsWith('hold')?'Выбранная стратегия':names[ids[i]]);l.style.color=colors[i];legend.append(l);
    });
  }
  function render(){
    const q=state,last=q.history.at(-1),btc=q.stats['holdBTC-baseline'].pnlPct,cash=q.stats['holdUSDT-baseline'].pnlPct,end=q.startedAt+q.durationMs;
    const stale=Date.now()-last[1]>30*60*1000,expired=Date.now()>=end;
    summary.textContent=`${q.configs.length} портфелей · ${num(q.initialUSDT,4)} USDT / 110 000 sats каждый · снимков: ${q.history.length} · ${expired?'Срок завершён':stale?'Снимок устарел':'Промежуточные результаты'}`;
    root.replaceChildren();
    root.append(el('p','footnote',`Старт: ${date(q.startedAt)} · последний снимок: ${date(last[1])} · срок: ${date(end)} · пропущено 15-минутных слотов: ${q.missedSlots} · пропущено дней: ${q.missedDays}.`));
    root.append(el('p','footnote','Сравнение только внутри этой группы. Kraken BTC/USDT · реальный bid/ask, моделируемая комиссия 0,1% и проскальзывание 0,05%. Издержки уже включены в результат; просадка только по наблюдавшимся ценам.'));
    const panel=el('div','panel'),controls=el('div','section-head'),label=el('label','select-label','График в USDT: '),select=el('select');
    for(const p of q.configs){const o=el('option','',names[p.id]);o.value=p.id;select.append(o);}select.value=selected;
    const legend=el('div','legend'),chart=svg('svg',{viewBox:'0 0 960 240',width:'100%',role:'img','aria-label':'Доходность выбранной стратегии и пассивных контролей'});
    select.addEventListener('change',()=>{selected=select.value;draw(q,chart,legend);});label.append(select);controls.append(label);panel.append(controls,legend,chart);draw(q,chart,legend);root.append(panel);
    const table=el('table'),head=el('tr');for(const name of ['Участник','Капитал USDT','Доходность','Δ BTC, п.п.','Δ USDT, п.п.','Просадка','Сделки','Комиссии','Риск-выходы','Оценка'])head.append(el('th','',name));table.append(add(el('thead'),head));
    const body=el('tbody');for(const p of [...q.configs].sort((a,b)=>q.stats[b.id].equity-q.stats[a.id].equity)){
      const s=q.stats[p.id],ctrl=p.family==='holdBTC'||p.family==='holdUSDT',ok=s.pnlPct>1e-6&&s.pnlPct>btc+1e-6&&s.pnlPct>cash+1e-6;
      const tr=el('tr');for(const v of [names[p.id],num(s.equity,4),signed(s.pnlPct),num(s.pnlPct-btc,3),num(s.pnlPct-cash,3),num(s.maxDrawdownPct,3)+'%',String(s.buys+s.sells),num(s.fees,4),String(s.riskExits),ctrl?'Контроль':ok?'Плюс и выше обоих':'Критерии не выполнены'])tr.append(el('td','',v));body.append(tr);
    }table.append(body);root.append(add(el('div','panel table-scroll'),table));
    root.append(el('p','footnote','Сравнение не является сигналом к реальным сделкам. Время запуска GitHub Actions не гарантировано; пропущенные слоты не превращаются в исторические исполнения.'));
    const eventTable=el('table'),eh=el('tr');for(const n of ['Слот UTC','Участник','Действие','Результат','Количество BTC','Цена USDT','Причина'])eh.append(el('th','',n));eventTable.append(add(el('thead'),eh));const eb=el('tbody');
    for(const e of q.events.slice(-20).reverse()){
      const tr=el('tr');for(const v of [new Date(e.slot*q.intervalMs).toISOString(),names[e.id]??'—',e.action,e.outcome,num(e.quantity,8),num(e.price,2),e.reason])tr.append(el('td','',v??'—'));eb.append(tr);
    }eventTable.append(eb);root.append(el('h3','','Последние исполнения и пропуски'),add(el('div','panel table-scroll'),eventTable));
    const raw=el('a','', 'Исходные данные Finalists ↗');raw.href=URL;raw.target='_blank';raw.rel='noopener noreferrer';root.append(raw);
  }
  async function refresh(){
    if(busy)return;busy=true;
    try{const r=await fetch(URL+'?t='+Date.now(),{cache:'no-store',signal:AbortSignal.timeout(20000)});if(r.status===404&&!state){summary.textContent='Ожидает первого успешного запуска Calatrava Finalists';root.replaceChildren(el('p','empty','Отдельный турнир ещё не сохранил состояние.'));publish('pending');return;}if(!r.ok)throw Error('HTTP '+r.status);state=validate(await r.json());render();publish('ok');}
    catch(e){summary.textContent=(state?'Сохранённый снимок; обновление не удалось: ':'Не удалось загрузить Finalists: ')+e.message;if(!state)root.replaceChildren(el('p','empty','Проверьте GitHub Actions.'));publish('error');}
    finally{busy=false;}
  }
  document.getElementById('refresh')?.addEventListener('click',refresh);refresh();setInterval(()=>{if(!document.hidden)refresh();},180000);
})();
