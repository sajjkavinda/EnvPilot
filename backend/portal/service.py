from datetime import datetime,timezone
import hashlib
import json
import logging
import re
from threading import Lock
import time
from .auth import check_plain,permits,roles
from .contracts import Fault,Hidden,Plain,Secret,Preview,Record,Snapshot,Variable
from .discovery import catalog
from .values import Values,version

class LogAudit:
    def write(self, record):
        logging.getLogger("portal.audit").info(json.dumps({"event":"configuration_pr",**record.model_dump()},ensure_ascii=True))

class Service:
    def __init__(self,s,repo,audit=None):
        self.s,self.repo,self.audit=s,repo,audit or LogAudit()
        self.revision = None
        self.cache,self.expires,self.lock={},0.,Lock()
    def inventory(self,fresh=False):
        with self.lock:
            if fresh or time.monotonic()>=self.expires:
                revision = self.repo.head(self.s.git_repo,self.s.target_branch)
                if revision != self.revision:
                    self.cache = catalog(self.s,self.repo,revision)
                    self.revision = revision
                self.expires=time.monotonic()+20
            return self.cache
    def visible(self,who,app,t):
        return permits(self.s.policy,who,app,t.environment)

    def applications(self,who):
        if not roles(self.s.policy,who): return []
        apps=self.inventory(fresh=True)
        result=[]
        for app in apps.values():
            targets=[t for t in app.targets if self.visible(who,app.id,t)]
            if targets: result.append(app.model_copy(update={"targets":targets}))
        return result
    def resolve(self,who,app,env,cfg,fresh=False):
        if not permits(self.s.policy,who,app,env): raise Fault(403,"Configuration is unavailable for this identity")
        apps=self.inventory(fresh)
        if app in apps:
            for t in apps[app].targets:
                if t.id==cfg and t.environment==env and self.visible(who,app,t): return t
        raise Fault(403,"Configuration is unavailable for this identity")
    def load(self,target):
        head=self.repo.head(self.s.git_repo,self.s.target_branch)
        raw=self.repo.read(self.s.git_repo,head,target.path)
        return head,raw
    def disclose(self,app,name,data):
        if isinstance(data,Plain):
            try: check_plain(self.s.policy,app,name,data.value)
            except Fault: return Hidden()
        return data
    def snapshot(self,who,app,env,cfg):
        t=self.resolve(who,app,env,cfg)
        _,raw=self.load(t)
        v=Values(raw,self.s.mode=="mock")
        return Snapshot(target=t,version=version(raw),schema_type=v.schema,
                        variables=[Variable(name=n,data=self.disclose(app,n,v.visible(n))) for n in v.rows])
    def stage(self,who,p,t):
        parent,raw=self.load(t)
        if version(raw)!=p.version: raise Fault(409,"The target file changed. Reload the latest configuration.")
        values=Values(raw,self.s.mode=="mock")
        converted_from = None
        if p.convert_to_env:
            converted_from = values.schema
            values = values.as_env()
        for e in p.edits:
            if isinstance(e.data,Plain):
                check_plain(self.s.policy,p.application,e.name,e.data.value)
            if isinstance(e.data,Secret):
                if values.mapping:
                    raise Fault(422,"This chart uses a scalar map. Secret references require a supported env list.")
                allowed=self.s.policy.secret_refs.get(p.application,{}).get(p.environment,{}).get(e.data.secret,[])
                if e.data.key not in allowed:
                    raise Fault(422,"This Secret name and key are not approved for this application and environment")
        changes,updated=values.apply(p.edits) if p.edits else ([],values.raw)
        if converted_from:
            final = Values(updated, self.s.mode=="mock")
            for name in final.rows:
                if isinstance(self.disclose(p.application, name, final.visible(name)), Hidden):
                    raise Fault(422, f"Replace {name} with an approved Secret reference or remove it before converting to env.")
        for change in changes: change.before=self.disclose(p.application,change.name,change.before)
        return parent,updated,Preview(application=p.application,environment=p.environment,path=t.path,changes=changes,converted_from=converted_from)
    def preview(self,who,p):
        t=self.resolve(who,p.application,p.environment,p.configuration)
        return self.stage(who,p,t)[2]
    def submit(self,who,p):
        t=self.resolve(who,p.application,p.environment,p.configuration,fresh=True)
        r,s=self.repo,self.s
        digest=hashlib.sha256((who.subject+"\0"+p.model_dump_json(exclude={"convert_to_env"} if not p.convert_to_env else set())).encode()).hexdigest()[:32]
        username=re.sub("[^a-z0-9]+","-",who.name.lower()).strip("-")[:32] or "user"
        branch=f"feature/config-update/{username}/{digest}"
        existing=r.records(s.git_repo,s.target_branch,branch)
        if existing: return Record(**existing[0])
        parent,updated,preview=self.stage(who,p,t)
        title=f"Update {p.application} environment variables in {p.environment}"
        meta={"application":p.application,"environment":p.environment,"path":t.path,"requester":who.name,"requester_id":who.subject,
              "timestamp":datetime.now(timezone.utc).isoformat(),
              **{k:[c.name for c in preview.changes if c.action==act] for k,act in
                 [("added","add"),("updated","update"),("removed","remove")]}}
        if preview.converted_from:
            meta["converted_from"] = preview.converted_from
            title += " (convert to env)"
        r.branch(s.git_repo,branch,parent)
        head=r.head(s.git_repo,branch)
        if head==parent:
            r.commit(s.git_repo,branch,parent,t.path,updated,title)
        elif r.read(s.git_repo,head,t.path)!=updated:
            raise Fault(409,"A previous feature branch exists with different content. Reload and review.")
        verified_parent=r.verify_feature(s.git_repo,branch,t.path,p.version,updated)
        if verified_parent!=parent:
            # A retry must not adopt an unrelated chain of commits.
            raise Fault(409,"Feature branch has a different base. Reload the latest configuration.")
        self.resolve(who,p.application,p.environment,p.configuration,fresh=True)
        if version(self.load(t)[1])!=p.version: raise Fault(409,"Target file changed during submission. Reload and review.")
        try:
            row=r.pull(s.git_repo,s.target_branch,branch,title,meta)
        except Fault as err:
            if err.status!=409: raise
            existing=r.records(s.git_repo,s.target_branch,branch)
            if not existing: raise
            row=existing[0]
        record=Record(**row)
        self.audit.write(record)
        return record
    def history(self,who,num=None):
        apps=self.inventory()
        if num is not None and hasattr(self.repo,"detail"):
            row=self.repo.detail(self.s.git_repo,self.s.target_branch,num)
            rows=[row] if row else []
        else: rows=self.repo.records(self.s.git_repo,self.s.target_branch)
        result=[]
        for row in rows:
            app=apps.get(row["application"])
            if app and any(t.path==row["path"] and t.environment==row["environment"] and
                           self.visible(who,app.id,t) for t in app.targets):
                result.append(Record(**row))
        if num is None: return result
        for r in result:
            if r.id==num: return r
        raise Fault(404,"Pull request unavailable")
