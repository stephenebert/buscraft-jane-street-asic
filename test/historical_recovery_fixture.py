# SPDX-License-Identifier: Apache-2.0
"""Exercise historical recovery preparation with its exact retained RTL.

Current preparation code still runs, with unchanged source guards. Only its
isolated test inputs select the old circuit. No Git checkout or new hardware
qualification is implied by this fixture.
"""
from pathlib import Path
import shutil
import tempfile
from unittest.mock import patch

from experiments.clock40_recovery import run
from historical_rtl_fixture import byteops40_source


def derive_historical_recovery(destination, clock_hz):
    with tempfile.TemporaryDirectory() as temporary:
        source = Path(temporary) / 'historical-inputs'
        names = set(run.original.sources()) | {
            'experiments/flexibility/rtl/flex_core.v',
            'experiments/hardware_extension/rtl/flex_core.v',
        }
        names.update(str(p.relative_to(run.ROOT)) for p in Path(run.__file__).parent.iterdir()
                     if p.is_file() and p.suffix != '.pyc')
        for name in names:
            original = (byteops40_source(name) if name in
                        ('src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v')
                        else run.ROOT / name)
            target = source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, target)
        with patch.object(run, 'ROOT', source), \
             patch.object(run, '__file__', str(source/'experiments/clock40_recovery/run.py')), \
             patch.object(run.original, 'ROOT', source):
            return run.derive(destination, clock_hz)
