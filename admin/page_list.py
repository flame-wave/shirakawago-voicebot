"""「登録されている質問」画面。

登録してある質問を表で見て、直したいものを開く画面。
「質問を追加・修正する」画面の、修正するときの入口でもある。

  ・項目名（回答の書き出し）を押すと、その質問が「修正」で開く
  ・状態はバッジで出す（案内中／期間外／案内に出さない／未反映）
  ・削除はしない。「案内から外す」で案内に出さないようにする
    （行を残しておけば、いつ何を案内していたかが分かり、あとで戻せる）
"""
from datetime import date
from html import escape

import streamlit as st

import faq_translate as T
import matcher
import ui
from faq_store import VALID_CATEGORIES

COMMON = "共通"
PER_PAGE = 25
# 表の列の幅（見出しと各行で同じ比にしないと、列がずれる）
WIDTHS = [3.6, 1.4, 1.2, 1.9, 0.7, 1.1, 1.8]
HEADS = ["項目名", "設置場所", "分類", "状態", "翻訳", "最終更新", ""]
AUTO_SORT = "自動化しやすい順"
SORTS = ["最終更新が新しい順", "登録した順", "設置場所ごと", "分類ごと", AUTO_SORT]
STATES = ["すべて", "案内中", "期間外", "案内に出さない"]


def _place_label(place, n_places):
    if (place or COMMON) == COMMON:
        return "両方の案内所" if n_places == 2 else "すべての案内所"
    return f"{place}だけ"


def _state(item, today):
    """(状態の名前, バッジの文字, 種類)"""
    if not item["enabled"]:
        return "案内に出さない", "案内に出さない", "mute"
    f, u = item["show_from"][:10], item["show_until"][:10]
    if (f and today < f) or (u and today > u):
        fmt = lambda d: f"{int(d[5:7])}/{int(d[8:10])}" if d else "…"
        return "期間外", f"期間外 {fmt(f)}〜{fmt(u)}", "info"
    return "案内中", "案内中", "ok"


def _head(answer, n=34):
    text = (answer or "").replace("\n", " ").strip()
    return (text[:n] + "…") if len(text) > n else (text or "（回答なし）")


def _updated(value):
    """最終更新を短く（10/07 14:20）。記録が無ければ —。"""
    if not value or len(value) < 16:
        return "—"
    return f"{value[5:7]}/{value[8:10]} {value[11:16]}"


def render(ctx):
    ss = st.session_state
    book, items, done = ctx.book, ctx.items, ctx.done
    public = getattr(ctx, "public", False)   # 閲覧だけ（直す・外すのボタンを出さない）
    today = date.today().isoformat()

    places = sorted({i["place"] or COMMON for i in items} - {COMMON})
    n_places = len(places)
    pending = {c.get("id") for c in (ctx.unpublished() or []) if c.get("id")}

    ui.page_header("登録されている質問",
                   "案内端末が答えられる質問と回答の一覧です。" if public
                   else "項目名を押すと、その質問を開いて直せます。")

    # ---- 知らせ（案内から外した・戻したあと）
    flash = ss.pop("l_flash", None)
    if flash:
        ui.notice(flash, kind="ok", key="l-flash")

    c1, c2 = st.columns([4, 1.4], vertical_alignment="center")
    c1.markdown(" ".join([
        ui.badge(f"登録 {len(items)} 件", "mute"),
        ui.badge(f"案内中 {sum(1 for i in items if _state(i, today)[0] == '案内中')} 件", "ok"),
        ui.badge(f"未反映 {len(pending & {i['id'] for i in items})} 件", "warn")
        if pending else "",
    ]), unsafe_allow_html=True)
    if not public and c2.button("＋ 質問を追加する", type="primary", use_container_width=True):
        st.switch_page(ctx.add_page)

    # ---- 絞り込み
    with ui.card("filter"):
        ui.field_label("キーワード", "回答や聞き方に入っている言葉で探します。")
        word = st.text_input("キーワード", key="l_word", placeholder="例：トイレ　バス",
                             label_visibility="collapsed")
        c1, c2, c3, c4 = st.columns(4)
        place_opts = ["すべて", COMMON] + places
        with c1:
            ui.field_label("設置場所")
            place = st.selectbox("設置場所", place_opts, key="l_place",
                                 format_func=lambda p: p if p == "すべて"
                                 else _place_label(p, n_places),
                                 label_visibility="collapsed")
        with c2:
            ui.field_label("分類")
            cat = st.selectbox("分類", ["すべて"] + list(VALID_CATEGORIES), key="l_cat",
                               format_func=lambda c: c if c == "すべて"
                               else VALID_CATEGORIES[c],
                               label_visibility="collapsed")
        with c3:
            ui.field_label("状態")
            state = st.selectbox("状態", STATES, key="l_state",
                                 label_visibility="collapsed")
        with c4:
            ui.field_label("並び順")
            sort = st.selectbox("並び順", SORTS, key="l_sort",
                                label_visibility="collapsed")
        c1, c2, _ = st.columns([1.4, 1.4, 2])
        lack = c1.checkbox("翻訳が足りないもの", key="l_lack")
        unpub = c2.checkbox("未反映のもの", key="l_unpub")

    # ---- 当てはまるものを選ぶ
    words = [matcher.normalize(w) for w in (word or "").replace("　", " ").split()
             if matcher.normalize(w)]
    shown = []
    for order, it in enumerate(items):
        if place != "すべて" and (it["place"] or COMMON) != place:
            continue
        if cat != "すべて" and it["category"] != cat:
            continue
        st_name = _state(it, today)[0]
        if state != "すべて" and st_name != state:
            continue
        n_tr = len(done.get(it["id"], set()) & set(T.LANGS))
        if lack and n_tr >= len(T.LANGS):
            continue
        if unpub and it["id"] not in pending:
            continue
        if words:
            hay = matcher.normalize(it["answer"] + " ".join(it["questions"]) + it["id"])
            if not all(w in hay for w in words):
                continue
        shown.append((order, it, n_tr))

    if sort == "最終更新が新しい順":
        # 記録の無いもの（管理画面でまだ保存していないもの）は、登録した順で後ろに
        dated = [x for x in shown if x[1]["updated"]]
        rest = [x for x in shown if not x[1]["updated"]]
        shown = sorted(dated, key=lambda x: x[1]["updated"], reverse=True) + rest
    elif sort == "設置場所ごと":
        shown.sort(key=lambda x: ((x[1]["place"] or COMMON) != COMMON, x[1]["place"], x[0]))
    elif sort == "分類ごと":
        keys = list(VALID_CATEGORIES)
        shown.sort(key=lambda x: (keys.index(x[1]["category"])
                                  if x[1]["category"] in keys else 99, x[0]))
    scores = {}
    if sort == AUTO_SORT:
        scores = _auto_scores(ctx, items, done)
        shown.sort(key=lambda x: (-scores.get(x[1]["id"], (0,))[0], x[0]))

    # 絞り込みを変えたら1ページ目に戻す
    sig = (word, place, cat, state, sort, lack, unpub)
    if ss.get("l_sig") != sig:
        ss.l_sig, ss.l_page = sig, 0
    pages = max(1, (len(shown) + PER_PAGE - 1) // PER_PAGE)
    ss.l_page = min(ss.get("l_page", 0), pages - 1)
    part = shown[ss.l_page * PER_PAGE:(ss.l_page + 1) * PER_PAGE]

    st.caption(f"{len(items)} 件のうち {len(shown)} 件を表示しています。")
    if sort == AUTO_SORT:
        _auto_note(ctx, public)
    _downloads(ctx, [it for _, it, _ in shown], n_places, today, public)
    if not shown:
        ui.notice("当てはまる質問がありません。絞り込みを変えてください。", kind="info",
                  key="l-empty")
        return

    # ---- 表
    with ui.card("table"):
        cols = st.columns(WIDTHS)
        for c, h in zip(cols, HEADS):
            c.markdown(f'<div class="ui-thead">{h}</div>', unsafe_allow_html=True)

        for order, it, n_tr in part:
            fid = it["id"]
            st_name, st_text, st_kind = _state(it, today)
            with ui.keyed_box(f"ui-trow-{fid}"):
                c = st.columns(WIDTHS, vertical_alignment="center")
                # 項目名を押すと「修正」で開く（閲覧だけのときは、回答の全文を開いて読む）
                if public:
                    with c[0].expander(_head(it["answer"])):
                        st.markdown(escape(it["answer"]).replace("\n", "<br>"), unsafe_allow_html=True)
                elif c[0].button(_head(it["answer"]), key=f"l_open_{fid}", type="tertiary",
                                 help="押すと、この質問を開いて直せます"):
                    st.switch_page(ctx.add_page, query_params={"id": fid})
                qs = "　".join(" ＋ ".join(q.split()) for q in it["questions"][:3])
                c[0].markdown(f'<div class="ui-tsub">{escape(qs)}</div>',
                              unsafe_allow_html=True)
                if fid in scores:
                    c[0].markdown(_score_line(*scores[fid]), unsafe_allow_html=True)
                c[1].markdown(f'<div class="ui-tcell">{escape(_place_label(it["place"], n_places))}</div>',
                              unsafe_allow_html=True)
                c[2].markdown(f'<div class="ui-tcell">{escape(VALID_CATEGORIES.get(it["category"], "その他"))}</div>',
                              unsafe_allow_html=True)
                badges = ui.badge(st_text, st_kind)
                if fid in pending:
                    badges += " " + ui.badge("未反映", "warn")
                c[3].markdown(f'<div class="ui-tbadges">{badges}</div>', unsafe_allow_html=True)
                full = n_tr >= len(T.LANGS)
                c[4].markdown(f'<div class="ui-tcell {"" if full else "warn"}">'
                              f'{n_tr}/{len(T.LANGS)}</div>', unsafe_allow_html=True)
                c[5].markdown(f'<div class="ui-tcell sub">{_updated(it["updated"])}</div>',
                              unsafe_allow_html=True)
                if not public:
                    _action(ctx, c[6], it, st_name)

    # ---- ページ送り
    if pages > 1:
        c1, c2, c3 = st.columns([1, 2, 1], vertical_alignment="center")
        if c1.button("← 前へ", disabled=ss.l_page == 0, use_container_width=True):
            ss.l_page -= 1
            st.rerun()
        c2.markdown(f'<div style="text-align:center">{ss.l_page + 1} / {pages} ページ</div>',
                    unsafe_allow_html=True)
        if c3.button("次へ →", disabled=ss.l_page >= pages - 1, use_container_width=True):
            ss.l_page += 1
            st.rerun()


def _downloads(ctx, shown, n_places, today, public=False):
    """表示している質問を、Excel・CSVで保存する（会議の資料・確かめ用）。

    絞り込みをしていればその分だけ、していなければすべてを書き出す。
    質問回答集そのもの（faq_master.xlsx）も、そのまま保存できるようにしておく。
    """
    import exports
    with st.expander(f"表示している {len(shown)} 件を書き出す（Excel・CSV）"):
        st.caption("絞り込みをしていれば、その分だけを書き出します。"
                   "聞き方・回答・各言語の訳・翻訳の状態・案内の期間などを1行に並べます。")
        if not shown:
            st.caption("書き出すものがありません。")
            return
        frame = exports.questions_frame(
            ctx.book, shown, lambda it: _state(it, today)[0],
            lambda p: _place_label(p, n_places), VALID_CATEGORIES)
        stamp = date.today().strftime("%Y%m%d")
        c1, c2, c3 = st.columns(3)
        c1.download_button("Excel で保存", exports.to_excel({"質問の一覧": frame}),
                           file_name=f"質問の一覧_{stamp}.xlsx", use_container_width=True,
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        c2.download_button("CSV で保存", exports.to_csv(frame),
                           file_name=f"質問の一覧_{stamp}.csv", mime="text/csv",
                           use_container_width=True)
        raw = st.session_state.get("raw")
        if raw and not public:   # Excel そのものには職員用のメモも入っているので、閲覧だけのときは出さない
            c3.download_button("質問回答集をそのまま保存", raw, file_name="faq_master.xlsx",
                               help="管理画面が編集している Excel（すべてのシート）をそのまま保存します",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               use_container_width=True)


def _action(ctx, col, item, state_name):
    """「案内から外す／案内に戻す」。押す前に確かめる（ポップアップの中で決める）。"""
    fid = item["id"]
    name = _head(item["answer"], 24)
    if item["enabled"]:
        with col.popover("案内から外す", use_container_width=True):
            st.markdown(f"**「{escape(name)}」を案内に出さないようにします。**")
            st.caption("削除ではありません。行は残るので、あとで「案内に戻す」で戻せます。"
                       "案内端末から消えるのは「案内アプリへ反映する」をしたときです。")
            if st.button("案内から外す", type="primary", key=f"l_hide_{fid}",
                         use_container_width=True):
                ctx.save_book(lambda fresh: fresh.set_enabled(fid, False),
                              f"案内から外す: {fid}（管理画面より）")
                st.session_state.l_flash = (f"「{name}」を案内から外しました。"
                                            "案内端末から消すには「案内アプリへ反映する」を押してください。")
                st.rerun()
    else:
        with col.popover("案内に戻す", use_container_width=True):
            st.markdown(f"**「{escape(name)}」を、また案内に出すようにします。**")
            st.caption("案内端末に出るのは「案内アプリへ反映する」をしたときです。")
            if st.button("案内に戻す", type="primary", key=f"l_show_{fid}",
                         use_container_width=True):
                ctx.save_book(lambda fresh: fresh.set_enabled(fid, True),
                              f"案内に戻す: {fid}（管理画面より）")
                st.session_state.l_flash = (f"「{name}」を案内に戻しました。"
                                            "案内端末に出すには「案内アプリへ反映する」を押してください。")
                st.rerun()


# ---------------------------------------------------------------- 自動化しやすい順
def _logs(ctx):
    """利用状況の記録（質問と評価）。読めなければ空。"""
    if not getattr(ctx, "log_url", None) or not getattr(ctx, "log_token", None):
        return [], []
    import page_stats
    rows = page_stats.load_rows(ctx.log_url, ctx.log_token)
    fb = page_stats.load_rows(ctx.log_url, ctx.log_token, kind="feedback")
    return rows, fb


def _auto_scores(ctx, items, done):
    import automation
    rows, fb = _logs(ctx)
    n = len(T.LANGS)
    return automation.ranking(items, lambda fid: len(done.get(fid, set()) & set(T.LANGS)) / n, rows, fb)


def _score_line(total, d):
    good = f"👍{d['good'] / (d['good'] + d['bad']):.0%}" if d["good"] + d["bad"] else "評価まだ"
    kind = "ok" if total >= 70 else "info" if total >= 45 else "mute"
    return (f'<div class="ui-tsub" style="white-space:normal">{ui.badge(f"自動化しやすさ {total}点", kind)}　'
            f'聞かれた {d["asked"]} 回・{good}・訳 {d["langs"]:.0%}'
            f'{"・答えが長め" if d["short"] < 0.5 else ""}{"・時期で変わる" if d["stable"] < 1 else ""}</div>')


def _auto_note(ctx, public=False):
    """点数の付け方と、回答集に足す候補（候補は観光客の言葉そのものなので、閲覧だけのときは出さない）。"""
    import automation
    rows, _ = _logs(ctx)
    with st.expander("「自動化しやすい順」の点数の付け方"):
        st.markdown("\n".join([
            "よく聞かれて、決まった答えで足りる質問ほど点数が高くなります（100点満点）。",
            "",
            "- **よく聞かれる**（40点）：利用状況の記録で、聞かれた回数が多いほど高い",
            "- **役に立っている**（25点）：👍の割合。評価が少ないうちは真ん中に寄せます",
            "- **訳がそろっている**（15点）：6言語のうち訳がある割合",
            "- **答えが短い**（10点）：120字までは満点、長いほど低い",
            "- **答えが変わりにくい**（10点）：季節・催し・緊急の分類や、案内の期間があるものは低め",
            "",
            "点数の低い、よく聞かれる質問は、訳を足したり答えを短くしたりすると、案内端末だけで答えやすくなります。",
        ]))
    cands = [] if public else automation.candidates(rows)
    if not cands:
        return
    with st.expander(f"回答集に足すと自動で答えられる候補（{len(cands)} 件）", expanded=False):
        st.caption("AIが答えた質問と、答えられなかった質問を、多い順に並べています。"
                   "回答集に入れると、AIを待たずに決まった答えをすぐ返せます。")
        for i, (text, n, sources, places) in enumerate(cands):
            how = "・".join(f"{name} {sources[k]}回" for k, name in (("ai", "AIが答えた"), ("none", "答えられず"))
                           if sources.get(k))
            a, b = st.columns([5, 1.6], vertical_alignment="center")
            a.markdown(f'<div class="ui-tcell"><b>{escape(text)}</b>　{n} 回</div>'
                       f'<div class="ui-tsub">{escape(how)}　{escape("・".join(sorted(places)))}</div>',
                       unsafe_allow_html=True)
            if b.button("回答集に足す", key=f"l_cand_{i}", use_container_width=True):
                st.switch_page(ctx.add_page, query_params={"q": text})
