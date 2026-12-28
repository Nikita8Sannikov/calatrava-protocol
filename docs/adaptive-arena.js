/* Read-only dashboard extension: own matched cohort, no additional network requests. */
'use strict';
(() => {
  const labels={adaptiveTwoSleeves:['Adaptive 50/50','#e09591','Два независимых полупортфеля'],crossEMA50_200:['EMA50/200','#8aade2','Контроль медленного сигнала'],priceEMA50Band:['EMA50 Band','#c7a2e0','Контроль быстрого сигнала'],holdBTC:['Hold BTC','#e2ae62','Пассивный контроль'],holdUSDT:['Hold USDT','#80c6a5','Пассивный контроль']};
  const keys=Object.keys(labels),day=86400000;
  function renderAdaptive(){
    const root=$('adaptiveContent'),q=state.adaptive;root.replaceChildren();
    if(!q){set('adaptiveSummary','Самостоятельная группа с одинаковым стартом.');root.append(el('p','empty','Ожидает первого успешного раунда v0.29.'));return;}
    if(q.version!=='adaptive-live-v1'||!Number.isFinite(q.initialUSDT)||q.initialUSDT<=0||!Array.isArray(q.history)||!q.history.length||!Array.isArray(q.daily)||!q.daily.length||!keys.every(k=>Number.isFinite(q.stats?.[k]?.equity)))throw Error('Некорректные данные Adaptive');
    const last=q.history.at(-1),signal=q.daily.at(-1),end=Date.parse(q.startedAt)+(state.lifecycle?.durationsMs?.adaptive??365*day),expired=Date.now()>=end;
    set('adaptiveSummary',`Старт ${isoFmt(q.startedAt)} · ${sats(q.initialBTC)} sats / ${nfmt(q.initialUSDT,4)} USDT · ${q.history.length} снимков · ${expired?'Завершён':'Срок до '+isoFmt(end)}`);
    root.append(el('p','footnote',`Последний снимок ${isoFmt(last.at)} · пропущено дней: ${q.daily.reduce((s,h)=>s+h.missedDays,0)}. Сравниваем только участников этой группы. Доли не ребалансируются.`));
    const grid=el('div','agent-grid');let prior,rank=1;
    for(const [i,k] of keys.slice().sort((a,b)=>q.stats[b].pnlPct-q.stats[a].pnlPct).entries()){
      const [name,color,desc]=labels[k],v=q.stats[k],card=el('article','panel agent');card.style.setProperty('--agent',color);
      if(i&&Math.abs(v.pnlPct-prior)>1e-9)rank=i+1;prior=v.pnlPct;
      add(card,add(el('div','agent-top'),add(el('div','agent-name'),swatch(color),el('span','',name)),el('span','rank',`#${rank}`)),el('div','agent-desc',desc),add(el('div','agent-equity',nfmt(v.equity,4)),el('small','',' USDT')));
      const usd=el('span','',signed(v.pnlPct)+' USDT'),btc=el('span','',signed(v.pnlBtcPct)+' BTC');tint(usd,v.pnlPct);tint(btc,v.pnlBtcPct);card.append(add(el('div','agent-pnl mono'),usd,btc));
      add(card,add(el('div','agent-stats'),statLine('BTC',nfmt(v.btc,8)),statLine('USDT',nfmt(v.cash,4)),statLine('Макс. просадка USDT',nfmt(v.maxDrawdownPct,3)+'%'),statLine('Покупки / продажи',`${v.buys} / ${v.sells}`),statLine('Комиссии',nfmt(v.fees,4)+' USDT'),statLine('Проскальзывание',nfmt(v.slippageCost,4)+' USDT')));
      if(k==='adaptiveTwoSleeves')for(const [s,label] of [['sleeveSlow','EMA50/200'],['sleeveFast','EMA50 Band']]){const p=q.accounts[s],o=signal.outcomes[s];card.append(add(el('div','decision-box'),el('strong','',label),statLine('Цель',signal.targets[s]?'BTC':'USDT'),statLine('BTC / USDT',`${nfmt(p.positions.BTCUSDT,8)} / ${nfmt(p.cash,4)}`),actionChip(o.action,o.symbol),el('p','footnote',outcomeLabel(o.outcome))));}
      grid.append(card);
    }
    root.append(grid);
    const chart=el('div','panel'),legend=el('div','legend'),wrap=el('div','chart-wrap'),svg=svgEl('svg',{viewBox:'0 0 640 220',role:'img','aria-label':'Доходность Adaptive и контрольных участников в USDT'});
    chart.style.marginTop='12px';chart.append(el('h2','','Доходность в USDT'));
    const ret=(h,k)=>100*(h.equities[k]/q.initialUSDT-1);let lo=0,hi=0;
    for(const h of q.history)for(const k of keys){const v=ret(h,k);if(!Number.isFinite(v))throw Error('Некорректная история Adaptive');lo=Math.min(lo,v);hi=Math.max(hi,v);}
    const pad=Math.max(.05,(hi-lo)*.12);lo-=pad;hi+=pad;const t0=Date.parse(q.startedAt),t1=Date.parse(last.at),x=t=>t1===t0?340:60+560*(t-t0)/(t1-t0),y=v=>190-165*(v-lo)/(hi-lo);
    for(let i=0;i<=4;i++){const v=lo+(hi-lo)*i/4,yy=y(v);svg.append(svgEl('line',{x1:60,x2:620,y1:yy,y2:yy,stroke:'#30363e','stroke-dasharray':'3 5'}),svgEl('text',{x:54,y:yy+4,'text-anchor':'end',fill:'#929aa5','font-size':11},signed(v,2)));}
    for(const k of keys){const [name,color]=labels[k];legend.append(add(el('span','agent-name'),swatch(color),el('span','',name)));const points=[[x(t0),y(0)],...q.history.map(h=>[x(Date.parse(h.at)),y(ret(h,k))])];svg.append(svgEl('path',{d:points.map(([xx,yy],i)=>`${i?'L':'M'}${xx},${yy}`).join(' '),fill:'none',stroke:color,'stroke-width':2,...(k.startsWith('hold')?{'stroke-dasharray':'5 4'}:{})}),svgEl('circle',{cx:points.at(-1)[0],cy:points.at(-1)[1],r:3,fill:color}));}
    svg.append(svgEl('text',{x:60,y:211,fill:'#929aa5','font-size':10},dateFmt(t0)));if(t0!==t1)svg.append(svgEl('text',{x:620,y:211,'text-anchor':'end',fill:'#929aa5','font-size':10},dateFmt(t1)));wrap.append(svg);add(chart,legend,wrap,el('p','footnote','Пунктир — контрольные портфели. Совпадающие линии могут перекрываться.'));root.append(chart);
    const journal=el('div','panel');journal.style.marginTop='12px';journal.append(el('h2','','Дневные сигналы и сделки'));
    for(const h of q.daily.slice(-8).reverse()){const d=el('details','decision-box');d.open=h===signal;d.append(el('summary','',isoFmt(h.at)),el('p','footnote',`Закрытие ${nfmt(h.signal.close,2)} · EMA50 ${nfmt(h.signal.ema50,2)} · EMA200 ${nfmt(h.signal.ema200,2)}`));for(const [k,label] of [['sleeveSlow','EMA50/200'],['sleeveFast','EMA50 Band']]){const o=h.outcomes[k];d.append(add(el('div','stat-line'),el('span','',label),actionChip(o.action,o.symbol)),el('p','footnote',outcomeLabel(o.outcome)));}journal.append(d);}root.append(journal);
  }
  const original=render;render=function(...args){const result=original.apply(this,args);try{renderAdaptive();}catch(error){$('adaptiveContent').replaceChildren(el('p','notice','Adaptive: '+error.message));}return result;};
  if(state)renderAdaptive();
})();
