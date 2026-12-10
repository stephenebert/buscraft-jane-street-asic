#!/usr/bin/env python3
"""Render the separately executed Linux/bring-up evidence and release entrance.

Numbers come from hash-checked child reports. This renderer does not execute or
certify a physical bench; each fixture keeps its own boundary in the page.
"""
import argparse
import hashlib
import html
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_text())


def safe_child(directory, name):
    path = directory / name
    require(not Path(name).is_absolute() and path.resolve().is_relative_to(directory.resolve()),
            'Report path escapes the chapter')
    require(path.is_file() and not path.is_symlink(), 'Missing regular report: ' + name)
    return path


def href(path, directory):
    return html.escape(os.path.relpath(path, directory), quote=True)


STYLE = '''
:root{color-scheme:light}*{box-sizing:border-box}body{margin:0;background:#f3f5f3;color:#172f31;font:17px/1.6 system-ui,sans-serif}main{max-width:1120px;margin:auto;padding:44px 24px 70px}h1{font-size:clamp(2.1rem,5vw,3.6rem);line-height:1.08;max-width:900px;letter-spacing:-.035em}h2{line-height:1.2;margin-top:0}h3{line-height:1.35}a{color:#076a64}.eyebrow,.small{font-size:.84rem;color:#496061}.eyebrow{letter-spacing:.08em;font-weight:700}.hero{padding-bottom:24px}.lead{max-width:840px;font-size:1.18rem}.button{display:inline-block;padding:12px 20px;background:#076a64;color:white;border-radius:8px;text-decoration:none;font-weight:700;margin:4px 8px 4px 0}.secondary{background:#e3eae6;color:#076a64}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:16px}.card{background:white;padding:22px;border:1px solid #d9e2de;border-radius:10px}.card h3{margin:0 0 10px;font-size:1.08rem}.card p:last-child{margin-bottom:0}.number{font-size:2.1rem;font-weight:750;line-height:1.15}.stat p{margin:8px 0 0}.label{font-size:.82rem;font-weight:700;letter-spacing:.04em;text-transform:uppercase}section{border-top:1px solid #bccfca;padding:30px 0}.limits{background:#e8eeeb;border:1px solid #d0dcd5;padding:24px;border-radius:10px}.table-wrap{overflow:auto}table{border-collapse:collapse;width:100%;font-size:.94rem}th,td{text-align:left;vertical-align:top;padding:14px 12px;border-bottom:1px solid #cfdbd4}th{font-size:.8rem;text-transform:uppercase;letter-spacing:.04em;background:#e8eeeb}.chip{display:inline-block;border:1px solid #b3c6be;border-radius:20px;padding:3px 10px;font-size:.8rem}code{font-size:.88em;overflow-wrap:anywhere}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#163d3b;color:#f0f5f2;padding:18px;border-radius:8px;font-size:.88rem}details{margin-top:18px}summary{cursor:pointer;font-weight:650}li{margin:7px 0}.lane{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}.lane .card{border-top:4px solid #076a64}.arrow{font-weight:700;color:#076a64}.muted{color:#496061}.check{color:#076a64;font-weight:700}.notice{border-left:4px solid #ab762c;padding:12px 18px;background:#faf2e4}.footer{margin-top:24px;font-size:.82rem;color:#496061}:focus-visible{outline:3px solid #bb7000;outline-offset:4px}@media(max-width:650px){main{padding:28px 18px}.lane{grid-template-columns:1fr}th,td{padding:10px 8px}.button{display:block;text-align:center}}
'''


def shell(title, body):
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>' + html.escape(title) + '</title><style>' + STYLE + '</style>'
            '</head><body><main>' + body + '</main></body></html>')


def generate(directory, source_root=ROOT, historical_preview=False, raw_build_root=None):
    """Read the completed runner report; write only its HTML presentation."""
    directory, source_root = Path(directory).resolve(), Path(source_root).resolve()
    report_path = directory / 'report.json'
    report = load(report_path)
    require(report.get('schema') == 'linux-release-reproduction-v1' and report.get('status') == 'passed',
            'Linux reproduction is not complete')
    require(bool(report.get('historical_preview', False)) == historical_preview,
            'Historical layout evidence requires the explicit preview mode')
    expected = {
        'linux': 'linux/audit.json', 'profile': 'physical-profile/audit.json',
        'module': 'host-module/report.json', 'host': 'host-bridge/report.json',
        'continuous': 'continuous/audit.json', 'loader': 'loader/audit.json',
        'envelope': 'board-envelope/audit-v2.json',
    }
    children = {}
    for name, relative in expected.items():
        path = safe_child(directory, relative)
        require(report['child_reports'].get(relative) == sha(path), 'Child report hash differs: ' + relative)
        children[name] = load(path)
        require(children[name].get('status') in ('passed', 'pass'), 'Child did not pass: ' + relative)
    for relative, digest in report['child_reports'].items():
        require(sha(safe_child(directory, relative)) == digest, 'Child report differs: ' + relative)
    linux, profile, module, host, continuous, loader, envelope = (children[k] for k in expected)
    require(len(linux['cases']) == 9 and len(profile['cases']) == 3, 'Incomplete Linux matrices')
    require(all(value is True for value in module['checks'].values()), 'Host module check failed')
    require(host['physical_execution'] is False and host['target_pi_kernel_binary_qualified'] is False,
            'Unsupported physical-host claim')
    variant_names = {'old': 'Before the fixes', 'race_fix': 'Race fix only', 'complete_fix': 'Both upstream fixes'}
    rows = []
    for variant in ('old', 'race_fix', 'complete_fix'):
        cases = [c for c in profile['cases'] if c['variant'] == variant]
        require(len(cases) == 1, 'Missing or duplicate physical-profile driver')
        case = cases[0]
        require(case['iodir'] == 0x7f7f and case['olat'] == 0 and case['iocon'] == 8,
                'Displayed pin profile differs')
        read = 'Completes' if case['post_read_done'] else 'Blocked at the driver mutex'
        rows.append('<tr><td>' + variant_names[variant] + '</td><td>' + str(case['events'])
                    + '</td><td>' + read + '</td><td>' + str(case['parent_irqs']) + '</td></tr>')
    intervals = int(continuous['continuous_intervals_checked'])
    delayed_edges = int(continuous['delayed_host_clock_edges'])
    require(delayed_edges >= 1_200_000, 'Missing continuous-clock delayed-host control')
    require(envelope['rtl_routed_traces_identical'] is True, 'Routed trace comparison failed')
    report_links = []
    for relative in report['child_reports']:
        report_links.append('<li><a href="' + html.escape(relative, quote=True) + '">' + html.escape(relative) + '</a></li>')
    raw_links = []
    for name, row in report.get('reports', {}).items():
        relative = row['path']
        relative_path = Path(relative)
        require(not relative_path.is_absolute() and '..' not in relative_path.parts,
                'Raw report path escapes source')
        if raw_build_root is not None:
            require(relative_path.parts[0] == 'build', 'Raw report is outside build evidence')
            raw = Path(raw_build_root).resolve().joinpath(*relative_path.parts[1:])
        else:
            raw = source_root / relative_path
        require(raw.is_file() and sha(raw) == row['sha256'], 'Raw report differs: ' + name)
        require(load(raw) == row['summary'], 'Displayed child summary differs: ' + name)
        raw_links.append('<li><a href="' + href(raw, directory) + '">' + html.escape(name.replace('_', ' ')) + '</a></li>')
    preview = '<p class="notice"><strong>Layout preview using historical evidence.</strong> This page is not a fresh release result.</p>' if historical_preview else ''
    timing_ns = ', '.join(f'{v / 1000:.3f}' for v in continuous['event_latency_ps'])
    body = f'''<header class="hero"><p class="eyebrow">LINUX &amp; CHIP BRING-UP, SEPARATE DIGITAL TESTS</p>
<h1>From a driver bug<br>to a concrete bench plan.</h1>
{preview}<p class="lead">A complete Linux driver sees the ASIC-generated event through a modeled MCP23017. Separate checks exercise the host adapter, board loader and a continuously running chip clock.</p>
<p class="notice"><strong>No physical bench has run.</strong> These fixtures address different integration risks. They do not form one end-to-end simulation of a Raspberry Pi, USB, RP2350 and manufactured ASIC.</p>
<a class="button" href="#driver">See the real-kernel result ↓</a><a class="button secondary" href="report.json">Read the reproduction report</a></header>
<div class="grid">
<article class="card stat"><span class="label">Complete Linux</span><p class="number">{len(linux['cases'])} + {len(profile['cases'])} boots</p><p>Original matrix and corrected physical pin profile.</p></article>
<article class="card stat"><span class="label">Host adapter</span><p class="number">{len(module['checks'])} checks</p><p>Real kernel module, virtual GPIO and level interrupt.</p></article>
<article class="card stat"><span class="label">Clock continuity</span><p class="number">{delayed_edges:,} edges</p><p>Clock keeps running during the deliberate 60 ms delay.</p></article>
</div>
<section id="driver"><h2>The same late event separates three real driver versions</h2>
<p>The complete ARM64 Linux kernel runs the authentic MCP driver, regmap, interrupt threads and GPIO application. The physical pin profile sets the MCP's output-only GPIO7 and GPIO15 to output-low: <code>IODIR=0x7f7f</code>, <code>OLAT=0</code>, <code>IOCON=0x08</code>.</p>
<div class="table-wrap"><table><thead><tr><th>Driver</th><th>Rising notifications</th><th>Subsequent input read</th><th>Parent IRQs</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<p>The original driver loses the late event. The intermediate fix also leaves a mutex locked. The complete fix delivers the event and permits the later read. The historical faulty versions run only in disposable guests.</p>
<ul>
  <li><a href="physical-profile/audit.json">Independent pin-profile audit</a></li>
  <li><a href="linux/audit.json">Nine-case original Linux matrix</a></li>
</ul>
<p class="small">Linux/socket waiting does not advance the RTL clock in these fixtures. These results establish driver behavior and pin configuration, not real-time scheduling on a Pi.</p></section>
<section><h2>The proposed physical path</h2><div class="lane">
<article class="card"><span class="chip">Raspberry Pi 4</span><h3>Linux driver + host adapter</h3><p>Native I2C on GPIO2/3. Shared parent IRQ on GPIO17. GPIO27 supplies the second source through its own AND-gate input.</p><p class="arrow">USB ARM / result receipts →</p></article>
<article class="card"><span class="chip">ETR board family / RP2350</span><h3>Board controller</h3><p>Owns project selection, reset, loader and 20 MHz PWM. Latches the stimulus locally instead of waiting for a later USB poll.</p><p class="arrow">Public loader + continuous clock →</p></article>
<article class="card"><span class="chip">Programmable ASIC</span><h3>64-word trigger</h3><p>Observes SDA/SCL on P0/P1 and drives GPA0 through P2 during the selected INTFB window. The MCP supplies the actual I2C replies.</p><p class="arrow">MCP INTA → separate AND input → Pi</p></article>
</div><p class="small">Deselection powers the project down. Reset and reload after reselection; a powered RTL enable test does not establish physical state retention.</p><p class="small">This diagram describes planned wiring. The October 9 organizer FAQ confirms the ETR family and 3.3 V board I/O; the exact delivered board and breakout revision, shuttle mapping and characterized CMOS5L pad limits still need qualification. The two push-pull interrupt sources must have separate gate inputs. No physical setup has been tested.</p></section>
<section><h2>Each fixture closes a different gap</h2><div class="table-wrap"><table><thead><tr><th>Fixture</th><th>Fresh evidence in this run</th><th>Boundary</th></tr></thead><tbody>
<tr><td><a href="host-module/report.json">Host module</a></td><td>{len(module['checks'])} checks cover valid, late, stale and duplicate requests, exclusive ownership, source release, cancellation and close.</td><td>Actual module inside Linux; virtual GPIO/IRQ. No Pi registers, MCP, USB or ASIC.</td></tr>
<tr><td><a href="host-bridge/report.json">Pi overlay and host</a></td><td>The overlay applies to a pinned Pi 4 device tree. Compiled C/Python layouts and host preflight/transcript checks agree.</td><td>Compile and injected transcript checks. The installed Pi kernel remains unqualified.</td></tr>
<tr><td><a href="continuous/audit.json">Continuous board controller</a></td><td>{continuous['loaded_images']} exact uploads, {continuous['public_pin_event_count']} public P2 edges, {intervals:,} clocked intervals checked. Observed edge delays: {timing_ns} ns.</td><td>CPython and an SDK-shaped adapter coupled to real RTL. No MicroPython VM, RP2350 or analog model.</td></tr>
<tr><td><a href="loader/audit.json">Manual loader</a></td><td>{loader['actual_acknowledged_commands']} acknowledged commands; upload, replacement, stopped-clock reset and refusal controls.</td><td>Public-pin RTL execution with reviewed SDK API shapes and types, not a physical demo board.</td></tr>
<tr><td><a href="board-envelope/audit-v2.json">Delay envelope</a></td><td>{envelope['cases_executed']} executions: {envelope['positive_cases_accepted']} accepted and {envelope['expected_rejection_cases']} expected electrical rejections. RTL and routed traces agree.</td><td>Parameterized wire delays and functional cell models. No SDF, Pi I2C waveform or measured pad thresholds.</td></tr>
</tbody></table></div></section>
<section><h2>Reject a missed deadline before calling it a driver failure</h2><p>The host's 20 ms lease starts before it sends ARM. The kernel rechecks the absolute deadline immediately before asserting the other interrupt source. The board independently samples for P2 before 50 ms; the existing program's watchdog expires at 52.416 ms at 20 MHz.</p>
<p>The deliberate 60 ms delay keeps the clock running for {delayed_edges:,} edges and produces a real RTL watchdog expiry. A late or missing stimulus invalidates the attempt. The controller preserves a timely event receipt even when a later status query occurs after the watchdog.</p>
<p><strong>This detects and rejects unsuccessful attempts.</strong> It does not guarantee Linux or USB scheduling latency. A physical trial must record SDA, SCL and P2 to establish the event's actual bit position.</p></section>
<section class="limits"><h2>What still needs hardware confirmation</h2><ul><li>The exact delivered ETR board/breakout revision, shuttle mapping, project identifier and characterized CMOS5L pad limits.</li><li>A build against the exact installed Pi kernel and verification of its effective pin and IRQ configuration.</li><li>Measured supply levels, pin ownership, project clock, effective pull-ups and I2C waveforms on the assembled bench.</li></ul><p>No manufactured chip, analog signoff, human workflow preference or selection outcome is established here.</p></section>
<section><h2>Inspect or reproduce</h2><p><a href="report.json">Complete reproduction receipt</a> binds the source and child evidence. The consolidated release's top-level instructions rebuild the pinned dependencies and Linux kernel, then rerun the experiments.</p>
<details><summary>Copied audit entry points</summary><ul>{''.join(report_links)}</ul></details>
<details><summary>Original reports beside raw evidence</summary><ul>{''.join(raw_links)}</ul></details>
<p class="footer">Source and observations retain their exact identities. The earlier nine-chapter reviewer demonstration remains intact. This page summarizes separate executions without extending their claims.</p></section>'''
    target = directory / 'index.html'
    target.write_text(shell('Linux and chip bring-up, Protocol emulator ASIC', body))
    return {'path': str(target), 'sha256': sha(target), 'report_sha256': sha(report_path),
            'renderer_sha256': sha(Path(__file__)), 'historical_layout_preview': historical_preview}


def reprogrammability_section(report, chapter_root, directory):
    """Present the accepted chapter summaries without broadening their scope."""
    demos = report['demos']
    require({'uart', 'spi', 'eeprom', 'mcp23017', 'repair_routed'} <= set(demos),
            'Missing reprogrammability chapters')
    repair = demos['repair_routed']
    require(repair['status'] == 'passed' and repair['rtl_routed_traces_identical'] is True
            and repair['physical_binding']['sdf_annotated'] is False,
            'Routed repair evidence differs')
    rows = []
    for variant, label in (('original_control', 'Original, 61 words'), ('repaired', 'Repair, 64 words')):
        values = []
        for implementation in ('rtl', 'routed'):
            cases = repair['cases'][variant + '-' + implementation]
            values.append(f"{sum(c['status'] == 'qualified' for c in cases)} / {len(cases)}")
        rows.append('<tr><td>' + label + '</td><td>' + values[0] + '</td><td>' + values[1] + '</td></tr>')
    comparisons = repair['trace_comparisons']
    require(all(c['byte_identical'] is True for c in comparisons), 'Routed trace comparison differs')
    paths = {name: href(Path(chapter_root) / name / 'index.html', directory)
             for name in ('uart', 'spi', 'eeprom', 'mcp23017', 'repair-routed')}
    binding = href(Path(chapter_root) / 'current-physical-binding.json', directory)
    return f'''<section id="reprogramming"><h2>Change the program. Keep the circuit.</h2>
<p>One writable 64 × 16 instruction store and four protocol pins serve different jobs. Stop execution, keep the core clock running for loader handshakes, download a program through the public host interface, then start it. No RTL edit or new layout is needed.</p>
<div class="table-wrap"><table><thead><tr><th>Downloaded program</th><th>Job</th><th>Evidence and scope</th></tr></thead><tbody>
<tr><td><a href="{paths['uart']}">UART, 16 words</a></td><td>Receive one 3-Mbaud 8N1 command, reject malformed frames and read the byte back.</td><td>RTL and separate model; isolated frames, not buffered streaming.</td></tr>
<tr><td><a href="{paths['spi']}">SPI, 28 words</a></td><td>Capture a mode-0 command and reply under the declared peer timing contract.</td><td>RTL, independent pins and bounded timing analysis. Other SPI modes are not demonstrated.</td></tr>
<tr><td><a href="{paths['eeprom']}">Bounded I2C, 58 words</a></td><td>Hold before ACK/NACK and continue with the selected EEPROM interpretation.</td><td>RTL and historical Zephyr helpers. The host supplies framing and device models.</td></tr>
<tr><td><a href="{paths['mcp23017']}">Interrupt breakpoint, 63 words</a></td><td>Inspect a read whose identical reply can have different interrupt effects.</td><td>RTL and historical Linux excerpts; models and comparison run on the host.</td></tr>
<tr><td><a href="{paths['repair-routed']}">Autonomous trigger, 61 → 64 words</a></td><td>Generate an input at a selected I2C edge; repair a false trigger after a short read.</td><td>Both firmware images on RTL and the exact same routed netlist; functional cells without SDF.</td></tr>
</tbody></table></div>
<p class="small">These are separately loaded programs on the same production RTL, not concurrent protocol engines or a physical demonstration of switching between them. The routed replay below concerns the two trigger images; it does not establish routed coverage for every protocol above.</p>
<h3>Our own failure makes the value of writable firmware visible</h3>
<p>The original trigger counted clock edges across a one-byte NACK/STOP. Unrelated traffic could then cause a false event. The repair checks the NACK and searches for a new START, using all 64 words.</p>
<div class="table-wrap"><table><thead><tr><th>Loaded image</th><th>RTL histories qualifying</th><th>Routed histories qualifying</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<p>All {len(comparisons)} corresponding public-pin trace pairs match byte for byte, including the original failures. <a href="{paths['repair-routed']}">Inspect the firmware, raw traces and independent audit →</a></p>
<p class="small"><a href="{binding}">Physical-input binding</a> connects the unchanged design to the retained physical build. New protocols must still fit the instruction, pin and timing limits. No silicon, pad timing or board interoperability has been measured.</p></section>'''


def generate_landing(directory, legacy_report, linux_report, revision):
    directory = Path(directory).resolve()
    legacy_report, linux_report = Path(legacy_report).resolve(), Path(linux_report).resolve()
    for report in (legacy_report, linux_report):
        require(report.is_relative_to(directory), 'Landing links must stay inside release')
        require(report.is_file() and report.with_name('index.html').is_file(), 'Missing completed chapter')
    legacy, linux = load(legacy_report), load(linux_report)
    require(legacy.get('schema') == 'protocol-reviewer-v7' and legacy.get('status') == 'complete', 'Incomplete original nine chapters')
    require(linux.get('schema') == 'linux-release-reproduction-v1' and linux.get('status') == 'passed', 'Incomplete Linux supplement')
    require(legacy['revision'] == revision, 'Original reviewer source revision differs')
    require(linux.get('source_commit') == revision, 'Linux reviewer source revision differs')
    require(not linux.get('historical_preview', False), 'Historical preview is not a completed release')
    require(len(legacy['demos']) == 9, 'Original reviewer chapters missing')
    reprogramming = reprogrammability_section(legacy, legacy_report.parent, directory)
    body = f'''<header class="hero"><p class="eyebrow">PROGRAMMABLE PROTOCOL ASIC, PRIVATE REVIEWER RELEASE, {html.escape(revision[:12])}</p>
<h1>One circuit.<br>Different protocols.<br>New behavior from firmware.</h1>
<p class="lead">Download UART, SPI, bounded I2C or a debugging program into the same 64-word timing core. Then inspect a practical repair: new instructions fix our trigger on the unchanged routed circuit.</p>
<a class="button" href="#reprogramming">See the downloaded programs ↓</a>
<a class="button secondary" href="{href(legacy_report.with_name('index.html'), directory)}">Play the driver demonstration →</a>
<a class="button secondary" href="{href(linux_report.with_name('index.html'), directory)}">Inspect Linux and bring-up evidence →</a>
<p class="small">Local digital evidence. No board or manufactured silicon has been measured.</p></header>
{reprogramming}
<div class="grid"><article class="card"><span class="label">1. Application and chip</span><h2>Why this tool exists</h2><p>A register read can return an ordinary byte while consuming an interrupt. Inspect that behavior, then qualify a downloaded trigger and replay its repaired program on the exact mapped circuit.</p><p>The original nine chapters and 108-second recorded walkthrough are preserved.</p><a href="{href(legacy_report, directory)}">Nine-chapter report</a></article>
<article class="card"><span class="label">2. Linux and integration</span><h2>What the complete driver does</h2><p>Authentic drivers execute in Linux with real IRQ threads and a userspace GPIO application. Separate tests exercise the host adapter, board controller, free-running clock and modeled wire delays.</p><p>Their boundaries remain explicit; no single physical Pi/USB/RP2350/ASIC system is claimed.</p><a href="{href(linux_report, directory)}">Linux reproduction report</a></article></div>
<section><h2>What makes fabrication worth considering</h2><p>The contribution is a programmable timing instrument with concrete driver examples and inspectable implementation evidence. The release includes a corrected 64-word trigger, independently decoded pin records, deliberately failing controls and a proposed bench setup with explicit ownership and deadline handling.</p><p>Capable ordinary tools matched the demonstrated outcomes. This evidence supports the implementation and its practical scope; it does not establish universal uniqueness, faster debugging or superiority over competing projects.</p></section>
<section><h2>Reproduce the exact release</h2><p>Start from the full-history source bundle and commit named in the release receipt. On the supported Apple-silicon macOS host with local Docker, run:</p><pre>./demo/submission/run.sh --fresh-runtime</pre><p>The wrapper rebuilds the pinned dependencies, starts clean source checkouts and reruns both evidence groups. Consult the accompanying release instructions for network requirements, output identities and retained upstream licenses.</p></section>
<section class="limits"><h2>Ready for review; physical confirmation remains open</h2><p>The October 9 organizer FAQ confirms the ETR board family and 3.3 V board I/O. Before attaching hardware, qualify the exact delivered board and breakout, shuttle mapping and CMOS5L pad limits; build for the installed Pi kernel and measure the assembled interface. Deselection powers the project down: reset and reload after reselection. Digital simulation cannot guarantee a manufactured part.</p></section>
<p class="footer">Source commit <code>{html.escape(revision)}</code>. Public release and competition submission require separate authorization.</p>'''
    path = directory / 'index.html'
    path.write_text(shell('Consolidated reviewer release, Protocol emulator ASIC', body))
    return {'path': str(path), 'sha256': sha(path), 'renderer_sha256': sha(Path(__file__))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    chapter = sub.add_parser('chapter')
    chapter.add_argument('--directory', type=Path, required=True)
    chapter.add_argument('--source-root', type=Path, default=ROOT)
    chapter.add_argument('--raw-build-root', type=Path)
    chapter.add_argument('--historical-preview', action='store_true')
    landing = sub.add_parser('landing')
    landing.add_argument('--directory', type=Path, required=True)
    landing.add_argument('--legacy-report', type=Path, required=True)
    landing.add_argument('--linux-report', type=Path, required=True)
    landing.add_argument('--revision', required=True)
    args = parser.parse_args()
    if args.mode == 'chapter':
        receipt = generate(args.directory, args.source_root, args.historical_preview, args.raw_build_root)
    else:
        receipt = generate_landing(args.directory, args.legacy_report, args.linux_report, args.revision)
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
