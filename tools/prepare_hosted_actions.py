#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare reviewed local copies of pinned Tiny Tapeout actions, without networking.

The single-job workflow shares its workspace instead of transporting artifacts.
Retained upstream steps are copied verbatim. Each stage gets its own Python
environment; build, precheck and gate requirements have different version pins.
"""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import re
import subprocess

ACTION_REVISION = '3412659307918422f3f0727917cf9b499aaca588'
SOURCE_HASHES = {
    'action.yml': '22ffe0ce5625475d00f426c1f7c95a695d1dc56e363f00401413a0c129a3960d',
    'precheck/action.yml': 'cf8eaf09dd0fecdd8c864aee82bde26997ce2362e2e3b6a172d846c89e7b41a1',
    'gl_test/action.yml': '054f5c20a1c9d9ea64f92b38f278575c62417eb451426b2a37eb60fb9dd097f2',
    'install_sg13cmos5l.sh': 'de2f8388758b074c70009b896b3155106840eff4755308e5ea846890f7937847',
    'LICENSE': 'c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4',
}
MODIFICATION_NOTICE = (
    '# Adapted from TinyTapeout/tt-gds-action at ' + ACTION_REVISION + '.\n'
    '# Modified for shared-workspace transport and isolated Python environments.\n'
    '# Original checks retained; see ../review.diff and ../manifest.json.\n'
    '# License: Apache-2.0; see ../LICENSE.\n'
)
SOURCES = {'gds': 'action.yml', 'precheck': 'precheck/action.yml', 'gl_test': 'gl_test/action.yml'}
REMOVALS = {
    'gds': {
        'Publish build logs': 'actions/upload-artifact@v7',
        'Publish tt_submission artifact': 'actions/upload-artifact@v7',
        'Upload gds_render (png) artifact': 'actions/upload-artifact@v7',
    },
    'precheck': {
        'Checkout tt-support-tools repo': 'actions/checkout@v6',
        'Download GDS artifact': 'actions/download-artifact@v7',
        'Upload reports': 'actions/upload-artifact@v7',
    },
    'gl_test': {
        'Download GDS artifact': 'actions/download-artifact@v7',
        'Upload Waveform and Test Results': 'actions/upload-artifact@v7',
    },
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def stage_environment(stage):
    return f'''    - name: Prepare isolated {stage} Python environment
      shell: bash
      run: |
        stage_env="${{RUNNER_TEMP:?}}/hosted-{stage}-venv"
        python -m venv "$stage_env"
        printf '%s\\n' "$stage_env/bin" >> "$GITHUB_PATH"
        printf 'VIRTUAL_ENV=%s\\n' "$stage_env" >> "$GITHUB_ENV"

'''


def transform(stage, text):
    """Edit only complete, named step blocks in the already hash-checked YAML."""
    matches = list(re.finditer(r'^    - name: (.+)$', text, re.MULTILINE))
    require(matches, 'No action steps: ' + stage)
    names = [match[1] for match in matches]
    require(len(set(names)) == len(names), 'Duplicate step name: ' + stage)
    require(set(REMOVALS[stage]) <= set(names), 'Missing expected transport step: ' + stage)
    output = [MODIFICATION_NOTICE, text[:matches[0].start()]]
    removed, retained, additions = [], [], []
    for index, match in enumerate(matches):
        name = match[1]
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[match.start():end]
        uses = re.search(r'^      uses: (.+)$', block, re.MULTILINE)
        action = uses[1] if uses else None
        if name in REMOVALS[stage]:
            require(action == REMOVALS[stage][name], 'Unexpected action in removed step: ' + name)
            removed.append({'name': name, 'uses': action, 'sha256': digest(block.encode())})
            continue
        require(not action or not action.startswith(('actions/upload-artifact@', 'actions/download-artifact@')),
                'Unreviewed artifact transport step: ' + name)
        output.append(block)
        retained.append({'name': name, 'sha256': digest(block.encode())})
        if action == 'actions/setup-python@v6':
            addition = stage_environment(stage)
            output.append(addition)
            additions.append({'name': f'Prepare isolated {stage} Python environment',
                              'sha256': digest(addition.encode()), 'text': addition})
    require(len(additions) == 1, 'Expected exactly one Python setup step: ' + stage)
    return ''.join(output), {'removed_steps': removed, 'retained_steps': retained, 'added_steps': additions}


def checked_sources(source):
    head = subprocess.run(['git', '-C', str(source), 'rev-parse', 'HEAD'],
                          text=True, capture_output=True, check=True).stdout.strip()
    require(head == ACTION_REVISION, 'Unexpected upstream action revision: ' + head)
    contents = {}
    for name, expected in SOURCE_HASHES.items():
        path = source / name
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(source),
                'Missing or linked upstream input: ' + name)
        data = path.read_bytes()
        require(digest(data) == expected, 'Upstream input changed: ' + name)
        contents[name] = data
    return contents


def prepare(source, output):
    source, output = Path(source).resolve(), Path(output).resolve()
    require(not output.exists(), 'Output already exists; choose a fresh directory: ' + str(output))
    require(not output.is_relative_to(source) and not source.is_relative_to(output),
            'Output and upstream checkout must be separate')
    contents = checked_sources(source)
    generated, stages, differences = {}, {}, []
    for stage, name in SOURCES.items():
        before = contents[name].decode('utf-8')
        after, changes = transform(stage, before)
        target = stage + '/action.yml'
        generated[target] = after.encode()
        stages[stage] = {'upstream_file': name, 'output_file': target, **changes}
        differences.extend(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                               fromfile='upstream/' + name, tofile=target))
    # gds refers to its own directory; precheck and gl_test use ../installer.
    installer = contents['install_sg13cmos5l.sh']
    generated['gds/install_sg13cmos5l.sh'] = installer
    generated['install_sg13cmos5l.sh'] = installer
    generated['LICENSE'] = contents['LICENSE']
    generated.update({'upstream/' + name: data for name, data in contents.items()})
    generated['review.diff'] = ''.join(differences).encode()
    manifest = {
        'schema': 'hosted-action-adaptation-v1', 'status': 'prepared',
        'upstream_repository': 'TinyTapeout/tt-gds-action', 'upstream_revision': ACTION_REVISION,
        'upstream_sha256': SOURCE_HASHES, 'stages': stages,
        'modification_notice': MODIFICATION_NOTICE,
        'scope': 'Workspace transport replaces artifact upload/download; precheck reuses the existing tools checkout. '
                 'Three isolated Python environments are added; every retained upstream step remains byte-identical.',
        'files': {name: {'sha256': digest(data), 'bytes': len(data)} for name, data in generated.items()},
        'verification_executed': False,
    }
    output.mkdir(parents=True)
    for name, data in generated.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if name.endswith('.sh'):
            path.chmod(0o755)
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('build/official-action'))
    parser.add_argument('--output', type=Path, default=Path('build/hosted-actions'))
    args = parser.parse_args()
    try:
        manifest = prepare(args.source, args.output)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'Hosted action preparation failed: {error}\n')
    print(json.dumps(manifest, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
