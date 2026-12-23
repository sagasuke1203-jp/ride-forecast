// LINEボットがグループに参加したときの groupId を、このスプレッドシートの1枚目に記録する使い捨ての受け口。
// groupId を取ったら、LINE側の「Webhookの利用」をオフにし、このデプロイも無効化すること。
// （Apps Scriptはヘッダーを読めないので署名検証ができない。長く公開しておかない）
// Secrets に登録したら、記録した行（またはスプレッドシートごと）をすぐ削除すること。
// （LINEユーザーデータポリシー 3.2.3：グループ情報は24時間以上保存しない）
function doPost(e) {
  var body = JSON.parse(e.postData.contents);
  var sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
  (body.events || []).forEach(function (ev) {
    if (ev.type === 'join' && ev.source && ev.source.groupId) {
      sheet.appendRow([new Date(), ev.source.groupId]);
    }
  });
  return ContentService.createTextOutput('ok');
}
