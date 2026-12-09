# SPDX-License-Identifier: Apache-2.0
"""Run the post-hoc public-port supplement on the surviving variants."""

from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from pathlib import Path
import argparse
import json
import campaign


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    folder = args.out.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    path = campaign.HERE / "supplement_tb.sv"
    campaign.SUITES = [
        ("supplement", "supplement_tb", path, "PASS directed public traces")
    ]

    def execute(v):
        with TemporaryDirectory(dir=folder) as d:
            outcome, why = campaign.exercise(Path(d), v, "", [])
        name = v[0]["id"] if v else "baseline"
        print(name, why or "no mismatch", flush=True)
        return name, why

    if execute(None)[1]:
        raise RuntimeError("baseline failed")
    first = json.loads(args.campaign.read_text())
    selected = []
    for v, record in zip(campaign.sites(), first["mutations"], strict=True):
        if v[0]["sha256"] != record["sha256"]:
            raise RuntimeError("source mismatch")
        if not record["detected_by"]:
            selected.append(v)
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = dict(pool.map(execute, selected))
    sources = {
        str(p.relative_to(campaign.ROOT)): campaign.digest(p)
        for p in [path, Path(__file__).resolve()]
    }
    result = dict(
        campaign_sha256=campaign.digest(args.campaign),
        sources=sources,
        detected=sum(bool(x) for x in rows.values()),
        cases=rows,
    )
    (folder / "supplement.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
