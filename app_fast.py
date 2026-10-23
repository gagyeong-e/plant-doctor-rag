"""Streamlit '초록 주치의' 속도 비교용 별도 화면.

구현 범위: F2009 식물별 대화 / F2010 문진 객관식+서술형 초안 / F2012 안내
          F2003·F2004·F2006~F2008 통합 LangGraph 호출.
추후: 신규 문서 선별 후 색인. F2011 자연어 식물 탐색은 별도 탭으로 구현.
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
    from rag_core.fast_consult_graph import build_fast_consult_graph
    return build_fast_consult_graph()


def source_url_valid(url: str) -> bool:
    try:
        u = urlparse(str(url))
        return (u.scheme == "https" and
                u.hostname in {
                    "www.nongsaro.go.kr", 
                    "nongsaro.go.kr", 
                    "ko.wikipedia.org",
                    "plants.ces.ncsu.edu",  # 새로 추가한 외부 출처
                    })
    except Exception:
        return False


def choose_plant_for_consult(plant_id: str):
    """Streamlit 위젯 state는 콜백 시점(새 실행 이전)에 변경해야 한다."""
    st.session_state["active_plant_id"] = plant_id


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
    """각 노드가 완료될 때 실제 진행 문구를 갱신한다.

    graph.stream(..., stream_mode="updates")는 노드 실행 완료 이벤트를 전달한다.
    답변 텍스트를 토큰 단위로 출력하는 기능은 아니다.
    """
    histories = st.session_state.histories
    histories.setdefault(plant_id, [])
    histories[plant_id].append({"role": "user", "text": question})

    loading_area = st.empty()
    try:
        if not os.getenv("GMS_KEY", "").strip():
            raise ValueError("GMS 인증키가 설정되지 않았습니다.")

        with loading_area.container():
            # 이미지는 프로젝트 assets 폴더에서 읽으며 외부 이미지 서비스에 의존하지 않음.
            loading_image = ROOT / "assets" / "plant_doctor_loading.png"
            if loading_image.is_file():
                left, center, right = st.columns([1, 3, 1])
                with center:
                    st.image(str(loading_image), use_container_width=True)

            st.markdown("""
            <div class="plant-loading-box">
                <div class="plant-loading-title">식물 상태를 살펴보고 있어요 <span class="plant-dots">●●●</span></div>
                <div class="plant-loading-subtitle">증상과 재배 환경을 함께 확인하고, 믿을 수 있는 자료를 바탕으로 답변을 준비할게요.</div>
            </div>
            <style>
                .plant-loading-box {text-align:center;padding:2px 8px 18px;}
                .plant-loading-title {font-size:1.34rem;font-weight:750;letter-spacing:-.5px;}
                .plant-loading-subtitle {font-size:.92rem;opacity:.72;margin-top:8px;line-height:1.7;}
                .plant-dots {display:inline-block;color:#54bd82;letter-spacing:2px;font-size:.62rem;
                             vertical-align:middle;animation:plant-breathe 1.6s ease-in-out infinite;}
                @keyframes plant-breathe {0%,100%{opacity:.25;transform:translateY(0)}
                                         50%{opacity:1;transform:translateY(-3px)}}
            </style>
            """, unsafe_allow_html=True)

            with st.status("🔎 관련 식물 자료를 확인하고 있어요", expanded=True) as status:
                progress_text = st.empty()
                progress_text.markdown(
                    "**1/2 · 자료 확인**  \n선택한 식물과 증상에 해당하는 근거를 찾고 있어요."
                )
                st.caption("처리 상황을 안내하는 화면이에요. 예상 남은 시간이나 임의의 진행률은 표시하지 않아요.")

                graph = get_graph()
                result = {"plant_id": plant_id, "question": question, "fast_mode": fast_mode, "optimize_generation": optimize_generation}
                seen_retrieve = False
                seen_generate = False

                # LangGraph가 노드를 완료한 시점에만 다음 단계로 변경한다.
                # 스트리밍은 '단계 진행 상황'이지 LLM 토큰 스트리밍은 아니다.
                for node_updates in graph.stream(result, stream_mode="updates"):
                    if not isinstance(node_updates, dict):
                        continue
                    for node_name, node_result in node_updates.items():
                        if not isinstance(node_result, dict):
                            continue
                        result.update(node_result)
                        if node_name == "retrieve":
                            seen_retrieve = True
                            status.update(label="✍️ 근거를 바탕으로 답변을 작성하고 있어요", state="running", expanded=True)
                            count = len(node_result.get("evidence", []))
                            progress_text.markdown(
                                f"**✓ 1/2 · 자료 확인 완료** — 근거 {count}건  \n"
                                "**2/2 · 답변 작성 및 출처 확인 중**  \n"
                                "답변이 완성되면 한 번에 보여드릴게요."
                            )
                        elif node_name == "generate":
                            seen_generate = True
                            progress_text.markdown(
                                "**✓ 1/2 · 자료 확인 완료**  \n"
                                "**✓ 2/2 · 답변 작성 및 출처 확인 완료**"
                            )
                            status.update(label="✅ 상담 답변을 정리했어요", state="complete", expanded=False)

                if not seen_retrieve or not seen_generate or not result.get("answer"):
                    raise RuntimeError("상담 그래프의 근거 검색 또는 답변 생성 결과가 누락되었습니다.")

        histories[plant_id].append({
            "role": "assistant", "text": result.get("answer", "답변이 없습니다."),
            "sources": result.get("used_sources", []),
            "citation_check": result.get("citation_check", "미확인"),
            "clarifying_questions": result.get("query_extraction", {}).get("clarifying_questions", []),
        })
        st.session_state.latest_debug = {
            "plant_id": plant_id,
            "mode": ("빠른 상담: F2003/4 생략" if result.get("fast_mode_used")
                     else "전체 검증: F2003/4 포함"),
            "timings_seconds": result.get("timings_seconds", {}),
            "query_cache_hit": result.get("query_cache_hit", False),
            "selection_cache_hit": result.get("selection_cache_hit", False),
            "candidate_count": result.get("document_selection", {}).get("candidate_count", 0),
            "selected_count": result.get("document_selection", {}).get("selected_count", 0),
            "evidence_count": len(result.get("evidence", [])),
            "optimize_generation_used": result.get("optimize_generation_used", False),
            "generation_debug": result.get("generation_debug", {}),
        }
        loading_area.empty()
        st.rerun()

    except Exception as exc:
        loading_area.empty()
        # 오류가 나도 사용자 질문을 지우지는 않는다. 해당 질문이 답변받지 못했음을 안내한다.
        reason = type(exc).__name__
        if reason in ("FileNotFoundError", "LookupError"):
            st.error("필요한 식물 자료나 색인이 없습니다. data/ 및 chroma_db/를 확인해 주세요.")
        elif reason == "ValueError" and not os.getenv("GMS_KEY", "").strip():
            st.error(".env에 GMS_KEY가 없습니다.")
        else:
            st.error("상담 처리에 문제가 생겼습니다. GMS 연결과 색인 상태를 확인해 주세요. "
                     f"(오류 유형: {reason})")
        histories[plant_id].append({
            "role": "assistant",
            "text": "이번 상담 답변을 완성하지 못했어요. 잠시 후 같은 질문을 다시 시도해 주세요.",
        })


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
    if st.session_state.get("active_plant_id") not in plant_map:
        st.session_state["active_plant_id"] = "12963" if "12963" in plant_map else next(iter(plant_map))
    selected_id = st.selectbox(
        "상담할 식물 선택",
        options=list(plant_map),
        format_func=lambda pid: f"{plant_map[pid].get('name', '이름 없음')} ({pid})",
        key="active_plant_id",
    )
    st.caption(f"식물 데이터 {len(plants)}건 · 선택 식물별 대화를 따로 보관해요.")
    # 정식 상담에서는 F2003/F2004 검색어·문서 선별을 생략하지 않는다.
    # 성능 비교 옵션은 사용자에게 기본 노출하지 않고 개발자 설정에 둔다.
    with st.expander("🔧 개발자 설정", expanded=False):
        fast_mode = st.checkbox(
            "⚡ 빠른 상담 (F2003·F2004 생략)", value=False,
            help="개발/속도 비교 전용. 켜면 필수 검색어 추출·문서 선별 프롬프트를 실행하지 않습니다.",
        )
        optimize_generation = st.checkbox(
            "GMS 답변 속도 최적화", value=True,
            help="ON: 지원되는 추론 강도와 출력 토큰 설정을 적용합니다. OFF: 기존 답변 생성 방식입니다.",
        )
        st.caption("기본값은 필수 프롬프트를 모두 수행하는 정식 상담 + GMS 답변 최적화입니다.")
        if fast_mode:
            st.warning("현재는 속도 테스트용 간편 경로입니다. F2003·F2004를 실행하지 않아요.")
    if st.button("이 식물 대화 초기화"):
        st.session_state.histories[selected_id] = []
        st.session_state.checkup_context.pop(selected_id, None)
        st.rerun()

name = str(plant_map[selected_id].get("name", selected_id))
st.subheader(f"🌿 {name} 상담")
checkup_tab, chat_tab, finder_tab = st.tabs(["🩺 상태 점검", "💬 자유 상담", "🌿 조건으로 식물 찾기"])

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

with finder_tab:
    from rag_core.plant_finder import SAMPLE_QUERIES, search_plants
    st.write("어떤 식물을 찾고 있나요? 자연스럽게 원하는 환경을 적어보세요.")
    with st.form("f2011_natural_language_search"):
        natural_query = st.text_input(
            "원하는 식물 조건",
            placeholder=SAMPLE_QUERIES[0],
            value=st.session_state.get("f2011_last_query", ""),
        )
        search_submit = st.form_submit_button("🔎 조건에 맞는 식물 찾기", use_container_width=True)
    st.caption("예: " + SAMPLE_QUERIES[0])
    if search_submit:
        st.session_state["f2011_last_query"] = natural_query
        try:
            with st.spinner("217종 식물의 실제 관리 조건을 확인하고 있어요..."):
                st.session_state["f2011_last_result"] = search_plants(natural_query, top_n=8)
        except Exception as exc:
            st.session_state.pop("f2011_last_result", None)
            st.error(f"식물 조건 검색에 문제가 생겼어요. 색인 상태를 확인해 주세요. (오류 유형: {type(exc).__name__})")
    finder_result = st.session_state.get("f2011_last_result")
    if finder_result:
        if finder_result.get("conditions"):
            st.markdown("**인식한 조건:** " + " · ".join(finder_result["conditions"]))
        if finder_result.get("message"):
            st.info(finder_result["message"])
        rows = finder_result.get("results", [])
        if rows:
            st.success(f"조건을 충족한 식물 {finder_result['matched_total']}종 중 {len(rows)}종을 보여드려요.")
            for item in rows:
                with st.container(border=True):
                    st.markdown(f"**🌿 {item['name']}**")
                    if item.get('scientific_name'):
                        st.caption(item['scientific_name'])
                    for reason in item['reasons']:
                        st.markdown(f"- **{reason['field_label']}**: {reason['source_value']}")
                    if item.get('source_url') and source_url_valid(item['source_url']):
                        st.markdown(f"[농사로 원문 확인]({item['source_url']})")
                    st.button(
                        "🩺 이 식물 상담하기",
                        key=f"f2011_choose_{item['plant_id']}",
                        on_click=choose_plant_for_consult,
                        args=(item['plant_id'],),
                    )
            st.caption(finder_result.get('note', ''))
            st.caption("추천 순서는 검색어 유사도 기준이며, 적합도를 백분율로 평가한 것이 아니에요. 실제 메타데이터 조건을 모두 만족한 결과만 표시해요.")
        # 0건인 복합 검색에 한해서 근거가 확인되는 단일 조건 후보를 분리 표시.
        # "모든 조건을 만족하는 추천"으로 표현하지 않는다.
        if not rows and finder_result.get("alternatives"):
            st.markdown("### 🌱 조건별로 살펴볼 식물")
            st.warning("아래 후보는 **복합 조건을 모두 충족하는 식물이 아니에요.** "
                       "각각 표시된 조건 하나만 농사로 데이터에서 확인했어요.")
            for group in finder_result["alternatives"]:
                st.markdown(f"**{group['condition']} — {group['matched_total']}종**")
                if not group["results"]:
                    st.caption("해당 조건을 만족한다고 검증할 수 있는 식물이 없어요.")
                    continue
                for item in group["results"]:
                    with st.container(border=True):
                        st.markdown(f"**🌿 {item['name']}**")
                        if item.get("scientific_name"):
                            st.caption(item["scientific_name"])
                        for reason in item["reasons"]:
                            st.text(f"{reason['field_label']}: {reason['source_value']}")
                        if item.get("source_url") and source_url_valid(item["source_url"]):
                            st.markdown(f"[농사로 원문 확인]({item['source_url']})")
                        st.button(
                            "🩺 이 식물 상담하기",
                            key=f"f2011_alternative_{group['condition']}_{item['plant_id']}",
                            on_click=choose_plant_for_consult,
                            args=(item["plant_id"],),
                        )
            st.caption("해당 조건의 검증된 정보만 표시해요. 식물의 실제 재배 환경에 따라 적합성은 다를 수 있어요.")
    st.caption("현재 지원 조건: 햇빛이 적음/많음, 봄·여름 물주기 적음, 초보자용. 독성·가격 등 검증할 정보가 없으면 추천하지 않아요.")

st.divider()
for msg in st.session_state.histories.get(selected_id, []):
    show_message(msg)

user_msg = st.chat_input(f"{name}에 대해 궁금한 점을 입력하세요")
if user_msg:
    ctx = st.session_state.checkup_context.get(selected_id)
    q = f"이전 상태 점검 정보:\n{ctx}\n\n새로운 질문 또는 추가 설명: {user_msg}" if ctx else user_msg
    ask(selected_id, q)

with st.expander("🔧 프로젝트 검증 정보"):
    st.caption("시간은 각 단계의 실제 실행 초입니다. `generation_debug`에서 GMS 호출별 시간·토큰 수·재호출 여부를 확인할 수 있어요. 프롬프트와 인증키는 표시하지 않습니다.")
    info = st.session_state.get("latest_debug")
    if info and info.get("plant_id") == selected_id:
        st.json(info)
        if info.get("generation_debug", {}).get("fallback_due_to_unsupported_params"):
            st.warning("GMS 서버가 속도 개선 파라미터를 지원하지 않아 기존 기본 설정으로 재요청했어요.")
    else:
        st.caption("상담 후 검색어 추출·문서 선별 캐시 상태를 확인할 수 있어요.")

st.caption("자료 출처: 농촌진흥청 농사로 식물 관리 API 및 선별 색인된 일부 한국어 위키백과 문서. 위키백과 정보는 문서별로 출처·편집 이력·CC BY-SA 라이선스를 확인해야 합니다. 개발자 설정의 빠른 상담은 필수 프롬프트 검증을 대체하지 않습니다.")
