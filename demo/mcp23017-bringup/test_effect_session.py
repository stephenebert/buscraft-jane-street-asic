"""Native C guards for equal-data/different-effect and byte-terminal commits."""
import ctypes
from pathlib import Path
import subprocess
import pytest
HERE=Path(__file__).resolve().parent
@pytest.fixture(scope='module')
def library(tmp_path_factory):
 out=tmp_path_factory.mktemp('mcp-c-model')/'model.so'
 subprocess.run(['cc','-std=c11','-O2','-Wall','-Wextra','-Werror','-shared','-fPIC',str(HERE/'effect_session.c'),str(HERE/'session_test_bridge.c'),'-o',str(out)],check=True)
 lib=ctypes.CDLL(str(out));lib.session_check.argtypes=[ctypes.c_uint];lib.session_check.restype=ctypes.c_int
 return lib
@pytest.mark.parametrize('mode',range(8),ids=['commit-edge','new-event-same-byte','expired','wrong-id','preserve-effect','wrong-data','singleton','guard-margin'])
def test_effect_contract(library,mode):assert library.session_check(mode)==1
