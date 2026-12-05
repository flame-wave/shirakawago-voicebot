"""利用状況の「評価」。回答ごとの評価（👍👎）とご意見を見る・設定する。

案内端末は、回答のあとに「この回答は役に立ちましたか？」と聞く（webapp/js/feedback.js）。
評価は直前のやりとり（質問・出た回答・答え方）と一緒に記録されているので、
「どの回答が役に立っていないか」「何が足りないか」を、回答ごとに読み取れる。

  集計        … 👍👎の数と割合、評価欄を出した回数と押された割合（回答率）
  回答ごと    … 回答ごとの👍👎と、👎の理由の内訳。そのまま回答の編集へ移れる
  ご意見      … 原文と日本語訳（AI）、直前のやりとり。「読んだ」「対応した」の印
  設定        … 評価欄を出す割合（案内所ごと）。保存して「反映」すると端末に届く
  旧方式      … 以前の 〇△× の集計（記録は消さずに残してある）

ご意見の印と訳は中継サーバ（logs.php の kind=notes）に置く。
どのパソコンの管理画面から見ても同じになるようにするため。
"""
from html import escape

import streamlit as st

import exports
import faq_translate as T
import log_stats as L
import ui

LANG_NAMES = exports.LANG_NAMES
SORTS = {"bad": "👎が多い順", "bad_rate": "👎の割合が高い順", "total": "評価が多い順"}
FILTERS = {"unread": "まだ読んでいない", "open": "まだ対応していない", "all": "すべて"}
TRANSLATE_AT_ONCE = 10   # 開くたびに訳す件数の上限（多いときは続きをボタンで）


def _notes(ctx, force=False):
    ss = st.session_state
    if force or "fb_notes" not in ss:
        try:
            ss.fb_notes = L.fetch_notes(ctx.log_url, ctx.log_token)
            ss.fb_notes_error = ""
        except Exception as e:
            ss.fb_notes = {}
            ss.fb_notes_error = str(e)
    return ss.fb_notes


def _save_note(ctx, note_id, **fields):
    try:
        L.save_note(ctx.log_url, ctx.log_token, note_id, **fields)
        st.session_state.fb_notes.setdefault(note_id, {}).update(fields)
    except Exception as e:
        st.session_state.fb_note_error = str(e)


def render(ctx, days, load_rows, label_of, old_survey):
    ss = st.session_state
    all_rows = load_rows(ctx.log_url, ctx.log_token, kind="feedback")
    rows = L.within(all_rows, days)
    with ui.card("stats-feedback"):
        st.markdown("#### 評価（この回答は役に立ちましたか？）")
        if ss.get("log_error_feedback"):
            st.markdown(ui.box("評価の記録を読めませんでした", escape(ss.log_error_feedback[:120]), "warn"),
                        unsafe_allow_html=True)
        s = L.feedback_summary(rows)
        pct = lambda v: f"{v:.0%}" if v is not None else "—"
        ui.tiles([
            ("評価欄を出した回数", f"{s['shown']} 件", "この期間"),
            ("押された割合（回答率）", pct(s["response_rate"]), f"👍 {s['good']}・👎 {s['bad']}"),
            ("👍 役に立った", pct(s["good_rate"]), "押されたうち"),
            ("ご意見", f"{s['comments']} 件", "自由に書いてもらったもの"),
        ])
        st.caption("回答のあとに「この回答は役に立ちましたか？」と聞いています（あいさつ・雑談には聞きません）。"
                   "「記録せずに使う」を選んだ方には聞いていません。")

        if getattr(ctx, "public", False):
            # 閲覧だけのとき：数の集計だけ（ご意見の文・設定は出さない）
            tabs = st.tabs(["集計", "回答ごと"])
            with tabs[0]:
                _summary_tab(rows)
            with tabs[1]:
                _by_answer_tab(ctx, rows, label_of)
            st.write("")
            return
        tabs = st.tabs(["集計", "回答ごと", "ご意見", "設定", "旧方式の評価（〇△×）"])
        with tabs[0]:
            _summary_tab(rows)
        with tabs[1]:
            _by_answer_tab(ctx, rows, label_of)
        with tabs[2]:
            _comments_tab(ctx, rows, label_of)
        with tabs[3]:
            _settings_tab(ctx)
        with tabs[4]:
            st.caption("以前は、体験全体を 〇△× で1回だけ聞いていました。その記録です（今は聞いていません）。")
            old_survey(ctx, days)
    st.write("")


# ---------------------------------------------------------------- 集計
def _summary_tab(rows):
    if not [r for r in rows if r.get("origin") != "button"]:
        st.markdown(ui.box("この期間の評価はまだありません", "", "info"), unsafe_allow_html=True)
        return
    for title, key, names in [("案内所ごと", "client", None), ("言語ごと", "lang", LANG_NAMES),
                              ("答え方ごと", "source", exports.FEEDBACK_SOURCE)]:
        ui.field_label(title)
        st.dataframe(exports.feedback_table(rows, key, names), hide_index=True, use_container_width=True)
    reasons = L.feedback_summary(rows)["reasons"]
    if reasons:
        ui.field_label("👎の理由")
        st.dataframe([{"理由": name, "件数": reasons.get(k, 0)} for k, name in L.REASONS.items()],
                     hide_index=True, use_container_width=True)


# ---------------------------------------------------------------- 回答ごと
def _by_answer_tab(ctx, rows, label_of):
    table = exports.feedback_by_answer(rows, label_of)
    if table.empty:
        st.markdown(ui.box("この期間の評価はまだありません", "", "info"), unsafe_allow_html=True)
        return
    sort = st.segmented_control("並べ方", list(SORTS), format_func=SORTS.get, default="bad",
                                key="fb_sort", label_visibility="collapsed") or "bad"
    if sort == "bad_rate":
        rate = table["👎"] / (table["👍"] + table["👎"]).where(lambda x: x > 0)
        table = table.assign(_r=rate.fillna(-1)).sort_values(["_r", "👎"], ascending=False).drop(columns="_r")
    elif sort == "total":
        table = table.assign(_t=table["👍"] + table["👎"]).sort_values("_t", ascending=False).drop(columns="_t")
    st.dataframe(table, hide_index=True, use_container_width=True)
    st.caption("（AIの回答）（答えられませんでした）は、質問回答集に無かった質問への応答です。"
               "👎が多いものは、言い方の追加や回答の見直しの候補です。")

    editable = [fid for fid in table["管理用の名前"].tolist() if fid]
    if editable and not getattr(ctx, "public", False):
        c1, c2 = st.columns([4, 1.4], vertical_alignment="bottom")
        pick = c1.selectbox("回答を直す", editable, key="fb_edit_pick",
                            format_func=lambda fid: f"{label_of(fid)}（{fid}）")
        if c2.button("この回答を直す", key="fb_edit_go", use_container_width=True):
            st.switch_page(ctx.add_page, query_params={"id": pick})


# ---------------------------------------------------------------- ご意見
def _comments_tab(ctx, rows, label_of):
    ss = st.session_state
    comments = [r for r in sorted(rows, key=lambda r: str(r.get("at") or ""), reverse=True)
                if str(r.get("comment") or "").strip()]
    if not comments:
        st.markdown(ui.box("この期間のご意見はまだありません", "", "info"), unsafe_allow_html=True)
        return
    notes = _notes(ctx)
    if ss.get("fb_notes_error"):
        st.markdown(ui.box("ご意見の印を読めませんでした", escape(ss.fb_notes_error[:120]), "warn"),
                    unsafe_allow_html=True)
    _translate(ctx, comments, notes)

    flt = st.segmented_control("表示", list(FILTERS), format_func=FILTERS.get, default="unread",
                               key="fb_filter", label_visibility="collapsed") or "unread"
    shown = [r for r in comments
             if flt == "all" or (flt == "unread" and not notes.get(r["_id"], {}).get("read"))
             or (flt == "open" and not notes.get(r["_id"], {}).get("done"))]
    st.caption(f"{len(comments)} 件のうち {len(shown)} 件を出しています（新しい順）。")
    for i, r in enumerate(shown[:100]):
        n = notes.get(r["_id"], {})
        at = L._when(r)
        when = at.astimezone(exports.JST).strftime("%m/%d %H:%M") if at else ""
        lang = LANG_NAMES.get(r.get("lang", ""), r.get("lang", ""))
        rating = L.RATINGS.get(str(r.get("rating") or ""), "")
        reason = L.REASONS.get(str(r.get("reason") or ""), "")
        with ui.keyed_box(f"ui-trow-fb{i}"):
            a, b = st.columns([5, 1.6], vertical_alignment="center")
            lines = [f'<div class="ui-tcell"><b>{escape(str(r.get("comment")))}</b></div>']
            if r.get("lang") != "ja":
                ja = n.get("ja", "")
                lines.append(f'<div class="ui-tsub" style="white-space:normal">訳：{escape(ja) if ja else "（まだ訳していません）"}</div>')
            ctx_line = (f"直前の質問「{escape(str(r.get('question') or ''))}」→ {escape(exports.answer_name(r, label_of))}"
                        if r.get("origin") != "button" else "「ご意見」ボタンから（直前のやりとりなし）")
            lines.append(f'<div class="ui-tsub" style="white-space:normal">{ctx_line}</div>')
            lines.append(f'<div class="ui-tsub">{escape(when)}　{escape(str(r.get("client") or ""))}　{escape(lang)}'
                         f'{"　" + escape(rating) if rating and rating != "評価なし" else ""}'
                         f'{"（" + escape(reason) + "）" if reason else ""}</div>')
            a.markdown("".join(lines), unsafe_allow_html=True)
            rid = r["_id"]
            b.checkbox("読んだ", value=bool(n.get("read")), key=f"fb_read_{rid}",
                       on_change=lambda rid=rid: _save_note(ctx, rid, read=st.session_state[f"fb_read_{rid}"]))
            b.checkbox("対応した", value=bool(n.get("done")), key=f"fb_done_{rid}",
                       on_change=lambda rid=rid: _save_note(ctx, rid, done=st.session_state[f"fb_done_{rid}"]))
    if ss.get("fb_note_error"):
        st.error(ss.pop("fb_note_error"))


def _translate(ctx, comments, notes):
    """日本語以外のご意見を、AIで日本語に訳して保存する（訳したものは次から読むだけ）"""
    todo = [r for r in comments if r.get("lang") != "ja" and not notes.get(r["_id"], {}).get("ja")]
    if not todo:
        return
    engine = getattr(ctx, "engine", None)
    if not engine:
        st.caption(f"日本語以外のご意見が {len(todo)} 件あります（AIの設定が無いため、訳していません）。")
        return
    batch = todo[:TRANSLATE_AT_ONCE]
    with st.spinner(f"ご意見を日本語に訳しています（{len(batch)} 件）…"):
        for r in batch:
            try:
                ja = T.ask_text(engine, "次の文は観光案内アプリへの利用者の意見です。自然な日本語に訳してください。"
                                        "訳文だけを返してください。\n\n" + str(r.get("comment")), 400).strip()
            except Exception as e:
                st.caption(f"訳せませんでした（{escape(str(e)[:80])}）")
                return
            if ja:
                _save_note(ctx, r["_id"], ja=ja)
    if len(todo) > len(batch):
        st.caption(f"あと {len(todo) - len(batch)} 件は、次に開いたときに訳します。")


# ---------------------------------------------------------------- 設定
def _settings_tab(ctx):
    ss = st.session_state
    book = getattr(ctx, "book", None)
    if book is None:
        st.caption("質問回答集を読めないため、設定は変えられません。")
        return
    rates = book.feedback_rates()
    st.caption("回答のあとに評価欄（👍👎）を出す割合です。案内所ごとに決められます。"
               "0% なら出しません。100% なら毎回出します。"
               "保存したあと「案内アプリへ反映する」を押すと、端末に届きます。")
    flash = ss.pop("fb_rate_flash", None)
    if flash:
        st.success(flash)
    cols = st.columns(max(1, len(rates)))
    new = {}
    for col, (place, value) in zip(cols, rates.items()):
        new[place] = col.number_input(f"{place}（%）", min_value=0, max_value=100, step=10, value=int(value),
                                      key=f"fb_rate_{place}")
    if st.button("この割合で保存", type="primary", key="fb_rate_save", disabled=new == rates):
        try:
            ctx.save_book(lambda fresh: fresh.set_feedback_rates(new), "評価欄を出す割合を変更（管理画面より）")
            ss.fb_rate_flash = "保存しました。「案内アプリへ反映する」で端末に届きます。"
            st.rerun()
        except Exception as e:
            st.error(f"保存できませんでした: {e}")
