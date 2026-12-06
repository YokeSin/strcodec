# strcodec リファレンス（.str ⇄ Jython の技術背景）

`spss-str-decode` / `spss-str-rebuild` の共通資料。ツール本体は `.bob/strcodec/`（CPython 3.10+、標準ライブラリのみ）。
clemb.exe（SPSS Modeler 19.0 バッチ）は spss-clemb-mcp（`execute_clemb`）経由でだけ起動する（strcodec は `NEEDS_CLEMB` で引数を出すだけ。§「clemb は spss-clemb-mcp 経由だけ」）。設定は `.bob/strcodec/config.json`。
**IBM の公式ドキュメントに載っている API だけを使う**

## 0. 起動入口と 2 種類の Python

| 区分 | 実体 | 用途 |
|---|---|---|
| ローカル処理 | CPython 3.10 以上（launcher `strcodec.cmd` が選ぶ。Python の追加インストール不要） | CLI、hooks、GUI コードの取り込み（段階 2）・変換・要約・レポート・verify の比較・テスト |
| Modeler 内部処理 | Modeler の Jython 2.7（`clemb.exe` / GUI） | 構造の抽出（`jython/extract_stream.py`）、verify の値の読み戻し（`jython/readback_stream.py`）、再構築スクリプトの実行。`modeler.script` はここでしか使えない |

launcher の解決順（先に見つかり、かつ「CPython で 3.10 以上、`-I -S -B -X utf8` で起動できる」ものを採用）:
1. 環境変数 `STRCODEC_PYTHON`（python.exe のフルパス）
2. `.bob/strcodec/python.path`（1 行目 = python.exe のパス。`#` 行は無視）
3. `py -3` → 4. PATH の `python`（通常はここで決まる。spss-clemb-mcp と同じ Python）
5. フォールバック: `SPSS_MODELER_CLEMB_PATH`（spss-clemb-mcp の変数）から `<Modeler>\python\python.exe`
6. フォールバック: `<ProgramW6432 | ProgramFiles | ProgramFiles(x86)>\IBM\SPSS\{Modeler,ModelerServer}\<版>\python\python.exe` を新しい版から順に（版番号は固定しない。18.5 以上に同梱。実機検証は 19.0 の CPython 3.10.7）

確認: `.bob\strcodec\strcodec.cmd python-info`（候補と判定）、`status`（使用中の Python・clemb と各 `.str` の状態）。IBM 同梱 Python へ `pip install` したり `Program Files` 配下へ書き込んだりはしない。

## 1. 全体像

```
                      段階 1（clemb・公式 API のみ・キャッシュ）
file.str ──decode──▶ file.strcode/{structure.json, nuggets/*.nod, supernodes/*.nod, meta.json, summary.md(構造だけ)}
                      + file.gui.py（空のテンプレート。.str の隣。ユーザーの入力ファイル）

ユーザー: Modeler で「ツール > スタンドアロン・スクリプト」→ 全ノード選択・Ctrl+C → Shift+Ctrl+P → 全選択コピー
          → file.gui.py に貼って保存（スタンドアロン・スクリプトは保存せずに閉じる。ストリームは変わらない）

                      段階 2（CPython のみ・数秒）
file.gui.py ──decode──▶ ID で突き合わせ・変数名の揃え直し → file.strcode/{stream.py, summary.md(完全), generated_raw.py}
                              │ (エージェントが stream.py を読む/編集する)
                              ▼
                     rebuild ──▶ file.strcode/rebuild/file_rebuild.py ──execute_clemb──▶ file_rebuilt.str
                                                                          └─ report / verify（公式 API で値を読み戻して比較）
```

- 段階 1 `jython/extract_stream.py`: `TaskRunner.openStreamFromFile(path, False)` で開き、`Diagram.iterator()` のノードを (x, y, id) でソートして型ごとに `<type>_node<N>` の変数名を振る（Modeler のコード生成と同じ規則）。ID・型・ラベル・座標・`isInitial()`/`isTerminal()`・`isinstance(n, modeler.api.ModelBuilder / ModelApplier / SuperNode)` で kind を決め、`predecessorAt/successorAt` でリンク、`getPropertyValue("annotation" / "tooltip" / "custom_name")`、ナゲットは `getBuilderProcessorID()` / `getBuilderStreamID()` / `getLocalizedAlgorithmName()`。applier / supernode / unknown ノードは `saveNodeToFile()` で `.nod` に保存。ストリームの設定は公式の「Stream プロパティー」一覧を `getPropertyValue` で読み、`createStream(name, False, False)` で作った空ストリーム（ストリーム・マネージャーに入らない）の値と違うものだけを `modified_props` にする。パラメータは `getParameterNames/Value/Type/Storage/Label`。
- 段階 2 `guiimport.py` + `transform.apply_gui_code()`: `<名前>.gui.py` を UTF-8 / UTF-8 BOM / cp932 の順で読み、テンプレートの `#@strcodec` 行と先頭の `import` / `stream = modeler.script.stream()` を除く → `parse_generated` → `align_to_structure`（① `# x = ...findByID("<ID>")` の ID ② (型, x, y) ③ (型, ラベル) で structure.json のノードと対応付け、変数名をトークン単位で structure.json の `var` に置き換える。文字列の中は変えない）→ setter と `# x.setPropertyValue("p", ???)` のプロパティ名を各ノードの `modified_props` に入れる → normalize。
- normalize: `modeler.script.stream()`→`stream`、`null`→`None`（トークン単位）、ノード単位ブロック、ナゲット等をマーカー関数に置換、リンクをトポロジカル順に整列。GUI のコードの並び順（ブロック・リンク）や同じ型の番号の振り方が違っても、出力は同じ。
- rebuild: `ast` で文を切り出し、setter を `_sp/_skp`（例外を記録して続行）に、4,000 文字超の文を JSON 経由（`_J(u"...")`）に、全体を 40 文ごとの `build_part_NNN()` に分割。ナゲットは通常ノードとリンクの後で `insertNodeFromFile`（既定）または `builder.run()`→`createModelApplierAt()`（`--retrain`）。最後に検証・`saveStreamToFile`・結果 JSON。
- verify: 構造は両方の段階 1 の structure.json で比較。プロパティ値は `jython/readback_stream.py` が両方の `.str` を `openStreamFromFile(path, False)` で開き、元の stream.py にある setter ごとに `getPropertyValue` / `getKeyedPropertyValue` で読み戻す（元は ID、作り直した方は (型, x, y)＋ラベルでノードを探す）。GUI での取得は元のストリームについて 1 回だけでよい。

## 2. 実機で確認済みの事実（SPSS Modeler 19.0, clemb.exe）

| # | 事実 | 影響 |
|---|---|---|
| 1 | clemb の起動オーバーヘッドは約 10〜14 秒。抽出自体は 8 ノードで 1 秒前後 | 段階 1・rebuild・verify は 1 回 10〜25 秒。段階 1 はキャッシュ（sha256）で 2 回目以降は即時。段階 2 は CPython だけで 1 秒未満 |
| 2 | `# -*- coding: utf-8 -*-` があるスクリプトは clemb で `SyntaxError: encoding declaration in Unicode string` | 生成物に宣言を書かない（GUI 用に `--coding-header` あり。clemb 実行時は自動除去） |
| 3 | standalone 実行でも `modeler.script.stream()` は空の DefaultStream を返す | rebuild は `taskrunner.createStream(name, True, True)` で新規作成（GUI と両立） |
| 4 | `saveNodeToFile(applier, "x.nod")` → `insertNodeFromFile("x.nod", stream)` でナゲットを移植でき、リンク後にスコアリングが成功する | ナゲットは再学習不要・データ不要で完全再現。保存先ディレクトリは事前に作る必要がある |
| 5 | GUI のコピー（Shift+Ctrl+P）はスーパーノードの中身を出さない（`createAt("process_super", ...)` のみ） | `.nod` 移植で中身ごと再現。中のノード一覧は段階 1 が `getChildDiagram()` で structure.json に入れる（設定値は無い） |
| 6 | `setPropertyValue("custom_name", ...)` は `use_custom_name` を自動で True にする（`model_name`/`use_model_name` も同様） | 元で未設定なら normalize が `use_custom_name=False` を補い、表示名を一致させる |
| 7 | builder を `run()` すると Modeler がナゲットをストリームへ自動挿入する | `--retrain` では実行前後の差分 applier を削除してから `createModelApplierAt()` |
| 8 | Range フィールドの `values=[null, null]` は一部で `InvalidPropertyException` | 失敗は記録して続行（既知・無害）。verify でも片側が `[None, None]` の差は既知として別枠 |
| 9 | `node.getName()` は引数必須で失敗する | `getLabel()`（無ければ `getPropertyValue("name")`）/ `getTypeName()` / `custom_name` を使う |
| 10 | `print(ModelOutput)` は `Cannot create PyString with non-byte value` | 結果オブジェクトは print しない（件数のみ） |
| 11 | 巨大リテラル（例: `metadata_all` 19 フィールドで 9.7KB/行）は増えると単文でも 64KB 制限に当たり得る | 4,000 文字超は `json.loads` 経由 |
| 12 | Modeler 19.0 同梱の CPython 3.10.7（`<Modeler>\python\python.exe`）は `-I -S -B -X utf8` で起動でき、strcodec に必要な標準ライブラリを持つ | PATH に Python が無いときの launcher のフォールバック候補 |
| 13 | CPython 3.10 の `ast.get_source_segment()` は呼ぶたびに全文を 1 文字ずつ走査する | `transform.SourceSegmentCache` で行分割と UTF-8 化をビルドごとに 1 回に |
| 14 | 「ツール > スタンドアロン・スクリプト」で Shift+Ctrl+P したコードは、`createAt`（型・ラベル・座標）、`# findByID` の ID（元のノードの ID）、setter（`???` コメント含む）、`link` が以前の内部 API の出力と一致。違うのは並び順だけ。スタンドアロン・スクリプトを保存せずに閉じればストリームは変わらない | 段階 2 は並び順・番号に依存しない（ID で突き合わせる） |
| 15 | `isinstance(node, modeler.api.ModelBuilder)` は clemb で判定できる（c50 → builder） | kind の判定に Java のクラス名を使わない |
| 16 | 空のストリーム（`createStream`）と比べると、サンプルの設定は全て既定値（`decimal_symbol` は `"PERIOD"` と大文字で返る） | `modified_props` は「既定値と違うもの」だけ。`script_language` / `annotation` は空でなければ常に stream.py に出す（従来どおり） |
| 17 | verify の読み戻し（`getPropertyValue` / `getKeyedPropertyValue`）はサンプルの 156 値をエラーなしで読めた（clemb 1 回、約 24 秒） | rebuild した `.str` について GUI で取り直す必要はない |

## 3. stream.py の構造

```python
# ---- variablefile_node1 | variablefile | "BASKETS1n" | @(78, 67) | source
# original id: id1CLJJIEFHV2
variablefile_node1 = stream.createAt("variablefile", u"\"variable\" file", 78, 67)
variablefile_node1.setPropertyValue("full_filename", u"$CLEO_DEMOS/japanese_ja/BASKETS1n")
variablefile_node1.setKeyedPropertyValue("values", u"年収", [None, None])
variablefile_node1.setPropertyValue("use_custom_name", False)  # flag was not set in the original: keep the automatic label

# ---- applyc50_node1 | applyc50 | "beer_beans_pizza" | @(738, 262) | applier
applyc50_node1 = NUGGET("applyc50", u"beer_beans_pizza", 738, 262, nod=u"nuggets/applyc50_node1.nod", builder="c50_node1", input="type_node2")
# internal ids (not restored; Modeler regenerates them): updating_node_id=..., refresh_link_state=..., builder_stream_id=..., builder_node_id=...
applyc50_node1.setPropertyValue("calculate_variable_importance", True)

# ---- links ----
stream.link(variablefile_node1, type_node1)
```

kind: `source` / `process` / `terminal` / `builder`（モデル作成） / `applier`（ナゲット） / `supernode` / `opaque`（未知ノード型: 拡張未導入など） / `connector`（スーパーノード内部の入出力コネクター）。

## 4. CLI

起動は `.bob\strcodec\strcodec.cmd <コマンド>`（Python があれば `python .bob/strcodec/strcodec.py <コマンド>` も可）。

| コマンド | 内容 |
|---|---|
| `--which` | launcher が選ぶ Python を表示（`strcodec.cmd` のみ） |
| `python-info` | 候補の一覧と判定（どれが選ばれ、なぜ他が不採用か） |
| `hook <prompt\|session-start\|guard-read\|guard-clemb>` | Bob hooks の入口（stdin に JSON） |
| `decode <str> [--force] [--quiet] [--json] [--max-lines N] [--no-template]` | 段階 1（キャッシュ）→ `<名前>.gui.py` が無ければ空のテンプレートを作る → コードが貼ってあれば段階 2。summary を標準出力 |
| `guide <str>` | GUI からのコードの取り方（hook と同じ文面、リンク付き）。テンプレートも作る |
| `rebuild <str\|dir.strcode> [--out X.str] [--retrain] [--map OLD=NEW]... [--no-validate] [--run] [--coding-header] [--allow-stale] [--allow-issues]` | rebuild スクリプト生成（`--run` で実行用の `NEEDS_CLEMB` を出し、execute_clemb 後の再実行で report。direct モードでは clemb を直接実行 + report）。**段階 2 が済んでいないと止まる**（`.gui.py` への案内付き）。元 `.str` が変わった／ツール版が違う／`.nod` が無いと拒否（`--allow-stale`）。`--run` の exit 0 は STATUS OK / OK WITH WARNINGS のみ |
| `report <str\|dir.strcode> [--allow-issues]` | 直近の rebuild 実行結果から report を生成 |
| `verify <a.str> <b.str> [--force] [--strict] [--no-readback]` | exit 0 = `STRUCTURE_MATCH`（型・ラベル・座標・リンク）。ストリーム設定・パラメータの差、各ノードのプロパティ値（両方の .str から読み戻し）の差は一覧表示のみ（`--strict` で exit 1）。A の設定値が未取り込みならプロパティ値は比べない |
| `prewarm [--background] [--max N] [--root DIR]` | 貼ってあって未取り込みのコードの段階 2（clemb 不要）。direct モードでは未デコードの `.str` の段階 1 も。テンプレートは作らない（SessionStart hook が裏で起動） |
| `status [--root DIR]` | 使用中の Python・clemb と、各 `.str` の状態（full / pending / needs-import / gui-stale / gui-error / not-decoded / stale）と `.gui.py` のパス |

rebuild 実行後の出力末尾: `===STRCODEC_REBUILD=== {"saved": true, "nodes": 12, "links": 11, "fails": 3, "warnings": 0, "validation_failed": 0, ...}`

## 5. hooks（`.bob/settings.json`）

Bob の hook（公式ドキュメント: https://bob.ibm.com/docs/ide/configuration/lifecycle-hooks ）: stdin に `hook_event_name` / `session_id` / `cwd` と、イベントごとに `prompt`（UserPromptSubmit）・`tool_name` / `tool_input`（PreToolUse）。exit 2 で止められるのは UserPromptSubmit と PreToolUse（止めた理由は stderr、空なら stdout）。`timeout` は 0 より大きい秒数（既定 10 秒）。Windows では `cmd /c` で実行され、カレントは作業フォルダ。

| イベント | コマンド → スクリプト | 動作 |
|---|---|---|
| SessionStart（timeout 60） | `.bob\strcodec\strcodec.cmd hook session-start` → `hooks/hook_session_start.py` | `.str` の一覧と状態をコンテキストに出す。裏の `prewarm` は貼り付け済み GUI コードの取り込みだけ（`clemb_via=mcp` では段階 1 を裏で走らせない。`direct` なら未デコード分の段階 1 も） |
| UserPromptSubmit（timeout 300） | `.bob\strcodec\strcodec.cmd hook prompt` → `hooks/hook_prompt.py` | (a) プロンプト内の `.str` を検出 → 段階 1 ＋テンプレート → `<spss-stream-context stage="structure\|full">` で summary を注入（構造だけなら `<strcodec-instructions>` で「案内をそのまま見せる」と指示）。(b) `.str` の名前が無くても、貼り付け待ちの `.gui.py`（`state/pending.json`）にコードが入っていれば段階 2 → 完全な summary を注入。(c) **プロンプトに GUI のコードそのものが入っていたら**、findByID の ID で対象の `.str` を探して `.gui.py` に保存・取り込みし、**exit 2 でプロンプトを止める**（stderr:「依頼文だけをもう一度送ってください」）。対象が見つからなければ `state/unmatched_gui_code_*.py` に保存して止める。それ以外のエラーではプロンプトを止めない |
| PreToolUse `^read_file$`（timeout 10） | `.bob\strcodec\strcodec.cmd hook guard-read` → `hooks/hook_guard_read.py` | `.str`/`.nod` の read_file を exit 2 でブロックし、decode への誘導を stderr に出す（`config.guard_read=false` で無効）。`tool_name`/`tool_input` と旧形式 `tool`/`input` の両方を受け付ける |
| PreToolUse `^execute_command$`（timeout 10） | `.bob\strcodec\strcodec.cmd hook guard-clemb` → `hooks/hook_guard_clemb.py` | clemb.exe を直接起動するコマンド（パス付き・`.exe` 省略・`Start-Process`/`cmd /c` 経由、`STRCODEC_CLEMB_VIA=direct`、`selftest.py --direct` を含む）を exit 2 でブロックし、spss-clemb-mcp を使うよう stderr で案内（`clemb_via=mcp` かつ `guard_clemb=true` のとき） |

### clemb は spss-clemb-mcp 経由だけ（`clemb_via`、既定 `"mcp"`）

strcodec は clemb.exe を自分では起動しない。Modeler が要る 3 段階（`decode` の段階 1、`rebuild --run`、`verify` の読み戻し）は、Jython をファイルに書いて次を出し、exit 3 で終わる。

```
[strcodec] NEEDS_CLEMB: <何をするか>
... call execute_clemb with exactly these arguments:
{"script_file": ".../_strcodec_extract.py", "working_directory": "...", "log_file": "..."}
Success shows `===STRCODEC_RESULT=== ...` at the end of the output.
Then run again: .bob\strcodec\strcodec.cmd decode "<file.str>"
```

→ その引数で `execute_clemb` を呼び、出力末尾の `===STRCODEC_...===` を確認してから `Then run again:` のコマンドを再実行する（strcodec が Jython の書いたファイルを取り込む）。ジョブは `<名前>.strcode/_clemb_job.json`（段階 1）／`verify/_clemb_job.json`（読み戻し）に記録され、読み戻し結果は比べる 2 つの `.str` の sha256 が同じときだけ再利用する。前回のジョブの出力が無いまま再実行すると、新しいジョブに `previous output was not found` の注記が付く。`clemb_via="direct"`（または `STRCODEC_CLEMB_VIA=direct`）は従来どおりサブプロセスで起動する開発・CI 用で、エージェントが使うことは guard-clemb が止める。

## 6. エラー対処

| 症状 | 原因 | 対処 |
|---|---|---|
| summary が `stage: STRUCTURE ONLY` | `<名前>.gui.py` にコードがまだ無い | summary 末尾の案内（`strcodec.cmd guide`）どおりに GUI からコピーして貼る |
| `取り込めませんでした: 8 ノード中 6 ノードしか一致しません` | キャンバスで一部のノードしか選んでいない | 全ノードを選んで（Ctrl+A）取り直す |
| `取り込めませんでした: ... 1 つも一致しません` / `... に無いノードがコードに含まれています` | 別のストリームのコード | 対象の `.str` を Modeler で開いて取り直す |
| `取り込めませんでした: Modeler で開いているストリームが保存済みの ... と違います` / `リンクが一致しません` | Modeler 上でノードを動かした・つないだが `.str` を保存していない | `.str` を保存してから取り直す |
| `... は前の版の ... から取ったコードです` (gui-stale) | 取り込んだ後に `.str` が変わった | GUI から取り直して貼り直す（何か変われば新しい取得として扱う） |
| プロンプトが止まり「依頼文だけをもう一度送って」と出る | コードをチャットに貼った（hook がファイルに保存した） | 依頼文だけ送り直す |
| rebuild が `the node settings have not been imported yet` | 段階 2 が済んでいない | 上と同じく `.gui.py` に貼って decode |
| `[strcodec] No usable CPython 3.10+ was found. Tried: ...` | PATH の Python が無いか 3.10 未満で、Modeler 同梱 Python も既定の場所に無い | `python-info` で候補を確認し、`STRCODEC_PYTHON` か `.bob/strcodec/python.path` で指定 |
| hook が動かない（Bob 上で何も起きない） | `settings.json` のコマンドが `strcodec.cmd` 経由になっていない、`timeout` が 0 以下、または Python 未検出 | `strcodec.cmd status` を手で実行。`logs/hooks.log` を見る。`timeout` を 0 より大きくする |
| `SyntaxError: encoding declaration in Unicode string` | `# -*- coding` が残っている | 宣言を消す（strcodec の実行経路では自動除去） |
| `AEQMJ0161E 名前 'null' は定義されていません` | GUI のコードをそのまま実行した | `stream.py`（`None` 化済み）→ rebuild を使う。prelude は `null = None` も定義 |
| `Module or method too large` | 生成コードを 1 関数/モジュールで実行 | rebuild の分割（`chunk_statements` を下げる） |
| `NullPointerException`（applier 接続後） | `createAt("applyxxx")` した空ナゲット | `NUGGET(...)` マーカーを使う（.nod 移植 or `--retrain`） |
| `InvalidPropertyException 値 '[null, null]' は ... 'values'` | Range フィールドの値域未設定 | 既知・無害（report の benign 欄）。無視してよい |
| `insertNodeFromFile failed` / `.nod could not be saved` | `.nod` が無い・壊れている・ディレクトリ未作成 | `decode --force` で再生成。無ければ `--retrain` |
| report の `path not found: ...` | データ/出力パスがこの環境に無い | `--map OLD=NEW` で置換、または `$CLEO_DEMOS` 等の変数はそのまま（Modeler が解決） |
| verify の `properties: not compared (readback failed ...)` | clemb で `.str` を開けない等 | `<名前>.strcode/verify/readback.log` を見る。`--no-readback` で構造だけ比較 |
| `stream.py is not parseable` | 編集で Python 3 で解析できない構文 | 1 文 1 行・括弧の対応・`u""` を確認 |

## 7. 制約・注意

- 使う API は IBM SPSS Modeler 19.0 の公式ドキュメント（スクリプトとオートメーション）に載っているものだけ。例外: プロパティー名 `script_language` は公式の「Stream プロパティー」表に無い（公式の `getPropertyValue` / `setPropertyValue` で読み書きし、clemb 19.0 で動作確認済み）。`Node.getLabel()` は公式のサンプルスクリプトで使われているメソッド（失敗時は `name` プロパティー）。
- ノードの設定値はユーザーが GUI から 1 回コピーして渡す（自動では取れない）。**元のストリームについて 1 回だけ**。rebuild した `.str` は verify が公式 API で読み戻す。
- `<名前>.gui.py` はユーザーの入力。再デコードでも消さない。中身が別のコードに置き換わったときは `<名前>.strcode/gui_backups/` に退避する（プロンプトに貼られた場合）。
- `.strcode/` は再デコードで作り直される派生物。stream.py を編集していた場合は `stream.py.bak-<日時>` に退避される。
- スーパーノード内部の設定値は読めない（GUI のコピーに出ない）。内部の編集は非対応（丸ごと移植のみ）。`unknown*` ノードは `.nod` 移植でのみ再現可能。
- 元 `.str` は上書きしない。出力既定 `<名前>_rebuilt.str`（これにはテンプレートを作らない）。
- `.bob/strcodec/state/` は貼り付け待ちの一覧（`pending.json`）と、どの `.str` にも合わなかったコードの置き場。
