import base64
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from ndnc.apply import build_registration_job
from ndnc.cli import main


class ApplyFilesTests(unittest.TestCase):
    def test_bundle_is_available_to_registerer(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'print_image.ndn'
            source.write_text('put_image("sample.png")', encoding='utf-8')
            image = root / 'sample.png'
            image.write_bytes(os.urandom(100000))
            job = build_registration_job(source, files=[image])
            container = job['spec']['template']['spec']['containers'][0]
            env = {entry['name']: entry['value'] for entry in container['env']}
            chunks = [env[f'FUNCTION_PACKAGE_CHUNK_{i}'] for i in range(3)]
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(''.join(chunks)))) as archive:
                self.assertEqual(archive.read(source.name), source.read_bytes())
                self.assertEqual(archive.read(image.name), image.read_bytes())
            self.assertEqual(env['FUNCTION_SOURCE'], source.name)
            self.assertNotIn('FUNCTION_CODE', env)

            registerer = root / 'register.py'
            registerer.write_text('import os, pathlib\nprint(pathlib.Path(os.environ["FUNCTION_PACKAGE_PATH"]).stat().st_size)', encoding='utf-8')
            env['FUNCTION_PACKAGE_PATH'] = str(root / 'package.zip')
            command = container['command'][:]
            command[0] = sys.executable
            command[-1] = command[-1].replace('/app/register.py', str(registerer))
            subprocess.run(command, env={**os.environ, **env}, check=True, capture_output=True)
            with zipfile.ZipFile(root / 'package.zip') as archive:
                self.assertEqual(archive.read(image.name), image.read_bytes())

    def test_duplicate_or_missing_files_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'hello.py'
            source.write_text('def main(): pass', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'Duplicate package filename'):
                build_registration_job(source, files=[source])
            with self.assertRaises(FileNotFoundError):
                build_registration_job(source, files=[root / 'missing.png'])

    def test_cli_passes_multiple_files_and_requirements(self):
        argv = ['ndnc', 'apply', 'hello.py', '--files', 'a.png', 'b.png',
                '--requirements', 'requirements.txt', '--cpu', 'high']
        with patch.object(sys, 'argv', argv), patch('ndnc.apply.apply_function') as apply:
            main()
        apply.assert_called_once_with(Path('hello.py'), memory=None, cpu='high', bandwidth=None,
                                      requirements_path=Path('requirements.txt'),
                                      files=[Path('a.png'), Path('b.png')])


if __name__ == '__main__':
    unittest.main()
