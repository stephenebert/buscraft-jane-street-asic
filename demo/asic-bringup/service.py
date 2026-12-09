# SPDX-License-Identifier: Apache-2.0
"""Continuous-clock, verified sensor service; importing performs no I/O.

Unlike the bounded P2 trigger controller, this service has no event deadline.
The external acquisition harness explicitly declares readiness before the
selected sensor is restarted. STOP/START never reset or clock-gate its peer.
"""
from loader import Loader, LoaderError, SDK_REVISION, PROGRAM_WORDS, ROUTED_PROFILES
from continuous import ContinuousClockLoader, _ascii_json, _write_all, _raw_channel_begin


def image_digest(words):
    try:
        import uhashlib as hashlib
        import ubinascii as binascii
    except ImportError:
        import hashlib, binascii
    data = bytearray()
    for word in words:
        data.extend((word & 255, word >> 8))
    return binascii.hexlify(hashlib.sha256(data).digest()).decode()


class ContinuousService(ContinuousClockLoader):
    """Exclusive serialized controller for the current identity/readback circuit.

    clock_profile is mandatory, including at 20 MHz. The profile is an SDK
    configuration and readback, not a physical clock measurement. The caller
    owns sensor-side bus idleness and electrical bias. No automatic restart
    occurs on fault, disconnect, timeout, or diagnostic read count.
    """
    def __init__(self, tt, design, sleep_ms, sleep_us, ticks_us, ticks_diff,
                 *, clock_profile, **kwargs):
        if kwargs.get('hardware_profile') not in ROUTED_PROFILES:
            raise LoaderError('continuous service requires flex-v3, flex-sram-512, flex-quad-512 or flex-quad-wide-v1 hardware')
        if kwargs.get('program_verification', 'identity-readback-v1') != 'identity-readback-v1':
            raise LoaderError('continuous service requires identity-readback-v1')
        kwargs['program_verification'] = 'identity-readback-v1'
        self._service_words = self._service_engine = None
        self.acquisition_id = -1
        self.service_state = 'empty'
        super().__init__(tt, design, sleep_ms, sleep_us, ticks_us, ticks_diff,
                         clock_profile=clock_profile, **kwargs)

    def _service_clock(self):
        self._clock_identity()
        return dict(clock_profile=self.clock_profile, frequency_hz=self.frequency_hz)

    def _stop_for_replacement(self):
        self.stop()
        self.image = self._service_words = self._service_engine = None
        self._clear_verification()
        self.service_state = 'empty'

    def load_image(self, image):
        """Bind portable image metadata to PWM before identity or program writes."""
        self._service_clock()
        if not isinstance(image, dict) or image.get('hardware_profile') != self.hardware_profile:
            raise LoaderError('image must declare the selected controller hardware profile')
        wide = self.hardware_profile == 'flex-quad-wide-v1'
        quad = wide or self.hardware_profile == 'flex-quad-512'
        shared = image.get('instruction_set') == 'shared-sram-v1'
        if not (quad and shared) and image.get('instruction_set') not in ('base-v1', 'byte-ops-v1', 'edge-shift-v1'):
            raise LoaderError('image must declare a supported instruction set')
        clock = image.get('clock')
        if (not isinstance(clock, dict) or type(clock.get('frequency_hz')) is not int
                or clock['frequency_hz'] != self.frequency_hz):
            raise LoaderError('image frequency_hz differs from the explicit controller clock')
        if image.get('image_encoding') != 'uint16-little-endian':
            raise LoaderError('image_encoding must be uint16-little-endian')
        if type(image.get('writable_mask')) is not int or image['writable_mask'] != self.writable_mask:
            raise LoaderError('image writable_mask differs from declared wiring')
        if not isinstance(image.get('words'), (list, tuple)):
            raise LoaderError('portable image words must be an array')
        words = self._program_words(image['words'])
        if type(image.get('word_count')) is not int or image['word_count'] != len(words):
            raise LoaderError('image word_count differs from its words')
        digest = image_digest(words)
        if image.get('image_sha256') != digest:
            raise LoaderError('image SHA-256 differs from its words')
        from hardware_identity import supports_identity, uses_edge_shift
        if any(0x4C00 <= word <= 0x4FFF for word in words) and not shared:
            raise LoaderError('shared SRAM instruction differs from declared image ISA')
        if uses_edge_shift(words) and not shared and image['instruction_set'] != 'edge-shift-v1':
            raise LoaderError('edge-shift instruction differs from declared image ISA')
        requires_edge = shared or image['instruction_set'] == 'edge-shift-v1'
        stop_before_identity = True
        if requires_edge or quad:
            # A banked transport must also identify base/byte images before
            # issuing STOP. The older two-engine hardware has no bank bit.
            # Identity commands report the selected engine's sticky errors.
            # Only a stopped engine with a confirmed error needs a recovery STOP.
            try:
                status = self._link.engine(self.engine_index).status()
            except BaseException as error:
                self._recover(error)
            stop_before_identity = status['fault'] or status['loader_error']
            if stop_before_identity and (status['running'] or status['paused']):
                raise LoaderError('hardware identity unavailable while the engine is active '
                                  'with an error; explicitly stop the selected engine first')
        if stop_before_identity:
            self._stop_for_replacement()
        identity = self.identify()
        if (requires_edge or quad) and not supports_identity(identity, require_edge=requires_edge,
                                                   program_words=PROGRAM_WORDS[self.hardware_profile], quad=quad, wide=wide):
            raise LoaderError(image['instruction_set'] + ' is unsupported by the connected hardware')
        if not stop_before_identity:
            self._stop_for_replacement()
        self.configure_pins()
        receipt = Loader.replace(self, words)
        self.image = dict(program_word_count=len(words), image_encoding='uint16-little-endian',
                          image_sha256=digest, instruction_set=image['instruction_set'],
                          clock_profile=self.clock_profile, frequency_hz=self.frequency_hz,
                          pin_mapping=list(self.pin_mapping), writable_mask=self.writable_mask)
        self._service_words, self._service_engine = words, self.engine_index
        self.service_state = 'loaded'
        receipt.update(self.image)
        receipt.update(self._service_clock())
        receipt['clock'] = 'continuous_pwm'
        return receipt

    def select_engine(self, engine, **kwargs):
        raise LoaderError('service engine is fixed; use start_peer for a different engine')

    def replace(self, words):
        raise LoaderError('continuous service requires load_image with explicit clock metadata')

    def replace_verified(self, words):
        return self.replace(words)

    def _ready(self):
        clock = self._service_clock()
        if self.image is None:
            raise LoaderError('a successfully loaded clock-bound image is required')
        if (self.clock_profile != self.image['clock_profile']
                or self.frequency_hz != self.image['frequency_hz']):
            raise LoaderError('controller clock differs from the loaded image')
        if (list(self.pin_mapping) != self.image['pin_mapping']
                or self.writable_mask != self.image['writable_mask']):
            raise LoaderError('declared wiring changed since image verification')
        verification = self._verification_receipt()
        if self.engine_index != self._service_engine or self._verified_words != self._service_words:
            raise LoaderError('selected engine or verified words differ from the loaded image')
        self._ownership()
        return dict(clock, **verification)

    def describe(self):
        checked = self._ready()
        return dict(state=self.service_state, engine=self.engine_index,
                    board_identity=self.board_identity, sdk_revision=SDK_REVISION,
                    hardware_profile=self.hardware_profile, acquisition_id=self.acquisition_id,
                    **dict(checked, **self.image))

    def _require_deselected(self):
        """Sample the mapped CS pin; the harness must also hold it idle.

        Two samples cannot exclude a pulse or concurrent transfer between them.
        This is an additional check, not an atomic lock on the external SPI bus.
        """
        self._ownership()
        try:
            high = bool(getattr(self.tt.pins, 'uio%d' % self.pin_mapping[2])())
        except BaseException as error:
            self._recover(error)
        if not high:
            raise LoaderError('sensor CS is low; deselect and hold the SPI bus idle')

    def start(self):
        """Initial start for diagnostic reads; does not declare acquisition ready."""
        self._ready()
        self._routing_receipt()
        self._require_deselected()
        self._command(3, 1)
        try:
            self._require_deselected()
        except LoaderError:
            if self.prepared and self._link.valid:
                self.stop()
            raise
        self.service_state = 'running'
        try:
            return self.describe()
        except BaseException as error:
            self._recover(error)

    def restart_acquisition(self, *, acquisition_ready, acquisition_id):
        """On harness readiness send exactly selected STOP then START.

        Readiness must follow buffer enable and completion of diagnostic reads.
        The harness must keep CS high and SCLK low until this call succeeds.
        Readiness is still a caller assertion. CS is sampled before and after
        restart, but the harness must prevent transfers between those samples.
        """
        if acquisition_ready is not True:
            raise LoaderError('explicit acquisition_ready=True from the harness is required')
        if type(acquisition_id) is not int or acquisition_id <= self.acquisition_id:
            raise LoaderError('acquisition_id must be a strictly increasing integer')
        self._ready()  # verification and routing were bound at load
        self._require_deselected()
        self.stop()
        self._command(3, 1)
        try:
            self._require_deselected()
        except LoaderError:
            if self.prepared and self._link.valid:
                self.stop()
            raise
        self.acquisition_id = acquisition_id  # Only a successful restart claims the acquisition ID.
        self.service_state = 'acquiring'
        try:
            return self.describe()
        except BaseException as error:
            self._recover(error)

    def check_acquisition(self, *, acquisition_id):
        """Sample selected-engine faults after the last read; do not validate rows.

        A pull-up cannot flag every partial frame. This check rejects watchdog
        expiry/stopped/paused/faulted state; it does not validate external bus
        timing or prove each sample was correct. No restart occurs here.
        """
        if (type(acquisition_id) is not int or acquisition_id < 0
                or acquisition_id != self.acquisition_id or self.service_state != 'acquiring'):
            raise LoaderError('check requires the active acquisition_id')
        self._ready()
        self._require_deselected()
        try:
            status = self._link.engine(self.engine_index).status()
        except BaseException as error:
            self._recover(error)
        self._require_deselected()
        if (not status['running'] or status['paused'] or status['fault'] or status['loader_error']):
            raise LoaderError('acquisition rejected: sensor stopped, paused or faulted')
        return dict(state='acquisition_checked', acquisition_id=acquisition_id,
                    sensor_status=status, frame_contents_verified=False,
                    check='single_status_sample', **self._service_clock())

    def start_peer(self, engine, words, *, frequency_hz, pin_mapping, writable_mask):
        self._service_clock()
        if type(frequency_hz) is not int or frequency_hz != self.frequency_hz:
            raise LoaderError('peer frequency_hz differs from the explicit controller clock')
        from routing_host import validate_routes
        from flex_host import CommandRejected
        if not self._is_peer(engine):
            raise LoaderError('start_peer requires a different engine')
        words = self._program_words(words)
        try:
            pin_mapping, writable_mask = validate_routes(pin_mapping, writable_mask)
        except ValueError as error:
            raise LoaderError(str(error))
        self._ownership()
        try:
            peer = self._link.engine(engine)
            state = peer.status()
            if state['running'] or state['paused']:
                raise LoaderError('peer is running; explicitly stop_peer before replacing it')
            if state['fault'] or state['loader_error']:
                peer.stop()
            receipt = super().start_peer(engine, words, pin_mapping=pin_mapping,
                                         writable_mask=writable_mask)
        except CommandRejected as error:
            raise LoaderError('peer command rejected; stop_peer clears its fault or loader error: %s' % error)
        except LoaderError:
            raise
        except BaseException as error:
            self._recover(error)
        receipt.update(self._service_clock())
        return receipt

    def stop_peer(self, engine, *, release_routes=False):
        """Explicitly stop a different engine, optionally release its reservations.

        STOP alone retains pin routes and reservations. Releasing reservations
        helps stage cross-bank wiring while both intended programs are stopped.
        Nothing happens implicitly to a running peer during load_image.
        """
        if not self._is_peer(engine):
            raise LoaderError('stop_peer requires a different engine')
        if type(release_routes) is not bool:
            raise LoaderError('release_routes must be a boolean')
        from flex_host import CommandRejected
        self._ownership()
        try:
            peer = self._link.engine(engine)
            peer.stop()
            routes = peer.read_routes()
            if release_routes:
                routes = peer.configure_pins(routes['mapping'], 0)
            self._link.engine(self.engine_index).status()
        except CommandRejected as error:
            raise LoaderError(str(error))
        except BaseException as error:
            self._recover(error)
        return dict(engine=engine, state='stopped', routes_released=release_routes,
                    pin_mapping=list(routes['mapping']), writable_mask=routes['writable_mask'])

    def stop(self):
        Loader.stop(self)
        self.service_state = 'stopped'

    def close(self):
        """Detach by stopping only the selected engine; leave peer PWM running.

        On a failed/unknown handshake no further command is safe: invalidate
        and leave the common clock alone. Explicit shutdown_all owns reset.
        """
        try:
            if self.prepared and self._link.valid:
                self.stop()
        finally:
            self.prepared = False
            self._clear_verification()
            self._link.valid = False
            self.image = None
            self.service_state = 'detached'
        return dict(state='detached', global_reset_issued=False, clock_policy='unchanged')

    def shutdown_all(self):
        """Explicit global reset/clock shutdown, including the peer."""
        self.image = None
        self.service_state = 'closed'
        return Loader.close(self)


def run_service(loader, input_stream, output_stream, *, restore_interrupt_char=3):
    """Run the sensor channel with MicroPython stdin Ctrl-C disabled."""
    runtime = _raw_channel_begin(input_stream, restore_interrupt_char)
    try:
        return _run_service(loader, input_stream, output_stream)
    finally:
        if runtime is not None:
            runtime.kbd_intr(restore_interrupt_char)


def _run_service(loader, input_stream, output_stream):
    """JSON harness channel; EOF/failure detaches the sensor without peer reset.

    Preload images and start the peer through the local API. This channel only
    describes, starts diagnostics, restarts on explicit readiness, or stops the
    selected sensor. It exposes no global shutdown or raw program commands.
    """
    try:
        import ujson as json
    except ImportError:
        import json
    previous_id = -1
    try:
        while True:
            line = input_stream.readline()
            if not line:
                break
            request_id = None
            started = False
            try:
                request = json.loads(line)
                if not isinstance(request, dict):
                    raise LoaderError('request must be an object')
                request_id = request.get('id')
                if type(request_id) is not int or request_id <= previous_id:
                    raise LoaderError('request ID must be a strictly increasing integer')
                previous_id = request_id
                op = request.get('op')
                if op == 'describe':
                    result = loader.describe()
                elif op == 'start':
                    result = loader.start()
                    started = True
                elif op == 'acquisition_ready':
                    result = loader.restart_acquisition(acquisition_ready=request.get('ready'),
                                                       acquisition_id=request_id)
                    started = True
                elif op == 'acquisition_complete':
                    result = loader.check_acquisition(acquisition_id=request.get('acquisition_id'))
                elif op == 'detach':
                    result = loader.close()
                elif op == 'stop':
                    loader.stop()
                    result = dict(state='stopped')
                else:
                    raise LoaderError('unknown sensor service operation')
                response = dict(id=request_id, ok=True, result=result)
            except Exception as error:
                if started and loader.prepared:
                    try:
                        loader._recover(error)
                    except Exception as recovery_error:
                        error = recovery_error
                response = dict(id=request_id, ok=False, error=str(error), global_reset_issued=False)
            _write_all(output_stream, _ascii_json(json.dumps(response)) + '\n')
            flush = getattr(output_stream, 'flush', None)
            if flush is not None:
                flush()
            if response['ok'] and op == 'detach':
                break
    except BaseException as error:
        try:
            loader.close()
        except BaseException as cleanup_error:
            if not isinstance(error, Exception):
                raise error
            if not isinstance(cleanup_error, Exception):
                raise
            raise LoaderError('sensor channel failed: %s; detach failed: %s' %
                              (error, cleanup_error)) from error
        raise
    else:
        loader.close()
