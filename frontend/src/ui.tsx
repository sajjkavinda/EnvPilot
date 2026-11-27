import type {ReactNode} from "react"
import * as Dialog from "@radix-ui/react-dialog"
import {X,AlertCircle,KeyRound,SquareTerminal,ShieldCheck} from "lucide-react"
import type {Data,PR} from "./model"
import {display,environmentLabel} from "./model"
export function Modal({title,subtitle,close,children,locked=false}:{title:string;subtitle?:string;close:()=>void;children:ReactNode;locked?:boolean}){
  return <Dialog.Root open onOpenChange={open=>{if(!open&&!locked)close()}}>
    <Dialog.Portal><Dialog.Overlay className="overlay"/><Dialog.Content className="modal"
      aria-describedby={subtitle?"modal-description":undefined} onEscapeKeyDown={e=>{if(locked)e.preventDefault()}}
      onPointerDownOutside={e=>e.preventDefault()}>
      <div className="modalHead"><div><Dialog.Title>{title}</Dialog.Title>
        {subtitle&&<Dialog.Description id="modal-description">{subtitle}</Dialog.Description>}</div>
        <button type="button" className="iconBtn" aria-label="Close dialog" disabled={locked} onClick={close}><X size={19}/></button></div>
      {children}</Dialog.Content></Dialog.Portal>
  </Dialog.Root>
}
export function Alert({children}:{children:ReactNode}){return <div role="alert" className="alert"><AlertCircle size={17}/><span>{children}</span></div>}
export function Env({value}:{value:string}){return <span className={"pill env-"+value}><i/>{environmentLabel(value)}</span>}
export function Badge({data}:{data:Data}){return <span className={"type "+data.kind}>{data.kind==="secret"?<KeyRound/>:data.kind==="protected"?<ShieldCheck/>:<SquareTerminal/>}{data.kind==="secret"?"Secret ref":data.kind==="protected"?"Protected":typeof data.value==="number"?"Integer":typeof data.value==="boolean"?"Boolean":"Text"}</span>}
export function DataCell({data}:{data:Data|null}){return <span className={data?.kind==="protected"?"muted":"mono"}>{display(data)}</span>}
export function PRDetail({pr,close}:{pr:PR;close:()=>void}){
  return <Modal title={"Pull request #"+pr.id} subtitle={pr.application} close={close}>
    <div className="dialogBody"><dl className="details"><div><dt>PR link</dt><dd><a className="prLink" href={pr.url} target="_blank" rel="noreferrer">{pr.url.startsWith("/")?location.origin+pr.url:pr.url}</a></dd></div>{Object.entries({Status:pr.state,Environment:environmentLabel(pr.environment),File:pr.path,...(pr.converted_from?{"YAML section":pr.converted_from+" → env"}:{}),Branch:pr.branch,Requester:pr.requester,Created:new Date(pr.timestamp).toLocaleString(),Added:pr.added.join(", ")||"—",Updated:pr.updated.join(", ")||"—",Removed:pr.removed.join(", ")||"—"}).map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl></div>
    <div className="dialogFoot"><button onClick={close}>Close</button>{pr.url.startsWith("https://bitbucket.org/")&&<a className="primary button" href={pr.url} target="_blank" rel="noreferrer">View in Bitbucket ↗</a>}</div>
  </Modal>
}
