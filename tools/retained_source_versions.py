# SPDX-License-Identifier: Apache-2.0
"""Separate retained execution sources from reviewed helper revisions.

This is an explicit version map, not permission to ignore source drift. Callers
must still verify archived source bytes against their original execution receipt.
Acceptance here establishes source identity only; it does not qualify the current
implementation from an old run. Relocated sources keep exact historical bytes;
their live replacements are reported separately, never accepted as old evidence.
"""
import hashlib
from pathlib import Path

try:
    from tools.evidence_source_policy import file_at
except ModuleNotFoundError:
    from evidence_source_policy import file_at

CURRENT_COMMIT = '824d7e9d7a2c61e1f3c5502569d31f27e950baef'
CURRENT_SOURCE_COMMITS = {
    'experiments/flexibility/host.py': '46a78b6e60879ba31d59c120b473aa8c495786af',
}
CURRENT = {
    'experiments/flexibility/host.py': 'f795f32101d4db7a1be441daa79a438496399dd19a5e57910b7d2e136b3299fa',
    'tools/protocol_program.py': '25c2b965fced334ff518d68d93b8fe54ac06aae3052d1adceb0fb18d2153977a',
    'tools/uart_program.py': 'c69c6ed1b686aad4c6c12f29a5a1eb6e2c5b76c2238b8e16c8d4fec88a0b7c32',
    'tools/hardware_profile.py': 'fa6df3060dad22474fe3a9cba044c366cb84d3b69b14bb64cba8c309e9945f91',
    'tools/firmware_timeout.py': '91d66159861878b4771cfbe74759a2692495c4e611c9fa4a0b2a5a25dae3c326',
    'tools/qualify_trigger.py': 'f8c8b08ec48de86dbed3dcb29a4cefc0c2a882a2a73d65b9ecd05b2b4208148a',
}
HISTORICAL = {
    # The retained ISA run predates operator-interruption invalidation.
    'experiments/flexibility/host.py': frozenset({'7d861b821a7e70ae317d86fc3dfe259738cb2bf57c6737e1fcf07eb3a09e9651'}),
    'tools/protocol_program.py': frozenset({
        '34f2ccd64301666c9edc547b50023127f4a7ea2cdf6b378d28c0d5195b160c56',
        'c464e838dddcd0b67448f6b59bd59886baa15974688a1670d935a101a5cedf51',
        'b8c5c35191f42af23477c034ab37ffcdf5d3374d437aeb750c006325e87f588c',
    }),
    'tools/uart_program.py': frozenset({
        '17ea53e92102eb2ea312ca3022d5b11db229e1e68b20dde2fb0e62e954cfcb64',
        '2085dd35e91fd028c0059cf99e191684e4c4ba017fe8e9f0fbf211723cb5e041',
    }),
    'tools/hardware_profile.py': frozenset({'c885c368c111ee942f518ca0606c5bb25adac8b5fe73d6f4e02e36363d697513'}),
    'tools/firmware_timeout.py': frozenset({'8c46a76f5c3389bbcea934ab9c7818d2715b29c6c968b05205e5c6ba51dd3c7d'}),
    # The recipe source check was added earlier; the retained client run predates it.
    'tools/qualify_trigger.py': frozenset({'df30f3b84b96ce08497466567fa4da1616c3242be2faf855c3abc4127cd7554f'}),
}

# These exact snapshots remain available after the 40 MHz adoption. The
# core already has an identical retained copy; the others were copied from
# e8990c518d46b374d2d98441a7a9ea49e9d7282b without changing their bytes.
RETAINED = {
    # Exact pre-review sources from a20ffeb94088d6f43561d6b3db449501a3752e76.
    'test/test_protocol_program.py': ('results/retained-index-sources/test/test_protocol_program.py',
        '85e5deb5bc8f3cfec2cde33794b82b486ac5c4f8b8b19a928438f108e61e2e2a'),
    'test/test_submission_index_checker_followup.py': ('results/retained-index-sources/test/test_submission_index_checker_followup.py',
        '810f23dde746b3b36f94ed54c037509bc6eaf86da6fc5902dd5330d82a8432d9'),
    'tools/check_checker_followup_index.py': ('results/retained-index-sources/tools/check_checker_followup_index.py',
        '62b76088c789247f83a1270891f91b50f234b28141fa2d542bf56614a9ba9e45'),
    'experiments/flexibility/host.py': ('results/retained-index-sources/experiments/flexibility/host.py',
        'f795f32101d4db7a1be441daa79a438496399dd19a5e57910b7d2e136b3299fa'),
    # Identity/readback changed these live files. Preserve the original indexed
    # circuit using already retained byte-identical routing snapshots.
    'src/flex_loader.v': ('experiments/pin_routing/rtl/flex_loader.v',
        '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325'),
    'src/flex_top.v': ('experiments/pin_routing/rtl/flex_top.v',
        '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46'),
    # Exact original package NOTICE from the verified 9ee80c9 fixture.
    'NOTICE': ('results/retained-index-sources/NOTICE',
        '453f2c7c63f60e4e0ec1e2334c912c86e4e59565b124b530f3124ed5c84248fa'),
    'info.yaml': ('results/retained-index-sources/info.yaml',
        'b8a9fbe09b38dd143811f13dcf09e6df77e6556ecda1076e61212ceb5a8b7cb3'),
    'src/config.json': ('results/retained-index-sources/src/config.json',
        '74e13f66d823374ab215dead3f1938a61696695219fea27e53ebc771dd1250d7'),
    'src/flex_core.v': ('experiments/flexibility/rtl/flex_core.v',
        '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4'),
    'experiments/short_pulse_linux/run.py': ('results/retained-index-sources/experiments/short_pulse_linux/run.py',
        '596d20ca9ad64fa9b199e45730ec3ff6adf91d0322b679d7c466f6d0d47c2c96'),
    'experiments/short_pulse_linux/program.py': ('results/retained-index-sources/experiments/short_pulse_linux/program.py',
        '7d3b6255cd66adfe6a0b353624b5e619f8056d2346789e87dca9058e431ce2cf'),
    'tools/protocol_program.py': ('results/retained-index-sources/tools/protocol_program.py',
        '25c2b965fced334ff518d68d93b8fe54ac06aae3052d1adceb0fb18d2153977a'),
    'experiments/stalled_host/flex_program.py': ('results/retained-index-sources/experiments/stalled_host/flex_program.py',
        '1d505fb244f9d7e3c159693de36ab9fa5d3c48ea711883af458e9039e5c99120'),
    'tools/firmware_timeout.py': ('results/retained-index-sources/tools/firmware_timeout.py',
        '91d66159861878b4771cfbe74759a2692495c4e611c9fa4a0b2a5a25dae3c326'),
}


def artifact_source_path(item):
    """Accept only the declared relocations, with their immutable old hashes."""
    name = item.get('source_path', item['path'])
    if name != item['path']:
        if name not in RETAINED or (item['path'], item['sha256']) != RETAINED[name]:
            raise ValueError('retained artifact source binding differs: ' + str(name))
    elif 'source_path' in item:
        raise ValueError('redundant retained artifact source binding: ' + str(name))
    return name


def compare(root, name, recorded, current=None):
    """Bind a recorded version and return any explicitly approved separation.

    ``current`` is optional so existing checkers can retain their own hashing
    primitive (and its negative controls). It never replaces the on-disk check.
    """
    root = Path(root).resolve()
    if name in RETAINED and ((root / RETAINED[name][0]).exists() or
                             (root / RETAINED[name][0]).is_symlink()):
        retained_path, expected = RETAINED[name]
        retained = hashlib.sha256(file_at(root, retained_path).read_bytes()).hexdigest()
        allowed = HISTORICAL[name] if name in CURRENT else {expected}
        if retained != expected or recorded not in allowed:
            raise ValueError('retained source differs: ' + name)
        actual = (hashlib.sha256(file_at(root, name).read_bytes()).hexdigest()
                  if (root / name).exists() or (root / name).is_symlink() else None)
        if current is not None and current != actual:
            raise ValueError('current/retained source differs: ' + name)
        return dict(path=name, execution_sha256=recorded, retained_path=retained_path,
                    retained_sha256=retained, current_sha256=actual,
                    historical_execution_is_current=False, current_implementation_qualified=False)
    actual = hashlib.sha256(file_at(root, name).read_bytes()).hexdigest()
    if current is not None and current != actual:
        raise ValueError('current/retained source differs: ' + name)
    if name not in CURRENT:
        if actual != recorded:
            raise ValueError('current/retained source differs: ' + name)
        return None
    if actual != CURRENT[name] or recorded not in HISTORICAL[name]:
        raise ValueError('current/retained source differs: ' + name)
    return dict(path=name, execution_sha256=recorded, current_sha256=actual,
                current_source_commit=CURRENT_SOURCE_COMMITS.get(name, CURRENT_COMMIT),
                historical_execution_is_current=False)
