# SPDX-License-Identifier: Apache-2.0
"""Static least-privilege and trigger checks for the local workflow files."""
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


class Workflows(unittest.TestCase):
    def setUp(self):
        self.files = {f.stem: yaml.safe_load(f.read_text(encoding="utf-8"))
                      for f in WORKFLOWS.glob("*.y*ml")}

    def test_write_access(self):
        writes = []
        for name, config in self.files.items():
            self.assertEqual(config['permissions'], {'contents': 'read'})
            self.assertNotIn('pull_request_target', config['on'])
            for job, spec in config['jobs'].items():
                rights = spec.get('permissions', config['permissions'])
                if rights != {'contents': 'read'}:
                    self.assertEqual(rights, {'contents': 'write'})
                    writes.append((name, job))
        self.assertEqual(sorted(writes), [('record-board-test', 'record'), ('release', 'publish')])

    def test_release_stages(self):
        cfg = self.files['release']
        jobs = cfg['jobs']
        self.assertEqual(cfg['on']['push'], {'tags': ['V*']})
        self.assertIn('triggering_actor == github.actor', jobs['validate']['if'])
        self.assertEqual((jobs['build']['needs'], jobs['publish']['needs']), ('validate', 'build'))
        # A manual candidate build never reaches the publish job.
        self.assertEqual(jobs['publish']['if'], "github.event_name == 'push'")
        # Files are compared with GitHub before the release becomes public.
        script = (ROOT / 'scripts/publish-release.sh').read_text()
        self.assertLess(script.index('release.py remote'), script.index('--draft=false'))

    def test_board_test_record(self):
        cfg = self.files['record-board-test']
        self.assertEqual(set(cfg['on']), {'workflow_dispatch'})
        inputs = cfg['on']['workflow_dispatch']['inputs']
        for name in ('version', 'image_sha256', 'tested'):
            self.assertIs(inputs[name]['required'], True)
        job = cfg['jobs']['record']
        for condition in ("github.ref == 'refs/heads/master'", "github.actor_id == '49704703'",
                          "github.triggering_actor == github.actor"):
            self.assertIn(condition, job['if'])
        # Inputs reach the shell only through the environment.
        for config in self.files.values():
            for spec in config['jobs'].values():
                for step in spec['steps']:
                    self.assertNotIn('${{', step.get('run', ''))

    def test_ci_files_and_pr_head(self):
        ci = self.files['ci']
        self.assertEqual(ci['on']['pull_request']['branches'], ['master'])
        self.assertIn('edited', ci['on']['pull_request']['types'])
        job = ci['jobs']['commit-message']['steps']
        selected = job[0]['with']['sparse-checkout'].splitlines()
        self.assertTrue(set(['rootfs', 'scripts', 'tests', '.github', '.githooks']) <= set(selected))
        self.assertIn('board-support/ti-u-boot-2026.01+git/board/ti/am62lx', selected)
        for package in ('gcc', 'libfdt-dev', 'zlib1g-dev', 'device-tree-compiler'):
            self.assertIn(package, job[1]['run'].split())
        self.assertEqual(job[0]['with']['fetch-depth'], 0)
        for key, field in [('PR_TITLE', 'title'), ('BASE', 'base.sha'), ('HEAD', 'head.sha')]:
            self.assertIn('github.event.pull_request.' + field,
                          next(s for s in job if 'PR_TITLE' in s.get('env', {}))['env'][key])
        ref = ci['jobs']['validate-release']['steps'][0]['with']['ref']
        self.assertIn("github.event.pull_request.head.sha", ref)

    def test_pinned_actions(self):
        for config in self.files.values():
            for spec in config['jobs'].values():
                for step in spec['steps']:
                    if 'uses' in step:
                        self.assertRegex(step['uses'], r'^[^@]+@[0-9a-f]{40}$')
                        if step['uses'].startswith('actions/checkout@'):
                            self.assertIs(step['with']['persist-credentials'], False)

    def test_image_only_by_request(self):
        ci = self.files["ci"]
        choice = ci["on"]["workflow_dispatch"]["inputs"]["build_image"]
        self.assertEqual(choice["type"], "boolean")
        self.assertIs(choice["default"], False)
        steps = ci["jobs"]["build-bsp"]["steps"]
        images = [s for s in steps if "ci_image.py" in s.get("run", "")]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["if"], "github.event_name == 'workflow_dispatch' && inputs.build_image == true")
        self.assertIn("--download", images[0]["run"])
        paths = [s["with"]["path"] for s in steps if s.get("uses", "").startswith("actions/upload-artifact@")]
        self.assertEqual(paths, ["${{ runner.temp }}/build/components.sha256"])
