"""Read fixed Git objects, verify kit and receipt hashes, and reassemble from scratch."""
import ast
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

LOCK = "f1373b4db36209f715ed2d9dea4c968f5319dc43"
RTL_BASE = "6aab3762c7d17232af6811847586acd8e22bee58"
REG = "8226036b5b04c45dee9223e47f07a566e8d9f24c"
EXP = "experiments/build7/receive_eight"
SEALS = {
    "microwire":"ab77df7bc5814efc4628b554593a53ffe6c28b2f",
    **dict.fromkeys(("am230x", "ir_rc6", "dcf77"), "7bddca48de1665d79f5253be5f449dd731087ddd"),
    **dict.fromkeys(("dali", "t55xx"), "09029ac79409aca2f41b7baabc87ca7ba1960c63"),
    **dict.fromkeys(("onewire_link", "swd"), "71c2ccb506861e10a2b1f71a104d1bb4a3c9664e"),
}
DIR = Path(__file__).resolve().parent
REPO = Path(sys.argv[1]).resolve()
ACTIVITY = json.loads((DIR/"server-times.json").read_text())
PUSH = {r["after"]:r["timestamp"] for r in ACTIVITY["trial"]}
LOCK_TIME = next(e["timestamp"] for e in ACTIVITY["lock"] if e["after"] == LOCK
                 and e["activity_type"] == "branch_creation")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def blob(ref, path):
    return subprocess.check_output(["git", "-C", str(REPO), "cat-file", "blob", ref+":"+path])


def time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def deps(role):
    if role in ("am230x","dcf77","ir_rc6"):
        return ["catalog_peer", "report_case", "report_session", "report_wire"]
    if role in ("swd","onewire_link"):
        return ["native_peer","native_trace_support"]
    if role in ("dali","t55xx"):
        return ["native_peer"]
    return []


def audit(role, seal):
    root = EXP+"/handins/"+role+"/"
    receipt = json.loads(blob(LOCK,root+"receipt.json"))
    assert set(receipt["files"]) == {"handin.md","firmware.py","image.hex"}
    for name, fingerprint in receipt["files"].items():
        assert sha(blob(LOCK,root+name)) == fingerprint
    kit = {
        "tools/__init__.py":sha(b""),
        "isa.md":sha(blob(RTL_BASE, "docs/isa.md")),
        "model.py":sha(blob(RTL_BASE, "test/build7_reference/model.py")),
        "public_run.py":sha(blob(seal, EXP+"/fixture/public_run.py")),
        "rtl.vvp":json.loads(blob(seal, EXP+"/fixture/build.json"))["binaries_sha256"]["rtl"]
    }
    for file in ("protocol_program.py","hardware_profile.py"):
        kit["tools/"+file] = sha(blob(RTL_BASE,"tools/"+file))
    for file in ("report.py","AUTHOR.md","practice.py"):
        kit[file] = sha(blob(seal,EXP+"/"+file))
    for file in ("public.host","example.json","PROFILE.md"):
        kit[file] = sha(blob(seal,EXP+"/public/"+role+"/"+file))
    assert kit == receipt["kit_sha256"]
    comparator_files = [EXP+"/grade.py", EXP+"/profiles/"+role+".md",
                        EXP+"/fixture/pins_tb.sv"]
    comparator_files.extend(EXP+"/profiles/"+name+".py" for name in [role,*deps(role)])
    assert all(blob(seal, path)==blob(LOCK,path) for path in comparator_files)
    assert time(PUSH[seal]) < time(receipt["dispatched_utc"]) < time(receipt["completed_utc"]) < time(LOCK_TIME)
    assert 0 < receipt["seconds"] < 5400 and receipt["author_exit_code"] == 0
    with tempfile.TemporaryDirectory(prefix="review-source-") as tmp:
        tmp = Path(tmp)
        (tmp/"tools").mkdir()
        for file in ("protocol_program.py", "hardware_profile.py"):
            (tmp/"tools"/file).write_bytes(blob(RTL_BASE,"tools/"+file))
        (tmp/"tools/__init__.py").write_bytes(b"")
        (tmp/"report.py").write_bytes(blob(seal,EXP+"/report.py"))
        code = blob(LOCK,root+"firmware.py")
        (tmp/"firmware.py").write_bytes(code)
        # All eight files contain assembler constructors, with no file/network APIs.
        parsed = ast.parse(code)
        imports = [node.module for node in ast.walk(parsed) if isinstance(node, ast.ImportFrom)]
        assert set(imports) <= {"tools","report"}
        assert not any(isinstance(node, ast.Import) for node in ast.walk(parsed))
        command = """
import sys
sys.path.insert(0, ".")
import firmware
from tools import protocol_program
words = firmware.assemble()
protocol_program.validate_words(words, profile="flex-quad-wide-v1", instruction_set="word16-v1")
assert 1 <= len(words) <= 512
sys.stdout.buffer.write(b"".join(b"%04x\\n" % w for w in words))
"""
        result = subprocess.check_output([sys.executable,"-I","-B","-c",command],
                                         cwd=tmp,env={"PATH":os.defpath},timeout=30)
    assert result == blob(LOCK,root+"image.hex")
    assert receipt["words"] == len(result.splitlines())
    return dict(words=receipt["words"], image_sha256=sha(result), firmware_sha256=sha(code),
                identical_hex=True, kit_files_matched=len(kit), source_imports=imports,
                peer_and_scorer_same_at_lock=comparator_files, seal_commit=seal,
                seal_server_time_utc=PUSH[seal], dispatched_utc=receipt["dispatched_utc"],
                finished_utc=receipt["completed_utc"], seconds=receipt["seconds"])


audit_result = {name:audit(name,c) for name,c in SEALS.items()}
print(json.dumps(dict(registration_commit=REG, firmware_lock=LOCK,
                      firmware_lock_server_time_utc=LOCK_TIME,
                      assembler_commit=RTL_BASE, python=sys.version.split()[0],
                      roles=audit_result),indent=2))
