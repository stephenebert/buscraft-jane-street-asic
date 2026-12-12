"""Regenerate an input schedule or independently grade an archived model pair."""
import argparse
from copy import deepcopy
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .run import HERE, dump, grade, make, roles, profile
from .grade import read_trace
from .trial import task_rows
from ..census.external import inventory
from ..census.external.runner import inventory as recorded_inventory


@cache
def decoder_images():
    """Check the decoder installation once and return both provenance IDs."""
    # These four packages are pinned in the independent decoder Dockerfile.
    packages = {"sigrok-cli": "0.7.2-1+b1", "libsigrokdecode4": "0.5.3-4",
                "libsigrok4": "0.5.2-4", "python3": "3.11.2-1+b1"}
    versions = inventory.offline("dpkg-query", "-W", "-f=${Package}=${Version}\\n",
                                 *packages, payload=b"").decode()
    if dict(line.split("=", 1) for line in versions.splitlines()) != packages:
        raise ValueError(f"sigrok installation differs from pinned packages: {versions}")
    if inventory.collect() != recorded_inventory():
        raise ValueError("installed decoder inventory differs from the registered inventory")
    audit = json.loads((HERE / "controls/report-audit/results.json").read_text())
    original, installed = audit["external_decoder"], inventory.image()
    if original != installed:
        print(f"Decoder image: replay {installed}, registered {original}. "
              "Package versions and decoder inventory match.", flush=True)
    return original, installed


def verified_fields(result, image_id):
    """Separate image provenance from the scored fields without changing the receipt."""
    fields = deepcopy(result)
    for model in ("rtl", "gates"):
        for request in fields["models"][model]["observed"]["request_checks"]:
            if request.pop("decoder_image") != image_id:
                raise ValueError(f"{result['role']}/{model}: inconsistent decoder image")
    return fields


def compare_capture(receipt, directory, image, peer):
    rec=json.loads(receipt.read_text())
    for key,path in (("image_sha256",image),("peer_sha256",peer)):
        if rec[key]!=sha256(path.read_bytes()).hexdigest():
            raise ValueError(f"{path.name} does not match {key}")
    if rec.get("status")=="capture-complete":
        for key,path in (("pins_sha256",directory/"pins.csv"),):
            if rec[key]!=sha256(path.read_bytes()).hexdigest():
                raise ValueError(f"wrong trace hash in {receipt}")


def check_extended_dali(directory):
    """Check the extra captured trace without changing the primary verdict."""
    extra = HERE / "supplement/dali"
    if not (extra / "supplement.json").is_file():
        return
    rec = json.loads((extra / "supplement.json").read_text())
    if rec.get("primary_trial") is not False or rec.get("reset_alias") is not False:
        raise ValueError("unexpected extended replay configuration")
    if rec.get("status") != "capture-complete":
        print("DALI extended:", rec.get("status"), flush=True)
        return
    pins = (extra / "pins.csv").read_bytes()
    if sha256(pins).hexdigest() != rec["pins_sha256"] or pins != (directory / "rtl/pins.csv").read_bytes():
        raise ValueError("extended DALI pins differ from the stored receipt or RTL")
    meta = json.loads((directory / "expect.json").read_text())["metadata"]
    rows = read_trace(extra / "pins.csv")
    mod = profile("dali")
    mod.check(rows, meta)
    for trace, expectation in ((rows, mod.wrong(meta)), ([(t,h,d,h,0,0) for t,h,d,p,o,v in rows], meta)):
        try:
            mod.check(trace, expectation)
        except (ValueError, AssertionError):
            continue
        raise ValueError("extended DALI checker accepted corrupted data")
    print("DALI extended: passed; full trace matches RTL", flush=True)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("role",choices=roles()+["all"])
    ap.add_argument("--evidence",type=Path,default=HERE/"evidence")
    ap.add_argument("--simulate-to",type=Path,help="unused new directory; requires prepared fixture")
    args=ap.parse_args()
    seed=bytes.fromhex(json.loads((HERE/"input-draw.json").read_text())["seed"])
    tasks = task_rows()
    for role in (roles() if args.role=="all" else [args.role]):
        old=args.evidence/role
        image=HERE/"handins"/role/"image.hex"
        if not image.exists():
            print(role,"no executable hand-in")
            continue
        diagnostic = tasks[role]["kind"] == "report"
        if diagnostic:
            original, installed = decoder_images()
        with TemporaryDirectory() as tmp:
            tmp=Path(tmp)
            make(role,seed,tmp)
            for path in ("host.txt","expect.json"):
                if (old/path).read_bytes()!=(tmp/path).read_bytes():
                    raise ValueError(f"held-out {role}/{path} differs")
            if args.simulate_to:
                out=args.simulate_to/role
                out.mkdir(parents=True,exist_ok=False)
                make(role,seed,out)
                for model in ("rtl","gates"):
                    # The registered model can legitimately time out; preserve the receipt.
                    subprocess.run([sys.executable,str(HERE/"fixture/run.py"),
                        "--model",model,"--image",str(image),"--peer",str(out/"host.txt"),
                        "--out",str(out/model)],check=False)
                verdict=grade(role,out)
                dump(out/"result.json",verdict)
            else:
                for model in ("rtl","gates"):
                    compare_capture(old/model/"receipt.json",old/model,image,old/"host.txt")
                verdict=grade(role,old)
                recorded=json.loads((old/"result.json").read_text())
                actual_fields, expected_fields = verdict, recorded
                if diagnostic:
                    actual_fields = verified_fields(verdict, installed)
                    expected_fields = verified_fields(recorded, original)
                if json.dumps(actual_fields, sort_keys=True) != json.dumps(expected_fields, sort_keys=True):
                    raise ValueError(f"{role}: independent regrade differs")
            print(role,verdict["outcome"],flush=True)
            if not args.simulate_to and role=="dali":
                check_extended_dali(old)


if __name__=="__main__":
    main()
