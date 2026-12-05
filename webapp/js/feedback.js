// 回答ごとの評価（👍👎）と、ご意見（自由記述）。
//
// 以前の〇△×は体験全体に1回だけ聞く形で、どの回答への評価かが残らず、
// 評価から直すべき所を読み取れなかった。そこで回答ごとに聞き、
// 直前のやりとり（質問・出た回答・答え方）と一緒に記録する。
//
// 【流れ】
//   回答の読み上げが終わる → 「この回答は役に立ちましたか？［👍 はい］［👎 いいえ］」
//   👍 → 「👍を送りました［取り消す］」＋お礼＋「ご意見があればどうぞ［ご意見を書く］」
//   👎 → 「👎を送りました［取り消す］」＋理由4つ（選ばずに閉じてもよい）→ ご意見の欄
//   ご意見の欄 → ［🎤 話して入力］［⌨ 書いて入力］［閉じる］（200字まで）
//
// 押さなくても次の質問はできる。次の質問を始めると欄は閉じる（close）。
// 欄は言語の列と入れ替えて画面の下に出す（以前の〇△×と同じ場所）。出ている間は言語を選べないので、
// 「役に立ちましたか？」にも「閉じる」を付ける。
// 記録は欄が閉じたときに1件にまとめて送る（取り消したら「評価なし」）。
// 「記録せずに使う」を選んだ方には出さない（app.js が判断する）。
//
// 【押し間違いを防ぐ】
// 👍と👎の間は広く空け、押した直後は取り消せるようにする。
// （吹き出しのすぐ下に出していた時期もあったが、回答や写真に重なって邪魔だったため下へ戻した）

import { uiString } from './app-language.js';

const REASONS = ['different', 'insufficient', 'wrong', 'unclear'];
const REASON_LABEL = {
  different: 'fbReasonDifferent',
  insufficient: 'fbReasonInsufficient',
  wrong: 'fbReasonWrong',
  unclear: 'fbReasonUnclear',
};
/// 取り消しを押せる長さ
const UNDO_MS = 6000;
/// お礼を出してから閉じるまで
const DONE_MS = 5000;
/// ご意見の長さの上限
export const COMMENT_MAX = 200;

export class FeedbackView {
  constructor(root) {
    this.root = root;
    this.lang = 'ja';
    this.ctx = null;        // いま評価してもらっている回答（無ければ null）
    this.state = '';        // ask / sent / comment / done
    this.typing = false;    // ご意見を文字で入力中
    this.listening = false; // ご意見を声で入力中
    this.text = '';         // 入力中のご意見
    this.undoable = false;
    /// 1件の評価を送る（question-log.js の addFeedback）
    this.onSend = null;
    /// 👍のお礼をキャラクターに言わせる
    this.onThanks = null;
    /// 声でご意見を入れる（{ partial(text), final(text), stop() } を渡すと聞き取りを始める）
    this.onListen = null;
    /// 声の聞き取りを止める
    this.onStopListen = null;
    this._undoTimer = null;
    this._doneTimer = null;
  }

  get open() {
    return !this.root.hidden;
  }

  setLanguage(lang) {
    this.lang = lang;
    if (this.open) this._render();
  }

  /// 回答に評価欄を出す準備をする（出すのは読み上げが終わってから show で）
  offer(ctx) {
    this.close();
    this.ctx = { ...ctx, origin: 'answer', rating: '', reason: '', comment: '', at: new Date() };
    this.state = 'ask';
  }

  /// 準備した評価欄を出す
  show() {
    if (!this.ctx || this.state !== 'ask') return;
    this.root.hidden = false;
    this._render();
  }

  /// 「ご意見」ボタン：いつでもご意見を書ける。
  /// いま評価中の回答があればそれに付け、無ければ直前のやりとりなしで記録する。
  openComment(session = '') {
    if (!this.ctx) {
      this.ctx = { origin: 'button', question: '', faqId: '', source: '', rating: '', reason: '',
                   comment: '', at: new Date(), session };
    }
    this._clearTimers();
    this.state = 'comment';
    this.typing = true;
    this.root.hidden = false;
    this._render();
    this.root.querySelector('textarea')?.focus();
  }

  /// 欄を閉じ、評価を1件にまとめて送る（次の質問を始めたとき・待ち受けに戻ったとき など）
  close() {
    this._clearTimers();
    if (this.listening && this.onStopListen) this.onStopListen();
    this.listening = false;
    const ctx = this.ctx;
    this.ctx = null;
    this.state = '';
    this.typing = false;
    this.text = '';
    this.root.hidden = true;
    this.root.innerHTML = '';
    if (!ctx) return;
    // 「ご意見」ボタンから開いて何も書かずに閉じたものは送らない
    if (ctx.origin === 'button' && !ctx.comment) return;
    if (this.onSend) {
      this.onSend({
        at: ctx.at,
        // 欄を出したときの利用の番号（待ち受けに戻って番号が消えたあとに送っても、元の方に付く）
        session: ctx.session ?? '',
        origin: ctx.origin,
        question: ctx.question ?? '',
        faqId: ctx.faqId ?? '',
        source: ctx.source ?? '',
        shown: ctx.origin === 'answer',
        rating: ctx.rating || '',
        reason: ctx.rating === 'bad' ? ctx.reason : '',
        comment: ctx.comment || '',
        lang: this.lang,
      });
    }
  }

  // ---------------------------------------------------------------- 操作
  _rate(rating) {
    this.ctx.rating = rating;
    this.state = 'sent';
    this.undoable = true;
    this._undoTimer = setTimeout(() => {
      this.undoable = false;
      if (this.open && this.state === 'sent') this._render();
    }, UNDO_MS);
    if (rating === 'good' && this.onThanks) this.onThanks(this.lang);
    this._render();
  }

  _undo() {
    this._clearTimers();
    this.ctx.rating = '';
    this.ctx.reason = '';
    this.state = 'ask';
    this._render();
  }

  _reason(reason) {
    this.ctx.reason = reason;
    this._toComment();
  }

  _toComment() {
    this._clearTimers();
    this.undoable = false;
    this.state = 'comment';
    this._render();
  }

  _send() {
    const text = (this.text || '').trim().slice(0, COMMENT_MAX);
    if (!text) return;
    if (this.listening && this.onStopListen) this.onStopListen();
    this.listening = false;
    this.ctx.comment = text;
    this.state = 'done';
    this._render();
    this._doneTimer = setTimeout(() => this.close(), DONE_MS);
  }

  _listen() {
    if (!this.onListen) return;
    if (this.listening) {   // 聞き取り中にもう一度押したら止める
      if (this.onStopListen) this.onStopListen();
      this.listening = false;
      this._render();
      return;
    }
    this.listening = true;
    this.typing = true;   // 聞き取った文は欄に入れ、直してから送れるようにする
    this._render();
    this.onListen({
      partial: (t) => this._setText(t),
      final: (t) => { this._setText(t); this.listening = false; this._render(); },
      stop: () => { this.listening = false; if (this.open) this._render(); },
    });
  }

  _setText(t) {
    this.text = String(t ?? '').slice(0, COMMENT_MAX);
    const area = this.root.querySelector('textarea');
    if (area) area.value = this.text;
  }

  _clearTimers() {
    clearTimeout(this._undoTimer);
    clearTimeout(this._doneTimer);
    this._undoTimer = null;
    this._doneTimer = null;
  }

  // ---------------------------------------------------------------- 描く
  _render() {
    const t = (k) => uiString(k, this.lang);
    const el = (tag, cls, text) => {
      const n = document.createElement(tag);
      if (cls) n.className = cls;
      if (text !== undefined) n.textContent = text;
      return n;
    };
    const button = (cls, text, onClick) => {
      const b = el('button', cls, text);
      b.type = 'button';
      b.addEventListener('click', (e) => { e.stopPropagation(); onClick(); });
      return b;
    };
    this.root.innerHTML = '';
    this.root.dataset.state = this.state;

    if (this.state === 'ask') {
      this.root.append(el('p', 'fb-q', t('fbQuestion')),
                       button('fb-skip', t('close'), () => this.close()));
      const row = el('div', 'fb-votes');
      row.append(
        button('fb-vote fb-good', `👍 ${t('fbYes')}`, () => this._rate('good')),
        button('fb-vote fb-bad', `👎 ${t('fbNo')}`, () => this._rate('bad')),
      );
      this.root.append(row);
      return;
    }

    if (this.state === 'sent') {
      const head = el('p', 'fb-sent');
      head.append(el('span', '', t(this.ctx.rating === 'good' ? 'fbSentGood' : 'fbSentBad')));
      if (this.undoable) head.append(button('fb-undo', t('fbUndo'), () => this._undo()));
      // 👎のときは「閉じる」をこの行の右端に置く（狭い画面でも理由の欄が切れないよう、1行詰める）
      if (this.ctx.rating === 'bad') head.append(button('fb-close fb-close-top', t('close'), () => this.close()));
      this.root.append(head);
      if (this.ctx.rating === 'good') {
        this.root.append(el('p', 'fb-thanks', t('fbThanks')));
        const row = el('div', 'fb-row');
        row.append(el('span', 'fb-invite', t('fbInvite')),
                   button('fb-link', t('fbWrite'), () => this._toComment()));
        this.root.append(row);
      } else {
        this.root.append(el('p', 'fb-q', t('fbReasonTitle')));
        const row = el('div', 'fb-reasons');
        for (const r of REASONS) {
          row.append(button('fb-reason', t(REASON_LABEL[r]), () => this._reason(r)));
        }
        this.root.append(row);
      }
      return;
    }

    if (this.state === 'comment') {
      this.root.append(el('p', 'fb-q', t('fbCommentTitle')));
      this.root.append(el('p', 'fb-note', t('fbCommentNote')));
      if (this.typing) {
        const area = el('textarea', 'fb-text');
        area.maxLength = COMMENT_MAX;
        area.rows = 2;
        area.placeholder = t('fbPlaceholder');
        area.value = this.text;
        area.addEventListener('input', () => { this.text = area.value; });
        this.root.append(area);
      }
      const row = el('div', 'fb-row');
      if (this.onListen) {
        row.append(button(`fb-mode${this.listening ? ' on' : ''}`,
          this.listening ? t('fbListening') : t('fbSpeak'), () => this._listen()));
      }
      if (!this.typing) {
        row.append(button('fb-mode', t('fbType'), () => {
          this.typing = true; this._render(); this.root.querySelector('textarea')?.focus();
        }));
      } else {
        row.append(button('fb-send', t('fbSend'), () => this._send()));
      }
      row.append(button('fb-close', t('close'), () => this.close()));
      this.root.append(row);
      return;
    }

    if (this.state === 'done') {
      this.root.append(el('p', 'fb-thanks', t('fbDone')));
      if (this.ctx?.reason === 'different') this.root.append(el('p', 'fb-q', t('fbRephrase')));
    }
  }
}
