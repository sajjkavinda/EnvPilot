import {useForm} from "react-hook-form"
import {z} from "zod"
import {useState} from "react"
import {Modal,Alert} from "./ui"
import type {Variable,Plain,Secret,Snapshot,Target} from "./model"
import {looksLikeCredential} from "./model"
const name=z.string().regex(/^[A-Za-z_][A-Za-z0-9_]{0,127}$/,"Use letters, digits and underscores. Start with a letter or underscore.")
const ref=z.object({secret:z.string().max(253).regex(/^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$/,"Enter a Kubernetes Secret name."),key:z.string().max(253).regex(/^[-.a-zA-Z0-9_]+$/,"Enter a Secret key.")})
const guarded=/passw(?:or)?d|passwd|secret|token|private_?key|access_?key|api_?key|credential|dsn|connection_?string|client_?key/i
type Fields={name:string;kind:"plain"|"secret";scalar:"string"|"number"|"boolean";value:string;secret:string;key:string}
type FormProps={
  variable?:Variable; initialName:string; variables:Variable[]; schema:Snapshot["schema_type"]
  files:Target[]; target:Target; selectFile:(t:Target,dirty:boolean)=>void; save:(v:Variable)=>void; close:()=>void
}
export function VariableForm({variable,initialName,variables,schema,files,target,selectFile,save,close}:FormProps){
  const existing=variable?.data
  const mapping=schema!=="env"
  const {register,handleSubmit,watch,formState:{isDirty}}=useForm<Fields>({defaultValues:{
    name:variable?.name??initialName,kind:existing?.kind==="secret"||existing?.kind==="protected"&&!mapping?"secret":"plain",
    scalar:existing?.kind==="plain"?(typeof existing.value as Fields["scalar"]):"string",
    value:existing?.kind==="plain"?String(existing.value):"",secret:existing?.kind==="secret"?existing.secret:"",
    key:existing?.kind==="secret"?existing.key:""}})
  const [error,setError]=useState("")
  const kind=watch("kind"),scalar=watch("scalar"),sensitive=guarded.test(watch("name"))||existing?.kind==="protected"
  function submit(f:Fields){
    const result=name.safeParse(f.name)
    if(!result.success)return setError(result.error.issues[0].message)
    if(!variable&&variables.some(v=>v.name===f.name))return setError("A variable with this name already exists.")
    let data:Plain|Secret
    if(f.kind==="secret"){
      if(mapping)return setError("This chart accepts scalar values only.")
      const parsed=ref.safeParse(f)
      if(!parsed.success)return setError(parsed.error.issues[0].message)
      data={kind:"secret",...parsed.data}
    }else{
      if(sensitive)return setError("This variable requires a Kubernetes secret reference.")
      let value:Plain["value"]=f.value
      const valueType=existing?.kind==="plain"?typeof existing.value:f.scalar
      if(valueType==="number"){
        if(!/^-?(0|[1-9]\d*)$/.test(f.value)||!Number.isSafeInteger(Number(f.value)))return setError("Enter a whole number within the supported range.")
        value=Number(f.value)
      }else if(valueType==="boolean")value=f.value==="true"
      if(typeof value==="string"&&!z.string().max(4096).safeParse(value).success)return setError("Value exceeds 4,096 characters.")
      if(typeof value==="string"&&looksLikeCredential(value))return setError("This looks like a credential. Store credentials in a Secret and use a reference in a chart that supports it.")
      data={kind:"plain",value}
    }
    save({name:f.name,data})
  }
  return <Modal title={variable?"Edit variable":"Add variable"} subtitle={mapping?"Plain values are stored in Git. This file supports text, integers and booleans.":"Plain values are stored in Git. Choose a Kubernetes secret reference for credentials."} close={close}>
    <form onSubmit={handleSubmit(submit)}><div className="dialogBody formGrid">{error&&<Alert>{error}</Alert>}
      <label>Destination values file<select value={target.id} disabled={files.length===1} onChange={e=>{const next=files.find(t=>t.id===e.target.value);if(next)selectFile(next,isDirty)}}>{files.map(t=><option key={t.id} value={t.id}>{t.path}</option>)}</select></label>
      {initialName&&!variable&&<p>This file has no {initialName} entry. Saving will add it here.</p>}
      <label>Variable name<input autoFocus autoComplete="off" spellCheck={false} readOnly={!!variable} {...register("name")} placeholder="LOG_LEVEL"/></label>
      {!mapping&&<label>Variable type<select {...register("kind")}><option value="plain" disabled={sensitive}>Plain value</option><option value="secret">Kubernetes secret reference</option></select></label>}
      {kind==="secret"?<><label>Secret name<input autoComplete="off" {...register("secret")} placeholder="application-secrets"/></label>
        <label>Secret key<input autoComplete="off" {...register("key")} placeholder="database-password"/></label></>:
        sensitive?<Alert>{mapping?"This map cannot store secret references. Update the chart contract to migrate a protected setting.":"Select Kubernetes secret reference above."}</Alert>:
        <>{mapping&&<label>Value type<select {...register("scalar")} disabled={existing?.kind==="plain"}><option value="string">Text</option><option value="number">Integer</option><option value="boolean">Boolean</option></select></label>}
          <label>Value{scalar==="boolean"?<select {...register("value")}><option value="false">false</option><option value="true">true</option></select>:<input autoComplete="off" spellCheck={false} {...register("value")}/>}</label></>}
    </div><div className="dialogFoot"><button type="button" onClick={close}>Cancel</button><button className="primary" type="submit">Save to draft</button></div></form>
  </Modal>
}
