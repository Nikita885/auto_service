"""Build extension XML using an empty extension exported by the target platform."""

import argparse
import copy
import re
import shutil
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from build import generate

MD = "http://v8.1c.ru/8.3/MDClasses"
V8 = "http://v8.1c.ru/8.1/data/core"
XR = "http://v8.1c.ru/8.3/xcf/readable"
NS = {"m": MD, "v8": V8, "xr": XR}
SEED = uuid.UUID("86911b80-0473-42e3-b076-ffd0178ac6f2")


def uid(name):
    return str(uuid.uuid5(SEED, name))


def child(parent, tag, text=None):
    item = ET.SubElement(parent, f"{{{MD}}}{tag}")
    item.text = text
    return item


def setprop(parent, tag, value):
    item = parent.find(f"m:{tag}", NS)
    if item is None:
        item = child(parent, tag)
    item.text = value
    return item


def build(template, base, output):
    if output.exists():
        raise ValueError("Output must be a new directory")
    shutil.copytree(template, output, ignore=shutil.ignore_patterns("ConfigDumpInfo.xml"))
    source = (template / "Configuration.xml").read_text(encoding="utf-8-sig")
    header = source[:source.index(">", source.index("<MetaDataObject")) + 1]
    for prefix, uri in re.findall(r'xmlns(?::([^=]+))?="([^"]+)"', header):
        ET.register_namespace(prefix, uri)

    def write(path, obj):
        path.parent.mkdir(parents=True, exist_ok=True)
        ET.indent(obj, space="\t")
        path.write_text(header + "\n" + ET.tostring(obj, encoding="unicode")
                        + "\n</MetaDataObject>\n", encoding="utf-8-sig")

    def model(file, name):
        obj = ET.parse(base / file).getroot()[0]
        old = obj.find("m:Properties/m:Name", NS).text
        data = ET.tostring(obj, encoding="unicode").replace(old, name)
        for value in set(re.findall(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", data)):
            data = data.replace(value, uid(name + value))
        obj = ET.fromstring(data)
        props = obj.find("m:Properties", NS)
        for tag in ("Synonym", "Comment"):
            element = props.find(f"m:{tag}", NS)
            if element is not None:
                element.clear()
        return obj, props

    config = ET.fromstring(source)[0]
    children = config.find("m:ChildObjects", NS)
    for name in ("МСОбменКлюч", "МСОбменНастройки"):
        obj, props = model("Constants/АдресСервисаЦентраИдей.xml", name)
        setprop(props, "UseStandardCommands", "false")
        write(output / "Constants" / f"{name}.xml", obj)
        child(children, "Constant", name)

    name = "МСОбменВерсии"
    obj, props = model("InformationRegisters/асАвтомобили.xml", name)
    for tag in ("StandardAttributes", "ExtendedListPresentation", "Explanation"):
        props.find(f"m:{tag}", NS).clear()
    for tag, value in {"UseStandardCommands": "false", "DefaultListForm": "",
                       "InformationRegisterPeriodicity": "Nonperiodical",
                       "MainFilterOnPeriod": "false"}.items():
        setprop(props, tag, value)
    oldchildren = obj.find("m:ChildObjects", NS)
    resource = copy.deepcopy(oldchildren.find("m:Resource", NS))
    dimension = copy.deepcopy(oldchildren.find("m:Dimension", NS))
    oldchildren.clear()
    for tag, field, length in (("Resource", "ВерсияСайта", 64),
                               ("Resource", "ВерсияЗаявки", 64),
                               ("Resource", "НомерЗаявки", 32),
                               ("Dimension", "ИдЗаписи", 36)):
        item = copy.deepcopy(resource if tag == "Resource" else dimension)
        item.set("uuid", uid(name + field))
        p = item.find("m:Properties", NS)
        setprop(p, "Name", field)
        for key in ("Synonym", "Comment", "ToolTip"):
            p.find(f"m:{key}", NS).clear()
        t = p.find("m:Type", NS)
        t.clear()
        ET.SubElement(t, f"{{{V8}}}Type").text = "xs:string"
        q = ET.SubElement(t, f"{{{V8}}}StringQualifiers")
        ET.SubElement(q, f"{{{V8}}}Length").text = str(length)
        ET.SubElement(q, f"{{{V8}}}AllowedLength").text = "Variable"
        setprop(p, "DataHistory", "DontUse")
        setprop(p, "FullTextSearch", "DontUse")
        setprop(p, "Indexing", "DontIndex")
        if tag == "Dimension":
            setprop(p, "Master", "false")
            setprop(p, "DenyIncompleteValues", "true")
        oldchildren.append(item)
    write(output / "InformationRegisters" / f"{name}.xml", obj)
    child(children, "InformationRegister", name)

    name = "МСПрямойОбмен"
    obj, props = model("HTTPServices/ServiceEntry.xml", name)
    setprop(props, "RootURL", "moi-service")
    templates = obj.find("m:ChildObjects", NS)
    sample = copy.deepcopy(templates[0])
    templates.clear()
    routes = (("Ping", "GET"), ("States", "POST"), ("Bookings", "POST"), ("Catalogs", "POST"))
    for route, method in routes:
        item = copy.deepcopy(sample)
        item.set("uuid", uid(name + route))
        p = item.find("m:Properties", NS)
        setprop(p, "Name", route)
        p.find("m:Synonym", NS).clear()
        setprop(p, "Template", "/" + route.lower())
        m = item.find("m:ChildObjects/m:Method", NS)
        m.set("uuid", uid(name + route + method))
        p = m.find("m:Properties", NS)
        setprop(p, "Name", method)
        p.find("m:Synonym", NS).clear()
        setprop(p, "HTTPMethod", method)
        setprop(p, "Handler", route + method)
        templates.append(item)
    write(output / "HTTPServices" / f"{name}.xml", obj)
    child(children, "HTTPService", name)
    generate(output / "HTTPServices" / name / "Ext")
    write(output / "Configuration.xml", config)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True, type=Path)
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    print(build(args.template, args.base, args.out))
