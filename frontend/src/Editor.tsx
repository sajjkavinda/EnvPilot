import {useEffect,useState} from "react"
import {Plus,Pencil,Trash2,FileCode2,RotateCw,ArrowRight,ArrowLeft,Layers3} from "lucide-react"
import {api,HttpError} from "./session"
import type {App,Snapshot,Variable,Target,Proposal,Preview,PR} from "./model"
import {differences,environmentLabel,environments,forEnvList} from "./model"
import {Alert,Badge,DataCell,Env,Modal} from "./ui"
import {VariableForm} from "./VariableForm"

export function Editor({app,back,created,onDirty}:{app:App;back:()=>void;created:(pr:PR)=>void;onDirty:(b:boolean)=>void}){
  const [id,setId]=useState(app.targets[0].id)
  const [dirty,setDirty]=useState(false)
  const target=app.targets.find(t=>t.id===id)??app.targets[0]
  const [formName,setFormName]=useState<string|null|undefined>()
  const [busy,setBusy]=useState(false)
  const files=app.targets.filter(t=>t.environment===target.environment)
  function switchTo(next:Target, formDirty=false, keepForm=false){
    if(next.id===target.id || busy)return
    if((dirty||formDirty)&&!confirm("Discard the pending edits for "+target.path+" and load "+next.path+"?"))return
    if(!keepForm)setFormName(undefined)
    setDirty(false);onDirty(false);setId(next.id)
  }
  return <><button className="link back" onClick={back}><ArrowLeft size={15}/> Applications</button>
    <header className="pageTitle"><div><h1>{app.id}</h1><p>{"Application configuration"}</p></div></header>
    <div className="selectors"><label>Environment<select disabled={busy} value={target.environment} onChange={e=>switchTo(app.targets.find(t=>t.environment===e.target.value)!)}>{environments(app).map(e=><option key={e} value={e}>{environmentLabel(e)}</option>)}</select></label>
    <label>Values file<select disabled={busy} value={target.id} onChange={e=>switchTo(app.targets.find(t=>t.id===e.target.value)!)}>{files.map(t=><option key={t.id} value={t.id}>{t.file}</option>)}</select></label>
    <div className="chartLabel"><Layers3 size={17}/><span>Repository <strong>{app.repository}</strong></span></div></div>
    <Variables key={target.id} app={app} target={target} files={files} selectFile={(next,formDirty)=>switchTo(next,formDirty,true)}
      formName={formName} setFormName={setFormName} busy={busy} setBusy={setBusy} created={created} dirtyChange={value=>{setDirty(value);onDirty(value)}}/></>
}
type VariablesProps = {
  app:App; target:Target; files:Target[]; selectFile:(target:Target,formDirty:boolean)=>void
  formName:string|null|undefined; setFormName:(name:string|null|undefined)=>void
  busy:boolean; setBusy:(value:boolean)=>void; created:(pr:PR)=>void; dirtyChange:(value:boolean)=>void
}
function Variables({app,target,files,selectFile,formName,setFormName,busy,setBusy,created,dirtyChange}:VariablesProps){
  const [snap,setSnap]=useState<Snapshot>()
  const [draft,setDraft]=useState<Variable[]>([])
  const [convert,setConvert]=useState(false)
  const form=draft.find(v=>v.name===formName)
  const [error,setError]=useState("")
  const [stale,setStale]=useState(false)
  const [load,setLoad]=useState(0)
  const [review,setReview]=useState<{p:Proposal;preview:Preview}>()
  const [attempt,setAttempt]=useState(()=>crypto.randomUUID())
  const base=snap?(convert?forEnvList(snap.variables):snap.variables):[]
  const changes=differences(base,draft)
  const pending=convert||changes.length>0
  useEffect(()=>{
    let alive=true
    setSnap(undefined);setError("");setStale(false)
    api<Snapshot>("/api/applications/"+encodeURIComponent(app.id)+"/config?"+new URLSearchParams({environment:target.environment,configuration:target.id}))
      .then(v=>{if(alive){setSnap(v);setDraft(v.variables)}}).catch(e=>{if(alive)setError(e.message)})
    return ()=>{alive=false}
  },[app.id,target,load])
  function update(next:Variable[]){
    setDraft(next);setReview(undefined);setError("");setAttempt(crypto.randomUUID())
    dirtyChange(convert||differences(base,next).length>0)
  }
  function changeFormat(next:boolean){
    if(!snap)return
    if(changes.length&&!confirm("Discard pending edits before switching YAML format?"))return
    setConvert(next);setDraft(next?forEnvList(snap.variables):snap.variables);setReview(undefined)
    setError("");setAttempt(crypto.randomUUID());dirtyChange(next)
  }
  function resetDraft(){
    if(!snap)return
    setDraft(snap.variables);setReview(undefined);setError("");setConvert(false)
    setAttempt(crypto.randomUUID());dirtyChange(false)
  }
  function handle(e:unknown){setError(e instanceof Error?e.message:"Request failed");if(e instanceof HttpError&&e.status===409){setStale(true);setReview(undefined)}}
  async function preview(){
    if(!snap)return
    setBusy(true);setError("")
    const p:Proposal={application:app.id,configuration:target.id,environment:target.environment,version:snap.version,request_id:attempt,convert_to_env:convert,edits:changes}
    try{setReview({p,preview:await api<Preview>("/api/config/preview",p)})}catch(e){handle(e)}finally{setBusy(false)}
  }
  async function submit(){
    if(!review)return
    setBusy(true);setError("")
    try{const pr=await api<PR>("/api/config/pull-requests",review.p);resetDraft();created(pr)}
    catch(e){handle(e)}finally{setBusy(false)}
  }
  const reload=()=>{if(!pending||confirm("Discard this draft and reload the latest file?")){resetDraft();setLoad(x=>x+1)}}
  return <><section className="panel"><div className="panelTitle"><div><h2>Environment variables</h2><div className="file"><FileCode2 size={15}/>{target.path}</div></div>
    <div className="actions"><button className="iconBtn" aria-label="Reload configuration" onClick={reload} disabled={busy}><RotateCw size={16}/></button><button onClick={()=>setFormName(null)} disabled={!snap||busy||stale}><Plus size={15}/> Add variable</button></div></div>
    {error&&!review&&<Alert>{error} {stale&&<button className="link" onClick={reload}>Reload configuration</button>}</Alert>}
    {snap?<>{snap.schema_type!=="env"&&<label className="formatChoice"><input type="checkbox" checked={convert} disabled={busy||stale} onChange={e=>changeFormat(e.target.checked)}/><span>Convert <code>{snap.schema_type}</code> to an <code>env</code> list in this PR<small>Numbers and booleans become strings. Use this when the chart reads .Values.env.</small></span></label>}
    <div className="tableScroll"><table><thead><tr><th>Variable name</th><th>Type</th><th>Value or reference</th><th><span className="sr-only">Actions</span></th></tr></thead>
    <tbody>{draft.map(v=><tr key={v.name}><td className="mono strong">{v.name}</td><td><Badge data={v.data}/></td><td><DataCell data={v.data}/></td><td><div className="rowActions">
      <button className="iconBtn" aria-label={"Edit "+v.name} disabled={busy||stale||(v.data.kind==="protected"&&snap.schema_type!=="env"&&!convert)} onClick={()=>setFormName(v.name)}><Pencil size={15}/></button>
      <button className="iconBtn danger" aria-label={"Delete "+v.name} disabled={busy||stale} onClick={()=>update(draft.filter(x=>x.name!==v.name))}><Trash2 size={15}/></button></div></td></tr>)}</tbody></table></div>
    {!draft.length&&<div className="empty">This configuration has no environment variables.</div>}
    <div className="editorFooter"><span>{changes.length?changes.length+" pending change"+(changes.length===1?"":"s"):convert?"YAML format change pending":"All changes require a pull request"}</span><div className="actions">
      {pending&&<button disabled={busy} onClick={resetDraft}>Discard draft</button>}
      <button className="primary" disabled={!pending||busy||stale} onClick={preview}>Review changes <ArrowRight size={15}/></button></div></div></>:!error&&<p className="empty">Loading configuration…</p>}</section>
    {formName!==undefined&&snap&&<VariableForm variable={form} initialName={formName??""} variables={draft} files={files} target={target} selectFile={selectFile} schema={convert?"env":snap.schema_type} close={()=>setFormName(undefined)} save={v=>{update(form?draft.map(x=>x.name===v.name?v:x):[...draft,v]);setFormName(undefined)}}/>}
    {review&&<Modal title="Review changes" subtitle={app.id} close={()=>{setReview(undefined);setError("")}} locked={busy}><div className="dialogBody">
      <div className="reviewPath"><Env value={target.environment}/><code>{review.preview.path}</code></div>
      {review.preview.converted_from&&<p>Convert <code>{review.preview.converted_from}</code> to <code>env</code>. Each existing scalar becomes a string in a name/value entry.</p>}
      {review.preview.changes.map(c=><div className="diff" key={c.name}><div><b>{c.name}</b><span className={"diffTag "+c.action}>{c.action}</span></div><dl><dt>Before</dt><dd><DataCell data={c.before}/></dd><dt>After</dt><dd><DataCell data={c.after}/></dd></dl></div>)}
      {error&&<Alert>{error}</Alert>}</div><div className="dialogFoot"><button disabled={busy} onClick={()=>setReview(undefined)}>Back to editor</button><button className="primary" disabled={busy} onClick={submit}>{busy?"Submitting…":"Create pull request"}</button></div></Modal>}
  </>
}
