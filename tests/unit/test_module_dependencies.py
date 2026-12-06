"""モジュールの依存の向きを守るテスト（ソースの import を読む。循環・逆流を作らない）。

守るもの: 記号・文字列の補助（symbols・cell_values）と定数（drawing_kinds）は照合の本体に依存しない／viewer 用の強調（highlights）は consistency を import しない
（consistency → highlights の一方向）／Excel を作る consistency_output は描画（cable_preview）と consistency の非公開名に依存しない／
viewer のデータ（cable_preview）は照合（consistency・highlights）に依存しない／照合の本体（`model/checks/`）の内部の向き
（items・keys・cell が最下層 → occurrences → context → 項目グループ〈correspondence・terminal・wire、cable は wire だけに依存〉→ consistency）。
"""
import ast
import os

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'model')

GROUPS = ['checks.correspondence', 'checks.terminal', 'checks.cable', 'checks.wire']      # 項目グループのモジュール
CHECKS = ['checks.items', 'checks.keys', 'checks.cell', 'checks.occurrences', 'checks.context', *GROUPS]


def imports(module):
    """model/<module>.py（`checks/cell` のようにパッケージ内も可）が相対 import するモジュールの集合（model からの名前。`checks.cell` など）と、
    `from .x import _private` の非公開名の対応。"""
    path = module.replace('.', '/')
    tree = ast.parse(open(os.path.join(MODEL, path + '.py'), encoding='utf-8').read())
    package = path.split('/')[:-1]                                     # このファイルのパッケージ（トップレベルなら空）
    mods, private = set(), {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level >= 1:
            base = package[:len(package) - (node.level - 1)]
            if node.module:
                name = '.'.join(base + node.module.split('.'))
                mods.add(name)
                private[name] = [a.name for a in node.names if a.name.startswith('_') and not a.name.startswith('__')]
            else:
                mods.update('.'.join(base + [a.name]) for a in node.names)
    return mods, private


def test_foundation_modules_do_not_depend_on_the_checks():
    """守るもの: symbols・cell_values・drawing_kinds は照合・出力・viewer・解析のどれにも依存しない（最下層）。"""
    low = {'consistency', 'highlights', 'consistency_output', 'cable_focus', 'cable_preview', 'legend', 'schematic', 'schematic.reader', 'drawing_analysis', 'drawing_index', 'cable_drawings', 'patterns', *CHECKS}
    for foundation in ('symbols', 'cell_values', 'drawing_kinds'):
        assert not (imports(foundation)[0] & low), foundation


def test_highlights_does_not_import_consistency():
    """守るもの: viewer 用の強調は照合の本体を import しない（循環を作らない。consistency → highlights の一方向）。"""
    mods, _ = imports('highlights')
    assert 'consistency' not in mods and mods <= {'cell_values', 'symbols'}


def test_excel_output_does_not_depend_on_rendering_or_private_names_of_consistency():
    """守るもの: Excel を作るモジュールは描画（cable_preview）に依存せず、consistency の非公開名（_で始まる名前）も使わない。"""
    mods, private = imports('consistency_output')
    assert 'cable_preview' not in mods and private.get('consistency', []) == []


def test_viewer_data_does_not_depend_on_the_checks():
    """守るもの: viewer のデータ（cable_preview）は照合（consistency・highlights・cable_focus）に依存しない。symbols は共通。"""
    mods, _ = imports('cable_preview')
    assert not (mods & {'consistency', 'highlights', 'cable_focus', 'consistency_output'})
    assert 'cable_preview' not in imports('cable_focus')[0]


def test_patterns_and_analysis_do_not_depend_on_the_checks():
    """守るもの: 図番パターンの解決（patterns）と、ファイル→図面の dict の解析（drawing_analysis）は、照合の本体（consistency・checks）に依存しない
    （consistency・checks → patterns・drawing_analysis の一方向。解析と照合を分けておくため）。"""
    forbidden = {'consistency', 'highlights', 'consistency_output', *CHECKS}
    assert not (imports('patterns')[0] & forbidden)
    assert not (imports('drawing_analysis')[0] & forbidden)
    assert 'drawing_analysis' not in imports('patterns')[0]


def test_checks_package_layers():
    """守るもの: 照合の本体（model/checks/）の内部は一方向。items・keys・cell は最下層（ほかの checks に依存しない。cell は items だけ）、
    occurrences は context に依存しない、correspondence・terminal・wire は互いに依存しない、cable は wire だけに依存する。
    checks は consistency・highlights・出力に依存しない（consistency → checks の一方向）。"""
    higher = {'checks.occurrences', 'checks.context', *GROUPS}
    assert not (imports('checks/items')[0] & set(CHECKS)) and not (imports('checks/keys')[0] & set(CHECKS))
    assert imports('checks/cell')[0] & set(CHECKS) <= {'checks.items'}
    assert not (imports('checks/occurrences')[0] & {'checks.context', *GROUPS})
    assert not (imports('checks/context')[0] & set(GROUPS))
    for group in ('checks.correspondence', 'checks.terminal', 'checks.wire'):
        assert not (imports(group.replace('.', '/'))[0] & (set(GROUPS) - {group})), group
    assert imports('checks/cable')[0] & set(GROUPS) <= {'checks.wire'}
    for name in CHECKS:
        mods, private = imports(name.replace('.', '/'))
        assert not (mods & {'consistency', 'highlights', 'consistency_output', 'cable_focus', 'cable_preview', 'legend', 'drawing_analysis'}), name
        assert not any(private.values()), (name, private)             # 他のモジュールの非公開名（_で始まる名前）を import しない
    assert not (higher & imports('checks/items')[0])


def test_consistency_is_the_only_entrance_to_the_checks():
    """守るもの: 照合の本体（checks/）を使うのは consistency（入口）だけ。出力・viewer・legend は checks の項目の定義（checks.items）だけを使う。"""
    for module in ('consistency_output', 'cable_focus', 'cable_preview', 'legend', 'highlights', 'drawing_analysis', 'patterns'):
        used = {m for m in imports(module)[0] if m.startswith('checks.')}
        assert used <= {'checks.items'}, (module, used)
