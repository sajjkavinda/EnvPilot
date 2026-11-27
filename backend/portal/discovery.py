"""Index approved service/environment/filename paths from one immutable repository revision."""
import hashlib

from .contracts import Application, Target
from .settings import safe_path


def target_parts(policy, path):
    if not safe_path(path):
        return None
    parts = path.split("/")
    if len(parts) != 3:
        return None
    service, directory, filename = parts
    if filename not in policy.filenames:
        return None
    for environment, allowed_directory in policy.environments.items():
        if directory == allowed_directory:
            return service, environment, filename
    return None


def catalog(settings, repository, revision):
    result = {}
    for path in sorted(repository.files(settings.git_repo, revision, "")):
        parts = target_parts(settings.policy, path)
        if parts is None:
            continue
        service, environment, filename = parts
        if service not in result:
            result[service] = Application(id=service, repository=settings.git_repo, targets=[])
        target_id = hashlib.sha256((settings.git_repo + "\0" + path).encode()).hexdigest()[:24]
        result[service].targets.append(Target(id=target_id, environment=environment, file=filename, path=path))
    rank = {name: index for index, name in enumerate(settings.policy.environments)}
    for app in result.values():
        app.targets.sort(key=lambda t: (rank[t.environment], settings.policy.filenames.index(t.file)))
    return result
