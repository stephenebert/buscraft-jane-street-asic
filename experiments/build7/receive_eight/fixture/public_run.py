"""Run a practice pin capture on the public fixture. This script contains no scoring code."""
import argparse
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
VVP = "/opt/oss-cad-suite/bin/vvp"
IMAGE = "buscraft40-reviewer:cb97d51a1b95"
cli = argparse.ArgumentParser(description=__doc__)
cli.add_argument("image",type=Path)
cli.add_argument("peer",type=Path)
cli.add_argument("out",type=Path)
args = cli.parse_args()
out = args.out.resolve()
out.mkdir(parents=True,exist_ok=False)
shutil.copyfile(args.image, out / "image.hex")
shutil.copyfile(args.peer, out / "host.txt")
words = len(args.image.read_text().splitlines())
if not 1 <= words <= 512:
    raise ValueError("expected 1 to 512 words")
if Path(VVP).exists():
    cmd = [VVP, str(HERE / "rtl.vvp")]
else:
    cmd = ["docker","run","--rm","--pull=never","--network","none",
           "-v", f"{HERE}:/kit:ro","-v",f"{out}:/run:rw",
           "-w","/run","--entrypoint",VVP,IMAGE,"/kit/rtl.vvp"]
subprocess.run([*cmd, f"+SIZE={words}"],cwd=out,check=True)
