# SPDX-License-Identifier: Apache-2.0
"""Derived streaming fixture: public-loader frame changes between transfers.

Return RTL-observed MAX31855 SPI bytes to a local Linux test fixture.

Linux controls when a read is requested; the host reloads the requested frame
between complete transfers, then supplies the fixed digital
SPI timing contract. Time freezes between RPCs. This is not a model of a real
Linux SPI controller, wall-clock latency, sensor conversion or electrical IO.
"""

import csv
import hashlib
import json
from pathlib import Path
import select
import subprocess

from experiments.max31855 import audit
from experiments.max31855.program import assembled_program
from tools.uart_program import uart_program


RTL_HASHES = {
    "src/flex_core.v": "8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4",
    "src/flex_loader.v": "0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325",
    "src/flex_top.v": "6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46",
}


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class SensorBridge:
    """Public-loader RTL sensor on engine zero, concurrent BC UART on one.

    ``transfer(4)`` returns four bytes reconstructed from the chip's public SO
    pin. ``close()`` retains the public trace and a receipt for separate auditing.
    """

    def __init__(self, case_dir, root, iverilog, vvp, profileword):
        self.folder = Path(case_dir).resolve()
        self.root = Path(root).resolve()
        self.raw_word = profileword
        image = assembled_program(profileword)
        uart = uart_program(b"BC", 128, "flex-v3")
        uart[-1] = 0x3001
        self.folder.mkdir(parents=True, exist_ok=True)
        if (self.folder / "trace.csv").exists():
            raise ValueError("bridge output already exists; preserve prior evidence")
        for name, expected in RTL_HASHES.items():
            if sha(self.root / name) != expected:
                raise ValueError("frozen RTL hash mismatch: " + name)
        for name, words in (("sensor", image.words), ("uart", uart)):
            (self.folder / (name + ".hex")).write_text("".join(f"{word:04x}\n" for word in words))
        binary = self.folder / "bridge.vvp"
        command = [str(iverilog), "-g2012", "-s", "max31855_linux_bridge_tb", "-o", str(binary)]
        command += [str(self.root / name) for name in RTL_HASHES]
        command += [str(Path(__file__).with_name("bridge_tb.v"))]
        compiled = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, timeout=60)
        (self.folder / "compile.log").write_text(compiled.stdout)
        if compiled.returncode:
            raise RuntimeError("bridge compile failed: " + str(self.folder / "compile.log"))
        self.sequence = 0
        self.frames = []
        self.reloads = []
        self.closed = False
        self.rpc_log = (self.folder / "rpc.log").open("w")
        self.stderr = (self.folder / "simulation-stderr.log").open("w")
        run = [str(vvp), str(binary), f"+OUT={self.folder}",
               f"+SENSOR_WORDS={len(image.words)}", f"+UART_WORDS={len(uart)}"]
        write_json(self.folder / "commands.json", dict(compile=command, run=run,
                   rtl_hashes=RTL_HASHES, sensor_words=len(image.words), uart_words=len(uart)))
        self.process = subprocess.Popen(run, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=self.stderr, text=True, bufsize=1)
        ready = self._readline().split()
        if len(ready) != 4 or ready[0] != "READY":
            self._abort("invalid bridge startup: " + " ".join(ready))
        self.epoch, startup_rise, startup_end = map(int, ready[1:])
        self.time = startup_end
        self.ext = 0xFE
        self.events = [dict(time_ns=0, ext=0x7E),
                       dict(time_ns=startup_rise-self.epoch, ext=self.ext)]
        self.cases = [dict(name="start_selected", kind="startup_selected", start_ns=0,
                          cs_rise_ns=startup_rise-self.epoch, end_ns=startup_end-self.epoch,
                          sample_ns=[])]

    def _abort(self, message):
        if hasattr(self, "process") and self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=10)
        for handle in (getattr(self, "rpc_log", None), getattr(self, "stderr", None)):
            if handle is not None and not handle.closed:
                handle.close()
        self.closed = True
        raise RuntimeError(message)

    def _readline(self):
        if not select.select([self.process.stdout], [], [], 30)[0]:
            self._abort("RTL bridge timed out; see " + str(self.folder))
        line = self.process.stdout.readline().rstrip("\r\n")
        self.rpc_log.write("< " + line + "\n")
        self.rpc_log.flush()
        if not line:
            self._abort("RTL bridge exited without a response; see " + str(self.folder))
        return line

    def _request(self, operation, argument):
        if self.closed:
            raise RuntimeError("bridge is closed")
        self.sequence += 1
        line = f"{self.sequence} {operation} {argument}\n"
        self.rpc_log.write("> " + line)
        self.rpc_log.flush()
        try:
            self.process.stdin.write(line)
            self.process.stdin.flush()
        except BrokenPipeError:
            self._abort("RTL bridge pipe closed; see " + str(self.folder))
        return self._readline().split()

    def transfer(self, length=4):
        """Execute one complete frame, returning observed wire bytes, MSB first."""
        if type(length) is not int or length != 4:
            raise ValueError("only complete four-byte MAX31855 reads are supported")
        reply = self._request(1, length)
        if len(reply) != 6 or reply[:2] != ["FRAME", str(self.sequence)]:
            self._abort("invalid bridge frame response: " + " ".join(reply))
        start, deselect, end = map(int, reply[2:5])
        observed = int(reply[5], 16)
        if start != self.time or deselect-start != 208000 or end-start != 211200:
            self._abort("bridge frame timing mismatch")
        samples = [start + 3200 * (2 * index + 1) for index in range(32)]
        self.events.append(dict(time_ns=start-self.epoch, ext=0x7E))
        for sample in samples:
            self.events.extend((dict(time_ns=sample-self.epoch, ext=0x7F),
                                dict(time_ns=sample+3200-self.epoch, ext=0x7E)))
        self.events.append(dict(time_ns=deselect-self.epoch, ext=0xFE))
        name = "linux_read_%d" % (len(self.frames) + 1)
        self.cases.append(dict(name=name, kind="valid", start_ns=start-self.epoch,
                              cs_rise_ns=deselect-self.epoch, end_ns=end-self.epoch,
                              sample_ns=[sample-self.epoch for sample in samples]))
        self.frames.append(dict(name=name, start_ns=start, sample_ns=samples,
                                cs_rise_ns=deselect, end_ns=end, observed_word=observed,
                                bytes_hex=observed.to_bytes(4, "big").hex()))
        self.time = end
        # This return value comes solely from pi[5] sampled by the RTL fixture.
        return observed.to_bytes(4, "big")

    def reload(self, word):
        image = assembled_program(word)
        (self.folder / "sensor.hex").write_text("".join(f"{x:04x}\n" for x in image.words))
        reply = self._request(2, len(image.words))
        if len(reply) != 4 or reply[:2] != ["RELOADED", str(self.sequence)]:
            self._abort("invalid reload response")
        start, end = map(int, reply[2:])
        if start != self.time or end <= start:
            self._abort("reload timing differs")
        self.reloads.append(dict(start_ns=start, end_ns=end, word_hex=f"{word:08x}", image_sha256=sha(self.folder / "sensor.hex")))
        self.time = end
        self.raw_word = word

    def close(self):
        if self.closed:
            return getattr(self, "proof", None)
        reply = self._request(9, 0)
        if reply != ["CLOSED", str(self.sequence), str(self.time)]:
            self._abort("invalid bridge close response")
        self.process.wait(timeout=10)
        self.closed = True
        self.rpc_log.close()
        self.stderr.close()
        if self.process.returncode:
            raise RuntimeError("RTL bridge failed at exit")
        write_json(self.folder / "frames.json", self.frames)
        write_json(self.folder / "reloads.json", self.reloads)
        # The separate application auditor checks changing frame values and
        # the retained public trace. Do not apply the constant-word observer.
        self.proof = dict(status="captured; requires independent stream audit",
                          frames=len(self.frames), end_ns=self.time,
                          trace_sha256=sha(self.folder / "trace.csv"))
        write_json(self.folder / "bridge-proof.json", self.proof)
        return self.proof
