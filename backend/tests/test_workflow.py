from uuid import uuid4
import unittest
from portal.contracts import Identity,Proposal,Fault
from portal.service import Service
from .support import context

class Workflow(unittest.TestCase):
    def setUp(self):
        tmp,self.s,self.repo=context()
        self.addCleanup(tmp.cleanup)
        self.api=Service(self.s,self.repo)
        self.user=Identity(subject="dev",name="Developer",groups=["demo-dev"])
        self.app=self.api.applications(self.user)[0]
        self.target=self.app.targets[0]
        self.snap=self.api.snapshot(self.user,self.app.id,"dev",self.target.id)
        self.p=Proposal(application=self.app.id,environment="dev",configuration=self.target.id,version=self.snap.version,
                        request_id=str(uuid4()),edits=[{"name":"LOG_LEVEL","action":"add","data":{"kind":"plain","value":"info"}}])
    def test_submit_and_retry(self):
        self.assertEqual(self.api.preview(self.user,self.p).changes[0].after.value,"info")
        before=self.repo.head(self.s.git_repo,self.s.target_branch)
        r=self.api.submit(self.user,self.p)
        self.assertEqual(self.api.submit(self.user,self.p).id,r.id)
        self.assertEqual(self.repo.head(self.s.git_repo,self.s.target_branch),before)
        self.assertEqual(self.api.history(self.user,r.id).state,"OPEN")
    def test_conflict(self):
        self.p.version="0"*64
        with self.assertRaises(Fault) as c:self.api.submit(self.user,self.p)
        self.assertEqual(c.exception.status,409)
    def test_protected_environment(self):
        self.p.environment="master"
        with self.assertRaises(Fault) as c:self.api.preview(self.user,self.p)
        self.assertEqual(c.exception.status,403)
    def test_masked_values_do_not_leak(self):
        t=next(t for a in self.api.applications(self.user) for t in a.targets if a.id=="session-manager-service" and t.file=="values-central-europe.yaml")
        data=self.api.snapshot(self.user,"session-manager-service","dev",t.id)
        self.assertNotIn("mongodb+000",data.model_dump_json())
