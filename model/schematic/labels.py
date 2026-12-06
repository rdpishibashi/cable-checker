"""展開接続図のケーブル番号のラベルと、そこから引き出した矢印・引出線をたどる（矢印の先がケーブル記号の位置）。
"""
import math
import re

from ..cable_extractor import CABLE_BODY
from .geometry import S, box_seg_dist


WNO = re.compile(r'(?<![0-9A-Z])W\s*NO\.?\s*(' + CABLE_BODY + r')(?![0-9A-Z])', re.I)
BARE = re.compile(CABLE_BODY)


def _text_below(g, t):
    """ラベル t のすぐ下（隙間 0〜文字高さの 1.5 倍、左端の差 3 以内、横に重なる）にある、同じブロックの横書きの文字。ケーブル番号を含む文字は除く。"""
    h = t.h or 2.5
    best = None
    for o in g.txts:
        if o is t or o.vertical or o.src != t.src:
            continue
        gap = t.y0 - o.y1
        if -0.2 <= gap <= 1.5 * h and o.x0 < t.x1 and o.x1 > t.x0 and abs(o.x0 - t.x0) <= 3:
            first = o.s.split('\n')[0].strip()
            if WNO.search(o.s) or BARE.fullmatch(first):
                continue
            if best is None or gap < best[0]:
                best = (gap, o)
    return best[1] if best else None


def cable_labels(g):
    """ケーブル番号のラベル。備考は、番号の後ろの文字と、ラベルのすぐ下の文字（`ACCESSORY CABLE` など。別の文字で描かれる）。"""
    out = []
    for t in g.txts:
        first = t.s.split('\n')[0]
        m = WNO.search(t.s)
        if m:
            rest = t.s[m.end():].strip()
            out.append({'cable': m.group(1).upper(), 'txt': t, 'remark': rest})
        elif BARE.fullmatch(first.strip()):
            out.append({'cable': first.strip().upper(), 'txt': t, 'remark': '', 'bare': True})
    for lab in out:
        t = lab['txt']
        if t.vertical:
            continue
        below = _text_below(g, t)
        if below is not None:
            extra = below.s.strip()
            if extra and extra not in lab['remark']:
                lab['remark'] = f"{lab['remark']}\n{extra}".strip() if lab['remark'] else extra
                lab['remark_txt'] = below      # 備考にした別の文字（viewer で強調する）
    return out


def find_arrows(g, grid):
    """矢印 = 1点で会う短い2本（1〜4.5、なす角 10〜50°）と、その点で終わる軸の線。

    Returns: [{'tip': (x, y), 'dir': (dx, dy), 'shaft': seg_index, 'heads': (i, j)}]
    """
    segs = g.segs
    ends = {}
    for i, s in enumerate(segs):
        if 0.8 <= s.length <= 4.5:
            for p, q in ((s.a, s.b), (s.b, s.a)):
                ends.setdefault((round(p[0], 1), round(p[1], 1)), []).append((i, q))
    arrows = []
    for key, lst in ends.items():
        if len(lst) < 2:
            continue
        tip = key
        for ii in range(len(lst)):
            for jj in range(ii + 1, len(lst)):
                i, qi = lst[ii]
                j, qj = lst[jj]
                ui = (qi[0] - tip[0], qi[1] - tip[1])
                uj = (qj[0] - tip[0], qj[1] - tip[1])
                li, lj = math.hypot(*ui), math.hypot(*uj)
                if abs(li - lj) > 0.3 * max(li, lj):
                    continue
                cosang = (ui[0] * uj[0] + ui[1] * uj[1]) / (li * lj)
                ang = math.degrees(math.acos(max(-1, min(1, cosang))))
                if not 10 <= ang <= 50:
                    continue
                bis = ((ui[0] / li + uj[0] / lj), (ui[1] / li + uj[1] / lj))
                bl = math.hypot(*bis)
                bis = (bis[0] / bl, bis[1] / bl)       # 先端から後ろ向き
                # 軸: 先端に端があり、後ろ向きに伸びる線（矢じりの2本以外）
                shaft = None
                for k in grid.near(tip, 0.3):
                    if k in (i, j):
                        continue
                    s = segs[k]
                    for p, q in ((s.a, s.b), (s.b, s.a)):
                        if math.dist(p, tip) < 0.15:
                            v = (q[0] - p[0], q[1] - p[1])
                            lv = math.hypot(*v)
                            if lv > 0 and (v[0] * bis[0] + v[1] * bis[1]) / lv > 0.97:
                                shaft = k
                if shaft is not None:
                    arrows.append({'tip': tip, 'dir': (-bis[0], -bis[1]), 'shaft': shaft, 'heads': (i, j)})
    return arrows


def leader_chain(g, grid, arrow, max_segs=8):
    """矢印の軸から端点でつながる線をたどる（分岐したら止める）。たどった線分の番号を返す。"""
    segs = g.segs
    chain = [arrow['shaft']]
    used = set(chain) | set(arrow['heads'])
    s = segs[arrow['shaft']]
    cur = s.b if math.dist(s.a, arrow['tip']) < 0.15 else s.a
    for _ in range(max_segs):
        nxt = []
        for k in grid.near(cur, 0.2):
            if k in used:
                continue
            t = segs[k]
            if math.dist(t.a, cur) < 0.1:
                nxt.append((k, t.b))
            elif math.dist(t.b, cur) < 0.1:
                nxt.append((k, t.a))
        if len(nxt) != 1:
            # 分岐（下線の両側に伸びる）の場合は両方を加えて止める
            for k, _ in nxt:
                chain.append(k)
                used.add(k)
            break
        k, cur = nxt[0]
        chain.append(k)
        used.add(k)
    return chain


def link_labels(g, labels, arrows, grid):
    """各ケーブル番号に、引出線でつながる矢印を割り当てる。LEADER エンティティも使う。"""
    chains = []
    for a in arrows:
        chains.append((a, leader_chain(g, grid, a)))
    for lab in labels:
        t = lab['txt']
        best = None
        for a, ch in chains:
            d = min(box_seg_dist(t, g.segs[k]) for k in ch)
            if d < 2.6 and (best is None or d < best[0]):
                best = (d, a, ch)
        for verts, src in g.leaders:
            if len(verts) < 2:
                continue
            d = min(box_seg_dist(t, S(p, q, 0, '', '')) for p, q in zip(verts, verts[1:]))
            if d < 3.5 and (best is None or d < best[0]):
                tip = verts[0]
                v = (verts[0][0] - verts[1][0], verts[0][1] - verts[1][1])
                L = math.hypot(*v) or 1
                best = (d, {'tip': tip, 'dir': (v[0] / L, v[1] / L), 'leader_entity': True, 'verts': list(verts)}, [])
        if best:
            lab['arrow'] = best[1]
            lab['chain'] = best[2]
    return labels


def sibling_arrows(lab, arrows, chains, owned, tol=0.3):
    """ラベルの矢印と引出線を共有する、ほかの矢印（同じケーブルの別の線を指す）。[(矢印, その鎖)]（先端の順）。

    1本の引出線の途中に矢印が2つ以上ある図（EE6888-639-01A の M65124: 縦の引出線が1つ目の矢じりを通り越して2つ目の矢じりで終わる）では、
    ラベルに最も近い矢印は1つだけなので、残りの矢印の先の線が芯線にならない。ここでは、引出線の鎖が線分を共有する矢印を同じケーブルのものとする。
    除くもの: 他のラベルに割り当てた矢印（`owned`）、先端が、すでに使った矢印の先端から `tol` 以内のもの（重なった二重線から同じ矢印が二度見つかる）。"""
    a0 = lab.get('arrow')
    if not a0 or a0.get('leader_entity'):
        return []
    mine = set(lab.get('chain', [])) | set(a0.get('heads', ()))
    used = [a0['tip']]
    out = []
    for a in sorted(arrows, key=lambda x: x['tip']):
        if a is a0 or id(a) in owned or any(math.dist(a['tip'], p) <= tol for p in used):
            continue
        if mine & set(chains[id(a)]):
            used.append(a['tip'])
            out.append((a, chains[id(a)]))
    return out
