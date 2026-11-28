"""``python -m litcli`` is the module-entry twin of the console script, and how a frozen build starts."""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from litcli._version import __version__

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ModuleEntryTest(unittest.TestCase):
    def test_version_through_the_module_entry(self):
        done = subprocess.run([sys.executable, "-m", "litcli", "--version"],
                              cwd=ROOT, capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout.strip(), f"litcli {__version__}")
