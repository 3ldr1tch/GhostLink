"""Offline Qt integration tests for GhostLink's real worker lifecycle."""
import importlib.util
import os
from pathlib import Path
import sys
import threading
import time
import faulthandler
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication, QMainWindow, QComboBox, QPushButton, QLabel
    from PySide6.QtCore import QObject, Slot, QCoreApplication, QEvent
except ImportError as exc:
    raise unittest.SkipTest('PySide6/QtTest required: ' + str(exc))

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location('ghostlink_gui_test', ROOT / 'ghostlink-gui.py')
gui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gui)


class Receiver(QObject):
    def __init__(self, parent, callback):
        super().__init__(parent)
        self.callback = callback

    @Slot(object)
    def success(self, value):
        self.callback(value, 'success')

    @Slot(str)
    def failure(self, value):
        self.callback(value, 'failure')


class Harness(gui.MainWindow):
    def __init__(self):
        # Deliberately bypass startup, real tray and all network operations.
        QMainWindow.__init__(self)
        self.worker_thread = self.worker = None
        self.directory_thread = self.directory_worker = None
        self._busy = self._directory_busy = self._quitting = False
        self._tray_state = 'connected'
        self.tray = Mock()
        self.tray_disconnect = QPushButton(self)
        self.status_value = QLabel(self)
        for name in ('country_combo', 'city_combo', 'server_combo'):
            combo = QComboBox(self)
            combo.addItem('placeholder')
            combo.addItem('test', 'test')
            combo.setCurrentIndex(1)
            setattr(self, name, combo)
        for name in ('saved_connect_button', 'disconnect_button', 'connect_button', 'refresh_button'):
            setattr(self, name, QPushButton(self))
        self._update_controls()

    def _poll_tray(self):
        pass

    def close(self):
        # Record the quit path without closing the test application.
        self.close_called = True
        return True


class WorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.w = Harness()
        self.w.close_called = False
        self.gates = []
        self.results = []
        self.receivers = []
        faulthandler.dump_traceback_later(20, exit=True)

    def until(self, predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.005)
        self.fail('Timed out waiting for Qt worker state')

    def tearDown(self):
        for gate in self.gates:
            gate.set()
        self.until(lambda: self.w.worker_thread is None and self.w.directory_thread is None)
        self.w.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        faulthandler.cancel_dump_traceback_later()

    def start(self, kind, fail=False):
        gate, entered = threading.Event(), threading.Event()
        self.gates.append(gate)
        directory = kind == 'directory'
        setter = self.w._set_directory_busy if directory else self.w._set_busy
        starter = self.w._start_directory_worker if directory else self.w._start_worker
        def operation():
            entered.set()
            if not gate.wait(15):
                raise RuntimeError('test gate timeout')
            if fail:
                raise RuntimeError('simulated failure')
            return kind
        def complete(value, outcome):
            self.results.append((kind, outcome, value))
            setter(False)
        setter(True)
        receiver = Receiver(self.w, complete)
        self.receivers.append(receiver)
        starter(operation, receiver.success, receiver.failure)
        self.until(entered.is_set)
        return gate

    def idle(self, kind):
        return getattr(self.w, 'directory_thread' if kind == 'directory' else 'worker_thread') is None

    def test_independent_directory(self):
        self.start('directory')
        self.assertTrue(self.w.saved_connect_button.isEnabled())
        self.assertTrue(self.w.disconnect_button.isEnabled())
        self.assertFalse(self.w.refresh_button.isEnabled())

    def test_simultaneous_workers(self):
        d = self.start('directory')
        v = self.start('vpn')
        d.set()
        self.until(lambda: self.idle('directory'))
        self.assertFalse(self.idle('vpn'))
        self.assertFalse(self.w.saved_connect_button.isEnabled())
        self.assertTrue(self.w.refresh_button.isEnabled())
        v.set()
        self.until(lambda: self.idle('vpn'))

    def duplicate(self, kind):
        self.start(kind)
        attr = 'directory_thread' if kind == 'directory' else 'worker_thread'
        original = getattr(self.w, attr)
        starter = self.w._start_directory_worker if kind == 'directory' else self.w._start_worker
        operation = Mock()
        starter(operation, Mock(), Mock())
        self.assertIs(getattr(self.w, attr), original)
        self.app.processEvents()
        time.sleep(0.05)
        self.app.processEvents()
        operation.assert_not_called()

    def test_duplicate_directory(self):
        self.duplicate('directory')

    def test_duplicate_vpn(self):
        self.duplicate('vpn')

    def isolation(self, kind, other):
        gate = self.start(kind, fail=True)
        self.start(other)
        gate.set()
        self.until(lambda: self.idle(kind))
        self.assertIn((kind, 'failure', 'simulated failure'), self.results)
        self.assertFalse(self.idle(other))

    def test_directory_failure_isolation(self):
        self.isolation('directory', 'vpn')

    def test_vpn_failure_isolation(self):
        self.isolation('vpn', 'directory')

    def cleanup(self, fail):
        for kind in ('directory', 'vpn'):
            gate = self.start(kind, fail=fail)
            gate.set()
            self.until(lambda: self.idle(kind))
            self.assertIsNone(self.w.directory_worker if kind == 'directory' else self.w.worker)
            self.assertIn((kind, 'failure' if fail else 'success', 'simulated failure' if fail else kind), self.results)
            self.assertTrue(self.w.refresh_button.isEnabled())
            self.assertTrue(self.w.saved_connect_button.isEnabled())
            self.assertTrue(self.w.connect_button.isEnabled())

    def test_success_cleanup(self):
        self.cleanup(False)

    def test_failure_cleanup(self):
        self.cleanup(True)

    def blocked_quit(self, *kinds):
        for kind in kinds:
            self.start(kind)
        # Clear busy flags to exercise the thread-reference guard itself.
        self.w._set_busy(False)
        self.w._set_directory_busy(False)
        self.w._quit_app()
        self.assertFalse(self.w._quitting)
        self.assertFalse(self.w.close_called)
        self.w.tray.showMessage.assert_called_once()
        self.assertFalse(self.w.connect_button.isEnabled())

    def test_shutdown_directory(self):
        self.blocked_quit('directory')

    def test_shutdown_vpn(self):
        self.blocked_quit('vpn')

    def test_shutdown_both(self):
        self.blocked_quit('directory', 'vpn')

    def test_shutdown_after_completion(self):
        gate = self.start('vpn')
        gate.set()
        self.until(lambda: self.idle('vpn'))
        # Intercept application quit so the suite can continue.
        with patch.object(gui.QApplication, 'instance', return_value=Mock()) as instance:
            self.w._quit_app()
            instance.return_value.quit.assert_called_once()
        self.assertTrue(self.w._quitting)
        self.assertTrue(self.w.close_called)
