"""Offline selection and executable discovery regression tests."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


def load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cli = load_module('ghostlink_cli_safety', 'ghostlink-cli.py')
try:
    gui = load_module('ghostlink_gui_safety', 'ghostlink-gui.py')
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    gui = None


@unittest.skipIf(gui is None, 'PySide6 required')
class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.live = {'instance': 'lasvegas-s405-i01', 'load': 15}
        self.cached = {**self.live, 'load': None, 'cached_at': 1}
        self.other = {'instance': 'lasvegas-s405-i02', 'load': 25}

    def check_selection(self, inventory, selection, allowed):
        window = Mock()
        window._busy = window._directory_busy = False
        window.worker_thread = window.directory_thread = None
        window.current_servers = inventory
        window.server_combo.currentData.return_value = selection
        window._selected_server = lambda: gui.MainWindow._selected_server(window)
        with patch.object(gui, 'QMessageBox'), patch.object(
            gui, 'resolve_hostname', return_value='192.0.2.1'
        ) as resolve:
            gui.MainWindow._connect_clicked(window)
        if allowed:
            window._start_worker.assert_called_once()
            resolve.assert_called_once()
        else:
            window._start_worker.assert_not_called()
            resolve.assert_not_called()
        self.assertEqual(window.network.mock_calls, [])

    def test_live_automatic(self):
        self.check_selection([self.live, self.other], {'automatic': True}, True)

    def test_cached_automatic(self):
        self.check_selection([self.cached], {'automatic': True}, False)

    def test_mixed_automatic(self):
        self.check_selection([self.live, self.cached], {'automatic': True}, False)

    def test_empty_automatic(self):
        self.check_selection([], {'automatic': True}, False)

    def test_live_manual(self):
        self.check_selection([self.live], {'automatic': False, **self.live}, True)

    def test_cached_manual(self):
        self.check_selection([self.cached], {'automatic': False, **self.cached}, True)

    def test_stale_endpoint(self):
        self.check_selection([self.other], {'automatic': False, **self.live}, False)

    def test_outdated_load(self):
        self.check_selection([self.cached], {'automatic': False, **self.live}, False)

    def test_invalid_hostname(self):
        invalid = {'instance': 'invalid/hostname', 'load': 10}
        self.check_selection([invalid], {'automatic': False, **invalid}, False)

    def test_missing_selection(self):
        self.check_selection([self.live], None, False)


class DiscoveryCases:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='ghostlink-override-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.fallback = self.root / 'cyberghostvpn'
        self.valid = self.root / 'explicit-client'
        self.nonexec = self.root / 'non-executable'
        for path in (self.fallback, self.valid, self.nonexec):
            path.write_text('#!/bin/sh\nexit 0\n')
            path.chmod(0o600 if path == self.nonexec else 0o700)

    def check_discovery(self, override, expected, status):
        with patch.dict(os.environ, {'PATH': str(self.root)}):
            os.environ.pop('CYBERGHOST_BIN', None)
            if override is not None:
                os.environ['CYBERGHOST_BIN'] = str(override)
            result = self.module.discover_cyberghost_binary()
        self.assertEqual(result, (expected, status) if self.module is gui else expected)

    def test_valid_override(self):
        self.check_discovery(self.valid, self.valid, '$CYBERGHOST_BIN')

    def test_missing_override(self):
        self.check_discovery(self.root / 'missing', None, 'Invalid $CYBERGHOST_BIN override')

    def test_nonexecutable_override(self):
        self.check_discovery(self.nonexec, None, 'Invalid $CYBERGHOST_BIN override')

    def test_directory_override(self):
        self.check_discovery(self.root, None, 'Invalid $CYBERGHOST_BIN override')

    def test_unset_override(self):
        self.check_discovery(None, self.fallback, 'PATH')


class CliDiscoveryTests(DiscoveryCases, unittest.TestCase):
    module = cli


@unittest.skipIf(gui is None, 'PySide6 required')
class GuiDiscoveryTests(DiscoveryCases, unittest.TestCase):
    module = gui
