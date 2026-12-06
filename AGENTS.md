# このワークスペースの AI エージェント向けルール

## SPSS Modeler ストリーム（.str）の扱い

- `.str` と `.nod` は **バイナリ**。`read_file` で読まない（hook がブロックし、代替手順を案内する）。
- `.str` の中身を知りたい／説明したい → skill **`spss-str-decode`**（`.bob\strcodec\strcodec.cmd decode "<file.str>"` → `<名前>.strcode/summary.md`, `stream.py`）。プロンプトで `.str` に触れると hook が summary を自動注入する。
- ノードの**設定値**は、ユーザーが Modeler の GUI から 1 回コピーして `.str` の隣の `<名前>.gui.py` に貼ったコードから取り込む（取り込むまでは構造だけ）。summary が `stage: STRUCTURE ONLY` で設定値が必要なら、summary 末尾の「GUI からコードを取得」の案内を**文面を変えずにそのまま**ユーザーに見せる。コードをチャットに貼るよう頼まない（貼られたら hook が保存してプロンプトを止める）。`<名前>.gui.py` は直接読まない。
- `.str` を再現・修正・作り直したい → skill **`spss-str-rebuild`**（stream.py を編集 → `strcodec.cmd rebuild` → spss-clemb-mcp で実行 → `report` / `verify`）。rebuild した `.str` について GUI からの取得は不要（verify が読み戻す）。
- Jython の実行は **spss-clemb-mcp**（`execute_clemb`）、ノード型・プロパティ・CLEM の裏取りは **ibm-docs-mcp**。推測で API を書かない。
- **clemb.exe は必ず spss-clemb-mcp（`execute_clemb`）経由で起動する**。シェル／PowerShell から clemb.exe を直接起動しない（hook がブロックする）。strcodec も clemb を自分では起動せず、Modeler が必要な段階では `[strcodec] NEEDS_CLEMB`（exit 3）と execute_clemb に渡す引数を出す → そのとおり execute_clemb を呼び、表示された `Then run again:` のコマンドを再実行する。`STRCODEC_CLEMB_VIA=direct` や `selftest.py --direct` で迂回しない（人が自分のターミナルで使う開発用）。
- 技術背景・変換ルール・エラー対処: `.bob/strcodec/strcodec-reference.md`。説明書（人間向け）: `docs/strcodec-manual.md`。

## strcodec の起動方法（Python の追加インストール不要）

- CLI は必ず launcher `.bob\strcodec\strcodec.cmd <command>` で起動する。launcher が CPython 3.10 以上を自動選択する（優先順: `STRCODEC_PYTHON` 環境変数 → `.bob/strcodec/python.path` → `py -3` → PATH の `python` → フォールバックとして SPSS Modeler 18.5+ 同梱の `<Modeler>\python\python.exe`（最新版優先））。spss-clemb-mcp と同じ Python が使われるのが通常。
- ローカル処理（CLI・hooks・GUI コードの取り込み・変換・要約）はこの CPython、Modeler 内部処理（構造の抽出・値の読み戻し・再構築の Jython）は `clemb.exe` の Jython 2.7。両者を混同しない。`modeler.script` は CPython 側から import できない。
- Modeler の API は**公式ドキュメントに載っているものだけ**を使う（非公開の内部クラスは使わない）。
- IBM 同梱 Python に `pip install` しない。`C:\Program Files\IBM\...` 配下に書き込まない。strcodec は標準ライブラリだけで動く。
- どの Python が使われているかは `.bob\strcodec\strcodec.cmd status` / `python-info` で確認できる。

## 生成物の置き場所

- デコード成果物は `.str` と同じフォルダの `<名前>.strcode/`（再デコードで作り直される派生物）。
- GUI からコピーしたコードは `.str` と同じフォルダの `<名前>.gui.py`（ユーザーの入力。再デコードでも消えない）。
- 再構築した `.str` は既定で `<名前>_rebuilt.str`。元ファイルは上書きしない。

## clemb で走らせる Jython の書式

- エンコーディング宣言（`# -*- coding: utf-8 -*-`）を書かない（clemb で SyntaxError）。
- 日本語文字列は `u"..."`、`null` ではなく `None`、`except E, e:` 形式、Java オブジェクト（ModelOutput 等）を print しない。
