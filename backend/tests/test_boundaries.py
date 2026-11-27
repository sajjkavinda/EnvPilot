import unittest
from uuid import uuid4
from pydantic import ValidationError
from portal.contracts import Proposal,Edit,Identity,Fault
from portal.auth import check_plain
from portal.settings import Policy
from portal.service import Service
from .support import context

class Boundaries(unittest.TestCase):
    def setUp(self):
        temp,self.s,self.r=context();self.addCleanup(temp.cleanup)
        self.svc=Service(self.s,self.r)
        self.dev=Identity(subject="a",name="a",groups=["demo-dev"])
    def test_duplicate_invalid_names_and_no_arbitrary_paths(self):
        app=self.svc.applications(self.dev)[0]
        base=dict(application=app.id,environment="dev",configuration=app.targets[0].id,version="a"*64,request_id=str(uuid4()))
        e=dict(action="add",name="LOG_LEVEL",data={"kind":"plain","value":"debug"})
        for body in [dict(base,edits=[e,e]),dict(base,edits=[dict(e,name="1BAD")]),
                     dict(base,edits=[e],path="../values.yaml"),dict(base,edits=[e],branch="master"),
                     dict(base,edits=[dict(e,data={"kind":"plain","value":"https://admin:pw@db.internal"})])]:
            with self.assertRaises(ValidationError):Proposal.model_validate(body)
    def test_real_target_change_and_unrelated_commit(self):
        app=next(a for a in self.svc.applications(self.dev) if a.id=="example-worker")
        t=app.targets[0]
        snap=self.svc.snapshot(self.dev,app.id,"dev",t.id)
        p=Proposal(application=app.id,environment="dev",configuration=t.id,version=snap.version,request_id=str(uuid4()),
                   edits=[Edit(action="add",name="LOG_LEVEL",data={"kind":"plain","value":"debug"})])
        h=self.r.head(self.s.git_repo,self.s.target_branch)
        (self.r.root/"unrelated.yaml").write_text("other: 1")
        self.assertTrue(self.svc.preview(self.dev,p).changes)
        h=self.r.head(self.s.git_repo,self.s.target_branch)
        (self.r.root/t.path).write_text("env: []")
        with self.assertRaises(Fault) as c:self.svc.submit(self.dev,p)
        self.assertEqual(c.exception.status,409)
    def test_secret_allowlist(self):
        app=next(a for a in self.svc.applications(self.dev) if a.id=="example-worker");t=app.targets[0]
        snap=self.svc.snapshot(self.dev,app.id,"dev",t.id)
        p=Proposal(application=app.id,environment="dev",configuration=t.id,version=snap.version,request_id=str(uuid4()),
                   edits=[Edit(action="add",name="PASSWORD",data={"kind":"secret","secret":"arbitrary","key":"admin"})])
        with self.assertRaises(Fault):self.svc.submit(self.dev,p)

    def test_unlisted_plain_variables_for_a_new_service(self):
        path = self.r.root / "new-service/dev/values.yaml"
        path.parent.mkdir(parents=True)
        path.write_text("env_variables: {}\nreplicaCount: 2\n")
        app = next(a for a in self.svc.applications(self.dev) if a.id == "new-service")
        target = app.targets[0]
        snapshot = self.svc.snapshot(self.dev, app.id, "dev", target.id)
        settings = {"CHECKOUT_LABEL": "rollout wave two", "RETRY_BUDGET": 12,
                    "USE_NEW_CACHE": True, "TEST_VAR": "an ordinary new value"}
        edits = [Edit(action="add", name=name, data={"kind": "plain", "value": value})
                 for name, value in settings.items()]
        proposal = Proposal(application=app.id, environment="dev", configuration=target.id,
                            version=snapshot.version, request_id=str(uuid4()), edits=edits)
        changes = self.svc.preview(self.dev, proposal).changes
        self.assertEqual({change.name: change.after.value for change in changes}, settings)
        pr = self.svc.submit(self.dev, proposal)
        self.assertEqual(pr.added, list(settings))
        feature_head = self.r.head(self.s.git_repo, pr.branch)
        updated = self.r.read(self.s.git_repo, feature_head, target.path)
        self.assertIn("replicaCount: 2", updated)
        self.assertNotIn("CHECKOUT_LABEL", path.read_text())
        # Simulate review and merge, then open the same file in a fresh session.
        path.write_text(updated)
        merged = self.svc.snapshot(self.dev, app.id, "dev", target.id)
        self.assertEqual({v.name: v.data.value for v in merged.variables}, settings)

    def test_explicit_rules_and_legacy_allowlist(self):
        current = self.s.policy
        with self.assertRaises(Fault):
            check_plain(current, "new-service", "LOG_LEVEL", "mistyped")
        with self.assertRaises(Fault):
            check_plain(current, "example-worker", "ENV", "unexpected")
        legacy = Policy.model_validate(current.model_dump(exclude={"allow_unlisted_plain"}))
        with self.assertRaises(Fault):
            check_plain(legacy, "new-service", "CHECKOUT_LABEL", "wave two")

    def test_sensitive_names_and_literals_on_unlisted_settings(self):
        for name, value in [("DB_PASSWORD", "sample"), ("PRIVATE_KEY", "sample"),
                            ("CHECKOUT_LABEL", "Bearer sample"), ("UPSTREAM", "https://user:example@host"),
                            ("CACHE_OPTIONS", '{"api_key":"example"}'), ("LABEL", "aB3" * 12)]:
            with self.subTest(name=name), self.assertRaises(ValidationError):
                Edit(action="add", name=name, data={"kind": "plain", "value": value})
        path = self.r.root / "new-service/dev/values.yaml"
        path.parent.mkdir(parents=True)
        path.write_text('env_variables:\n  ENDPOINT: "https://user:example@host"\n  API_TOKEN: "sample"\n')
        app = next(a for a in self.svc.applications(self.dev) if a.id == "new-service")
        snapshot = self.svc.snapshot(self.dev, app.id, "dev", app.targets[0].id)
        self.assertTrue(all(variable.data.kind == "protected" for variable in snapshot.variables))
        self.assertNotIn("user:example", snapshot.model_dump_json())
        self.assertNotIn("sample", snapshot.model_dump_json())
