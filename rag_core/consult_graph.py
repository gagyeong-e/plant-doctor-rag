"""초록 주치의 통합 LangGraph.

F2003·F2004는 retrieve 노드 안에서 실행한다. StateGraph 노드는
필수 명세에 맞춰 retrieve / generate 두 개만 사용한다.
"""
from __future__ import annotations
from typing import TypedDict

from langgraph.graph import START, END, StateGraph
from .consultation import plan_retrieval
from .graph import generate as existing_generate
from .retrieval import retrieve_evidence
from .source_citations import group_by_source


class ConsultState(TypedDict, total=False):
    plant_id: str
    question: str
    top_k_external: int
    plant_name: str
    evidence: list[dict]
    answer: str
    used_sources: list[dict]
    citation_check: str
    query_extraction: dict
    document_selection: dict
    query_cache_hit: bool
    selection_cache_hit: bool


def retrieve(state: ConsultState) -> dict:
    plant_id, question = str(state["plant_id"]), str(state["question"])
    plan = plan_retrieval(plant_id, question)
    result = retrieve_evidence(plant_id, question, state.get("top_k_external"),
                               allowed_doc_ids=set(plan["selected_own_document_ids"]))

    # 후보 선별(프롬프트 2) 결과를 근거 선택에 실제 반영한다.
    # 기존 RAG 2는 타 식물 문서를 검색하지 않는 설계를 유지한다.
    own_ids = set(plan["selected_own_document_ids"])
    evidence = [e for e in result["evidence"]
                if e.get("type") == "metadata" or str(e.get("document_id")) in own_ids]
    for i, row in enumerate(evidence, start=1):
        row["number"] = i
    # 동일한 원문 URL을 하나의 근거 번호로 통합
    evidence = group_by_source(evidence, result['plant_name'])
    return {"plant_name": result["plant_name"], "evidence": evidence,
            "query_extraction": plan["query_extraction"],
            "document_selection": plan["document_selection"],
            "query_cache_hit": plan["query_cache_hit"],
            "selection_cache_hit": plan["selection_cache_hit"]}


def build_consult_graph():
    builder = StateGraph(ConsultState)
    builder.add_node("retrieve", retrieve)
    builder.add_node("generate", existing_generate)
    builder.add_edge(START, "retrieve")
    builder.add_edge("retrieve", "generate")
    builder.add_edge("generate", END)
    return builder.compile()
