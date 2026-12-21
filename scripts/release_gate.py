#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a protected release source and a signed, already-tested draft."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if __package__:
    from . import changelog as notes, check_release as checks
else:
    import changelog as notes, check_release as checks

OWNER_ID = '49704703'
REPO_ID = '1493710473'
API = 'repos/' + checks.REPO
TRUST = Path(__file__).resolve().parents[1] / 'release'
check = checks.check


def sha(data):
    return hashlib.sha256(data).hexdigest()


def source(env, tag, event):
    notes.version_key(tag)
    check(env['GITHUB_REPOSITORY'] == checks.REPO and env['GITHUB_REPOSITORY_ID'] == REPO_ID,
          'wrong repository')
    check(env['GITHUB_ACTOR_ID'] == OWNER_ID and env['GITHUB_ACTOR'] and
          env['GITHUB_TRIGGERING_ACTOR'] == env['GITHUB_ACTOR'], 'release operator')
    check(env['GITHUB_EVENT_NAME'] == event and event in {'workflow_dispatch', 'push'}, 'event')
    ref = 'refs/tags/' + tag
    master = 'refs/remotes/origin/master'
    head = notes.git('rev-parse', 'HEAD').strip()
    check(env['GITHUB_SHA'] == head, 'event commit')
    commit = notes.git('rev-parse', '--verify', ref + '^{commit}').strip()
    check(notes.git('cat-file', '-t', ref).strip() == 'tag', 'annotated tag required')
    if event == 'push':
        check(env['GITHUB_REF'] == ref and head == commit, 'wrong tag ref')
    else:
        check(env['GITHUB_REF'] == 'refs/heads/master' and
              notes.git('rev-parse', master).strip() == head, 'dispatch from master')
    notes.git('merge-base', '--is-ancestor', commit, master)
    notes.history(tag, ref)
    return commit


def verify_signature(folder, trust):
    fp = (trust / 'signer.txt').read_text(encoding='ascii').strip()
    check(re.fullmatch('[A-F0-9]{40}', fp), 'pinned signing fingerprint')
    keyring = (trust / 'core62l.gpg').resolve(strict=True)
    with tempfile.TemporaryDirectory() as home:
        result = subprocess.run(['gpgv', '--homedir', home, '--keyring', str(keyring),
                                 '--status-fd', '1', 'SHA256SUMS.sig', 'SHA256SUMS'],
                                cwd=folder, capture_output=True, check=True, text=True)
    valid = [s.split() for s in result.stdout.splitlines() if s.startswith('[GNUPG:] VALIDSIG ')]
    check(len(valid) == 1 and valid[0][2] == fp and valid[0][9] in {'8', '9', '10'},
          'unexpected signing key or hash')
    check(not re.search(r'\[GNUPG:\] (?:REVKEYSIG|EXPKEYSIG|EXPSIG|KEYEXPIRED|SIGEXPIRED) ',
                        result.stdout), 'expired or revoked signature')


def api(path, *, patch=None, download=False):
    cmd = ['gh', 'api', '--hostname', 'github.com', API + '/' + path]
    if download:
        cmd += ['-H', 'Accept: application/octet-stream']
    if patch is not None:
        cmd += ['-X', 'PATCH', '--input', '-']
    raw = subprocess.check_output(cmd, input=None if patch is None else json.dumps(patch).encode())
    return raw if download else checks.decode(raw)


def metadata(release, version, commit, draft):
    check(release['draft'] is draft and release['prerelease'] is False, 'release state')
    check(release['tag_name'] == version and release['target_commitish'] == commit, 'draft source')
    files = {}
    for item in release['assets']:
        name = checks.filename(item['name'], 'asset name')
        check(name not in files and item['state'] == 'uploaded' and
              0 < checks.number(item['size'], 'asset size') < 2**31, 'asset state or size')
        checks.number(item['id'], 'asset id')
        check(re.fullmatch('sha256:[0-9a-f]{64}', item['digest']), 'remote digest')
        files[name] = {k: item[k] for k in ('id', 'digest', 'size')}
    return files


def publish(env, version, rid, image_sha, sums_sha, *, request=api, trust=TRUST, apply=False):
    check(type(apply) is bool, 'invalid publication mode')
    if apply:
        # Require the actual dispatch choice and bind it to this exact draft.
        path = env.get('GITHUB_EVENT_PATH')
        check(path, 'missing dispatch approval')
        inputs = checks.decode(Path(path).read_bytes())['inputs']
        check((inputs.get('publish') is True or inputs.get('publish') == 'true') and
              inputs['version'] == version and inputs['release_id'] == rid and
              inputs['image_sha256'] == image_sha and inputs['manifest_sha256'] == sums_sha,
              'dispatch approval does not match the draft')
    check(env['GITHUB_RUN_ATTEMPT'] == '1', 'dispatch a new approval instead of rerunning')
    commit = source(env, version, 'workflow_dispatch')
    check(re.fullmatch('[1-9][0-9]{0,18}', rid), 'numeric release ID')
    for digest in (image_sha, sums_sha):
        check(re.fullmatch('[0-9a-f]{64}', digest), 'independent digest')
    base = 'releases/' + rid
    initial = request(base)
    check(str(initial['id']) == rid, 'wrong release id')
    remote = metadata(initial, version, commit, True)
    image = f'core62l-{version}.img.xz'
    required = {image, f'core62l-{version}.spdx.json', 'release.json', 'validation.json',
                'CHANGELOG.en.md', 'CHANGELOG.zh.md', 'packages.tsv', 'SOURCE-OFFER.md'}
    check(set(remote) == required | {'SHA256SUMS', 'SHA256SUMS.sig'}, 'unexpected draft assets')
    check(remote[image]['digest'] == 'sha256:' + image_sha, 'tested image digest')
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for name in ['SHA256SUMS', 'SHA256SUMS.sig', 'release.json', 'validation.json',
                     'packages.tsv', 'SOURCE-OFFER.md', f'core62l-{version}.spdx.json']:
            item = remote[name]
            limit = 64 if name.endswith('.spdx.json') else 8 if name == 'packages.tsv' else 2
            check(item['size'] <= limit * checks.BLOCK, 'metadata too large')
            data = request('releases/assets/' + str(item['id']), download=True)
            check(len(data) == item['size'] and 'sha256:' + sha(data) == item['digest'],
                  'download mismatch')
            (folder / name).write_bytes(data)
        sums = (folder / 'SHA256SUMS').read_bytes()
        check(sha(sums) == sums_sha, 'approved manifest digest')
        verify_signature(folder, trust)
        expected = ''.join(remote[n]['digest'][7:] + '  ' + n + '\n' for n in sorted(required))
        check(sums == expected.encode('ascii'), 'remote asset digest set')
        record = checks.decode((folder / 'release.json').read_bytes())
        check(record['board'] == checks.BOARD and record['version'] == version and
              record['source'] == dict(repository=checks.REPO, tag=version, commit=commit), 'manifest source')
        check(record['image']['name'] == image and record['image']['sha256'] == image_sha and
              record['image']['bytes'] == remote[image]['size'], 'manifest image')
        val = record['validation']
        check(all(val[k] is True for k in ['build', 'imageStructure', 'hardwareBootTest']),
              'unverified hardware or build')
        report = checks.decode((folder / 'validation.json').read_bytes())
        hardware = val['hardware']
        prefix = f'{notes.URL}/releases/download/{version}/'
        check(set(val) == {'build', 'imageStructure', 'hardwareBootTest', 'hardware'} and
              set(hardware) == {'report', 'result', 'tests', 'sha256'} and
              hardware['report'] == prefix + 'validation.json' and
              hardware['result'] == 'passed' and
              hardware['sha256'] == remote['validation.json']['digest'][7:], 'test binding')
        checks.validate_results(report, hardware)
        checks.validate_inventory(folder, record, {n: remote[n]['digest'][7:] for n in required})
        check(record['checksums'] == prefix + 'SHA256SUMS' and
              record['changelog'] == {k: prefix + f'CHANGELOG.{k}.md' for k in ('en', 'zh')},
              'release URLs')
        check(record['history'] == notes.history(version, 'refs/tags/' + version),
              'manifest changelog history')
        out = folder / 'notes'
        notes.generate(version, 'refs/tags/' + version, out)
        for lang in ['en', 'zh']:
            name = 'CHANGELOG.' + lang + '.md'
            check(remote[name]['digest'] == 'sha256:' + sha((out / name).read_bytes()), 'release notes')
        body = (out / 'release-body.md').read_text(encoding='utf-8')
    latest = request(base)
    check(str(latest['id']) == rid and metadata(latest, version, commit, True) == remote,
          'draft changed during review')
    tag = request('git/ref/tags/' + version)['object']
    check(tag['type'] == 'tag' and tag['sha'] == notes.git('rev-parse', 'refs/tags/' + version).strip(),
          'remote tag moved')
    check(request('git/ref/heads/master')['object']['sha'] == env['GITHUB_SHA'], 'master advanced')
    if not apply:
        return 'verified'
    result = request(base, patch={'draft': False, 'body': body, 'name': version})
    check(str(result['id']) == rid and metadata(result, version, commit, False) == remote,
          'post-publication check failed, inspect remote state')
    return 'published'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['tag', 'verify', 'publish'])
    args = p.parse_args()
    env = os.environ
    if args.mode == 'tag':
        print(source(env, env['VERSION'], 'push'))
    else:
        print(publish(env, env['VERSION'], env['RELEASE_ID'], env['IMAGE_SHA256'],
                      env['MANIFEST_SHA256'], apply=args.mode == 'publish'))


if __name__ == '__main__':
    try:
        main()
    except (checks.Invalid, checks.Missing, KeyError, TypeError, ValueError,
            OSError, subprocess.CalledProcessError) as exc:
        sys.exit('Release gate failed: ' + str(exc))
