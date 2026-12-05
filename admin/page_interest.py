"""「利用状況」の中の「観光客の関心」。

質問を分類（交通・食事・トイレのような施設…）ごとにまとめ、
案内所・言語・時間帯・週ごとに、何に関心が向いているかを見る。

- 質問回答集で答えた質問は、その回答の分類をそのまま使う。
- AIが答えた質問・答えられなかった質問は分類が無いので、職員がボタンを押したときだけ
  AIに同じ分類へ仕分けてもらう（押すたびに少し料金がかかるため、自動ではしない）。
  仕分けた結果は、この画面を開いている間だけ覚えておく。
"""
import json
from collections import Counter
from datetime import timedelta, timezone

import altair as alt
import pandas as pd
import streamlit as st

import faq_translate as T
import log_stats as L
import ui
from faq_store import VALID_CATEGORIES

JST = timezone(timedelta(hours=9))
UNKNOWN = "（まだ仕分けていない）"
TIME_BANDS = [(0, 10, "朝（〜10時）"), (10, 13, "昼前後（10〜13時）"), (13, 16, "午後（13〜16時）"),
              (16, 24, "夕方以降（16時〜）")]
LANG_NAMES = {"ja": "日本語", "en": "英語", "zh": "中国語", "ko": "韓国語", "es": "スペイン語", "fr": "フランス語"}
BRAND = "#2C5F2D"
MAX_CLASSIFY = 80   # 1回に仕分ける種類の上限（料金と待ち時間を抑える）


def topic_of(row, items_by_id, ai_topics):
    """記録1件の分類名。あいさつなどの会話は None（数えない）。"""
    fid = str(row.get("faq_id") or "")
    if fid.startswith("talk:"):
        return None
    if fid and str(row.get("source") or "faq") == "faq":
        it = items_by_id.get(fid)
        return VALID_CATEGORIES.get(it["category"], "その他") if it else "その他"
    text = str(row.get("recognized") or "").strip()
    if not text:
        return None
    return ai_topics.get(text, UNKNOWN)


def topic_rows(rows, items_by_id, ai_topics):
    """(記録, 分類名) の組。会話は除く。"""
    out = []
    for r in rows:
        t = topic_of(r, items_by_id, ai_topics)
        if t:
            out.append((r, t))
    return out


def share_table(pairs, key, names=None):
    """分類 × key（案内所・言語・時間帯）の割合の表。列ごとに、その中での割合。"""
    groups = {}
    for r, t in pairs:
        g = key(r)
        g = (names or {}).get(g, g)
        groups.setdefault(g, Counter())[t] += 1
    if not groups:
        return pd.DataFrame()
    topics = [t for t, _ in Counter(t for _, t in pairs).most_common()]
    cols = sorted(groups, key=lambda g: -sum(groups[g].values()))
    data = {g: [f"{groups[g][t] / sum(groups[g].values()):.0%}（{groups[g][t]}）" if groups[g][t] else "—"
                for t in topics] for g in cols}
    frame = pd.DataFrame(data, index=topics)
    frame.loc["質問の数"] = [str(sum(groups[g].values())) for g in cols]
    return frame.reset_index(names="分類")


def band_of(row):
    at = L._when(row)
    if not at:
        return "不明"
    h = at.astimezone(JST).hour
    return next(name for lo, hi, name in TIME_BANDS if lo <= h < hi)


def week_of(row):
    at = L._when(row)
    if not at:
        return "不明"
    d = at.astimezone(JST).date()
    return f"{d - timedelta(days=d.weekday()):%Y-%m-%d}の週"


def interest_frame(pairs):
    """分類ごとの数と割合（レポート用）"""
    c = Counter(t for _, t in pairs)
    total = sum(c.values()) or 1
    return pd.DataFrame([(t, n, f"{n / total:.0%}") for t, n in c.most_common()],
                        columns=["分類", "質問の数", "割合"])


def classify(engine, texts):
    """聞かれた言葉を、質問回答集と同じ分類に仕分けてもらう。{言葉: 分類名}"""
    names = list(VALID_CATEGORIES.values())
    prompt = (
        "白川郷の観光案内で、観光客が聞いた質問です。それぞれを次の分類のどれか1つに仕分けてください。\n"
        f"分類: {', '.join(names)}\n"
        "答えは JSON の配列だけで、質問と同じ順に分類名を並べてください（説明は不要）。\n"
        "質問（JSON）:\n" + json.dumps(texts, ensure_ascii=False))
    if engine and engine.get("kind") == "fake":   # 試し用（本物のキーが無い状態で画面の流れを確かめる）
        return {t: names[i % len(names)] for i, t in enumerate(texts)}
    reply = T.ask_text(engine, prompt, max_tokens=40 + 16 * len(texts))
    start, end = reply.find("["), reply.rfind("]")
    try:
        got = json.loads(reply[start:end + 1]) if start >= 0 else []
    except ValueError:
        got = []
    return {t: (g if g in names else "その他") for t, g in zip(texts, got)}


def render(ctx, rows, items_by_id):
    ss = st.session_state
    ai_topics = ss.setdefault("interest_topics", {})
    pairs = topic_rows(rows, items_by_id, ai_topics)
    with ui.card("stats-interest"):
        st.markdown("#### 観光客の関心")
        if not pairs:
            st.caption("この期間の質問はまだありません。")
            return
        st.caption("質問を、質問回答集の分類ごとにまとめています。質問回答集で答えた質問は回答の分類を、"
                   "AIが答えた質問・答えられなかった質問は、下のボタンでAIが仕分けた分類を使います。"
                   "あいさつなどの会話は数えていません。")
        counts = Counter(t for _, t in pairs)
        total = sum(counts.values())
        top = [(t, n) for t, n in counts.most_common() if t != UNKNOWN][:3]
        ui.tiles([(f"{i + 1}位", t, f"{n} 件（{n / total:.0%}）") for i, (t, n) in enumerate(top)]
                 + [("数えた質問", f"{total} 件", "会話を除く")])
        st.write("")

        pending = sorted({str(r.get("recognized") or "").strip() for r, t in pairs if t == UNKNOWN})
        if pending and not getattr(ctx, "public", False):
            c1, c2 = st.columns([4, 1.6], vertical_alignment="center")
            c1.caption(f"AIが答えた質問・答えられなかった質問のうち、{len(pending)} 種類がまだ分類されていません。"
                       f"ボタンを押すと、AIが分類します（1回に {MAX_CLASSIFY} 種類まで。少し料金がかかります）。")
            if c2.button("AIで分類する", key="interest_classify", use_container_width=True,
                         disabled=not ctx.engine):
                with st.spinner("分類しています…"):
                    try:
                        for i in range(0, min(len(pending), MAX_CLASSIFY), 40):
                            ai_topics.update(classify(ctx.engine, pending[i:i + 40]))
                    except Exception as e:
                        st.error(f"分類できませんでした（{e}）")
                st.rerun()

        data = pd.DataFrame([(t, n) for t, n in counts.most_common()], columns=["分類", "件数"])
        bars = alt.Chart(data).mark_bar(color=BRAND, cornerRadiusEnd=4, height=18).encode(
            y=alt.Y("分類:N", sort="-x", title=None, axis=alt.Axis(labelLimit=220, labelFontSize=13)),
            x=alt.X("件数:Q", title=None, axis=alt.Axis(grid=True, gridColor="#E6EAE3", tickMinStep=1)),
            tooltip=["分類", "件数"])
        chart = bars + bars.mark_text(align="left", dx=6, color="#1F2A1F", fontSize=13).encode(text="件数:Q")
        st.altair_chart(chart.properties(height=30 * len(data) + 10)
                        .configure_view(stroke=None, fill="#ffffff")
                        .configure(font="BIZ UDPGothic", background="#ffffff"),
                        use_container_width=True, theme=None)

        st.caption("下の表は、案内所・言語・時間帯・週ごとに「その中でどの分類が多いか」の割合です（かっこ内は件数）。")
        tabs = st.tabs(["案内所ごと", "言語ごと", "時間帯ごと", "週ごとの移り変わり"])
        tables = [
            share_table(pairs, lambda r: str(r.get("client") or "不明")),
            share_table(pairs, lambda r: str(r.get("lang") or "?"), LANG_NAMES),
            share_table(pairs, band_of),
            share_table(pairs, week_of),
        ]
        for tab, frame in zip(tabs, tables):
            with tab:
                if len(frame):
                    if tab is tabs[2]:   # 時間帯は時刻の順に
                        order = ["分類"] + [n for _, _, n in TIME_BANDS if n in frame.columns]
                        frame = frame[order]
                    if tab is tabs[3]:   # 週は古い順に
                        frame = frame[["分類"] + sorted(c for c in frame.columns if c != "分類")]
                    st.dataframe(frame, hide_index=True, use_container_width=True)
    st.write("")
