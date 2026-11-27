from dataclasses import replace
import json
import unittest
import httpx
from portal.bitbucket import Bitbucket, MARK
from portal.contracts import Fault
from .support import context
class BitbucketTest(unittest.TestCase):
    def setUp(self):
        tmp,s,r=context()
        self.addCleanup(tmp.cleanup)
        self.s=replace(s,workspace="example")
        self.branch="feature/config-update/dev/"+32*"a"
        self.meta=dict(application="sample",environment="dev",path="sample/dev/values.yaml",requester="dev",timestamp="2026-01-01T00:00:00Z",added=["A"],updated=[],removed=[])
        self.calls=[]
        def handler(req):
            self.calls.append(req)
            path=req.url.path
            if path.endswith("pullrequests"):
                if req.method=="GET":return httpx.Response(200,json={"values":[]})
                reqbody=json.loads(req.content)
                return httpx.Response(201,json=dict(id=42,state="OPEN",description=reqbody["description"],author={"uuid":"bot"},
                  source={"branch":{"name":self.branch},"repository":{"uuid":"repo"}},
                  destination={"branch":{"name":"demo-main"},"repository":{"uuid":"repo"}}))
            if req.method=="GET" and "/refs/branches/" in path:return httpx.Response(200,json={"target":{"hash":"a"*40}})
            return httpx.Response(201,json={})
        self.api=Bitbucket(self.s,httpx.Client(transport=httpx.MockTransport(handler)),lambda:None,"bot")
    def test_wire_workflow(self):
        repo=self.s.git_repo
        base=self.api.head(repo,"demo-main")
        self.api.branch(repo,self.branch,base)
        self.api.commit(repo,self.branch,base,self.meta["path"],"env: []\n","Update A")
        r=self.api.pull(repo,"demo-main",self.branch,"Update A",self.meta)
        self.assertEqual(r["state"],"OPEN")
        self.assertIn(b'name="/sample/dev/values.yaml"',self.calls[2].content)
        self.assertIn(self.branch.encode(),self.calls[2].content)
        self.assertIn(base.encode(),self.calls[2].content)
        self.assertEqual(json.loads(self.calls[1].content)["target"]["hash"],base)
        self.assertEqual(json.loads(self.calls[3].content)["destination"]["branch"]["name"],"demo-main")
        self.assertEqual(r["id"],42)
    def test_path_and_branch_guards(self):
        for branch,path in [("demo-main","dev/a/values.yaml"),(self.branch,"../dev/a/values.yaml"),(self.branch,"dev/a/admin.yaml")]:
            with self.assertRaises(Fault): self.api.commit(self.s.git_repo,branch,"a"*40,path,"", "")
        self.assertEqual(self.calls,[])
