/* Calatrava Arena v0.22: read-only market regime cohort. Loaded after app.js. */
'use strict';
(() => {
  const agents = {
    crossEMA50_200: { name:'EMA50/200', desc:'Пересечение дневных EMA50 и EMA200', color:'#8aade2' },
    priceEMA50Band: { name:'EMA50 Band', desc:'Цена / EMA50 · диапазон ±2%', color:'#c7a2e0' },
    volatilityEMA50: { name:'Volatility EMA50', desc:'Цена / EMA50 · адаптивный диапазон', color:'#e09591' },
    holdBTC: { name:'Hold BTC · Regime', desc:'Контроль: исходные BTC', color:'#e2ae62' },
    holdUSDT: { name:'Hold USDT · Regime', desc:'Контроль: начальная конвертация', color:'#80c6a5' },
  };
  const keys = Object.keys(agents), dayMs = 86400000;
  let field = 'pnlPct', auditLimit = 8;
  const metrics = ['equity','equityBTC','pnlPct','pnlBtcPct','cash','fees','slippageCost','maxDrawdownPct','maxDrawdownBtcPct','buys','sells'];
  const dayLabel = v => new Date(v).toISOString().slice(0,10) + ' UTC';
  const actionText = d => d?.reason === 'Not a daily decision slot' ? 'До следующего дневного сигнала' : d?.reason === 'Daily regime: BTC' ? 'Целевая позиция — BTC' : d?.reason === 'Daily regime: cash' ? 'Целевая позиция — USDT' : d?.reason === 'Already allocated to daily target' ? 'Портфель уже соответствует сигналу' : d?.reason || '—';
  function validateRegime(q) {
    if(q.version !== 'regime-live-v1' || !Number.isFinite(q.initialUSDT) || q.initialUSDT <= 0 || !Number.isFinite(q.initialBTC) || q.initialBTC <= 0 || !Number.isFinite(Date.parse(q.startedAt)) || !Array.isArray(q.history) || !q.history.length) throw new Error('Неподдерживаемое состояние Regime');
    let prior = -Infinity;
    for(const h of q.history){
      if(!Number.isInteger(h.slot)||h.slot<=prior||!Number.isFinite(Date.parse(h.at))) throw new Error('Некорректное время раунда Regime');
      prior=h.slot;
      if(h.decisionDay!==null && (!Number.isFinite(h.decisionDay)||h.decisionDay%dayMs!==0||!h.signal))throw new Error('Некорректный дневной сигнал Regime');
      for(const k of keys){const v=h.stats?.[k];if(!v||!metrics.every(f=>Number.isFinite(v[f]))||!v.positions||!h.decisions?.[k]||!h.outcomes?.[k])throw new Error('Нет статистики Regime: '+k);}
    }
    if(q.history.at(-1).slot!==q.lastSlot)throw new Error('Некорректный последний раунд Regime');
  }
  function renderCards(q, last, latestDay, root){
    const grid=el('div','agent-grid');
    const order=keys.slice().sort((a,b)=>last.stats[b][field]-last.stats[a][field]);
    let prior,rank=1;
    for(const [i,k] of order.entries()){
      const a=agents[k],v=last.stats[k],d=last.decisions[k],o=last.outcomes[k];
      if(i&&Math.abs(v[field]-prior)>1e-9)rank=i+1;prior=v[field];
      const card=el('article','panel agent');card.style.setProperty('--agent',a.color);
      add(card,add(el('div','agent-top'),add(el('div','agent-name'),swatch(a.color),el('span','',a.name)),el('span','rank',`#${rank}`)),el('div','agent-desc',a.desc));
      add(card,add(el('div','agent-equity',nfmt(v.equity,4)),el('small','',' USDT')));
      const usd=el('span','',signed(v.pnlPct)+' USDT'),btc=el('span','',signed(v.pnlBtcPct)+' BTC');tint(usd,v.pnlPct);tint(btc,v.pnlBtcPct);card.append(add(el('div','agent-pnl mono'),usd,btc));
      const holdings=Object.entries(v.positions).filter(([,qty])=>qty>1e-10).map(([sym,qty])=>`${cleanSymbol(sym)} ${nfmt(qty,8)}`).join(' · ');
      const delta=v.pnlPct-last.stats.holdBTC.pnlPct,deltaEl=el('strong','',signed(delta,3).replace('%',' п.п.'));tint(deltaEl,delta);
      add(card,add(el('div','agent-stats'),statLine('BTC-эквивалент',sats(v.equityBTC)+' sats'),statLine('USDT',nfmt(v.cash,4)),statLine('Позиции',holdings||'—'),statLine('Макс. просадка USDT',nfmt(v.maxDrawdownPct,3)+'%'),statLine('Макс. просадка BTC',nfmt(v.maxDrawdownBtcPct,3)+'%'),statLine('Покупки / продажи',`${v.buys} / ${v.sells}`),statLine('Комиссии',nfmt(v.fees,4)+' USDT'),statLine('Проскальзывание',nfmt(v.slippageCost,4)+' USDT'),add(el('div','stat-line'),el('span','','Относительно Hold BTC'),deltaEl)));
      const box=add(el('div','decision-box'),actionChip(d.action,d.symbol),el('div','footnote',outcomeLabel(o.outcome)),el('p','',actionText(d)));
      if(latestDay&&latestDay!==last&&k!=='holdBTC'&&k!=='holdUSDT'){
        const prev=latestDay.decisions[k];add(box,el('div','footnote',`Дневное решение · ${isoFmt(latestDay.at)}`),actionChip(prev.action,prev.symbol),el('p','',actionText(prev)));
      }
      card.append(box);grid.append(card);
    }
    root.append(grid);
  }
  function renderPerformance(q,last,root){
    const panel=el('div','panel'),legend=el('div','legend');panel.style.marginTop='12px';
    const unit=field==='pnlPct'?'USDT':'BTC';panel.append(add(el('div','section-head'),el('h2','',`Доходность Regime в ${unit}`)));
    for(const k of keys)legend.append(add(el('span','agent-name'),swatch(agents[k].color),el('span','',agents[k].name)));
    const wrap=el('div','chart-wrap'),svg=svgEl('svg',{viewBox:'0 0 640 220',role:'img','aria-label':`Динамика доходности пяти участников Regime в ${unit}`});
    let lo=0,hi=0;for(const h of q.history)for(const k of keys){const v=h.stats[k][field];lo=Math.min(lo,v);hi=Math.max(hi,v);}
    const padding=Math.max(.05,(hi-lo)*.12);lo-=padding;hi+=padding;
    const t0=Date.parse(q.startedAt),t1=Date.parse(last.at),x=t=>t0===t1?340:60+560*(t-t0)/(t1-t0),y=v=>190-165*(v-lo)/(hi-lo);
    for(let i=0;i<=4;i++){const v=lo+(hi-lo)*i/4,yy=y(v);svg.append(svgEl('line',{x1:60,x2:620,y1:yy,y2:yy,stroke:'#30363e','stroke-dasharray':'3 5'}),svgEl('text',{x:54,y:yy+4,'text-anchor':'end',fill:'#929aa5','font-size':11},signed(v,2)));}
    svg.append(svgEl('line',{x1:60,x2:620,y1:y(0),y2:y(0),stroke:'#78746b','stroke-dasharray':'4 4'}));
    // Draw passive controls first, so identical active curves can still be identified in the legend/cards.
    for(const k of ['holdBTC','holdUSDT','crossEMA50_200','priceEMA50Band','volatilityEMA50']){
      const points=[[x(t0),y(0)],...q.history.map(h=>[x(Date.parse(h.at)),y(h.stats[k][field])])],color=agents[k].color;
      const path=svgEl('path',{d:points.map(([xx,yy],i)=>`${i?'L':'M'}${xx},${yy}`).join(' '),fill:'none',stroke:color,'stroke-width':2,...(k.startsWith('hold')?{'stroke-dasharray':'5 4'}:{})});
      path.append(svgEl('title',{},agents[k].name));svg.append(path,svgEl('circle',{cx:points.at(-1)[0],cy:points.at(-1)[1],r:3,fill:color}));
    }
    svg.append(svgEl('text',{x:60,y:211,fill:'#929aa5','font-size':10},dateFmt(t0)));if(t0!==t1)svg.append(svgEl('text',{x:620,y:211,'text-anchor':'end',fill:'#929aa5','font-size':10},dateFmt(t1)));
    wrap.append(svg);add(panel,legend,wrap,el('p','footnote','Собственная точка старта группы. Пунктир — контрольные портфели. Совпадающие линии могут перекрываться. Точки — сохранённые снимки, не непрерывные котировки.'));root.append(panel);
  }
  function renderAudit(q,last,days,root){
    const panel=el('div','panel');panel.style.marginTop='12px';panel.append(el('h2','','Regime · дневные сигналы и сделки'));
    const missed=days.reduce((sum,h)=>sum+(h.missedDays||0),0);
    panel.append(el('p','footnote',`Дневных решений: ${days.length} · пропущенных дней между решениями: ${missed} · запросов LLM: 0. Часовые снимки без нового сигнала не входят в этот журнал.`));
    for(const h of days.slice(-auditLimit).reverse()){
      const d=el('details','decision-box');d.open=h===days.at(-1);const s=h.signal;
      const delay=Number.isFinite(h.decisionDelayMinutes)?nfmt(h.decisionDelayMinutes,1)+' мин':'—';
      d.append(el('summary','',`${dayLabel(h.decisionDay)} · решение ${dateFmt(h.at)} · задержка ${delay}`));
      const values=el('div','agent-stats');add(values,statLine('Закрытие BTC',nfmt(s.close,2)+' USDT'),statLine('EMA20',nfmt(s.ema20,2)),statLine('EMA50',nfmt(s.ema50,2)),statLine('EMA200',nfmt(s.ema200,2)),statLine('Волатильность 20д',nfmt(s.vol20*100,2)+'%'),statLine('Адаптивный диапазон',Number.isFinite(s.vol20)?'±'+nfmt(Math.max(.01,s.vol20)*100,2)+'%':'—'));d.append(values);
      for(const k of keys){const decision=h.decisions[k],o=h.outcomes[k];const line=add(el('div','decision-box'),el('strong','',agents[k].name),actionChip(decision.action,decision.symbol),el('p','',`${outcomeLabel(o.outcome)} · ${actionText(decision)}`));
        if(o.outcome==='simulated fill')line.append(el('p','footnote',`${nfmt(o.quantity,8)} BTC @ ${nfmt(o.executionPrice,2)} · объём ${nfmt(o.valueUSDT,4)} USDT · остаток USDT ${nfmt(o.cashAfter,4)}`));d.append(line);}
      panel.append(d);
    }
    if(days.length>auditLimit){const more=el('button','button','Показать ещё дневные решения');more.type='button';more.addEventListener('click',()=>{auditLimit+=8;renderRegime();});panel.append(more);}
    root.append(panel);
  }
  function renderRegime(){
    const root=$('regimeContent'),q=state?.regime;root.replaceChildren();
    if(!q){set('regimeSummary','Отдельная группа с одинаковым стартом.');root.append(el('p','empty','Участники появятся после первого сохранённого раунда v0.21.'));return;}
    validateRegime(q);const last=q.history.at(-1),days=q.history.filter(h=>h.decisionDay!==null),latestDay=days.at(-1);
    set('regimeSummary',`Старт ${isoFmt(q.startedAt)} · ${sats(q.initialBTC)} sats / ${nfmt(q.initialUSDT,4)} USDT · ${q.history.length} снимков · дневные сигналы UTC`);
    const next=latestDay?dayLabel(latestDay.decisionDay+dayMs):'—';
    const ended=state.lifecycle&&Date.now()>=Date.parse(q.startedAt)+state.lifecycle.durationsMs.regime;
    root.append(el('p','footnote',ended?`Последний снимок: ${isoFmt(last.at)}. Группа завершена; дальнейших решений нет.`:`Последний снимок: ${isoFmt(last.at)}. Следующий сигнал — не раньше ${next} (00:00 UTC), на первом доступном раунде. Срок группы указан в разделе «Сроки экспериментов».`));
    if(state.lastSlot>q.lastSlot&&(!state.lifecycle||Date.now()<Date.parse(q.startedAt)+state.lifecycle.durationsMs.regime))root.append(el('p','notice','Последний снимок Regime отстаёт от основного турнира. Проверь логи GitHub Actions.'));
    const label=el('label','select-label','Рейтинг и график '),select=el('select');select.setAttribute('aria-label','Единица доходности Regime');for(const [value,text] of [['pnlPct','по USDT'],['pnlBtcPct','по BTC']]){const option=el('option','',text);option.value=value;select.append(option);}select.value=field;select.addEventListener('change',()=>{field=select.value;renderRegime();});label.append(select);root.append(add(el('div','section-head'),label));
    renderCards(q,last,latestDay,root);renderPerformance(q,last,root);renderAudit(q,last,days,root);
    root.append(el('p','footnote','Виртуальные портфели. Доходность не гарантирована. Группы с разными датами старта сравниваются только со своими контрольными портфелями.'));
  }
  function safeRender(){try{renderRegime();}catch(error){$('regimeContent').replaceChildren(el('p','notice','Regime: '+error.message));}}
  // app.js is a classic deferred script. Reuse its state and render lifecycle without another fetch.
  const originalRender=render;
  render=function(...args){const result=originalRender.apply(this,args);safeRender();return result;};
  if(state) safeRender();
})();
