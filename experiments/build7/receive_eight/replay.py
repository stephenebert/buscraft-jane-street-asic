"""Regenerate an input schedule or independently grade an archived model pair."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .run import HERE, dump, grade, make, roles


def compare_capture(receipt, directory, image, peer):
    rec=json.loads(receipt.read_text())
    for key,path in (("image_sha256",image),("peer_sha256",peer)):
        if rec[key]!=sha256(path.read_bytes()).hexdigest():
            raise ValueError(f"{path.name} does not match {key}")
    if rec.get("status")=="capture-complete":
        for key,path in (("pins_sha256",directory/"pins.csv"),):
            if rec[key]!=sha256(path.read_bytes()).hexdigest():
                raise ValueError(f"wrong trace hash in {receipt}")


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("role",choices=roles()+["all"])
    ap.add_argument("--evidence",type=Path,default=HERE/"evidence")
    ap.add_argument("--simulate-to",type=Path,help="unused new directory; requires prepared fixture")
    args=ap.parse_args()
    seed=bytes.fromhex(json.loads((HERE/"input-draw.json").read_text())["seed"])
    for role in (roles() if args.role=="all" else [args.role]):
        old=args.evidence/role
        image=HERE/"handins"/role/"image.hex"
        if not image.exists():
            print(role,"no executable hand-in")
            continue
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
                if verdict!=recorded:
                    raise ValueError(f"{role}: independent regrade differs")
            print(role,verdict["outcome"],flush=True)


if __name__=="__main__":
    main()
