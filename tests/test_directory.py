import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from ghostlink_directory import CyberGhostDirectory, live_server_pool

class DirectoryTests(unittest.TestCase):
    def setUp(self):
        sleeper = patch("ghostlink_directory.time.sleep")
        sleeper.start()
        self.addCleanup(sleeper.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = CyberGhostDirectory(Path('/fake/client'), Path('/fake/home'), Path(temp.name))

    def response(self, output, code=0):
        return subprocess.CompletedProcess([], code, output, '')

    @patch('ghostlink_directory.subprocess.run')
    def test_countries(self, run):
        run.return_value = self.response('| 1 | United States | US |\n| 2 | Andorra | AD |')
        self.assertEqual(self.directory.countries(), [{'code':'ad','name':'Andorra'}, {'code':'us','name':'United States'}])
        self.assertEqual(run.call_args.args[0], ['env','HOME=/fake/home','/fake/client','--openvpn','--traffic','--country-code'])

    @patch('ghostlink_directory.subprocess.run')
    def test_cities(self, run):
        run.return_value = self.response('| 1 | Berlin | 109 | 60% |')
        self.assertEqual(self.directory.get_cities('DE'), [{'name':'Berlin','instances':109,'load':60}])
        self.assertEqual(run.call_args.args[0][-3:], ['--traffic','--country-code','de'])

    @patch('ghostlink_directory.subprocess.run')
    def test_city_ranges(self, run):
        run.return_value = self.response('| 1 | Negative | -1 | 10% |\n| 2 | Low | 1 | -1% |\n| 3 | High | 1 | 101% |\n| 4 | Zero | 0 | 0% |\n| 5 | Full | 1 | 100% |')
        self.assertEqual(self.directory.get_cities('de'), [
            {'name':'Zero','instances':0,'load':0}, {'name':'Full','instances':1,'load':100}])

    @patch('ghostlink_directory.subprocess.run')
    def test_invalid_city_retry(self, run):
        run.side_effect = [self.response('| 1 | Invalid | -1 | 101% |'), self.response('| 1 | Berlin | 1 | 10% |')]
        self.assertEqual(self.directory.get_cities('de'), [{'name':'Berlin','instances':1,'load':10}])
        self.assertEqual(run.call_count, 2)

    @patch('ghostlink_directory.subprocess.run')
    def test_servers(self, run):
        run.return_value = self.response('| 1 | Berlin | berlin-s405-i01 | 583% |\n| 2 | Berlin | berlin-s405-i02 | 71% |\n| 3 | Berlin | berlin-s405-i03 | 26% |\n| 4 | Berlin | invalid | 1% |')
        self.assertEqual(self.directory.servers('DE','Berlin'), [{'instance':'berlin-s405-i03','load':26},{'instance':'berlin-s405-i02','load':71}])
        self.assertEqual(run.call_args.args[0][-5:], ['--traffic','--country-code','de','--city','berlin'])

    @patch('ghostlink_directory.subprocess.run')
    def test_error(self, run):
        run.return_value = self.response('error 999',1)
        with self.assertRaisesRegex(RuntimeError,'999'):
            self.directory.get_countries()

    @patch('ghostlink_directory.subprocess.run')
    def test_empty(self, run):
        run.return_value = self.response('')
        with self.assertRaises(RuntimeError):
            self.directory.get_servers('de','berlin')

    @patch('ghostlink_directory.subprocess.run')
    def test_retry_999(self, run):
        run.side_effect = [self.response('error 999', 1), self.response('| 1 | Germany | DE |')]
        self.assertEqual(self.directory.countries()[0]['code'], 'de')
        self.assertEqual(run.call_count, 2)

    @patch('ghostlink_directory.subprocess.run')
    def test_timeout_recovery(self, run):
        run.side_effect = [subprocess.TimeoutExpired('client', 15), self.response('| 1 | Germany | DE |')]
        self.directory.countries()
        self.assertEqual(run.call_count, 2)

    @patch('ghostlink_directory.subprocess.run')
    def test_permanent(self, run):
        run.return_value = self.response('invalid argument', 2)
        with self.assertRaisesRegex(RuntimeError, 'not retried'):
            self.directory.countries()
        self.assertEqual(run.call_count, 1)

    @patch('ghostlink_directory.subprocess.run')
    def test_exhaustion(self, run):
        run.return_value = self.response('error 999', 1)
        with self.assertRaisesRegex(RuntimeError, '3 attempt'):
            self.directory.countries()
        self.assertEqual(run.call_count, 3)

    @patch('ghostlink_directory.subprocess.run')
    def test_empty_recovery(self, run):
        run.side_effect = [self.response(''), self.response('| 1 | Germany | DE |')]
        self.directory.countries()
        self.assertEqual(run.call_count, 2)

    @patch('ghostlink_directory.subprocess.run')
    def test_missing_binary(self, run):
        run.side_effect = FileNotFoundError()
        with self.assertRaisesRegex(RuntimeError, 'could not execute'):
            self.directory.countries()
        self.assertEqual(run.call_count, 1)

    @patch('ghostlink_directory.subprocess.run')
    def test_cache_recovery(self, run):
        run.return_value = self.response('| 1 | Germany | DE |')
        self.directory.countries()
        run.return_value = self.response('error 999', 1)
        other = CyberGhostDirectory(Path('/fake/client'), Path('/fake/home'), self.directory.cache_dir)
        self.assertIn('cached_at', other.countries()[0])
        with self.assertRaises(RuntimeError):
            other.cities('de')

    @patch('ghostlink_directory.subprocess.run')
    def test_corrupt_cache(self, run):
        run.return_value = self.response('| 1 | Germany | DE |')
        self.directory.countries()
        next(self.directory.cache_dir.glob('*.json')).write_text('broken')
        run.return_value = self.response('error 999', 1)
        with self.assertRaises(RuntimeError):
            self.directory.countries()

    @patch('ghostlink_directory.subprocess.run')
    def test_cached_loads_removed(self, run):
        run.return_value = self.response('| 1 | Berlin | 2 | 60% |')
        self.directory.get_cities('de')
        run.return_value = self.response('| 1 | Berlin | berlin-s405-i01 | 70% |')
        self.directory.get_servers('de', 'Berlin')
        run.return_value = self.response('error 999', 1)
        for row in self.directory.get_cities('de') + self.directory.get_servers('de', 'Berlin'):
            self.assertIsNone(row['load'])
            self.assertIn('cached_at', row)

    def test_live_pool(self):
        rows = [{'instance': 'berlin-s405-i01', 'load': 70},
                {'instance': 'berlin-s405-i02', 'load': 20}]
        self.assertEqual(live_server_pool(rows, 1), [rows[1]])
        self.assertEqual(live_server_pool([rows[0], {**rows[1], 'cached_at': 1}]), [])
        self.assertEqual(live_server_pool([{**rows[0], 'load': None}]), [])

if __name__ == '__main__':
    unittest.main()
