"""整合性チェックの1つの項目（セル）。比較（図面の種別・記号・根拠）を集め、最も重い記号をセルの判定にする。"""

from ..cell_values import SEP, squash as _squash
from ..symbols import NA, NG, OK, SEVERITY
from .items import B_EMPTY, B_MATCH


def lightest(items, key):
    """最も軽い（一致に近い）ものを返す。同じなら先のもの。"""
    return min(items, key=key) if items else None


class Cell:
    """1つの項目（整合性チェックの1セル）。比較（図面の種別・記号・根拠）を集め、最も重い記号をセルの判定にする。"""

    def __init__(self, label, note=''):
        self.label = label           # 照合明細の「項目」
        self.comparisons = []        # [(図面の種別, 記号, 根拠)]
        self.values = {}             # {'一覧表': ..., '線番設定表': ..., '製作図': ..., '展開接続図': ...}
        self.sources = []            # 参照した図面の図番
        self.note = note             # 比較が1つも無いときの理由
        self.decided = []            # 展開接続図でユニットを決めた文字 [(記号, 文字)]（viewer の強調が使う。照合を二重にしないため）
        self.near = []               # 読めない端末の「近くに同じ文字」[{'text', 'anchor'}]（viewer がその文字を △ の色にする）
        self.other_unit = False      # ユニットが違う（括弧の語が食い違う）ので、この端末の端子は採らない（viewer は端の名前・ピン・端末の図形を強調しない）

    def add(self, kind, symbol, basis):
        self.comparisons.append((kind, symbol, basis))
        return self

    def remove_comparisons(self, predicate):
        """`predicate(比較)` が真の比較を外し、外したものを（元の順に）返す。残りの比較の順は変えない。後から決まる規則（近くの文字・製作図の機器符号など）が、先に付けた比較を置き換えるときに使う。"""
        removed = [x for x in self.comparisons if predicate(x)]
        self.comparisons = [x for x in self.comparisons if not predicate(x)]
        return removed

    def clear(self, note):
        """比較をすべて捨て、比較が無い理由（note）だけにする（一覧表の値が空の項目）。"""
        self.comparisons = []
        self.note = note
        return self

    def add_near(self, text, anchor):
        """viewer が △ の色にする「近くに同じ文字」を足す（同じ基準点がすでにあれば足さない）。"""
        if not any(h['anchor'] == anchor for h in self.near):
            self.near.append({'text': text, 'anchor': anchor})
        return self

    def value(self, kind, text):
        if text:
            self.values[kind] = text
        return self

    def source(self, *names):
        for n in names:
            if n and n not in self.sources:
                self.sources.append(n)
        return self

    @property
    def symbol(self):
        return max((s for _, s, _ in self.comparisons), key=lambda s: SEVERITY[s], default=NA)

    @property
    def basis(self):
        if not self.comparisons:
            return self.note
        return '／'.join(f'{k} {s} {b}' for k, s, b in self.comparisons)


def fab_text_cell(label, values, fabs, fab_ok):
    """製作図の文字に値があるか（部品種別・ケーブル種類。文字どおりの一致。空白を除き大文字で比べる）。"""
    cell = Cell(label).value('一覧表', SEP.join(values))
    if not values:
        cell.note = B_EMPTY
    elif not fab_ok:
        cell.note = '製作図の図面が特定できない'
    else:
        missing = [v for v in values if not any(_squash(v) in d['fab_text'] for d in fabs)]
        cell.source(*(d['drawing_number'] for d in fabs))
        cell.value('製作図', '、'.join(v for v in values if v not in missing))
        cell.add('製作図', NG if missing else OK, f'図面に無い: {"、".join(missing)}' if missing else B_MATCH)
    return cell
