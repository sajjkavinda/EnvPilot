from dataclasses import replace
import json
import time
import unittest
from uuid import uuid4
import httpx,jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from portal.api import create_app
from portal.auth import Auth
from portal.contracts import Fault
from .support import context

class ApiTest(unittest.TestCase):
    def setUp(self):
        tmp,self.s,self.r=context()
        self.addCleanup(tmp.cleanup)
        self.client=TestClient(create_app(self.s,self.r),base_url="http://127.0.0.1")
    def test_schemas_routes_headers(self):
        for path in ["/health","/ready","/api/auth/me","/api/applications","/api/openapi.json","/api/pull-requests"]:
            res=self.client.get(path)
            self.assertEqual(res.status_code,200)
            self.assertEqual(res.headers["X-Content-Type-Options"],"nosniff")
        self.assertEqual(self.client.get("/api/applications/missing").status_code,404)
    def test_invalid_body_and_csrf(self):
        path="/api/config/preview"
        self.assertEqual(self.client.post(path,json={},headers={"origin":"https://evil.invalid"}).status_code,403)
        self.assertEqual(self.client.post(path,content="x"*100000,headers={"content-type":"application/json"}).status_code,413)
        response=self.client.post(path,json={"value":"super-private-marker"})
        self.assertEqual(response.status_code,422)
        self.assertNotIn("super-private-marker",response.text)
    def test_complete_developer_journey(self):
        a=next(a for a in self.client.get("/api/applications").json() if a["id"]=="example-worker")
        t=a["targets"][0]
        get=self.client.get("/api/applications/example-worker/config",params={"environment":"dev","configuration":t["id"]})
        body=dict(application=a["id"],environment="dev",configuration=t["id"],version=get.json()["version"],request_id=str(uuid4()),
                  edits=[dict(name="ENV",action="remove"),dict(name="DATABASE_PASSWORD",action="update",data={"kind":"secret","secret":"worker-secrets","key":"revised"}),dict(name="LOG_LEVEL",action="add",data={"kind":"plain","value":"warn"})])
        for endpoint in ["validate","preview","pull-requests"]:
            res=self.client.post("/api/config/"+endpoint,json=body)
            self.assertIn(res.status_code,[200,201],res.text)
        self.assertEqual(self.client.get("/api/pull-requests/1").json()["removed"],["ENV"])
    def test_scope_enforced_on_direct_api(self):
        c=TestClient(create_app(replace(self.s,mock_group="demo-dev"),self.r),base_url="http://127.0.0.1")
        app=next(a for a in self.client.get("/api/applications").json() if a["id"]=="session-manager-service")
        t=next(t for t in app["targets"] if t["environment"]=="master")
        self.assertEqual(c.get("/api/applications/session-manager-service/config",params={"environment":"master","configuration":t["id"]}).status_code,403)

class JwtTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    def setUp(self):
        tmp,s,r=context()
        self.addCleanup(tmp.cleanup)
        pub=json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        self.s=replace(s,mode="live",issuer="https://id.example.invalid/oauth2/portal",client="client",audience="api")
        self.auth=Auth(self.s,httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(200,json={"keys":[dict(pub,kid="sample")]}))))
    def token(self,**over):
        now=int(time.time())
        claims=dict(exp=now+120,iat=now,sub="developer",aud="api",iss=self.s.issuer,cid="client",scp=["config.manage"],groups=["demo-dev"])
        return "Bearer "+jwt.encode({**claims,**over},self.key,algorithm="RS256",headers={"kid":"sample"})
    def test_good(self): self.assertEqual(self.auth.identity(self.token()).subject,"developer")
    def test_jwt_failures(self):
        for change in [dict(aud="wrong"),dict(iss="other"),dict(exp=1),dict(cid="other"),dict(scp=[]),dict(groups="admin")]:
            with self.subTest(change=change),self.assertRaises(Fault): self.auth.identity(self.token(**change))
        token=self.token()
        for bad in [None,token.rsplit(".",1)[0]+".AAAA"]:
            with self.assertRaises(Fault):self.auth.identity(bad)

class HTTPAccessTest(unittest.TestCase):
    def test_live_http_requires_bearer(self):
        tmp,s,r=context()
        self.addCleanup(tmp.cleanup)
        settings=replace(s,mode="live",issuer="https://okta.example.invalid/oauth2/portal",audience="portal",client="spa")
        with TestClient(create_app(settings,r),base_url="https://portal.internal.example") as c:
            for path in ["/api/auth/me","/api/applications","/api/pull-requests"]:
                self.assertEqual(c.get(path).status_code,401)
            self.assertEqual(c.get("/api/auth/settings").json()["mode"],"live")
    def test_rate_limit_and_disallowed_host(self):
        from portal.web import Limits
        limits=Limits(2)
        self.assertEqual([limits.accept("user") for _ in range(3)],[True,True,False])
        self.assertTrue(limits.accept("another"))
        tmp,s,r=context()
        self.addCleanup(tmp.cleanup)
        with TestClient(create_app(s,r),base_url="http://unexpected.example") as c:
            self.assertEqual(c.get("/api/auth/me").status_code,400)
