import json
from pathlib import Path
import unittest
import yaml
from .support import ROOT
class DeploymentTest(unittest.TestCase):
    def test_internal_ingress_and_no_cluster_permissions(self):
        deploy=ROOT/"deploy"
        docs=[]
        for p in deploy.glob("*.yaml"):
            docs+=list(yaml.safe_load_all(p.read_text()))
        ingress=next(x for x in docs if x["kind"]=="Ingress")
        annotations=ingress["metadata"]["annotations"]
        self.assertEqual(annotations["alb.ingress.kubernetes.io/scheme"],"internal")
        self.assertEqual(json.loads(annotations["alb.ingress.kubernetes.io/listen-ports"]),[{"HTTPS":443}])
        self.assertFalse(any(x["kind"] in {"RoleBinding","ClusterRoleBinding","Secret"} for x in docs))
        services={x["metadata"]["name"]:x for x in docs if x["kind"]=="Service"}
        for app in (x for x in docs if x["kind"]=="Deployment"):
            name=app["metadata"]["name"]
            pod=app["spec"]["template"]["spec"]
            self.assertFalse(pod["automountServiceAccountToken"])
            self.assertTrue(pod["securityContext"]["runAsNonRoot"])
            self.assertEqual(services[name]["spec"]["type"],"ClusterIP")
            self.assertEqual(services[name]["spec"]["selector"],app["spec"]["selector"]["matchLabels"])
            for c in pod["containers"]:
                self.assertTrue(c["securityContext"]["readOnlyRootFilesystem"])
                self.assertIn("readinessProbe",c)
        composition=yaml.safe_load((ROOT/"compose.yaml").read_text())
        self.assertEqual(composition["services"]["frontend"]["ports"],["127.0.0.1:${PORTAL_PORT:-8180}:8080"])
        self.assertNotIn("ports",composition["services"]["backend"])
    def test_kustomize_inputs_present(self):
        root=ROOT/"deploy"
        k=yaml.safe_load((root/"kustomization.yaml").read_text())
        files=list(k["resources"])
        for g in k["configMapGenerator"]:files+=g.get("files",[])+g.get("envs",[])
        self.assertTrue(all((root/f).is_file() for f in files))
