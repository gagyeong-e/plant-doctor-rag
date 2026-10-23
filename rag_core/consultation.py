"""F2003/F2004: 전체 상담 모드의 GMS JSON 응답 오류 복구.

- JSON 응답이 비었거나 잘못된 형식이면 동일 단계에서 최대 1회 재요청.
- GPT-5 nano 계열의 계획 프롬프트에 reasoning_effort=minimal 적용.
- 캐시된 파일이 손상되면 캐시를 건너뛰고 재생성.
- 실패 위치(F2003/F2004)를 드러내되 프롬프트/API 키/원문 응답은 출력하지 않음.
- 정상 검증된 결과만 캐시에 기록.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
from time import perf_counter

from langchain_core.messages import HumanMessage, SystemMessage
from .graph import make_model, response_text
from .retrieval import DATA, ROOT, load_json
from .document_sources import candidate_documents


def existing_script(filename: str):
    script = ROOT / "scripts" / filename
    if not script.is_file():
        raise FileNotFoundError(f"기존 실습 파일 누락: scripts/{filename}")
    module_name = "plant_rag_" + filename.removesuffix(".py")
    spec = importlib.util.spec_from_file_location(module_name, script)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"모듈을 읽을 수 없습니다: {filename}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def save_cache(path: Path, result: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def get_cached(path: Path):
    if not path.exists():
        return None
    try:
        result = load_json(path)
    except (json.JSONDecodeError, UnicodeError, OSError):
        # 중간에 저장이 끊긴 경우 재생성; 잘못된 내용을 사용하지 않음.
        return None
    return result if isinstance(result, dict) else None


def sha(obj: dict):
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _param_rejection(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    message = str(exc).lower()
    return status == 400 and any(s in message for s in (
        "reasoning_effort", "max_completion_tokens", "unsupported parameter",
        "unrecognized parameter", "unknown parameter", "invalid parameter",
    ))


def _request(model, messages):
    # 앞선 GMS 속도 테스트에서 gpt-5-nano + minimal 옵션이 실제로 적용된 것을 확인했음.
    model_name = os.getenv("GMS_MODEL", "gpt-5-nano").strip().lower()
    opts = ({"reasoning_effort": "minimal", "max_completion_tokens": 1300}
            if model_name.startswith("gpt-5") else {})
    try:
        return model.invoke(messages, **opts)
    except Exception as exc:
        if opts and _param_rejection(exc):
            return model.invoke(messages)
        raise


def _json_request(model, messages, *, stage: str, parse_and_validate):
    """모델의 형식 불량만 1회 재시도한다. 다른 오류는 단계명과 함께 전달."""
    for attempt in (1, 2):
        content = ""
        try:
            result = _request(model, messages)
            content = response_text(result.content)
            validated = parse_and_validate(content)
            return validated
        except (json.JSONDecodeError, ValueError, TypeError, KeyError) as exc:
            if attempt == 2:
                raise RuntimeError(
                    f"{stage} JSON 응답 형식 오류: GMS가 2번 모두 유효한 JSON을 반환하지 않았습니다. "
                    "잠시 후 다시 시도하거나 모델 설정을 확인하세요."
                ) from exc
            messages = messages + [HumanMessage(content=(
                "앞선 응답은 요구한 JSON 객체 형식 또는 필수 필드에 문제가 있었습니다. "
                "필드와 식물 ID를 지키고, 코드 블록 없이 완성된 순수 JSON 객체만 다시 출력하세요."
            ))]
        except Exception as exc:
            # API 연결/인증 등은 JSON 생성 실패와 분리. 민감한 응답 내용은 노출하지 않는다.
            raise RuntimeError(f"{stage} GMS 요청 실패 ({type(exc).__name__}). "
                               "GMS 접속·사용량·모델 설정을 확인하세요.") from exc
    raise AssertionError("unreachable")


def extract(plant_id: str, plant_name: str, question: str, model):
    module = existing_script("05_extract_queries.py")
    key = sha({"version": "query-v2", "plant_id": plant_id, "name": plant_name,
               "question": question, "system": module.SYSTEM_PROMPT})
    path = DATA / "f2003_cache" / f"{key}.json"
    cached = get_cached(path)
    if cached is not None:
        # 오래된 캐시가 있더라도 선택 식물/JSON 필드를 다시 확인.
        try:
            checked = module.validate_result(cached, plant_id, plant_name)
            if checked.get("search_queries"):
                return cached, True
        except (ValueError, TypeError, KeyError):
            pass
    prompt = module.build_user_prompt(plant_id, plant_name, question)
    messages = [SystemMessage(content=module.SYSTEM_PROMPT), HumanMessage(content=prompt)]
    result = _json_request(model, messages, stage="F2003 검색어 추출",
                           parse_and_validate=lambda text: module.validate_result(
                               module.parse_json_text(text), plant_id, plant_name))
    save_cache(path, result)
    return result, False


def select_docs(extraction: dict, model):
    module = existing_script("06_select_documents.py")
    candidates = candidate_documents(extraction, module.rank_candidates, max_candidates=7)
    if not candidates:
        raise LookupError("후보 문서가 없습니다.")
    key = sha({"version": "select-v2", "extraction": extraction,
               "candidates": [(d.get("document_id"), d.get("text")) for d in candidates],
               "system": module.SYSTEM_PROMPT})
    path = DATA / "f2004_cache" / f"ui_{key}.json"
    cached = get_cached(path)
    own_ids = {str(d["document_id"]) for d in candidates
               if str(d.get("plant_id")) == str(extraction["plant_id"])}
    if cached is not None:
        selected = cached.get("selected_documents")
        if (isinstance(selected, list) and all(isinstance(d, dict) and d.get("document_id") for d in selected)
                and own_ids.issubset({str(d["document_id"]) for d in selected})): 
            return cached, True
    messages = [SystemMessage(content=module.SYSTEM_PROMPT),
                HumanMessage(content=module.prompt_for(extraction, candidates))]
    result = _json_request(model, messages, stage="F2004 후보 문서 선별",
                           parse_and_validate=lambda text: module.verify_and_format(
                               module.parse_response(text), extraction, candidates))
    result["source_note"] = "농사로 원문 + 학명 검증을 통과한 한국어 위키백과 후보"
    result["indexing_note"] = "선정 원문의 증분 색인은 scripts/11_select_index_documents.py에서 수행"
    save_cache(path, result)
    return result, False


def plan_retrieval(plant_id: str, question: str):
    plants = load_json(DATA / "plants.json")
    chosen = next((p for p in plants if str(p.get("plant_id")) == str(plant_id)), None)
    if chosen is None:
        raise LookupError("선택한 식물을 메타데이터에서 찾지 못했습니다.")
    name = str(chosen.get("name") or chosen.get("plant_name") or "").strip()
    if not name:
        raise ValueError("식물명이 비어 있습니다.")
    model = make_model()
    extraction, extraction_cached = extract(str(plant_id), name, question, model)
    selection, selection_cached = select_docs(extraction, model)
    own_ids = [str(d["document_id"]) for d in selection["selected_documents"]
               if str(d.get("plant_id")) == str(plant_id)]
    return {
        "query_extraction": extraction,
        "document_selection": selection,
        "selected_own_document_ids": own_ids,
        "query_cache_hit": extraction_cached,
        "selection_cache_hit": selection_cached,
    }
