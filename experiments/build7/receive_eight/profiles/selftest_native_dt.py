"""Positive and negative pin-level controls for the DALI and ATA5577C fixture decoders."""
from . import dali, t55xx

TEST_VALUES = [0x85,0x23,0x55,0xfe]


def pin_rows(peer, outputs):
    events = {(20*t,0):(h,d) for t,h,d in peer}
    events.update({(20*t,1):(enable,out) for t,enable,out in outputs})
    host,drive,oe,out=peer[0][1],peer[0][2],0,0
    result=[]
    for (ns,source),value in sorted(events.items()):
        if source:
            oe,out=value
        else:
            host,drive=value
        row=(ns,host,drive,(host & ~oe) | (out & oe),oe,out)
        if result and result[-1][0]==ns:
            result.pop()
        result.append(row)
    return result


def ideal_dali(meta,corrupt=False):
    changes=[]
    for frame in meta["frames"]:
        if frame["reply"] is None:
            continue
        t=frame["start"]+50*dali.HALF
        word=0x100 | (frame["reply"]^(1 if corrupt and not changes else 0))
        for pos in range(8,-1,-1):
            bit=(word>>pos)&1
            for low in (bit,1-bit):
                changes.append((t,low,0))
                t+=dali.HALF
        changes.append((t,0,0))
    return changes


def ideal_t55(meta,corrupt=False):
    changes=[]
    for frame in meta["requests"]:
        t=frame["release"]+100*t55xx.FIELD
        word=frame["expected"]^(1 if corrupt and not changes else 0)
        for pos in range(31,-1,-1):
            bit=(word>>pos)&1
            for level in (1-bit,bit):
                changes.append((t,2,2*level))
                t+=t55xx.HALF
        changes.append((t,0,0))
    return changes


def reject(f,*args):
    try:
        f(*args)
    except ValueError:
        return
    raise AssertionError("negative control passed")


def main():
    for mod,ideal in [(dali,ideal_dali),(t55xx,ideal_t55)]:
        peer,meta=mod.make(TEST_VALUES,381)
        rows=pin_rows(peer,ideal(meta))
        result=mod.check(rows,meta)
        reject(mod.check,rows,mod.wrong(meta))
        reject(mod.check,pin_rows(peer,ideal(meta,corrupt=True)),meta)
        reject(mod.check,pin_rows(peer,[]),meta)
        altered=list(peer)
        # Retain transition time and the DUT reply, but flip the first driven input.
        cycle,host,drive=altered[1]
        altered[1]=(cycle,host^1,drive^1 if mod is dali else drive)
        reject(mod.check,pin_rows(altered,ideal(meta)),meta)
        print(mod.__name__,peer[-1][0],"cycles",result)


if __name__=="__main__":
    main()
