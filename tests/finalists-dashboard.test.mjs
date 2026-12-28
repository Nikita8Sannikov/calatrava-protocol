import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const text=readFileSync(new URL('../docs/cohort-lifecycle.js',import.meta.url),'utf8');
class E{constructor(tag,value){this.tag=tag;this.value=value;this.children=[];this.textContent=value??'';}append(...n){this.children.push(...n);}replaceChildren(...n){this.children=n;}querySelectorAll(){return [];} }
test('independent finalists lifecycle appears, refreshes, reports stale and local mode',()=>{
  const now=Date.parse('2026-12-28T12:20:00Z'),start=now-1000;
  const nodes={lifecycleContent:new E('div')};let handler;
  const ctx={state:{startedAt:start,settings:{durationMs:30*86400000},history:[{at:new Date(start).toISOString()}]},localMode:false,render(){},health(){},document:{addEventListener(n,f){handler=f;}},$:id=>nodes[id],set(){},isoFmt:String,nfmt:String,el:(t,c,v)=>new E(t,v),add:(p,...c)=>(p.append(...c),p),statLine:(k,v)=>new E('span',k+': '+v),Date:class extends Date{static now(){return now;}}};
  vm.createContext(ctx);vm.runInContext(text,ctx);
  const card=()=>nodes.lifecycleContent.children[0].children[7];
  assert.match(card().children[0].textContent,/Ожидает запуска/);
  ctx.calatravaFinalists={status:'ok',state:{startedAt:start,durationMs:365*86400000,history:[[1,start]]}};handler();
  assert.match(card().children[0].textContent,/Работает/);assert.equal(nodes.lifecycleContent.children[0].children.length,8);
  ctx.calatravaFinalists.status='error';handler();assert.match(card().children[0].textContent,/Снимок устарел/);
  ctx.localMode=true;handler();assert.match(card().children[0].textContent,/Отдельный облачный файл/);
});
