import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from pydantic import Field, model_validator
from .contracts import Model

SEG = re.compile(r"^[a-zA-Z0-9_][a-zA-Z0-9._-]{0,127}$")

def safe_path(path):
    return isinstance(path,str) and len(path)<=1024 and all(SEG.fullmatch(p) for p in path.split("/"))

class Grant(Model):
    applications: list[str]
    environments: list[str]

class Policy(Model):
    environments: dict[str,str]
    filenames: list[str] = Field(min_length=1)
    allow_unlisted_plain: bool = False
    plain_defaults: dict[str,str] = Field(default_factory=dict)
    group_roles: dict[str,list[str]]
    roles: dict[str,Grant]
    plain_rules: dict[str,dict[str,str]]
    secret_refs: dict[str,dict[str,dict[str,list[str]]]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def coherent(self):
        if len(set(self.environments.values())) != len(self.environments):
            raise ValueError("Environment directories must be unique")
        if not all(SEG.fullmatch(x) for x in [*self.environments,*self.environments.values(),*self.filenames]):
            raise ValueError("Invalid environment or filename")
        if any(role not in self.roles for roles in self.group_roles.values() for role in roles):
            raise ValueError("Unknown role")
        if any(env not in self.environments for g in self.roles.values() for env in g.environments):
            raise ValueError("Unknown environment grant")
        for rules in [self.plain_defaults,*self.plain_rules.values()]:
            for pattern in rules.values():
                re.compile(pattern)
        return self

@dataclass(frozen=True)
class Settings:
    mode: Literal["mock","bitbucket-local","live"]
    policy: Policy
    git_repo: str
    target_branch: str
    origin: str
    issuer: str = ""
    client: str = ""
    audience: str = ""
    scope: str = "config.manage"
    workspace: str = ""
    aws_secret: str = ""
    mock_group: str = "demo-platform"

    @classmethod
    def load(cls):
        env = os.environ
        mode = env.get("PORTAL_MODE","live")
        if mode not in ("mock","bitbucket-local","live"):
            raise ValueError("Unknown PORTAL_MODE")
        local = mode != "live"
        root = Path(__file__).resolve().parents[2]
        policy_file = env.get("POLICY_FILE") or (root/"config/demo.json" if local else "/etc/portal/policy.json")
        policy = Policy.model_validate_json(Path(policy_file).read_text())
        repo = "env-var-test-repo"
        origin = env.get("PORTAL_ORIGIN", "http://127.0.0.1:5173" if local else "")
        branch = env.get("BITBUCKET_TARGET_BRANCH", "demo-main" if mode == "mock" else "")
        if (not branch and mode != "bitbucket-local") or branch.startswith("feature/config-update/"):
            raise ValueError("Configure BITBUCKET_TARGET_BRANCH with the actual destination branch")
        if local and (urlsplit(origin).hostname != "127.0.0.1" or urlsplit(origin).scheme != "http"):
            raise ValueError("Local modes require a loopback portal origin")
        s = cls(mode, policy, repo, branch, origin, env.get("OKTA_ISSUER","").rstrip("/"),
                env.get("OKTA_CLIENT_ID",""), env.get("OKTA_AUDIENCE",""), env.get("OKTA_SCOPE","config.manage"),
                env.get("BITBUCKET_WORKSPACE",""), env.get("AWS_SECRET_NAME",""), env.get("MOCK_GROUP","demo-platform"))
        if mode != "mock" and not SEG.fullmatch(s.workspace):
            raise ValueError("Configure BITBUCKET_WORKSPACE")
        if mode == "live" and (not all([s.client,s.audience,s.scope,s.aws_secret])
                               or not s.issuer.startswith("https://") or not origin.startswith("https://")):
            raise ValueError("Configure HTTPS, Okta and the credential secret ARN")
        return s
