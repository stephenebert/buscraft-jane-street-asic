#!/usr/bin/env python3
"""Check conditional reply-sequence decisions on the actual, fixed-program core."""
import argparse
import csv
import difflib
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
CORE = "hardware/build3/src/flex_core.v"
CORE_HASH = "99caff2bcd0daf19fc7cf9e64e27409d9a60257445b2ef505e833f1cc7c514e5"
BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"
INPUTS = [CORE, "tools/reply_sequence.py", "tools/protocol_program.py",
          "tools/hardware_profile.py", "experiments/reply_sequence_formal/run.py",
          "experiments/reply_sequence_formal/PLAN.md",
          "experiments/reply_sequence_formal/public_witness.v"]


def need(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def command(args, cwd, log, timeout=120):
    started = time.monotonic()
    record = dict(command=list(map(str, args)), timeout_seconds=timeout)
    try:
        p = subprocess.run(record["command"], cwd=cwd, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=timeout)
        raw = p.stdout
        record.update(returncode=p.returncode, timed_out=False)
    except subprocess.TimeoutExpired as exc:
        raw = exc.stdout or b""
        record.update(returncode=None, timed_out=True)
    Path(log).write_bytes(raw)
    text = raw.decode(errors="replace")
    record.update(seconds=round(time.monotonic()-started, 3), log_sha256=sha(log),
                  warnings=re.findall(r"^Warning:.*$", text, re.MULTILINE))
    save(str(log)+".command.json", record)
    return record, text


def image():
    from tools.reply_sequence import reply_sequence_program
    p = reply_sequence_program(clock_mhz=40)
    need(len(p.words) == 84, "qualified image length differs")
    return p


def tasks(labels):
    aborts = sorted({pc for name, pc in labels.items() if name.startswith("check_cs_")} |
                    {labels["last_bit"]})
    rows = [dict(name="index-write-sites", kind="guard", pc=0, steps=3)]
    rows += [dict(name=f"abort-pc-{pc:02d}", kind="abort", pc=pc, steps=16)
             for pc in aborts]
    rows += [dict(name="last-bit-abort", kind="last-abort", pc=labels["last_high"], steps=48),
             dict(name="last-bit-complete", kind="last-complete", pc=labels["last_high"], steps=48),
             dict(name="complete-high", kind="complete-high", pc=labels["thirty_two_high"], steps=48),
             dict(name="complete-low", kind="complete-low", pc=labels["thirty_two_low"], steps=48),
             dict(name="extra-clock", kind="extra", pc=labels["thirty_two_high"], steps=64),
             dict(name="start-zero", kind="restart", pc=0, steps=16)]
    return rows


def instrument(core, words, labels, task):
    kind, steps = task["kind"], task["steps"]
    guard = kind == "guard"
    initial_inputs = 6 if kind in ("guard", "abort", "restart") else (2 if kind in ("complete-high", "extra") else 0)
    rom = "\n".join(f"    program_memory[{i}] = 16'h{w:04x};" for i, w in enumerate(words))
    pc_init = "formal_initial_pc" if guard else str(task["pc"])
    scope = "formal_initial_index < 3" if kind not in ("restart", "guard") else "1'b1"
    expected = "((formal_initial_index < 2) ? formal_initial_index + 8'd1 : 8'd2)"
    completion = kind in ("last-complete", "complete-high", "complete-low")
    expected_rx = expected if completion else ("8'd0" if kind == "restart" else "formal_initial_index")
    if guard:
        property_body = f"""
        if (formal_seen && received != $past(received)) begin
            assert($past(pc) == 1 || $past(pc) == {labels['commit']+7});
            formal_changed <= 1;
        end
"""
        witness = "formal_changed"
    else:
        stable = "" if completion or kind == "restart" else "assert(received == formal_initial_index);"
        property_body = f"""
        if (formal_seen) begin
            assert(running && !paused && !done && !fault);
            {stable}
            if (received != $past(received)) formal_change_count <= formal_change_count + 1;
            assert(formal_change_count <= 1);
            if (formal_age == {steps-2}) begin
                assert(received == {expected_rx});
                assert(pc == {labels['wait_selected']});
                assert(directions == 0 && watchdog == 0);
                assert(formal_change_count == ((formal_initial_index == {expected_rx}) ? 0 : 1));
            end
        end
"""
        witness = f"formal_seen && formal_age == {steps-1} && received == {expected_rx} && pc == {labels['wait_selected']} && directions == 0"
    # Only formal instrumentation is appended; every execution statement above
    # it comes directly from the production core. The wrapper ties unused host
    # controls off, so synthesis can reduce the initialized fixed ROM.
    extra = f"""
    // Formal-only precondition: a fixed, fully loaded program at this checkpoint.
    (* anyconst *) reg [7:0] formal_initial_index;
    (* anyconst *) reg [7:0] formal_initial_pc;
    (* anyconst *) reg [7:0] formal_initial_accumulator;
    (* anyconst *) reg [7:0] formal_initial_shift, formal_initial_loop;
    (* anyconst *) reg [11:0] formal_initial_wait;
    (* anyconst *) reg [19:0] formal_initial_watchdog;
    (* anyconst *) reg [3:0] formal_initial_meta, formal_initial_sync;
    (* anyconst *) reg [3:0] formal_initial_pins, formal_initial_directions;
    (* anyconst *) reg formal_initial_running, formal_initial_paused;
    (* anyconst *) reg formal_initial_done, formal_initial_fault;
    (* keep *) reg [7:0] formal_age = 0;
    (* keep *) reg formal_seen = 0;
    (* keep *) reg formal_changed = 0;
    (* keep *) reg [3:0] formal_change_count = 0;
    initial begin
        assume({scope});
        {'' if guard else f'assume(formal_initial_pc < {len(words)});'}
{rom}
        program_valid = 128'h{((1<<len(words))-1):032x};
        pc = {pc_init};
        received = formal_initial_index;
        accumulator = formal_initial_accumulator;
        shift_register = {"formal_initial_shift" if guard else "8'h81"};
        loop_counter = {"formal_initial_loop" if guard else "8'd1"};
        wait_counter = {"formal_initial_wait" if guard else "0"};
        watchdog = {"formal_initial_watchdog" if guard else "20'd32768"};
        input_meta = {"formal_initial_meta" if guard else "4'd"+str(initial_inputs)};
        input_sync = {"formal_initial_sync" if guard else "4'd"+str(initial_inputs)};
        pins = {"formal_initial_pins" if guard else "1"};
        directions = {"formal_initial_directions" if guard else ("0" if kind == 'restart' else "1")};
        running = {"formal_initial_running" if guard else ("0" if kind == 'restart' else "1")};
        paused = {"formal_initial_paused" if guard else "0"};
        done = {"formal_initial_done" if guard else "0"};
        fault = {"formal_initial_fault" if guard else "0"};
    end
    always @(posedge clk) begin
        formal_age <= formal_age + 1;
        formal_seen <= 1;
{property_body}
    end
    (* keep *) wire formal_witness = {witness};
    (* keep *) wire [7:0] formal_expected_rx = {expected_rx};
"""
    # Yosys requires constant initialization assignments. Symbolic checkpoint
    # values are initial-state assumptions, leaving the real registers symbolic.
    extra = re.sub(r"^(        )(\w+) = (formal_initial_\w+);$",
                   r"\1assume(\2 == \3);", extra, flags=re.MULTILINE)
    need(core.count("endmodule") == 1, "core instrumentation anchor differs")
    model = core.replace("endmodule", extra + "\nendmodule")
    # Times are symbolic within separated ranges. Pins remain stable before and
    # after those events; these jobs are decision lemmas, not bus timing proofs.
    if kind == "guard":
        schedule = "(* anyseq *) reg [3:0] stimulus;"
    elif kind in ("abort", "restart"):
        schedule = "wire [3:0] stimulus = 6;"
    elif kind == "complete-high":
        schedule = "wire [3:0] stimulus = {1'b0, (age >= first), 1'b1, 1'b0};"
    elif kind in ("last-abort", "complete-low"):
        schedule = "wire [3:0] stimulus = {1'b0, (age >= first), 1'b0, 1'b0};"
    elif kind == "last-complete":
        schedule = "wire [3:0] stimulus = {1'b0, (age >= second), (age >= first), 1'b0};"
    else:
        schedule = "wire [3:0] stimulus = {1'b0, (age >= third), ((age < first) || (age >= second)), 1'b0};"
    wrapper = f"""
module proof(input clk);
    reg [7:0] age = 0;
    always @(posedge clk) age <= age + 1;
    (* anyconst *) reg [7:0] first, second, third;
    initial begin
        assume(first >= 4 && first <= 8);
        assume(second >= 20 && second <= 24);
        assume(third >= 36 && third <= 40);
    end
    {schedule}
    flex_core dut(.clk(clk), .rst_n(1'b1), .enable(1'b1),
        .program_write(1'b0), .program_address(7'd0), .program_data(16'd0),
        .clear_program(1'b0), .start({"age == 0" if kind == 'restart' else "1'b0"}), .stop(1'b0),
        .resume_execution(1'b0), .write_tx(1'b0), .write_pc(1'b0),
        .write_count(1'b0), .host_data(8'd0), .pin_inputs(stimulus));
endmodule
"""
    return model + wrapper


def prepare(out, yosys, iverilog, vvp):
    need(not out.exists(), "choose a new output directory; failed attempts are retained")
    need(sha(ROOT/CORE) == CORE_HASH, "production core identity differs")
    out.mkdir(parents=True)
    source = out/"source"
    for name in INPUTS:
        p = source/name; p.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(ROOT/name, p)
    p = image()
    save(out/"image.json", dict(words=p.words, labels=p.labels,
                              sha256=hashlib.sha256(b''.join(w.to_bytes(2,'little') for w in p.words)).hexdigest()))
    core = (source/CORE).read_text()
    jobs = tasks(p.labels)
    for name, base, address, word in (
        ("mutant-no-advance", "last-bit-complete", p.labels['commit']+5, 0x4400),
        ("mutant-abort-commits", "abort-pc-13", p.labels['byte0_bit'], p.words[p.labels['thirty_two_high']]),
        ("mutant-extra-commits", "extra-clock", p.labels['extra_clock']+1, 0x3000 | p.labels['commit'])):
        row = next(v.copy() for v in jobs if v['name']==base)
        row.update(name=name, mutation=dict(address=address, original=p.words[address], replacement=word))
        jobs.append(row)
    for row in jobs:
        d=out/"jobs"/row['name']; d.mkdir(parents=True)
        words=list(p.words)
        if 'mutation' in row: words[row['mutation']['address']]=row['mutation']['replacement']
        model=instrument(core,words,p.labels,row);(d/'model.v').write_text(model)
        (d/'instrumentation.diff').write_text(''.join(difflib.unified_diff(core.splitlines(True),model.splitlines(True),fromfile='production/flex_core.v',tofile='formal/model.v')))
        shown=' '.join('-show dut.'+n for n in ['formal_age','formal_initial_index','formal_initial_pc','formal_witness','formal_expected_rx','formal_change_count','pc','received','directions','watchdog','input_sync','instruction'])
        prelude='read_verilog -formal model.v\nprep -top proof -flatten\nasync2sync\nchformal -lower\nmemory_map\nopt\ncheck -assert\n'
        script=prelude+f"sat -seq {row['steps']} -set-init-def -set-def-inputs -set-assumes -prove-asserts {'-falsify' if 'mutation' in row else '-verify'} {shown} -dump_vcd counterexample.vcd -dump_json counterexample.json\n"
        (d/'prove.ys').write_text(script)
        cover_jobs = ([('restart-write','-set dut.formal_initial_pc 1'),('commit-write',f"-set dut.formal_initial_pc {p.labels['commit']+7}")]
                      if row['kind']=='guard' else [(f'index-{i}',f'-set dut.formal_initial_index {i}') for i in ([0,2,255] if row['kind']=='restart' else [0,1,2])])
        row['covers']=[]
        if 'mutation' not in row:
            for name, constraints in cover_jobs:
                script_name=f'cover-{name}.ys';row['covers'].append(dict(name=name,script=script_name))
                (d/script_name).write_text(prelude+f"sat -seq {row['steps']} -set-init-def -set-def-inputs -set-assumes {constraints} -set-at {row['steps']} dut.formal_witness 1 {shown} -dump_vcd witness-{name}.vcd -dump_json witness-{name}.json\n")
        row['inputs']={n:sha(d/n) for n in ['model.v','instrumentation.diff','prove.ys']+[v['script'] for v in row['covers']]}
    plan=dict(schema='buscraft-reply-decision-formal-v1',status='prepared',
              source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
              frozen_baseline=BASELINE,core_sha256=CORE_HASH,
              source_files={n:sha(source/n) for n in INPUTS},image_sha256=sha(out/'image.json'),jobs=jobs,
              tools={k:dict(path=str(Path(v).resolve()),sha256=sha(v)) for k,v in [('yosys',yosys),('iverilog',iverilog),('vvp',vvp)]},
              limits=['Conditional internal-checkpoint lemmas on the actual fixed-program core.',
                      'No theorem that every arbitrary external pin history reaches those checkpoints correctly.',
                      'Program loading is a formal precondition, exercised separately by a core-port RTL witness.',
                      'No serial loader, top-level routing, peer-engine proof, SDF, CDC, analog or silicon claim.'])
    save(out/'plan.json',plan)
    print(json.dumps(dict(status='prepared',jobs=len(jobs),output=str(out))))


def run(out):
    plan=json.loads((out/'plan.json').read_text())
    need(plan['status']=='prepared' and not (out/'result.json').exists(),'prepared, unexecuted attempt required')
    need(all(sha(out/'source'/n)==h for n,h in plan['source_files'].items()),'source snapshot changed')
    need(sha(out/'image.json')==plan['image_sha256'],'program image changed')
    need(all(sha(v['path'])==v['sha256'] for v in plan['tools'].values()),'tool identity changed')
    result=dict(schema=plan['schema'],status='running',plan_sha256=sha(out/'plan.json'),jobs=[],limits=plan['limits'])
    save(out/'result.json',result)
    try:
        for row in plan['jobs']:
            d=out/'jobs'/row['name']
            need(all(sha(d/n)==h for n,h in row['inputs'].items()),'job inputs changed')
            rec,log=command([plan['tools']['yosys']['path'],'-Q','-T','-s','prove.ys'],d,d/'prove.log')
            marker='SAT proof finished - model found: FAIL!' if 'mutation' in row else 'SAT proof finished - no model found: SUCCESS!'
            passed=rec['returncode']==0 and not rec['timed_out'] and marker in log
            job=dict(name=row['name'],status='passed' if passed else 'failed',proof=rec,expected_marker=marker)
            if 'mutation' in row:
                job['mutation']=row['mutation']
                if passed:
                    need((d/'counterexample.vcd').is_file() and (d/'counterexample.json').is_file(),'missing mutation counterexample')
                    job['counterexample_sha256']={n:sha(d/n) for n in ['counterexample.vcd','counterexample.json']}
            elif passed:
                job['covers']=[]
                for c in row['covers']:
                    rec,log=command([plan['tools']['yosys']['path'],'-Q','-T','-s',c['script']],d,d/(c['name']+'.log'))
                    covered=rec['returncode']==0 and not rec['timed_out'] and 'SAT solving finished - model found:' in log
                    cover=dict(name=c['name'],command=rec,reachable_witness=covered)
                    if covered:
                        names=[f"witness-{c['name']}.{ext}" for ext in ['vcd','json']]
                        need(all((d/n).is_file() for n in names),'missing reachable witness')
                        cover['witness_sha256']={n:sha(d/n) for n in names}
                    else:job['status']='failed'
                    job['covers'].append(cover)
            result['jobs'].append(job);save(out/'result.json',result)
            need(job['status']=='passed','formal job failed: '+row['name'])
        result['public_witness']=public_witness(out,plan)
        need(result['public_witness']['status']=='passed','core-port witness failed')
        result['status']='passed'
    except Exception as exc:
        result.update(status='failed',error=repr(exc));raise
    finally:save(out/'result.json',result)
    print(json.dumps(dict(status=result['status'],jobs=len(result['jobs']))))


def audit_public(directory, words):
    with (directory/'public-edges.csv').open() as f:
        rows=[{k:int(v) for k,v in r.items()} for r in csv.DictReader(f)]
    with (directory/'public-events.csv').open() as f:
        events=[{k:v if k=='event' else int(v) for k,v in r.items()} for r in csv.DictReader(f)]
    need(len(rows)>80000,'public witness is incomplete')
    need([r['cycle'] for r in rows]==list(range(1,len(rows)+1)),'missing public clock row')
    need(all(b['time_ps']-a['time_ps']==25000 for a,b in zip(rows,rows[1:])),'actual core period differs')
    need([(r['program_address'],r['program_data']) for r in rows if r['program_write']]==list(enumerate(words)),
         'public upload bytes differ')
    need(sum(r['start'] for r in rows)==2 and not any(r['stop'] for r in rows),'START/STOP inventory differs')
    begin=[r for r in events if r['event']=='begin'];end=[r for r in events if r['event']=='end']
    bits=[31,0,32,33,32,32,32];indices=[0,0,0,1,1,2,0];after=[0,0,1,1,2,2,1]
    need([r['bits'] for r in begin]==bits and len(end)==len(bits),'transaction inventory differs')
    literal=[0x01941400,0x01951401,0xff5c1400]
    checks=[]
    for n,(a,b) in enumerate(zip(begin,end)):
        need(a['frame']==b['frame']==n and a['index']==indices[n] and b['index']==after[n], 'checkpoint event differs')
        part=[r for r in rows if a['time_ps'] < r['time_ps'] <= b['time_ps']]
        need(part and not any(r['program_write'] or r['start'] or r['stop'] for r in part),'host intervention inside transaction')
        rises=[(prev,cur) for prev,cur in zip(part,part[1:]) if not prev['input']&2 and cur['input']&2]
        need(len(rises)==bits[n],'independent SCLK edge count differs')
        need(all(cur['input']&4==0 for _,cur in rises),'SCLK rise outside selection')
        value=0
        for prev,cur in rises[:32]:
            need(prev['directions']&1==1 and cur['directions']&1==1,'sensor output not enabled at sampling')
            value=value*2+(prev['pins']&1)
        expected=literal[indices[n]]>>(32-min(bits[n],32))
        need(value==expected,'public reply bits differ')
        deselect=next(r['time_ps'] for r in part if r['input']&4)
        need(all(r['received']==indices[n] for r in part if r['time_ps']<deselect),'index changed before deselection')
        changed=sum(a['received']!=b['received'] for a,b in zip(part,part[1:]))
        need(changed==int(indices[n]!=after[n]),'index changed wrong number of times')
        release=next(r['time_ps'] for r in part if r['time_ps']>=deselect and r['directions']==0)
        need(release-deselect<=400000,'output release exceeds documented bound')
        need(part[-1]['received']==after[n] and part[-1]['pc']==6 and part[-1]['watchdog']==0,'transaction did not finish in released wait state')
        checks.append(dict(frame=n,bits=bits[n],initial_index=indices[n],final_index=after[n],
                           output_hex=f'{value:08x}',index_changes=changed,release_ps=release-deselect))
    restart=next(e for e in events if e['event']=='restart')
    before=[r for r in rows if r['time_ps']<restart['time_ps']][-1]
    need(before['received']==2 and before['fault']==1 and before['running']==0 and before['directions']==0,
         'restart was not reached through watchdog expiry with index two retained')
    starts=[i for i,r in enumerate(rows) if r['start']]
    need(rows[starts[1]]['received']==0 and rows[starts[1]]['running']==1 and rows[starts[1]]['fault']==0,
         'public START failed to reset index')
    abort_pcs=[13,15,18,28,30,33,39,41,44,52,54,57,61,63]
    observed={str(pc):sorted({r['received'] for r in rows if r['running'] and r['pc']==pc}) for pc in abort_pcs+[66,69,72]}
    need(all(set([0,1,2])<=set(observed[str(pc)]) for pc in abort_pcs+[66,69]),'required checkpoint/index not publicly reached')
    need(1 in observed['72'],'extra-clock state not reached')
    return dict(clock_rows=len(rows),clock_period_ps=25000,transactions=checks,
                checkpoint_indices=observed,public_upload_words=len(words),start_count=2,
                limits='One directed core-port witness; not a universal reachability proof.')


def public_witness(out,plan):
    d=out/'public-witness';d.mkdir()
    p=json.loads((out/'image.json').read_text())
    (d/'program.hex').write_text(''.join(f'{v:04x}\n' for v in p['words']))
    source=out/'source'
    result=dict(status='failed')
    compile_rec,log=command([plan['tools']['iverilog']['path'],'-g2012','-s','public_witness','-o','simulation.vvp',
                             source/CORE,source/'experiments/reply_sequence_formal/public_witness.v'],d,d/'compile.log')
    result['compile']=compile_rec
    if compile_rec['returncode']==0:
        rec,log=command([plan['tools']['vvp']['path'],'simulation.vvp'],d,d/'simulation.log')
        result['simulation']=rec
        if rec['returncode']==0 and 'PUBLIC_REPLY_WITNESS_PASS' in log:
            try:
                result['audit']=audit_public(d,p['words']);result['status']='passed'
            except Exception as exc:result['audit_error']=repr(exc)
    result['files']={p.name:sha(p) for p in d.iterdir() if p.is_file()}
    save(d/'result.json',result)
    return result


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('action',choices=['prepare','run']);ap.add_argument('--output',type=Path,required=True)
    for name in ['yosys','iverilog','vvp']:ap.add_argument('--'+name,type=Path)
    a=ap.parse_args();out=a.output.resolve()
    if a.action=='prepare':
        need(all(getattr(a,n) for n in ['yosys','iverilog','vvp']),'provide all three local tool paths')
        prepare(out,a.yosys,a.iverilog,a.vvp)
    else:run(out)


if __name__=='__main__':main()
