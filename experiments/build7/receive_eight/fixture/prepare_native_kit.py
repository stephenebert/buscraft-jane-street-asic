"""Extract and authenticate the native-only replay inputs in a fresh harness checkout."""
import argparse
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

from run import CELLS, HERE, MODEL_DIR, NET, NET_HASH, RAM, RTL, digest, require, write_json


def prepare(source, physical):
    manifest=json.loads((source/"experiments/build7/blind/freeze.json").read_text())
    require(manifest["netlist"]==NET_HASH, "netlist freeze")
    original=physical.read_bytes()
    require(digest(original)==manifest["physical_zip"], "physical archive")
    with ZipFile(BytesIO(original)) as outer:
        nested=outer.read("build7-qualification.zip")
    require(digest(nested)==manifest["qualification_zip"], "qualification archive")
    inputs={}
    for k in RTL:
        inputs[k]=digest((source/"src"/k).read_bytes())
    loader=source/"experiments/hx711_timing/loader_tasks.vh"
    inputs[loader.name]=digest(loader.read_bytes())
    member_bytes={}
    with ZipFile(BytesIO(nested)) as inner:
        for k in (*RAM,*CELLS,NET):
            raw=inner.read(("final/nl/" if k==NET else "models/")+k)
            member_bytes[k]=raw
            inputs[k]=digest(raw)
    for k,v in inputs.items():
        require(manifest["files"][k]==v,k)
    MODEL_DIR.mkdir(exist_ok=False)
    for k,raw in member_bytes.items():
        (MODEL_DIR/k).write_bytes(raw)
    write_json(MODEL_DIR/"build.json",{"purpose":"source inputs for native four-state replay",
        "hardware_files_sha256":inputs,"physical_archive":manifest["physical_zip"],
        "testbench_sha256":digest((HERE/"pins_tb.sv").read_bytes()),"netlist_sha256":NET_HASH})


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source",type=Path,required=True)
    cli.add_argument("--physical",type=Path,required=True)
    a=cli.parse_args()
    prepare(a.source,a.physical)
