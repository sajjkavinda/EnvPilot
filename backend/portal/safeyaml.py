import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode
from .contracts import Fault

def invalid(msg):
    raise Fault(422,msg)

def nodes(raw, multi=False):
    if len(raw.encode())>512000: invalid("YAML exceeds 500 KiB")
    count = depth = 0
    try:
        for event in yaml.parse(raw, Loader=yaml.BaseLoader):
            count += 1
            if getattr(event,"anchor",None) or getattr(event,"tag",None):
                invalid("YAML aliases, anchors and explicit tags are unsupported")
            if isinstance(event,(yaml.MappingStartEvent,yaml.SequenceStartEvent)): depth += 1
            if isinstance(event,(yaml.MappingEndEvent,yaml.SequenceEndEvent)): depth -= 1
            if depth>38 or count>50000: invalid("YAML complexity limit exceeded")
        docs = list(yaml.compose_all(raw, Loader=yaml.BaseLoader))
        if not multi and len(docs)!=1: invalid("Expected one values document")
        for doc in docs: inspect(doc)
        return docs
    except (yaml.YAMLError,RecursionError):
        invalid("Malformed or oversized YAML document")

def pairs(node):
    if not isinstance(node,MappingNode): invalid("Expected a YAML mapping")
    return {k.value:v for k,v in node.value}

def inspect(node):
    if isinstance(node, MappingNode):
        seen = set()
        for k,v in node.value:
            if not isinstance(k,ScalarNode) or k.value in seen or k.value=="<<": invalid("Duplicate, complex or merged YAML key")
            seen.add(k.value)
            inspect(v)
    elif isinstance(node, SequenceNode):
        for x in node.value: inspect(x)

def plain(node):
    if isinstance(node, MappingNode): return {k.value:plain(v) for k,v in node.value}
    if isinstance(node, SequenceNode): return [plain(x) for x in node.value]
    return node.value
