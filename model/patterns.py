"""図番パターンの解決（一覧表の製作図パターン・接続図パターン、製作図の注記の線番設定表パターン、図中の参照）。

パターンの解決はセットの中で行う: 製作図・線番設定表のパターンは 393 のセット、接続図パターンと図中の参照は 405 のセット。
照合（`consistency`・`checks`）と出力（図番パターン照合・ケーブル記載図面）が使う。
"""
import re

from .cell_values import values as _values
from .drawing_kinds import KIND_REF, SET_393, SET_405

def fab_pattern_regex(pattern):
    """一覧表の製作図パターン（`*` は任意の1文字）。末尾に改訂記号（英字1字）があってもよい。"""
    body = ''.join('[0-9A-Z]' if c == '*' else re.escape(c) for c in pattern.upper())
    return re.compile(f'^{body}[A-Z]?$')


def wire_pattern_regex(pattern):
    """製作図の注記の線番設定表パターン（`-634-07`）。頭の `<英字2><数字4>` は任意、末尾の改訂記号も任意。"""
    return re.compile(r'^[A-Z]{2}\d{4}' + re.escape(pattern.upper()) + '[A-Z]?$')


def index_by_set(drawings, drawing_set):
    """セットごとの {図番: 図面の dict}。パターンの解決はセットの中で行う（製作図・線番設定表は 393、展開接続図は 405）。"""
    return {d['drawing_number']: d for d in drawings if d['set'] == drawing_set}


def resolve(regex, by_name):
    return [d for name, d in by_name.items() if regex.match(name.upper())]


def resolve_all(patterns, make_regex, by_name):
    """パターンごとに図面を探す。Returns: (図面のリスト, 不合格の内容 または None)。"""
    found, problems = [], []
    for p in patterns:
        hits = resolve(make_regex(p), by_name)
        if len(hits) != 1:
            names = '、'.join(d['drawing_number'] for d in hits)
            problems.append(f'{p}: {len(hits)}件' + (f'（{names}）' if hits else ''))
            continue
        if hits[0]['no_text']:
            problems.append(f'{p}: {hits[0]["drawing_number"]} に文字が無い（読み取れない図面）')
            continue
        found.append(hits[0])
    return found, ('、'.join(problems) if problems else None)


def cable_wire_rows(cable, wire_drawings):
    return [(d, r) for d in wire_drawings for r in d['wire_rows'] if cable in _values(r.get('ケーブル番号'))]


# ---------------------------------------------------------------- 展開接続図の読み取り（2段目）

def schematic_targets(drawings):
    """一覧表の「接続図パターン」が指す展開接続図（405 のセット）の図番（昇順）。この図面だけを展開接続図として読む。"""
    by_name = index_by_set(drawings, SET_405)
    patterns = {p for d in drawings for r in d['list_rows'] for p in _values(r.get('接続図パターン'))}
    return sorted({d['drawing_number'] for p in patterns for d in resolve(fab_pattern_regex(p), by_name)})


def pattern_resolutions(drawings):
    """図面パターンの解決結果。どのパターンが、どの図面に、何件当たったか（照合 1・3・5 の根拠）。

    Returns: [{'図面種別', '参照元図面種別', 'パターン', '参照元の図番', '当たった図面', '件数', '備考'}, ...]
        図面種別: パターンが指す図面の種類（製作図・線番設定表・展開接続図）。
        参照元図面種別: パターンの書かれている場所（一覧表／製作図の注記／線番設定表の注記／図中の参照）。
        一覧表＝ケーブル一覧表の製作図パターン・接続図パターン、図中の参照＝展開接続図の `to … (-405-08)` のような文字（備考に参照元の文字。照合には使わない）。
    """
    by_393, by_405 = index_by_set(drawings, SET_393), index_by_set(drawings, SET_405)
    out, seen = [], set()

    def add(kind, source_kind, pattern, make_regex, source, by_name, remark=''):
        hits = resolve(make_regex(pattern), by_name)
        key = (kind, source_kind, pattern, source)
        if key in seen:
            return
        seen.add(key)
        note = ' ／ '.join(x for x in (remark, '文字が無い図面' if any(h['no_text'] for h in hits) else '') if x)
        out.append({'図面種別': kind, '参照元図面種別': source_kind, 'パターン': pattern, '参照元の図番': source,
                    '当たった図面': '、'.join(h['drawing_number'] for h in hits), '件数': len(hits), '備考': note})
    for d in sorted(drawings, key=lambda d: d['drawing_number']):
        src = d['drawing_number']
        for r in d['list_rows']:
            for p in _values(r.get('製作図パターン')):
                add('製作図', '一覧表', p, fab_pattern_regex, src, by_393)
            for p in _values(r.get('接続図パターン')):
                add('展開接続図', '一覧表', p, fab_pattern_regex, src, by_405)
        for p in d['fab_notes']:
            add('線番設定表', '製作図の注記', p, wire_pattern_regex, src, by_393)
        for p in d['wire_notes']:
            add('製作図', '線番設定表の注記', p, fab_pattern_regex, src, by_393)
        refs = {}
        for ref in (d.get('schematic') or {}).get('refs', []):
            refs.setdefault(ref['pattern'], []).append(ref['text'])
        for p, texts in refs.items():
            add('展開接続図', KIND_REF, p, wire_pattern_regex, src, by_405, remark=' ／ '.join(texts))
    return out


def fab_drawings_by_cable(drawings):
    """ケーブル番号 → そのケーブルの製作図の図番（一覧表の行の製作図パターンが当たった 393 の図面。0件・複数件もそのまま）。

    製作図にはケーブル番号が書かれていないので、一覧表のパターン経由でだけ分かる。"""
    by_393 = index_by_set(drawings, SET_393)
    out = {}
    for d in drawings:
        for row in d['list_rows']:
            for p in _values(row.get('製作図パターン')):
                for hit in resolve(fab_pattern_regex(p), by_393):
                    out.setdefault(row['ケーブル番号'], set()).add(hit['drawing_number'])
    return {cable: sorted(names) for cable, names in out.items()}
