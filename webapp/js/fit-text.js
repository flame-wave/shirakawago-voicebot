// 長い回答・長い質問を、吹き出しの中に収める。
//
// 文字の大きさは、管理画面の「画面レイアウト」の「文字の大きさ」で端末ごとに決める（--place-text）。
// ただ、長い回答ではその大きさのままだと吹き出しに入り切らず、
// 中でスクロールしないと続きが読めない（据え置き端末では、スクロールできると気づかれにくい）。
// そこで、入り切らないときに限って、その回答だけ文字を少しずつ小さくする。
//   - 小さくするのは入り切るまで。決めた大きさより大きくはしない。
//   - 読めなくなるほどは小さくしない（MIN_PX と MIN_RATIO）。それでも入らなければ、
//     今までどおり中でスクロールし、下に「続きがあります」の印を出す。
//
// 写真が出ているときは、文字を少し小さくした次に写真を小さくする（写真は押せば大きく見られるため）。
// それでも入らなければ、文字をさらに小さくする。
//
// 聞き取った質問も同じ考えで、2行に収まるまで少し小さくし、
// その高さぶん回答の吹き出しを下げる（上へはみ出して画面から切れないように）。

const MIN_PX = 15;          // これより小さい文字にはしない
const MIN_RATIO = 0.62;     // 決めた大きさの、この割合までしか小さくしない
const SOFT_RATIO = 0.82;    // まず文字をここまで小さくし、次に写真を小さくする
const MEDIA_MIN = 0.55;     // 写真はこの割合まで小さくする
const Q_MIN_RATIO = 0.75;   // 質問は回答ほど小さくしない（見出しのようなものなので）
const STEPS = 7;            // 二分探索の回数（1/128 の細かさで十分）

export class TextFitter {
  /// stage … .stage（会話領域）
  constructor(stage) {
    this.stage = stage;
    this.inner = stage.querySelector('.bubble-inner');
    this.text = stage.querySelector('.answer-text');
    this.bubble = stage.querySelector('.bubble');
    this.question = stage.querySelector('.question-bubble');
    this._queued = false;

    // 画面の大きさ（評価欄が開いて会話領域が縮むときも含む）・写真が変わると、吹き出しに使える高さが変わる。
    // 文字の大きさで大きさが変わるもの（吹き出しそのもの）は見ない（測り直しが止まらなくなるため）。
    const ro = new ResizeObserver(() => this.schedule());
    ro.observe(stage);
    for (const sel of ['.answer-media']) {
      const e = document.querySelector(sel);
      if (e) ro.observe(e);
    }
    // 画面レイアウトの「文字の大きさ」が変わったとき（調整パネルなど）。
    // 自分で書いた分（写真の大きさなど）は fit() の最後に捨てる。
    this._mo = new MutationObserver(() => this.schedule());
    this._mo.observe(stage, { attributes: true, attributeFilter: ['style'] });
    this.photoBox = document.querySelector('.answer-photo-box');
    // 写真が読み込まれると、吹き出しに使える高さが減る
    document.querySelector('.answer-photo')?.addEventListener('load', () => this.schedule());
    this.inner.addEventListener('scroll', () => this._markMore(), { passive: true });
    // 「▼」を押すと、続きが見えるところまで送る
    stage.querySelector('.bubble-more')?.addEventListener('click', () => {
      this.inner.scrollBy({ top: this.inner.clientHeight * 0.8, behavior: 'smooth' });
    });
  }

  /// 次の描画の前に1回だけ測り直す（続けて呼ばれてもまとめる）
  schedule() {
    if (this._queued) return;
    this._queued = true;
    requestAnimationFrame(() => {
      this._queued = false;
      this.fit();
    });
  }

  fit() {
    this._fitQuestion();
    this._fitAnswer();
    this._mo.takeRecords();   // 自分で書き換えた分では測り直さない
  }

  _fitAnswer() {
    const { inner, text } = this;
    text.style.removeProperty('--fit');
    this.stage.style.removeProperty('--media-fit');
    inner.scrollTop = 0;
    if (!this._overflows()) return this._markMore();
    const base = parseFloat(getComputedStyle(text).fontSize) || 20;
    const low = Math.min(1, Math.max(MIN_RATIO, MIN_PX / base));
    const soft = Math.max(low, SOFT_RATIO);
    const photo = this.photoBox && !this.photoBox.hidden;
    // 縮め具合 t（0＝そのまま、1＝いちばん小さく）を、文字と写真の倍率に直す。
    // 写真があるときは 文字を soft まで → 写真を MEDIA_MIN まで → 文字を low まで、の順。
    const apply = (t) => {
      let fit, media = 1;
      if (!photo) {
        fit = 1 - (1 - low) * t;
      } else if (t <= 1 / 3) {
        fit = 1 - (1 - soft) * t * 3;
      } else if (t <= 2 / 3) {
        fit = soft;
        media = 1 - (1 - MEDIA_MIN) * (t * 3 - 1);
      } else {
        fit = soft - (soft - low) * (t * 3 - 2);
        media = MEDIA_MIN;
      }
      text.style.setProperty('--fit', fit.toFixed(3));
      if (photo) this.stage.style.setProperty('--media-fit', media.toFixed(3));
    };
    // いちばん小さくしても入らない → そのまま中でスクロール
    apply(1);
    if (this._overflows()) return this._markMore();
    // 入り切る中で、いちばん縮めずに済む所を探す
    let lo = 0, hi = 1;
    for (let i = 0; i < STEPS; i++) {
      const mid = (lo + hi) / 2;
      apply(mid);
      if (this._overflows()) lo = mid; else hi = mid;
    }
    apply(hi);
    this._markMore();
  }

  _overflows() {
    return this.inner.scrollHeight > this.inner.clientHeight + 1;
  }

  /// まだ下に続きがあるときに印を付ける（CSS で下端をぼかし、「▼」を出す）
  _markMore() {
    const i = this.inner;
    const more = i.scrollHeight - i.clientHeight - i.scrollTop > 4;
    this.bubble.classList.toggle('has-more', more);
  }

  _fitQuestion() {
    const q = this.question;
    q.style.removeProperty('--qfit');
    if (q.hidden || q.textContent.trim() === '') {
      this._setStage('--q-h', null);
      return;
    }
    const over = () => q.scrollHeight > q.clientHeight + 1;
    if (over()) {
      let lo = Q_MIN_RATIO, hi = 1;
      q.style.setProperty('--qfit', String(lo));
      if (!over()) {
        for (let i = 0; i < STEPS; i++) {
          const mid = (lo + hi) / 2;
          q.style.setProperty('--qfit', String(mid));
          if (over()) hi = mid; else lo = mid;
        }
      }
      q.style.setProperty('--qfit', lo.toFixed(3));
    }
    // 質問の高さぶん、回答の吹き出しを下げる（--q-space の式で使う）
    this._setStage('--q-h', `${Math.ceil(q.offsetHeight)}px`);
  }

  /// 値が変わるときだけ書く（会話領域の style を見張っているので、同じ値を書くと測り直しが止まらない）
  _setStage(name, value) {
    const now = this.stage.style.getPropertyValue(name);
    if ((value ?? '') === now) return;
    if (value === null) this.stage.style.removeProperty(name);
    else this.stage.style.setProperty(name, value);
  }
}
