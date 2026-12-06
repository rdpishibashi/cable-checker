"""アップロードされたファイルから図面の dict を作る（解析。streamlit 非依存）。

  1. `analyze_drawing(path, name)` — DXF を1回だけ読み、393 の3種類の読み取りを走らせて、図面ごとの dict にする
  2. `analyze_uploads(items_405, items_393)` — 393 のファイルに 1 を行い、405 のファイルは抽出だけを行い、一覧表の「接続図パターン」が指す
     405 の図面だけを `schematic_reader.analyze_schematic()` で読む。結果は図面の dict の `schematic` に入る。ケーブル番号の抽出結果も返す
図面の dict の中身は `consistency.py` の docstring が正。
"""
import os
import re
import tempfile

import ezdxf

from . import cable_list_table, fab_drawing, wire_number_table
from .cable_extractor import CABLE_BODY, extract_cables
from .cell_values import squash as _squash, values as _values
from .drawing_geometry import load
from .drawing_kinds import KIND_FAB, KIND_LIST, KIND_SCHEMATIC, KIND_WIRE, SET_393, SET_405
from .patterns import schematic_targets
from .schematic_reader import analyze_schematic

PHASE_DRAWINGS = 'ケーブル図の読み取り'
PHASE_EXTRACT = '展開接続図の抽出'
PHASE_SCHEMATIC = '展開接続図の読み取り'


def empty_drawing(name, no_text=False, drawing_set=SET_393):
    return {'drawing_number': name, 'set': drawing_set, 'no_text': no_text, 'kinds': [], 'list_rows': [], 'wire_rows': [],
            'wire_notes': [], 'fab_wire_numbers': set(), 'fab_notes': [], 'fab_texts': [], 'fab_text': '',
            'fab_conns': [], 'fab_text_refs': [], 'fab_tables': 0, 'schematic': None}


def analyze_drawing(path, name, doc=None):
    """DXF を1回読み、図面の dict を返す。読めなければ ValueError。

    Args:
        path: DXF のパス。
        name: 図番（拡張子なしのファイル名）。
        doc: 解析済みの ezdxf 文書（省略可。渡されたら `path` を読み直さない。読み取りのみ）。
    """
    geo = load(path, doc=doc)
    if geo.error:
        raise ValueError(geo.error)
    if not geo.txts:
        # 文字が1つも無い図面（DWG→DXF 変換で文字が輪郭線に分解されたもの等）は、表の見出しが無いので
        # どの読み取りも空になる。輪郭線は数万本の線分になり、製作図の電線の連結（総当たり）が
        # 止まったように遅くなるので、読み取りを走らせない（2026-11-18、EE3298-637-02E の旧変換版で発生）
        return empty_drawing(name, no_text=True)
    listing = cable_list_table.parse(geo)
    wire = wire_number_table.parse(geo)
    fab = fab_drawing.parse(geo)

    wire_rows = []
    for ti, table in enumerate(wire['tables'], 1):
        for r in table['rows']:
            row = {'表': ti, '行': r['_row'], '_lines': r['_lines'], '_refs': r.get('_refs', {}),
                   '削除された値': '; '.join(f'{k}:{v}' for k, v in r['_deleted'].items())}
            row.update({k: v for k, v in r.items() if not k.startswith('_')})
            wire_rows.append(row)

    fab_wire_numbers = set()
    for t in fab['tables']:
        for r in t['rows']:
            for key in ('線番', '線番_2'):
                fab_wire_numbers.update(int(n) for n in re.findall(r'\*(\d+)', r.get(key, '')))

    kinds = []
    if listing is not None:
        kinds.append(KIND_LIST)
    if wire['tables']:
        kinds.append(KIND_WIRE)
    if fab['tables']:
        kinds.append(KIND_FAB)
    return {
        'drawing_number': name,
        'set': SET_393,
        'no_text': not geo.txts,
        'kinds': kinds,
        'list_rows': listing['rows'] if listing else [],
        'wire_rows': wire_rows,
        'wire_notes': [p for p, _ in wire['notes']],
        'fab_wire_numbers': fab_wire_numbers,
        'fab_notes': [p for p, _ in fab['notes']],
        'fab_texts': fab['texts'],
        'fab_text': _squash(' '.join(t for t, _ in fab['text_refs'])),
        'fab_text_refs': fab['text_refs'],
        'fab_conns': fab_drawing.connection_rows(fab),
        'fab_tables': fab_drawing.count_table_groups(fab),
        'schematic': None,          # 2段目（analyze_uploads）が展開接続図として読んだときだけ入る
    }


def wno_cable_numbers(rows):
    """一覧表・線番設定表の行の「W No.」（ケーブル番号）欄にあるユニークなケーブル番号（`CABLE_BODY` に完全一致するものだけ。昇順）。

    線番設定表の W No. 列には `X03110` のような M・C 以外の番号もあるので、完全一致で絞る。"""
    body = re.compile(CABLE_BODY)
    return sorted({c for r in rows for c in _values(r.get('ケーブル番号')) if body.fullmatch(c)})


def table_cables(extract, drawing):
    """ケーブル一覧表・線番設定表の図面の抽出結果を、表の W No. 列（読み取り結果）のケーブル番号に置き換える。

    図面の全文字から拾う `extract_cables()` は、他の欄の参照（接続先の `W No. M06004`）や削除線で消された番号も拾うため。
    番号は `CABLE_BODY` に完全一致するものだけ（線番設定表の W No. 列には `X03110` のような M・C 以外もある）。備考は文字抽出の結果を引き継ぐ。
    対象の種類（一覧表・線番設定表）が無い図面は、extract をそのまま返す。"""
    rows = (drawing['list_rows'] if KIND_LIST in drawing['kinds'] else []) + (drawing['wire_rows'] if KIND_WIRE in drawing['kinds'] else [])
    if KIND_LIST not in drawing['kinds'] and KIND_WIRE not in drawing['kinds']:
        return extract
    cables = wno_cable_numbers(rows)
    remarks = {c['cable']: c['remark'] for c in extract['cables']}
    return dict(extract, cables=[{'cable': c, 'remark': remarks.get(c, '')} for c in cables])


def analyze_uploads(items_405, items_393, progress=None):
    """アップロードされた2つのセットを解析する。393 は抽出と 393 の読み取り、405 は抽出だけを行い、そのあと一覧表の「接続図パターン」が指す
    405 の図面だけを展開接続図として読む。

    Args:
        items_405, items_393: [(元のファイル名, bytes), ...]。呼び出し側でフィルタ・同名除去済みであること。
        progress: 省略可。`progress(完了数, 全体数, 図番またはファイル名, 段階)` を各ファイルの処理前に呼ぶ（段階は PHASE_*）。

    Returns:
        (図面の dict のリスト, 抽出結果, エラーのリスト)。抽出結果は {'405': [extract_cables の結果], '393': [...]}（図番順）。
        393 の一覧表・線番設定表は、ケーブル番号を表の W No. 列から取る（`table_cables`）。
        エラーは [(ファイル名, メッセージ), ...]。1つのファイルが壊れていても残りは処理を続ける（壊れたファイルは図面にも抽出結果にも入らない）。
    """
    drawings, errors = [], []
    extracts = {SET_405: [], SET_393: []}
    for i, (name, data) in enumerate(items_393):
        if progress:
            progress(i, len(items_393), name, PHASE_DRAWINGS)
        stem = os.path.splitext(os.path.basename(name))[0]
        try:
            def read_393(path, name=name, stem=stem):
                doc = _read_doc(path)       # 1つのファイルの抽出と読み取りで、DXF の解析は1回
                extract = extract_cables(path, name, doc=doc)      # 読めないときのエラーは抽出の文言（先に呼ぶ）
                drawing = analyze_drawing(path, stem, doc=doc)
                return table_cables(extract, drawing), drawing
            extract, drawing = _with_temp_file(data, read_393)
        except Exception as e:  # noqa: BLE001 - 壊れた DXF 1件で全体を止めない
            errors.append((name, f'{type(e).__name__}: {e}'))
            continue
        extracts[SET_393].append(extract)
        drawings.append(drawing)
    # 展開接続図として読む 405 の図面は、一覧表の「接続図パターン」が指すもの。ファイル名（図番）だけで決まるので、読む前に決められる
    stems_405 = [os.path.splitext(os.path.basename(name))[0] for name, _ in items_405]
    targets = set(schematic_targets(drawings + [empty_drawing(stem, drawing_set=SET_405) for stem in stems_405]))
    for i, ((name, data), stem) in enumerate(zip(items_405, stems_405)):
        if progress:
            progress(i, len(items_405), name, PHASE_SCHEMATIC if stem in targets else PHASE_EXTRACT)

        def read_one(path, name=name, stem=stem):
            # 1つのファイルの中で、抽出と展開接続図の読み取りを続けて行う（DXF の解析は1回）
            doc = _read_doc(path)
            extract = extract_cables(path, name, doc=doc)
            if stem not in targets:
                return extract, None, None
            try:
                return extract, analyze_schematic(path, stem, title=extract.get('title', ''), doc=doc), None
            except Exception as e:  # noqa: BLE001 - 読み取りの失敗は抽出結果を残してエラーにする
                return extract, None, f'{type(e).__name__}: {e}'
        try:
            extract, schematic, schematic_error = _with_temp_file(data, read_one)
        except Exception as e:  # noqa: BLE001
            errors.append((name, f'{type(e).__name__}: {e}'))
            continue
        extracts[SET_405].append(extract)
        drawing = empty_drawing(stem, drawing_set=SET_405)
        if schematic_error:
            errors.append((name, schematic_error))
        elif schematic is not None:
            drawing['schematic'] = schematic
            drawing['kinds'].append(KIND_SCHEMATIC)
            drawing['no_text'] = schematic['no_text']
        drawings.append(drawing)
    for results in extracts.values():
        results.sort(key=lambda r: r['drawing_number'])
    return drawings, extracts, errors


def _read_doc(path):
    """DXF を1回読んで ezdxf 文書を返す（各処理へ `doc=` で渡し、同じファイルを何度も解析しない。読み取りのみで使う）。

    読めないときは None（各処理が `doc=None` で `path` を自分で読み直し、従来どおりの文言で失敗する）。
    """
    try:
        return ezdxf.readfile(path)
    except Exception:  # noqa: BLE001 - 失敗の扱い（エラー文言）は各処理に任せる
        return None


def _with_temp_file(data, func):
    """データを一時ファイルに書き、`func(path)` を呼ぶ。"""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, 'input.dxf')
        with open(path, 'wb') as f:
            f.write(data)
        return func(path)
