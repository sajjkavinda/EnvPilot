import base64
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch
import httpx

from portal.auth import Auth
from portal.bitbucket import Bitbucket
from portal.contracts import Fault
from .support import context


class LocalBitbucket(TestCase):
    def test_operator_identity_and_server_only_credentials(self):
        temp, settings, _ = context()
        self.addCleanup(temp.cleanup)
        settings = replace(settings,mode="bitbucket-local",workspace="example",target_branch="")
        credential = "Basic " + base64.b64encode(b"operator:simulated-token").decode()
        key = "a"*64

        def respond(req):
            self.assertEqual(req.headers["authorization"],credential)
            if req.url.path=="/2.0/user":
                return httpx.Response(200,json={"uuid":"{operator}"})
            if req.url.path == "/2.0/repositories/example/env-var-test-repo":
                return httpx.Response(200,json={"mainbranch":{"name":"team-test"}})
            self.assertIn("/repositories/example/env-var-test-repo/",req.url.path)
            return httpx.Response(200,json={"target":{"hash":"b"*40}})

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            with patch.dict("os.environ",BITBUCKET_EMAIL="operator"),patch("pathlib.Path.read_text",return_value="simulated-token"):
                adapter=Bitbucket.local_test(settings,client)
            with patch("pathlib.Path.read_text",return_value=key):
                auth=Auth(settings,client,operator_id=adapter.bot)
            for token in (None,"Bearer nope"):
                with self.assertRaises(Fault): auth.identity(token)
            self.assertEqual(auth.identity("Bearer "+key).subject,"{operator}")
            self.assertEqual(adapter.s.target_branch,"team-test")
            self.assertEqual(adapter.head(settings.git_repo,"team-test"),"b"*40)
            with self.assertRaises(Fault): adapter.root("other-repo")

    def test_listing_paginates_and_filters_without_fetching_values(self):
        temp, s, _ = context()
        self.addCleanup(temp.cleanup)
        s=replace(s,workspace="example")
        base="https://api.bitbucket.org/2.0/repositories/example/env-var-test-repo/src/"+"a"*40+"/"
        def respond(req):
            if req.url.params.get("page")=="2":
                return httpx.Response(200,json={"values":[{"type":"commit_file","path":"second/master/values-central-europe.yaml"}]})
            self.assertEqual(req.url.params["max_depth"],"3")
            return httpx.Response(200,json={"next":base+"?page=2","values":[
                {"type":"commit_directory","path":"first"},
                {"type":"commit_file","path":"first/dev/values.yaml"},
                {"type":"commit_file","path":"bad/dev/values.yaml","attributes":["link"]},
                {"type":"commit_file","path":".gitignore"}]})
        with httpx.Client(transport=httpx.MockTransport(respond)) as c:
            repo=Bitbucket(s,c,lambda:None,"{bot}")
            self.assertEqual(list(repo.files(s.git_repo,"a"*40,"")),["first/dev/values.yaml","second/master/values-central-europe.yaml"])
