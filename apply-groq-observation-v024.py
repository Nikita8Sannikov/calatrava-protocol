#!/usr/bin/env python3
"""Apply checked source edits to the exact Calatrava main blobs reviewed 2026-12-29."""
import hashlib
from pathlib import Path

ROOT=Path(__file__).resolve().parent
EXPECTED={
 'src/ai.ts':'1704cbcfcbef3795e4a3dd87d6ff7a5ee1271ed2',
 'src/tournament.ts':'79c0325f9b84b0d9fd0ad97170499a12f75c5116',
 'src/hedge.ts':'bd52b72a218a6abe96d242fa026be92c80a4787e',
 'src/competitive.ts':'d96f650bb0905cfbf4fe8d662ae9e8bd7164673b',
}
def blob(b):return hashlib.sha1(f'blob {len(b)}\0'.encode()+b).hexdigest()
def one(s,old,new):
 if s.count(old)!=1:raise SystemExit('Unexpected source pattern: '+old[:100]+'; no edits written')
 return s.replace(old,new,1)
def transform(name,s):
 if name=='src/ai.ts':
  s="import { COMPACT_INPUT_V2, WIRE_GUIDE, packObservation } from './groq-observation.js';\n"+s
  s=one(s,"export type Analytics = 'raw' | 'indicators-v1' | typeof COMPACT_INPUT;","export type Analytics = 'raw' | 'indicators-v1' | typeof COMPACT_INPUT | typeof COMPACT_INPUT_V2;")
  s=one(s,'const compact = analytics === COMPACT_INPUT;','const wireV2 = analytics === COMPACT_INPUT_V2;\n  const compact = analytics === COMPACT_INPUT || wireV2;')
  s=one(s,'  const text = await adapters[provider].complete(messages, schema, onUsage);','  if (wireV2) {\n    messages[0] = {...messages[0], content: messages[0].content + WIRE_GUIDE};\n    messages[1] = {...messages[1], content: JSON.stringify(packObservation(JSON.parse(messages[1].content)))};\n  }\n  const text = await adapters[provider].complete(messages, schema, onUsage);')
 elif name=='src/tournament.ts':
  s=one(s,"import { COMPACT_INPUT } from './ai-compact.js';","import { COMPACT_INPUT_V2 } from './groq-observation.js';")
  s=one(s,"cloud ? COMPACT_INPUT : 'indicators-v1'","cloud ? COMPACT_INPUT_V2 : 'indicators-v1'")
 elif name=='src/hedge.ts':
  s="import { ROLE_INPUT_V2, WIRE_GUIDE, packObservation, ANALYST_SCHEMA, ANALYST_NONEMPTY } from './groq-observation.js';\n"+s
  s=one(s,'type Audit = {calls:number;','type Audit = {inputVersion?:typeof ROLE_INPUT_V2;calls:number;')
  s=one(s,'const audit:Audit={calls:0,errors:[],requests:[]};','const audit:Audit={inputVersion:ROLE_INPUT_V2,calls:0,errors:[],requests:[]};')
  s=one(s,"response_format:{type:'json_object'},messages:[","response_format:role==='analyst'?ANALYST_SCHEMA:{type:'json_object'},messages:[")
  s=one(s,'+prompts[role]},',"+prompts[role]+WIRE_GUIDE+(role==='analyst'?ANALYST_NONEMPTY:'')},")
  s=one(s,'content:JSON.stringify(data)','content:JSON.stringify(packObservation(data))')
 elif name=='src/competitive.ts':
  s="import { ROLE_INPUT_V2, WIRE_GUIDE, packObservation } from './groq-observation.js';\n"+s
  s=one(s,'type Audit={calls:number;','type Audit={inputVersion?:typeof ROLE_INPUT_V2;calls:number;')
  s=one(s,'const audit:Audit={calls:0,errors:[],requests:[],','const audit:Audit={inputVersion:ROLE_INPUT_V2,calls:0,errors:[],requests:[],')
  s=one(s,"Absolute BTC growth remains the primary goal.':'')}","Absolute BTC growth remains the primary goal.':'')+WIRE_GUIDE}")
  s=one(s,'content:JSON.stringify(data)','content:JSON.stringify(packObservation(data))')
 return s

def main():
 if not (ROOT/'src/groq-observation.ts').is_file():raise SystemExit('Extract archive into repo root first')
 original={name:(ROOT/name).read_bytes() for name in EXPECTED}
 for name,b in original.items():
  if blob(b)!=EXPECTED[name]:raise SystemExit(f'{name}: expected reviewed Git blob {EXPECTED[name]}, found {blob(b)}; no edits written. Do not force.')
 updated={name:transform(name,b.decode('utf-8')) for name,b in original.items()}
 for name,s in updated.items():(ROOT/name).write_bytes(s.encode('utf-8'))
 print('Updated:',', '.join(updated))
 print('Run npm run typecheck and node --import tsx --test src/*.test.ts before committing.')
if __name__=='__main__':main()
