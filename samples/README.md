# samples — strcodec の動作確認用サンプル

strcodec の decode / rebuild / report / verify を試すための、**完全に架空のデータとストリーム**です。IBM SPSS Modeler 付属のサンプル（`Demos` フォルダ）は含みません。

| ファイル | 内容 |
|---|---|
| `sample_customers.csv` | 架空のオンラインショップの顧客 200 件（`customer_id`, `age`, `region`, `membership`, `visits`, `spend`, `responded`）。乱数で生成した合成データで、実在の個人・企業とは無関係です |
| `campaign_response.str` | 上の CSV を読み、キャンペーン応答（`responded`）を C5.0 で予測するストリーム（8 ノード / 7 リンク、モデルナゲット入り） |

## ストリームの構成

```
顧客データ (variablefile)            sample_customers.csv を読む
└─ 訪問あたり単価 (derive)            spend / visits
   └─ 優良顧客 (derive, Flag)         'visits' > 12 and 'membership' == "Y"
      └─ データ型 (type)              responded を目的変数（customer_id は役割なし）
         ├─ 応答予測 (c50)            モデル作成ノード（builder）
         └─ 応答予測 (applyc50)       モデルナゲット（applier）
            ├─ 精度分析 (analysis)
            └─ テーブル (table)
```

ナゲットは学習済みモデルを含むので、**データが無くても** decode / rebuild できます（`.nod` として取り出し、そのまま移植されます）。

## データのパス

`campaign_response.str` の入力ファイルは `C:/Users/Public/strcodec-sample/sample_customers.csv` を指しています（個人のフォルダ名を含めないための共有パスです）。実際にストリームを実行したり、rebuild の検証ステップを通したりする場合は、次のどちらかを行ってください。

1. `sample_customers.csv` を `C:\Users\Public\strcodec-sample\` にコピーする（管理者権限は不要）
2. rebuild 時にパスを置き換える。Bob なら「`--map "C:/Users/Public/strcodec-sample=<このフォルダの絶対パス>"` で作り直して」と頼み、手作業なら `rebuild` に同じ `--map` を付けます。

どちらもしない場合、decode と rebuild 自体は成功し、レポートに `path not found` の警告と検証（validation）の失敗が出ます。

## 試す（IBM Bob）

1. Bob で「`@samples/campaign_response.str` を説明して」と送ります。初回はエージェントが spss-clemb-mcp で構造を読み（10〜25 秒）、構造の説明が返ってきます。`samples\campaign_response.gui.py` が空のテンプレートとして作られます。
2. 設定値が必要になると、エージェントが GUI からのコピー手順とリンクを表示します。Modeler で `campaign_response.str` を開き「ツール > スタンドアロン・スクリプト」→ 全ノード選択・Ctrl+C → Shift+Ctrl+P → 全選択コピー → `samples\campaign_response.gui.py` に貼って保存し、「貼りました」と送ってください。
3. 「`campaign_response.str` の優良顧客の条件を `'visits' > 10` に変えて作り直して」のように頼むと、エージェントが `stream.py` を編集し、spss-clemb-mcp で `samples\campaign_response_rebuilt.str` を作って、report と verify（元との比較）まで行います。

Modeler が手元に無いときは、手順 2 の代わりにテスト用の同等のコードを貼れます。

```powershell
Get-Content .bob\strcodec\tests\fixtures\campaign_response_gui_simulated.py | Add-Content samples\campaign_response.gui.py
```

## 試す（手作業）

エージェントを使わずにターミナルから試す場合は、そのターミナルを direct モード（strcodec が clemb.exe を直接起動する）にします（詳しくはリポジトリの README の「手作業で使う場合」）。

```powershell
$env:STRCODEC_CLEMB_VIA = "direct"      # この PowerShell ウィンドウの中だけ有効

# 読む（1 回目は構造だけ。samples\campaign_response.gui.py が空のテンプレートとして作られる）
.\.bob\strcodec\strcodec.cmd decode samples\campaign_response.str

# 設定値を取り込む: GUI からコピーしたコード（または上のテスト用コード）を samples\campaign_response.gui.py に貼って保存 → もう一度 decode
.\.bob\strcodec\strcodec.cmd decode samples\campaign_response.str

# 作り直す → samples\campaign_response_rebuilt.str
.\.bob\strcodec\strcodec.cmd rebuild samples\campaign_response.str --run

# 元と比べる
.\.bob\strcodec\strcodec.cmd verify samples\campaign_response.str samples\campaign_response_rebuilt.str
```

## 作り方

乱数で生成した CSV を SPSS Modeler 19.0 に読ませ、C5.0 を実際に学習させて作りました。ナゲットにはその学習済みモデルが入っています。IBM 付属のサンプルストリームやサンプルデータは使っていません。
