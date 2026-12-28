/* Read-only independent USD-first experiment. */
'use strict';
(() => {
  const URL='https://raw.githubusercontent.com/Nikita8Sannikov/calatrava-protocol/tournament-data/usd-ai.json';
  const names={btcObjective:'BTC Objective',usdObjective:'USD Objective',usdRisk:'USD Risk',holdBTC:'Hold BTC',holdUSDT:'Hold USDT'};
  const ids=Object.keys(names), DAY=86400000, INTERVAL=21600000;
  const finite=Number.isFinite, positive=x=>finite(x)&&x>0;
  function validate(q){
    if(q?.version!=='usd-ai-v1'||q.config?.interval!==INTERVAL||q.config?.duration!==30*DAY||q.config?.initialBTC!==.0011||!Array.isArray(q.config?.arms)||q.config.arms.length!==5||!ids.every(k=>q.config.arms.includes(k))||!positive(q.initialUSDT)||!Number.isSafeInteger(q.startedAt)||!Array.isArray(q.history)||!q.history.length||q.history[0].at!==q.startedAt||!Number.isSafeInteger(q.missedSlots)||q.missedSlots<0)throw Error('Некорректное состояние USD-first');
    const last=q.history.at(-1);
    for(const [i,h] of q.history.entries())if(!Number.isSafeInteger(h.at)||h.slot!==Math.floor(h.at/INTERVAL)||(i&&h.slot<=q.history[i-1].slot)||h.at>=q.startedAt+30*DAY||!Number.isSafeInteger(h.attempts)||h.attempts<0||h.attempts>3||!ids.every(k=>positive(h.stats?.[k]?.equity)))throw Error('Некорректный снимок USD-first');
    if(q.lastSlot!==last.slot||q.missedSlots!==last.slot-q.history[0].slot+1-q.history.length)throw Error('Некорректные слоты USD-first');
    for(const k of ids){const v=q.stats?.[k];if(!v||!positive(v.equity)||Math.abs(v.equity-last.stats[k].equity)>1e-8||!finite(v.pnlPct)||Math.abs(v.pnlPct-100*(v.equity/q.initialUSDT-1))>1e-6||!finite(v.maxDrawdownPct)||v.maxDrawdownPct<0||!finite(v.fees)||v.fees<0||![v.buys,v.sells].every(n=>Number.isSafeInteger(n)&&n>=0))throw Error('Некорректный портфель '+k);}
    return q;
  }
  function deadline(legacy){
    if(!legacy||!finite(legacy.startedAt)||!positive(legacy.settings?.durationMs))return NaN;
    const ends=[legacy.startedAt+legacy.settings.durationMs];
    for(const k of ['hedge','competitive','hybrid'])if(legacy[k]){const t=Date.parse(legacy[k].startedAt),d=legacy.lifecycle?.durationsMs?.[k]??30*DAY;if(!finite(t)||!positive(d))return NaN;ends.push(t+d);}
    return Math.max(...ends);
  }
  if(typeof module==='object'&&module.exports){module.exports={validate,deadline};return;}
  const root=$('usdAIContent'),summary=$('usdAISummary');if(!root||!summary)return;
  let saved=null,busy=false,status='pending';
  function publish(){globalThis.calatravaUsdAI={state:saved,status};document.dispatchEvent(new Event('calatrava-usd-ai-update'));}
  const num=(n,d=4)=>finite(n)?nfmt(n,d):'—';
  function table(headers,rows){const t=el('table'),h=el('tr'),b=el('tbody');for(const v of headers)h.append(el('th','',v));t.append(add(el('thead'),h));for(const row of rows){const tr=el('tr');for(const v of row)tr.append(el('td','',String(v??'—')));b.append(tr);}t.append(b);return add(el('div','panel table-scroll'),t);}
  function renderUSD(){
    root.replaceChildren();
    if(typeof localMode!=='undefined'&&localMode){summary.textContent='Отдельный облачный файл';root.append(el('p','footnote','USD-first не входит в загруженный локальный снимок.'));return;}
    const gate=deadline(typeof state==='undefined'?null:state);
    if(!saved){summary.textContent=status==='error'?'Ошибка загрузки':finite(gate)&&Date.now()<gate?'Ожидает завершения прежних ИИ-групп':'Ожидает первого облачного снимка';root.append(el('p','footnote',`Не ранее: ${isoFmt(gate)}. До этого момента запросы к модели не отправляются. После запуска — пять независимых портфелей на 30 дней.`));return;}
    const q=saved,last=q.history.at(-1),end=q.startedAt+30*DAY,expired=Date.now()>=end;
    summary.textContent=`5 портфелей · ${num(q.initialUSDT)} USDT каждый · ${q.history.length} снимков · ${expired?'Срок завершён':status==='error'||Date.now()-last.at>2*INTERVAL?'Снимок устарел':'Промежуточные результаты'}`;
    root.append(el('p','footnote',`Старт ${isoFmt(q.startedAt)} · последний снимок ${isoFmt(last.at)} · окончание ${isoFmt(end)} · пропущено слотов: ${q.missedSlots}.`));
    const b=q.stats.holdBTC.pnlPct,c=q.stats.holdUSDT.pnlPct;
    root.append(table(['Участник','Капитал USDT','Доходность','Δ BTC, п.п.','Δ USDT, п.п.','Просадка','Покупки / продажи','Комиссии'],[...ids].sort((a,b)=>q.stats[b].equity-q.stats[a].equity).map(k=>{const s=q.stats[k];return [names[k],num(s.equity),signed(s.pnlPct,3),num(s.pnlPct-b,3),num(s.pnlPct-c,3),num(s.maxDrawdownPct,3)+'%',`${s.buys} / ${s.sells}`,num(s.fees)];})));
    root.append(el('p','footnote',`Запросов: ${q.history.reduce((n,h)=>n+h.attempts,0)} · раундов с ошибкой модели: ${q.history.filter(h=>h.error).length}. Риск-выход может исполниться при парном пропуске ИИ. Проверка стопа раз в 6 часов, не непрерывно.`));
    root.append(table(['Время','Участник','Действие','Результат','Причина / ошибка'],q.history.slice(-6).reverse().flatMap(h=>ids.slice(0,3).map(k=>{const o=h.outcomes?.[k];return [isoFmt(h.at),names[k],o?.action,o?.outcome,[o?.reason,h.error].filter(Boolean).join(' · ')];}))));
    const raw=el('a','','Исходные данные USD-first ↗');raw.href=URL;raw.target='_blank';raw.rel='noopener noreferrer';root.append(raw);
  }
  async function refreshUSD(){if(busy)return;busy=true;try{const r=await fetch(URL+'?t='+Date.now(),{cache:'no-store',signal:AbortSignal.timeout(20000)});if(r.status===404&&!saved){status='pending';return;}if(!r.ok)throw Error('HTTP '+r.status);saved=validate(await r.json());status='ok';}catch{status='error';}finally{busy=false;renderUSD();publish();}}
  const previous=render;render=function(...args){const out=previous.apply(this,args);try{renderUSD();}catch(e){root.replaceChildren(el('p','notice','USD-first: '+e.message));}return out;};
  $('refresh')?.addEventListener('click',refreshUSD);renderUSD();refreshUSD();setInterval(()=>{if(!document.hidden)refreshUSD();},180000);
})();
