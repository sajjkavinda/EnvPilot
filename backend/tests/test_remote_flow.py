"""Run the FastAPI workflow through Bitbucket's HTTP contract without a network socket."""
from dataclasses import replace
import email
from email.policy import default
import json
from urllib.parse import unquote
from uuid import uuid4
import unittest
import httpx
from fastapi.testclient import TestClient
from portal.api import create_app
from portal.bitbucket import Bitbucket, MARK
from portal.contracts import Fault
from .support import context

class RemoteWorkflow(unittest.TestCase):
    def setUp(self):
        tmp,s,self.store=context()
        self.addCleanup(tmp.cleanup)
        self.s=replace(s,workspace="demo")
        self.trace=[]
        self.posts=[]
        self.unavailable=False
        self.client=httpx.Client(transport=httpx.MockTransport(self.endpoint))
        self.addCleanup(self.client.close)
        bb=Bitbucket(self.s,self.client,lambda:None,"{bot}")
        self.api=TestClient(create_app(self.s,bb),base_url="http://127.0.0.1")

    def endpoint(self,req):
        repo,route=req.url.path.split("/repositories/demo/",1)[1].split("/",1)
        self.trace.append((req.method,repo,route))
        def response(data,status=200):return httpx.Response(status,json=data)
        def pr_json(r):
            return dict(id=r["id"],state=r["state"],description=r["description"],author={"uuid":"{bot}"},
                        source={"branch":{"name":r["branch"]},"repository":{"uuid":"{config}"}},
                        destination={"branch":{"name":self.s.target_branch},"repository":{"uuid":"{config}"}})
        if route.startswith("refs/branches/"):
            try: sha=self.store.head(repo,route.removeprefix("refs/branches/"))
            except Fault: return response({},404)
            return response({"target":{"hash":sha}})
        if route=="refs/branches":
            body=json.loads(req.content)
            self.store.branch(repo,body["name"],body["target"]["hash"])
            return response({},201)
        if route.startswith("src/"):
            sha,path=route[4:].split("/",1)
            if not path:
                self.assertEqual(req.url.params["max_depth"],"3")
                return response({"values":[{"type":"commit_file","path":p} for p in self.store.files(repo,sha,path)]})
            try: raw=self.store.read(repo,sha,path)
            except Fault: return response({},404)
            if req.url.params.get("format")=="meta":return response({"type":"commit_file","path":path,"size":len(raw),"attributes":[]})
            return httpx.Response(200,text=raw)
        if route=="src" and req.method=="POST":
            msg=email.message_from_bytes(b"Content-Type: "+req.headers["content-type"].encode()+b"\r\n\r\n"+req.content,policy=default)
            parts={x.get_param("name",header="content-disposition"):x.get_payload(decode=True).decode() for x in msg.iter_parts()}
            path=next(k for k in parts if k.startswith("/"))
            self.store.commit(repo,parts["branch"],parts["parents"],path[1:],parts[path],parts["message"])
            return response({},201)
        if route.startswith(("commit/","diffstat/")):
            sha=route.split("/",1)[1]
            with self.store.tx() as db:
                parent,raw=db.execute("select parent,files from trees where hash=?",(sha,)).fetchone()
                base=json.loads(db.execute("select files from trees where hash=?",(parent,)).fetchone()[0])
            if route.startswith("commit/"):return response({"parents":[{"hash":parent}]})
            return response({"values":[{"status":"modified","old":{"path":p},"new":{"path":p}} for p,v in json.loads(raw).items() if base.get(p)!=v]})
        if route=="pullrequests" and req.method=="GET":
            clause=req.url.params["q"]
            return response({"values":[pr_json(p) for p in self.posts if " ~ " in clause or p["branch"] in clause]})
        if route=="pullrequests" and req.method=="POST":
            if self.unavailable:return response({},503)
            body=json.loads(req.content)
            row=dict(id=len(self.posts)+1,state="OPEN",branch=body["source"]["branch"]["name"],description=body["description"])
            self.posts.append(row)
            return response(pr_json(row),201)
        if route.startswith("pullrequests/"):
            return response(pr_json(self.posts[int(route.split("/")[1])-1]))
        self.fail(f"Unexpected simulated request: {req.method} {route}")

    def test_resume_after_pr_api_outage(self):
        app=self.api.get("/api/applications/example-worker").json()
        t=app["targets"][0]
        snap=self.api.get("/api/applications/example-worker/variables",params={"configuration":t["id"],"environment":"dev"}).json()
        body=dict(application=app["id"],environment="dev",configuration=t["id"],version=snap["version"],
                  edits=[dict(name="WAREHOUSE_REGION",action="add",data=dict(kind="plain",value="eu-west-2"))],request_id=str(uuid4()))
        original=self.store.head(self.s.git_repo,self.s.target_branch)
        self.unavailable=True
        self.assertEqual(self.api.post("/api/config/pull-requests",json=body).status_code,503)
        self.unavailable=False
        result=self.api.post("/api/config/pull-requests",json=body)
        self.assertEqual(result.status_code,201,result.text)
        self.assertEqual(result.json()["added"], ["WAREHOUSE_REGION"])
        self.assertEqual(self.trace.count(("POST",self.s.git_repo,"src")),1)
        self.assertEqual(self.api.post("/api/config/pull-requests",json=body).json()["id"],1)
        self.assertEqual(len(self.posts),1)
        self.assertEqual(self.store.head(self.s.git_repo,self.s.target_branch),original)
        self.posts[0]["state"]="MERGED"
        self.assertEqual(self.api.get("/api/pull-requests/1").json()["state"],"MERGED")
        self.assertNotIn('"value":', self.posts[0]["description"])

    def test_each_selected_file_is_the_only_change_in_its_pr(self):
        app = self.api.get("/api/applications/example-worker").json()
        files = {t["file"]: t for t in app["targets"] if t["environment"] == "dev"}
        self.assertEqual(set(files), {"values.yaml", "values-europe-central.yaml"})
        repo, branch = self.s.git_repo, self.s.target_branch
        base = self.store.head(repo, branch)
        originals = {t["path"]: self.store.read(repo, base, t["path"]) for t in files.values()}
        for filename, target in files.items():
            with self.subTest(filename=filename):
                snap = self.api.get("/api/applications/example-worker/config", params={
                    "configuration": target["id"], "environment": "dev"}).json()
                body = dict(application=app["id"], environment="dev", configuration=target["id"],
                            version=snap["version"], request_id=str(uuid4()), edits=[
                                dict(action="add", name="REGIONAL_LABEL", data=dict(kind="plain", value="blue")),
                                dict(action="update", name="REGION", data=dict(kind="plain", value="updated"))])
                preview = self.api.post("/api/config/preview", json=body).json()
                self.assertEqual(preview["path"], target["path"])
                expected_region = "us-east-1" if filename == "values.yaml" else "eu-central-1"
                self.assertEqual(preview["changes"][1]["before"]["value"], expected_region)
                result = self.api.post("/api/config/pull-requests", json=body)
                self.assertEqual(result.status_code, 201, result.text)
                pr = result.json()
                self.assertEqual(pr["path"], target["path"])
                head = self.store.head(repo, pr["branch"])
                for path, old in originals.items():
                    raw = self.store.read(repo, head, path)
                    if path == target["path"]:
                        self.assertIn('value: "updated"', raw)
                        self.assertIn("- name: REGIONAL_LABEL", raw)
                    else:
                        self.assertEqual(raw, old)
        self.assertEqual(self.store.head(repo, branch), base)

    def test_convert_old_file_in_the_selected_pr(self):
        path = self.store.root / "worker/dev/values-europe-central.yaml"
        path.parent.mkdir(parents=True)
        path.write_text('# header\nreplicaCount: 2\nenv_variables: # settings\n  PORT: 9000 # cap\nimage: {tag: "3"}\n')
        app = self.api.get("/api/applications/worker").json()
        target = app["targets"][0]
        snap = self.api.get("/api/applications/worker/config", params={
            "configuration":target["id"],"environment":"dev"}).json()
        body = dict(application=app["id"], environment="dev", configuration=target["id"],
                    version=snap["version"], request_id=str(uuid4()), convert_to_env=True, edits=[])
        self.assertEqual(self.api.post("/api/config/preview", json=body).json()["converted_from"], "env_variables")
        body["edits"] = [dict(action="add",name="LABEL",data=dict(kind="plain",value="EU"))]
        result = self.api.post("/api/config/pull-requests", json=body)
        self.assertEqual(result.status_code, 201, result.text)
        pr = result.json()
        self.assertEqual(pr["converted_from"], "env_variables")
        self.assertIn("env_variables → env", self.posts[0]["description"])
        head = self.store.head(self.s.git_repo, pr["branch"])
        self.assertEqual(self.store.read(self.s.git_repo,head,target["path"]),
                         '# header\nreplicaCount: 2\nenv: # settings\n  - name: PORT\n    value: "9000" # cap\n'
                         '  - name: LABEL\n    value: "EU"\nimage: {tag: "3"}\n')
        path.write_text('env_variables:\n  API_TOKEN: "protected-test-sample"\n')
        snap = self.api.get("/api/applications/worker/config", params={
            "configuration":target["id"],"environment":"dev"}).json()
        body.update(version=snap["version"],request_id=str(uuid4()),edits=[])
        for endpoint in ["preview", "pull-requests"]:
            error = self.api.post("/api/config/"+endpoint, json=body)
            self.assertEqual(error.status_code,422)
            self.assertNotIn("protected-test-sample",error.text)
        self.assertEqual(len(self.posts), 1)
