"""照合で使う名前の比較用の鍵と、一覧表の値の読み取りの補助（ユニット名・モジュール・機器符号・芯数）。他の checks モジュールに依存しない。"""

import re
import unicodedata

from .. import wire_number_table
from ..cell_values import code_matches_name, nfkc_squash as _nfkc_squash, squash as _squash, values as _values


def unit_key(s):
    """ユニット名の比較用: NFKC・括弧の補足と `*`（モジュールの伏せ字）を除く・空白を詰める・大文字。"""
    s = re.sub(r'\([^)]*\)', '', unicodedata.normalize('NFKC', s or ''))
    return _squash(s).replace('*', '')


def module_key(module):
    return _nfkc_squash(module).replace('*', '')


_MODULE_TOKEN = re.compile(r'(?<![0-9A-Z])[FR]\d(?![0-9A-Z])')


def module_tokens(text):
    return set(_MODULE_TOKEN.findall(unicodedata.normalize('NFKC', text or '').upper()))


def core_count(row):
    m = re.search(r'\d+', row.get('芯数') or '')
    return int(m.group()) if m else None


def code_match(code, names):
    """一覧表の機器符号（`*` は任意の1文字）が、405 の端の名前（1行目・括弧の前）にあるか。`GND` を含めば `GND` を含む名前と一致。"""
    return any(code_matches_name(code, n) for n in names)


def term_match(term, codes):
    """線番設定表の端子台が、一覧表の機器符号と完全一致するか（`ELB087 or CB087` は各部品が揃うこと）。"""
    parts = [p.strip() for p in term.split(' or ')]
    return term in codes or all(p in codes for p in parts)


def unit_kind(unit, units):
    """線番設定表の接続先のユニット名と、一覧表のユニット名（複数値のどれか）の一致の種類: '一致'・'近似'・''。"""
    kinds = [wire_number_table.unit_match(unit, u) for u in units]
    kinds = [k for k in kinds if k]
    return '一致' if '一致' in kinds else ('近似' if kinds else '')


def all_unit_keys(drawings):
    """一覧表に出てくるユニット名（とユニット名＋モジュール）の比較用キー。近傍のラベルが「ユニット名のラベル」かの判定に使う。"""
    keys = set()
    for d in drawings:
        for r in d['list_rows']:
            for i in (1, 2):
                module = module_key(r.get(f'端末{i}_モジュール'))
                for unit in _values(r.get(f'端末{i}_ユニット')):
                    for part in unit.split(','):
                        k = unit_key(part)
                        if len(k) >= 2:
                            keys.add(k)
                            if module:
                                keys.add(k + module)
    return keys


def paren_words(s):
    """名前の括弧の中の語（NFKC・空白を詰めた大文字の集合）。`DC PS1 R1(MASTER) (GEXUS15)` → {MASTER, GEXUS15}。"""
    return {re.sub(r'\s+', '', w).upper() for w in re.findall(r'\(([^)]*)\)', unicodedata.normalize('NFKC', s or '')) if w.strip()}
