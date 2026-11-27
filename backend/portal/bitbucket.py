"""Bitbucket Cloud adapter. Reads use immutable revisions and writes use generated branches."""
from dataclasses import replace
import os
from pathlib import Path
import json
import re
import time
from threading import Lock
from urllib.parse import quote, urlsplit
import httpx
from .contracts import Fault, Record
from .settings import safe_path

API="https://api.bitbucket.org/2.0"
PREFIX="feature/config-update/"
MARK="\n\nPortal audit record\n```json\n"
def q(value): return quote(value,safe="")
def feature(name):
    if not re.fullmatch(r"feature/config-update/[a-z0-9-]{1,32}/[a-f0-9]{32}",name):
        raise Fault(500,"Invalid generated branch name")

class Credentials:
    def __init__(self, secret):
        self.secret,self.cache,self.expires,self.lock=secret,None,0.,Lock()
    def __call__(self):
        with self.lock:
            if time.monotonic()>=self.expires:
                import boto3
                try:
                    data=json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=self.secret)["SecretString"])
                    self.cache=httpx.BasicAuth(data["email"],data["api_token"])
                    self.expires=time.monotonic()+120
                except Exception:
                    raise Fault(503,"Repository credentials unavailable") from None
            return self.cache

class Bitbucket:
    def __init__(self,s,client,credentials,bot_uuid):
        self.s,self.client,self.creds,self.bot=s,client,credentials,bot_uuid
        if not bot_uuid: raise ValueError("Configure BITBUCKET_BOT_UUID")
    @classmethod
    def local_test(cls, settings, client):
        token = Path("/run/secrets/bitbucket_token").read_text().strip()
        credentials = httpx.BasicAuth(os.environ["BITBUCKET_EMAIL"], token)
        try:
            response = client.get(API + "/user", auth=credentials)
            response.raise_for_status()
            account_id = response.json()["uuid"]
        except (httpx.HTTPError, KeyError, ValueError):
            raise RuntimeError("Bitbucket identity check failed. Check email, token and account-read scope.") from None
        adapter = cls(settings, client, lambda: credentials, account_id)
        try:
            if not settings.target_branch:
                metadata = adapter.fetch("GET", adapter.root(settings.git_repo))
                branch = (metadata.get("mainbranch") or {}).get("name")
                if not isinstance(branch, str) or not branch or branch.startswith(PREFIX):
                    raise RuntimeError("No usable default branch. Commit your first values file and restart the portal.")
                adapter.s = replace(settings, target_branch=branch)
            adapter.head(settings.git_repo, adapter.s.target_branch)
        except Fault as err:
            raise RuntimeError(f"Cannot read {settings.workspace}/{settings.git_repo}. Check the workspace, branch and repository read permission. {err.message}") from None
        return adapter

    def root(self,repo):
        if repo != self.s.git_repo: raise Fault(500,"Invalid repository")
        return f"{API}/repositories/{q(self.s.workspace)}/{q(repo)}"

    def fetch(self,method,url,raw=False,empty_response=False,**kwargs):
        try:
            with self.client.stream(method,url,auth=self.creds(),**kwargs) as response:
                if response.status_code==404: raise Fault(404,"Bitbucket resource could not be found")
                if response.status_code in (400,409): raise Fault(409,"Bitbucket rejected the repository operation")
                if response.status_code in (401,403): raise Fault(502,"Bitbucket denied the service account")
                if not 200<=response.status_code<300: raise Fault(503,"Bitbucket request unavailable")
                content=bytearray()
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content)>(512000 if raw else 3000000): raise Fault(422,"Repository response exceeds the limit")
                if empty_response: return {}
                if raw: return bytes(content).decode("utf-8")
                return json.loads(content) if content else {}
        except (UnicodeError,ValueError,httpx.HTTPError):
            raise Fault(502,"Invalid or unavailable Bitbucket response") from None

    def head(self,repo,branch):
        body=self.fetch("GET",self.root(repo)+"/refs/branches/"+q(branch))
        sha=body["target"]["hash"]
        if not re.fullmatch(r"[0-9a-f]{40,64}",sha): raise Fault(502,"Invalid repository revision")
        return sha

    def pages(self,url,params,max_pages=100):
        base=urlsplit(url)
        for _ in range(max_pages):
            page=self.fetch("GET",url,params=params)
            yield from page["values"]
            url=page.get("next")
            if not url: return
            dest=urlsplit(url)
            if (dest.scheme,dest.netloc,dest.path)!=(base.scheme,base.netloc,base.path):
                raise Fault(502,"Invalid repository pagination")
            params=None
        raise Fault(422,"Repository listing exceeds configured bounds")

    def files(self,repo,revision,root):
        from .discovery import target_parts
        # Bitbucket recursively lists up to three levels in a paginated response.
        endpoint = self.root(repo) + f"/src/{q(revision)}/"
        for item in self.pages(endpoint, {"pagelen": 100, "max_depth": 3}, max_pages=2000):
            path = item.get("path")
            if (item.get("type") == "commit_file" and not item.get("attributes")
                    and target_parts(self.s.policy, path)):
                yield path

    def stat(self,repo,revision,path):
        if not safe_path(path): raise Fault(422,"Unsafe repository path")
        meta=self.fetch("GET",self.root(repo)+f"/src/{q(revision)}/"+quote(path,safe="/"),params={"format":"meta"})
        if meta.get("type")!="commit_file" or meta.get("path")!=path or meta.get("attributes") or meta.get("size",0)>512000:
            raise Fault(422,"Expected a regular YAML file of at most 500 KiB")
    def read(self,repo,revision,path):
        self.stat(repo,revision,path)
        if not safe_path(path): raise Fault(422,"Unsafe repository path")
        return self.fetch("GET",self.root(repo)+f"/src/{q(revision)}/"+quote(path,safe="/"),raw=True)

    def guard(self,repo,branch):
        feature(branch)
        if repo!=self.s.git_repo or branch==self.s.target_branch: raise Fault(500,"Invalid write target")
    def branch(self,repo,name,parent):
        self.guard(repo,name)
        try:
            self.fetch("POST",self.root(repo)+"/refs/branches",json={"name":name,"target":{"hash":parent}})
        except Fault as err:
            if err.status!=409: raise
            self.head(repo,name) # Recovery only; service checks the tree before reusing it.
    def commit(self,repo,name,parent,path,contents,message):
        self.guard(repo,name)
        parts=path.split("/")
        from .discovery import target_parts
        if target_parts(self.s.policy,path) is None:
            raise Fault(422,"Unapproved repository path")
        self.fetch("POST",self.root(repo)+"/src",empty_response=True,data={"branch":name,"parents":parent,"message":message},
                   files={"/"+path:(parts[-1],contents.encode(),"application/yaml")})
    def verify_feature(self,repo,branch,path,expected_version,updated):
        """Permit exactly one modified file and a single parent whose file matches the loaded version."""
        from .values import version
        self.guard(repo,branch)
        head=self.head(repo,branch)
        root=self.root(repo)
        commit=self.fetch("GET",root+"/commit/"+q(head))
        parents=commit.get("parents",[])
        if len(parents)!=1: raise Fault(409,"Unexpected feature branch history")
        parent=parents[0]["hash"]
        if not re.fullmatch(r"[0-9a-f]{40,64}",parent): raise Fault(502,"Invalid commit parent")
        rows=list(self.pages(root+"/diffstat/"+q(head),{"pagelen":2},max_pages=2))
        if (len(rows)!=1 or rows[0].get("status")!="modified" or not all((rows[0].get(k) or {}).get("path")==path for k in ("old","new"))
            or self.read(repo,head,path)!=updated or version(self.read(repo,parent,path))!=expected_version):
            raise Fault(409,"Unexpected feature branch contents. Inspect the branch before retrying.")
        return parent

    def pull(self,repo,target,branch,title,metadata):
        self.guard(repo,branch)
        if target!=self.s.target_branch: raise Fault(500,"Invalid PR destination")
        lines=[title,"",f"Application: {metadata['application']}",f"Environment: {metadata['environment']}",
               f"File: `{metadata['path']}`",f"Requested by: {metadata['requester']}",f"UTC: {metadata['timestamp']}"]
        if metadata.get("converted_from"):
            lines.append(f"YAML section: {metadata['converted_from']} → env (list)")
        for category in ("added","updated","removed"):
            lines.append(f"{category.title()}: "+(", ".join(metadata[category]) or "none"))
        description="\n".join(lines)+MARK+json.dumps(metadata,ensure_ascii=True,sort_keys=True)+"\n```"
        body=self.fetch("POST",self.root(repo)+"/pullrequests",json={"title":title,"description":description,
            "source":{"branch":{"name":branch}},"destination":{"branch":{"name":target}},"close_source_branch":False})
        record=self.record(repo,body,target)
        if record is None and isinstance(body.get("id"),int):
            record = self.detail(repo,target,body["id"])
        if record is None: raise Fault(502,"Created PR identity could not be verified; check service account UUID")
        return record
    def record(self,repo,item,target):
        try:
            branch=item["source"]["branch"]["name"]
            if (item["author"]["uuid"]!=self.bot or not branch.startswith(PREFIX) or
                item["source"]["repository"]["uuid"]!=item["destination"]["repository"]["uuid"] or
                item["destination"]["branch"]["name"]!=target): return None
            feature(branch)
            part=item["description"].split(MARK)[-1].removesuffix("\n```")
            metadata=json.loads(part)
            num=int(item["id"])
            return Record(**metadata,id=num,url=f"https://bitbucket.org/{q(self.s.workspace)}/{q(repo)}/pull-requests/{num}",
                          branch=branch,state=item["state"]).model_dump()
        except (ValueError,KeyError,TypeError,Fault): return None

    def records(self,repo,target,branch=None):
        params=[("state",state) for state in ("OPEN","MERGED","DECLINED","SUPERSEDED")]
        if branch: feature(branch)
        clause=f'source.branch.name = "{branch}"' if branch else f'source.branch.name ~ "{PREFIX}"'
        params+=[("q",clause),("sort","-updated_on"),("pagelen","50")]
        out=[]
        for item in self.pages(self.root(repo)+"/pullrequests",params):
            row=self.record(repo,item,target)
            if row: out.append(row)
            if len(out)>=100: break
        return out
    def detail(self,repo,target,num):
        return self.record(repo,self.fetch("GET",self.root(repo)+f"/pullrequests/{num}"),target)
