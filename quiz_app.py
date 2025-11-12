import os
import random
from dataclasses import dataclass
from typing import List

import pandas as pd
import streamlit as st

# ---------------------------
# モデル
# ---------------------------
@dataclass
class Q:
    question: str
    options: List[str]
    answer_idx: int
    explanation: str
    level: str
    subject: str
    qid: str
    tags: List[str]
    qtype: str = "MCQ"          # "OX" or "MCQ"
    is_true: bool | None = None # OX用

# ---------------------------
# CSV 読み込み（日本語ヘッダ対応・OX/MCQ混在・xlsx対応）
# ---------------------------
@st.cache_data(show_spinner=False)
def load_questions_csv(path: str) -> List[Q]:
    if not os.path.exists(path):
        raise FileNotFoundError(f"CSVが見つかりません: {path}")

    # 読み込み
    if path.lower().endswith((".xls", ".xlsx")):
        df = pd.read_excel(path)
    else:
        try:
            df = pd.read_csv(path, encoding="utf-8-sig")
        except Exception:
            df = pd.read_csv(path)

    # 列名正規化
    df.columns = [str(c).strip() for c in df.columns]

    # よくある日本語→英語キーへ緩やかに吸収
    rename_map = {}
    # 本文
    for cand in ["問題文", "本文", "設問"]:
        if cand in df.columns:
            rename_map[cand] = "statement"
            break
    # 解説
    if "解説" in df.columns:
        rename_map["解説"] = "explanation"
    # 章→subject、節→level
    if "章" in df.columns and "subject" not in df.columns:
        rename_map["章"] = "subject"
    if "節" in df.columns and "level" not in df.columns:
        rename_map["節"] = "level"

    if rename_map:
        df = df.rename(columns=rename_map)

    bank: List[Q] = []

    def parse_bool(v: str) -> bool:
        s = str(v).strip().lower()
        truthy = {"true","t","1","yes","y","正","○","◯","はい","真"}
        falsy  = {"false","f","0","no","n","誤","×","いいえ","偽"}
        if s in truthy:
            return True
        if s in falsy:
            return False
        # デフォルトはFalse（未指定は誤り扱い）
        return False

    for idx, r in df.iterrows():
        qtype = str(r.get("qtype", "MCQ")).strip().upper()

        # ---------- OX ----------
        if qtype == "OX":
            # 本文の候補（日本語ヘッダもOK）
            statement = (
                str(r.get("statement", "")).strip()
                or str(r.get("Q1", "")).strip()
                or str(r.get("question", "")).strip()
            )
            if not statement:
                # これが無いと問題として成立しない
                continue

            is_true = parse_bool(r.get("is_true", ""))
            options = ["正しい", "誤り"]
            answer_idx = 0 if is_true else 1

            exp = str(r.get("explanation", "")).strip()
            tags = [s.strip() for s in str(r.get("tags", "")).split(";") if s.strip()]

            subject = str(r.get("subject", "")).strip() or "法"
            level   = str(r.get("level", "")).strip() or str(r.get("節", "")).strip() or "基礎"
            qid     = str(r.get("id", "")).strip() or f"{subject}-{level}-{idx}"

            bank.append(Q(
                question=statement,
                options=options,
                answer_idx=answer_idx,
                explanation=exp,
                level=level,
                subject=subject,
                qid=qid,
                tags=tags,
                qtype="OX",
                is_true=is_true
            ))
            continue

        # ---------- MCQ ----------
        required = ["id","subject","level","question",
                    "option1","option2","option3","option4",
                    "answer_idx","explanation","tags"]
        # 日本語ヘッダのフォールバック（最低限 question を用意）
        if "question" not in df.columns and "statement" in df.columns:
            df = df.rename(columns={"statement": "question"})

        if any(c not in df.columns for c in required):
            # OX専用CSVでも動くようにスキップ
            continue

        fields = [r.get("question"), r.get("option1"), r.get("option2"),
                  r.get("option3"), r.get("option4"), r.get("explanation")]
        if any(pd.isna(x) or str(x).strip()=="" for x in fields):
            continue

        # 0–3 / 1–4 どちらも許容
        try:
            ans_raw = int(str(r.get("answer_idx", "")).strip())
        except Exception:
            continue
        if 1 <= ans_raw <= 4:
            ans = ans_raw - 1
        elif 0 <= ans_raw <= 3:
            ans = ans_raw
        else:
            continue

        tags = [s.strip() for s in str(r.get("tags", "")).split(";") if s.strip()]
        bank.append(Q(
            question=str(r["question"]),
            options=[str(r["option1"]), str(r["option2"]), str(r["option3"]), str(r["option4"])],
            answer_idx=ans,
            explanation=str(r["explanation"]),
            level=str(r["level"]),
            subject=str(r["subject"]),
            qid=str(r["id"]),
            tags=tags,
            qtype="MCQ"
        ))

    if not bank:
        raise ValueError("有効な問題が0件です。CSV（OX/MCQ）の列名や値を確認してください。")
    return bank

# ---------------------------
# 出題セット作成
# ---------------------------
def build_subset():
    # 絞り込み
    pool = [q for q in BANK
            if (st.session_state.subject == "すべて" or q.subject == st.session_state.subject)
            and (st.session_state.level == "すべて" or q.level == st.session_state.level)]

    # 学習モード × 法/法令 は OX を優先
    if st.session_state.mode == "学習" and st.session_state.subject in ("法令", "法"):
        ox_only = [q for q in pool if q.qtype == "OX"]
        pool = ox_only or pool

    if not pool:
        st.session_state.subset = []
        return

    random.shuffle(pool)
    n = min(st.session_state.nq, len(pool))
    st.session_state.subset = pool[:n]
    st.session_state.idx = 0
    st.session_state.answers = [None] * n
    st.session_state.score = 0
    st.session_state.started = True
    st.session_state.locked = False

# ---------------------------
# UI 初期設定
# ---------------------------
st.set_page_config(page_title="乙種化学 学習アプリ", page_icon="🧪", layout="centered")
st.title("🧪 乙種化学 学習アプリ（法令 OX対応）")

# セッション状態
def init_state():
    ss = st.session_state
    ss.setdefault("started", False)
    ss.setdefault("mode", "学習")       # 学習 / 試験
    ss.setdefault("subject", "法")      # デフォルト：CSVの「章」に合わせて"法"
    ss.setdefault("level", "すべて")
    ss.setdefault("nq", 10)
    ss.setdefault("subset", [])
    ss.setdefault("idx", 0)
    ss.setdefault("answers", [])
    ss.setdefault("score", 0)
    ss.setdefault("locked", False)

init_state()

# CSV読み込み
try:
    BANK = load_questions_csv("questions.csv")
    st.caption(f"問題CSV読み込み：{len(BANK)}問")
except Exception as e:
    st.error("問題CSVの読み込みに失敗しました。ファイル・中身をご確認ください。")
    st.code(str(e))
    st.stop()

SUBJECTS = ["すべて"] + sorted(list({q.subject for q in BANK}))
LEVELS   = ["すべて"] + sorted(list({q.level   for q in BANK}))

# ---------------------------
# サイドバー
# ---------------------------
with st.sidebar:
    st.header("設定")
    st.session_state.mode    = st.radio("モード", ["学習","試験"], horizontal=True, index=0)
    st.session_state.subject = st.selectbox("科目（章）", SUBJECTS,
                                            index=SUBJECTS.index(st.session_state.subject) if st.session_state.subject in SUBJECTS else 0)
    st.session_state.level   = st.selectbox("難易度（節）", LEVELS,
                                            index=LEVELS.index(st.session_state.level) if st.session_state.level in LEVELS else 0)

    # フィルタ後の件数
    pool_len = len([q for q in BANK
                    if (st.session_state.subject == "すべて" or q.subject == st.session_state.subject)
                    and (st.session_state.level == "すべて" or q.level == st.session_state.level)])
    if pool_len == 0:
        st.warning("現在の条件に該当する問題がありません。科目・難易度を変更してください。")
    else:
        st.session_state.nq = st.slider("出題数", 1, pool_len, min(10, pool_len))

    if st.button("開始 / 更新", type="primary"):
        build_subset()
        st.rerun()

# ---------------------------
# 出題・採点
# ---------------------------
if not st.session_state.started:
    st.info("サイドバーで条件を選び「開始 / 更新」を押してください。")
    st.stop()

subset = st.session_state.subset
N = len(subset)
i = st.session_state.idx

# ✅ 先に結果ページへ（i == N の瞬間に q を触らない）
if i >= N:
    st.subheader("📊 結果")
    rate = round(st.session_state.score / N * 100, 1) if N > 0 else 0.0
    st.success(f"スコア：{st.session_state.score} / {N}（正答率 {rate}%）")

    colr1, colr2 = st.columns(2)
    with colr1:
        if st.button("もう一度同じ条件で", type="primary"):
            build_subset()
            st.rerun()
    with colr2:
        if st.button("設定に戻る（リセット）"):
            for k in ["started", "subset", "idx", "answers", "score", "locked"]:
                if k in st.session_state:
                    del st.session_state[k]
            init_state()
            st.rerun()
    st.stop()

if N == 0:
    st.error("出題できる問題がありません。設定を変更して再度お試しください。")
    st.stop()

st.progress(i / N)
st.caption(f"進捗: {i}/{N}｜スコア: {st.session_state.score}/{N}")

q = subset[i]
st.subheader(f"Q{i+1}. {q.question}")

# ===== 未選択提出の防止（ダミー先頭案） =====
opts_to_show = q.options
show_dummy = (st.session_state.locked is False and st.session_state.answers[i] is None)
if show_dummy:
    opts_to_show = ["（選択してください）"] + q.options

# 既回答なら保持
default_idx = 0 if st.session_state.answers[i] is None else (
    st.session_state.answers[i] + (1 if show_dummy else 0)
)

choice = st.radio("選択肢", opts_to_show, index=default_idx, key=f"pick_{i}", disabled=st.session_state.locked)

col1, col2 = st.columns(2)
with col1:
    if st.button("提出", disabled=st.session_state.locked):
        if show_dummy and choice == "（選択してください）":
            st.warning("選択肢を選んでください。")
            st.stop()

        chosen_idx = opts_to_show.index(choice) - (1 if show_dummy else 0)
        st.session_state.answers[i] = chosen_idx
        st.session_state.locked = True

        if chosen_idx == q.answer_idx:
            st.success("✅ 正解！")
            st.session_state.score += 1
        else:
            st.error(f"❌ 不正解… 正解は「{q.options[q.answer_idx]}」")

        st.info(q.explanation)

with col2:
    next_label = "次へ" if i < N-1 else "結果へ"
    if st.button(next_label, disabled=not st.session_state.locked):
        st.session_state.idx += 1
        st.session_state.locked = False
        st.rerun()
