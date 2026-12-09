# SPDX-License-Identifier: Apache-2.0
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest


RUNNER = Path(__file__).resolve().parents[1] / "experiments/hx711_linux/reproduce.sh"
FAKE_DOCKER = """#!/bin/sh
echo "$@" >> docker.log
case "$1 $2" in
    "image inspect") echo sha256:test ;;
    "volume create")
        if [ -e build-volume ]; then exit 42; fi
        touch build-volume
        echo build-volume ;;
    "volume rm")
        [ "$#" -eq 3 ] && [ "$3" = build-volume ] || exit 98
        [ "$REMOVE_STATUS" -eq 0 ] || exit "$REMOVE_STATUS"
        rm build-volume ;;
    *) exit 99 ;;
esac
"""


class HX711ReproductionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.archive = self.folder / "linux-source.tar.gz"
        docker = self.folder / "docker"
        docker.write_text(FAKE_DOCKER)
        docker.chmod(0o755)

    def reproduce(self, remove_status=0):
        env = dict(os.environ, PATH=str(self.folder) + os.pathsep + os.environ["PATH"],
                   REMOVE_STATUS=str(remove_status))
        return subprocess.run(["sh", str(RUNNER), str(self.archive), "test-image", "output"],
                              cwd=self.folder, env=env, capture_output=True, text=True, timeout=10)

    def test_second_volume_failure_releases_first(self):
        self.archive.touch()
        result = self.reproduce()
        self.assertEqual(result.returncode, 42, result.stderr)
        self.assertFalse((self.folder / "build-volume").exists())
        self.assertEqual((self.folder / "docker.log").read_text().splitlines()[1:],
                         ["volume create", "volume create", "volume rm build-volume"])

    def test_cleanup_failure_preserves_creation_error(self):
        self.archive.touch()
        result = self.reproduce(remove_status=73)
        self.assertEqual(result.returncode, 42, result.stderr)
        self.assertIn("volume rm build-volume", (self.folder / "docker.log").read_text().splitlines())
        self.assertTrue((self.folder / "build-volume").exists())

    def test_missing_archive_fails_before_docker(self):
        result = self.reproduce()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(str(self.archive), result.stderr)
        self.assertFalse((self.folder / "docker.log").exists())
        self.assertFalse((self.folder / "output").exists())
