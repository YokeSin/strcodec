# strcodec — SPSS Modeler ストリーム（`.str`）をコーディングエージェントで読み解き・作り直すツール

IBM SPSS Modeler のストリームファイル（`.str`、バイナリ）を、コーディングエージェントが読める **正規化 Jython + 要約** に変換し、その Jython から **元のストリームを再現できる自己完結スクリプト**を生成するツールセットです。IBM Bob IDE 向けの skills / hooks を同梱しており、**IBM Bob と MCP サーバー spss-clemb-mcp から使う**ことを前提にしています（エージェントなしで CLI だけを使う場合は [手作業で使う場合](#手作業で使う場合エージェントなし) を参照）。機能は以下の 2 つ。

- **decode**: `.str` → `<名前>.strcode/`（要約 `summary.md`、編集用 `stream.py`、`structure.json`、モデルナゲット `.nod`）。エージェントはこれを読んでストリームを説明できる。構造（ノード・データフロー・モデル）は自動で読み、ノードの設定値は Modeler の GUI からユーザーが 1 回コピーしたコード（`<名前>.gui.py`）から取り込む。
- **rebuild**: `stream.py` → Modeler で実行できる Jython → `<名前>_rebuilt.str`。`stream.py` を編集してから rebuild すれば、ストリームの修正・作り直しができる（元ファイルは上書きしない）。`report` / `verify` で結果を確認する。

仕組み・成果物の仕様・設定・トラブルシューティングは [docs/strcodec-manual.md](docs/strcodec-manual.md) にまとめています。

## ⚠️ 利用上の注意・サポートについて

本プロジェクトは個人で開発した非公式ツールであり、IBMが提供・保証・サポートする製品ではありません。
ノードの設定値は、Modeler の GUI の機能（「ツール > スタンドアロン・スクリプト」で Shift+Ctrl+P）でユーザーが取り出したコードから読み取ります。

SPSS Modelerのバージョンによっては動作しない場合があります。利用する際は、元のストリームのバックアップを取得し、再構築結果を十分に検証してください。

検証環境：IBM SPSS Modeler 19.0

---

## 前提環境

| 項目             | 要件                                          | 備考                                                                                                                                                               |
| ---------------- | --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| OS               | Windows 10/11                                 | launcher は Windows 用（`cmd`）。他 OS は未検証                                                                                                                  |
| IBM SPSS Modeler | Client 18.5 以上（`clemb.exe`、ライセンス） | 実機検証済みは 19.0。18.5〜18.x は「対応想定」                                                                                                                     |
| Python           | CPython 3.10 以上                             | 無い場合は Modeler 同梱の CPython にフォールバック                                                                                                                 |
| IBM Bob IDE      | 必須（手作業なら不要）                        | skills / hooks で使う。手作業（CLI だけ）なら不要                                                                                                                  |
| MCP サーバー     | spss-clemb-mcp は必須、ibm-docs-mcp は推奨    | [spss-clemb-mcp](https://github.com/hkwd/spss-clemb-mcp)（clemb.exe はこれ経由でだけ起動する）、[ibm-docs-mcp](https://github.com/hkwd/ibm-docs-mcp)（ノード仕様の裏取り） |

Python は 2 種類が関わります。上の CPython は CLI・hooks・変換などのローカル処理用で、`.str` の抽出と再構築の Jython は Modeler 内部の Jython 2.7（`clemb.exe`）で実行されます。詳細はマニュアル §3。

## インストール方法

### 方法 A: インストールスクリプトを使う（推奨）

ストリームを扱うワークスペースのルートで PowerShell を開き、次を実行します。

```powershell
irm https://raw.githubusercontent.com/YokeSin/strcodec/main/install-strcodec.ps1 | iex
```

クローン済みなら、そのクローンから入れることもできます。

```powershell
.\install-strcodec.ps1 -Workspace <your-workspace>
```

スクリプトがやること（再実行すると更新になります）:

1. `.bob/strcodec/` と `.bob/skills/{spss-str-decode,spss-str-rebuild}` をワークスペースにコピー（既存の `python.path`、`logs/`、`config.json` のユーザー設定は保持）
2. `.bob/settings.json` に strcodec の 4 つの hook をマージ（既存の hooks は残し、足りない strcodec の hook だけ追加する。変更前に `settings.json.bak-<日時>` を作成）
3. `AGENTS.md` を作成、既にあれば strcodec の節を末尾に追記（1 回だけ）
4. git リポジトリなら `.gitignore` に成果物の除外パターンを追記
5. spss-clemb-mcp / ibm-docs-mcp が Bob に登録済みか確認し、未登録なら各リポジトリの URL を案内（MCP 自体は別途導入）
6. `strcodec.cmd python-info` と `status` で動作確認

`irm | iex` では引数を渡せないので、対象ワークスペースを変えたいときは環境変数 `STRCODEC_WORKSPACE` を先に設定します。ファイルから実行する場合は `-Workspace` / `-Source <クローン>` / `-NoHooks` / `-NoAgentsMd` が使えます。

### 方法 B: 手動で配置する

1. **配置**: このリポジトリの `.bob/` と `AGENTS.md` を、ストリームを扱うワークスペースのルートにコピーします。既存の `.bob/` がある場合は `strcodec/` と `skills/` を追加し、`settings.json` の `hooks` をマージしてください。

   ```
   <your-workspace>/
   ├── AGENTS.md
   ├── .bob/
   │   ├── settings.json          ← hooks 定義（strcodec.cmd 経由で起動）
   │   ├── strcodec/              ← ツール本体（strcodec.cmd = launcher）
   │   └── skills/spss-str-decode/, spss-str-rebuild/
   └── (your *.str files)
   ```
2. **Python の確認**: `.\.bob\strcodec\strcodec.cmd python-info` で、どの python.exe が選ばれるかを確認します。解決順は `STRCODEC_PYTHON` → `.bob\strcodec\python.path` → `py -3` → PATH の `python` → Modeler 同梱版（フォールバック）です。特定の Python を使いたいときは `STRCODEC_PYTHON` か `python.path` で指定します（マニュアル §3）。
3. **MCP サーバー**: 次の 2 つを導入して `.bob/mcp.json` に登録します。strcodec は clemb.exe を自分では起動せず、Modeler が必要な処理（構造の読み取り・作り直し・値の読み戻し）はエージェントが spss-clemb-mcp で実行するので、**spss-clemb-mcp は必須**です。ibm-docs-mcp はノード仕様の裏取りに使います（推奨）。導入手順と設定例はそれぞれのリポジトリを参照してください。

   - https://github.com/hkwd/spss-clemb-mcp
   - https://github.com/hkwd/ibm-docs-mcp
4. **clemb.exe の場所**: エージェントからの実行では spss-clemb-mcp 側の設定が使われます。strcodec 側の指定は `status` の表示と [手作業で使う場合](#手作業で使う場合エージェントなし) にだけ使い、既定パス（`C:\Program Files\IBM\SPSS\Modeler\<版>\bin\clemb.exe`）にあれば設定不要です。違う場合は `.bob/strcodec/config.json` の `"clemb_path"` か環境変数 `SPSS_MODELER_CLEMB_PATH` で指定します（spss-clemb-mcp の設定ファイルも自動で参照します）。
5. **Bob IDE 側**: hooks は `.bob/settings.json` を置くだけで有効になります。skills は既定で起動前に承認を求めるので、毎回の確認を省くには Bob の設定「Auto-approving actions」で Skills を有効にしてください。
6. **動作確認**:

   ```powershell
   cd <your-workspace>
   .\.bob\strcodec\strcodec.cmd status       # 使用中の Python / clemb、.str の一覧と状態
   ```

   続けて Bob で「`@samples/campaign_response.str` を説明して」などと送り、ストリームの説明が返ってくれば完了です（初回はエージェントが spss-clemb-mcp で構造を読むので 10〜25 秒ほどかかります。以後はキャッシュで即時）。

## 使い方

試すだけなら同梱のサンプル（架空の合成データ + C5.0 ナゲット入りストリーム、8 ノード / 7 リンク）が使えます。Bob で「`@samples/campaign_response.str` を説明して」と送ってください。詳細は [samples/README.md](samples/README.md)。

### Bob IDE 上で

| やりたいこと                           | 入力例                                                          |
| -------------------------------------- | --------------------------------------------------------------- |
| ストリームを説明させる                 | 「`@~.str` を説明して」                                       |
| 修正して作り直す                       | 「`~.str` の … の式を … に変えて `.str` を作り直して」   |
| 別環境から来たストリーム（パスが違う） | 「`x.str` を `--map "C:/old/dir=C:/new/dir"` で作り直して」 |
| モデルを学習し直す                     | 「`x.str` を `--retrain` で作り直して」（データが必要）     |

プロンプトで `.str` に触れると hook が要約をコンテキストに注入します。まだ構造を読んでいない `.str` なら、hook は代わりに spss-clemb-mcp で構造を読む手順（`NEEDS_CLEMB`）をエージェントに渡し、エージェントが `execute_clemb` を実行してから要約を読みます（初回だけ 10〜25 秒）。セッション開始時にはワークスペース内の `.str` を状態付きの索引として出し、貼り付け済みの GUI コードがあれば裏で取り込みます。エージェントが `.str` を `read_file` しようとするとブロックして代替手順を案内し、シェル／PowerShell から clemb.exe を直接起動しようとするとブロックして spss-clemb-mcp を使うよう案内します。

#### 設定値の取り込み（ストリームごとに 1 回）

最初は構造（ノード・データフロー・モデル）だけが分かります。設定値（パス・式・型定義など）が必要になると、エージェントがチャットに次の案内を出します（`strcodec.cmd guide <file.str>` でも表示できます）。

```
このストリームの設定値を読むには、SPSS Modeler からコードを 1 回取得してください。
1. Modeler で campaign_response.str を開き、「ツール > スタンドアロン・スクリプト」を開く（言語: Python）
2. キャンバスで全ノードを選択（Ctrl+A）→ Ctrl+C
3. スタンドアロン・スクリプトの入力欄で Shift+Ctrl+P → 全選択してコピー（画面は保存せずに閉じる）
4. 次のファイルを開いて貼り付け、保存してください → [campaign_response.gui.py](samples/campaign_response.gui.py)
5. 保存したら「貼りました」と送ってください（コードをチャットに貼る必要はありません）
```

- 貼り付け先の `<名前>.gui.py`（`.str` の隣）は空のテンプレートとして自動で作られます。リンクから開いて貼り付けてください。
- 「貼りました」と送ると、hook が数秒で取り込み、設定値を含む要約に切り替わります。
- コードをチャットに直接貼った場合は、hook がそれを `<名前>.gui.py` に保存して**プロンプトを止めます**（巨大なコードを会話に入れないため）。依頼文だけを送り直してください。
- 必要なのは**元のストリームについて 1 回だけ**です。作り直した `.str` の確認（verify）は、公式 API で値を読み戻して行います。
- ストリームを変更したら（`.str` を保存し直したら）、もう一度取り直します。

エージェントの典型的な手順は次の通りです（skill `spss-str-decode` / `spss-str-rebuild` に書いてあります）。

1. `decode` して `summary.md` を読む（hook が注入済みならそのまま）。設定値が未取り込みなら、上の案内をそのまま見せて貼り付けを待つ。
2. 必要なノードのブロックだけ `stream.py` を読む（`# ---- <var> | <type> | ...` が見出し）。
3. 変更するなら `stream.py` を編集する（1 文 1 行、`u"..."`、`None`、`NUGGET(...)` マーカーは崩さない）。
4. `rebuild` でスクリプトを生成し、spss-clemb-mcp の `execute_clemb` で実行する。
5. `report` と `verify` で確認し、`.str` のパスと結果を報告する。

### CLI

エージェントが skill の手順どおりに呼ぶコマンドです。Modeler（clemb.exe）が必要な処理（`decode` の初回の構造読み取り、`rebuild --run`、`verify` の読み戻し）では、strcodec は clemb.exe を起動せず、`[strcodec] NEEDS_CLEMB` と execute_clemb に渡す引数を出して終了コード 3 で止まります（エラーではありません）。エージェントがその引数で spss-clemb-mcp の `execute_clemb` を呼び、表示された `Then run again:` のコマンドを実行すると続きが行われます。

```
.bob\strcodec\strcodec.cmd <command> ...        （Python があれば python .bob/strcodec/strcodec.py <command> でも可）

decode      <file.str> [--force] [--quiet] [--json] [--max-lines N] [--no-template]
            .str をデコードして <stem>.strcode/ を作り、summary.md を表示（キャッシュ有効なら即時。
            初回は構造の読み取りに NEEDS_CLEMB）。<stem>.gui.py が無ければ空のテンプレートを作り、
            コードが貼ってあれば取り込む
guide       <file.str>
            GUI からコードを取る手順と貼り付け先（リンク付き）を表示
rebuild     <file.str | dir.strcode> [--out X.str] [--retrain] [--map OLD=NEW]... [--no-validate] [--run]
            [--coding-header] [--allow-stale] [--allow-issues]
            stream.py から再現スクリプト rebuild/<stem>_rebuild.py を生成（--run で実行用の NEEDS_CLEMB を出し、
            実行後に表示される report コマンドでレポート）。
            設定値が未取り込み（stream.py が無い）なら <stem>.gui.py への案内付きで止まる。
            元 .str の変更・ツール版の相違・.nod の欠落があると生成を拒否（--allow-stale で続行）。
            --run の終了コードは STATUS OK / OK WITH WARNINGS のとき 0（--allow-issues で保存済みなら 0）。
            --coding-header は Modeler GUI 用で --run と併用不可。
report      <file.str | dir.strcode> [--allow-issues]
            直近の実行結果（rebuild/<stem>_rebuild_result.json）からレポートを生成（終了コードは --run と同じ規則）
verify      <a.str> <b.str> [--force] [--strict] [--no-readback]
            2 つのストリームを比較。構造（型・ラベル・座標・リンク）が exit 0 = STRUCTURE_MATCH。
            ストリーム設定の差と、ノードごとのプロパティ値（両方の .str から公式 API で読み戻した値）の差は
            一覧表示（--strict で差があれば exit 1）。未デコードの構造と値の読み戻しに NEEDS_CLEMB（最大 2 回）
prewarm     [--background] [--max N] [--root DIR]
            ワークスペース内の .str のうち、GUI のコードが貼ってあって未取り込みのものをまとめて取り込む
            （clemb は使わない。手作業の direct モードでは未デコード .str の構造も読む）
status      [--root DIR]
            使用中の Python / clemb と、.str の一覧・状態（完了 / 貼り付け待ち / 古い など）
python-info / --which
            launcher が選ぶ python.exe と候補一覧
hook        <prompt | session-start | guard-read | guard-clemb>
            Bob hooks の入口（stdin に JSON）
```

再現スクリプトの実行は 3 通りです。

| 方法                           | 使い方                                                                                                                                                                                              |
| ------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| エージェント（spss-clemb-mcp） | `execute_clemb(script_file=".../rebuild/<stem>_rebuild.py", working_directory=".../<stem>.strcode", log_file=".../rebuild/<stem>_rebuild.log")` — `rebuild` の出力に引数がそのまま表示されます |
| 手作業（direct モード）        | `$env:STRCODEC_CLEMB_VIA = "direct"` にしたターミナルで `strcodec.cmd rebuild <file.str> --run`（実行後に report まで出る。下記「手作業で使う場合」）                                          |
| Modeler GUI                    | ツール > スタンドアロン・スクリプト で`<stem>_rebuild.py` を開いて実行（`--coding-header` 付きで生成すると日本語が安全）                                                                        |

### 手作業で使う場合（エージェントなし）

既定（`config.json` の `"clemb_via": "mcp"`）では strcodec が clemb.exe を起動しないので、エージェントなしでターミナルから `decode` / `rebuild --run` / `verify` を打つと、`NEEDS_CLEMB`（exit 3）が出るだけで先へ進みません。手作業で使うときは、そのターミナルだけ **direct モード**（strcodec が clemb.exe を直接起動する）に切り替えます。

```powershell
$env:STRCODEC_CLEMB_VIA = "direct"      # この PowerShell ウィンドウの中だけ有効
.\.bob\strcodec\strcodec.cmd decode samples\campaign_response.str     # 初回 10〜25 秒（構造だけ）。samples\campaign_response.gui.py ができる
#   → GUI からコピーしたコードを samples\campaign_response.gui.py に貼って保存し、もう一度 decode（数秒）
.\.bob\strcodec\strcodec.cmd rebuild samples\campaign_response.str --run
.\.bob\strcodec\strcodec.cmd verify samples\campaign_response.str samples\campaign_response_rebuilt.str
```

- 環境変数で切り替えるのは、エージェントには MCP 経由のままでいてもらうためです。`config.json` の `clemb_via` を `"direct"` にするとエージェントも clemb.exe を直接起動するようになり、hook のガード（guard-clemb）も外れます。エージェントを使わないワークスペースなら、`config.json` で `"direct"` にしても構いません。
- clemb.exe が既定の場所に無い場合は、導入手順 4 のとおり `clemb_path` か `SPSS_MODELER_CLEMB_PATH` で指定します。

## 仕組み（概要）

```
file.str ──(clemb・公式 API で抽出)──▶ 構造情報 + モデルナゲット(.nod) ──▶ summary.md（構造だけ）
file.gui.py（ユーザーが GUI からコピー）──(ID で突き合わせ・正規化)──▶ stream.py   ← エージェントが読む/編集する正本
                                                                   ──(要約)──▶ summary.md  ← hook がコンテキストへ注入

stream.py ──(再構築スクリプト生成)──▶ 自己完結の Jython
          ──(spss-clemb-mcp / GUI で実行)─▶ <stem>_rebuilt.str ──▶ report / verify（公式 API で値を読み戻して比較）
```

構造（ノード・リンク・座標・ナゲット）は `clemb.exe` の中で公式 API だけを使って読みます。clemb.exe は **spss-clemb-mcp（execute_clemb）経由でだけ**起動します。Modeler が必要な段階では、strcodec が `NEEDS_CLEMB`（exit 3）と execute_clemb に渡す引数を出し、エージェントが MCP で実行してから同じコマンドを再実行します。シェル／PowerShell からの直接起動は hook が止めます（設定 `clemb_via`、マニュアル §7）。ノードの設定値は、Modeler の GUI 機能（Shift+Ctrl+P）でユーザーが取り出したコードを、ノード ID で構造と突き合わせて取り込みます。このコードはそのままでは動かないので、後処理で実行できる形に整えています。

- モデルナゲットは `.nod` に保存して移植するので、再学習は不要です（`--retrain` で作り直すこともできます）。
- データのパスが実行環境と違うときは、存在チェックの警告と `--map OLD=NEW` で対応します。
- 個々の設定やリンクが失敗しても、記録して残りを続けます。結果は `report` で確認します。

hooks と skills の中身、再構築の挙動はマニュアルの §4、§6 を参照してください。

## 生成される成果物

`<stem>.strcode/`（`.str` と同じフォルダ）に、`summary.md`（要約）、`stream.py`（編集用 Jython）、`structure.json`（機械可読の構造）、`nuggets/*.nod` などのモデル実体、`rebuild/`（再現スクリプト・ログ・結果 JSON・レポート）、`meta.json`（キャッシュ鍵）が作られます。再構築した `.str` は既定で `<stem>_rebuilt.str` です。各ファイルの仕様はマニュアル §5。

GUI からコピーしたコードは `.str` の隣の `<stem>.gui.py` です（ユーザーの入力なので、再デコードでも消えません）。

`.strcode/` は派生物なので再生成できます。同梱の `.gitignore` は `*.strcode/`、`*_rebuilt.str`、ログ、個人設定に加えて `*.str` / `*.nod` / `*.gui.py` も既定で除外しています（業務データを含み得るため。共有するものは明示的に追加してください）。

## リポジトリ構成

```
.
├── README.md
├── install-strcodec.ps1           インストール／更新スクリプト（方法 A）
├── AGENTS.md                      エージェント向け常設ルール
├── docs/strcodec-manual.md        説明書
├── samples/                       動作確認用サンプル（合成データ + C5.0 ナゲット入りストリーム）
└── .bob/
    ├── settings.json              hooks（strcodec.cmd hook ... で起動）
    ├── skills/                    spss-str-decode, spss-str-rebuild
    └── strcodec/                  ツール本体（CPython 3.10+、標準ライブラリのみ）
        ├── strcodec.cmd           Windows launcher
        ├── strcodec.py            CLI
        ├── jython/                clemb 内で動く抽出・読み戻しテンプレートと再構築ランタイム（Jython 2.7）
        ├── hooks/                 Bob の 4 つの hook
        └── tests/                 ユニットテスト（python -m unittest discover -s .bob/strcodec/tests）
```

モジュールごとの役割はマニュアル §2。設定項目（`.bob/strcodec/config.json`）は §7。

## 制限事項・取り扱い上の注意

- Modeler のバージョンにより存在・挙動が変わる可能性があります（19.0 で検証）。
- launcher は Windows 専用です。他 OS では `python .bob/strcodec/strcodec.py` を直接使ってください（未検証）。
- ノードの設定値を読むには、ストリームごとに 1 回、GUI からのコピーが必要です（自動では取れません）。
- スーパーノードは `.nod` で丸ごと移植します。内部の設定値は読めず（GUI のコピーに出ない）、編集も未対応です。拡張ノードなど Modeler が `unknown*` として読むノードも `.nod` 移植でのみ再現できます。
- `.strcode/` にはフィールド名、値の範囲、データパス、CLEM 式、`.nod`（学習済みモデル）が含まれます。機密データを扱うストリームの成果物を共有・コミットする際は内容を確認してください。
- clemb.exe はユーザー権限で動きます（既定では spss-clemb-mcp が起動し、手作業の direct モードでは strcodec が起動します）。`.str` は開くだけですが、`rebuild` の検証ステップと `--retrain` はデータソースを実際に読み込みます（`--no-validate` で検証を省略できます）。

既知の問題の全体像はマニュアル §9。

## トラブルシューティング

| 症状                                             | 見るところ・対処                                                                                                                                       |
| ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `No usable CPython 3.10+ was found`            | CPython 3.10 以上を入れる（spss-clemb-mcp 用のもので可）か、`strcodec.cmd python-info` で候補を確認して `STRCODEC_PYTHON` / `python.path` で指定 |
| hook が何も注入しない                            | `.bob/strcodec/logs/hooks.log`。`strcodec.cmd status` を手で実行して起動できるか確認。`.bob/settings.json` の `timeout` が 0 より大きいか確認 |
| 「取り込めませんでした」と出る                   | メッセージどおりに取り直す（全ノードを選ぶ、対象のストリームを開く、`.str` を保存してから取る）                                                 |
| execute_clemb の後も同じ `NEEDS_CLEMB` が出る（`the previous job's output was not found`）／`decode failed: clemb extraction failed`（direct モード） | 構造の読み取りが失敗している。execute_clemb の出力と `<stem>.strcode/_extract.log` の末尾（ライセンス、パス、壊れた `.str`）                  |
| `execute_clemb` が使えない                       | spss-clemb-mcp が `.bob/mcp.json` に登録されていない、または起動中。登録を確認して再試行（clemb.exe を直接起動する方法に切り替えない）           |
| レポートに`path not found` / validation failed | データがその環境に無い。`--map OLD=NEW` でパスを置換。`.str` 自体は保存済み                                                                        |

その他の症状はマニュアル §8。

## ライセンス

[MIT License](LICENSE) です。本リポジトリのコード（CPython 側のツール、Jython テンプレート、launcher、インストールスクリプト、skills、hooks、ドキュメント）は標準ライブラリだけで書かれており、第三者のコードは含みません。

IBM SPSS Modeler 本体、そのサンプルストリームとサンプルデータ（`Demos` フォルダ）、同梱 Python およびドキュメントは IBM の権利物であり、本リポジトリには含まれません（`.gitignore` で `*.str` / `*.nod` を除外しています）。`samples/` のストリームとデータ、および `tests/fixtures/` は、すべて架空の合成データです（乱数で生成した CSV を SPSS Modeler 19.0 に読ませて作成しました）。

## 免責・商標

- 本プロジェクトは IBM とは無関係の個人プロジェクトであり、IBM のサポート対象ではありません。
- 将来の Modeler で動作しなくなる可能性があります。自己責任でご利用ください。
- IBM、SPSS、IBM SPSS Modeler、IBM Bob は IBM Corporation の商標または登録商標です。

## 謝辞

- [hkwd/spss-clemb-mcp](https://github.com/hkwd/spss-clemb-mcp) — clemb.exe を MCP から実行する仕組み（clemb の呼び出し方の参考にしました）
- [hkwd/ibm-docs-mcp](https://github.com/hkwd/ibm-docs-mcp) — IBM ドキュメントの検索
