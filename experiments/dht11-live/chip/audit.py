"""Offline cross-check of every settled pin, using only the requested inputs."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify(folder):
    config = json.loads((folder / 'config.json').read_text())
    result = json.loads((folder / 'result.json').read_text())
    require(config['routes'] == ['0008','ba90'] and config['clock_hz'] == 50000000, config)
    require(config['words'] == [345,31], 'firmware length')
    for name in ('config.json','sim.log','observer.hex','target.hex','commands.jsonl','pins.csv'):
        require(sha256((folder/name).read_bytes()).hexdigest() == result['sha256'][name], name)
    require(result['sha256']['observer.hex'] ==
            'a1063fef6470f7d046743ce892fde893854bce0d73f9f742712f2a6c9a7ef279', 'observer image')
    log = (folder / 'sim.log').read_text().splitlines()
    for message in ('ROUTE readback engine0=0008 engine1=ba90', 'READBACK engine=0 words=345',
                    'READBACK engine=1 words=31', 'READY', 'COMPLETE running=0,1'):
        require(log.count(message)==1, message)
    commands = [json.loads(line) for line in (folder/'commands.jsonl').read_text().splitlines()]
    with (folder/'pins.csv').open() as f:
        records = csv.reader(f)
        require(next(records) == 'ns,seq,event,host_low,oe0,bus,qualified,armed,repeat_low,pads,oe,po,uo'.split(','), 'header')
        seq = now = starts = 0

        def expect(time, event, host=0, sink=0, flags=4):
            bus = 1 - host - sink
            row = [time, seq, event, host, sink, bus, (flags>>1)&1, (flags>>2)&1,
                   (flags>>3)&1, 240+flags+bus, 14+sink, flags, 33]
            observed = next(records, None)
            require(observed == list(map(str,row)), f'line {records.line_num}, expected {row}, got {observed}')

        expect(0, 'ready')
        for seq, rec in enumerate(commands, 1):
            dt = 20*((rec['requested_ns'] + 10)//20)
            require(rec['seq']==seq and rec['begin_ns']==now and rec['rounded_ns']==dt and dt>=0, seq)
            require(rec['armed_begin']==rec['armed_end']==1, 'armed endpoints')
            expect(now, 'begin')
            if rec['kind']=='idle':
                require(not rec['markers'] and rec['tail_ns']==0, 'idle commands')
                now += dt
            else:
                require(rec['kind']=='request' and dt>=101000, 'host command')
                repeat = int(starts > 0)
                data = config['second' if repeat else 'first']
                require(len(bytes.fromhex(data))==5 and rec['frame']==data, 'frame')
                release = now + dt
                expect(now, 'edge', host=1)
                expect(now+70, 'edge', host=1, flags=0)
                expect(now+100110, 'edge', host=1, flags=2+8*repeat)
                expect(release, 'edge', flags=2+8*repeat)
                expect(release+70, 'edge', flags=0)

                # Predict the wire from the five-byte input, independently of
                # code generation, returned edges and runtime verification.
                edges = [30010, 110010, 190010]
                for bit in format(int(data,16), '040b'):
                    t = edges[-1]
                    edges.extend((t+50000, t+(120000 if bit=='1' else 76000)))
                edges.append(edges[-1]+50000)
                for index, t in enumerate(edges):
                    expect(release+t, 'edge', sink=1-index%2, flags=0)
                final = release + edges[-1]
                rearm = final + 100 + 20*repeat
                expect(rearm, 'edge')
                markers = [(m['ns'],m['armed'],m['qualified'],m['repeat_low']) for m in rec['markers']]
                require(markers == [(now+70,0,0,0), (now+100110,0,1,repeat),
                                    (release+70,0,0,0), (rearm,1,0,0)], 'markers')
                require(rec['release_ns']==release and rec['edges_ns']==edges and
                        rec['last_edge_ns']==final and rec['tail_ns']==190, 'edges and tail')
                starts += 1
                now = final+190
            expect(now, 'end')
            require(rec['end_ns']==now and rec['starts']==starts, 'command totals')
            require(log.count(f'RESULT {seq} {now}')==1, 'simulator result')
        expect(now, 'close')
        require(next(records,None) is None, 'late change')
    require(result['commands']==len(commands) and result['starts']==starts and
            result['duration_ns']==now and result['model']==config['model'] and
            result['running_end']==[0,1] and result['armed_end'], 'summary')
    return dict(model=config['model'], commands=len(commands), starts=starts, duration_ns=now)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, nargs='+')
    for run in parser.parse_args().folder:
        print(run, verify(run))
