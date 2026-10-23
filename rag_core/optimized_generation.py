"""GMS 답변 생성 응답 시간 진단 + 실험용 개선.

기존 rag_core/graph.py 변경 없이 빠른 상담/전체 검증 화면에서만 선택적으로 사용.
GMS_KEY는 로그·디버그 결과에 기록하지 않는다.
"""
from __future__ import annotations

import os
from functools import lru_cache
from time import perf_counter

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from .graph import SYSTEM_PROMPT, format_evidence, make_model, response_text, used_citations


SHORT_ANSWER_POLICY = """
추가 출력 형식(중요):
- 전체 답변은 짧고 구체적으로, 한국어 300~550자 안팎으로 작성하라.
- '가능한 원인', '바로 확인할 것', '권장 관리' 세 부분만 간결하게 제시하라.
- 근거가 없는 관리법은 제시하지 말고, 증상 원인을 확정 진단하지 않는다.
- 식물 관리에 관한 사실에는 반드시 유효한 [근거 n]을 붙인다.
- 출처의 URL과 전체 근거 문장을 답변에 반복하지 않는다.
"""


def _model_name() -> str:
    # .env를 불러온 뒤 .env 기반 모델명 확인 (사용자의 실제 모델이 아닐 수 있음)
    from dotenv import load_dotenv
    from .retrieval import ROOT
    load_dotenv(ROOT / '.env')
    return (os.getenv('GMS_MODEL') or 'gpt-5-nano').strip()


def _reasoning_effort(model_name: str) -> str | None:
    explicit = os.getenv('RAG_REASONING_EFFORT', 'auto').strip().lower()
    if explicit in {'off', 'none_off', 'disable'}:
        return None
    if explicit != 'auto':
        if explicit not in {'none', 'minimal', 'low', 'medium', 'high'}:
            raise ValueError('RAG_REASONING_EFFORT는 auto/off/none/minimal/low/medium/high 중 하나여야 합니다.')
        return explicit
    model_name = model_name.lower()
    if model_name.startswith(('gpt-5.1', 'gpt-5.2', 'gpt-5.3', 'gpt-5.4', 'gpt-5.5', 'gpt-5.6')):
        return 'low'
    if model_name.startswith('gpt-5'):
        return 'minimal'
    # reasoning 모델이 아닌 경우 GMS에 unsupported parameter를 보내지 않음
    return None


def _limit() -> int:
    raw = os.getenv('RAG_MAX_OUTPUT_TOKENS', '1100')
    try:
        limit = int(raw)
    except ValueError as exc:
        raise ValueError('RAG_MAX_OUTPUT_TOKENS는 정수여야 합니다.') from exc
    if not 300 <= limit <= 4000:
        raise ValueError('RAG_MAX_OUTPUT_TOKENS는 300~4000으로 지정하세요.')
    return limit


def _snippet_limit() -> int:
    raw = os.getenv('RAG_EVIDENCE_CHAR_LIMIT', '2200')
    try:
        limit = int(raw)
    except ValueError as exc:
        raise ValueError('RAG_EVIDENCE_CHAR_LIMIT는 정수여야 합니다.') from exc
    if not 600 <= limit <= 10000:
        raise ValueError('RAG_EVIDENCE_CHAR_LIMIT는 600~10000으로 지정하세요.')
    return limit


def _shorten(evidence: list[dict]) -> tuple[list[dict], bool]:
    limit = _snippet_limit()
    shortened = []
    trimmed = False
    for original in evidence:
        row = dict(original)
        body = str(row.get('text', ''))
        if len(body) > limit:
            # 토큰 절감 목적의 글자 수 제한. 근거에서 관련 설명이 잘렸을 수 있어
            # 품질 평가에서는 기존 전체 근거 모드와 반드시 비교한다.
            row['text'] = body[:limit] + '\n[이하 일부 생략]'
            trimmed = True
        shortened.append(row)
    return shortened, trimmed


def _usage(response) -> dict:
    usage = getattr(response, 'usage_metadata', None)
    if not isinstance(usage, dict):
        return {}
    input_count = usage.get('input_tokens')
    output_count = usage.get('output_tokens')
    extra = usage.get('output_token_details') or {}
    reasoning_count = extra.get('reasoning') if isinstance(extra, dict) else None
    return {key: value for key, value in {
        'input_tokens': input_count,
        'output_tokens': output_count,
        'reasoning_tokens': reasoning_count,
    }.items() if isinstance(value, (int, float))}


def _param_rejection(exc: Exception) -> bool:
    # GMS가 일부 OpenAI 파라미터를 지원하지 않을 때만 파라미터 제거 후 1회 재시도.
    # 인증 실패·사용량 제한·타임아웃은 감추거나 자동 재시도하지 않음.
    status = getattr(exc, 'status_code', None)
    if status is None:
        response = getattr(exc, 'response', None)
        status = getattr(response, 'status_code', None)
    msg = str(exc).lower()
    markers = ('reasoning_effort', 'max_completion_tokens', 'unsupported parameter',
               'unrecognized parameter', 'unknown parameter', 'invalid parameter')
    return status == 400 and any(x in msg for x in markers)


@lru_cache(maxsize=3)
def _cached_model(model_name: str):
    # model constructor 및 HTTP 클라이언트를 재사용; 인증키 출력 안 함.
    return make_model()


def generate(state: dict) -> dict:
    evidence = state.get('evidence') or []
    if not evidence:
        return {
            'answer': '관련 근거 문서를 찾지 못해 답변을 확인할 수 없습니다.',
            'used_sources': [], 'citation_check': '근거 없음',
            'generation_debug': {'gms_calls': 0, 'gms_seconds': 0.0},
        }

    name = _model_name()
    effort = _reasoning_effort(name)
    ceiling = _limit()
    trimmed_evidence, trimmed = _shorten(evidence)
    user_prompt = (
        f"선택 식물: {state.get('plant_name', state.get('plant_id', ''))}\n"
        f"사용자 질문: {state.get('question', '')}\n\n"
        "아래 인용 번호가 붙은 근거 자료만으로 답변하라.\n\n"
        f"{format_evidence(trimmed_evidence)}"
    )
    msgs = [SystemMessage(content=SYSTEM_PROMPT + '\n' + SHORT_ANSWER_POLICY),
            HumanMessage(content=user_prompt)]

    model = _cached_model(name)
    options = {'max_completion_tokens': ceiling}
    if effort is not None:
        options['reasoning_effort'] = effort
    effective_effort = effort
    fallback = False
    per_call = []
    per_usage = []

    def request(prompt_messages):
        nonlocal options, effective_effort, fallback
        start = perf_counter()
        try:
            response = model.invoke(prompt_messages, **options)
        except Exception as exc:
            if options and _param_rejection(exc):
                # GMS의 OpenAI 호환성 차이에 대응해 해당 요청만 기본 설정으로 재시도
                fallback = True
                options = {}
                effective_effort = None
                response = model.invoke(prompt_messages)
            else:
                raise
        elapsed = round(perf_counter() - start, 3)
        per_call.append(elapsed)
        per_usage.append(_usage(response))
        return response

    first = request(msgs)
    answer = response_text(first.content)
    used, unexpected = used_citations(answer, evidence)
    citation_retry = False
    # 기존과 동일: 유효 근거 인용이 없거나 허위 번호가 있을 때만 재생성
    if unexpected or not used:
        citation_retry = True
        fix = HumanMessage(content=(
            '다음 답변에서 제시된 [근거 n]이 누락되었거나 유효하지 않습니다. '
            '실제 제공된 근거 번호만 사용해 250~450자로 다시 작성하고, '
            '각 식물 관리 사실에 맞는 [근거 n]을 반드시 표시하세요. '
            '근거가 없다면 확인할 수 없다고 답하세요.'
        ))
        second = request(msgs + [AIMessage(content=answer or '인용이 없는 답변'), fix])
        answer = response_text(second.content)
        used, unexpected = used_citations(answer, evidence)

    info = {
        'model': name,
        'reasoning_effort_requested': effort or '미설정',
        'reasoning_effort_applied': effective_effort or '미설정',
        'max_completion_tokens_requested': ceiling,
        'gms_calls': len(per_call),
        'gms_call_seconds': per_call,
        'gms_seconds': round(sum(per_call), 2),
        'usage_per_call': per_usage,
        'citation_retry': citation_retry,
        'fallback_due_to_unsupported_params': fallback,
        'evidence_trimmed': trimmed,
        'answer_chars': len(answer),
        'input_chars': len(user_prompt),
    }
    if unexpected or not used:
        return {
            'answer': '제공된 자료로는 이 질문에 대한 검증 가능한 답변을 확인하지 못했습니다.',
            'used_sources': [], 'citation_check': '인용 검증 실패 또는 근거 부족',
            'generation_debug': info,
        }
    return {
        'answer': answer, 'used_sources': used,
        'citation_check': '인용 번호 확인 성공', 'generation_debug': info,
    }
