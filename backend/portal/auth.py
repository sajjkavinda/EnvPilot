import secrets
from pathlib import Path
import re
import time
from threading import Lock
import httpx
import jwt
from .contracts import Fault, Identity

class Auth:
    def __init__(self, settings, client, operator_id=""):
        self.operator_id = operator_id
        self.s, self.client = settings, client
        if settings.mode == "bitbucket-local":
            self.operator_token = Path("/run/secrets/portal_session").read_text().strip()
            if not re.fullmatch(r"[0-9a-f]{64}", self.operator_token):
                raise RuntimeError("Missing local operator session")
        self.keys, self.refresh, self.lock = {}, 0., Lock()

    def key(self, kid):
        now = time.monotonic()
        with self.lock:
            if kid in self.keys and now < self.refresh+300:
                return self.keys[kid]
            if self.refresh and now < self.refresh+10:
                raise Fault(401,"Unknown signing key")
            try:
                res = self.client.get(self.s.issuer + "/v1/keys")
                res.raise_for_status()
                self.keys = {k["kid"]:jwt.PyJWK(k, algorithm="RS256").key for k in res.json()["keys"]
                             if k.get("kty")=="RSA" and k.get("use","sig")=="sig" and k.get("alg","RS256")=="RS256"}
                self.refresh = now
            except (httpx.HTTPError, ValueError, KeyError, jwt.PyJWTError):
                raise Fault(503,"Identity provider keys unavailable") from None
        if kid not in self.keys: raise Fault(401,"Unknown signing key")
        return self.keys[kid]

    def identity(self, header):
        if self.s.mode == "bitbucket-local":
            if not secrets.compare_digest((header or "").encode(), ("Bearer "+self.operator_token).encode()):
                raise Fault(401,"Enter the local access code from your terminal")
            return Identity(subject=self.operator_id,name=self.operator_id,groups=["demo-platform"])
        if self.s.mode == "mock":
            return Identity(subject="local-user",name="Local developer",groups=[self.s.mock_group])
        if not header or not header.startswith("Bearer ") or len(header)>20000:
            raise Fault(401,"A valid access token is required")
        token = header[7:]
        try:
            hdr = jwt.get_unverified_header(token)
            if hdr.get("alg")!="RS256" or not isinstance(hdr.get("kid"),str):
                raise ValueError()
            claims = jwt.decode(token, self.key(hdr["kid"]), algorithms=["RS256"],issuer=self.s.issuer,
                                audience=self.s.audience, options={"require":["exp","iat","sub","aud","iss","cid","scp","groups"]})
            groups,scopes = claims["groups"], claims["scp"]
            if (claims["cid"] != self.s.client or not isinstance(groups,list) or not all(isinstance(x,str) for x in groups)
                or not isinstance(scopes,list) or self.s.scope not in scopes):
                raise ValueError()
            return Identity(subject=claims["sub"], name=claims.get("preferred_username") or claims["sub"], groups=groups)
        except (ValueError,KeyError,jwt.PyJWTError):
            raise Fault(401,"Access token is invalid or expired") from None

def roles(policy, who):
    return sorted({role for group in who.groups for role in policy.group_roles.get(group,[])})

def permits(policy, who, app, env):
    return any(env in policy.roles[r].environments and
               (app in policy.roles[r].applications or "*" in policy.roles[r].applications) for r in roles(policy,who))

def check_plain(policy, app, name, value):
    pattern = policy.plain_rules.get(app,{}).get(name, policy.plain_defaults.get(name))
    if pattern is None:
        if policy.allow_unlisted_plain:
            return
        raise Fault(422,f"{name} needs a plain-value rule in the portal policy for {app}")
    token = str(value).lower() if type(value) is bool else str(value)
    if not re.fullmatch(pattern,token):
        if re.fullmatch(r"[a-zA-Z0-9_-]+(?:\|[a-zA-Z0-9_-]+)+", pattern):
            raise Fault(422,f"{name} accepts these values: {', '.join(pattern.split('|'))}")
        raise Fault(422,f"The value for {name} must match its approved format for {app}")
