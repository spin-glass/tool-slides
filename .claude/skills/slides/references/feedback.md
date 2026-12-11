# tool-slides の不具合・改善点を作者に送る

tool-slides（このスキル・`design-doc` ほか同じリポジトリのスキル、lint・描画・図の部品・テーマ）の不具合や改善点を、作者に送る手順。
送った内容は作者の非公開の受信箱に入り、公開されない。認証は要らないので、トークンやログインを置けない端末からも送れる。

## いつ送るか

- **利用者に頼まれたときだけ送る。** 自分の判断では送らない。作業中に気づいた点は、まず利用者に伝える
- 1件に1つの話題。関係のない指摘は分けて送る（1日に受け付ける件数には上限がある）

## 何を書くか

`--location`（任意、200 字まで）：どこの話か。スキル名・ファイル名・lint の規則名・コマンドなど（例：`lint_slides.py の title-length`）。

本文（必須、30,000 字まで。Markdown で書いてよい）：

- 何をしたら、何が起きて、何を期待したか（再現の手順。コマンドと出力の該当行）
- 直し方の案があればそれ
- **仕事の資料の中身は書かない。** 案件名・顧客名・社内の情報・数値・画像・デッキの本文を入れず、不具合が再現する最小の一般的な例に置き換える。秘密情報・個人情報も書かない

## 送り方

本文をファイルに書いてから、同梱のスクリプトで送る（標準ライブラリだけで動く）。

```sh
python3 ~/.claude/skills/slides/scripts/send_feedback.py --location "lint_slides.py の title-length" --body-file feedback.md
```

- 使っている版（`git describe --always --dirty`）は自動で付く。スキルを git でなくコピーで入れているときは付かない
- 送る前に中身を見るときは `--dry-run`（送らずに JSON を出す）
- 結果の1行目が `201` なら受付、`200` なら同じ内容を受付済み。`400`・`413` は入力の誤りで、理由が続けて出る。`429` は1日の上限か処理中の送信（後者は数秒おいて送り直す）、`503` は受付の停止中

Python から送れないとき（社内の証明書やプロキシなど）は、JSON を書き出して curl で送る。

```sh
python3 ~/.claude/skills/slides/scripts/send_feedback.py --body-file feedback.md --dry-run > feedback.json
curl -sS -X POST https://notes.spin-glass.dev/api/feedback -H 'content-type: application/json' --data-binary @feedback.json
```

エンドポイントの仕様（項目と上限）は https://notes.spin-glass.dev/llms.txt の「ノート以外の送り先」にある。
