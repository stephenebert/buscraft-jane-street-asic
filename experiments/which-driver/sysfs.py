# SPDX-License-Identifier: Apache-2.0
"""Check the guest's sysfs results independently of simulation and pin traces."""

ADDRESS = {
    "ds1621": 0x48, "lm77": 0x48, "ad7414": 0x48,
    "lm63": 0x4C, "adm1025": 0x2C, "lm95241": 0x19,
}


def check(log: str, driver: str, patched: bool, errno: int, clean: bool) -> str:
    """Verify one guest and return its observed eighth result, in m°C or errno."""
    if driver not in ADDRESS or errno not in (6, 121):
        raise ValueError((driver, errno))
    lines = log.splitlines()
    versions = [line.split()[2:3] for line in lines if line.startswith("Linux version ")]
    if versions != [["7.3.8"]]:
        raise AssertionError(f"expected one Linux 7.3.8 guest, saw {versions}")
    commands = [line for line in lines if line.startswith("Kernel command line:")]
    args = f" -- {driver} {ADDRESS[driver]} 11 {errno}"
    if len(commands) != 1 or not commands[0].endswith(args):
        raise AssertionError(f"expected guest arguments {args!r}, saw {commands}")

    records = [line for line in lines if "MATRIX_" in line]
    if records[:2] != [f"MATRIX_DRIVER {driver}", "MATRIX_ATTRIBUTE temp1_input"]:
        raise AssertionError(f"wrong driver or attribute: {records[:2]}")
    if records[-2:] != ["MATRIX_GUEST_COMPLETE", "MATRIX_GUEST_EXIT 0"]:
        raise AssertionError(f"incomplete guest: {records[-2:]}")
    samples = records[2:-2]
    if len(samples) != 11:
        raise AssertionError(f"expected 11 samples, saw {len(samples)}")

    nominal = 32000 if driver == "lm77" else 28000
    # Stock AD7414 can return the preceding value. The other byte drivers
    # interpret the negative errno as a signed temperature byte.
    stock = {
        "ds1621": 0 if errno == 6 else -438,
        "lm77": 0 if errno == 6 else -7500,
        "ad7414": nominal,
    }.get(driver, -1000 * errno)

    previous_ms = None
    for i, line in enumerate(samples, 1):
        expected = f"errno=0 value={nominal}"
        if i == 8 and not clean:
            expected = f"errno={errno}" if patched else f"errno=0 value={stock}"
        reading, _, timestamp = line.rpartition(" ms=")
        if reading != f"MATRIX_SAMPLE {i} {expected}" or not timestamp.isdecimal():
            raise AssertionError(f"{driver} sample {i}: expected {expected}, saw {line!r}")
        # guest.c waits 8.1 seconds between reads to expire the driver cache.
        ms = int(timestamp)
        if previous_ms is not None and ms - previous_ms < 8100:
            raise AssertionError(f"{driver} sample {i}: only {ms - previous_ms} ms elapsed")
        previous_ms = ms
    return samples[7].split()[-2]
