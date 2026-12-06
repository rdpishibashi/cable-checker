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


# ---------------------------------------------------------------- 段階2: 出力からの判定の分離・schematic パッケージ

SCHEMATIC = ['schematic.geometry', 'schematic.labels', 'schematic.cable_symbols', 'schematic.terminals', 'schematic.devices', 'schematic.reader']
SCHEMATIC_ALLOWED = {                                   # 各モジュールが import してよい兄弟（上から下の一方向）
    'schematic.geometry': set(),
    'schematic.labels': {'schematic.geometry'},
    'schematic.cable_symbols': {'schematic.geometry'},
    'schematic.terminals': {'schematic.geometry'},
    'schematic.devices': {'schematic.geometry', 'schematic.terminals'},
    'schematic.reader': set(SCHEMATIC) - {'schematic.reader'},
}


def test_schematic_package_layers():
    """守るもの: `schematic/` の向き（geometry が最下層で兄弟を import しない。labels・cable_symbols・terminals は geometry だけ。devices は terminals まで。reader が最上位）。
    model の他のモジュール（照合・出力・viewer）は読み取りの内部に入らず、読み取りも照合・出力・viewer に依存しない。"""
    outside = {'consistency', 'highlights', 'consistency_output', 'cable_focus', 'cable_preview', 'legend', 'drawing_analysis', 'drawing_index', 'cable_drawings', 'patterns', *CHECKS}
    for module in SCHEMATIC:
        mods = imports(module)[0]
        siblings = {m for m in mods if m.startswith('schematic.')}
        assert siblings <= SCHEMATIC_ALLOWED[module], (module, siblings - SCHEMATIC_ALLOWED[module])
        assert not (mods & outside), (module, mods & outside)


def test_only_the_schematic_package_entrance_is_used_from_outside():
    """守るもの: `schematic` の外から使うのはパッケージの入口（`from .schematic import analyze_schematic`）だけで、内部のモジュール（`schematic.geometry` など）を直接 import しない。"""
    for module in os.listdir(MODEL):
        if not module.endswith('.py'):
            continue
        mods = imports(module[:-3])[0]
        assert not {m for m in mods if m.startswith('schematic.')}, module


def test_output_judgments_live_outside_consistency_output():
    """守るもの: 図面一覧の判定（`drawing_index`）とケーブル記載図面の判定（`cable_drawings`）は、表・色・Excel を作る `consistency_output` や
    照合・viewer に依存しない。`consistency_output` は判定の関数を自分で定義しない。"""
    pure = ('consistency', 'consistency_output', 'highlights', 'cable_preview', 'cable_focus', 'legend', 'schematic', *CHECKS)
    for module in ('drawing_index', 'cable_drawings'):
        mods = imports(module)[0]
        assert not (mods & set(pure)), (module, mods & set(pure))
        tree = ast.parse(open(os.path.join(MODEL, module + '.py'), encoding='utf-8').read())
        external = {a.name.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        external |= {n.module.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module}
        assert not (external & {'pandas', 'streamlit'}), (module, external)
    out_tree = ast.parse(open(os.path.join(MODEL, 'consistency_output.py'), encoding='utf-8').read())
    defined = {n.name for n in out_tree.body if isinstance(n, ast.FunctionDef)}
    judgments = {'index_misspellings', 'index_cable_counts', 'index_rows', 'cable_defects', 'cable_remarks', 'cable_drawing_rows', 'defect_column',
                 '_kind_from_title', '_index_cable_counts', '_wno_cables', '_defect_column'}
    assert not (defined & judgments), defined & judgments


# ---------------------------------------------------------------- 段階3: 制御層（controller）

ROOT = os.path.join(MODEL, '..')


def _absolute_imports(path):
    """ファイルが import するトップレベルのパッケージ名の集合（`import x.y`・`from x.y import z` → x。相対 import は除く）。"""
    tree = ast.parse(open(path, encoding='utf-8').read())
    found = {a.name.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    found |= {n.module.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module}
    return found


def _py_files(folder):
    return [os.path.join(d, f) for d, _, files in os.walk(os.path.join(ROOT, folder)) for f in files if f.endswith('.py')]


def test_the_layers_point_one_way_view_to_controller_to_model():
    """守るもの: 画面（`app.py`）は `model` を直接 import せず、`controller` と `view` だけを使う。`controller` と `model` は streamlit に依存せず、
    `model` は `controller`・`view` を import しない（画面 → 制御 → model の一方向）。`controller` は `view` に依存しない。"""
    assert not (_absolute_imports(os.path.join(ROOT, 'app.py')) & {'model'})
    for path in _py_files('controller'):
        assert not (_absolute_imports(path) & {'streamlit', 'view', 'app'}), path
    for path in _py_files('model'):
        assert not (_absolute_imports(path) & {'streamlit', 'controller', 'view', 'app'}), path
