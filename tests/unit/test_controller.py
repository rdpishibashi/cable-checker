"""制御層（`controller/check.py`）の単体テスト。streamlit なしで、画面から移した操作（入力の選別・件数の文言・Excel・「図面の確認」の枠）を確かめる。

画面（`app.py`）の見え方は `test_app.py` が守る。ここは、画面が使う関数が値を正しく返すことと、制御層が streamlit に依存しないことを守る。
"""
import io
import os
import subprocess
import sys
from collections import namedtuple

import openpyxl
import pytest

from controller import check
from tests.unit.test_app import both_sets

Upload = namedtuple('Upload', 'name size')


class FakeUpload:
    def __init__(self, name, data=b''):
        self.name, self._data = name, data
        self.size = len(data)

    def getvalue(self):
        return self._data


def names(files):
    return [f.name for f in files]


def test_select_files_keeps_dxf_with_a_drawing_number_name_and_the_first_of_same_names():
    """守るもの: 処理対象は図番形式の .dxf（大小文字無視）。同名は先の1件だけ（残りは skipped）。DWG は対象にも無視の件数にも入れず名前を返す。"""
    uploaded = [FakeUpload(n) for n in ('EE6892-610-01B.dxf', 'ee6892-610-01b.DXF', 'EE1111-222-01A.dxf', 'memo.txt', 'EE2222-333-01A.dwg', 'x.dxf')]
    files, ignored, skipped, dwg = check.select_files(uploaded)
    assert names(files) == ['EE6892-610-01B.dxf', 'EE1111-222-01A.dxf']
    assert ignored == 2 and skipped == ['ee6892-610-01b.DXF'] and dwg == ['EE2222-333-01A.dwg']


def test_drop_same_names_removes_files_with_the_same_stem_ignoring_case_and_extension():
    """守るもの: 両方のセットに同じ名前（拡張子・大小文字無視）があれば、393 の側を除く。"""
    kept, dropped = check.drop_same_names([FakeUpload('EE1-a.dxf'), FakeUpload('EE2-b.dxf')], [FakeUpload('ee1-A.DXF')])
    assert names(kept) == ['EE2-b.dxf'] and dropped == ['EE1-a.dxf']


def test_signature_is_name_and_size():
    assert check.signature([Upload('a.dxf', 3), Upload('b.dxf', 5)]) == (('a.dxf', 3), ('b.dxf', 5))


def test_drawing_options_lists_schematics_first_then_the_other_set_each_in_drawing_number_order():
    """守るもの: 「図面の確認」の図面の選択肢は、展開接続図（405）→ ケーブル図（393）の順で、それぞれ図番順。表示名は `図番（セット）`。"""
    f405 = [FakeUpload('EE2-405.dxf'), FakeUpload('EE1-405.dxf')]
    f393 = [FakeUpload('EE9-393.dxf'), FakeUpload('EE3-393.dxf')]
    options = check.drawing_options(f405, f393)
    assert list(options) == ['EE1-405（405）', 'EE2-405（405）', 'EE3-393（393）', 'EE9-393（393）']
    assert [check.is_schematic_option(k) for k in options] == [True, True, False, False]
    assert options['EE3-393（393）'] is f393[1]


@pytest.fixture(scope='module')
def checked(tmp_path_factory):
    """合成の2セット（M65206 の一覧表と展開接続図）を `run_check` にかけた結果と、入力ファイル。"""
    f405, f393 = both_sets(tmp_path_factory.mktemp('controller'))
    uploads_405 = [FakeUpload(n, d) for n, d in f405]
    uploads_393 = [FakeUpload(n, d) for n, d in f393]
    result, errors = check.run_check([(f.name, f.getvalue()) for f in uploads_405], [(f.name, f.getvalue()) for f in uploads_393])
    assert errors == []
    return result, uploads_405, uploads_393


def test_summary_caption_counts_drawings_cables_and_rows(checked):
    """守るもの: 件数の文言は、図面（セット別・種類別）・ケーブル番号の比較・一覧表の行（不整合・要確認）の件数を `／` でつなぐ。"""
    result = checked[0]
    text = check.summary_caption(result)
    assert text.startswith('展開接続図 2 図面・ケーブル図 1 図面（一覧表 1・線番設定表 0・製作図 0・照合した展開接続図 1）／')
    assert f"一覧表の行 {len(result['rows'])} 行（不整合 " in text and text.count('／') == 2


def test_build_workbooks_makes_both_excel_files_and_the_detail_one_has_more_sheets(checked):
    """守るもの: Excel は「照合詳細を含む」のオン・オフの2種類。オフは基本の3シートだけ、オンは全シート。"""
    books = check.build_workbooks(checked[0])
    assert set(books) == {True, False}
    sheets = {k: openpyxl.load_workbook(io.BytesIO(v)).sheetnames for k, v in books.items()}
    assert len(sheets[False]) == 3 and set(sheets[False]) < set(sheets[True]) and check.CABLE_DRAWINGS_SHEET in sheets[False]


def test_viewer_sections_for_a_fab_drawing_is_that_drawing_only_and_open(checked):
    """守るもの: 展開接続図でない図面は、その図面だけを開いた状態の1枠（役割はケーブル製作図、ケーブルは選ばない）。"""
    result, f405, f393 = checked
    by_stem = {check.stem(f.name): f for f in [*f393, *f405]}
    sections = check.viewer_sections(result, f393[0], by_stem, check.NO_CABLE, [], schematic=False)
    assert len(sections) == 1
    s = sections[0]
    assert s['role'] == check.ROLE_FAB and s['drawing'] == check.stem(f393[0].name) and s['default_open'] and s['marks'] is None and s['shapes'] is None
    assert s['title'] == check.section_title(check.ROLE_FAB, s['drawing']) == f"{check.ROLE_FAB} {s['drawing']}"


def test_viewer_sections_for_a_schematic_without_a_cable_is_the_schematic_only(checked):
    """守るもの: 展開接続図でケーブルを選ばないときは、その展開接続図だけを開いて出す（強調なし）。"""
    result, f405, f393 = checked
    by_stem = {check.stem(f.name): f for f in [*f393, *f405]}
    sections = check.viewer_sections(result, f405[0], by_stem, check.NO_CABLE, [], schematic=True)
    assert [(s['role'], s['default_open'], s['marks']) for s in sections] == [(check.ROLE_SCHEMATIC, True, None)]


def test_viewer_sections_for_a_cable_lists_related_drawings_with_marks_and_only_the_schematic_open(checked):
    """守るもの: ケーブルを選ぶと、関連する図面（選んだ展開接続図・一覧表…）を強調つきで並べ、開くのは選んだ展開接続図だけ。入力に無い図面の枠は出さない。"""
    result, f405, f393 = checked
    stem = check.stem(f405[0].name)
    cables = check.cable_choices(result, stem)
    assert cables[0] == check.NO_CABLE and 'M65206' in cables
    by_stem = {check.stem(f.name): f for f in [*f393, *f405]}
    sections = check.viewer_sections(result, f405[0], by_stem, 'M65206', [], schematic=True)
    assert sections[0]['role'] == check.ROLE_SCHEMATIC and sections[0]['drawing'] == stem
    assert [s['default_open'] for s in sections] == [True] + [False] * (len(sections) - 1)
    assert all(s['marks'] is not None and s['cable'] == 'M65206' for s in sections) and len(sections) >= 2
    without_list = {k: v for k, v in by_stem.items() if k not in {check.stem(f.name) for f in f393}}
    assert len(check.viewer_sections(result, f405[0], without_list, 'M65206', [], schematic=True)) < len(sections)


def test_viewer_sections_adds_the_referenced_drawings_closed_after_the_related_ones():
    """守るもの: 図中の参照で一致した図面（自分自身を除く）は、閉じた枠として最後に足す。タイトルは `参照図面（パターン） 図番`。ケーブルを選んでいれば強調は空（選んでいなければ None）。"""
    result = {'rows': [], 'drawings': [], 'details': []}
    a, b = FakeUpload('EE1-405-01A.dxf'), FakeUpload('EE1-405-02A.dxf')
    by_stem = {'EE1-405-01A': a, 'EE1-405-02A': b}
    refs = [{'pattern': '-405-02', 'texts': ['to X'], 'matches': ['EE1-405-02A', 'EE1-405-01A']}]
    sections = check.viewer_sections(result, a, by_stem, check.NO_CABLE, refs, schematic=True)
    assert [(s['title'], s['drawing'], s['default_open'], s['marks']) for s in sections] == [
        (f'{check.ROLE_SCHEMATIC} EE1-405-01A', 'EE1-405-01A', True, None), ('参照図面（-405-02） EE1-405-02A', 'EE1-405-02A', False, None)]


def test_related_drawing_lines_lists_each_text_in_the_drawing_with_whether_the_drawing_can_be_shown():
    """守るもの: 参照図面の表示行は、図面中の参照の文字ごとに1行（パターンは文字に含まれるので別に出さない。文字は全部出す）で、
    入力ファイルに一致する図面があれば「参照図面枠で表示できる」、無ければ「参照図面が入力ファイルに含まれていない」。
    1つの文字が複数の参照を持つ（`(-405-01,02)`）ときだけ、パターンごとの状態を並べる。Markdown の記号は文字として出す。参照が無ければ空。"""
    assert check.related_drawing_lines([]) == []
    lines = check.related_drawing_lines([
        {'pattern': '-405-08', 'texts': ['to POWER LINE (SYSTEM I/F BOX) (-405-08)', 'b', 'c', 'd'], 'matches': ['EE1-405-08A']},
        {'pattern': '-405-07', 'texts': ['to POWER LINE (-405-07)'], 'matches': []},
        {'pattern': '-405-01', 'texts': ['to X_1 (-405-01,02)'], 'matches': ['EE1']},
        {'pattern': '-405-02', 'texts': ['to X_1 (-405-01,02)'], 'matches': []}])
    assert lines[0] == '**参照図面**（図面中にある参照図面）'
    assert lines[1] == '- to POWER LINE (SYSTEM I/F BOX) (-405-08)：参照図面枠で表示できる'
    assert lines[2:5] == ['- b：参照図面枠で表示できる', '- c：参照図面枠で表示できる', '- d：参照図面枠で表示できる']
    assert lines[5] == '- to POWER LINE (-405-07)：参照図面が入力ファイルに含まれていない'
    assert lines[6] == '- to X\\_1 (-405-01,02)：-405-01 は参照図面枠で表示できる／-405-02 は参照図面が入力ファイルに含まれていない'


def test_controller_does_not_load_streamlit():
    """守るもの: 制御層（と、それが使う model）は streamlit を読み込まない（画面なしで動く）。新しいプロセスで import して調べる。"""
    code = "import sys, controller.check; sys.exit(1 if 'streamlit' in sys.modules else 0)"
    done = subprocess.run([sys.executable, '-c', code], cwd=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'), capture_output=True)
    assert done.returncode == 0, done.stderr.decode()[-500:]
