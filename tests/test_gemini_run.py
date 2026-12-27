"""Offline tests: fake gemini and key-command executables, temp config and state dirs."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'gemini-run'

FAKE_GEMINI = r'''#!/usr/bin/env python3
import json, os, sys, time, pathlib
base = pathlib.Path(__file__).resolve().parent
out = base / 'record.json'
if '--version' in sys.argv:
    print('0.0-fake'); sys.exit(0)
key = os.environ.get('GOOGLE_APPLICATION_CREDENTIALS', '')
settings = pathlib.Path(os.environ.get('GEMINI_CLI_HOME', '/nonexistent')) / '.gemini/settings.json'
rec = {'argv': sys.argv[1:], 'cwd': os.getcwd(), 'env': sorted(os.environ),
       'key_exists': os.path.exists(key), 'key_mode': oct(os.stat(key).st_mode & 0o777) if os.path.exists(key) else None,
       'key_path': key, 'api_key': os.environ.get('GOOGLE_API_KEY'), 'settings': json.loads(settings.read_text()) if settings.exists() else None,
       'vertex': os.environ.get('GOOGLE_GENAI_USE_VERTEXAI')}
out.write_text(json.dumps(rec))
if (base / 'sleep').exists(): time.sleep(float((base / 'sleep').read_text()))
print('agent answer')
'''

FAKE_KEYCMD = r'''#!/usr/bin/env python3
import sys, pathlib
base = pathlib.Path(__file__).resolve().parent
if (base / 'keycmd-fail').exists(): print('vault locked', file=sys.stderr); sys.exit(1)
assert sys.argv[1] == 'read' and sys.argv[2] == 'item with spaces'
pathlib.Path(sys.argv[3]).write_text('{"type": "service_account"}')
'''


class GeminiRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.cfg = base / 'cfg'
        self.cfg.mkdir()
        self.state = base / 'state'
        self.ws = base / 'project'
        self.ws.mkdir()
        self.out = base / 'record.json'
        for name, body in (('gemini', FAKE_GEMINI), ('keycmd', FAKE_KEYCMD)):
            path = base / name
            path.write_text(body)
            path.chmod(0o755)
        self.env = dict(os.environ, GEMINI_RUN_CONFIG_DIR=str(self.cfg), GEMINI_RUN_STATE_DIR=str(self.state),
                        GEMINI_RUN_GEMINI_CMD=str(base / 'gemini'),
                        FAKE_OUT=str(self.out), CALLER_API_KEY='must-not-leak')

    def tearDown(self):
        self.tmp.cleanup()

    def configure(self, **extra):
        lines = ['GOOGLE_CLOUD_PROJECT=demo-project', 'GOOGLE_CLOUD_LOCATION=global',
                 '''GEMINI_RUN_KEY_COMMAND=%s read "item with spaces" {out}''' % (self.out.parent / 'keycmd')]
        lines = [l for l in lines if not (extra.get('GEMINI_RUN_KEY_FILE') and l.startswith('GEMINI_RUN_KEY_COMMAND'))]
        lines += ['%s=%s' % kv for kv in extra.items()]
        (self.cfg / 'env').write_text('\n'.join(lines) + '\n')

    def run_tool(self, *args, code=0, env=None):
        result = subprocess.run([sys.executable, str(SCRIPT), *args], env=env or self.env,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def record(self):
        return json.loads(self.out.read_text())

    def test_unconfigured_is_reported_not_run(self):
        self.assertIn('NOT READY', self.run_tool('status', code=2))
        self.assertIn('not configured', self.run_tool('run', '--workspace', str(self.ws), 'x', code=2))
        self.assertFalse(self.out.exists())

    def test_run_edit_mode_minimal_env_and_key_removed(self):
        self.configure(GEMINI_RUN_MODEL_FLASH='flash-model-id')
        text = self.run_tool('run', '--workspace', str(self.ws), 'fix the bug')
        self.assertIn('agent answer', text)
        rec = self.record()
        argv = rec['argv']
        self.assertEqual(argv[argv.index('-p') + 1], 'fix the bug')
        self.assertEqual(argv[argv.index('--approval-mode') + 1], 'auto_edit')
        self.assertEqual(argv[argv.index('-m') + 1], 'flash-model-id')
        self.assertIn('--skip-trust', argv)
        self.assertEqual(Path(rec['cwd']).resolve(), self.ws.resolve())
        self.assertNotIn('CALLER_API_KEY', rec['env'])
        self.assertEqual(rec['vertex'], 'true')
        self.assertTrue(rec['key_exists'])
        self.assertEqual(rec['key_mode'], '0o600')
        self.assertFalse(os.path.exists(rec['key_path']))
        self.assertFalse(rec['settings']['privacy']['usageStatisticsEnabled'])
        self.assertEqual(rec['settings']['security']['auth']['selectedType'], 'vertex-ai')
        log = (self.state / 'runs.log').read_text().splitlines()
        self.assertEqual(json.loads(log[-1])['mode'], 'edit')
        self.assertNotIn('fix the bug', log[-1])

    def test_modes_model_passthrough_worktree_and_stdin(self):
        self.configure(GEMINI_RUN_MODEL_PRO='pro-id')
        self.run_tool('run', '--workspace', str(self.ws), '--readonly', '--model', 'pro', 'look')
        argv = self.record()['argv']
        self.assertEqual(argv[argv.index('--approval-mode') + 1], 'plan')
        self.assertEqual(argv[argv.index('-m') + 1], 'pro-id')
        self.run_tool('run', '--workspace', str(self.ws), '--yolo', '--model', 'explicit-id', '--worktree', 'w1', 'go')
        argv = self.record()['argv']
        self.assertEqual(argv[argv.index('--approval-mode') + 1], 'yolo')
        self.assertEqual(argv[argv.index('-m') + 1], 'explicit-id')
        self.assertEqual(argv[argv.index('-w') + 1], 'w1')
        result = subprocess.run([sys.executable, str(SCRIPT), 'run', '--workspace', str(self.ws), '-'],
                                input='from stdin', env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.record()['argv']
        self.assertEqual(argv[argv.index('-p') + 1], 'from stdin')
        self.assertNotIn('-m', argv)   # flash not configured: CLI default

    def test_denied_workspaces(self):
        self.configure()
        denied = self.cfg / 'secret-project'
        denied.mkdir()
        (self.cfg / 'deny-paths').write_text(str(denied) + '\n')
        self.assertIn('REFUSED', self.run_tool('run', '--workspace', str(denied), 'x', code=3))
        self.assertIn('REFUSED', self.run_tool('run', '--workspace', str(Path.home()), 'x', code=3))
        self.assertFalse(self.out.exists())

    def test_key_failure_and_timeout(self):
        self.configure()
        (self.out.parent / 'keycmd-fail').touch()
        self.assertIn('did not write the key', self.run_tool('run', '--workspace', str(self.ws), 'x', code=4))
        (self.out.parent / 'keycmd-fail').unlink()
        (self.out.parent / 'sleep').write_text('5')
        self.assertIn('timed out', self.run_tool('run', '--workspace', str(self.ws), '--timeout', '1', 'x', code=124))

    def test_key_file_source_and_bad_configs(self):
        key = self.cfg / 'sa.json'
        key.write_text('{"type": "service_account"}')
        key.chmod(0o644)
        self.configure(GEMINI_RUN_KEY_FILE=str(key))
        self.assertIn('readable by other users', self.run_tool('run', '--workspace', str(self.ws), 'x', code=4))
        key.chmod(0o600)
        self.run_tool('run', '--workspace', str(self.ws), 'x')
        rec = self.record()
        self.assertEqual(rec['key_path'], str(key))
        self.assertTrue(key.exists())          # a user-provided key file is never deleted
        (self.cfg / 'env').write_text('GOOGLE_CLOUD_PROJECT=p\nGOOGLE_CLOUD_LOCATION=global\n')
        self.assertIn('set GEMINI_RUN_KEY_COMMAND or GEMINI_RUN_KEY_FILE', self.run_tool('status', code=2))
        (self.cfg / 'env').write_text('GOOGLE_CLOUD_PROJECT=p\nGOOGLE_CLOUD_LOCATION=global\nGEMINI_RUN_KEY_COMMAND=cat x\n')
        self.assertIn('must contain {out}', self.run_tool('run', '--workspace', str(self.ws), 'x', code=2))
        (self.cfg / 'env').write_text('GOOGLE_CLOUD_PROJECT=p\nGOOGLE_CLOUD_LOCATION=global\nGEMINI_RUN_KEY_COMMAND=c {out}\nGEMINI_RUN_KEY_FILE=/k\n')
        self.assertIn('only one of', self.run_tool('status', code=2))

    def test_api_key_mode(self):
        (self.cfg / 'env').write_text(
            'GEMINI_RUN_AUTH=api-key\n'
            '''GEMINI_RUN_KEY_COMMAND=%s read "item with spaces" {out}\n''' % (self.out.parent / 'keycmd'))
        self.run_tool('run', '--workspace', str(self.ws), 'x')
        env = self.record()['env']
        self.assertEqual(self.record()['api_key'], '{"type": "service_account"}')
        self.assertIn('GOOGLE_GENAI_USE_VERTEXAI', env)
        for name in ('GOOGLE_APPLICATION_CREDENTIALS', 'GOOGLE_CLOUD_PROJECT', 'GOOGLE_CLOUD_LOCATION'):
            self.assertNotIn(name, env)
        (self.cfg / 'env').write_text('GEMINI_RUN_AUTH=bogus\n')
        self.assertIn('must be service-account or api-key', self.run_tool('status', code=2))

    def test_status_ready(self):
        self.configure()
        self.assertIn('READY', self.run_tool('status'))


if __name__ == '__main__':
    unittest.main()
