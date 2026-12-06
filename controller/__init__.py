"""Cable-checker の制御層（controller）。画面（`app.py`・`view/`）と model の間に立ち、画面が必要とする操作を関数にして提供する（streamlit 非依存）。
画面は `controller` と `view` だけを使い、`model` を直接 import しない。
"""
