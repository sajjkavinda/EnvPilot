import tempfile
import unittest
from pathlib import Path
from portal.local import LocalRepos
from portal.contracts import Edit
from pydantic import ValidationError

class LocalTest(unittest.TestCase):
    def test_feature_tree_isolated_and_durable(self):
        from .support import context
        temp,s,r=context()
        self.addCleanup(temp.cleanup)
        path="example-worker/dev/values.yaml"
        base=r.head(s.git_repo,s.target_branch)
        raw=r.read(s.git_repo,base,path)
        r.branch(s.git_repo,"feature/mock",base)
        r.commit(s.git_repo,"feature/mock",base,path,"changed","test")
        again=LocalRepos(r.database,r.root,s)
        self.assertEqual(again.read(s.git_repo,again.head(s.git_repo,s.target_branch),path),raw)
        self.assertNotEqual(again.head(s.git_repo,"feature/mock"),base)

    def test_protected_names(self):
        with self.assertRaises(ValidationError):
            Edit(name="API_TOKEN", action="add", data={"kind":"plain","value":"hidden"})
