"""기존 LangGraph와 별개로 만든 속도 비교용 2노드 그래프.

빠른 모드: F2003/4 LLM을 건너뛰고 ChromaDB -> 답변 생성 GMS를 수행.
전체 모드: 기존 F2003/4 계획 + ChromaDB -> 답변 생성 GMS를 수행.
빠른 모드만으로는 F2003/F2004 필수 명세 검증을 대체할 수 없다.
"""
from __future__ import annotations
from time import perf_counter
from typing import TypedDict
from langgraph.graph import START, END, StateGraph
from .consultation import plan_retrieval
from .graph import generate as existing_generate
from .optimized_generation import generate as optimized_generate
from .retrieval import retrieve_evidence
from .source_citations import group_by_source


class FastState(TypedDict, total=False):
    plant_id: str
    question: str
    top_k_external: int
    fast_mode: bool
    optimize_generation: bool
    plant_name: str
    evidence: list[dict]
    answer: str
    used_sources: list[dict]
    citation_check: str
    query_extraction: dict
    document_selection: dict
    query_cache_hit: bool
    selection_cache_hit: bool
    timings_seconds: dict[str, float]
    fast_mode_used: bool
    optimize_generation_used: bool
    generation_debug: dict


def retrieve(state: FastState) -> dict:
    pid = str(state['plant_id'])
    question = str(state['question'])
    fast = bool(state.get('fast_mode', True))
    start = perf_counter()
    plan = None
    if not fast:
        plan = plan_retrieval(pid, question)
    after_plan = perf_counter()
    allowed = set(plan["selected_own_document_ids"]) if plan is not None else None
    result = retrieve_evidence(pid, question, state.get('top_k_external'),
                               allowed_doc_ids=allowed)
    after_search = perf_counter()
    evidence = result['evidence']
    if plan is not None:
        allowed = set(plan['selected_own_document_ids'])
        evidence = [e for e in evidence if
                    e.get('type') == 'metadata' or str(e.get('document_id')) in allowed]
        for number, item in enumerate(evidence, 1):
            item['number'] = number
    # 동일한 원문 URL을 하나의 근거 번호로 통합
    evidence = group_by_source(evidence, result['plant_name'])
    return {
        'plant_name': result['plant_name'],
        'evidence': evidence,
        'query_extraction': (plan or {}).get('query_extraction', {}),
        'document_selection': (plan or {}).get('document_selection', {}),
        'query_cache_hit': (plan or {}).get('query_cache_hit', False),
        'selection_cache_hit': (plan or {}).get('selection_cache_hit', False),
        'fast_mode_used': fast,
        'timings_seconds': {
            'f2003_f2004_planning': round(after_plan - start, 2),
            'chroma_search_embedding': round(after_search - after_plan, 2),
        },
    }


def generate(state: FastState) -> dict:
    start = perf_counter()
    optimized = bool(state.get('optimize_generation', True))
    output = optimized_generate(state) if optimized else existing_generate(state)
    gen = perf_counter() - start
    timings = dict(state.get('timings_seconds', {}))
    timings['f2007_f2008_generation'] = round(gen, 2)
    timings['total_graph'] = round(sum(timings.values()), 2)
    return {**output, 'timings_seconds': timings,
            'optimize_generation_used': optimized,
            'generation_debug': output.get('generation_debug', {
                'mode': '기존 방식',
                'detail': '기존 generate는 GMS 개별 호출 시간/횟수를 기록하지 않습니다.',
            })}


def build_fast_consult_graph():
    builder = StateGraph(FastState)
    builder.add_node('retrieve', retrieve)
    builder.add_node('generate', generate)
    builder.add_edge(START, 'retrieve')
    builder.add_edge('retrieve', 'generate')
    builder.add_edge('generate', END)
    return builder.compile()
