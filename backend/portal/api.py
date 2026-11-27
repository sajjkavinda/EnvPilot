import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
import httpx
from fastapi import Depends,FastAPI,Request,Security
from fastapi.security import HTTPBearer,HTTPAuthorizationCredentials
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from .auth import Auth,roles
from .bitbucket import Bitbucket,Credentials
from .contracts import Application,Fault,Me,Model,Preview,Proposal,Record,Snapshot
from .local import LocalRepos
from .service import Service
from .settings import Settings
from .web import Boundary,Limits

class PublicConfig(Model):
    mode:str
    issuer:str
    client_id:str
    scope:str
class Health(Model):
    status:str

def create_app(settings=None,repo=None,client=None):
    s=settings or Settings.load()
    http=client or httpx.Client(timeout=httpx.Timeout(12,connect=4),follow_redirects=False,trust_env=False)
    root=Path(__file__).resolve().parents[2]
    if repo is None:
        if s.mode=="mock":
            repo=LocalRepos(os.getenv("MOCK_DB","/tmp/gitops-portal/demo.sqlite"),os.getenv("LOCAL_REPO",root/"sample-repo"),s)
        else:
            from ruamel.yaml import YAML  # fail startup if round-trip engine is missing
            if s.mode == "bitbucket-local":
                repo = Bitbucket.local_test(s,http)
                s = repo.s
            else:
                repo=Bitbucket(s,http,Credentials(s.aws_secret),os.environ["BITBUCKET_BOT_UUID"])
    audit_log=logging.getLogger("portal.audit")
    audit_log.setLevel(logging.INFO)
    if not audit_log.handlers:
        import sys
        audit_log.addHandler(logging.StreamHandler(sys.stdout))
        audit_log.propagate=False
    svc=Service(s,repo)
    auth=Auth(s,http,operator_id=repo.bot if s.mode=="bitbucket-local" else "")
    limit=Limits(120)
    @asynccontextmanager
    async def lifespan(app):
        yield
        if client is None: http.close()
    app=FastAPI(title="GitOps Configuration Manager",version="1.0.0",docs_url=None,redoc_url=None,
                openapi_url="/api/openapi.json",lifespan=lifespan)
    app.add_middleware(CORSMiddleware,allow_origins=[s.origin],allow_methods=["GET","POST"],
                       allow_headers=["Authorization","Content-Type"],allow_credentials=False)
    app.add_middleware(Boundary,origin=s.origin,mock=s.mode!="live")
    # Mock auth is dev-only. Reject non-loopback browser Host headers (including DNS rebinding).
    if s.mode!="live":
        from starlette.middleware.trustedhost import TrustedHostMiddleware
        app.add_middleware(TrustedHostMiddleware,allowed_hosts=["localhost","127.0.0.1","[::1]"])
    @app.exception_handler(Fault)
    async def fault(request,err): return JSONResponse({"detail":err.message},status_code=err.status)
    @app.exception_handler(RequestValidationError)
    async def invalid(request,err):
        # ValidationError.input and parser diagnostic excerpts can contain credentials.
        locations=[".".join(str(v) for v in e["loc"] if isinstance(v,int) or v in {
            "body","edits","data","name","value","secret","key","request_id","version","application","configuration","environment"
        }) for e in err.errors()[:6]]
        safe_reasons={
            "Duplicate variable name","This variable requires a secret reference",
            "Supply data only for additions and updates","Expected a UUID v4",
            "Integer outside exact browser range","Invalid scalar"
        }
        reasons=[str(item.get("ctx",{}).get("error","")) for item in err.errors()]
        message=next((msg for msg in reasons if msg in safe_reasons),None)
        return JSONResponse({"detail":message or "Invalid request fields: "+", ".join(locations)},status_code=422)
    @app.exception_handler(Exception)
    async def unknown(request,err):
        logging.getLogger("portal.errors").error("Unhandled request failure: %s",type(err).__name__)
        return JSONResponse({"detail":"Request failed. Consult the portal operator."},status_code=500)
    bearer=HTTPBearer(auto_error=False)
    def identity(token:Annotated[HTTPAuthorizationCredentials|None,Security(bearer)]):
        user=auth.identity("Bearer "+token.credentials if token else None)
        if not limit.accept(user.subject): raise Fault(429,"Identity request limit exceeded")
        return user
    User=Depends(identity)
    @app.get("/health",response_model=Health)
    def health(): return {"status":"ok"}
    @app.get("/ready",response_model=Health)
    def ready():
        # This process is ready to serve. Repository/IdP incidents are request errors.
        return {"status":"ready"}
    @app.get("/api/auth/settings",response_model=PublicConfig)
    def public(): return dict(mode=s.mode,issuer=s.issuer,client_id=s.client,scope=s.scope)
    @app.get("/api/auth/me",response_model=Me)
    def me(user=User): return Me(name=user.name,roles=roles(s.policy,user))
    @app.get("/api/applications",response_model=list[Application])
    def applications(user=User): return svc.applications(user)
    @app.get("/api/applications/{application_id}",response_model=Application)
    def application(application_id:str,user=User):
        for a in svc.applications(user):
            if a.id==application_id: return a
        raise Fault(404,"Application unavailable")
    @app.get("/api/applications/{application_id}/environments",response_model=list[str])
    def environments(application_id:str,user=User): return sorted({t.environment for t in application(application_id,user).targets})
    @app.get("/api/applications/{application_id}/config",response_model=Snapshot)
    @app.get("/api/applications/{application_id}/variables",response_model=Snapshot)
    def config(application_id:str,environment:str,configuration:str,user=User):
        return svc.snapshot(user,application_id,environment,configuration)
    @app.post("/api/config/validate",response_model=Preview)
    @app.post("/api/config/preview",response_model=Preview)
    def preview(proposal:Proposal,user=User): return svc.preview(user,proposal)
    @app.post("/api/config/pull-requests",response_model=Record,status_code=201)
    def submit(proposal:Proposal,user=User): return svc.submit(user,proposal)
    @app.get("/api/pull-requests",response_model=list[Record])
    def history(user=User): return svc.history(user)
    @app.get("/api/pull-requests/{pull_request_id}",response_model=Record)
    def record(pull_request_id:int,user=User): return svc.history(user,pull_request_id)
    return app
