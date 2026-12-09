"""Interrupted physical-host trials must attempt cleanup without swallowing Ctrl-C."""
import io
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from experiments.linux_host_bridge import host
from experiments.linux_host_bridge.test_host import Board, Bridge, Clock, Observer


class HostCleanupTests(unittest.TestCase):
    def test_main_cleanup_preserves_active_interrupt_and_closes_all_resources(self):
        calls = []
        class Resource:
            def __init__(self, name): self.name = name
            def close(self):
                calls.append(self.name)
                if self.name == 'bridge': raise OSError('bridge close failed')
            def call(self, op): return {'state': 'loaded'}
        original = KeyboardInterrupt('trial interrupted')
        output = io.StringIO()
        args = ['host', '--serial', 'serial', '--gpiochip', '/dev/gpiochip0',
                '--result', 'result.json', '--board-identity', 'test board']
        with patch('sys.argv', args), \
             patch('builtins.open', side_effect=[io.BytesIO(b'Raspberry Pi 4 Model B'), output]), \
             patch.object(host, 'gpio_timestamp_contract', return_value={}), \
             patch.object(host, 'preflight', return_value={}), \
             patch.object(host, 'check_identity'), \
             patch.object(host, 'BoardSerial', return_value=Resource('serial')), \
             patch.object(host, 'GPIOObserver', return_value=Resource('observer')), \
             patch.object(host, 'Bridge', return_value=Resource('bridge')), \
             patch.object(host, 'run', side_effect=original):
            with self.assertRaises(KeyboardInterrupt) as caught:
                host.main()
        self.assertIs(caught.exception, original)
        self.assertEqual(calls, ['bridge', 'observer', 'serial'])
        self.assertTrue(output.closed)
        if hasattr(original, 'add_note'):
            self.assertIn('bridge close failed', '\n'.join(original.__notes__))

    def test_partial_serial_constructor_releases_fd_without_losing_error(self):
        for phase in ('get', 'raw', 'flush'):
            with self.subTest(phase=phase):
                original = KeyboardInterrupt('serial setup interrupted')
                with patch.object(host.os, 'open', return_value=123), \
                     patch.object(host.termios, 'tcgetattr', side_effect=original if phase == 'get' else None, return_value=[]), \
                     patch.object(host.tty, 'setraw', side_effect=original if phase == 'raw' else None), \
                     patch.object(host.termios, 'tcflush', side_effect=original if phase == 'flush' else None), \
                     patch.object(host.termios, 'tcsetattr', side_effect=OSError('restore failed')) as restore, \
                     patch.object(host.os, 'close') as closed:
                    with self.assertRaises(KeyboardInterrupt) as caught:
                        host.BoardSerial('unused')
                self.assertIs(caught.exception, original)
                closed.assert_called_once_with(123)
                self.assertEqual(restore.call_count, 0 if phase == 'get' else 1)

    def test_serial_restore_failure_still_releases_fd(self):
        serial = object.__new__(host.BoardSerial)
        serial.fd, serial.original = 123, []
        original = KeyboardInterrupt('restore interrupted')
        with patch.object(host.termios, 'tcsetattr', side_effect=original), \
             patch.object(host.os, 'close', side_effect=OSError('close failed')) as closed:
            with self.assertRaises(KeyboardInterrupt) as caught:
                serial.close()
        self.assertIs(caught.exception, original)
        closed.assert_called_once_with(123)
        self.assertIsNone(serial.fd)

    def test_gpio_release_attempts_all_fds_after_first_failure(self):
        observer = object.__new__(host.GPIOObserver)
        observer.fds = [1, 2, 3]
        original = KeyboardInterrupt('GPIO close interrupted')
        with patch.object(host.os, 'close', side_effect=[OSError('close failed'), original, None]) as closed:
            with self.assertRaises(KeyboardInterrupt) as caught:
                observer.close()
        self.assertIs(caught.exception, original)
        self.assertEqual([call.args[0] for call in closed.call_args_list], [3, 2, 1])
        self.assertEqual(observer.fds, [])

    def test_gpio_constructor_cleanup_preserves_primary_failure(self):
        original = KeyboardInterrupt('GPIO setup interrupted')
        with patch.object(host, 'gpio_timestamp_contract', return_value={}), \
             patch.object(host.os, 'open', return_value=123), \
             patch.object(host, 'structured_ioctl', side_effect=original), \
             patch.object(host.os, 'close', side_effect=OSError('close failed')) as closed:
            with self.assertRaises(KeyboardInterrupt) as caught:
                host.GPIOObserver('unused')
        self.assertIs(caught.exception, original)
        closed.assert_called_once_with(123)

    def test_bridge_close_preserves_ioctl_interrupt_and_releases_fd(self):
        bridge = object.__new__(host.Bridge)
        bridge.fd = 123
        original = KeyboardInterrupt('bridge interrupted')
        with patch.object(host.fcntl, 'ioctl', side_effect=original), \
             patch.object(host.os, 'close', side_effect=OSError('close failed')) as closed:
            with self.assertRaises(KeyboardInterrupt) as caught:
                bridge.close()
        self.assertIs(caught.exception, original)
        closed.assert_called_once_with(123)
        self.assertIsNone(bridge.fd)

    def test_later_cleanup_interrupt_takes_priority_over_ordinary_error(self):
        original = SystemExit('stop')
        first = SimpleNamespace(close=lambda: (_ for _ in ()).throw(OSError('close failed')))
        second = SimpleNamespace(close=lambda: (_ for _ in ()).throw(original))
        with self.assertRaises(SystemExit) as caught:
            host.close_resources(first, second)
        self.assertIs(caught.exception, original)

    def test_interrupt_after_arm_closes_board_then_propagates(self):
        for interruption in (KeyboardInterrupt, SystemExit):
            with self.subTest(interruption=interruption):
                clock = Clock()
                board, bridge, observer = Board(clock), Bridge(clock), Observer(clock)
                original = interruption('interrupted observation')
                def observe(duration):
                    raise original
                observer.observe = observe
                with self.assertRaises(interruption) as caught:
                    host.run(board, bridge, observer, clock)
                self.assertIs(caught.exception, original)
                self.assertEqual(board.calls, ['describe', 'arm', 'close'])

    def test_cleanup_error_does_not_replace_original_interrupt(self):
        clock = Clock()
        board, bridge, observer = Board(clock), Bridge(clock), Observer(clock)
        original = KeyboardInterrupt('original')
        def observe(duration):
            raise original
        def call(op, **arguments):
            if op == 'close':
                board.calls.append('close')
                raise OSError('lost serial link')
            return Board.call(board, op, **arguments)
        observer.observe, board.call = observe, call
        with self.assertRaises(KeyboardInterrupt) as caught:
            host.run(board, bridge, observer, clock)
        self.assertIs(caught.exception, original)
        self.assertEqual(board.calls[-1], 'close')

    def test_each_resource_close_is_attempted_even_after_interruption(self):
        calls = []
        class Resource:
            def __init__(self, name, error=None): self.name, self.error = name, error
            def close(self):
                calls.append(self.name)
                if self.error is not None: raise self.error
        first = KeyboardInterrupt('close interrupted')
        with self.assertRaises(KeyboardInterrupt) as caught:
            host.close_resources(Resource('bridge', first), None,
                                 Resource('observer', OSError('GPIO error')),
                                 Resource('serial'), Resource('result'))
        self.assertIs(caught.exception, first)
        self.assertEqual(calls, ['bridge', 'observer', 'serial', 'result'])


if __name__ == '__main__':
    unittest.main()
