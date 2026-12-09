"""Independent cycle/transaction checks for all three programmed interpreters.

The sensor oracle uses absolute deadlines; FIFO expectations are literal queue
lists. These tests do not import the shared wire frontend. Short conversion
periods exercise ordering; the separate pin gate owns the 310000-clock case.
Mutation controls are test-only subclasses, not production behavior switches.
"""

from dataclasses import replace
import unittest

from experiments.device_behavior import (
    ADD, ARM, FINISH, INPUT, ONE, QPOP, QPUSH, QSNAP, READ, REG_WRITE,
    RESPONSE, STOP, WRITE, Engine, action, bundle, decode_bundle, make_program,
    output_lut, rule,
)
from experiments.device_dispatch import select
from experiments.tmp117_reference import Sensor


DISPATCHERS = ("rules", "cpu", "scan")
PERIOD = 500
DEADLINE = 600


def advance_to(engine, tick):
    for cycle in range(engine.tick + 1, tick + 1):
        engine.advance(cycle)


def request(engine, event, address, *, prepare, commit, value=0):
    advance_to(engine, prepare)
    engine.prepare(event, address, value)
    advance_to(engine, commit)
    assert engine.ready, "missed declared preparation allowance"
    assert engine.accept, "valid operation was rejected"
    return engine.commit()


def sensor_pair(dispatcher, engine_class=Engine):
    engine = engine_class("sensor", dispatcher, period=PERIOD)
    oracle = Sensor(conversion_ticks=PERIOD)
    request(engine, WRITE, 1, prepare=0, commit=100, value=0x0C04)
    oracle.process(100, ("write_config", 0x0C04, 0x0C81))
    return engine, oracle


def assert_sensor(engine, oracle):
    expected = oracle.snapshot()
    assert engine.registers[0] == expected["temperature"]
    assert engine.registers[2] == expected["config"]
    assert engine.remaining == expected["remaining"]
    assert engine.alert_level == expected["alert_level"]


def assert_snapshot_at_expiry(dispatcher, engine_class=Engine):
    engine, oracle = sensor_pair(dispatcher, engine_class)
    actual = request(engine, READ, 0, prepare=500, commit=DEADLINE)
    expected = oracle.process(DEADLINE, ("read", 0))
    assert actual == expected == 0x0C81, "response must observe completion at commit"
    assert_sensor(engine, oracle)


def assert_captured_busy(dispatcher, engine_class=Engine):
    engine, oracle = sensor_pair(dispatcher, engine_class)
    advance_to(engine, DEADLINE - 1)
    oracle.process(DEADLINE - 1)
    try:
        oracle._validate(DEADLINE - 1, ("write_config", 0x0C04, 0x0C81))
    except ValueError:
        pass
    else:
        raise AssertionError("independent prepare-time oracle accepted busy retrigger")
    engine.prepare(WRITE, 1, 0x0C04)
    advance_to(engine, DEADLINE + 100)
    oracle.process(DEADLINE + 100)
    assert engine.ready
    assert not engine.accept, "eligibility must use captured busy despite later expiry"
    assert_sensor(engine, oracle)
    engine.cancel()
    assert engine.remaining == 0


def assert_fifo_partial_abort(dispatcher, engine_class=Engine):
    engine = engine_class("fifo", dispatcher, period=500, seed=0x1234)
    advance_to(engine, 500)
    assert request(engine, READ, 0, prepare=500, commit=600) == 0x1234
    engine.prepare(FINISH, 0)
    advance_to(engine, 620)
    engine.cancel()
    assert engine.state()["fifo"] == [0x1234], "aborted data word must retain its head"
    assert engine.response == 0x1234
    advance_to(engine, 1000)
    assert engine.state()["fifo"] == [0x1234, 0x1235]
    assert request(engine, READ, 0, prepare=1000, commit=1100) == 0x1234
    request(engine, FINISH, 0, prepare=1100, commit=1200)
    assert engine.state()["fifo"] == [0x1235]


class EarlySnapshotEngine(Engine):
    """Fault: response is sampled when the descriptor becomes available."""

    def prepare(self, event, address, value=0):
        super().prepare(event, address, value)
        self.early_response = (self.registers[0 if address == 0 else 2]
                               if event == READ else None)

    def commit(self):
        response = super().commit()
        if self.early_response is not None:
            self.response = response = self.early_response
        return response


class EarlyPopEngine(Engine):
    """Fault: a nonempty snapshot consumes the head before word completion."""

    def _execute(self, bundle_id, reason):
        response = super()._execute(bundle_id, reason)
        if (reason == "commit" and self.reserved
                and any(op[0] == QSNAP for op in self.actions[bundle_id])):
            self.head = (self.head + 1) & 7
            self.count -= 1
            self.reserved = False
        return response


class LiveBusyEngine(Engine):
    """Fault: the saved request's busy bit tracks current timer state."""

    def advance(self, tick):
        if self.pending:
            # advance() decrements before dispatch, so remaining=1 expires now.
            busy_after_tick = self.remaining > (1 if tick else 0)
            self.dispatcher.context = ((self.dispatcher.context & ~(1 << 27))
                                       | (int(busy_after_tick) << 27))
        super().advance(tick)


class DeviceBehaviorTests(unittest.TestCase):
    def test_sensor_read_commit_boundaries_against_absolute_reference(self):
        for dispatcher in DISPATCHERS:
            for address in (0, 1):
                for offset in (-2, -1, 0, 1, 2):
                    with self.subTest(dispatcher=dispatcher, address=address, offset=offset):
                        engine, oracle = sensor_pair(dispatcher)
                        commit = DEADLINE + offset
                        actual = request(engine, READ, address, prepare=commit - 100, commit=commit)
                        expected = oracle.process(commit, ("read", address))
                        self.assertEqual(actual, expected)
                        assert_sensor(engine, oracle)
                        # The serializer's stored word must survive later expiry.
                        advance_to(engine, 750)
                        oracle.process(750)
                        self.assertEqual(engine.response, expected)
                        assert_sensor(engine, oracle)
                        self.assertEqual(request(engine, READ, 1, prepare=750, commit=850),
                                         oracle.process(850, ("read", 1)))
                        assert_sensor(engine, oracle)

    def test_sensor_busy_validation_is_captured_before_expiry(self):
        for dispatcher in DISPATCHERS:
            with self.subTest(dispatcher=dispatcher):
                assert_captured_busy(dispatcher)

    def test_sensor_prepare_at_expiry_can_retrigger(self):
        for dispatcher in DISPATCHERS:
            with self.subTest(dispatcher=dispatcher):
                engine, oracle = sensor_pair(dispatcher)
                advance_to(engine, DEADLINE)
                oracle.process(DEADLINE)
                oracle._validate(DEADLINE, ("write_config", 0x0C04, 0x0C81))
                engine.prepare(WRITE, 1, 0x0C04)
                advance_to(engine, 700)
                self.assertTrue(engine.accept)
                engine.commit()
                oracle.process(700, ("write_config", 0x0C04, 0x0C81))
                assert_sensor(engine, oracle)
                self.assertEqual(engine.remaining, PERIOD)
                advance_to(engine, 1200)
                oracle.process(1200)
                assert_sensor(engine, oracle)

    def test_sensor_shutdown_around_expiry(self):
        for dispatcher in DISPATCHERS:
            for offset in (-1, 0, 1):
                with self.subTest(dispatcher=dispatcher, offset=offset):
                    engine, oracle = sensor_pair(dispatcher)
                    commit = DEADLINE + offset
                    request(engine, WRITE, 1, prepare=commit - 100, commit=commit, value=0x0404)
                    oracle.process(commit, ("write_config", 0x0404, 0x0C81))
                    assert_sensor(engine, oracle)
                    advance_to(engine, 1300)
                    oracle.process(1300)
                    assert_sensor(engine, oracle)

    def test_sensor_output_polarity_and_ready_disable(self):
        for dispatcher in DISPATCHERS:
            for config, completed_level in ((0x0C0C, 1), (0x0C00, 1), (0x0C04, 0)):
                with self.subTest(dispatcher=dispatcher, config=config):
                    engine = Engine("sensor", dispatcher, period=PERIOD)
                    oracle = Sensor(conversion_ticks=PERIOD)
                    request(engine, WRITE, 1, prepare=0, commit=100, value=config)
                    oracle.process(100, ("write_config", config, 0x0C81))
                    advance_to(engine, DEADLINE)
                    oracle.process(DEADLINE)
                    assert_sensor(engine, oracle)
                    self.assertEqual(engine.alert_level, completed_level)
                    self.assertEqual(request(engine, READ, 1, prepare=600, commit=700),
                                     oracle.process(700, ("read", 1)))
                    assert_sensor(engine, oracle)

    def test_abort_cancels_preparation_without_side_effects_and_allows_reentry(self):
        for dispatcher in DISPATCHERS:
            for delay in (0, 2, 100):
                with self.subTest(dispatcher=dispatcher, delay=delay):
                    engine = Engine("sensor", dispatcher, period=PERIOD)
                    advance_to(engine, 0)
                    engine.prepare(WRITE, 1, 0x0C04)
                    with self.assertRaises(RuntimeError):
                        engine.commit()
                    with self.assertRaises(RuntimeError):
                        engine.prepare(READ, 0)
                    advance_to(engine, delay)
                    engine.cancel()
                    with self.assertRaises(RuntimeError):
                        engine.commit()
                    self.assertEqual(request(engine, READ, 1, prepare=delay, commit=delay + 100), 0x0404)
                    advance_to(engine, 1000)
                    self.assertEqual(engine.remaining, 0)
                    self.assertEqual(engine.registers[0], 0x0C80)
                    self.assertFalse(any(e["event"] == "expiry" for e in engine.events))

    def test_fifo_empty_snapshot_cannot_pop_a_later_arrival(self):
        for dispatcher in DISPATCHERS:
            with self.subTest(dispatcher=dispatcher):
                engine = Engine("fifo", dispatcher, period=200, seed=0xFFFE)
                self.assertEqual(request(engine, READ, 0, prepare=0, commit=100), 0xFFFF)
                self.assertFalse(engine.reserved)
                request(engine, FINISH, 0, prepare=100, commit=300)
                self.assertEqual(engine.state()["fifo"], [0xFFFE])
                self.assertEqual(engine.response, 0xFFFF)
                self.assertEqual(engine.alert_level, 0)
                # Snapshot exactly with the second producer observes existing head.
                self.assertEqual(request(engine, READ, 0, prepare=300, commit=400), 0xFFFE)
                request(engine, FINISH, 0, prepare=400, commit=500)
                self.assertEqual(engine.state()["fifo"], [0xFFFF])

    def test_fifo_producer_precedes_empty_snapshot_at_same_clock(self):
        for dispatcher in DISPATCHERS:
            with self.subTest(dispatcher=dispatcher):
                engine = Engine("fifo", dispatcher, period=100, seed=0xCAFE)
                self.assertEqual(request(engine, READ, 0, prepare=0, commit=100), 0xCAFE)
                self.assertTrue(engine.reserved)
                self.assertEqual(engine.state()["fifo"], [0xCAFE])
                # At 200, producer runs before the reserved pop.
                request(engine, FINISH, 0, prepare=100, commit=200)
                self.assertEqual(engine.state()["fifo"], [0xCAFF])

    def test_fifo_full_producer_precedes_pop_and_dropped_seed_still_increments(self):
        for dispatcher in DISPATCHERS:
            with self.subTest(dispatcher=dispatcher):
                engine = Engine("fifo", dispatcher, period=500, seed=0xFFFC)
                advance_to(engine, 4000)
                self.assertEqual(engine.state()["fifo"], [0xFFFC, 0xFFFD, 0xFFFE, 0xFFFF, 0, 1, 2, 3])
                self.assertEqual(request(engine, READ, 0, prepare=4000, commit=4100), 0xFFFC)
                request(engine, FINISH, 0, prepare=4400, commit=4500)
                self.assertEqual(engine.state()["fifo"], [0xFFFD, 0xFFFE, 0xFFFF, 0, 1, 2, 3])
                self.assertTrue(engine.overflow)
                self.assertEqual(request(engine, READ, 1, prepare=4500, commit=4600), 0x0107)
                request(engine, FINISH, 1, prepare=4600, commit=4700)
                self.assertEqual(engine.count, 7)
                advance_to(engine, 5000)
                self.assertEqual(engine.state()["fifo"], [0xFFFD, 0xFFFE, 0xFFFF, 0, 1, 2, 3, 5])
                self.assertTrue(engine.overflow)

    def test_fifo_partial_word_abort_preserves_head(self):
        for dispatcher in DISPATCHERS:
            with self.subTest(dispatcher=dispatcher):
                assert_fifo_partial_abort(dispatcher)

    def test_minimum_period_rearms_from_expiry_and_wraps_seed(self):
        for dispatcher in DISPATCHERS:
            with self.subTest(dispatcher=dispatcher):
                engine = Engine("fifo", dispatcher, period=1, seed=0xFFFF)
                advance_to(engine, 0)
                self.assertEqual(engine.state()["fifo"], [])
                advance_to(engine, 9)
                self.assertEqual(engine.state()["fifo"], [0xFFFF, 0, 1, 2, 3, 4, 5, 6])
                self.assertTrue(engine.overflow)
                self.assertEqual(engine.registers[0], 8)
                self.assertEqual([e["tick"] for e in engine.events], list(range(1, 10)))
                self.assertEqual(engine.remaining, 1)

    def test_atomic_bundle_sources_are_taken_before_any_register_write(self):
        image = make_program("sensor")
        actions = (bundle(), bundle(action(REG_WRITE, dst=0, left=1),
                                   action(REG_WRITE, dst=1, left=0), action(RESPONSE, left=0)))
        image = replace(image, rules=(rule(READ, 0, 1),), cpu=(select(1, True),),
                        bundles=actions, registers=(0x1234, 0xABCD, 0, 0, 0, 0, 0, 0), expiry_bundle=0)
        for dispatcher in DISPATCHERS:
            with self.subTest(dispatcher=dispatcher):
                engine = Engine(image, dispatcher)
                self.assertEqual(request(engine, READ, 0, prepare=0, commit=100), 0x1234)
                self.assertEqual(engine.registers[:2], [0xABCD, 0x1234])
        # Disjoint destination masks are well-defined and may share a bundle.
        self.assertEqual(len(decode_bundle(bundle(action(REG_WRITE, mask=0x00FF),
                                                  action(REG_WRITE, mask=0xFF00)))), 2)

    def test_malformed_action_bundles_are_rejected(self):
        invalid = [True, -1, 1 << 128, 1 << 122, 1,
                   bundle(action(0)), bundle(action(8)), bundle(action(RESPONSE, left=14)),
                   bundle(action(RESPONSE, right=15)), bundle(action(RESPONSE, alu=5)),
                   bundle(action(RESPONSE) | (1 << 34)),
                   bundle(action(ARM), action(STOP)), bundle(action(QPUSH), action(QPOP)),
                   bundle(action(QSNAP), action(RESPONSE)), bundle(action(RESPONSE), action(QSNAP)),
                   bundle(action(REG_WRITE, mask=3), action(REG_WRITE, mask=2))]
        for word in invalid:
            with self.subTest(word=word), self.assertRaises(ValueError):
                decode_bundle(word)
        with self.assertRaises(ValueError):
            bundle(*([action(ARM)] * 4))

    def test_image_field_widths_types_and_timer_destination(self):
        image = make_program("sensor")
        changes = [dict(period=0), dict(period=1 << 19), dict(period=True), dict(period=1.0),
                   dict(start_timer=1), dict(start_timer="yes"), dict(expiry_bundle=True),
                   dict(expiry_bundle=-1), dict(expiry_bundle=7), dict(output=14),
                   dict(registers=(True,) + image.registers[1:]), dict(registers=(0,) * 7),
                   dict(bundles=image.bundles + (bundle(),) * 3)]
        for dispatcher in DISPATCHERS:
            for change in changes:
                with self.subTest(dispatcher=dispatcher, change=change), self.assertRaises(ValueError):
                    Engine(replace(image, **change), dispatcher)
        for arguments in ((READ, 0, 8), (READ, 0, 1, 0, 1)):
            with self.assertRaises(ValueError):
                rule(*arguments)
        with self.assertRaises(ValueError):
            output_lut(((14, 0), (0, 0), (0, 0)), 0)

    def test_mutations_fail_independent_behavior_assertions(self):
        for dispatcher in DISPATCHERS:
            with self.subTest(dispatcher=dispatcher, mutation="early_snapshot"):
                with self.assertRaisesRegex(AssertionError, "response must observe completion"):
                    assert_snapshot_at_expiry(dispatcher, EarlySnapshotEngine)
            with self.subTest(dispatcher=dispatcher, mutation="early_pop"):
                with self.assertRaisesRegex(AssertionError, "aborted data word must retain"):
                    assert_fifo_partial_abort(dispatcher, EarlyPopEngine)
            with self.subTest(dispatcher=dispatcher, mutation="live_busy"):
                with self.assertRaisesRegex(AssertionError, "eligibility must use captured busy"):
                    assert_captured_busy(dispatcher, LiveBusyEngine)


if __name__ == "__main__":
    unittest.main()
