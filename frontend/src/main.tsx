import {useEffect,useMemo,useState} from "react"
import {createRoot} from "react-dom/client"
import {Activity,ArrowRight,Boxes,Check,ChevronRight,GitBranch,GitPullRequest,Grid2X2,Layers3,LogOut,PanelLeftClose,Search,Server,Workflow} from "lucide-react"
import type {App,Me,PR} from "./model"
import {environmentLabel,environments} from "./model"
import {api,login,logout,start,unlock} from "./session"
import {Alert,Env,PRDetail} from "./ui"
import {Editor} from "./Editor"
import "./style.css"

function Brand(){return <div className="brand"><span><Workflow size={22}/></span>Relay</div>}
function Shell(){
  const [auth,setAuth]=useState<{local:boolean;signed:boolean;sandbox?:boolean}>()
  const [code,setCode]=useState("")
  const [failure,setFailure]=useState("")
  useEffect(()=>{
    start().then(setAuth).catch(e=>setFailure(e.message))
    const expired=()=>setAuth({local:false,signed:false})
    window.addEventListener("portal-expired",expired)
    return ()=>window.removeEventListener("portal-expired",expired)
  },[])
  if(!auth||!auth.signed)return <main className="sign"><div className="signcard"><Brand/><h1>Configuration workspace</h1>
    {auth?.sandbox?<form className="formGrid" onSubmit={async e=>{e.preventDefault();try{await unlock(code);setCode("");setFailure("");setAuth({...auth,signed:true})}catch(e){setFailure((e as Error).message)}}}>
      <label>Local access code<input type="password" autoComplete="off" value={code} onChange={e=>setCode(e.target.value)}/></label>
      {failure&&<Alert>{failure}</Alert>}<button className="primary">Open test repository</button></form>:failure?<><Alert>{failure}</Alert><button onClick={()=>location.assign("/")}>Return to sign in</button></>:
    auth?<><p>Use your organization’s Okta account to manage application configuration.</p><button className="primary" onClick={()=>login().catch(e=>setFailure(e.message))}>Sign in with Okta <ArrowRight size={16}/></button></>:<p>Loading workspace…</p>}</div></main>
  return <Workspace local={auth.local} sandbox={!!auth.sandbox}/>
}
type View="Overview"|"Applications"|"Pull requests"
function Workspace({local,sandbox}:{local:boolean;sandbox:boolean}){
  const [view,setView]=useState<View>("Overview")
  const [apps,setApps]=useState<App[]>([])
  const [prs,setPrs]=useState<PR[]>([])
  const [me,setMe]=useState<Me>()
  const [err,setErr]=useState("")
  const [refresh,setRefresh]=useState(0)
  const [current,setCurrent]=useState<App>()
  const [detail,setDetail]=useState<PR>()
  const [dirty,setDirty]=useState(false)
  const [query,setQuery]=useState("")
  const [filter,setFilter]=useState("")
  const [menu,setMenu]=useState(false)
  const [loading,setLoading]=useState(true)
  useEffect(()=>{
    let active=true
    setLoading(true);setErr("")
    api<PR[]>("/api/pull-requests").then(rows=>{if(active)setPrs(rows)})
      .catch(e=>{if(active)setErr("Pull request history: "+e.message)})
    Promise.all([api<Me>("/api/auth/me"),api<App[]>("/api/applications")])
      .then(([identity,catalog])=>{if(active){setMe(identity);setApps(catalog)}})
      .catch(e=>{if(active)setErr(e.message)}).finally(()=>{if(active)setLoading(false)})
    return ()=>{active=false}
  },[refresh])
  useEffect(()=>{
    const id=new URLSearchParams(location.search).get("pr")
    if(id&&/^\d+$/.test(id))api<PR>("/api/pull-requests/"+id).then(setDetail).catch(e=>setErr(e.message))
  },[])
  useEffect(()=>{
    const prevent=(e:BeforeUnloadEvent)=>{if(dirty){e.preventDefault();e.returnValue=""}}
    window.addEventListener("beforeunload",prevent)
    return ()=>window.removeEventListener("beforeunload",prevent)
  },[dirty])
  function navigate(v:View,env=""){
    if(dirty&&!confirm("Discard your pending changes?"))return
    setDirty(false);setCurrent(undefined);setView(v);setFilter(env);setQuery("");setMenu(false)
  }
  const envs=useMemo(()=>[...new Set(apps.flatMap(environments))],[apps])
  const configs=useMemo(()=>new Set(apps.flatMap(a=>a.targets.map(t=>t.path))).size,[apps])
  const filtered=apps.filter(a=>(!filter||environments(a).includes(filter))&&(a.id+" "+a.repository).toLowerCase().includes(query.toLowerCase()))
  async function openPR(p:PR){
    try{setDetail(await api<PR>("/api/pull-requests/"+p.id))}catch(e){setErr((e as Error).message)}
  }
  function appList(rows:App[]){
    return rows.length?<div className="appList">{rows.map(a=><button className="appRow" key={a.id} onClick={()=>{setCurrent(a);setMenu(false)}}>
      <span className="appIcon"><Boxes size={20}/></span><span className="appText"><strong>{a.id}</strong><small>{a.repository} <span>·</span> {[...new Set(a.targets.map(t=>t.file))].join(", ")}</small></span>
      <span className="tags">{environments(a).map(e=><Env key={e} value={e}/>)}</span><ChevronRight size={16}/></button>)}</div>:<p className="empty">{loading?"Discovering services…":query||filter?"No matching services.":"No services found. Add a file such as payments/dev/values.yaml to the configured repository, then refresh."}</p>
  }
  function history(rows:PR[]){
    return rows.length?<div className="history">{rows.map(p=><button className="prRow" key={p.id} onClick={()=>openPR(p)}>
      <span className="prIcon"><GitPullRequest size={18}/></span><span className="appText"><strong>{p.application}</strong><small>#{p.id} <span>·</span> {environmentLabel(p.environment)} <span>·</span> {new Date(p.timestamp).toLocaleDateString()}</small></span><span className="state">{p.state}</span></button>)}</div>:
      <div className="empty emptyPR"><GitPullRequest size={24}/><strong>No pull requests yet</strong><span>Submitted configuration changes will appear here.</span></div>
  }
  const nav: [View,typeof Grid2X2][]=[["Overview",Grid2X2],["Applications",Boxes],["Pull requests",GitPullRequest]]
  return <div className="layout"><aside className={menu?"side shown":"side"}><div className="brandBar"><Brand/><button className="mobile" aria-label="Close navigation" onClick={()=>setMenu(false)}><PanelLeftClose/></button></div>
    <div className="sideCaption">WORKSPACE</div><nav>{nav.map(([v,Icon])=><button key={v} className={(current?v==="Applications":v===view)?"active":""} onClick={()=>navigate(v)}><Icon size={18}/>{v}</button>)}</nav>
    <div className="sideBottom"><GitBranch size={18}/><div>GitOps workspace<small>{local?"Local simulation":sandbox?"Bitbucket · test repo":"Bitbucket Cloud"}</small></div></div></aside>
    <div className="mainArea"><div className="top"><button className="mobile iconBtn" aria-label="Open navigation" onClick={()=>setMenu(true)}><Grid2X2 size={19}/></button><span>Workspace</span><ChevronRight size={13}/><strong>{current?"Applications":view}</strong>
    <div className="profile"><span className="avatar">{(me?.name||"User").slice(0,1).toUpperCase()}</span><span>{me?.name||"Workspace user"}</span>{!local&&<button className="iconBtn" title="Sign out" aria-label="Sign out" onClick={()=>{if(!dirty||confirm("Discard your draft and sign out?"))logout().catch(e=>setErr(e.message))}}><LogOut size={16}/></button>}</div></div>
    <main className="content">{err&&<Alert>{err} <button className="link" onClick={()=>setRefresh(n=>n+1)}>Retry</button></Alert>}
    {current?<Editor app={current} back={()=>navigate("Applications")} onDirty={setDirty} created={pr=>{setPrs(rows=>[pr,...rows.filter(p=>p.id!==pr.id)]);setDetail(pr)}}/>:
    <><header className="pageTitle"><div><h1>{view==="Overview"?"Configuration workspace":view}</h1><p>{view==="Overview"?"Manage application settings and track changes through review.":view==="Applications"?"Select an application to manage its environment variables.":"Review configuration changes and their current Bitbucket status."}</p></div>
    {view==="Overview"?<button className="primary" onClick={()=>navigate("Applications")}>Browse applications <ArrowRight size={16}/></button>:
    <button disabled={loading} onClick={()=>setRefresh(n=>n+1)}>{view==="Applications"?"Refresh services":"Refresh status"}</button>}</header>
    {view==="Overview"?<>
      <div className="metrics">{[[Boxes,"Applications",apps.length],[Layers3,"Configuration files",configs],[GitPullRequest,"Open requests",prs.filter(p=>p.state==="OPEN").length]].map(([IconNode,label,count])=>{const Icon=IconNode as typeof Boxes;return <div className="metric" key={String(label)}><div><span>{String(label)}</span><Icon size={18}/></div><strong>{loading?"—":String(count)}</strong></div>})}</div>
      <div className="panel"><div className="panelTitle"><h2>Applications</h2><button className="link" onClick={()=>navigate("Applications")}>View all <ArrowRight size={14}/></button></div>{appList(apps.slice(0,5))}</div>
      <div className="lower"><section className="panel"><div className="panelTitle"><h2>Recent pull requests</h2><button className="link" onClick={()=>navigate("Pull requests")}>View all <ArrowRight size={14}/></button></div>{history(prs.slice(0,4))}</section>
      <section className="panel"><div className="panelTitle"><h2>Environments</h2><Server size={17}/></div>{envs.map(e=><button className="envRow" key={e} onClick={()=>navigate("Applications",e)}><Env value={e}/><span>{apps.filter(a=>environments(a).includes(e)).length} applications</span><ChevronRight size={14}/></button>)}{!envs.length&&<p className="empty">No permitted environments.</p>}</section></div>
      {prs.length>0&&<section className="panel"><div className="panelTitle"><h2>Recent configuration changes</h2><Activity size={17}/></div>{prs.slice(0,4).map(p=><button className="changeRow" key={p.id} onClick={()=>openPR(p)}><Check size={16}/><b>{p.application}</b><span>{p.added.length} added · {p.updated.length} updated · {p.removed.length} removed</span><Env value={p.environment}/></button>)}</section>}
    </>:view==="Applications"?<section className="panel"><div className="tools"><label className="search"><Search size={17}/><input aria-label="Search applications" placeholder="Search services" value={query} onChange={e=>setQuery(e.target.value)}/></label>
      <select aria-label="Filter by environment" value={filter} onChange={e=>setFilter(e.target.value)}><option value="">All environments</option>{envs.map(e=><option key={e} value={e}>{environmentLabel(e)}</option>)}</select></div>{appList(filtered)}</section>:<section className="panel">{history(prs)}</section>}</>}
    </main></div>{detail&&<PRDetail pr={detail} close={()=>{setDetail(undefined);if(location.search)window.history.replaceState(null,"","/")}}/>}</div>
}
createRoot(document.getElementById("root")!).render(<Shell/>)
