import unittest
from uuid import uuid4
from fastapi.testclient import TestClient
from portal.api import create_app
from portal.discovery import target_parts
from .support import context


class Discovery(unittest.TestCase):
    def setUp(self):
        temp, self.settings, self.repo = context()
        self.addCleanup(temp.cleanup)
        self.client = TestClient(create_app(self.settings,self.repo),base_url="http://127.0.0.1")

    def test_new_service_appears_and_blank_file_can_be_initialized(self):
        route = "/api/applications"
        self.assertTrue(self.client.get(route).json())
        path = self.repo.root / "new-svc/dev/values.yaml"
        path.parent.mkdir(parents=True)
        path.touch()
        rows = self.client.get(route).json()
        app = next(row for row in rows if row["id"]=="new-svc")
        target = app["targets"][0]
        self.assertEqual(target["path"],"new-svc/dev/values.yaml")
        config = self.client.get(route+"/new-svc/config",params={"environment":"dev","configuration":target["id"]}).json()
        self.assertEqual(config["variables"],[])
        self.assertEqual(config["schema_type"],"env")
        body = dict(application=app["id"],environment="dev",configuration=target["id"],
                    version=config["version"],request_id=str(uuid4()),edits=[
                        {"name":"LOG_LEVEL","action":"add","data":{"kind":"plain","value":"debug"}}])
        preview=self.client.post("/api/config/preview",json=body)
        self.assertEqual(preview.json()["path"], target["path"])
        pr=self.client.post("/api/config/pull-requests",json=body)
        self.assertEqual(pr.status_code,201,pr.text)
        sha=self.repo.head(self.settings.git_repo,pr.json()["branch"])
        self.assertEqual(self.repo.read(self.settings.git_repo,sha,target["path"]),'env:\n  - name: LOG_LEVEL\n    value: "debug"\n')
        self.assertEqual(path.read_bytes(),b"")
        path.unlink()
        self.assertNotIn("new-svc",[a["id"] for a in self.client.get(route).json()])

    def test_approved_layout_only(self):
        for path in ["dev/payments/values.yaml","payments/main/values.yaml","payments/dev/readme.md",
                     "../dev/values.yaml","payments/dev/../env.yaml","payments/dev/sub/values.yaml"]:
            self.assertIsNone(target_parts(self.settings.policy,path))
        p=self.repo.root/"shadow/dev/values.yaml"
        p.parent.mkdir(parents=True)
        p.symlink_to(self.repo.root/"example-worker/dev/values.yaml")
        self.assertNotIn("shadow",[a["id"] for a in self.client.get("/api/applications").json()])

    def test_service_inventory_above_old_250_limit(self):
        for i in range(305):
            p=self.repo.root/f"service-{i}/dev/values.yaml"
            p.parent.mkdir(parents=True)
            p.write_text("env: []\n")
        rows=self.client.get("/api/applications").json()
        self.assertEqual(len(rows),307)
