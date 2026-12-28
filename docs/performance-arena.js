/* Read-only evaluation of matched paper portfolios. No network or trading calls. */
'use strict';
(() => {
  const EPS=1e-6, DAY=86400000;
  const groups=[
    ['main','Основной ИИ','buyAndHold','cash',{baseline:'Baseline',withNews:'With News'}],
    ['quant','Quant','holdBTC','holdUSDT',{meanReversion:'Mean Reversion',momentum:'Momentum'}],
    ['hedge','Hedge','holdBTC','holdUSDT',{independent:'Independent',hedgeFund:'Hedge Fund'}],
    ['competitive','Competitive','holdBTC','holdUSDT',{independent:'Independent',competitive:'Competitive'}],
    ['hybrid','Hybrid','holdBTC','holdUSDT',{momentum:'Momentum',hybrid:'Hybrid AI'}],
    ['regime','Market Regime','holdBTC','holdUSDT',{crossEMA50_200:'EMA50/200',priceEMA50Band:'EMA50 Band',volatilityEMA50:'Volatility EMA50'}],
    ['adaptive','Adaptive','holdBTC','holdUSDT',{adaptiveTwoSleeves:'Adaptive 50/50',crossEMA50_200:'EMA50/200',priceEMA50Band:'EMA50 Band'}]
  ];
  const finalistNames={'cross-baseline':'EMA Cross · original','cross-optimized':'EMA Cross · Optuna','band-baseline':'EMA Band · original','band-optimized':'EMA Band · Optuna','volatility-baseline':'Volatility EMA · original','volatility-optimized':'Volatility EMA · Optuna','adaptive-baseline':'Adaptive · original','adaptive-optimized':'Adaptive · Optuna','band-stop5':'EMA Band + Stop5','band-vol2-stop5':'EMA Band + Vol2 + Stop5','volatility-stop5':'Volatility EMA + Stop5','volatility-vol2-stop5':'Volatility EMA + Vol2 + Stop5'};
  const finite=Number.isFinite;
  function evaluate(s,finalists,usdAI){
    return [...groups,['finalists','Finalists','holdBTC-baseline','holdUSDT-baseline',finalistNames],['usdAI','USD-first AI','holdBTC','holdUSDT',{btcObjective:'BTC Objective',usdObjective:'USD Objective',usdRisk:'USD Risk'}]].map(([key,label,btcKey,cashKey,names])=>{
      const q=key==='usdAI'?usdAI:key==='finalists'?finalists:key==='main'?s:s?.[key];
      if(!q)return {key,label,status:'pending'};
      try{
        const last=q.history?.at(-1), separate=key==='finalists'||key==='usdAI', start=key==='main'||separate?q.startedAt:Date.parse(q.startedAt), end=key==='finalists'?last?.[1]:key==='usdAI'?last?.at:Date.parse(last?.at), initial=q.initialUSDT;
        if(key==='finalists'&&(q.version!=='finalists-live-v1'||q.intervalMs!==900000||q.initialBTC!==.0011||q.durationMs!==365*DAY||!Array.isArray(q.configs)||q.configs.length!==14||new Set(q.configs.map(x=>x.id)).size!==14||![btcKey,cashKey,...Object.keys(names)].every(id=>q.configs.some(c=>c.id===id))))throw Error('Некорректная группа Finalists');
        if(key==='usdAI'&&(q.version!=='usd-ai-v1'||q.config?.interval!==21600000||q.config?.duration!==30*DAY||q.config?.initialBTC!==.0011||!Array.isArray(q.config?.arms)||q.config.arms.length!==5||new Set(q.config.arms).size!==5||![btcKey,cashKey,...Object.keys(names)].every(id=>q.config.arms.includes(id))))throw Error('Некорректная группа USD-first AI');
        if(!last||!finite(start)||!finite(end)||end<start||!finite(initial)||initial<=0)throw Error('Нет сопоставимого периода');
        const stats=key==='adaptive'||separate?q.stats:last.stats;
        const read=k=>{
          const v=stats?.[k];
          if(!v||!finite(v.equity)||v.equity<0||!finite(v.maxDrawdownPct)||v.maxDrawdownPct<0||!finite(v.fees)||v.fees<0||!Number.isSafeInteger(v.buys)||v.buys<0||!Number.isSafeInteger(v.sells)||v.sells<0)throw Error('Недостаточно статистики: '+k);
          return {equity:v.equity,ret:100*(v.equity/initial-1),dd:v.maxDrawdownPct,fees:v.fees,trades:v.buys+v.sells,buys:v.buys,sells:v.sells};
        };
        const btc=read(btcKey), cash=read(cashKey), days=(end-start)/DAY;
        const duration=key==='usdAI'?q.config.duration:separate?q.durationMs:s.lifecycle?.durationsMs?.[key]??(s.lifecycle&&(key==='regime'||key==='adaptive')?365*DAY:s.settings?.durationMs);
        const deadline=(separate||s.lifecycle||key==='main')?start+duration:s.startedAt+duration;
        const rows=Object.entries(names).map(([id,name])=>{
          const v=read(id), deltaBTC=v.ret-btc.ret,deltaCash=v.ret-cash.ret;
          const verdict=v.ret>EPS&&deltaBTC>EPS&&deltaCash>EPS?'both':v.ret<=EPS?'no-profit':'below-control';
          return {id,name,...v,deltaBTC,deltaCash,verdict};
        }).sort((a,b)=>b.ret-a.ret);
        return {key,label,status:'ok',start,end,deadline,days,initial,btc,cash,rows,steps:q.history.length};
      }catch(error){return {key,label,status:'invalid',error:error.message};}
    });
  }
  // Export the pure evaluation function for Node's isolated tests; no DOM required.
  if(typeof module==='object'&&module.exports){module.exports={evaluate};return;}
  const labels={both:'Плюс и выше обоих контролей', 'no-profit':'Нет чистого роста USDT','below-control':'Не выше обоих контролей'};
  function localModeSafe(){return typeof localMode!=='undefined'&&localMode;}
  function renderPerformance(){
    const root=$('performanceContent');root.replaceChildren();
    const snapshot=globalThis.calatravaFinalists, usdSnapshot=globalThis.calatravaUsdAI;
    const result=evaluate(state,localModeSafe()?undefined:snapshot?.state,localModeSafe()?undefined:usdSnapshot?.state), valid=result.filter(g=>g.status==='ok'), all=valid.flatMap(g=>g.rows);
    set('performanceSummary',`${all.length} сравниваемых участников · ${valid.length} групп · ${all.filter(r=>r.verdict==='both').length} в плюсе и выше обоих контролей на последних снимках`);
    root.append(el('p','footnote','Каждая группа сравнивается только со своими Hold BTC и Hold USDT на одинаковом интервале. Доходность уже включает учтённые издержки; комиссии показаны отдельно и повторно не вычитаются. Разница в процентных пунктах (п.п.).'));
    for(const g of result){
      const panel=el('div','decision-box');panel.append(el('strong','',g.label));
      if(g.status!=='ok'){panel.append(el('p','footnote',g.status==='pending'?(['finalists','usdAI'].includes(g.key)&&localModeSafe()?'Отдельный облачный файл не включён в локальный снимок.':g.key==='finalists'&&snapshot?.status==='error'?'Не удалось загрузить отдельный файл Finalists.':g.key==='usdAI'&&usdSnapshot?.status==='error'?'Не удалось загрузить USD-first AI.':g.key==='usdAI'?'Ожидает завершения старых ИИ-групп и первого снимка.':'Ожидает первого успешного раунда.'):'Сравнение недоступно: '+g.error));root.append(panel);continue;}
      const expired=finite(g.deadline)&&Date.now()>=g.deadline;
      if(g.key==='finalists'&&(snapshot?.status==='error'||(!expired&&Date.now()-g.end>30*60000)))panel.append(el('p','notice','Последний сохранённый снимок Finalists; данные устарели или обновление не удалось.'));
      if(g.key==='usdAI'&&(usdSnapshot?.status==='error'||(!expired&&Date.now()-g.end>12*3600000)))panel.append(el('p','notice','Последний сохранённый снимок USD-first AI; данные устарели или обновление не удалось.'));
      panel.append(el('p','footnote',`${isoFmt(g.start)} — ${isoFmt(g.end)} · ${nfmt(g.days,1)} дн. · ${g.steps} снимков · старт ${nfmt(g.initial,4)} USDT · ${expired?'Срок завершён':'Промежуточные результаты'}`));
      panel.append(el('p','footnote',`Контроли: Hold BTC ${signed(g.btc.ret,3)} · Hold USDT ${signed(g.cash.ret,3)}. ${g.days<30?'Менее 30 дней наблюдений; вывод об устойчивости преждевременен.':'Даже длительный период не доказывает устойчивость.'}`));
      const table=el('table'),head=el('tr');for(const name of ['Стратегия','Капитал USDT','Доходность','Δ к BTC, п.п.','Δ к USDT, п.п.','Макс. просадка','Покупки / продажи','Комиссии USDT','Оценка'])head.append(el('th','',name));table.append(add(el('thead'),head));
      const body=el('tbody');
      const colored=(v,percent=false)=>{const t=el('td','mono',percent?signed(v,3):`${v>EPS?'+':v<-EPS?'−':''}${nfmt(Math.abs(v),3)}`);tint(t,Math.abs(v)<=EPS?0:v);return t;};
      for(const r of g.rows){const tr=el('tr');add(tr,el('td','',r.name),el('td','mono',nfmt(r.equity,4)),colored(r.ret,true),colored(r.deltaBTC),colored(r.deltaCash),el('td','mono',nfmt(r.dd,3)+'%'),el('td','mono',`${r.buys} / ${r.sells}`),el('td','mono',nfmt(r.fees,4)),el('td','',labels[r.verdict]+(r.trades===0?' · без сделок':'')));body.append(tr);}
      table.append(body);panel.append(add(el('div','table-scroll'),table));root.append(panel);
    }
    root.append(el('p','footnote','Оценка описывает сохранённые результаты, не является сигналом к торговле, не выбирает победителя автоматически и не разрешает реальные сделки.'));
  }
  const original=render;
  render=function(...args){const result=original.apply(this,args);try{renderPerformance();}catch(error){$('performanceContent').replaceChildren(el('p','notice','Performance: '+error.message));}return result;};
  if(typeof document!=='undefined')for(const event of ['calatrava-finalists-update','calatrava-usd-ai-update'])document.addEventListener(event,()=>{if(state)renderPerformance();});
  if(state)renderPerformance();
})();
