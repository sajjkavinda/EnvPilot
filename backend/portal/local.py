"""Durable, local repository simulator. Each commit stores an immutable tree."""
import hashlib
import json
import sqlite3
from pathlib import Path
from contextlib import contextmanager
from .contracts import Fault

class LocalRepos:
    def __init__(self, database, root, settings):
        self.root = Path(root)
        self.settings = settings
        self.database = database
        Path(database).parent.mkdir(parents=True, exist_ok=True)
        with self.tx() as db:
            db.execute("create table if not exists trees (hash text primary key, files text, parent text)")
            db.execute("create table if not exists refs (repo text, branch text, hash text, primary key(repo,branch))")
            db.execute("create table if not exists prs (id integer primary key, branch text unique, metadata text)")

    def sync(self, db):
        """Snapshot current mounted files only when their bytes change."""
        repo = self.settings.git_repo
        branch = self.settings.target_branch
        files = {}
        total = 0
        if not self.root.is_dir():
            raise Fault(503,"Local repository directory is unavailable")
        from .settings import SEG
        for service in self.root.iterdir():
            if not SEG.fullmatch(service.name) or service.is_symlink() or not service.is_dir():
                continue
            for directory in self.settings.policy.environments.values():
                folder = service / directory
                if folder.is_symlink() or not folder.is_dir():
                    continue
                for filename in self.settings.policy.filenames:
                    file = folder / filename
                    if file.is_symlink() or not file.is_file():
                        continue
                    with file.open("rb") as source:
                        content = source.read(512001)
                    total += len(content)
                    if len(content)>512000 or total>64*1024*1024:
                        raise Fault(422,"Local repository snapshot exceeds the size limit")
                    try:
                        files[file.relative_to(self.root).as_posix()] = content.decode("utf-8")
                    except UnicodeError:
                        raise Fault(422,"Local values files must use UTF-8") from None
        raw = json.dumps(files,sort_keys=True)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        current = db.execute("select hash from refs where repo=? and branch=?", (repo,branch)).fetchone()
        if not current or current[0] != digest:
            self.tree(db,files,"")
            db.execute("insert or replace into refs values (?,?,?)",(repo,branch,digest))
        return digest

    @contextmanager
    def tx(self):
        db = sqlite3.connect(self.database, timeout=8)
        try:
            db.execute("begin immediate")
            yield db
            db.commit()
        finally:
            db.close()

    def tree(self, db, files, parent):
        raw = json.dumps(files, sort_keys=True)
        version = hashlib.sha256((parent + raw).encode()).hexdigest()
        db.execute("insert or ignore into trees values (?,?,?)", (version, raw, parent))
        return version

    def head(self, repo, branch):
        with self.tx() as db:
            if repo == self.settings.git_repo and branch == self.settings.target_branch:
                return self.sync(db)
            row = db.execute("select hash from refs where repo=? and branch=?", (repo, branch)).fetchone()
            if not row:
                raise Fault(404, "Repository branch does not exist")
            return row[0]

    def files(self, repo, version, root):
        with self.tx() as db:
            row = db.execute("select files from trees where hash=?", (version,)).fetchone()
            return [p for p in json.loads(row[0]) if not root or p.startswith(root + "/")]

    def read(self, repo, version, path):
        with self.tx() as db:
            row = db.execute("select files from trees where hash=?", (version,)).fetchone()
            if not row or path not in (files := json.loads(row[0])):
                raise Fault(404, "Referenced file does not exist")
            return files[path]

    def branch(self, repo, name, parent):
        with self.tx() as db:
            db.execute("insert or ignore into refs values (?,?,?)", (repo, name, parent))

    def commit(self, repo, name, parent, path, contents, message):
        with self.tx() as db:
            head = db.execute("select hash from refs where repo=? and branch=?", (repo,name)).fetchone()[0]
            if head != parent:
                raise Fault(409, "Feature branch changed. Reload before retrying.")
            files = json.loads(db.execute("select files from trees where hash=?", (parent,)).fetchone()[0])
            files[path] = contents
            db.execute("update refs set hash=? where repo=? and branch=?", (self.tree(db,files,parent),repo,name))

    def verify_feature(self,repo,branch,path,expected_version,updated):
        from .values import version
        head=self.head(repo,branch)
        with self.tx() as db:
            raw,parent=db.execute("select files,parent from trees where hash=?",(head,)).fetchone()
            old=json.loads(db.execute("select files from trees where hash=?",(parent,)).fetchone()[0])
            current=json.loads(raw)
            if version(old[path])!=expected_version or current.pop(path)!=updated:
                raise Fault(409,"Unexpected feature branch content")
            del old[path]
            if old!=current: raise Fault(409,"Unexpected feature branch files")
            return parent

    def detail(self,repo,target,num):
        with self.tx() as db:
            row=db.execute("select id, branch, metadata from prs where id=?",(num,)).fetchone()
            if row:
                i,b,raw=row
                return dict(json.loads(raw),id=i,branch=b,state="OPEN",url=f"/?pr={i}")
        return None

    def pull(self, repo, target, branch, title, metadata):
        with self.tx() as db:
            db.execute("insert or ignore into prs(branch,metadata) values (?,?)", (branch,json.dumps(metadata)))
        return self.records(repo, target, branch)[0]

    def records(self, repo, target, branch=None):
        with self.tx() as db:
            rows = db.execute("select id, branch, metadata from prs where (? is null or branch=?) order by id desc limit 100",(branch,branch))
            return [dict(json.loads(raw), id=i, branch=b, state="OPEN", url=f"/?pr={i}") for i,b,raw in rows]
