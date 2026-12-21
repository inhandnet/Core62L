# SPDX-License-Identifier: Apache-2.0
"""Real temporary Git objects and signatures. No network or user keyring."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest import mock
import unittest

import test_package_release as fixture

sys.path.insert(0, str(fixture.SCRIPTS))
import release_gate as gate


class Gate(unittest.TestCase):
    def setUp(self):
        self.fx = fx = fixture.Package()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        fx.stage()
        fx.git('update-ref', 'refs/remotes/origin/master', fx.commit)
        self.env = dict(GITHUB_REPOSITORY=gate.checks.REPO, GITHUB_REPOSITORY_ID=gate.REPO_ID,
                        GITHUB_ACTOR_ID=gate.OWNER_ID, GITHUB_TRIGGERING_ACTOR='reviewer',
                        GITHUB_ACTOR='reviewer', GITHUB_SHA=fx.commit, GITHUB_RUN_ATTEMPT='1',
                        GITHUB_EVENT_NAME='workflow_dispatch', GITHUB_REF='refs/heads/master')
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(fx.root)
        patch = mock.patch.dict(os.environ, fx.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def test_tag(self):
        env = dict(self.env, GITHUB_EVENT_NAME='push', GITHUB_REF='refs/tags/' + fixture.TAG)
        self.assertEqual(gate.source(env, fixture.TAG, 'push'), self.fx.commit)
        with self.assertRaises(gate.checks.Invalid):
            gate.source(dict(env, GITHUB_REF='refs/tags/V2.0.0'), fixture.TAG, 'push')

    def test_event_denials(self):
        cases = dict(GITHUB_REPOSITORY='org/other', GITHUB_REPOSITORY_ID='1', GITHUB_ACTOR_ID='0',
                     GITHUB_TRIGGERING_ACTOR='stranger', GITHUB_SHA='0'*40, GITHUB_RUN_ATTEMPT='2',
                     GITHUB_EVENT_NAME='pull_request', GITHUB_REF='refs/heads/topic')
        for key, value in cases.items():
            with self.subTest(field=key), self.assertRaises(gate.checks.Invalid):
                gate.publish(dict(self.env, **{key: value}), fixture.TAG, '1', 'a'*64, 'a'*64,
                             request=lambda _: self.fail('should not reach the API'))
        for tag in ('v1.2.3', 'V01.0.0', 'V1.0.0-rc', '--help'):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                gate.source(self.env, tag, 'workflow_dispatch')

    def test_lightweight(self):
        self.fx.git('tag', '-f', fixture.TAG)
        with self.assertRaises(gate.checks.Invalid):
            gate.source(self.env, fixture.TAG, 'workflow_dispatch')

    def test_unmerged(self):
        other = self.fx.git('commit-tree', 'HEAD^{tree}', '-m', 'disconnected')
        self.fx.git('update-ref', 'refs/remotes/origin/master', other)
        with self.assertRaises(subprocess.CalledProcessError):
            gate.source(dict(self.env, GITHUB_EVENT_NAME='push', GITHUB_REF='refs/tags/' + fixture.TAG),
                        fixture.TAG, 'push')

    def test_verified_draft(self):
        fx = self.fx
        fx.cli()
        assets = fx.output / 'assets'
        home = fx.root / 'ephemeral'
        home.mkdir(mode=0o700)
        gpg = ['gpg', '--batch', '--no-options', '--homedir', str(home)]
        def run(*args):
            return subprocess.check_output(gpg + list(args), stderr=subprocess.PIPE, timeout=20)
        self.addCleanup(subprocess.run, ['gpgconf', '--homedir', str(home), '--kill', 'gpg-agent'],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        run('--pinentry-mode', 'loopback', '--passphrase', '', '--quick-gen-key',
            'Ephemeral Test', 'ed25519', 'sign', '1d')
        fp = next(x.split(':')[9] for x in run('--with-colons', '--list-keys').decode().splitlines()
                  if x.startswith('fpr:'))
        (home / 'signer.txt').write_text(fp)
        (home / 'core62l.gpg').write_bytes(run('--export', fp))
        run('--digest-algo', 'SHA256', '--detach-sign', str(assets / 'SHA256SUMS'))
        gate.verify_signature(assets, home)
        (home / 'signer.txt').write_text('0'*40)
        with self.assertRaises(gate.checks.Invalid):
            gate.verify_signature(assets, home)
        (home / 'signer.txt').write_text(fp)
        sums = (assets / 'SHA256SUMS').read_bytes()
        (assets / 'SHA256SUMS').write_bytes(sums + b' ')
        with self.assertRaises(subprocess.CalledProcessError):
            gate.verify_signature(assets, home)
        (assets / 'SHA256SUMS').write_bytes(sums)

        def refresh():
            self.files = {i: p for i, p in enumerate(sorted(assets.iterdir()), 1)}
            self.draft = dict(id=19, tag_name=fixture.TAG, target_commitish=fx.commit, draft=True,
                              prerelease=False, assets=[dict(id=i, state='uploaded', name=p.name,
                              size=p.stat().st_size, digest='sha256:' + gate.sha(p.read_bytes()))
                              for i, p in self.files.items()])
        writes = []
        def request(path, *, download=False, patch=None):
            if download:
                return self.files[int(path.split('/')[-1])].read_bytes()
            if path.startswith('git/ref/tags/'):
                return {'object': {'type': 'tag', 'sha': fx.git('rev-parse', fixture.TAG)}}
            if path == 'git/ref/heads/master':
                return {'object': {'sha': fx.commit}}
            self.assertEqual(path, 'releases/19')
            if patch is not None:
                writes.append(patch)
                return dict(self.draft, **patch)
            return copy.deepcopy(self.draft)
        def call(image=gate.sha(fixture.XZ), manifest=gate.sha(sums), apply=True):
            event = fx.root / "dispatch.json"
            event.write_text(json.dumps({"inputs": dict(publish="true" if apply else "false",
                version=fixture.TAG, release_id="19", image_sha256=image, manifest_sha256=manifest)}))
            self.env["GITHUB_EVENT_PATH"] = str(event)
            return gate.publish(self.env, fixture.TAG, '19', image, manifest, request=request,
                                trust=home, apply=apply)
        refresh()
        self.assertEqual(call(apply=False), 'verified')
        for field, value in [('draft', False), ('prerelease', True), ('tag_name', 'V2.0.0'),
                             ('target_commitish', '0'*40), ('id', 20)]:
            refresh()
            self.draft[field] = value
            with self.subTest(field=field), self.assertRaises(gate.checks.Invalid):
                call()
        refresh()
        with self.assertRaises(gate.checks.Invalid):
            call(image='0'*64)
        with self.assertRaises(gate.checks.Invalid):
            call(manifest='0'*64)
        self.draft['assets'].append(dict(self.draft['assets'][0], name='private.log'))
        with self.assertRaises(gate.checks.Invalid):
            call()
        refresh()
        self.draft['assets'][0]['digest'] = 'sha256:' + '0'*64
        with self.assertRaises(gate.checks.Invalid):
            call()
        refresh()
        self.assertEqual(writes, [])
        self.assertEqual(call(), 'published')
        self.assertEqual(len(writes), 1)
        self.assertIs(writes[0]['draft'], False)
        self.assertEqual(writes[0]['body'], (fx.output/'release-body.md').read_text())

        # Even a validly signed receipt must not accept a missing board test.
        record = json.loads((assets / 'release.json').read_bytes())
        record['validation']['hardwareBootTest'] = False
        (assets / 'release.json').write_text(json.dumps(record))
        updated = ''.join(f'{gate.sha(p.read_bytes())}  {p.name}\n' for p in sorted(assets.iterdir())
                          if not p.name.startswith('SHA256SUMS')).encode()
        (assets / 'SHA256SUMS').write_bytes(updated)
        run('--yes', '--digest-algo', 'SHA256', '--detach-sign', str(assets / 'SHA256SUMS'))
        refresh()
        with self.assertRaisesRegex(gate.checks.Invalid, 'unverified hardware'):
            call(manifest=gate.sha(updated))
        self.assertEqual(len(writes), 1)

    def test_no_write_without_matching_dispatch(self):
        request = mock.Mock(side_effect=AssertionError('unexpected API request'))
        def attempt(env):
            with self.assertRaisesRegex(gate.checks.Invalid, 'approval'):
                gate.publish(env, fixture.TAG, '19', 'a'*64, 'b'*64, apply=True, request=request)
        attempt(self.env)
        event = self.fx.root / 'manual-event.json'
        inputs = dict(publish='true', version=fixture.TAG, release_id='19',
                      image_sha256='a'*64, manifest_sha256='b'*64)
        for key, value in [('publish', 'false'), ('publish', False), ('publish', 1),
                           ('release_id', '20'), ('version', 'V2.0.0'),
                           ('image_sha256', 'c'*64), ('manifest_sha256', 'd'*64)]:
            event.write_text(json.dumps({'inputs': dict(inputs, **{key: value})}))
            with self.subTest(key=key, value=value):
                attempt(dict(self.env, GITHUB_EVENT_PATH=str(event)))
        request.assert_not_called()

    def test_strict_report(self):
        report = self.fx.tests
        hw = dict(tests=report['counts'])
        self.assertEqual(gate.checks.validate_results(report, hw), {'example'})
        for update in [dict(id=''), dict(item='admin@example.invalid'), dict(result='skipped')]:
            with self.subTest(update=update), self.assertRaises(gate.checks.Invalid):
                gate.checks.validate_results(dict(tests=[dict(report['tests'][0], **update)]), hw)
        with self.assertRaisesRegex(gate.checks.Invalid, 'duplicate'):
            gate.checks.validate_results(dict(tests=report['tests'] * 2), hw)
        with self.assertRaisesRegex(gate.checks.Invalid, 'counts'):
            gate.checks.validate_results(dict(report, counts=dict(hw['tests'], passed=True)), hw)
