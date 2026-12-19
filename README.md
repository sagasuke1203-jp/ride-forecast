# 宮ヶ瀬 朝ライド 週末予報（LINE）

毎週木曜18:00（JST）に、土日の宮ヶ瀬 早朝ライド（4〜8時）の予報を、画像1枚＋短い文面でLINEグループへ送る。

- `ride_forecast.py build` … Open-Meteoから予報を取り、判定して `docs/ride/YYYYMMDD_HHMM.png`（と縮小版 `_s.png`）と文面を作る
- `ride_forecast.py send` … GitHub Pagesで画像が見えるのを待って、LINEのpushでグループへ送る
- `.github/workflows/ride.yml` … 木曜18:00に自動実行。手動実行は既定で DRY_RUN（送らずに画像をActionsの成果物として残す）

## 準備（本人がやること）

1. **LINE Developers** でプロバイダーと Messaging APIチャネルを作る（無料プランのまま）。
2. チャネルの「Messaging API設定」で **長期のチャネルアクセストークン** を発行し、
   GitHubの Settings → Secrets and variables → Actions に `LINE_CHANNEL_ACCESS_TOKEN` として登録。チャットには貼らない。
3. 同じ画面で **「グループトーク・複数人トークへの参加を許可する」をオン**。
4. **groupIdを取る**
   1. Googleスプレッドシートを新規作成 → 拡張機能 → Apps Script に `gas/webhook.gs` を貼る。
   2. デプロイ → 新しいデプロイ → ウェブアプリ（実行ユーザー：自分、アクセス：全員）。URLをコピー。
   3. LINE DevelopersのWebhook URLに貼り、「Webhookの利用」をオン。「検証」は失敗表示になることがあるが気にしない。
   4. 一緒に走る人とのLINEグループにボットを招待 → スプレッドシートに groupId（`C` で始まる文字列）が記録される。
   5. それを Secrets に `LINE_GROUP_ID` として登録。
   6. 「Webhookの利用」をオフに戻し、Apps Scriptのデプロイをアーカイブ（無効化）。
5. **GitHub Pages**：Settings → Pages → Branch `main` / フォルダ `/docs`。
6. Actions → ride-forecast → Run workflow
   - まず `dry_run` にチェックのまま実行 → 成果物 `preview` の画像を確認
   - 次にチェックを外して実行 → グループに届くか確認

## メモ
- 通数は「グループの人数 × 回数」。3人・週1回なら月12〜15通程度（無料は月200通）。
- GitHubのcronは数分〜数十分遅れることがある。
- 判定ルールは「朝ライド判定」ウィジェットと同じ。
