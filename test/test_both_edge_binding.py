# SPDX-License-Identifier: Apache-2.0
"""Independent negative controls for source derivation and boot-command binding.

Use pinned retained sources from the portable packet (or the current local run
before packaging). Every mutation is made in a temporary copy. Command tests
construct small, self-consistent boot artifacts and stub only the downstream
wire-semantic observer: derivation, hashes, command checks and cpio parsing run
unchanged. These tests do not claim to execute a kernel or prove wire behavior.
"""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch as mock_patch

from experiments.both_edge_repair import audit as audit_module
from experiments.both_edge_repair.binding import verify_derivations

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "results/both_edge_repair_evidence.tar.gz"
LOCAL = ROOT / "build/application-followup-20261027-01/both-edge/run-02"
PREFIX = "both-edge-repair/"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def retained_sources():
    def wanted(name):
        path = Path(name)
        return name in ("plan.json", "source-derivations.json") or (
            path.parts and path.parts[0] in (
                "original-sources", "patched-kernel-sources", "driver-source", "build-tool-source", "guests")
            and path.suffix in (".c", ".h", ".py", ".sh"))
    if ARCHIVE.is_file():
        files = {}
        with tarfile.open(ARCHIVE, "r:gz") as packet:
            for member in packet:
                if member.name.startswith(PREFIX):
                    name = member.name[len(PREFIX):]
                    if wanted(name):
                        if not member.isfile() or Path(name).is_absolute() or ".." in Path(name).parts or name in files:
                            raise ValueError("invalid source fixture member: " + member.name)
                        files[name] = packet.extractfile(member).read()
        return files
    if LOCAL.is_dir():
        return {str(p.relative_to(LOCAL)): p.read_bytes() for p in LOCAL.rglob("*")
                if p.is_file() and wanted(str(p.relative_to(LOCAL)))}
    raise unittest.SkipTest("retained both-edge packet or local frozen run is required")


def write(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode())


def save(root, name, value):
    write(root, name, json.dumps(value, sort_keys=True) + "\n")


def newc(entries):
    data = bytearray()
    for name, content in list(entries.items()) + [("TRAILER!!!", b"")]:
        fields = [0, 0o100644, 0, 0, 1, 0, len(content), 0, 0, 0, 0, len(name) + 1, 0]
        data.extend(b"070701" + "".join(f"{v:08x}" for v in fields).encode())
        data.extend(name.encode() + b"\0")
        data.extend(b"\0" * (-len(data) % 4))
        data.extend(content)
        data.extend(b"\0" * (-len(data) % 4))
    return bytes(data)


def downstream_wire_observer(obs, variant, spec, console, isolated):
    return dict(variant=variant, case_id=spec["id"], discrepancies=[],
                handler_reads=[dict(pointer=18, data=[spec["expected_live_value"] ^ int(spec["active_low"])])],
                uart=dict(complete_frames=1))


class BothEdgeBindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source_files = retained_sources()
        if "plan.json" not in cls.source_files:
            raise ValueError("retained packet has no plan")
        cls.plan = json.loads(cls.source_files["plan.json"])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="both-edge-binding-control-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name, content in self.source_files.items():
            write(self.root, name, content)

    def baseline(self):
        result = verify_derivations(self.root, self.plan)
        self.assertEqual(result["status"], "passed")
        self.assertTrue(result["ordinary_gpio_get_unchanged"])
        return result

    def test_retained_derivations_pass_without_mocking_patch_or_guest_builders(self):
        self.baseline()

    def test_stale_preparation_tool_is_rejected(self):
        self.baseline()
        for name in ("driver_irq.c", "cdev_event_level.c", "patches.py", "prepare.py", "prepare.sh"):
            with self.subTest(tool=name):
                path = self.root / "build-tool-source" / name
                original = path.read_bytes()
                path.write_bytes(original + b"\n/* stale preparation copy */\n")
                with self.assertRaisesRegex(ValueError, "preparation tool differs"):
                    verify_derivations(self.root, self.plan)
                path.write_bytes(original)

    def test_baseline_driver_cannot_substitute_for_candidate(self):
        self.baseline()
        write(self.root, "driver-source/edge_snapshot/pinctrl-mcp23s08.c",
              (self.root / "driver-source/capture_fix/pinctrl-mcp23s08.c").read_bytes())
        with self.assertRaisesRegex(ValueError, "driver derivation differs: edge_snapshot/pinctrl-mcp23s08.c"):
            verify_derivations(self.root, self.plan)

    def test_unpatched_core_and_driver_headers_are_rejected(self):
        self.baseline()
        for target, original in (
            ("patched-kernel-sources/include/linux/gpio/driver.h", "original-sources/include/linux/gpio/driver.h"),
            ("driver-source/edge_snapshot/pinctrl-mcp23s08.h", "original-sources/driver/pinctrl-mcp23s08.h"),
        ):
            with self.subTest(header=target):
                saved = (self.root / target).read_bytes()
                write(self.root, target, (self.root / original).read_bytes())
                with self.assertRaisesRegex(ValueError, "(?:core|driver) derivation differs"):
                    verify_derivations(self.root, self.plan)
                write(self.root, target, saved)

    def test_unpatched_cdev_source_is_rejected(self):
        self.baseline()
        target = "patched-kernel-sources/drivers/gpio/gpiolib-cdev.c"
        write(self.root, target, (self.root / "original-sources/drivers/gpio/gpiolib-cdev.c").read_bytes())
        with self.assertRaisesRegex(ValueError, "core derivation differs"):
            verify_derivations(self.root, self.plan)

    def test_wrong_subscription_guest_is_rejected(self):
        self.baseline()
        write(self.root, "guests/v1-both-low0.c", (self.root / "guests/v1-rising-low0.c").read_bytes())
        with self.assertRaisesRegex(ValueError, "guest derivation differs: v1-both-low0"):
            verify_derivations(self.root, self.plan)

    def test_wrong_physical_output_wrapper_is_rejected(self):
        self.baseline()
        write(self.root, "guests/outputs.c", b"/* stale wrapper without V2 support */\n")
        with self.assertRaisesRegex(ValueError, "physical wrapper derivation differs"):
            verify_derivations(self.root, self.plan)

    def make_audit_fixture(self):
        derivations = self.baseline()
        plan = copy.deepcopy(self.plan)
        programs = dict(cases={c["id"]: dict(words=[1]) for c in plan["cases"]}, uart=dict(words=[2]))
        save(self.root, "plan.json", plan)
        save(self.root, "programs.json", programs)
        save(self.root, "source-derivations.json", derivations)
        binaries = {}
        names = ["artifacts/kernel-artifacts/Image", "kernel_fixture.ko", "artifacts/kernel-artifacts/regmap-i2c.ko"]
        names += [f"artifacts/driver-modules/{v}/{n}" for v in plan["variants"]
                  for n in ("pinctrl-mcp23s08.ko", "pinctrl-mcp23s08_i2c.ko")]
        names += sorted({f"guests/{c['abi']}-{c['edge_request']}-low{int(c['active_low'])}" for c in plan["cases"]})
        for name in names:
            content = ("Synthetic command-binding artifact: " + name).encode()
            write(self.root, name, content)
            binaries[name] = sha(content)
        execution_root = "/recorded/execution/root"
        receipts = []
        for spec in plan["cases"]:
            for variant in plan["variants"]:
                case = f"matrix/{variant}-{spec['id']}"
                guest = f"guests/{spec['abi']}-{spec['edge_request']}-low{int(spec['active_low'])}"
                mapping = {"guest": guest, "kernel_fixture.ko": "kernel_fixture.ko",
                           "regmap-i2c.ko": "artifacts/kernel-artifacts/regmap-i2c.ko"}
                mapping.update({name: f"artifacts/driver-modules/{variant}/{name}"
                                for name in ("pinctrl-mcp23s08.ko", "pinctrl-mcp23s08_i2c.ko")})
                members = {name: (self.root / source).read_bytes() for name, source in mapping.items()}
                for name, content in members.items():
                    write(self.root, case + "/rootfs/" + name, content)
                packed = gzip.compress(newc(members), mtime=0)
                write(self.root, case + "/initramfs.cpio.gz", packed)
                execution = dict(variant=variant, case_id=spec["id"], simulator_passed=True,
                                 qemu_exit=0, simulator_exit=0, infrastructure_error=None,
                                 initramfs_sha256=sha(packed), kernel_sha256=binaries["artifacts/kernel-artifacts/Image"],
                                 guest_sha256=binaries[guest], fixture_sha256=binaries["kernel_fixture.ko"])
                receipts.append(execution)
                save(self.root, case + "/execution.json", execution)
                save(self.root, case + "/commands.json", dict(qemu=["qemu", "-kernel", execution_root + "/artifacts/kernel-artifacts/Image",
                                                                  "-initrd", execution_root + "/" + case + "/initramfs.cpio.gz"]))
                save(self.root, case + "/wire/observations.json", dict(program_words=[1], short_pulse=dict(uart_program_words=[2])))
                save(self.root, case + "/wire/uart-isolated.json", {})
                lines = [f"BE_REQUEST abi={spec['abi']} edge={spec['edge_request']} active_low={int(spec['active_low'])}"]
                lines += [f"LI_EVENT id={value} timestamp={i + 1}" for i, value in enumerate(spec["expected_event_ids"])]
                lines += [f"BE_LIVE value={spec['expected_live_value']}"]
                write(self.root, case + "/console.log", "\n".join(lines) + "\n")
        save(self.root, "execution-summary.json", dict(cases=receipts, errors=[]))
        build_files = {name: sha((self.root / name).read_bytes()) for name in self.source_files
                       if name not in ("plan.json", "source-derivations.json")}
        save(self.root, "freeze.json", dict(sources={}, binaries=binaries, build_files=build_files,
                                           plan_sha256=sha((self.root / "plan.json").read_bytes()),
                                           programs_sha256=sha((self.root / "programs.json").read_bytes()), execution_root=execution_root))
        return f"matrix/{plan['variants'][0]}-{plan['cases'][0]['id']}"

    def audit_fixture(self):
        with mock_patch.object(audit_module, "observer", return_value=(downstream_wire_observer, "0" * 64)):
            return audit_module.audit(self.root)

    def test_self_consistent_command_fixture_passes_before_tampering(self):
        self.make_audit_fixture()
        result = self.audit_fixture()
        self.assertEqual(result["status"], "qualified", result)
        self.assertEqual(result["candidate_requirements"], "met")
        self.assertEqual(result["qualified_cases"], 24)

    def test_kernel_and_initrd_command_paths_cannot_be_substituted(self):
        target = self.make_audit_fixture()
        self.assertEqual(self.audit_fixture()["status"], "qualified")
        path = self.root / target / "commands.json"
        original = json.loads(path.read_text())
        for option, message in (("-kernel", "QEMU kernel path differs"), ("-initrd", "QEMU initrd path differs")):
            with self.subTest(option=option):
                changed = copy.deepcopy(original)
                index = changed["qemu"].index(option) + 1
                # Preserve the basename: a suffix-only check must not pass.
                changed["qemu"][index] = changed["qemu"][index].replace("/recorded/execution/root/", "/other/run/")
                path.write_text(json.dumps(changed))
                result = self.audit_fixture()
                self.assertEqual(result["status"], "qualification_failed")
                self.assertEqual(result["qualified_cases"], 23)
                self.assertEqual(result["qualification_failures"], [dict(case=Path(target).name, error=message)])
                path.write_text(json.dumps(original))

    def test_rehashed_candidate_substitution_still_fails_derivation(self):
        self.make_audit_fixture()
        name = "driver-source/edge_snapshot/pinctrl-mcp23s08.c"
        write(self.root, name, (self.root / "driver-source/capture_fix/pinctrl-mcp23s08.c").read_bytes())
        freeze = json.loads((self.root / "freeze.json").read_text())
        freeze["build_files"][name] = sha((self.root / name).read_bytes())
        save(self.root, "freeze.json", freeze)
        with self.assertRaisesRegex(ValueError, "driver derivation differs: edge_snapshot/pinctrl-mcp23s08.c"):
            self.audit_fixture()

    def test_reversed_or_duplicate_candidate_labels_are_valid_requirement_failures(self):
        self.make_audit_fixture()
        path = self.root / "matrix/edge_snapshot-both-1500us/console.log"
        original = path.read_text()
        old_events = "LI_EVENT id=1 timestamp=1\nLI_EVENT id=2 timestamp=2"
        self.assertIn(old_events, original)
        for ids in ([2, 1], [1, 1]):
            with self.subTest(event_ids=ids):
                new_events = f"LI_EVENT id={ids[0]} timestamp=1\nLI_EVENT id={ids[1]} timestamp=2"
                path.write_text(original.replace(old_events, new_events))
                result = self.audit_fixture()
                self.assertEqual(result["status"], "qualified")
                self.assertEqual(result["qualified_cases"], 24)
                self.assertEqual(result["candidate_requirements"], "unmet")
                self.assertEqual(result["requirement_mismatches"], [
                    dict(case="edge_snapshot-both-1500us", field="event_sequence", predicted=[1, 2], observed=ids)])
                path.write_text(original)

    def test_active_low_and_live_read_corruption_are_not_accepted(self):
        self.make_audit_fixture()
        target = "matrix/edge_snapshot-active-low-both-1500us"
        path = self.root / target / "console.log"
        original = path.read_text()
        variants = [
            (original.replace("active_low=1", "active_low=0"), "missing or wrong ABI/subscription marker"),
            (original.replace("BE_LIVE value=1\n", ""), "missing/duplicate live GPIO read"),
            (original + "BE_LIVE value=1\n", "missing/duplicate live GPIO read"),
            (original.replace("BE_LIVE value=1", "BE_LIVE value=0"), "live value differs from actual GPIO wire response"),
        ]
        for changed, message in variants:
            with self.subTest(failure=message):
                path.write_text(changed)
                result = self.audit_fixture()
                self.assertEqual(result["status"], "qualification_failed")
                self.assertEqual(result["candidate_requirements"], "unmet")
                self.assertEqual(result["qualified_cases"], 23)
                self.assertEqual(result["qualification_failures"], [dict(case=Path(target).name, error=message)])
                path.write_text(original)

    def test_rehashed_initramfs_member_substitution_is_rejected(self):
        self.make_audit_fixture()
        target = "matrix/edge_snapshot-both-1500us"
        folder = self.root / target
        original_archive = (folder / "initramfs.cpio.gz").read_bytes()
        members = audit_module.base.cpio_files(gzip.decompress(original_archive))
        execution = json.loads((folder / "execution.json").read_text())
        summary = json.loads((self.root / "execution-summary.json").read_text())
        for name in ("guest", "pinctrl-mcp23s08.ko"):
            with self.subTest(member=name):
                changed_members = dict(members)
                changed_members[name] = b"substituted binary with self-consistent archive receipt"
                packed = gzip.compress(newc(changed_members), mtime=0)
                write(self.root, target + "/initramfs.cpio.gz", packed)
                # Keep the extracted rootfs and both execution receipts honest
                # about the changed archive. The frozen binary hash must reject
                # the actual member, rather than an incidental receipt mismatch.
                write(self.root, target + "/rootfs/" + name, changed_members[name])
                changed_execution = {**execution, "initramfs_sha256": sha(packed)}
                save(self.root, target + "/execution.json", changed_execution)
                changed_summary = copy.deepcopy(summary)
                changed_summary["cases"] = [changed_execution if item == execution else item for item in summary["cases"]]
                save(self.root, "execution-summary.json", changed_summary)
                result = self.audit_fixture()
                self.assertEqual(result["status"], "qualification_failed")
                self.assertEqual(result["qualified_cases"], 23)
                self.assertEqual(result["qualification_failures"], [
                    dict(case=Path(target).name, error="wrong actual boot bytes: " + name)])
                write(self.root, target + "/initramfs.cpio.gz", original_archive)
                write(self.root, target + "/rootfs/" + name, members[name])
                save(self.root, target + "/execution.json", execution)
                save(self.root, "execution-summary.json", summary)


if __name__ == "__main__":
    unittest.main()
