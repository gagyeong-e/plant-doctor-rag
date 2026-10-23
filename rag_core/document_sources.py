"""농사로 상세문서 + 위키백과 + 독립 기관의 사실관계 참고 노트 후보를 한 목록으로 합친다.

문서의 실제 색인은 scripts/11_select_index_documents.py에서만 수행한다.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable
from .retrieval import DATA, load_json


def canonical(value: str) -> str:
    return re.sub(r"\s+", " ", str(value).casefold()).strip()


def wikipedia_documents() -> list[dict]:
    p = DATA / "wikipedia_candidates.json"
    if not p.exists():
        return []
    candidates = load_json(p)
    if not isinstance(candidates, list):
        raise ValueError("wikipedia_candidates.json은 JSON 배열이어야 합니다.")
    plants = {str(p["plant_id"]): p for p in load_json(DATA / "plants.json")}
    accepted = []
    for c in candidates:
        pid = str(c.get("plant_id", ""))
        plant = plants.get(pid)
        if not plant:
            continue
        # 이름/학명 불일치와 외부 주소를 우선 제외 (동음이의어·잘못된 종 방지).
        sci = str(plant.get("scientific_name") or "").strip()
        matched = str(c.get("matching_scientific_name") or "").strip()
        if not sci or canonical(sci) != canonical(matched):
            print(f"[제외] 위키 문서 식물 ID {pid}: 학명 일치 검증 실패")
            continue
        url = str(c.get("source_url") or "")
        if not url.startswith("https://ko.wikipedia.org/wiki/"):
            print(f"[제외] 위키 문서 식물 ID {pid}: 허용되지 않는 URL")
            continue
        if not str(c.get("document_id", "")).startswith("wikipedia:ko:"):
            continue
        if not str(c.get("text") or "").strip():
            continue
        doc = dict(c)
        doc["source_type"] = "한국어 위키백과"
        accepted.append(doc)
    return accepted


def independently_verified_notes() -> list[dict]:
    """사실관계만 자체 요약한 신규 외부 출처 후보. 원문 전문/사진은 저장하지 않는다."""
    path = DATA / "additional_source_notes.json"
    if not path.is_file():
        return []
    rows = load_json(path)
    if not isinstance(rows, list):
        raise ValueError("additional_source_notes.json은 JSON 배열이어야 합니다.")
    plant_list = load_json(DATA / "plants.json")
    plants = {str(p["plant_id"]): p for p in plant_list}
    accepted = []
    for d in rows:
        pid = str(d.get("plant_id", ""))
        scientific = canonical(d.get("matching_scientific_name", ""))
        plant = plants.get(pid)
        if plant is None or scientific != canonical(plant.get("scientific_name", "")):
            raise ValueError(f"추가 참고 문서의 식물 ID 또는 학명 불일치: {pid}")
        url = str(d.get("source_url", ""))
        if not url.startswith("https://plants.ces.ncsu.edu/plants/"):
            raise ValueError(f"허용되지 않은 참고 문서 URL: {pid}")
        if not str(d.get("document_id", "")).startswith("ncsu:"):
            raise ValueError("추가 참고 문서 ID는 ncsu:로 시작해야 합니다.")
        if not str(d.get("text", "")).strip():
            raise ValueError("추가 참고 문서 본문이 비었습니다.")
        accepted.append(d)
    return accepted


def all_source_documents() -> list[dict]:
    farms = load_json(DATA / "plant_documents.json")
    if not isinstance(farms, list):
        raise ValueError("plant_documents.json은 JSON 배열이어야 합니다.")
    combined: dict[str, dict] = {}
    for d in [*farms, *wikipedia_documents(), *independently_verified_notes()]:
        did = str(d.get("document_id", ""))
        if not did or not str(d.get("text") or "").strip():
            continue
        # ID 중복 문서가 있으면 파일 내 중복에 대한 오류; 마지막으로 덮어쓰지 않음.
        if did in combined:
            raise ValueError(f"서로 중복되는 원문 문서 ID: {did}")
        combined[did] = d
    return list(combined.values())


def candidate_documents(
    extraction: dict, farm_rank_candidates: Callable,
    max_candidates: int = 7,
) -> list[dict]:
    """대상 식물의 농사로+위키 문서를 전부 후보에 포함, 나머지는 관련성 순위 후보.

    선택한 식물 관련 모든 외부 문서는 F2004 선별 단계에서 다른 후보보다 우선.
    """
    pid = str(extraction["plant_id"])
    source_docs = all_source_documents()
    own = [d for d in source_docs if str(d.get("plant_id")) == pid]
    if not own:
        raise LookupError(f"식물 ID {pid}에 연결된 외부 원문을 찾지 못했습니다.")
    # 농사로 원문을 먼저, 위키는 그 뒤에 제시. 다른 식물 문서는 비교 후보로만.
    own.sort(key=lambda d: (str(d.get("source_type")) == "한국어 위키백과", str(d.get("document_id"))))
    farm_docs = [d for d in source_docs if str(d.get("source_type")) != "한국어 위키백과"]
    ranked_farm = farm_rank_candidates(farm_docs, extraction, max_candidates=max_candidates + 1)
    other = [d for d in ranked_farm if str(d.get("plant_id")) != pid]
    selected = own + other[:max(0, max_candidates - len(own))]
    if len(own) > max_candidates:
        # 대상 식물 원문은 길이/후보 수 제한으로 누락하지 않는다.
        print(f"[안내] 대상 식물 원문이 {len(own)}개라 후보 제한({max_candidates})보다 우선 포함합니다.")
    return selected
