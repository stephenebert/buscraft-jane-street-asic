#!/usr/bin/env python3
"""Install hash-pinned tools and driver sources during the container build."""
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

ROOT = Path("/opt/reviewer")


def download(record, destination):
    request = urllib.request.Request(record['url'], headers={'User-Agent': 'protocol-emulator-reviewer-build/2'})
    with urllib.request.urlopen(request, timeout=120) as remote:
        data = remote.read()
    if hashlib.sha256(data).hexdigest() != record['sha256']:
        raise RuntimeError('Dependency digest mismatch: '+record['url'])
    if 'bytes' in record and len(data) != record['bytes']:
        raise RuntimeError('Dependency length mismatch: '+record['url'])
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)


def capture(command, env=None):
    run = subprocess.run(command, capture_output=True, text=True, timeout=30, env=env)
    if run.returncode:
        raise RuntimeError(f"{command}: exit {run.returncode}\n{run.stdout}{run.stderr}")
    return (run.stdout+run.stderr).strip()


def main():
    manifest = json.loads((ROOT/"runtime-manifest.json").read_text())
    if platform.system() != "Linux" or platform.machine() != "aarch64":
        raise RuntimeError("This pinned runtime supports Linux ARM64 only")
    if platform.python_version() != manifest["python"]["version"]:
        raise RuntimeError("Base image Python does not match the lock")
    installed = {}
    for package, expected in manifest["debian"]["packages"].items():
        actual = capture(["dpkg-query", "--show", "--showformat=${Version}", package])
        if actual != expected:
            raise RuntimeError(f"Package version mismatch: {package}: {actual} != {expected}")
        installed[package] = actual
    if capture(["git", "config", "--system", "--get-all", "safe.directory"]) != "/work":
        raise RuntimeError("Git source mount trust was not configured at build time")

    # ARM64 cocotb is built from the pinned sdist. Build requirements and its
    # runtime dependency are installed first; pip may not resolve or fetch any
    # additional packages. Compilation occurs only during this image build.
    python_packages = {}
    with tempfile.TemporaryDirectory(prefix='reviewer-python-') as folder:
        for record in manifest['python_packages']:
            archive = Path(folder)/record['filename']
            download(record, archive)
            subprocess.run([sys.executable, '-m', 'pip', 'install', '--no-index',
                            '--no-deps', '--no-build-isolation', '--no-cache-dir',
                            str(archive)], check=True, timeout=600)
            version = importlib.metadata.version(record['name'])
            if version != record['version']:
                raise RuntimeError('Python dependency version mismatch: '+record['name'])
            python_packages[record['name']] = version
    source_cache = manifest['eeprom_driver_sources']
    for name, record in source_cache['files'].items():
        download(record, Path(source_cache['directory'])/name)
    mcp_cache = manifest['mcp23017_sources']
    for name, record in mcp_cache['files'].items():
        download(record, Path(mcp_cache['directory'])/name)

    autonomous_cache = manifest['mcp23017_autonomous_sources']
    for name, record in autonomous_cache['files'].items():
        download(record, Path(autonomous_cache['directory'])/name)

    suite = manifest["oss_cad_suite"]
    destination = Path(suite["install_directory"])
    if destination.exists():
        raise RuntimeError("Refusing to overwrite an existing CAD suite")
    request = urllib.request.Request(suite["url"], headers={"User-Agent": "protocol-emulator-reviewer-build/1"})
    with tempfile.TemporaryDirectory(prefix="reviewer-runtime-") as folder:
        archive = Path(folder)/"suite.tgz"
        hasher, count = hashlib.sha256(), 0
        with urllib.request.urlopen(request, timeout=120) as remote, archive.open("wb") as stream:
            while chunk := remote.read(1024*1024):
                stream.write(chunk)
                hasher.update(chunk)
                count += len(chunk)
        if count != suite["bytes"] or hasher.hexdigest() != suite["sha256"]:
            raise RuntimeError(f"CAD release size/digest mismatch: {count} bytes, {hasher.hexdigest()}")
        print(f"Verified upstream archive: {count} bytes, SHA256 {hasher.hexdigest()}", flush=True)
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar.getmembers():
                parts = Path(member.name).parts
                if not parts or parts[0] != "oss-cad-suite":
                    raise RuntimeError("Unexpected archive root: " + member.name)
            tar.extractall(destination.parent, filter="data")
    if (destination/"VERSION").read_text().strip() != suite["version_file"]:
        raise RuntimeError("Extracted CAD suite version does not match the lock")
    for name in suite["required_tools"]:
        if not os.access(destination/"bin"/name, os.X_OK):
            raise RuntimeError("Missing executable: " + name)
    launcher = ROOT/'icarus-bin/vvp'
    if not (destination/'lib/ld-linux-aarch64.so.1').is_file():
        raise RuntimeError('The pinned Linux suite loader is missing')
    # Smoke-check the actual EEPROM launch path, in addition to the suite's
    # standard wrapper. Its cocotb embedding is verified by the full experiment.
    launcher_version = capture([str(launcher), '-V'])

    commands = {"git": ["git", "--version"], "python": ["python", "--version"],
                "cc": ["/usr/bin/cc", "--version"], "make": ["/usr/bin/make", "--version"],
                "iverilog": [str(destination/"bin/iverilog"), "-V"],
                "vvp": [str(destination/"bin/vvp"), "-V"],
                "yosys": [str(destination/"bin/yosys"), "-V"],
                "yices": [str(destination/"bin/yices-smt2"), "--version"]}
    env = dict(os.environ, PATH=str(destination/"bin")+os.pathsep+os.environ["PATH"])
    # Keep the base Python identity separate from the suite's internal Python.
    commands["python"] = [manifest["python"]["executable"], "--version"]
    versions = {name: capture(command, env) for name, command in commands.items()}
    capture([str(destination/"bin/yosys-smtbmc"), "--help"], env)
    receipt = {"schema": "protocol-emulator-reviewer-installed-v4", "platform": manifest["platform"],
               "locked_packages": installed, "tool_versions": versions,
               "python_packages": python_packages,
               "eeprom_vvp_launcher_sha256": hashlib.sha256(launcher.read_bytes()).hexdigest(),
               "eeprom_vvp_version": launcher_version,
               "eeprom_source_sha256": {name: record['sha256'] for name, record in source_cache['files'].items()},
               "mcp23017_source_sha256": {name: record['sha256'] for name, record in mcp_cache['files'].items()},
               'mcp23017_autonomous_source_sha256': {name: record['sha256'] for name, record in autonomous_cache['files'].items()},
               "oss_archive_sha256": suite["sha256"],
               "runtime_manifest_sha256": hashlib.sha256((ROOT/"runtime-manifest.json").read_bytes()).hexdigest(),
               "all_installed_debian_packages": capture(["dpkg-query", "--show", "--showformat=${binary:Package}=${Version}\n"])}
    Path(manifest["installed_versions_path"]).write_text(json.dumps(receipt, indent=2)+"\n")
    print("Pinned Linux ARM64 runtime installed and version-checked.", flush=True)


if __name__ == "__main__":
    main()
