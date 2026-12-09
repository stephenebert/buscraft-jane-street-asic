# SPDX-License-Identifier: Apache-2.0
"""Check facade names against actual source declarations, not SDK docstrings."""
import argparse,ast,hashlib,importlib.util,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]

# The board copy validates iterables without an unbounded allocation. The host
# copy retains its original tuple conversion. The board also probes edge opcodes. Pin those reviewed differences,
# then require all remaining syntax, including the complete transport, to match.
REPLACE_SOURCE_SHA256 = {
    'board': 'a6f311dd6d4c24016a3e55312200f135ff30d9cf23a7cfbfbffe49182d56cbfe',
    'host': '28915f0e3a0702a8dc6f081c1e94792c91caeb84aba9d8319557614e5746415d',
}


def check_flex_hosts(board_source, host_source):
    common = []
    hashes = {}
    for variant, source in (('board', board_source), ('host', host_source)):
        tree = ast.parse(source)
        engines = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Engine']
        if len(engines) != 1:
            raise ValueError('Expected one Engine class in ' + variant)
        engine = engines[0]
        methods = [n for n in engine.body if isinstance(n, ast.FunctionDef) and n.name == 'replace']
        if len(methods) != 1:
            raise ValueError('Expected one Engine.replace method in ' + variant)
        method = methods[0]
        # FunctionDef.lineno starts at def, so the slice below omits decorators.
        # Neither reviewed implementation is decorated; decoration changes binding.
        if method.decorator_list:
            raise ValueError('Unreviewed Engine.replace decorators in ' + variant)
        digest = hashlib.sha256(''.join(source.splitlines(keepends=True)[method.lineno - 1:method.end_lineno]).encode()).hexdigest()
        if digest != REPLACE_SOURCE_SHA256[variant]:
            raise ValueError('Unreviewed Engine.replace implementation in ' + variant)
        hashes[variant] = digest
        engine.body.remove(method)
        common.append(ast.dump(tree, include_attributes=False))
    if common[0] != common[1]:
        raise ValueError('Board and host transport or interface syntax differs')
    return dict(shared_flex_host_ast=True, reviewed_replace_source_sha256=hashes)


# Routing has the same bounded-input repair, factored into validate_routes.
# Both complete reviewed implementations are pinned, including that helper.
ROUTING_SOURCE_SHA256 = {
    'board': '71fa9dba2ad3a6625b4809dfbada7e466a4ee0cb0aeb8460bebb543780967f58',
    'host': '6e86e41c46e54580a1c208929538c5408130f25d39482a5d6d6e442b1ee7dd15',
}


def check_routing_hosts(board_source, host_source):
    hashes = {}
    for variant, source in (('board', board_source), ('host', host_source)):
        digest = hashlib.sha256(source.encode()).hexdigest()
        if digest != ROUTING_SOURCE_SHA256[variant]:
            raise ValueError('Unreviewed routing implementation in ' + variant)
        hashes[variant] = digest
    return dict(reviewed_routing_source_sha256=hashes)


def check(sdk_dir):
    records=json.loads((ROOT/'demo/asic-bringup/sdk-additional-sources.json').read_text())
    for r in records:
        p=sdk_dir/Path(r['path']).name
        assert hashlib.sha256(p.read_bytes()).hexdigest()==r['sha256']
    pinned=json.loads((ROOT/'demo/asic-startup/sources.json').read_text())['sources']
    for r in pinned:
        if r['title'].startswith('SDK'):
            assert hashlib.sha256((sdk_dir/Path(r['path']).name).read_bytes()).hexdigest()==r['sha256']
    tree=ast.parse((sdk_dir/'gpio_map_base.py').read_text())
    method=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='all_common')
    names={k.value for n in ast.walk(method) if isinstance(n,ast.Dict) for k in n.keys if isinstance(k,ast.Constant)}
    sys.path.insert(0,str(sdk_dir/'microcotb-81f249849ba6cdbdfa5a54afd727cd7cd8fe7921/src'))
    from experiments.asic_board_loader.facade import Board
    from microcotb.types.logic_array import LogicArray
    byte=LogicArray._from_handle('00001000')
    assert int(byte)==8 and byte&8==8
    try:byte>>3
    except TypeError:pass
    else:raise AssertionError('pinned SDK value behavior unexpectedly changed')
    class Poison:
        def call(self,*a,**kw):raise AssertionError('unexpected import/construction IO')
    board=Board(Poison())
    assert all('uio%d'%i in names and hasattr(board.pins,'uio%d'%i) for i in range(8))
    assert all('uio_in%d'%i not in names and not hasattr(board.pins,'uio_in%d'%i) for i in range(8))
    assert all('ui_in%d'%i in names and hasattr(board.pins,'ui_in%d'%i) for i in range(8))
    sys.path[:0]=[str(ROOT/'demo/asic-startup'),str(ROOT/'demo/asic-bringup')]
    flex_contract = check_flex_hosts((ROOT/'demo/asic-bringup/flex_host.py').read_text(),
                                     (ROOT/'experiments/flexibility/host.py').read_text())
    routing_contract = check_routing_hosts((ROOT/'demo/asic-bringup/routing_host.py').read_text(),
                                           (ROOT/'experiments/pin_routing/host.py').read_text())
    spec=importlib.util.spec_from_file_location('board_loader_source_check',ROOT/'demo/asic-bringup/loader.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    for kwargs in ({'board_identity':''},{'board_identity':'declared','ack_clocks':True},{'board_identity':'declared','ack_clocks':3},
                   {'board_identity':'declared','hardware_profile':'flex-v2'},
                   {'board_identity':'declared','hardware_profile':'flex-v2','design_profile':'legacy-v1'},
                   {'board_identity':'declared','hardware_profile':'flex-v2','design_profile':'flex-v2','engine':2},
                   {'board_identity':'declared','hardware_profile':'flex-v3','design_profile':'flex-v3'},
                   {'board_identity':'declared','hardware_profile':'flex-v3','design_profile':'flex-v3','pin_mapping':(0,0,2,3),'writable_mask':3}):
        try:module.Loader(Poison(),None,None,**kwargs)
        except module.LoaderError:pass
        else:raise AssertionError('invalid declaration accepted')
    return dict(status='passed',named_pins_from_source=sorted(names),
       checked_sources=len(records)+sum(r['title'].startswith('SDK') for r in pinned),
       no_io_import=True,invalid_constructor_refusals=8,canonical_flex_host_copy=False,canonical_routing_host_body=False,**flex_contract,**routing_contract,
       limitation='Attribute and source identity check; not full SDK execution or RP2040 emulation.')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('sdk_dir',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    a.output.write_text(json.dumps(check(a.sdk_dir),indent=2)+'\n');print(a.output.read_text())
