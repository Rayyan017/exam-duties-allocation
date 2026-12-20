import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class PersistenceTests(SimpleTestCase):
    """Data saved by one process must still be there for the next process."""

    def run_manage(self, env, *args):
        result = subprocess.run(
            [sys.executable, 'manage.py', *args],
            cwd=settings.BASE_DIR, env=env, capture_output=True, text=True, timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_data_survives_a_process_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {**os.environ, 'SQLITE_PATH': str(Path(folder) / 'persist.sqlite3')}
            self.run_manage(env, 'migrate', '--noinput')
            self.run_manage(
                env, 'shell', '-c',
                "from exams.models import Room; Room.objects.create(name='Persisted', capacity=10)",
            )
            output = self.run_manage(
                env, 'shell', '-c',
                "from exams.models import Room; "
                "print(Room.objects.filter(name='Persisted').count())",
            )
            self.assertEqual(output.splitlines()[-1], '1')