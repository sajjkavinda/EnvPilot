import { InMemoryWebStorage, UserManager, WebStorageStateStore } from "oidc-client-ts"

type Settings = {mode:"mock"|"bitbucket-local"|"live";issuer:string;client_id:string;scope:string}
let manager:UserManager|undefined
let access:string|undefined
export class HttpError extends Error {
  constructor(readonly status:number,message:string){super(message)}
}
export async function api<T>(path:string, body?:unknown):Promise<T>{
  if(!path.startsWith("/api/"))throw Error("Invalid API route")
  const headers:Record<string,string>={}
  if(access)headers.Authorization="Bearer "+access
  if(body!==undefined)headers["Content-Type"]="application/json"
  const r=await fetch(path,{method:body===undefined?"GET":"POST",headers,
    body:body===undefined?undefined:JSON.stringify(body),credentials:"omit",cache:"no-store",redirect:"error"})
  if(!r.ok){
    let message="Request failed ("+r.status+")"
    try{const data=await r.json();if(typeof data.detail==="string")message=data.detail}catch{/* No JSON response. */}
    throw new HttpError(r.status,message)
  }
  return r.json()
}
export async function start(){
  const s=await api<Settings>("/api/auth/settings")
  if(s.mode==="mock")return {local:true,signed:true}
  if(s.mode==="bitbucket-local")return {local:false,sandbox:true,signed:false}
  manager=new UserManager({authority:s.issuer,client_id:s.client_id,
    redirect_uri:location.origin+"/auth/callback",post_logout_redirect_uri:location.origin+"/",
    response_type:"code",scope:"openid profile "+s.scope,disablePKCE:false,automaticSilentRenew:false,
    monitorSession:false,loadUserInfo:false,userStore:new WebStorageStateStore({store:new InMemoryWebStorage()}),
    stateStore:new WebStorageStateStore({store:sessionStorage})})
  if(location.pathname==="/auth/callback"){
    try{const user=await manager.signinRedirectCallback();access=user.access_token}
    finally{history.replaceState(null,"","/")}
  }
  manager.events.addAccessTokenExpired(()=>{access=undefined;window.dispatchEvent(new Event("portal-expired"))})
  return {local:false,signed:Boolean(access)}
}
export const login=async()=>{await manager?.signinRedirect()}
export const logout=async()=>{access=undefined;if(manager)await manager.signoutRedirect();else location.reload()}

export async function unlock(code:string){
  access=code.trim()
  try{await api("/api/auth/me")}catch(e){access=undefined;throw e}
}
