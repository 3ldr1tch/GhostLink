"""Offline NetworkManager update and rollback fault injection."""
import subprocess
import unittest
from unittest.mock import patch
from test_safety import cli, gui


class RollbackCases:
    def setUp(self):
        self.before = {'remote': 'old.example:443', 'data-ciphers': 'AES-256-GCM:AES-128-GCM'}
        self.state = dict(self.before)
        self.vpn = self.module.NetworkManagerVPN('test-profile')
        self.fault = None
        self.calls = []
        self.reads = 0
        self.adds = 0
        self.patcher = patch.object(self.module, self.runner, side_effect=self.command)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def command(self, args, timeout=60, **kwargs):
        self.calls.append(args)
        if args[1] == '--escape':
            self.reads += 1
            if self.fault == 'read_failure' and self.reads >= 2:
                raise subprocess.TimeoutExpired(args, timeout)
            return subprocess.CompletedProcess(args, 0, ','.join(f'{k}={v}' for k,v in self.state.items()), '')
        assert args[:4] == ['nmcli', 'connection', 'modify', 'test-profile'], args
        op, value = args[4:]
        if op == '-vpn.data':
            assert value == 'remote'
            self.state.pop('remote', None)
            if self.fault == 'remove_timeout' and self.adds == 0:
                raise subprocess.TimeoutExpired(args, timeout)
        else:
            assert op == '+vpn.data' and value.startswith('remote=')
            self.adds += 1
            if self.fault in ('add_failure', 'rollback_failure', 'rollback_mismatch') and self.adds == 1:
                return subprocess.CompletedProcess(args, 1, '', 'simulated failure')
            if self.fault == 'rollback_failure' and self.adds == 2:
                return subprocess.CompletedProcess(args, 1, '', 'simulated failure')
            self.state['remote'] = value.split('=',1)[1]
            if self.fault == 'add_timeout' and self.adds == 1:
                raise subprocess.TimeoutExpired(args, timeout)
            if (self.fault == 'wrong_remote' and self.adds == 1) or (self.fault == 'rollback_mismatch' and self.adds == 2):
                self.state['remote'] = 'wrong.example:443'
            if self.fault == 'unrelated_change' and self.adds == 1:
                self.state['data-ciphers'] = 'changed'
        return subprocess.CompletedProcess(args, 0, '', '')

    def check_failure(self, fault, restored=True):
        self.fault = fault
        with self.assertRaisesRegex(RuntimeError, 'restored and verified' if restored else 'rollback failed or could not be verified'):
            self.vpn.set_remote('new.example')
        if restored:
            self.assertEqual(self.state, self.before)
        self.assertFalse(any('up' in args for args in self.calls))

    def test_success(self):
        self.assertEqual(self.vpn.set_remote('new.example'), 'new.example:443')
        self.assertEqual(self.state, {**self.before, 'remote': 'new.example:443'})

    def test_add_failure(self): self.check_failure('add_failure')
    def test_add_timeout(self): self.check_failure('add_timeout')
    def test_remove_timeout(self): self.check_failure('remove_timeout')
    def test_wrong_remote(self): self.check_failure('wrong_remote')
    def test_rollback_failure(self): self.check_failure('rollback_failure', False)
    def test_rollback_mismatch(self): self.check_failure('rollback_mismatch', False)
    def test_read_failure(self): self.check_failure('read_failure', False)
    def test_unrelated_change(self):
        self.check_failure('unrelated_change', False)
        self.assertEqual(self.state['remote'], self.before['remote'])
        self.assertEqual(self.state['data-ciphers'], 'changed')

    def test_missing_original_remote(self):
        del self.state['remote']
        with self.assertRaisesRegex(RuntimeError, 'no changes made'):
            self.vpn.set_remote('new.example')
        self.assertEqual(len(self.calls), 1)


class CliRollbackTests(RollbackCases, unittest.TestCase):
    module = cli
    runner = 'run'


@unittest.skipIf(gui is None, 'PySide6 required')
class GuiRollbackTests(RollbackCases, unittest.TestCase):
    module = gui
    runner = 'run_command'
