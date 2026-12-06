---
name: spss-str-decode
description: SPSS Modeler のストリームファイル（.str、バイナリ）が与えられた・@メンションされた・パスが示された、または「このストリームは何をしている？」「中身/ノード構成/データフローを説明して」と聞かれたときに使うスキル。.str を read_file で読まず、同梱ツール strcodec（.bob\strcodec\strcodec.cmd decode。Python の追加インストール不要）で作った要約 <名前>.strcode/summary.md を読んで解説する。ノードの設定値は、ユーザーが Modeler の GUI から 1 回だけコピーして <名前>.gui.py に貼ったコードから取り込む（未取り込みなら構造だけで答え、決まった案内文をそのまま見せる）。修正・再現・.str の再生成が必要なら spss-str-rebuild に引き継ぐ。
---

# spss-str-decode — .str を読んで解説する

`.str` と `.nod` は **バイナリ**。`read_file` しても意味のあるテキストは得られない（hook がブロックする）。
代わりに strcodec がデコードした成果物を読む。デコードは 2 段階:

| 段階 | 何が分かるか | どうやって |
|---|---|---|
| 1. 構造 | ノード（型・ラベル・座標・種別）、データフロー、ナゲット、スーパーノード、ストリームの設定・パラメータ・スクリプト、注釈 | clemb.exe の中で**公式 API だけ**を使って読む。初回は strcodec が `NEEDS_CLEMB` を出すので spss-clemb-mcp の execute_clemb で実行する（10〜25 秒、以降キャッシュ） |
| 2. 設定値 | 各ノードの設定（入出力パス、CLEM 式、型定義、モデル設定など）→ `stream.py` | **ユーザーが GUI からコードを 1 回コピー**して `<名前>.gui.py`（`.str` の隣）に貼る。strcodec が数秒で取り込む |

## 成果物の場所

| ファイル | 用途 |
|---|---|
| `<名前>.strcode/summary.md` | 要約。**まずこれを読む**（hook が自動注入している場合はすでにコンテキストにある）。先頭 3 行目が `stage: STRUCTURE ONLY` なら設定値はまだ無い |
| `<名前>.strcode/stream.py` | 正規化した Jython（ノードごとのブロック、末尾に links）。**段階 2 の後にだけある**。詳細設定はここを**必要なブロックだけ**読む |
| `<名前>.strcode/structure.json` | 機械可読（id / kind / 座標 / pred・succ / ストリームの設定。段階 2 の後は各ノードの設定済みプロパティ名も） |
| `<名前>.gui.py`（`.str` の隣） | ユーザーが貼った GUI のコード（入力ファイル）。**直接読まない**（巨大になり得る。取り込み後の stream.py を読む） |
| `nuggets/*.nod`, `supernodes/*.nod` | モデルナゲット・スーパーノードの実体（バイナリ。読まない） |

技術的背景・変換ルール・エラー表は `.bob/strcodec/strcodec-reference.md`（ワークスペースのルートから）を参照。

## 手順

<Steps>

<Step>
**1. 要約を用意する**

- hook が `<spss-stream-context ... stage="...">` を注入していればそれを使う。
- 無ければ `execute_command` で:

```
.bob\strcodec\strcodec.cmd decode "<path/to/file.str>"
```

launcher（`strcodec.cmd`）が CPython 3.10 以上を自動選択する。標準出力に summary.md が出る。初回は構造の読み取り（段階 1）に SPSS Modeler が要る（下記、execute_clemb で 10〜25 秒）。失敗時は `.bob/strcodec/logs/strcodec.log` と `<名前>.strcode/_extract.log` を確認し、Python が見つからないと言われたら `.bob\strcodec\strcodec.cmd python-info`。

**clemb は必ず spss-clemb-mcp 経由**（strcodec は clemb.exe を自分では起動しない。シェル／PowerShell から clemb.exe を起動するのも hook が止める）。Modeler が必要な段階では、コマンドが `[strcodec] NEEDS_CLEMB: ...`（exit 3）と**execute_clemb に渡す引数**（script_file / working_directory / log_file）を出す。そのとおりに `execute_clemb` を呼び、出力末尾の `===STRCODEC_...===` を確認してから、表示された `Then run again:` のコマンドをもう一度実行する。hook が `<strcodec-instructions>` で同じ指示を注入していれば、それに従う。
</Step>

<Step>
**2. 段階を確認する（stage）**

- `stage="full"`（または summary 3 行目が `decoded: ... stream.py`）→ 設定値まで揃っている。手順 3 へ。
- `stage="structure"`（`stage: STRUCTURE ONLY`）→ 設定値は未取り込み:
  - **構造だけで答えられる質問**（何ノードあるか、データの流れ、どのモデルか、どこで分岐するか）には**そのまま答える**。
  - **設定値が必要な質問**（パス・式・条件・型定義・モデル設定の中身、詳しい解説、修正、rebuild）なら、summary 末尾の「**GUI からコードを取得**」の手順（リンクを含む）を**文面を変えずにそのまま**ユーザーに表示し、貼ったら「貼りました」と送ってもらう。
  - 取り込みエラー（`**取り込めませんでした**: ...`）があれば、そのメッセージも添えて見せる（全ノードを選んでいない、別のストリーム、.str を保存していない、など）。
  - ユーザーに**コードをチャットに貼るよう求めない**（貼られた場合は hook が自動でファイルに保存し、プロンプトを止めて「依頼文だけ送り直して」と案内する）。
- ユーザーが「貼りました」と送ると、hook が取り込み済みの完全な要約を注入する。注入が無ければ `strcodec.cmd decode "<file.str>"` を実行すれば取り込まれる（数秒）。
</Step>

<Step>
**3. summary.md を読む**

- 先頭行: ノード数 / リンク数 / ナゲット / スーパーノード / パラメータ数
- 「ノード一覧」はデータフロー順。`kind` = source / process / terminal / builder / applier(=ナゲット) / supernode / opaque(未知ノード型)
- 「データフロー」の ASCII ツリーで分岐・合流を把握する
- 「入出力パス」の `NOT FOUND` は、このマシンにデータが無いだけで**ストリームの欠陥ではない**
</Step>

<Step>
**4. 必要なノードだけ stream.py を読む（段階 2 の後）**

`# ---- <var> | <type> | "<label>" | @(x, y) | <kind>` で始まるブロック単位で読む（`grep -n "# ---- " stream.py` で目次が取れる）。
全文ダンプはしない（数百〜数千行になる）。`type` / `variablefile` の `field_metadata` / `values` / `metadata` は 8 要素配列（[型, ロール, 値モード, 値, 追加, ストレージコード, 欠損, 予備]）。
`# x.setPropertyValue("p", ???)` のコメントは、GUI のコードが値を出せなかったプロパティ（値は不明）。
</Step>

<Step>
**5. 未知のノード型・プロパティは ibm-docs-mcp で裏取りする**

`search_ibm_docs(product_id="spss-modeler", keyword="<type> properties")` → `get_ibm_topic(...)`。推測で意味を書かない。裏取りできなければ「公式ドキュメントに該当なし」と明記する。
</Step>

<Step>
**6. CLEM 式を日本語で言い換える**

`*_expr` / `condition` の式は summary の「CLEM 式 / 条件」にまとまっている。`'フィールド' == 'T' and ...` のような式は「〜かつ〜のとき真」と説明する。意味が取れない関数は ibm-docs-mcp で確認する。
</Step>

<Step>
**7. 解説を提示する**

```markdown
# <名前>.str 解説
## 1. 目的（1〜2 文）
## 2. データフロー図（summary の図を再掲・補足）
## 3. ノード一覧（var / 種別 / 表示名 / 役割）
## 4. 主要ノードの詳細（データソースのパス、型定義、派生式、モデルの目的変数と入力、出力先）
## 5. 特記事項（ナゲットの有無と builder、外部パス依存、スーパーノード、裏取りできなかった項目）
```

「ざっくり」→ 1・2・5 のみ（構造だけでも書ける）。「特定ノードだけ」→ 該当ブロックのみ。設定値が未取り込みなら 4 は書かず、案内を見せる。
</Step>

</Steps>

## 禁則

1. 🚫 `.str` / `.nod` を `read_file` する（バイナリ。hook がブロックする）
2. 🚫 `<名前>.gui.py` / `generated_raw.py` を直接読む・実行する（巨大になり得る。`null` を含み、そのままでは動かない。stream.py を読む）
3. 🚫 設定値が未取り込みなのに、パス・式・設定を推測で答える（案内を見せる）
4. 🚫 「GUI からコードを取得」の案内を言い換える・省略する・コードをチャットに貼るよう頼む
5. 🚫 パスの実在や環境変数（`$CLEO_DEMOS` 等）の解決先を推測して断定する
6. 🚫 ナゲットの内部 ID（`builder_node_id` 等）に意味付けする（Modeler が自動採番する内部参照）
7. 🚫 修正や `.str` の再生成をこのスキルで行う → `spss-str-rebuild` に切り替える
8. 🚫 clemb.exe をシェル／PowerShell から直接起動する（必ず spss-clemb-mcp の execute_clemb。hook がブロックする）

**対象バージョン**: SPSS Modeler 19.0 / Jython 2.7 / IBM Bob（hooks: `.bob/settings.json`）
**姉妹スキル**: `spss-str-rebuild`（再現・修正）
