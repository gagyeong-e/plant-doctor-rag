"""Streamlit '초록 주치의' 1차 화면.

구현 범위: F2009 식물별 대화 / F2010 문진 객관식+서술형 초안 / F2012 안내
          F2003·F2004·F2006~F2008 통합 LangGraph 호출.
추후: F2011 조건 기반 자연어 식물 탐색, 신규 문서 선별 후 색인.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlparse

import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
load_dotenv(ROOT / ".env")

st.set_page_config(page_title="초록 주치의 | 반려식물 상담", page_icon="🌱", layout="centered")
st.title("🌱 초록 주치의")
st.caption("내 반려식물이 보내는 신호, 근거를 확인하며 함께 살펴봐요.")
st.info("식물 관리 정보 안내 서비스입니다. 사진·실물 검사가 없어 병해충이나 원인을 확정 진단하지 않아요.")


@st.cache_data(show_spinner=False)
def load_plants():
    path = DATA / "plants.json"
    if not path.is_file():
        raise FileNotFoundError("data/plants.json이 없습니다. 수집 스크립트를 먼저 실행하세요.")
    items = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(items, list) or not items:
        raise ValueError("식물 목록이 비어 있습니다.")
    return sorted(items, key=lambda p: (str(p.get("name", "")), str(p.get("plant_id", ""))))


@st.cache_resource(show_spinner=False)
def get_graph():
    from rag_core.consult_graph import build_consult_graph
    return build_consult_graph()


def source_url_valid(url: str) -> bool:
    try:
        u = urlparse(str(url))
        return (u.scheme == "https" and
                u.hostname in {"www.nongsaro.go.kr", "nongsaro.go.kr", "ko.wikipedia.org"})
    except Exception:
        return False


def show_message(message: dict):
    with st.chat_message(message["role"]):
        st.markdown(message["text"])
        sources = message.get("sources") or []
        if sources:
            with st.expander(f"📚 실제 인용한 근거 {len(sources)}건"):
                for e in sources:
                    st.markdown(f"**[근거 {e['number']}] {e['title']}** — {e.get('type', '문서')}")
                    url = str(e.get("source_url", ""))
                    if source_url_valid(url):
                        st.markdown(f"[원문 보기]({url})")
                    else:
                        st.caption("표시 가능한 원문 링크 없음")
        check = message.get("citation_check")
        if check and message["role"] == "assistant":
            st.caption(f"근거 번호 확인: {check}")
        questions = message.get("clarifying_questions") or []
        if questions:
            st.markdown("**추가로 확인하면 좋은 내용**")
            for q in questions[:2]:
                st.markdown(f"- {q}")


def ask(plant_id: str, question: str):
    histories = st.session_state.histories
    histories.setdefault(plant_id, [])
    histories[plant_id].append({"role": "user", "text": question})
    try:
        if not os.getenv("GMS_KEY", "").strip():
            raise ValueError("GMS 인증키가 설정되지 않았습니다.")
        with st.spinner("식물 관리 자료를 찾고 근거 기반 답변을 만드는 중입니다..."):
            graph = get_graph()
            result = graph.invoke({"plant_id": plant_id, "question": question})
        questions = result.get("query_extraction", {}).get("clarifying_questions", [])
        histories[plant_id].append({
            "role": "assistant", "text": result.get("answer", "답변이 없습니다."),
            "sources": result.get("used_sources", []),
            "citation_check": result.get("citation_check", "미확인"),
            "clarifying_questions": questions,
        })
        st.session_state.latest_debug = {
            "plant_id": plant_id,
            "query_cache_hit": result.get("query_cache_hit", False),
            "selection_cache_hit": result.get("selection_cache_hit", False),
            "candidate_count": result.get("document_selection", {}).get("candidate_count", 0),
            "selected_count": result.get("document_selection", {}).get("selected_count", 0),
            "evidence_count": len(result.get("evidence", [])),
        }
        st.rerun()
    except Exception as exc:
        # 전체 오류 내용·API 키·프롬프트·추적 정보는 사용자 화면에 표시하지 않는다.
        histories[plant_id].pop()
        reason = type(exc).__name__
        if reason in ("FileNotFoundError", "LookupError"):
            st.error("필요한 식물 자료나 색인이 없습니다. data/ 및 chroma_db/를 확인해 주세요.")
        elif reason == "ValueError" and not os.getenv("GMS_KEY", "").strip():
            st.error(".env에 GMS_KEY가 없습니다.")
        else:
            st.error("상담 처리에 문제가 생겼습니다. GMS 연결과 색인 상태를 확인해 주세요. "
                     f"(오류 유형: {reason})")


try:
    plants = load_plants()
except Exception:
    st.error("식물 목록 파일을 읽지 못했습니다. data/plants.json을 확인해 주세요.")
    st.stop()

if not (ROOT / "chroma_db").is_dir():
    st.error("ChromaDB 색인 폴더가 없습니다. 먼저 색인을 만들어 주세요.")
    st.stop()

if not os.getenv("GMS_KEY", "").strip():
    st.warning(".env에 GMS_KEY를 설정해야 실제 상담이 가능합니다.")

plant_map = {str(p["plant_id"]): p for p in plants}
if "histories" not in st.session_state:
    st.session_state.histories = {}
if "checkup_context" not in st.session_state:
    st.session_state.checkup_context = {}

with st.sidebar:
    st.header("🪴 내 식물")
    selected_id = st.selectbox(
        "상담할 식물 선택",
        options=list(plant_map),
        format_func=lambda pid: f"{plant_map[pid].get('name', '이름 없음')} ({pid})",
        index=(list(plant_map).index("12963") if "12963" in plant_map else 0),
    )
    st.caption(f"식물 데이터 {len(plants)}건 · 선택 식물별 대화를 따로 보관해요.")
    if st.button("이 식물 대화 초기화"):
        st.session_state.histories[selected_id] = []
        st.session_state.checkup_context.pop(selected_id, None)
        st.rerun()

name = str(plant_map[selected_id].get("name", selected_id))
st.subheader(f"🌿 {name} 상담")
checkup_tab, chat_tab = st.tabs(["🩺 상태 점검", "💬 자유 상담"])

with checkup_tab:
    st.write("증상과 환경을 선택하고, 필요한 내용을 자유롭게 추가해 주세요.")
    with st.form(f"checkup_form_{selected_id}", clear_on_submit=False):
        symptom = st.selectbox("어떤 증상이 있나요?", [
            "잎끝이 갈색으로 변해요", "잎이 노랗게 변해요", "잎이 시들거나 처져요",
            "잎이나 줄기에 반점이 생겨요", "벌레가 보여요", "성장이 느려요", "기타 / 잘 모르겠어요",
        ])
        method = st.radio("어떤 방식으로 키우나요?", ["흙 재배", "수경재배", "잘 모르겠어요"], horizontal=True)
        water = st.selectbox("주로 어떤 물을 주나요?", ["수돗물", "정수된 물", "빗물", "잘 모르겠어요", "기타"])
        extra = st.text_area("추가 설명 (선택)", placeholder="예: 2주 전부터 갈변했고 물은 일주일에 한 번 교체해요.", height=90)
        submit = st.form_submit_button("🔎 상태 점검하기", use_container_width=True)
    if submit:
        q = (f"{name}의 상태를 근거로 점검해줘.\n"
             f"증상: {symptom}\n재배 방식: {method}\n사용 물: {water}\n"
             f"추가 정보: {extra.strip() or '제공하지 않음'}\n"
             "가능한 원인, 집에서 확인할 사항, 근거가 있는 관리 행동을 구분해 답하고, "
             "정보가 부족하면 확정하지 말아줘.")
        st.session_state.checkup_context[selected_id] = q
        ask(selected_id, q)

with chat_tab:
    st.caption("식물 정보, 물주기, 증상 관련 질문을 자유롭게 할 수 있어요.")

st.divider()
for msg in st.session_state.histories.get(selected_id, []):
    show_message(msg)

user_msg = st.chat_input(f"{name}에 대해 궁금한 점을 입력하세요")
if user_msg:
    ctx = st.session_state.checkup_context.get(selected_id)
    q = f"이전 상태 점검 정보:\n{ctx}\n\n새로운 질문 또는 추가 설명: {user_msg}" if ctx else user_msg
    ask(selected_id, q)

with st.expander("🔧 프로젝트 검증 정보"):
    st.caption("프롬프트 전문이나 인증키는 표시하지 않습니다.")
    info = st.session_state.get("latest_debug")
    if info and info.get("plant_id") == selected_id:
        st.json(info)
    else:
        st.caption("상담 후 검색어 추출·문서 선별 캐시 상태를 확인할 수 있어요.")

st.caption("자료 출처: 농촌진흥청 농사로 식물 관리 API. 위키백과 후보 2건은 아직 색인되지 않았습니다.")
