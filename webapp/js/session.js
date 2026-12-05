// 1回のご利用をまとめる番号（セッション番号）。
//
// 「ある質問の次に何が聞かれたか」「評価の直前にどんなやりとりがあったか」を
// あとで集計できるよう、1回の利用の中の記録（質問・評価・ご意見）に同じ番号を付ける。
//
//   据え置き端末 … 同意画面で「同意して使う」を押してから、待ち受けに戻るまで
//   スマートフォン … 同意してから、ページを閉じるまで
//
// 番号は毎回ランダムに作り直し、どこにも保存しない（ページを閉じれば消える）。
// 人や端末を特定できる情報とは結び付けない。
// 「記録せずに使う」を選んだ方には作らない（何も記録しないため）。

let current = '';

function randomId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  // 古いブラウザ向け（同じ形の番号を作る）
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, '0')).join('');
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

/// 新しい利用を始める（前の番号は捨てる）
export function startSession() {
  current = randomId();
  return current;
}

/// 利用を終える（待ち受けに戻ったとき・記録しないと選ばれたとき）
export function endSession() {
  current = '';
}

/// いまの番号。利用中でなければ ''
export function sessionId() {
  return current;
}
