// Wire-only observation v2. Never apply this transformation to balances,
// execution inputs, persisted candles, or the strategy's internal state.
export const COMPACT_INPUT_V2 = 'indicators-compact-v2' as const;
export const ROLE_INPUT_V2 = 'role-observation-v2' as const;
export const WIRE_GUIDE = ' Observation v2: tradeMemory is a table; fields names the columns and rows contains chronological entries. null means unavailable. Previous HOLD reasons are omitted, other reasons and news excerpts may be shortened. In compact markets recent15m has four individual closed candles; olderBlocks contains earlier chronological OHLCV aggregates. Indicator calculations use original candles. Use authoritative current portfolio and permitted actions, not rounded memory, for execution feasibility.';

type Obj = Record<string, unknown>;
const obj = (x:unknown): x is Obj => x!==null && typeof x==='object' && !Array.isArray(x);
const rounded = (v:unknown, digits=8) => typeof v==='number' && Number.isFinite(v) ? Number(v.toPrecision(digits)) : v;
const FIELDS = ['at','action','symbol','outcome','cashAfter','executionPrice','quantity','valueUSDT','priceChangeSinceBuyPct','reason'] as const;
function packMemory(x:unknown):unknown {
  const rows = Array.isArray(x) ? x : obj(x) ? x.recent : undefined;
  if (!Array.isArray(rows) || !rows.every(obj)) return x;
  return { fields: [...FIELDS], rows: rows.map(e=>FIELDS.map(k=> {
    if(k==='reason') return e.action==='HOLD' || typeof e.reason!=='string' ? null : e.reason.slice(0,60);
    return rounded(e[k]??null);
  })) };
}
function packNews(x:unknown):unknown {
  if(!obj(x)||!Array.isArray(x.items))return x;
  return {...x,items:x.items.map(e=>obj(e)?{...e,...(typeof e.content==='string'?{content:e.content.slice(0,160)}:{})}:e)};
}
function packMarket(x:unknown):unknown {
  if(!obj(x))return x;
  const r=x.recent15m, b=x.olderBlocks;
  if(!Array.isArray(r)||r.length!==8||!Array.isArray(b)||!r.every(c=>Array.isArray(c)&&c.length===5&&c.every(v=>typeof v==='number'&&Number.isFinite(v))))return x;
  const old=r.slice(0,4) as number[][];
  const block=[4,old[0][0],Math.max(...old.map(c=>c[1])),Math.min(...old.map(c=>c[2])),old[3][3],old.reduce((n,c)=>n+c[4],0)];
  const roundVolume=(row:unknown, index:number):unknown => Array.isArray(row) ? row.map((v,i)=>i===index?rounded(v,5):v) : row;
  return {...x,olderBlocks:[...b,block].map(c=>roundVolume(c,5)),recent15m:r.slice(4).map(c=>roundVolume(c,4))};
}
export function packObservation(x:unknown):unknown {
  if(!obj(x))return x;
  return {...x,
    ...(Object.hasOwn(x,'tradeMemory')?{tradeMemory:packMemory(x.tradeMemory)}:{}),
    ...(Object.hasOwn(x,'news')?{news:packNews(x.news)}:{}),
    ...(obj(x.markets)?{markets:Object.fromEntries(Object.entries(x.markets).map(([k,v])=>[k,packMarket(v)]))}:{}),
  };
}
export const ANALYST_SCHEMA = {type:'json_schema',json_schema:{name:'hedge_analysis_v2',strict:true,schema:{type:'object',properties:{bull:{type:'string'},bear:{type:'string'},uncertainty:{type:'string'}},required:['bull','bear','uncertainty'],additionalProperties:false}}} as const;
export const ANALYST_NONEMPTY = ' Все три поля должны содержать непустой текст; если данных недостаточно, явно напиши «Недостаточно данных» в соответствующем поле.';
