"""Round-trip validation plus source-span edits: bytes outside the touched entries survive."""
from dataclasses import dataclass
from io import StringIO
import hashlib
import json
import re
from pydantic import ValidationError
import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode
from .contracts import Difference, Fault, Hidden, Plain, Secret, Variable, sensitive
from .safeyaml import invalid, nodes, pairs

@dataclass
class Row:
    variable: Variable
    start: int
    end: int
    fields: dict

def version(raw):
    return hashlib.sha256(raw.encode()).hexdigest()

def text_scalar(node, mapping=False):
    if not isinstance(node,ScalarNode) or node.start_mark.line!=node.end_mark.line:
        invalid("Expected a single-line scalar inside the environment section")
    value=node.value
    if node.style in ("'",'"'): return value
    if not node.style and value:
        if value in ("true","false") and mapping: return value=="true"
        if re.fullmatch(r"-?(0|[1-9][0-9]*)",value) and mapping and len(value)<18: return int(value)
        if isinstance(yaml.safe_load(value),str) and not re.fullmatch(r"[-+]?\d+(?:[eE][-+]?\d+|\.\d*)",value):
            return value
    invalid("Unsupported or ambiguous scalar type in environment section. Quote text or use decimal integers/booleans in env_variables.")

def encode(value, rt=None, original=None):
    if isinstance(value,str) and rt is not None and not any(ord(c)<32 or c in "\x85\u2028\u2029" for c in value):
        from ruamel.yaml.scalarstring import DoubleQuotedScalarString,SingleQuotedScalarString
        out=StringIO()
        style=SingleQuotedScalarString if original and original.style=="'" else DoubleQuotedScalarString
        rt.dump(style(value),out)
        return out.getvalue().rstrip("\n")
    literal=json.dumps(value, ensure_ascii=False)
    return "".join(f"\\u{ord(char):04x}" if 127<=ord(char)<=159 or char in "\u2028\u2029" else char for char in literal)

class Values:
    def __init__(self, raw, mock=False):
        if not raw.strip():
            newline = "\r\n" if "\r\n" in raw else "\n"
            raw = "env: []" + newline
        self.raw=raw
        if "\r" in raw.replace("\r\n","") or ("\r\n" in raw and "\n" in raw.replace("\r\n","")):
            invalid("Mixed or unsupported line endings")
        self.newline="\r\n" if "\r\n" in raw else "\n"
        self.mock=mock
        doc=nodes(raw)[0]
        top=pairs(doc)
        keys = set(top) & {"env", "env_variables", "env_variable"}
        if doc.flow_style or len(keys) != 1:
            invalid("Expected one env list or one supported legacy environment mapping")
        self.schema = keys.pop()
        self.key_node = next(key for key, value in doc.value if key.value == self.schema)
        group=top[self.schema]
        self.mapping=self.schema != "env"
        if not isinstance(group, MappingNode if self.mapping else SequenceNode):
            invalid(f"Unsupported {self.schema} structure")
        if group.flow_style and group.value:
            invalid("Inline environment collections are unsupported. Use block style.")
        self.rt=None
        try:
            from ruamel.yaml import YAML
        except ImportError:
            if not mock: raise RuntimeError("ruamel.yaml is required in live mode") from None
        else:
            self.rt=YAML(typ="rt")
            self.rt.preserve_quotes=True
            self.rt.width=100000
            try:
                self.rt_doc=self.rt.load(raw)
            except Exception:
                invalid("Round-trip parser rejected this YAML")
        self.group=group
        self.rows={}
        self.indent=2
        self.lines=raw.splitlines(keepends=True)
        self.offsets=[0]
        for line in self.lines: self.offsets.append(self.offsets[-1]+len(line))
        try:
            if self.mapping:
                for name,val in group.value:
                    self.add(name.value,Plain(kind="plain",value=text_scalar(val,True)), name, val, {"value":val})
            else:
                for item in group.value:
                    fields=pairs(item)
                    if item.flow_style or "name" not in fields: invalid("Expected a block env entry with name")
                    name=text_scalar(fields["name"])
                    if set(fields)=={"name","value"}:
                        val=fields["value"]
                        data=Plain(kind="plain",value=text_scalar(val))
                        spans={"value":val}
                    elif set(fields)=={"name","valueFrom"}:
                        ref=pairs(fields["valueFrom"])
                        if set(ref)!={"secretKeyRef"}: invalid("Only secretKeyRef is supported")
                        secret=pairs(ref["secretKeyRef"])
                        if set(secret)!={"name","key"}: invalid("Expected only secretKeyRef.name and key")
                        data=Secret(kind="secret",secret=text_scalar(secret["name"]),key=text_scalar(secret["key"]))
                        if fields["valueFrom"].flow_style or ref["secretKeyRef"].flow_style:
                            invalid("Inline secret references are unsupported")
                        spans={"secret":secret["name"],"key":secret["key"]}
                    else: invalid("Expected exactly name and value or valueFrom")
                    end=max([fields["name"],*spans.values()], key=lambda n:n.end_mark.index)
                    self.add(name,data,item,end,spans)
        except (ValidationError,ValueError,TypeError,yaml.YAMLError,OverflowError):
            invalid("Invalid environment variable name, reference or scalar")
        if self.rt is not None:
            # Reject disagreements between the span parser and the round-trip parser.
            values=self.rt_doc[self.schema]
            for i,(name,row) in enumerate(self.rows.items()):
                if isinstance(row.variable.data,Plain):
                    original=values[name] if self.mapping else values[i]["value"]
                    expected=row.variable.data.value
                    if original != expected or (isinstance(original,bool)!=isinstance(expected,bool)):
                        invalid("Ambiguous YAML scalar interpretation")

    def add(self, name, data, start_node, end_node, fields):
        var=Variable(name=name,data=data)
        if name in self.rows: invalid("Duplicate environment variable name")
        start=start_node.start_mark.line
        end=end_node.end_mark.line
        line=self.lines[start]
        indent=len(line)-len(line.lstrip(" "))
        if self.rows and indent!=self.indent: invalid("Inconsistent environment indentation")
        if not self.mapping and not line.lstrip().startswith("- "): invalid("Unsupported list indentation")
        self.indent=indent
        self.rows[name]=Row(var,start,end,fields)

    def as_env(self):
        """Explicitly convert a recognized scalar map, replacing only its key and entry tokens."""
        if not self.mapping:
            invalid("This file already uses env")
        spans = [(self.key_node.start_mark.index, self.key_node.end_mark.index, "env")]
        if not self.rows:
            start, end = self.group.start_mark.index, self.group.end_mark.index
            if "#" in self.raw[start:end]:
                invalid("Cannot preserve comments inside an empty inline mapping")
            spans.append((start, end, "[]"))
        for key, value in self.group.value:
            if (key.start_mark.line != value.end_mark.line or
                    self.lines[key.start_mark.line][:key.start_mark.column].strip() or
                    not re.fullmatch(r" *: *", self.raw[key.end_mark.index:value.start_mark.index])):
                invalid("Converting to env requires single-line scalar mapping entries")
            item = self.rows[key.value].variable.data.value
            literal = str(item).lower() if type(item) is bool else str(item)
            name = self.raw[key.start_mark.index:key.end_mark.index]
            if not isinstance(yaml.safe_load(name), str):
                name = encode(key.value, self.rt)
            indent = " " * (key.start_mark.column + 2)
            entry = f"- name: {name}{self.newline}{indent}value: {encode(literal,self.rt,value)}"
            spans.append((key.start_mark.index, value.end_mark.index, entry))
        updated = self.raw
        for start, end, replacement in sorted(spans, reverse=True):
            updated = updated[:start] + replacement + updated[end:]
        result = Values(updated, self.mock)
        expected = {name: str(row.variable.data.value).lower() if type(row.variable.data.value) is bool
                    else str(row.variable.data.value) for name,row in self.rows.items()}
        actual = {name: row.variable.data.value for name,row in result.rows.items()}
        if result.schema != "env" or list(actual) != list(expected) or actual != expected:
            invalid("Could not verify conversion to env")
        return result

    def visible(self,name):
        data=self.rows[name].variable.data
        return Hidden() if isinstance(data,Plain) and sensitive(name,data.value) else data

    def block(self,name,data):
        pad=" "*self.indent
        name=name if isinstance(yaml.safe_load(name),str) else encode(name,self.rt)
        if self.mapping: lines=[f"{pad}{name}: {encode(data.value,self.rt)}"]
        else:
            lines=[f"{pad}- name: {name}"]
            if isinstance(data,Plain):
                lines.append(f"{pad}  value: {encode(data.value,self.rt)}")
            else:
                lines += [f"{pad}  valueFrom:",f"{pad}    secretKeyRef:",
                          f"{pad}      name: {encode(data.secret,self.rt)}",f"{pad}      key: {encode(data.key,self.rt)}"]
        return self.newline.join(lines)

    def apply(self, edits):
        changes=[]
        spans=[]
        additions=[]
        expected={n:r.variable.data for n,r in self.rows.items()}
        for e in edits:
            row=self.rows.get(e.name)
            if (e.action=="add") == bool(row):
                raise Fault(422,f"{e.name}: operation does not match the current variables")
            data=e.data
            if self.mapping and isinstance(data,Secret):
                invalid("env_variables supports scalars only. Secret references require chart support for the env list.")
            if not self.mapping and isinstance(data,Plain) and not isinstance(data.value,str):
                invalid("Plain env list values must be strings")
            if row and isinstance(data,Plain) and isinstance(row.variable.data,Plain):
                old=row.variable.data.value
                if type(old) is not type(data.value): invalid("An update must preserve the existing scalar type")
                if old==data.value: invalid("The proposed update makes no change")
            if data and row and data==row.variable.data: invalid("The proposed update makes no change")
            changes.append(Difference(name=e.name,action=e.action,before=self.visible(e.name) if row else None,after=data))
            if data is None: del expected[e.name]
            else: expected[e.name]=data
            if not row:
                additions.append(self.block(e.name,data))
            elif data is not None and type(data) is type(row.variable.data):
                for attr,node in row.fields.items():
                    val=getattr(data,attr)
                    if val!=getattr(row.variable.data,attr):
                        spans.append((node.start_mark.index,node.end_mark.index,encode(val,self.rt,node)))
            else:
                # Preserve standalone comments even when deleting or changing a row's representation.
                keep="".join(l for l in self.lines[row.start:row.end+1] if not l.strip() or l.lstrip().startswith("#"))
                replacement=""
                if data:
                    block=self.block(e.name,data)
                    if not self.mapping and re.match(r"^ *- +name *:",self.lines[row.start]):
                        _,separator,body=block.partition(self.newline)
                        block=self.lines[row.start].rstrip("\r\n")+separator+body
                    replacement=block+self.newline
                replacement+=keep
                spans.append((self.offsets[row.start],self.offsets[row.end+1],replacement))
        if not self.rows:
            # Change the empty collection token only; keep the section key and inline comment intact.
            a,b=self.group.start_mark.index,self.group.end_mark.index
            start_line=self.group.start_mark.line
            end=self.offsets[start_line+1]
            inline_key=self.lines[start_line][:self.group.start_mark.column].strip().endswith(":")
            if inline_key:
                suffix=self.raw[b:end].rstrip("\r\n")
                # Remove separator spaces that belonged to the inline collection.
                while a > 0 and self.raw[a-1] == " ":
                    a -= 1
                replacement=suffix+self.newline+self.newline.join(additions)+self.newline
                spans.append((a,end,replacement))
            else:
                spans.append((self.offsets[start_line],end,self.newline.join(additions)+self.newline))
        elif additions or not expected:
            last=max(r.end for r in self.rows.values())
            pos=self.offsets[last+1]
            extra=self.newline.join(additions) if additions else (" "*self.indent+("{}" if self.mapping else "[]"))
            spans.append((pos,pos,("" if self.raw[:pos].endswith("\n") else self.newline)+extra+self.newline))
        updated=self.raw
        for a,b,value in sorted(spans,key=lambda x:(x[0],x[1]),reverse=True):
            updated=updated[:a]+value+updated[b:]
        # Only token/row edits above mutate bytes. Verify typed results and order after reparsing.
        verified=Values(updated,self.mock)
        if (list(verified.rows)!=list(expected) or
            any(verified.rows[n].variable.data!=data for n,data in expected.items())):
            invalid("Result verification failed; no change was written")
        if self.rt is not None:
            # Independently edit a round-trip document and compare it to the spliced
            # document. This catches changes to unrelated Helm fields or scalar types.
            document=self.rt.load(self.raw)
            group=document[self.schema]
            for e in edits:
                if self.mapping:
                    if e.action=="remove": del group[e.name]
                    else: group[e.name]=e.data.value
                else:
                    index=next((i for i,x in enumerate(group) if x["name"]==e.name),None)
                    if e.action=="remove":
                        del group[index]
                    else:
                        entry={"name":e.name}
                        if isinstance(e.data,Plain): entry["value"]=e.data.value
                        else: entry["valueFrom"]={"secretKeyRef":{"name":e.data.secret,"key":e.data.key}}
                        if index is None: group.append(entry)
                        else: group[index]=entry
            if document!=verified.rt_doc:
                invalid("Round-trip comparison detected an unintended YAML change")
        return changes,updated
