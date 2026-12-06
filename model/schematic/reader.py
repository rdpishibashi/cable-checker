"""1枚の展開接続図を読む（`analyze_schematic`）。ケーブル記号ごとに芯線・両端の端末・ユニットの根拠（領域の名称候補・機器の箱の文字・近くの文字）を集め、図中の参照（`find_references`）を読む。
"""
import math
import re
import unicodedata

from ..cable_extractor import extract_cables
from ..region_detector import DEFAULT_REGION_CONFIG, _point_in_polygon, analyze_dxf_regions
from .cable_symbols import find_shield, find_symbols, wires_through
from .devices import device_names, gapped_frame_regions
from .geometry import Grid, load
from .labels import cable_labels, find_arrows, leader_chain, link_labels, sibling_arrows
from .terminals import axis_rects, clip_at_terminal_circle, inner_point, narrow_rects, terminal_at, trace_wire, wire_label_texts


NEAR_LABEL_DIST = 50.0     # 機器符号のラベルから「近傍」とみなす距離（試作の決定: 30 では足りず、80 は遠すぎる）
NEAR_TEXT_RADIUS = 100.0   # 端末が読めないとき、ケーブル記号の中心からこの半径内に同じ文字があれば示す（ユーザー決定 2026-12-06）


REGION_CFG = {**DEFAULT_REGION_CONFIG, 'detect_minor_regions': True, 'local_rotation': True}


# min_face_ratio は既定（0.5%）のまま。0.02% まで下げても機器の箱は領域にならず、結果が同じだった（試作の実測）。
def _regions_at(regions, pt):
    """点を含む、名称候補を持つ領域（面積の小さい順）。"""
    hits = [r for r in regions if r.get('name_candidates') and len(r.get('polygon') or []) >= 3
            and _point_in_polygon(pt, r['polygon'])]
    return sorted(hits, key=lambda r: r.get('area', 0))


def _term_points(term, inner):
    """端末の位置の候補: ラベル・コネクタ枠（端子の円）の中心・枠のユニット側の点。

    コネクタはユニット枠の線の上に載るので、ラベルだけだと領域の外に出ることがある（405-08A の CN100IN）。
    """
    pts = []
    if term.get('name_pt'):
        pts.append(term['name_pt'])
    if term.get('rect'):
        x0, y0, x1, y1 = term['rect']
        pts.append(((x0 + x1) / 2, (y0 + y1) / 2))
    if term.get('center'):
        pts.append(term['center'])
    if inner:
        pts.append(inner)
    return pts


def _empty_end():
    return {'kind': None, 'name': None, 'pin': None, 'regions': [], 'devices': [], 'nearby': [], '_refs': {}, '_shape': None}


def _term_shape(term):
    """端末の図形（viewer の重ね書き用）: コネクタ枠は {'rect': (x0, y0, x1, y1)}、端子の円は {'circle': ((cx, cy), 半径)}。接地などは None。"""
    if term.get('rect'):
        return {'rect': tuple(term['rect'])}
    if term.get('center') and term.get('radius'):
        return {'circle': (tuple(term['center']), term['radius'])}
    return None


def _segs_of(g, ks):
    return [[tuple(g.segs[k].a), tuple(g.segs[k].b)] for k in ks]


def _end_info(g, grid, device_rects, regions, E, term, inner):
    """芯線の1つの端の事実: 端末の種類・名前・ピンと、ユニットの根拠（領域の名称候補・機器の文字・近傍の文字）。"""
    if not term:
        return _empty_end()
    names = []
    for pt in _term_points(term, inner):
        for r in _regions_at(regions, pt):
            for _d, cand in r['name_candidates']:     # 最有力候補でなくても、候補のどれかが合えばよい
                if cand not in names:
                    names.append(cand)
    devices, device_refs = [], {}
    for txt, _stop, dt in device_names(g, grid, device_rects, term, E):
        if txt not in devices:
            devices.append(txt)
            device_refs[txt] = dt.ref
    nearby, nearby_refs = [], {}
    if term.get('name_pt'):
        for t in g.txts:
            d = math.dist((t.cx, t.cy), term['name_pt'])
            if d <= NEAR_LABEL_DIST:
                nearby.append((t.s.split('\n')[0], round(d, 1), t.s, t.ref))
        nearby.sort(key=lambda x: x[1])
        for first, _d, _full, ref in nearby:
            nearby_refs.setdefault(first, ref)
        nearby = [(first, d, full) for first, d, full, _ref in nearby]
    # 領域の名称候補は文字列しか持たないので、端の位置に最も近い同じ文字を探す（見つからなければ位置なし）
    at = term.get('name_pt') or (inner if inner else None)
    region_refs = {}
    for cand in names:
        same = [t for t in g.txts if cand in (t.s, t.s.split('\n')[0].strip(), t.s.strip(), ' '.join(t.s.split()))]   # 名称候補は改行を空白にした全文のこともある
        if same and at:
            region_refs[cand] = min(same, key=lambda t: math.dist((t.cx, t.cy), at)).ref
        elif same:
            region_refs[cand] = same[0].ref
    refs = {'name': term['name_t'].ref if term.get('name_t') else None,
            'pin': term['pin_t'].ref if term.get('pin_t') else None,
            'regions': region_refs, 'devices': device_refs, 'nearby': nearby_refs}
    return {'kind': term['kind'], 'name': term['connector'], 'pin': term['pin'],
            'regions': names, 'devices': devices, 'nearby': nearby, '_refs': refs, '_shape': _term_shape(term)}


# 図中の参照: 「to POWER LINE (SYSTEM I/F BOX) (-405-08)」のように、括弧の中の `-英数字3-英数字2` が参照先の図番（の一部）を示す。
# 括弧の中はその後ろに任意の文字が続いてよい（`(-405-05 3/4)` のシート番号など）。
# `(-405-01,02)` のようにカンマで続く2桁は、頭の `-405-` を引き継ぐ別の参照（`-405-01` と `-405-02`）。`-405-01,-405-02` も同じ。
_REF_RE = re.compile(r'\(\s*(-[0-9A-Z]{3}-[0-9A-Z]{2})([^()]*)\)')
_REF_NEXT_RE = re.compile(r'\s*[,、]\s*(-[0-9A-Z]{3}-[0-9A-Z]{2}|[0-9A-Z]{2})(?![0-9A-Z])')


def find_references(texts):
    """図中の文字から、他の図面への参照 `(-xxx-xx…)` を拾う。

    Args:
        texts: 文字列のリスト（改行・全角は問わない。NFKC で正規化して見る）。`(-405-01,02)` は `-405-01` と `-405-02` の2件になる。
    Returns:
        [{'pattern': '-405-08', 'text': 参照を含む文字（空白を1つに詰めたもの）}, ...]（文字の出現順、(pattern, text) の重複は除く）。
    """
    out, seen = [], set()
    for raw in texts:
        text = re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', raw or '')).strip()
        for m in _REF_RE.finditer(text.upper()):
            patterns, rest, prefix = [m.group(1)], m.group(2), m.group(1)[:-2]
            while (n := _REF_NEXT_RE.match(rest)):
                patterns.append(n.group(1) if n.group(1).startswith('-') else prefix + n.group(1))
                rest = rest[n.end():]
            for pattern in patterns:
                if (pattern, text) not in seen:
                    seen.add((pattern, text))
                    out.append({'pattern': pattern, 'text': text})
    return out


def _rect_made_by(r, segs, tol=0.05):
    """矩形 r の辺のどれかに、segs（芯線自身の線分）のどれかが全部載っているか。載っていれば、この矩形は芯線が作ったもの
    （U 字の線とコネクタの辺で閉じた長方形）で、コネクタの枠ではない。"""
    x0, y0, x1, y1 = r
    for s in segs:
        (ax, ay), (bx, by) = s.a, s.b
        if abs(ay - by) < tol and (abs(ay - y0) < tol or abs(ay - y1) < tol) and x0 - tol <= min(ax, bx) and max(ax, bx) <= x1 + tol:
            return True
        if abs(ax - bx) < tol and (abs(ax - x0) < tol or abs(ax - x1) < tol) and y0 - tol <= min(ay, by) and max(ay, by) <= y1 + tol:
            return True
    return False


def _loop_ends(g, grid, device_rects, regions, rects, narrow, traces, path_all, side):
    """両端が記号の同じ側に着く芯線（U 字のジャンパ線。EE6886-614-01A の M65027: 1つのコネクタの端子 5 と 6 をつなぐ）の両端。

    芯線自身が作る長方形（U 字の線＋コネクタの辺）はコネクタの枠にしない。両端のコネクタが見つかったときだけ、2つ目の端を反対側のキーに入れて
    返す（同じキーだと後の端が前の端を上書きし、ピンが片方しか残らない）。どちらかの端が見つからなければ None（従来の読み方に戻す）。"""
    own = [g.segs[j] for j in path_all]
    wire_rects = [r for r in rects if not _rect_made_by(r, own)]
    infos = []
    for E, _reason, path_ in traces:
        wire_dir = g.segs[path_[-1]].dir()
        term = terminal_at(g, wire_rects, E, wire_dir, narrow)
        if not term or term.get('kind') != 'box':
            return None
        infos.append(_end_info(g, grid, device_rects, regions, E, term, inner_point(term, E, wire_dir)))
    other = '+' if side == '-' else '-'
    return {side: infos[0], other: infos[1]}


def near_texts(g, centers, radius=NEAR_TEXT_RADIUS):
    """centers（ケーブル記号の中心の一覧。複数あれば最も近いもの）から radius 以内にある図面の文字。
    Returns: [{'text': 文字, 'anchor': 文字の基準点, 'dist': 中心からの距離}]（近い順）。端末が読めないセルの手がかり（`consistency` が一覧表の値と比べる）。"""
    out = []
    for t in g.txts:
        d = min((math.dist((t.cx, t.cy), c) for c in centers), default=None)
        if d is not None and d <= radius:
            out.append({'text': t.s, 'anchor': t.ref, 'dist': d})
    return sorted(out, key=lambda x: x['dist'])


def analyze_schematic(path, name, title=None, doc=None):
    """1枚の展開接続図を読み、ケーブル番号の出現ごとの芯線と両端の事実を返す。

    `title` が渡されたら図面のタイトルとして使う（抽出で取得済み）。`None` なら `extract_cables()` で取る。
    `doc`（解析済みの文書）が渡されたら、読み取り・タイトル抽出・領域検出のどれも `path` を読み直さない（読み取りのみ）。

    Returns:
        {'title': タイトル, 'error': 読めなかった理由（無ければ ''）, 'no_text': 文字が1つも無い,
         'region_error': 領域抽出の失敗理由（無ければ ''）,
         'refs': [{'pattern': '-405-08', 'text': 'to POWER LINE (-405-08)'}]（図中の「(-xxx-xx…)」＝他の図面への参照）,
         'occurrences': [{'cable', 'remark', 'how', 'wires': [{'labels': [...], 'ends': {'-': END, '+': END}}], '_near_texts': [...]}]}
        `how`: ellipse（楕円）・capsule（長円）・via-line（シールドや円筒の側面の線経由）・single（1本の線）・
        beside（引出線なしで円筒の横に置いたラベル）・none（引出線が見つからない）。
        `ends` のキーは、記号の中心から見て負の側が '-'、正の側が '+'（端が片側にしか無ければ1つだけ）。
        END: {'kind': 'box'|'circle'|'gnd'|None, 'name', 'pin', 'regions', 'devices', 'nearby'}。
        `nearby` は [(文字の1行目, 距離, 文字の全体), ...]（機器符号のラベルから NEAR_LABEL_DIST 以内。近い順）。
    """
    out = {'title': '', 'error': '', 'no_text': False, 'region_error': '', 'refs': [], 'occurrences': []}
    g, _doc = load(path, doc=doc)
    if g.error:
        out['error'] = g.error
        return out
    if title is not None:
        out['title'] = title
    else:
        try:
            out['title'] = extract_cables(path, name, doc=doc).get('title', '')
        except Exception:  # noqa: BLE001 - タイトルが取れなくても読み取りは続ける
            pass
    if not g.txts:
        out['no_text'] = True
        return out
    out['refs'] = find_references([t.s for t in g.txts])
    try:
        analysis = analyze_dxf_regions(path, REGION_CFG, doc=doc)
        regions = list(analysis.get('regions', [])) + list(analysis.get('minor_regions', []))
    except Exception as e:  # noqa: BLE001 - 領域が取れなくても、機器・近傍の根拠で判定できる
        out['region_error'] = f'{type(e).__name__}: {e}'
        regions = []
    regions += gapped_frame_regions(g, regions)      # コネクタ・端子で辺が途切れたユニットの枠（領域抽出が閉じない）

    grid = Grid(g.segs)
    rects = axis_rects(g, 2.0, 60.0)             # コネクタ枠・端子台
    narrow = narrow_rects(g)                     # 細長いコネクタ枠（芯線に直交するものだけ端末にする）
    device_rects = axis_rects(g, 2.0, 150.0)     # 機器の箱
    arrows = find_arrows(g, grid)
    labels = link_labels(g, cable_labels(g), arrows, grid)
    chains = {id(a): leader_chain(g, grid, a) for a in arrows}
    owned = {id(lab['arrow']) for lab in labels if lab.get('arrow')}
    for lab in labels:
        symbols, how = find_symbols(g, grid, lab)
        wires, seen = [], set()
        arrow = lab.get('arrow') or {}
        # (記号, 記号を探した矢印の先端): ラベルの矢印と、同じ引出線の別の矢印
        targets = [(symbols, arrow.get('tip'))]
        leader_segs = list(lab.get('chain', [])) + list(arrow.get('heads', ()))
        for a2, ch2 in sibling_arrows(lab, arrows, chains, owned):
            syms2, how2 = find_symbols(g, grid, dict(lab, arrow=a2, chain=ch2))
            if syms2:
                targets.append((syms2, a2['tip']))
                leader_segs += [k for k in list(ch2) + list(a2['heads']) if k not in leader_segs]
                if not symbols:
                    how = how2
        leader = (_segs_of(g, leader_segs)
                  + [[tuple(p), tuple(q)] for p, q in zip(arrow.get('verts', []), arrow.get('verts', [])[1:])])
        sym_shapes = [{'shape': sym.get('shape', 'ellipse'), 'box': tuple(sym['box'])} for syms, _t in targets for sym in syms if 'box' in sym]
        for sym, tip in [(sym, tip) for syms, tip in targets for sym in syms]:
            if 'wire' in sym:
                ks, box = [sym['wire']], None
                center = tip
            else:
                ks, box = wires_through(g, sym['box'], sym_color=sym['color']), sym['box']
                center = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            for k in ks:
                if k in seen:
                    continue
                seen.add(k)
                d = g.segs[k].dir()
                horiz = abs(d[0]) >= abs(d[1])
                traces = trace_wire(g, grid, k)
                path_all = []
                for _E, _reason, path_ in traces:
                    path_all += [j for j in path_ if j not in path_all]
                seen.update(path_all)           # 同じ芯線（U 字の線など）を、別の線分から二度たどらない
                sides = ['-' if ((E[0] - center[0]) if horiz else (E[1] - center[1])) < 0 else '+' for E, _r, _p in traces]
                ends = None
                if len(traces) == 2 and sides[0] == sides[1]:
                    ends = _loop_ends(g, grid, device_rects, regions, rects, narrow, traces=traces, path_all=path_all, side=sides[0])
                if ends is None:
                    ends = {}
                    for (E, _reason, path_), side in zip(traces, sides):
                        if box:
                            E = clip_at_terminal_circle(g, E, side, horiz, box)
                        term = terminal_at(g, rects, E, g.segs[path_[-1]].dir(), narrow)   # 曲がった芯線は端の線分の向き
                        ends[side] = _end_info(g, grid, device_rects, regions, E, term, inner_point(term, E, g.segs[path_[-1]].dir()))
                wl = wire_label_texts(g, k, box)
                wires.append({'labels': [t.s for t in wl], 'ends': ends, '_label_refs': [t.ref for t in wl],
                              '_path': _segs_of(g, path_all)})
        shield = None
        if how in ('ellipse', 'capsule'):
            for sym in symbols:
                if 'box' in sym:
                    shield = find_shield(g, grid, sym['box'])
                    if shield:
                        break
        centers = [((s['box'][0] + s['box'][2]) / 2, (s['box'][1] + s['box'][3]) / 2) for s in sym_shapes] or [(lab['txt'].cx, lab['txt'].cy)]
        out['occurrences'].append({'cable': lab['cable'], 'remark': lab['remark'], 'how': how, 'wires': wires,
                                   '_near_texts': near_texts(g, centers), '_label_ref': lab['txt'].ref, '_leader': leader, '_symbols': sym_shapes, '_shield': shield,
                                   '_remark_ref': ((lab['remark_txt'].s.split('\n')[0], lab['remark_txt'].ref) if lab.get('remark_txt') else None)})
    return out
