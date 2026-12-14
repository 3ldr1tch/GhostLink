import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
from ghostlink_directory import CyberGhostDirectory

class DirectoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = CyberGhostDirectory(Path('/fake/client'), Path('/fake/home'))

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

if __name__ == '__main__':
    unittest.main()
