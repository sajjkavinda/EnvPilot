from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
import re
from uuid import UUID

class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

Name = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")]
Scalar = str | int | bool
SENSITIVE = re.compile(r"passw(?:or)?d|passwd|secret|token|private_?key|access_?key|api_?key|credential|dsn|connection_?string|client_?key", re.I)
CREDENTIAL = re.compile(
    r"-----BEGIN [^-\n]*PRIVATE KEY|://[^/\s]+:[^/\s]+@"
    r"|(?:AKIA|ASIA)[A-Z0-9]{16}|eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+"
    r"|\b(?:Bearer|Basic)\s+\S+|gh[pousr]_[A-Za-z0-9]+|github_pat_[\w]+"
    r"|xox[baprs]-|sk-[A-Za-z0-9_-]{16,}|ATATT3x[A-Za-z0-9_-]+"
    r"|(?:password|passwd|secret|api[_-]?key|token|access[_-]?key)\s*[\"']?\s*[:=]\s*\S+",
    re.I,
)
OPAQUE_TOKEN = re.compile(r"^(?=[A-Za-z0-9]*[A-Z])(?=[A-Za-z0-9]*[a-z])(?=[A-Za-z0-9]*[0-9])[A-Za-z0-9]{32,}={0,2}$")

def sensitive(name, value):
    return bool(SENSITIVE.search(name) or isinstance(value, str)
                and (CREDENTIAL.search(value) or OPAQUE_TOKEN.fullmatch(value.strip())))

class Fault(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message

class Plain(Model):
    kind: Literal["plain"]
    value: Scalar

    @model_validator(mode="after")
    def size(self):
        if isinstance(self.value, str) and (len(self.value) > 4096 or "\x00" in self.value):
            raise ValueError("Invalid scalar")
        if type(self.value) is int and abs(self.value) > 9007199254740991:
            raise ValueError("Integer outside exact browser range")
        return self

class Secret(Model):
    kind: Literal["secret"]
    secret: Annotated[str, StringConstraints(min_length=1, max_length=253, pattern=r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")]
    key: Annotated[str, StringConstraints(min_length=1, max_length=253, pattern=r"^[-.a-zA-Z0-9_]+$")]

class Hidden(Model):
    kind: Literal["protected"] = "protected"

class Variable(Model):
    name: Name
    data: Plain | Secret | Hidden

class Edit(Model):
    name: Name
    action: Literal["add", "update", "remove"]
    data: Plain | Secret | None = None

    @model_validator(mode="after")
    def check(self):
        if (self.action == "remove") != (self.data is None):
            raise ValueError("Supply data only for additions and updates")
        if isinstance(self.data, Plain) and sensitive(self.name, self.data.value):
            raise ValueError("This variable requires a secret reference")
        return self

class Proposal(Model):
    application: str = Field(max_length=160)
    environment: str = Field(max_length=80)
    configuration: str = Field(pattern=r"^[a-f0-9]{24}$")
    version: str = Field(pattern=r"^[a-f0-9]{64}$")
    convert_to_env: bool = False
    edits: list[Edit] = Field(max_length=256)
    request_id: str = Field(pattern=r"^[0-9a-f-]{36}$")

    @model_validator(mode="after")
    def unique(self):
        if not self.edits and not self.convert_to_env:
            raise ValueError("A change is required")
        if UUID(self.request_id).version != 4:
            raise ValueError("Expected a UUID v4")
        if len({e.name for e in self.edits}) != len(self.edits):
            raise ValueError("Duplicate variable name")
        return self

class Target(Model):
    id: str
    environment: str
    file: str
    path: str

class Application(Model):
    id: str
    repository: str
    targets: list[Target]

class Identity(Model):
    subject: str
    name: str
    groups: list[str]

class Me(Model):
    name: str
    roles: list[str]

class Snapshot(Model):
    target: Target
    version: str
    schema_type: Literal["env", "env_variables", "env_variable"]
    variables: list[Variable]

class Difference(Model):
    name: Name
    action: Literal["add", "update", "remove"]
    before: Plain | Secret | Hidden | None
    after: Plain | Secret | None

class Preview(Model):
    converted_from: Literal["env_variables", "env_variable"] | None = None
    application: str
    environment: str
    path: str
    changes: list[Difference]

class Record(Model):
    converted_from: Literal["env_variables", "env_variable"] | None = None
    id: int
    url: str
    state: str
    branch: str
    application: str
    environment: str
    path: str
    requester: str
    requester_id: str = ""
    timestamp: str
    added: list[str]
    updated: list[str]
    removed: list[str]
