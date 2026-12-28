"""Local QEMU monitor adapter. Pause virtual CPUs during external RTL evaluation."""
import json,socket,time,subprocess,sys,os
path='/tmp/clock.sock'
proc=subprocess.Popen(['qemu-system-aarch64','-qmp',f'unix:{path},server=on,wait=off',*sys.argv[1:]],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
for i in range(250):
    try:
        s.connect(path)
        break
    except OSError: time.sleep(.002)
f=s.makefile('rwb')
assert 'QMP' in json.loads(f.readline())
def qmp(command):
    f.write((json.dumps({'execute':command})+'\n').encode())
    f.flush()
    while True:
        x=json.loads(f.readline())
        if 'return' in x:return x['return']
        assert 'event' in x,x
qmp('qmp_capabilities')
for line in iter(proc.stdout.readline,b''):
    if line.startswith(b'START '):
        qmp('stop')
        assert not qmp('query-status')['running']
        t0=time.monotonic()
    sys.stdout.buffer.write(line)
    sys.stdout.buffer.flush()
    if line.startswith(b'START '):
        result=sys.stdin.buffer.readline()
        assert result.startswith(b'EDGES ')
        proc.stdin.write(result)
        proc.stdin.flush()
        qmp('cont')
        print(f'QEMU paused for {time.monotonic()-t0:.5f} s during evaluation',file=sys.stderr,flush=True)
    if line==b'DONE\n':
        assert sys.stdin.buffer.read(1)==b'K'
        proc.stdin.write(b'K')
        proc.stdin.flush()
sys.exit(proc.wait())
