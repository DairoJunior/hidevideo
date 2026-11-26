"""The frozen worker protocol must not depend on the Windows ANSI codepage."""
import importlib.util
import io
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent


class WorkerProtocolTest(unittest.TestCase):
    def test_unicode_paths_survive_ascii_only_stdout(self):
        spec = importlib.util.spec_from_file_location('hidez_worker_protocol', ROOT / 'standalone/image-engine/source/worker.py')
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        wire = io.BytesIO()
        # Frozen Python may inherit a restrictive redirected stdout on Windows.
        worker.PROTOCOL = io.TextIOWrapper(wire, encoding='ascii', errors='strict')
        expected = 'C:\\Users\\Jos\u00e9\\a\u00e7\u00e3o-\u6d4b\u8bd5\\foto.png'
        worker.send('result', data={'output': expected})
        worker.PROTOCOL.flush()
        message = json.loads(wire.getvalue().decode('utf-8'))
        self.assertEqual(message['data']['output'], expected)


if __name__ == '__main__':
    unittest.main()
