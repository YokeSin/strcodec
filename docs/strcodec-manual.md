# strcodec 説明書

SPSS Modeler の `.str`（バイナリ）を、コーディングエージェントが読める Jython と要約に変換し、その Jython から `.str` を作り直すツールです。IBM Bob IDE 用の skills / hooks を同梱しています。

- 導入手順と CLI の全オプションは `README.md`。この説明書は「何がどう動くか」と「困ったとき」に絞っています。

| 知りたいこと | 読む節 |
|---|---|
| 何ができるか | 1, 4 |
| 仕組み・ファイル構成 | 2, 5, 6 |
| Python / clemb が見つからない | 3, 8 |
| 設定を変えたい | 7 |
| 動かない | 8 |

---

## 1. 何をするものか

`.str` は圧縮 XML のバイナリで、エージェントは `read_file` しても読めません。strcodec は 2 つの機能でこれを解決します。

- **decode**: `.str` → `<名前>.strcode/`。要約 `summary.md`、編集用 Jython `stream.py`、構造 `structure.json`、モデルナゲット `.nod` ができる。同じ `.str` の 2 回目以降はキャッシュで即時。
- **rebuild**: `stream.py` → 自己完結の Jython → `<名前>_rebuilt.str`。`stream.py` を編集してから rebuild すれば、ストリームの修正・作り直しになる。元ファイルは上書きしない。`report`（実行結果）と `verify`（元との比較）で確認する。

decode は 2 段階です。

1. **構造**（自動。エージェントが spss-clemb-mcp で clemb を 1 回実行）: `clemb.exe` の中で、IBM の公式ドキュメントに載っている API だけを使い、ノード（ID・型・ラベル・座標・種別）、リンク、ナゲット（`.nod`）、ストリームの設定・パラメータを読みます。
2. **設定値**（ストリームごとに 1 回、ユーザーの手作業）: Modeler の GUI 機能「ツール > スタンドアロン・スクリプト」で Shift+Ctrl+P するとノードを作るコードが得られます。これを `.str` の隣の `<名前>.gui.py` に貼ると、strcodec がノード ID で構造と突き合わせて `stream.py` にします（数秒）。このコードはそのままでは動かないので、後処理して実行できるスクリプトにしています。

## 2. 全体像とファイル構成

```
.str ─(段階 1: clemb・公式 API)─▶ structure.json + nuggets/*.nod ─(要約)─▶ summary.md（構造だけ）
                                 + <名前>.gui.py（空のテンプレート。.str の隣）

<名前>.gui.py（ユーザーが GUI から貼る）
     ─(段階 2: ID で突き合わせ・正規化)─▶ stream.py   … エージェントが読む／編集する正本
     ─(要約)──────────────────────────▶ summary.md  … hook がコンテキストへ注入

stream.py ─(rebuild)─▶ rebuild/<名前>_rebuild.py ─(clemb / MCP / GUI で実行)─▶ <名前>_rebuilt.str
          ─(report / verify)─▶ 結果の確認（verify は公式 API で両方の .str から値を読み戻す）
```

```
ワークスペース/
├── AGENTS.md                 エージェント向け常設ルール
├── README.md                 導入と使い方
├── install-strcodec.ps1      インストール／更新
├── docs/strcodec-manual.md   本書
├── samples/                  動作確認用サンプル
└── .bob/
    ├── settings.json         hooks の定義
    ├── mcp.json              MCP 設定（環境ごと）
    ├── skills/               spss-str-decode, spss-str-rebuild
    └── strcodec/             ツール本体（CPython、標準ライブラリのみ）
        ├── strcodec.cmd      launcher（CLI と hooks の共通入口）
        ├── strcodec.py       CLI
        ├── decode.py / guiimport.py / rebuild.py / verify.py / summarize.py / transform.py / clemb_runner.py / common.py
        ├── jython/           clemb 内で動くテンプレート（extract_stream.py, readback_stream.py, rebuild_prelude.py）
        ├── state/            貼り付け待ちの一覧（pending.json）など（自動で作られる）
        ├── hooks/            hook_session_start / hook_prompt / hook_guard_read / hook_guard_clemb
        ├── strcodec-reference.md   エージェント向け技術リファレンス
        ├── config.json       設定（§7）
        └── tests/            ユニットテスト・統合テスト
```

| 登場人物 | 役割 |
|---|---|
| hooks（4 本） | 要約の注入（未デコードなら spss-clemb-mcp で構造を読む手順を渡す）、貼り付けた GUI コードの取り込み、`.str` 直読みのブロック、clemb.exe 直接起動のブロック |
| skills（2 本） | エージェントに decode / rebuild の手順を踏ませる手順書 |
| `strcodec.cmd` | CPython 3.10+ を選んで strcodec を起動する launcher |
| `clemb.exe` | Modeler のバッチ実行体。抽出と再構築の Jython を実行する |
| spss-clemb-mcp | エージェントが再構築スクリプトを実行する窓口 |
| ibm-docs-mcp | ノード型・プロパティ・CLEM の裏取り |

## 3. Python と clemb

2 種類の Python が関わるので混同しないでください。

| 区分 | 実体 | 用途 |
|---|---|---|
| ローカル処理 | CPython 3.10 以上 | CLI、hooks、GUI コードの取り込み、変換、要約、report、verify の比較、テスト |
| Modeler 内部処理 | `clemb.exe` の Jython 2.7 | 構造の抽出、verify の値の読み戻し、再構築スクリプトの実行（`modeler.script` はここでしか使えない） |

**Python の解決順**（launcher が最初に使えたものを採用。判定は候補を実際に起動して CPython かつ 3.10 以上か確認）:
`STRCODEC_PYTHON` → `.bob/strcodec/python.path`（1 行目、`#` 行は無視）→ `py -3` → PATH の `python` → Modeler 同梱の `<Modeler>\python\python.exe`（新しい版から）。通常は spss-clemb-mcp と同じ Python になります。選ばれた Python は `strcodec.cmd python-info` / `status` / `--which` で確認できます。

- 起動フラグは `-I -S -B -X utf8`（隔離・site 無効・`.pyc` 非書き込み・UTF-8）。PATH 側に venv があっても動作は変わらない。
- 管理者権限・PATH やレジストリの変更は不要。同梱 Python に `pip install` しない。`Program Files` 配下に書かない。
- 同梱 Python の利用は IBM のサポート外。実機検証済みは 19.0（CPython 3.10.7）のみで、18.5〜18.x は対応想定。
- 解決順は `strcodec.cmd` と `pyfind.py` の 2 か所にある。変更時は両方を直す。

**clemb.exe の探索順**（既定の MCP モードでは spss-clemb-mcp 側の設定で起動するので、ここは `status` の表示と direct モードでだけ使う）: `config.json` の `clemb_path` → 環境変数 `SPSS_MODELER_CLEMB_PATH` → `~/.spss-modeler-clemb/config.json` → `~/.mcp-servers/spss-clemb-mcp/config.json` → 既定 `C:\Program Files\IBM\SPSS\Modeler\19.0\bin\clemb.exe`。

## 4. 使い方

### Bob IDE 上

| やりたいこと | 入力例 |
|---|---|
| 説明させる | 「`@campaign_response.str` を説明して」 |
| 修正して作り直す | 「`x.str` の優良顧客の式を … に変えて `.str` を作り直して」 |
| パスが違う（別環境から来た） | 「`--map "C:/old/dir=C:/new/dir"` で作り直して」 |
| モデルを学習し直す | 「`--retrain` で作り直して」（データが必要） |

プロンプトで `.str` に触れると hook が要約をコンテキストに入れます。まだ構造を読んでいない `.str` なら、hook は spss-clemb-mcp で構造を読む手順（`NEEDS_CLEMB`、§7）をエージェントに渡し、エージェントが `execute_clemb` を実行してから `decode` で要約を読みます（初回だけ 10〜25 秒、以後はキャッシュで即時）。skill は description で自動起動します。

### 設定値の取り込み（ストリームごとに 1 回）

最初は構造だけが分かります。設定値が必要になると、エージェントが次の案内をそのまま表示します（hook が出す決まった文面。`strcodec.cmd guide <file.str>` でも出ます）。

```
このストリームの設定値を読むには、SPSS Modeler からコードを 1 回取得してください。
1. Modeler で campaign_response.str を開き、「ツール > スタンドアロン・スクリプト」を開く（言語: Python）
2. キャンバスで全ノードを選択（Ctrl+A）→ Ctrl+C
3. スタンドアロン・スクリプトの入力欄で Shift+Ctrl+P → 全選択してコピー（画面は保存せずに閉じる）
4. 次のファイルを開いて貼り付け、保存してください → [campaign_response.gui.py](samples/campaign_response.gui.py)
5. 保存したら「貼りました」と送ってください（コードをチャットに貼る必要はありません）
```

| 場面 | 何が起きるか |
|---|---|
| `.str` に初めて触れた | `<名前>.gui.py`（説明コメントだけの空テンプレート）を `.str` の隣に作り、構造だけの要約＋上の案内を注入 |
| `.gui.py` に貼って保存し「貼りました」と送った | プロンプトに `.str` の名前が無くても、hook が貼り付け待ちのファイルの変化を見つけて取り込み（数秒）、完全な要約を注入 |
| コードをチャットに直接貼った | hook が findByID の ID で対象の `.str` を探して `.gui.py` に保存・取り込みし、**プロンプトを止める**（exit 2）。「依頼文だけをもう一度送ってください」と表示される。巨大なコードは会話に入らない |
| 一部のノードしか選んでいない／別のストリーム／`.str` を保存していない | 取り込まずに理由を表示（「8 ノード中 6 ノードしか一致しません」など）。取り直す |
| 取り込んだ後に `.str` を変えた | 「前の版から取ったコード」として取り直しを案内 |

- `.gui.py` は UTF-8（BOM あり・なし）と cp932 のどれでも読めます。テンプレートの `#@strcodec` 行は残しても消しても構いません。
- GUI のコードは並び順や変数名の番号（`derive_node1` / `derive_node2`）が実行ごとに違うことがありますが、ノード ID で突き合わせるので結果は同じです。
- 作り直した `.str`（`_rebuilt.str`）について GUI で取り直す必要はありません。`verify` が公式 API で値を読み戻して比べます。
- Modeler 側の操作で元のストリームは変わりません（スタンドアロン・スクリプトは保存せずに閉じる）。

### 手元で（エージェントなし）

既定ではエージェントが spss-clemb-mcp で clemb を実行するので、人がターミナルで `decode` / `rebuild --run` / `verify` を打つと `NEEDS_CLEMB`（exit 3）で止まります。手作業で使うときは、そのターミナルだけ direct モード（strcodec が clemb.exe を直接起動する）にします（`config.json` を変えるとエージェントも直接起動するようになり、guard-clemb も外れるため、環境変数で切り替えます。§7）。

```
.\.bob\strcodec\strcodec.cmd status                                   # Python / clemb、.str の一覧と状態（clemb 不要）
$env:STRCODEC_CLEMB_VIA = "direct"                                    # この PowerShell ウィンドウの中だけ有効
.\.bob\strcodec\strcodec.cmd decode samples\campaign_response.str     # 初回 10〜25 秒（構造だけ）。samples\campaign_response.gui.py ができる
#   → GUI からコピーしたコードを samples\campaign_response.gui.py に貼って保存し、もう一度 decode（数秒）
.\.bob\strcodec\strcodec.cmd rebuild samples\campaign_response.str --run
.\.bob\strcodec\strcodec.cmd verify samples\campaign_response.str samples\campaign_response_rebuilt.str
python -m unittest discover -s .bob\strcodec\tests                    # ユニットテスト（clemb 不要）
```

### 再現スクリプトの実行方法

| 方法 | 使い方 |
|---|---|
| エージェント（推奨） | spss-clemb-mcp の `execute_clemb(script_file, working_directory, log_file)`。引数は `rebuild` の出力にそのまま表示される |
| 手作業（direct モード） | `STRCODEC_CLEMB_VIA=direct` にしたターミナルで `strcodec.cmd rebuild <str> --run`（実行後に report まで出る） |
| Modeler GUI | ツール > スタンドアロン・スクリプトで開く。`--coding-header` 付きで生成すると日本語が安全 |

### 再構築の挙動

- **ナゲット（学習済みモデル）**: 既定では decode で保存した `.nod` を移植するので、再学習しません。`.nod` が無ければ失敗として記録します（黙って再学習はしません）。`--retrain` を付けるとモデルを作り直します（データが必要）。
- **検証**: 保存前に、各データソースとナゲットへ一時的な `table` ノードをつないで実行し、終わったら取り除きます。**データソースを実際に読みます**（`--no-validate` で省略可）。
- **失敗の扱い**: 個々の設定やリンクが失敗しても、記録して残りを続けます。結果は `report` に出ます。
- **`--map OLD=NEW`**: データのパスの先頭部分を置き換えます。`\` と `/` は区別せず、Windows では大文字小文字も無視します。

### 結果の読み方

`report` の STATUS（終了コードに直結）:

| STATUS | 意味 | exit |
|---|---|---|
| `OK` | 保存済み、失敗・警告なし、ノード/リンク数が期待どおり | 0 |
| `OK WITH WARNINGS` | 警告のみ（`path not found` 等） | 0 |
| `SAVED WITH ISSUES` | 保存はされたが setter/リンク/検証の失敗、または件数の不一致 | 1 |
| `FAILED` / `NO RESULT` | 保存されていない／最後まで到達していない | 1 |

意図してノードを増減したときは `--allow-issues` で保存済みなら exit 0 になります。Range フィールドの `values=[None, None]` 拒否は既知・無害として別枠表示され、判定から除外されます。

`verify` は `STRUCTURE_MATCH`（exit 0）か `STRUCTURE_DIFFERENT`（exit 1）。構造は「ノードの型・ラベル・座標」と「リンク」で比べます。**設定値の同一性は終了コードに入りません**。続く行を読んでください。

- `stream settings: N differ, parameters: M differ` … ストリームの設定とパラメータの差（両方の段階 1 から）
- `properties (read back from both .str, N node(s)): ...` … 元の `stream.py` にある setter ごとに、**両方の `.str` から公式 API（`getPropertyValue` / `getKeyedPropertyValue`）で読み戻した値**の差。clemb を 1 回起動します（20〜30 秒。`--no-readback` で省略）。元の設定値が未取り込みなら比べません

`stream.py` を編集したなら、その編集が差として出るのが正しい動きです。編集の影響でデータから再導出される値（`type` ノードの `values` / `metadata` / `field_metadata` など）も差として出ます。片側が `[None, None]`（値域が未設定の Range）の差は既知として別枠です。`--strict` で値差も失敗扱いになります。

### 運用の指針

- `.strcode/` は派生物（再デコードで作り直される）。コミットするなら差分レビューに向く `stream.py` と `summary.md`。
- `<名前>.gui.py` はユーザーの入力（再デコードでも消えない）。`.str` を変えたら取り直す。
- 同梱の `.gitignore` は `*.strcode/`、`*_rebuilt.str`、ログ、`state/`、`python.path`、`*.str` / `*.nod` / `*.gui.py`（業務データを含み得るため）を除外する。共有するものは `!path/to/x.str` で明示する。
- `.bob/mcp.json` には個人環境の絶対パスが入るので、公開時は書き換える。
- 別プロジェクトへの導入は `install-strcodec.ps1`（再実行で更新）。手動なら `.bob/strcodec/`、`.bob/skills/` の 2 本、`.bob/settings.json` の hooks、`AGENTS.md` をコピーし、MCP を `.bob/mcp.json` に登録して `status` で確認する。

## 5. 成果物

`<名前>.strcode/`（`.str` と同じフォルダ）:

| ファイル | 内容 | 再デコードで |
|---|---|---|
| `summary.md` | hook が注入する要約（ノード表、データフロー、入出力パス、モデル、CLEM 式）。設定値が未取り込みなら構造だけ＋案内 | 上書き |
| `stream.py` | 正規化した編集用 Jython（段階 2 の後だけ） | 削除して再作成。編集済みなら `stream.py.bak-<日時>` に退避 |
| `structure.json` | 機械可読の構造（ノード、リンク、ストリーム設定。段階 2 の後は各ノードの設定済みプロパティ名も） | 上書き |
| `generated_raw.py` | 取り込んだ GUI のコード（テンプレートのコメントを除いたもの。`null` を含む参考物。実行しない） | 削除して再作成 |
| `nuggets/` `supernodes/` `opaque/` | ナゲット等の実体 `.nod` | 削除して再作成 |
| `meta.json` | キャッシュ鍵（`sha256`, `tool_version`, 取り込んだコードの `gui_sha256`）、段階（`stage`）と統計 | 上書き |
| `gui_import.json` | どの `.str` のときにどのコードを取り込んだか（取り直しの判定用） | 残る |
| `gui_backups/` | チャットに貼られたコードで `.gui.py` を置き換えたときの、前の中身 | 残る |
| `verify/` | verify の読み戻しの指定・結果・ログ | 上書き |
| `rebuild/` | 再現スクリプト、実行ログ、結果 JSON、レポート | 残る |

`.str` の隣の `<名前>.gui.py` はユーザーの入力で、strcodec が消すことはありません（無ければ空のテンプレートを作るだけ）。

キャッシュは `.str` の sha256・ツール版・`.nod` の存在（段階 1）と、取り込んだコードの sha256（段階 2）で判定し、変わると自動でやり直します。`rebuild` も同じ条件を検査し、古ければ生成を拒否します（`--allow-stale` で続行）。段階 2 が済んでいなければ `rebuild` は止まります。

**`stream.py` の規約**（Python 3 の `ast` で解析でき、Jython 2.7 でも動く共通部分）:

- 1 文 1 行。文字列は `u"..."`、`null` ではなく `None`、エンコーディング宣言は書かない。
- ノードは `var = stream.createAt("type", u"label", x, y)`、設定は `var.setPropertyValue("prop", value)` / `var.setKeyedPropertyValue("prop", u"key", value)`、リンクは末尾の `stream.link(a, b)`。
- 特殊ノードはマーカー `NUGGET(type, label, x, y, nod=, builder=, input=)` / `SUPERNODE(...)` / `OPAQUE(...)`。`createAt` に書き換えない（空のナゲットになり接続時に `NullPointerException`）。
- ブロック見出し `# ---- var | type | "label" | @(x, y) | kind` が目次（`grep -n "# ---- "`）。

## 6. hooks と skills

Bob の hook は `command` 型で、Windows では `cmd /c` 経由、cwd はワークスペースです。`.bob/settings.json` に置くだけで有効になり、4 本とも `strcodec.cmd hook <名前>` で起動します（PATH に `python` は不要）。Bob の公式ドキュメント（ https://bob.ibm.com/docs/ide/configuration/lifecycle-hooks ）では、stdin の JSON は `hook_event_name` / `session_id` / `cwd` ＋ `prompt`（UserPromptSubmit）または `tool_name` / `tool_input`（PreToolUse）、exit 2 で止められるのは UserPromptSubmit と PreToolUse（理由は stderr、空なら stdout）、`timeout` は 0 より大きい秒数（既定 10 秒）です。

| hook | 契機 | timeout | 動作 |
|---|---|---|---|
| `session-start` | セッション開始 | 60 | ワークスペース内の `.str` を状態（完了 / 貼り付け待ち / 未デコード など）付きで出す。貼り付け済みで未取り込みの GUI コードがあれば detached プロセスで裏で取り込む（prewarm。clemb は使わず、テンプレートも作らない。direct モードでは未デコード分の段階 1 も） |
| `prompt` | プロンプト送信 | 300 | ① `.str` のパス／ファイル名を検出（最大 3 件）→ 段階 1 ＋テンプレート → `summary.md`（最大 300 行。案内は必ず残す）を `<spss-stream-context stage=...>` で出力。② `.str` の名前が無くても、貼り付け待ちの `.gui.py` が変わってコードが入っていれば取り込んで完全な要約を出力。③ **プロンプトに GUI のコードが入っていたら**、`.gui.py` に保存・取り込みして **exit 2 でプロンプトを止める**。それ以外の失敗ではプロンプトを止めない |
| `guard-read` | `read_file` 実行前 | 10 | 対象が `.str` / `.nod` なら exit 2 でブロックし、代替手順を stderr で案内（`.gui.py` は読める） |
| `guard-clemb` | `execute_command` 実行前 | 10 | clemb.exe を直接起動するコマンド（`STRCODEC_CLEMB_VIA=direct`・`selftest.py --direct` を含む）を exit 2 でブロックし、spss-clemb-mcp を使うよう案内（`clemb_via` が `mcp` のときだけ） |

| skill | 起動の目安 | 内容 |
|---|---|---|
| `spss-str-decode` | `.str` の説明・中身・データフローを聞かれたとき | summary を読み、必要なブロックだけ `stream.py` を読み、未知の型は ibm-docs-mcp で裏取りして解説。修正はしない |
| `spss-str-rebuild` | 再現・作り直し・ノードの追加/変更/削除 | `stream.py` を編集 → `rebuild` → `execute_clemb` → `report` / `verify` → `.str` のパスと結果を報告。元 `.str` を上書きしない、`saved: true` を確認するまで完了としない |

`AGENTS.md` には常設ルール（`.str` / `.nod` は直読みしない、clemb 向け Jython の書式、成果物の置き場所）があります。エラー対処表と実機で確認した事実は `.bob/strcodec/strcodec-reference.md` です。

Bob 本体の中で次の点はまだ実機で確認していません: プロンプトを止めたとき（③）にそのプロンプトが会話に残らないか、止めた理由の表示のされ方、チャットに出したリンク（`[x.gui.py](samples/x.gui.py)`）がクリックで開けるか。リンクが開けない場合は `config.json` の `guide_link` を `"absolute"` にすると絶対パスのリンクになります。

## 7. 設定

`.bob/strcodec/config.json`:

| キー | 既定 | 意味 |
|---|---|---|
| `tool_version` | `"0.4.1"` | キャッシュ鍵の一部。変換ロジックを変えたら上げる（全件再デコード） |
| `gui_suffix` | `".gui.py"` | GUI のコードの貼り付け先 `<名前><gui_suffix>` |
| `guide_link` | `"relative"` | 案内に出すリンクのパス（`relative` = ワークスペースからの相対、`absolute` = 絶対パス） |
| `chunk_statements` / `chunk_max_chars` | 40 / 20000 | 再構築スクリプトの分割サイズ（巨大ストリームで `Module or method too large` が出たら下げる） |
| `big_literal_chars` | 4000 | これを超える長い設定値は別形式で埋め込む |
| `summary_max_lines` | 300 | hook が注入する summary の上限行数 |
| `prewarm` / `prewarm_max_files` | true / 10 | セッション開始時の裏処理（貼り付け済み GUI コードの取り込み。direct モードでは未デコード分の段階 1 も）の有無と上限 |
| `guard_read` | true | `read_file` ガードの有効/無効 |
| `max_prompt_files` | 3 | 1 プロンプトで注入する `.str` の最大数 |
| `clemb_timeout_sec` | 600 | clemb 1 回のタイムアウト |
| `clemb_path` | null | clemb.exe の明示指定（探索順で最優先。direct モードと `status` 用） |
| `clemb_via` | `"mcp"` | `mcp` = strcodec は clemb を自分では起動せず、`NEEDS_CLEMB`（exit 3）で execute_clemb の引数を出す。`direct` = strcodec がサブプロセスで起動（エージェントなしの手作業・開発用。普段は環境変数 `STRCODEC_CLEMB_VIA` でターミナルごとに切り替える） |
| `guard_clemb` | true | `mcp` のとき、シェル／PowerShell からの clemb.exe 直接起動を hook で止める |
| `ignore_dirs` / `max_scan_files` / `max_scan_depth` | 既定リスト / 500 / 8 | `.str` 探索の除外と上限 |
| `output_suffix` | `"_rebuilt"` | 再構築 `.str` のサフィックス |
| `lock_wait_sec` | 120 | 他プロセスのデコード完了を待つ上限 |

環境変数: `STRCODEC_CLEMB_VIA`（`mcp` / `direct`。config より優先。エージェントが `direct` を付けたコマンドは guard-clemb が止める）、`STRCODEC_PYTHON`（python.exe のフルパス、最優先）、`SPSS_MODELER_CLEMB_PATH`（clemb.exe のパス、MCP と共通）、`STRCODEC_STATE_DIR`（`state/` の場所。テスト用）。

ログ: `.bob/strcodec/logs/strcodec.log`（decode / rebuild / clemb）、`logs/hooks.log`（hook の動作）、`<名前>.strcode/_extract.log` と `rebuild/<名前>_rebuild.log`（clemb 自身のログ）。

### clemb は spss-clemb-mcp 経由だけ（clemb_via = "mcp"、既定）

strcodec は clemb.exe を自分では起動しません。Modeler が必要な段階は 3 つあり、どれも同じ形で MCP に渡します。

| 段階 | コマンド | execute_clemb で動く Jython |
|---|---|---|
| 構造の読み取り（段階 1） | `decode`（と、`.str` に触れたときの prompt hook） | `<名前>.strcode/_strcodec_extract.py` |
| 作り直し | `rebuild --run`（`--run` なしでも同じ引数を表示） | `<名前>.strcode/rebuild/<名前>_rebuild.py` |
| 値の読み戻し | `verify` | `<名前>.strcode/verify/_strcodec_readback.py` |

1. コマンドが `[strcodec] NEEDS_CLEMB: ...` と execute_clemb の引数（`script_file` / `working_directory` / `log_file`）を出して exit 3 で終わる。
2. エージェントがその引数で spss-clemb-mcp の `execute_clemb` を呼ぶ（Jython は結果をファイルに書く）。
3. エージェントが表示された `Then run again:` のコマンドを再実行すると、strcodec がそのファイルを取り込んで続きを行う。

`verify` は最大 2 回（作り直した `.str` の構造、両方からの値の読み戻し）この往復をします。済んだ段階は再利用されます。読み戻しの結果は、比べる 2 つの `.str` の sha256 が同じ場合だけ使い回します。
SessionStart の裏処理（prewarm）は、clemb を使わない取り込み（貼り付け済みの GUI コード）だけを行います。
シェル／PowerShell から clemb.exe を起動するコマンドは、PreToolUse hook `guard-clemb` が止めます（`execute_command` が対象）。`tests/selftest.py` は clemb を直接起動する開発用のテストなので、人が自分のターミナルで `--direct` を付けたときだけ動きます。

2026-12-05 に、サンプルで decode → GUI コードの取り込み → `rebuild --run` → report → verify を、clemb はすべて execute_clemb 経由（計 4 回）で一周させ、`STRUCTURE_MATCH` / `PROPERTIES_MATCH` を確認しました。

## 8. 困ったとき

| 症状 | 原因 | 対処 |
|---|---|---|
| `No usable CPython 3.10+ was found` | PATH に Python が無い／3.10 未満で、同梱版も既定の場所に無い | CPython 3.10 以上を入れる。`strcodec.cmd python-info` で候補と判定を見て、`STRCODEC_PYTHON` か `python.path` に指定 |
| hook が何も注入しない | プロンプトに実在する `.str` が無い、Python を解決できない、timeout（0 以下は無効） | `logs/hooks.log` を見る。`strcodec.cmd status` を手で実行。`.bob/settings.json` の `timeout` を確認 |
| 要約が「STRUCTURE ONLY」のまま | `<名前>.gui.py` にコードが無い | 案内どおり GUI からコピーして貼る。`strcodec.cmd status` で状態を確認 |
| 「取り込めませんでした: 8 ノード中 6 ノードしか一致しません」 | 一部のノードしか選んでいない | キャンバスで Ctrl+A してから取り直す |
| 「取り込めませんでした: ... 一致しません／含まれています」 | 別のストリームのコード | 対象の `.str` を開いて取り直す |
| 「Modeler で開いているストリームが保存済みの ... と違います」 | Modeler 上の変更を保存していない | `.str` を保存してから取り直す |
| 「前の版の ... から取ったコードです」 | 取り込み後に `.str` が変わった | 取り直して貼り直す |
| rebuild が `not imported yet` で止まる | 設定値が未取り込み | 上と同じ |
| 人がターミナルで打った `decode` / `rebuild --run` / `verify` が `NEEDS_CLEMB`（exit 3）で止まる | 既定の MCP モード（clemb はエージェントが spss-clemb-mcp で実行する） | エージェントに頼むか、そのターミナルで `$env:STRCODEC_CLEMB_VIA = "direct"`（§4「手元で」） |
| `execute_clemb` が無い／使えない | spss-clemb-mcp が未登録、または起動中 | `.bob/mcp.json` の登録を確認して再試行。clemb.exe を直接起動する方法に切り替えない |
| execute_clemb の後も同じ `NEEDS_CLEMB` が出る（`the previous job's output was not found`）／`decode failed: clemb extraction failed`（direct モード） | clemb の起動失敗、ライセンス、`.str` が壊れている | execute_clemb の出力、`<名前>.strcode/_extract.log` と `logs/strcodec.log` の末尾。`===STRCODEC_ERROR===` 行に例外 |
| `timed out waiting for another decode` | 別プロセス（prewarm など）が同じファイルをデコード中 | 待って再実行。`.strcode/.lock` が残っていれば削除 |
| `SyntaxError: encoding declaration in Unicode string` | 手で `# -*- coding` を足した | 消す（strcodec 経由なら自動除去） |
| `Module or method too large` | 分割が足りない巨大ストリーム | `chunk_statements` / `chunk_max_chars` / `big_literal_chars` を下げる |
| `NullPointerException`（ナゲット接続後） | `NUGGET` を `createAt("applyxxx")` に書き換えた | マーカーに戻す |
| report に `path not found` | データ/出力パスがこの環境に無い | `--map`。`$CLEO_DEMOS` 等の Modeler 変数は無視してよい |
| validation failed だが `saved=true` | データが無い、ナゲットの入力フィールド不足 | `.str` は保存済み。データ配置か `--map`、必要なら `--retrain` |
| `stream.py is not parseable` | 編集で構文が壊れた | 行番号を見て括弧・引用符・`u""` を確認 |
| verify が DIFFERENT | 意図した追加/削除か、setter 失敗 | report の failures と verify の差分行を突き合わせる |
| `.nod could not be saved` | 保存先の権限、特殊ノード | `decode --force`。ナゲットは `--retrain` で代替 |

## 9. 制約・既知の問題

- Modeler の中で使う API は公式ドキュメントに載っているものだけ（プロパティー名 `script_language` は公式の表に無いが、公式の `getPropertyValue` / `setPropertyValue` で扱い、19.0 で確認済み）。Modeler 版は `meta.json` に記録する。
- ノードの設定値は自動では取れない。ストリームごとに 1 回、GUI からのコピーが必要（`.str` を変えたら取り直す）。
- launcher は Windows 専用。
- スーパーノードは丸ごと移植のみで、内部の設定値は読めず（GUI のコピーに出ない）、内部の編集も非対応。`unknown*`（拡張未導入のノード）も `.nod` 移植でのみ再現できる。
- ストリーム設定（日付/時刻形式、スクリプト、パラメータ、注釈）は復元するが、キャンバス状態（`min_canvas_*` 等）は対象外。
- 初回デコード（構造の読み取り）は clemb を 1 回起動するので 10〜25 秒かかる（以後はキャッシュで即時）。MCP モードではエージェントの execute_clemb を経由するため、セッション開始時に裏で先読みはしない。
- `.strcode/` にはフィールド名、値の範囲、データパス、CLEM 式、学習済みモデルが含まれる。機密データのストリームは共有・コミット前に内容を確認する。
- `rebuild` の検証と `--retrain` はデータソースを読み込む。
