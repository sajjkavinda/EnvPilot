export type Plain = {kind:"plain"; value:string | number | boolean}
export type Secret = {kind:"secret"; secret:string; key:string}
export type Data = Plain | Secret | {kind:"protected"}
export type Variable = {name:string; data:Data}
export type Target = {id:string; environment:string; file:string; path:string}
export type App = {id:string; repository:string; targets:Target[]}
export type Edit = {name:string; action:"add"|"update"|"remove"; data?:Plain|Secret}
export type Snapshot = {target:Target;version:string;schema_type:"env"|"env_variables"|"env_variable";variables:Variable[]}
export type Proposal = {application:string;environment:string;configuration:string;version:string;request_id:string;convert_to_env?:boolean;edits:Edit[]}
export type Preview = {converted_from?:"env_variables"|"env_variable"|null;application:string;environment:string;path:string;changes:{name:string;action:Edit["action"];before:Data|null;after:Data|null}[]}
export type PR = {converted_from?:"env_variables"|"env_variable"|null;id:number;url:string;state:string;branch:string;application:string;environment:string;path:string;requester:string;timestamp:string;added:string[];updated:string[];removed:string[]}
export type Me = {name:string;roles:string[]}
// Give feedback before a literal enters the draft. The API validates it again.
const credentialMarkers = [
  /-----BEGIN [^-\n]*PRIVATE KEY|:\/\/[^/\s]+:[^/\s]+@/i,
  /(?:AKIA|ASIA)[A-Z0-9]{16}|eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+/i,
  /\b(?:Bearer|Basic)\s+\S+|gh[pousr]_[A-Za-z0-9]+|github_pat_[\w]+/i,
  /xox[baprs]-|sk-[A-Za-z0-9_-]{16,}|ATATT3x[A-Za-z0-9_-]+/i,
  /(?:password|passwd|secret|api[_-]?key|token|access[_-]?key)\s*["']?\s*[:=]\s*\S+/i,
]
const opaqueToken = /^(?=[A-Za-z0-9]*[A-Z])(?=[A-Za-z0-9]*[a-z])(?=[A-Za-z0-9]*[0-9])[A-Za-z0-9]{32,}={0,2}$/
export const looksLikeCredential = (value:string) =>
  credentialMarkers.some(pattern => pattern.test(value)) || opaqueToken.test(value.trim())
export const environmentLabel = (environment:string) => environment === "master" ? "prod" : environment
export const environments = (app:App) => [...new Set(app.targets.map(t=>t.environment))]
export const display = (v:Data|null) => v===null?"—":v.kind==="secret"?v.secret+" / "+v.key:v.kind==="protected"?"Protected literal":v.value===""?'""':String(v.value)
export function differences(base:Variable[],draft:Variable[]):Edit[]{
  const next=new Map(draft.map(v=>[v.name,v.data]))
  const previous=new Map(base.map(v=>[v.name,v.data]))
  const edits:Edit[]=[]
  for(const v of base) if(!next.has(v.name)) edits.push({name:v.name,action:"remove"})
  for(const v of draft){
    if(v.data.kind==="protected")continue
    const old=previous.get(v.name)
    if(!old) edits.push({name:v.name,action:"add",data:v.data})
    else if(JSON.stringify(old)!==JSON.stringify(v.data)) edits.push({name:v.name,action:"update",data:v.data})
  }
  return edits
}


export function forEnvList(variables:Variable[]):Variable[] {
  return variables.map(v => v.data.kind === "plain"
    ? {...v, data: {kind: "plain", value: String(v.data.value)}}
    : v)
}
