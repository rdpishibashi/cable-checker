"""コネクタの先の配線をたどった機器の箱の文字と、コネクタ・端子で途切れた枠（ユニットの枠）の補完。
"""
import math

from ..label_classifier import DESIGNATOR, REGION_NAME, classify_label
from .geometry import bbox, is_dashed
from .terminals import axis_rects, text_in, trace_wire


def device_names(g, grid, rects, term, E, max_box=150.0):
    """コネクタのケーブルと反対側の辺から出る線をたどり、行き着いた機器の箱の中・すぐ外の文字を返す。

    センサー・ヒーター・モーターなど、機器そのものがユニットのものは領域抽出の対象（黄色の太線の枠）に
    ならないため、配線をたどって機器の箱を見つける（2026-11-19 ユーザー決定 (a)）。
    Returns: [(文字の1行目, 経路の端点, 文字 T)]（重複なし）
    """
    r = term.get('rect') if term else None
    if not r:
        return []
    x0, y0, x1, y1 = r
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    dx, dy = cx - E[0], cy - E[1]
    horiz = abs(dx) >= abs(dy)
    # 反対側の辺
    if horiz:
        far = x1 if dx > 0 else x0
        on_far = lambda p: abs(p[0] - far) < 2.5 and y0 - 0.5 <= p[1] <= y1 + 0.5
        outward = lambda p, q: (q[0] - p[0]) * (1 if dx > 0 else -1) > 0.5
    else:
        far = y1 if dy > 0 else y0
        on_far = lambda p: abs(p[1] - far) < 2.5 and x0 - 0.5 <= p[0] <= x1 + 0.5
        outward = lambda p, q: (q[1] - p[1]) * (1 if dy > 0 else -1) > 0.5
    starts = []
    for k, s in enumerate(g.segs):
        if s.length < 1.5 or is_dashed(s):
            continue
        for p, q in ((s.a, s.b), (s.b, s.a)):
            if on_far(p) and outward(p, q):
                starts.append(k)
    out, seen = [], set()

    def box_at(pt, tol):
        best = None
        for rr in rects:
            a0, b0, a1, b1 = rr
            if a1 - a0 > max_box or b1 - b0 > max_box or rr == r:
                continue
            if a0 - tol <= pt[0] <= a1 + tol and b0 - tol <= pt[1] <= b1 + tol:
                area = (a1 - a0) * (b1 - b0)
                if best is None or area < best[0]:
                    best = (area, rr)
        return best and best[1]

    for k in starts:
        for end, _reason, path in trace_wire(g, grid, k):
            # 経路の点を順に見て、最初に機器の箱に触れた点で止める（2本の線が箱の縁の1点で会い、
            # そのまま元のコネクタへ戻る描き方がある: 602-01E のヒーター）
            pts = []
            for j in path:
                pts += [g.segs[j].a, g.segs[j].b]
            box, stop = None, end
            for pt in pts:
                if on_far(pt):
                    continue
                box = box_at(pt, 0.6)
                if box:
                    stop = pt
                    break
            if box is None:
                if on_far(end):
                    continue
                box = box_at(end, 1.5)
            if box:
                a0, b0, a1, b1 = box
                texts = text_in(g, (a0 - 6, b0 - 6, a1 + 6, b1 + 6))
            else:
                texts = [t for t in g.txts if math.dist((t.cx, t.cy), stop) < 8]
            for t in texts:
                first = t.s.split('\n')[0]
                if first not in seen:
                    seen.add(first)
                    out.append((first, stop, t))
    return out


GAP_FRAME_MIN = 8.0       # 途切れた枠として認める辺の下限
GAP_FRAME_MAX = 150.0     # 同上限（機器の箱と同じ）
GAP_FRAME_TOL = 0.6       # 辺の位置・端のずれの許容
GAP_STEP = 1.5            # 隙間を埋める部品どうしの間の小さな空き（部品の枠と文字の間）の許容
GAP_CIRCLE_MAX = 6.0      # 隙間を埋める端子円の直径の上限（RF IN の円は 4.5）
GAP_NAME_DIST = 8.0       # 枠の名称候補にする文字の、枠の辺からの距離の上限


def _axis_lines(g):
    """軸に平行な線分を (横 [(y, x0, x1)], 縦 [(x, y0, y1)]) にする（破線は除く）。"""
    hs, vs = [], []
    for s in g.segs:
        if is_dashed(s):
            continue
        if abs(s.a[1] - s.b[1]) < 0.02:
            hs.append((round((s.a[1] + s.b[1]) / 2, 2), min(s.a[0], s.b[0]), max(s.a[0], s.b[0])))
        elif abs(s.a[0] - s.b[0]) < 0.02:
            vs.append((round((s.a[0] + s.b[0]) / 2, 2), min(s.a[1], s.b[1]), max(s.a[1], s.b[1])))
    return hs, vs


def _merge_over_devices(lines, spans):
    """同じ直線上の線分をつなぐ。つなぐのは、触れている・重なっているとき、または隙間が部品（コネクタ枠・端子円）で覆われているとき。

    lines: [(レベル, 始点, 終点)]。spans(level) は、そのレベルの線を覆う部品の [(始点, 終点)]。
    Returns: [(レベル, 始点, 終点, 部品で橋渡ししたか)]"""
    by_level = {}
    for lv, a, b in lines:
        by_level.setdefault(round(lv, 1), []).append((a, b))
    out = []
    for lv, items in by_level.items():
        items.sort()
        dev = spans(lv)
        cur_a, cur_b, bridged = items[0][0], items[0][1], False
        for a, b in items[1:]:
            if a <= cur_b + 0.3:
                cur_b = max(cur_b, b)
                continue
            # 隙間 [cur_b, a] が部品の範囲だけで埋まるか
            pos, ok = cur_b, True
            while pos < a - GAP_STEP and ok:
                nxt = [e for (d0, d1) in dev for e in (d1,) if d0 <= pos + GAP_STEP and d1 > pos + 0.3]
                if nxt:
                    pos = max(nxt)
                else:
                    ok = False
            if ok:
                cur_b, bridged = max(cur_b, b), True
            else:
                out.append((lv, cur_a, cur_b, bridged))
                cur_a, cur_b, bridged = a, b, False
        out.append((lv, cur_a, cur_b, bridged))
    return out


def gapped_frame_regions(g, known_regions=()):
    """コネクタ枠・端子円で辺が途切れたユニットの枠を、領域（名称候補つき）として返す。

    領域抽出（DXF-extract-labels 由来）は、辺の途中が円（端子）で途切れた枠を閉じた領域にしない（配線ループを除くため）。また
    長方形の部品で途切れた辺の橋渡しは横線だけ。ユニットの枠がコネクタや端子の円に重なって描かれる図（EE6892-611-01B の
    `MBX2 R1`）では、領域も機器の箱も見つからず、ユニットが読めない。ここでは、辺の隙間が部品・コネクタ名の文字だけで埋まるときに限って、枠を閉じた矩形とする。
    部品で橋渡しした辺が1本もない（途切れのない）矩形は、機器の箱（`axis_rects`）と区別がつかないので返さない。
    名称候補は、枠の中にあり枠の辺から GAP_NAME_DIST 以内で、部品の枠の中でない領域名候補・機器符号候補の文字（辺に近い順。1行目）。
    機器符号候補も含めるのは、`TMP` のような英字だけの短い名称が機器符号候補に分類されるため（EE6888-639-01A の M65124 の `TMP` の枠）。
    Returns: 領域の dict（`polygon`・`area`・`name_candidates`）のリスト。`known_regions` と外接矩形が同じものは除く。
    """
    devices = list(axis_rects(g, 2.0, 60.0))
    for c in g.curves:
        if c.kind == 'CIRCLE' and max(c.size) <= GAP_CIRCLE_MAX:
            devices.append((c.center[0] - c.size[0] / 2, c.center[1] - c.size[1] / 2,
                            c.center[0] + c.size[0] / 2, c.center[1] + c.size[1] / 2))
    # 辺の隙間を埋めるのは、部品（コネクタ枠・端子円）のほか、辺に載ったコネクタ名の文字（`AMC`）
    covers = devices + [(t.x0 - 0.3, t.y0 - 0.3, t.x1 + 0.3, t.y1 + 0.3) for t in g.txts if t.y1 - t.y0 <= 8 and t.x1 - t.x0 <= 40]
    hs, vs = _axis_lines(g)
    h_spans = lambda y: [(r[0], r[2]) for r in covers if r[1] - 0.5 <= y <= r[3] + 0.5]   # noqa: E731
    v_spans = lambda x: [(r[1], r[3]) for r in covers if r[0] - 0.5 <= x <= r[2] + 0.5]   # noqa: E731
    H = [h for h in _merge_over_devices(hs, h_spans) if GAP_FRAME_MIN <= h[2] - h[1] <= GAP_FRAME_MAX]
    V = [v for v in _merge_over_devices(vs, v_spans) if GAP_FRAME_MIN <= v[2] - v[1] <= GAP_FRAME_MAX]
    tol = GAP_FRAME_TOL
    h_by = {}
    for h in H:
        h_by.setdefault((round(h[1]), round(h[2])), []).append(h)
    v_at = {}
    for v in V:
        v_at.setdefault(round(v[0]), []).append(v)

    def vside(x, y0, y1):
        for key in (round(x) - 1, round(x), round(x) + 1):
            for v in v_at.get(key, ()):
                if abs(v[0] - x) <= tol and v[1] <= y0 + tol and v[2] >= y1 - tol:
                    return v
        return None

    frames = {}
    for h in H:
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for h2 in h_by.get((round(h[1]) + dx, round(h[2]) + dy), ()):
                    if h2[0] - h[0] < GAP_FRAME_MIN or h2[0] - h[0] > GAP_FRAME_MAX:
                        continue
                    if abs(h[1] - h2[1]) > tol or abs(h[2] - h2[2]) > tol:
                        continue
                    x0, x1, y0, y1 = (h[1] + h2[1]) / 2, (h[2] + h2[2]) / 2, h[0], h2[0]
                    left, right = vside(x0, y0, y1), vside(x1, y0, y1)
                    if left and right and (h[3] or h2[3] or left[3] or right[3]):
                        frames[(round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1))] = (x0, y0, x1, y1)
    known = [bbox(r['polygon']) for r in known_regions if len(r.get('polygon') or []) >= 3]
    out = []
    for (x0, y0, x1, y1) in sorted(frames.values()):
        if any(max(abs(a - b) for a, b in zip(k, (x0, y0, x1, y1))) <= 1.0 for k in known):
            continue
        cands = []
        for t in g.txts:
            if not (x0 < t.cx < x1 and y0 < t.cy < y1):
                continue
            d = min(t.cx - x0, x1 - t.cx, t.cy - y0, y1 - t.cy)
            first = t.s.split('\n')[0].strip()
            if d <= GAP_NAME_DIST and first and classify_label(first) in (REGION_NAME, DESIGNATOR) \
                    and not any(r[0] <= t.cx <= r[2] and r[1] <= t.cy <= r[3] for r in devices):
                cands.append((round(d, 2), first))
        if cands:
            out.append({'polygon': [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], 'area': (x1 - x0) * (y1 - y0),
                        'name_candidates': sorted(set(cands))})
    return out
