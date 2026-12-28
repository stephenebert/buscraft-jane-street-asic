"""Exercise the per-boot audit independently of the archive digest."""

from hashlib import sha256
from io import BytesIO
import json
import zipfile

import verify


def check(files):
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for path, data in files.items():
            z.writestr("full-rtl-comparison/" + path, data)
    with zipfile.ZipFile(buffer) as z:
        verify.check(zipfile.Path(z) / "full-rtl-comparison")


def reject(files, what):
    try:
        check(files)
    except (AssertionError, ValueError):
        print("PASS  Rejected", what)
    else:
        raise AssertionError("Accepted " + what)


prefix = "boot/full-rtl-comparison/"
with zipfile.ZipFile(verify.HERE / "recordings.zip") as z:
    files = {name[len(prefix) :]: z.read(name) for name in z.namelist() if name.startswith(prefix)}
check(files)
wrong = files["linux.log"].replace(b" 25000 2 2 0 ", b" 24000 2 2 0 ")
reject({**files, "linux.log": wrong}, "a changed temperature in the guest console")
rows = []
for row in files["chip/pins.csv"].splitlines(keepends=True):
    fields = row.split(b",")
    if fields[8] == b"1":
        fields[8] = b"0"
    rows.append(b",".join(fields))
files["chip/pins.csv"] = b"".join(rows)
result = json.loads(files["chip/result.json"])
result["sha256"]["pins.csv"] = sha256(files["chip/pins.csv"]).hexdigest()
files["chip/result.json"] = json.dumps(result).encode()
reject(files, "a missing repeat marker even with an updated pin digest")
