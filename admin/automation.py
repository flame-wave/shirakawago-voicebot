"""「自動化しやすい順」の点数と、「回答集に足すと自動で答えられる候補」。

自動化しやすい質問 ＝ よく聞かれて、決まった答えで足りる質問。
登録されている質問ごとに、次の5つから 0〜100 点を付ける（重みは WEIGHTS）。

  よく聞かれる   … 聞かれた回数（いちばん多い質問を1とした割合。回数の差が大きいので平方根でならす）
  役に立っている … 👍の割合（押された数が少ないうちは 50% 寄りにする）
  訳がそろっている … 6言語のうち訳がある割合
  答えが短い     … 読み上げてすぐ伝わる長さか（120字までは満点、400字で0）
  答えが変わりにくい … 季節・催し・緊急の分類や、案内の期間が決まっているものは低め

「回答集に足す候補」は、AIが答えた質問と答えられなかった質問を、言葉をならして（matcher.normalize）
まとめ、多い順に並べたもの。よく聞かれるものほど、回答集に入れると決まった答えをすぐ返せる。
"""
import math
from collections import Counter

import matcher

WEIGHTS = {"demand": 0.40, "good": 0.25, "langs": 0.15, "short": 0.10, "stable": 0.10}
UNSTABLE_CATEGORIES = {"season", "event", "emergency"}


def item_stats(rows, feedback_rows):
    """回答IDごとの、聞かれた回数と👍👎。({id: 回数}, {id: [👍, 👎]})"""
    asked = Counter(str(r.get("faq_id")) for r in rows
                    if r.get("faq_id") and str(r.get("source") or "faq") == "faq"
                    and not str(r.get("faq_id")).startswith("talk:"))
    votes = {}
    for r in feedback_rows:
        if r.get("origin") == "button" or r.get("source") != "faq" or not r.get("faq_id"):
            continue
        v = votes.setdefault(str(r["faq_id"]), [0, 0])
        if r.get("rating") == "good":
            v[0] += 1
        elif r.get("rating") == "bad":
            v[1] += 1
    return asked, votes


def score(item, langs_ratio, asked, votes, most):
    """1つの質問の点数（0〜100）と内訳。langs_ratio は訳がそろっている割合（0〜1）。"""
    n = asked.get(item["id"], 0)
    good, bad = votes.get(item["id"], [0, 0])
    parts = {
        "demand": math.sqrt(n / most) if most else 0.0,
        "good": (good + 1) / (good + bad + 2),
        "langs": max(0.0, min(1.0, langs_ratio)),
        "short": max(0.0, min(1.0, (400 - len(item.get("answer") or "")) / 280)),
        "stable": 0.4 if (item.get("category") in UNSTABLE_CATEGORIES or item.get("show_until")) else 1.0,
    }
    total = round(100 * sum(WEIGHTS[k] * v for k, v in parts.items()))
    return total, {"asked": n, "good": good, "bad": bad, **parts}


def ranking(items, langs_ratio_of, rows, feedback_rows):
    """{回答ID: (点数, 内訳)}。langs_ratio_of(回答ID) は訳がそろっている割合（0〜1）。"""
    asked, votes = item_stats(rows, feedback_rows)
    most = max(asked.values(), default=0)
    return {it["id"]: score(it, langs_ratio_of(it["id"]), asked, votes, most) for it in items}


def candidates(rows, limit=30):
    """回答集に足すと自動で答えられる候補。[(代表の言葉, 回数, {答え方: 回数}, {案内所}), …] 多い順"""
    groups = {}
    for r in rows:
        source = str(r.get("source") or "none")
        if source not in ("ai", "none"):
            continue
        text = str(r.get("recognized") or "").strip()
        key = matcher.normalize(text)
        if not key:
            continue
        g = groups.setdefault(key, {"texts": Counter(), "sources": Counter(), "places": set()})
        g["texts"][text] += 1
        g["sources"][source] += 1
        g["places"].add(str(r.get("client") or "不明"))
    out = [(g["texts"].most_common(1)[0][0], sum(g["texts"].values()), dict(g["sources"]), g["places"])
           for g in groups.values()]
    out.sort(key=lambda x: (-x[1], x[0]))
    return out[:limit]
