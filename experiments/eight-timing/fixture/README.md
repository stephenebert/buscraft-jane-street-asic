# Replaying one timed capture

Run from the chip repository root with Python 3.9 or newer and matching
Icarus and VVP builds with interconnect support. Use fresh scratch directories
for the compiled model and each capture. Point B7_PHYSICAL at the Build 7
physical ZIP. The preparation step verifies the model archive and compiles
one executable for all three corners.

~~~sh
F=experiments/eight-timing/fixture
python3 -B "$F/timed.py" prepare --physical "$B7_PHYSICAL" --compiled "$MODELS"
python3 -B "$F/test_timed.py" --compiled "$MODELS"
~~~

The optional test uses a synthetic program and the RTL to exercise all four
loader selections, readback above address 255, transitions one ps apart and
a timestamp beyond 32 bits. Icarus reports an omitted annotation during this
test. The timed run below requires the annotation and a verified clock wire.

For each run supply CORNER (fast, typ or slow), ENGINE (0 through 3), the
frozen image, the peer file and the total DELAY_PS at the chip.

~~~sh
python3 -B "$F/timed.py" run --compiled "$MODELS" --corner "$CORNER" \
    --engine "$ENGINE" --delay-ps "$DELAY_PS" --image "$IMAGE" \
    --peer "$PEER" --out "$CAPTURE"
~~~

The first peer row is present during reset. Time zero is the falling clock
edge 32 cycles after START acknowledgment. Subsequent peer rows arrive at
the chip at cycle × 20,000 ps + DELAY_PS, including the last row that ends
capture. Include input flight time in DELAY_PS. The recorder keeps settled
host data, active host drives, resolved pads, chip enables and raw output data
at each distinct change time along with the first and last samples. All five
signal fields in pins.csv are hexadecimal. The cycle column is the floor of
chip time in ps divided by 20,000.

A capture-complete receipt establishes a complete trace and loader readback.
Inspect running, drive_overlap_rows and drive_conflict_rows and apply the
role checker to assess the result. The readback.csv file records diagnostic
25 (revision) and 26 (program words). The clock.txt file gives the measured
rising and falling wire delays in ps. The [wire calibration](../../wire-delay/README.md)
explains the runtime guard and the omitted timing checks. The simulation
models propagation delays only.
