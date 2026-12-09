# SPDX-License-Identifier: Apache-2.0
"""Feed bytes over two external pins, then decode the output of one unchanged image."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from ..bench import Bench, base, image
from . import firmware


def feed(payload, end=6_000_000):
    base.require(len(payload)==16,'PXX1 expects 16 data bytes')
    events=[(0, 0xf1, 6)]
    for j in range(128):
        v = 0xf1 | (((payload[j//8] >> (7-j%8)) & 1) << 1)
        t = 20_000 + j*1000
        events.extend([(t-240,v,6),(t,v|4,6),(t+500,v,6)])
    events.append((end,0xf1,6))
    return events


def series(payloads):
    events = []
    for i, payload in enumerate([*payloads, payloads[0]]):
        for t, v, d in feed(payload):
            events.append((t + i * 9_000_000, v, d))
    return events


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--payload',help='single raw payload in hex for development')
    parser.add_argument('--gates',action='store_true')
    parser.add_argument('--end',type=int,default=6_000_000,help='last sample in ns')
    parser.add_argument('--series',action='store_true',help='run all payloads and a repeat under one START')
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    words=firmware.assemble()
    bench=Bench(args.out/'models',args.gates)
    if args.payload:
        cases={'manual':bytes.fromhex(args.payload)}
    else:
        from . import judge
        cases=judge.cases()
    print(f'{len(words)} words, models {bench.models}',flush=True)
    if args.series:
        payloads=list(cases.values())
        stream=series(payloads)
        root=args.out/'series'
        rows=bench.compare(words,stream,root)
        obs={} if args.payload else judge.check_series(rows,payloads)
        if not args.payload:
            obs["rejected"]=judge.negative_controls(rows)
        rec=dict(payloads=[x.hex() for x in payloads],words=len(words),rows=len(rows),
                 image_sha256=base.digest(image(words).encode()),models=bench.models,
                 netlist_sha256=base.FREEZE['netlist'] if args.gates else None,
                 pins_sha256=base.digest((root/'rtl/pins.csv').read_bytes()),observations=obs,
                 clock_hz=50000000,sdf=False)
        base.save(root/'result.json',rec)
        print(rec,flush=True)
        return

    def trial(case):
        payload=cases[case]
        path=args.out/case
        rows=bench.compare(words,feed(payload,args.end),path)
        obs={} if args.payload else judge.check(rows,payload)
        rec=dict(payload=payload.hex(),words=len(words),rows=len(rows),image_sha256=base.digest(image(words).encode()),
                 models=bench.models,netlist_sha256=base.FREEZE['netlist'] if args.gates else None,
                 pins_sha256=base.digest((path/'rtl/pins.csv').read_bytes()),observations=obs,clock_hz=50000000,sdf=False)
        base.save(path/'result.json',rec)
        print(case,rec,flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(trial,cases))


if __name__=='__main__':
    main()
