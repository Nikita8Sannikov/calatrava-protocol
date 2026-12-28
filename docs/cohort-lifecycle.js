/* Read-only extension of the existing Arena. No additional network requests. */
'use strict';
(() => {
  const labels={main:'Основной ИИ',quant:'Quant',hedge:'Hedge',competitive:'Competitive',hybrid:'Hybrid',regime:'Market Regime · EMA',adaptive:'Adaptive · 50/50'};
  const keys=Object.keys(labels), day=86400000;
  function info(k){
    const q=k==='main'?state:state[k], duration=state.lifecycle?.durationsMs?.[k]??(k==='adaptive'?365*day:state.settings.durationMs);
    const start=k==='main'?state.startedAt:Date.parse(q?.startedAt??'');
    const end=k==='main'||state.lifecycle?start+duration:state.startedAt+state.settings.durationMs;
    const last=q?.history?.at(-1), now=Date.now();
    const active=Number.isFinite(start)&&now<end;
    return {k,start,end,duration,last,active,status:Number.isFinite(start)?(active?'Работает':'Завершён'):(now<state.startedAt+state.settings.durationMs?'Ожидает запуска':'Не запущен')};
  }
  function renderLifecycle(){
    const root=$('lifecycleContent');root.replaceChildren();
    const lastAt=state.lifecycle?.lastAt??state.history.at(-1).at;
    set('lifecycleSummary',`Последний шаг планировщика: ${isoFmt(lastAt)} · ${state.lifecycle?'Независимые сроки':'Старый режим до первого шага v0.24'}`);
    const rows=el('div','system-grid');
    for(const k of keys){const x=info(k), card=el('div','decision-box');add(card,el('strong','',labels[k]+' · '+x.status),statLine('Старт',isoFmt(x.start)),statLine('Окончание',isoFmt(x.end)),statLine('Последний снимок',isoFmt(x.last?.at)),statLine('Срок',state.lifecycle||k==='main'?nfmt(x.duration/day,0)+' дн.':'Общий срок Main'));rows.append(card);}
    const snapshot=globalThis.calatravaFinalists, q=localMode?null:snapshot?.state;
    const last=q?.history?.at(-1)?.[1], deadline=q?q.startedAt+q.durationMs:NaN;
    const statusText=localMode?'Отдельный облачный файл':!q?(snapshot?.status==='error'?'Ошибка загрузки':'Ожидает запуска'):Date.now()>=deadline?'Завершён':snapshot?.status==='error'||Date.now()-last>30*60000?'Снимок устарел':'Работает';
    const finalistCard=el('div','decision-box');
    add(finalistCard,el('strong','','Finalists · '+statusText),statLine('Старт',isoFmt(q?.startedAt)),statLine('Окончание',isoFmt(deadline)),statLine('Последний снимок',isoFmt(last)),statLine('Срок','365 дн. · 15 мин'));
    rows.append(finalistCard);
    const u=globalThis.calatravaUsdAI, uq=localMode?null:u?.state, uLast=uq?.history?.at(-1)?.at, uEnd=uq?uq.startedAt+uq.config.duration:NaN;
    const gate=Math.max(...['main','hedge','competitive','hybrid'].map(info).filter(x=>Number.isFinite(x.start)&&Number.isFinite(x.end)).map(x=>x.end));
    const uStatus=localMode?'Отдельный облачный файл':!uq?(u?.status==='error'?'Ошибка загрузки':Date.now()<gate?'Ожидает окончания старых ИИ':'Ожидает первого запуска'):Date.now()>=uEnd?'Завершён':u?.status==='error'||Date.now()-uLast>12*3600000?'Снимок устарел':'Работает';
    const usdCard=el('div','decision-box');add(usdCard,el('strong','','USD-first AI · '+uStatus),statLine('Не ранее',isoFmt(gate)),statLine('Старт',isoFmt(uq?.startedAt)),statLine('Окончание',isoFmt(uEnd)),statLine('Последний снимок',isoFmt(uLast)),statLine('Срок','30 дн. · 6 ч'));rows.append(usdCard);root.append(rows);
    if(state.lifecycle?.recentErrors?.length){const detail=el('details','decision-box');detail.append(el('summary','','Последние ошибки планировщика'));for(const e of state.lifecycle.recentErrors.slice(-8).reverse())detail.append(el('p','footnote',`${isoFmt(e.at)} · ${e.errors.join(' · ')}`));root.append(detail);}
    root.append(el('p','footnote','После окончания группы её капитал и последний снимок фиксируются. Не выполняется принудительная продажа. Окончательная оценка берётся из последнего доступного снимка до срока, а не из будущей цены.'));
    if(!state.lifecycle)return;
    for(const k of ['quant','hedge','competitive','hybrid']){
      const x=info(k), content=$(k+'Content');if(!content||!x.last)continue;
      for(const p of content.querySelectorAll(':scope > .footnote'))if(p.textContent.includes('Окончание вместе с основным экспериментом.'))p.textContent=p.textContent.replace('Окончание вместе с основным экспериментом.',`Собственный срок до ${isoFmt(x.end)}.`);
      if(!x.active){for(const p of content.querySelectorAll(':scope > .notice'))if(/раунд.*(пропущен|не сохранён)/i.test(p.textContent))p.remove();for(const p of content.querySelectorAll(':scope > .footnote'))if(p.textContent.includes('Следующее решение'))p.textContent=`Последний снимок ${isoFmt(x.last.at)}. Группа завершена; дальнейших решений нет.`;}
    }
    const x=info('regime');if(x.last&&!x.active){for(const p of $('regimeContent').querySelectorAll(':scope > .footnote'))if(p.textContent.includes('Следующий сигнал'))p.textContent=`Последний снимок: ${isoFmt(x.last.at)}. Группа завершена; дальнейших решений нет.`;}
    set('updated',`Планировщик ${isoFmt(lastAt)} · основной турнир ${isoFmt(state.history.at(-1).at)}`);
    if(!info('main').active){set('progressText',`Основной турнир завершён · последний снимок ${isoFmt(state.history.at(-1).at)}`);const p=$('btcChange');p.textContent+=' · финальный снимок основного турнира';}
  }
  const originalRender=render;
  render=function(...args){const result=originalRender.apply(this,args);try{renderLifecycle();}catch(error){$('lifecycleContent').replaceChildren(el('p','notice','Lifecycle: '+error.message));}return result;};
  const originalHealth=health;
  health=function(...args){const result=originalHealth.apply(this,args);if(!state?.lifecycle||localMode||failed)return result;
    const active=keys.map(info).filter(x=>x.active), pending=keys.map(info).some(x=>x.status==='Ожидает запуска');
    if(!active.length&&!pending){status('Основной планировщик завершён','idle');notice('Группы основного планировщика завершены. Finalists и USD-first AI имеют отдельное расписание и сроки.');}
    else if(Date.now()-Date.parse(state.lifecycle.lastAt)>2*state.settings.intervalMinutes*60000){status('Данные устарели','error');notice(`Последний шаг планировщика ${isoFmt(state.lifecycle.lastAt)}. Проверь GitHub Actions.`,'error');}
    else {status('Данные получены','ok');notice(info('main').active?'':'Основной турнир завершён. Остальные активные группы продолжают работу.');}
    return result;
  };
  for(const event of ['calatrava-finalists-update','calatrava-usd-ai-update'])document.addEventListener(event,()=>{if(state)renderLifecycle();});
  if(state){renderLifecycle();health();}
})();
