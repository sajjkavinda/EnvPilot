import unittest
from portal.values import Values
from portal.contracts import Edit,Fault
from .support import ROOT
def edit(n,op,data=None): return Edit(name=n,action=op,data=data)
def val(v): return {"kind":"plain","value":v}
ref={"kind":"secret","secret":"app-secrets","key":"password"}
class ValuesTest(unittest.TestCase):
    def test_sample_exact_bytes_and_sensitive_dsn(self):
        raw=(ROOT/"sample-repo/session-manager-service/dev/values-central-europe.yaml").read_text()
        v=Values(raw,True)
        self.assertEqual(v.visible("MONGO_DSN").kind,"protected")
        _,result=v.apply([edit("SERVICE_PORT","update",val(9000))])
        self.assertEqual(result,raw.replace("SERVICE_PORT: 8080","SERVICE_PORT: 9000"))
        with self.assertRaises(Fault): v.apply([edit("NEW_PASSWORD","add",ref)])
        with self.assertRaises(Fault): v.apply([edit("SERVICE_PORT","update",val("9000"))])
    def test_reference_update_add_delete_and_comments(self):
        raw='replicaCount: 5\nenv:\n  - name: A # keep\n    value: "10"\n  - name: B\n    value: x\n# next\nimage: 0000\n'
        _,result=Values(raw,True).apply([edit("A","update",ref),edit("B","remove"),edit("C","add",val("new"))])
        self.assertTrue(result.endswith("# next\nimage: 0000\n"))
        v=Values(result,True)
        self.assertEqual(list(v.rows),["A","C"])
        _,result=v.apply([edit("A","update",{**ref,"key":"new-key"})])
        self.assertIn('"new-key"',result)
    def test_empty_add_remove_last_crlf_and_no_final_newline(self):
        for schema,empty in [("env","[]"),("env_variables","{}")]:
            raw=f"{schema}: {empty} # section\r\nother: yes"
            _,out=Values(raw,True).apply([edit("A","add",val("001"))])
            _,out=Values(out,True).apply([edit("A","remove")])
            self.assertEqual(len(Values(out,True).rows),0)
            self.assertTrue(out.endswith("other: yes"))
    def test_reject_unsupported(self):
        for raw in ["env: {}","env: []\nenv_variables: {}","env_variables: {A: []}",
                    "env_variables:\n  A: 10\n  A: 11","env: &x []\ncache: *x",
                    "env:\n  - name: A\n    valueFrom:\n      fieldRef: x","unknown: 1","env: []\n---\nenv: []"]:
            with self.subTest(raw=raw),self.assertRaises(Fault): Values(raw,True)
    def test_unchanged_scalar_comment(self):
        _,out=Values("env_variables:\n  A: 1 # cap\nother: 0000",True).apply([edit("A","update",val(12))])
        self.assertEqual(out,"env_variables:\n  A: 12 # cap\nother: 0000")
    def test_unicode_and_comment_on_reference_conversion(self):
        raw='env:\n  - name: A # keep this comment\n    value: "text"\n'
        _,out=Values(raw,True).apply([edit("A","update",ref)])
        self.assertIn("- name: A # keep this comment",out)
        _,out=Values(raw,True).apply([edit("A","update",val("🔧 é"))])
        self.assertEqual(Values(out,True).rows["A"].variable.data.value,"🔧 é")

    def test_legacy_conversion_checks_schema_and_preserves_layout(self):
        source = 'replicaCount: 2\r\nenv_variable: # legacy\r\n  COUNT: 4 # keep\r\n  # enabled\r\n  FLAG: false\r\nimage: 0001'
        converted = Values(source, True).as_env()
        self.assertEqual(converted.schema, "env")
        self.assertEqual(converted.visible("COUNT").value, "4")
        self.assertEqual(converted.visible("FLAG").value, "false")
        self.assertIn('"4" # keep\r\n  # enabled\r\n', converted.raw)
        self.assertTrue(converted.raw.endswith("image: 0001"))
        empty = Values("env_variables: {} # keep\n", True).as_env()
        self.assertEqual(empty.raw,"env: [] # keep\n")
        with self.assertRaises(Fault):
            Values("env: []\n", True).as_env()
        with self.assertRaises(Fault):
            Values("env: []\nenv_variable: {}\n", True)
