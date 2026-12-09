"""Interactive adapter around the existing public-pin EEPROM experiment.

The two arm labels differ only in default stop predicate. Generic response
callbacks retain the same observations, choices and freshness checks. File
commands are handled while the simulator is suspended; an explicit advance
command is needed to model elapsed device clocks during a decision.
"""

import json
import os
from pathlib import Path
import subprocess
import time

import cocotb

from experiments.eeprom_breakpoint import StaleProposalError, firmware
from test_eeprom_breakpoint import (
    CLOCKS_PER_MS, Experiment, helper_reply, helper_request, plain,
)
from test_programmable_output import Pins
from tools.live_eeprom_session import write_json


class LiveAbort(Exception):
    pass


class InteractiveExperiment(Experiment):
    def __init__(self, pins, program, spec, output, config):
        super().__init__(pins, program, spec)
        self.output, self.config = output, config
        self.command_count = self.pause_count = self.response_count = 0
        self.stopped_once = False
        self.seen_commands = set()
        self.ipc = []
        self.events = []
        self.deadline = time.monotonic() + config["timeout_seconds"]

    def event(self, kind, **values):
        record = dict(index=len(self.events), event=kind, cycle=self.pins.cycles, **values)
        self.events.append(record)
        with (self.output / "events.jsonl").open("a") as stream:
            stream.write(json.dumps(plain(record)) + "\n")

    def observation(self, proposal):
        return dict(cycle=self.pins.cycles, response_index=self.response_count,
                    proposal=plain(proposal), states=plain(self.session.states(self.pins.cycles)),
                    history=plain(self.session.history), selected=self.session.selected,
                    wire=plain(self.observer.segments), driver_ipc=plain(self.ipc),
                    resolved_pins=self.pins.resolved_pins() & 3,
                    target_enable=self.pins.direction & 3,
                    target_output=self.pins.protocol_output & 3,
                    wire_violations=plain(self.observer.violations),
                    simulated_time_note="Wall time does not advance this cycle counter.")

    def should_pause(self, proposal):
        hold = self.config["hold"]
        if hold == "all":
            return True
        if hold == "index":
            return self.response_count == self.config["hold_index"]
        if self.stopped_once:
            return False
        if hold == "disagreement":
            return proposal.divergent
        if hold == "first_address_after_write":
            # Ordinary generic before-response callback, expressed in terms of
            # the same driver request and device state available to either arm.
            return (self.controller.request["op"] == "write_read" and proposal.kind == "ack"
                    and any(state.phase == "address" for _, state in self.session.states()))
        return False

    def state(self, status, proposal=None, **values):
        record = dict(status=status, cycle=self.pins.cycles, command_count=self.command_count,
                      pause_count=self.pause_count, **values)
        if proposal is not None:
            record["observation"] = self.observation(proposal)
        write_json(self.output / "state.json", record)
        return record

    async def choose(self, proposal):
        self.pause_count += 1
        self.stopped_once = True
        superseded = set()
        refreshes = []
        self.event("paused", observation=self.observation(proposal))
        self.state("paused", proposal)
        while True:
            if time.monotonic() > self.deadline:
                raise TimeoutError("Interactive session exceeded its declared wall-clock bound")
            paths = sorted((self.output / "commands").glob("*.json"))
            unseen = [p for p in paths if p.name not in self.seen_commands]
            if not unseen:
                time.sleep(.025)
                continue
            for path in unseen:
                self.seen_commands.add(path.name)
                command = json.loads(path.read_text())
                self.command_count += 1
                self.event("command", command=command)
                action = command.get("action")
                reply = dict(id=command.get("id"), accepted=False, cycle=self.pins.cycles)
                selected = None
                abort = None
                if action == "inspect":
                    reply.update(accepted=True, observation=self.observation(proposal))
                elif action == "advance":
                    clocks = command.get("cycles")
                    if type(clocks) is not int or not 0 <= clocks <= 40000:
                        reply["error"] = "advance cycles must be an integer in [0, 40000]"
                    else:
                        rises = self.observer.rises
                        await self.pins.cycle(clocks)
                        self.session.advance(self.pins.cycles)
                        assert self.observer.rises == rises, "SCL advanced during pending reply"
                        assert not self.observer.violations, self.observer.violations
                        assert not self.pins.status()["fault"], "watchdog expired during explicit advance"
                        reply.update(accepted=True, cycle=self.pins.cycles,
                                     observation=self.observation(proposal))
                elif action == "abort":
                    abort = str(command.get("reason") or "operator abort")
                    reply.update(accepted=True, abort_reason=abort)
                elif action == "refresh":
                    if (type(command.get("proposal_id")) is not int or
                            command["proposal_id"] != proposal.identifier):
                        reply.update(error="refresh requires the current pending proposal",
                                     current_proposal_id=proposal.identifier)
                    else:
                        before = self.observation(proposal)
                        retired_before = plain(self.session.retired)
                        previous = proposal
                        proposal = (self.session.prepare_ack(self.pins.cycles)
                                    if previous.kind == "ack"
                                    else self.session.prepare_read(self.pins.cycles))
                        superseded.add(previous.identifier)
                        after = self.observation(proposal)
                        refresh = dict(command_id=command.get("id"),
                                       superseded_proposal=plain(previous),
                                       proposal=plain(proposal),
                                       previous_observation=before, observation=after,
                                       retired_before=retired_before,
                                       retired_after=plain(self.session.retired))
                        refreshes.append(refresh)
                        self.event("proposal_refreshed", **refresh)
                        reply.update(accepted=True, superseded_proposal_id=previous.identifier,
                                     observation=after)
                elif action == "continue":
                    if (type(command.get("proposal_id")) is int and
                            command["proposal_id"] in superseded):
                        reply.update(error="choice references an explicitly superseded proposal",
                                     stale_choice_rejected=True, use_current_proposal=True,
                                     current_proposal_id=proposal.identifier)
                    elif command.get("proposal_id") != proposal.identifier:
                        abort = "command references a different pending proposal"
                    else:
                        selected = command.get("select")
                        if selected is None and proposal.divergent:
                            selected = self.config["policy"]
                        if not proposal.divergent and self.session.selected is None:
                            selected = None
                        if selected not in (None, "instant", "busy"):
                            reply["error"] = "unknown selected model"
                        else:
                            try:
                                grant = self.session.authorize(proposal, selected, self.pins.cycles)
                            except StaleProposalError as error:
                                abort = str(error)
                            except ValueError as error:
                                reply["error"] = str(error)
                            else:
                                reply.update(accepted=True, grant=plain(grant))
                                write_json(self.output / "replies" / path.name, reply)
                                self.event("reply", reply=reply)
                                self.state("running")
                                return proposal, grant, refreshes
                    if abort:
                        reply.update(error=abort, stale_choice_rejected=True)
                else:
                    reply["error"] = "unknown action"
                write_json(self.output / "replies" / path.name, reply)
                self.event("reply", reply=reply)
                if abort:
                    self.rejection_reason = abort
                    self.event("abort_requested", reason=abort)
                    raise LiveAbort(abort)
                self.state("paused", proposal)

    async def respond(self, kind):
        assert self.pins.direction & 3 == 2 and self.pins.resolved_pins() & 3 == 1
        self.observer.open_response(kind, self.pins.cycles)
        proposal = (self.session.prepare_ack(self.pins.cycles) if kind == "ack"
                    else self.session.prepare_read(self.pins.cycles))
        self.response_count += 1
        record = dict(cycle=self.pins.cycles, proposal=plain(proposal), divergent=proposal.divergent,
                      held_rises=self.observer.rises, decision_delay=0)
        self.responses.append(record)
        if proposal.divergent:
            self.decision_seen = True
        if self.should_pause(proposal):
            final_proposal, grant, refreshes = await self.choose(proposal)
            if refreshes:
                record.update(initial_proposal=record["proposal"],
                              proposal=plain(final_proposal), refreshes=refreshes,
                              divergent=final_proposal.divergent)
            record["decision_delay"] = self.pins.cycles - record["cycle"]
        else:
            grant = self.session.authorize(proposal, self.config["policy"] if proposal.divergent else None,
                                           self.pins.cycles)
        record.update(grant=plain(grant), authorized_cycle=self.pins.cycles,
                      selected=self.session.selected)

        def launch_authorized():
            self.session.mark_launched(grant, self.pins.cycles)
            self.observer.authorize(self.pins.cycles)
            record["launch_cycle"] = self.pins.cycles

        try:
            if kind == "ack":
                await self.host.launch("ack" if grant.value == 0 else "nack",
                                       before_resume=launch_authorized)
                await self.pins.advance_to_pause(10000)
            else:
                await self.host.launch("transmit", grant.value, before_resume=launch_authorized)
                await self.pins.advance_to_pause(10000)
                nack = (await self.host.snapshot("controller_nack")) & 1
                self.session.observe_master_ack(nack, self.pins.cycles)
                assert nack == 1
        except StaleProposalError as error:
            self.rejection_reason = str(error)
            raise LiveAbort(str(error))
        self.observer.close_response()
        return grant.value


@cocotb.test()
async def live_eeprom_public_pin_session(dut):
    output = Path(os.environ["LIVE_EEPROM_OUTPUT"])
    config = json.loads((output / "config.json").read_text())
    manifest = json.loads((output / "drivers" / "manifest.json").read_text())
    program = firmware()
    pins = Pins(dut)
    pins.input_override = None
    pins.set_external(3, 3)
    await pins.reset()
    await pins.load(program.words)
    await pins.start(program.words, model=False)
    begin = pins.cycles
    spec = dict(id="live", mode="paired", selected=config["policy"], driver=config["driver"],
                control="stuck_busy_fixed" if config["busy_forever"] else None,
                delay=0, sleep_ms=config["sleep_ms"])
    experiment = InteractiveExperiment(pins, program, spec, output, config)
    pins.peer = experiment.peer
    await pins.advance_to_pause(1000)
    process = subprocess.Popen([manifest["paths"][config["driver"]]], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    final = failure = abort_reason = None
    experiment.state("running")
    try:
        for unused in range(256):
            request = helper_request(process)
            experiment.ipc.append(dict(cycle=pins.cycles, direction="request", payload=request))
            op = request["op"]
            if op == "final":
                final = request
                process.wait(timeout=5)
                assert process.returncode == 0, process.stderr.read()
                break
            if op == "time":
                response = "TIME %d" % ((pins.cycles - begin) // CLOCKS_PER_MS)
            elif op == "sleep":
                assert request["request_ms"] == 1
                start = pins.cycles
                await pins.cycle(config["sleep_ms"] * CLOCKS_PER_MS)
                experiment.session.advance(pins.cycles)
                assert not pins.status()["fault"], "watchdog expired during scheduler sleep"
                response = "SLEEP %d" % ((pins.cycles - begin) // CLOCKS_PER_MS)
                experiment.ipc.append(dict(cycle=pins.cycles, direction="scheduler",
                                           requested_ms=1, actual_clocks=pins.cycles - start))
            elif op in ("write", "write_read"):
                result, byte = await experiment.transfer(request)
                response = "IO %d %d %d" % (result, (pins.cycles - begin) // CLOCKS_PER_MS, byte)
            else:
                raise AssertionError("unexpected native helper request")
            experiment.ipc.append(dict(cycle=pins.cycles, direction="reply", payload=response))
            helper_reply(process, response)
        else:
            raise AssertionError("native helper request bound exceeded")
    except LiveAbort as error:
        abort_reason = str(error)
        experiment.session.abort(abort_reason, pins.cycles, source="host_abort")
        assert final is None
    except BaseException as error:
        failure = repr(error)
        raise
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        stderr = process.stderr.read()
        trace = experiment.trace(experiment.ipc, final)
        trace.update(failure=failure, abort_reason=abort_reason,
                     helper_returncode=process.returncode, helper_stderr=stderr,
                     interaction_events=experiment.events)
        write_json(output / "trace.json", plain(trace))
        process.stdin.close()
        process.stdout.close()
        process.stderr.close()
    assert not experiment.observer.violations
    assert not pins.status()["fault"] and not pins.status()["error"]
    assert pins.cycles - begin < 262144
    if abort_reason is None:
        assert final is not None
        assert final["read_attempts"] == sum(t["request"]["op"] == "write_read"
                                            for t in experiment.transfers)
        assert pins.direction & 3 == 0
    # Observe the pending bus state before cleanup; STOP itself releases pins.
    result = dict(driver_final=final, abort_reason=abort_reason,
                  final_cycle=pins.cycles, elapsed_clocks=pins.cycles - begin,
                  pause_count=experiment.pause_count, command_count=experiment.command_count,
                  pre_cleanup_pins=dict(resolved=pins.resolved_pins() & 3,
                                        enable=pins.direction & 3),
                  responses=plain(experiment.responses), safety_checks_passed=True)
    pins.peer = None
    await pins.command(3, 0)
    assert pins.direction & 3 == 0
    result["cleanup_released"] = True
    write_json(output / "result.json", result)
    experiment.state("aborted" if abort_reason else "finished", result=result)
