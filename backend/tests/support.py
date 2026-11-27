import shutil
import tempfile
from pathlib import Path
from portal.settings import Settings, Policy
from portal.local import LocalRepos

ROOT = Path(__file__).resolve().parents[2]


def context():
    temp = tempfile.TemporaryDirectory()
    repo = Path(temp.name) / "repo"
    shutil.copytree(ROOT / "sample-repo", repo)
    s = Settings("mock", Policy.model_validate_json((ROOT/"config/demo.json").read_text()),
                 "env-var-test-repo", "demo-main", "http://127.0.0.1:5173")
    return temp, s, LocalRepos(Path(temp.name)/"local.db", repo, s)
