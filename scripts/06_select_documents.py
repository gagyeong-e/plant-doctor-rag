"""F2004 - 농사로 API에서 이미 받아 둔 상세문서 후보를 추리고 GMS로 선별한다.

기본 실행: python scripts/06_select_documents.py
미리보기: python scripts/06_select_documents.py --preview
사용 파일: data/plant_documents.json, data/extracted_queries_example.json, .env
결과 파일: data/selected_documents_example.json, data/f2004_cache/*.json

주의: 이전에 전량 색인한 DB는 건드리지 않는다. 후보 선별 결과를 이후 색인
파이프라인에 연결해야 F2004의 '선별 후 색인' 요구사항까지 완전히 충족한다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CACHE = DATA / "f2004_cache"

STOPWORDS = {
    "재배", "관리", "식물", "정보", "원인", "이유", "증상", "관련", "상세",
    "알려줘", "변하는", "현상", "방법", "문제", "상태", "문의", "기본",
}

SYSTEM_PROMPT = """너는 공공 식물관리 문서의 검색 결과를 평가하는 문서 선별 전문가다.
사용자가 선택한 식물과 검색어에 대해 제공된 문서 후보만 평가하라.
규칙:
1. 식물 ID와 출처 URL을 반드시 확인한다.
2. 선택 식물 자체를 다룬 문서는 관련성이 낮아 보여도 반드시 선택한다.
3. 다른 식물 문서는 질문과 직접 관련된 일반적인 관리 현상 비교에 유용할 때만 선택한다.
4. 다른 식물의 특징을 선택 식물의 사실로 단정하거나 전용 관리법으로 전용해서는 안 된다.
5. 후보 본문에 없는 사실이나 새 문서 ID를 만들어내지 않는다.
6. 응답은 순수 JSON 객체만 반환하고 설명/코드펜스는 붙이지 않는다.
형식: {"selected_document_ids":["후보 ID"],"reasons":{"후보 ID":"한 줄 근거"}}
selected_document_ids는 가장 관련성이 높은 순서로 나열한다. 선택 대상은 최대 3개다.
"""


def load_json(path: Path):
    if not path.is_file():
        raise FileNotFoundError(f"필수 파일을 찾을 수 없습니다: {path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def keyword_set(extraction: dict) -> set[str]:
    values = list(extraction.get("search_queries", [])) + list(extraction.get("symptoms", [])) + list(extraction.get("environment", []))
    plant_name = str(extraction.get("plant_name", "")).strip().lower()
    tokens: set[str] = set()
    for value in values:
        for word in re.findall(r"[가-힣a-z0-9]+", str(value).lower()):
            if len(word) >= 2 and word != plant_name and word not in STOPWORDS:
                tokens.add(word)
    return tokens


def rank_candidates(docs: list[dict], extraction: dict, max_candidates: int) -> list[dict]:
    pid = str(extraction["plant_id"])
    terms = keyword_set(extraction)
    target_docs = [d for d in docs if str(d.get("plant_id")) == pid and d.get("text")]
    if not target_docs:
        raise LookupError(f"선택 식물 {pid}의 상세문서가 없습니다. 자료를 확인하세요.")

    others = []
    for d in docs:
        if str(d.get("plant_id")) == pid or not d.get("text"):
            continue
        haystack = f"{d.get('plant_name', '')} {d.get('title', '')} {d.get('text', '')}".lower()
        score = sum((3 if term in str(d.get("title", "")).lower() else 1) for term in terms if term in haystack)
        if score > 0:
            others.append((score, str(d.get("document_id", "")), d))
    others.sort(key=lambda x: (-x[0], x[1]))
    selected = target_docs[:1] + [d for _, _, d in others[:max(0, max_candidates - 1)]]
    return selected


def candidate_stub(d: dict) -> dict:
    return {
        "document_id": str(d.get("document_id", "")),
        "plant_id": str(d.get("plant_id", "")),
        "plant_name": str(d.get("plant_name", "")),
        "title": str(d.get("title", "")),
        "source_url": str(d.get("source_url", "")),
        "excerpt": str(d.get("text", ""))[:550],
    }


def prompt_for(extraction: dict, candidates: list[dict]) -> str:
    obj = {
        "selected_plant_id": str(extraction["plant_id"]),
        "selected_plant_name": str(extraction["plant_name"]),
        "search_queries": extraction.get("search_queries", []),
        "symptoms": extraction.get("symptoms", []),
        "environment": extraction.get("environment", []),
        "candidates": [candidate_stub(d) for d in candidates],
    }
    return json.dumps(obj, ensure_ascii=False, indent=2)


def parse_response(content: str) -> dict:
    content = content.strip()
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.IGNORECASE).strip()
    try:
        obj = json.loads(content)
    except json.JSONDecodeError:
        first = content.find("{")
        if first < 0:
            raise ValueError("LLM의 JSON 응답을 찾지 못했습니다.")
        obj, _ = json.JSONDecoder().raw_decode(content[first:])
    if not isinstance(obj, dict):
        raise ValueError("JSON 객체 형태 응답이 아닙니다.")
    return obj


def verify_and_format(raw: dict, extraction: dict, candidates: list[dict]) -> dict:
    ids = [str(d["document_id"]) for d in candidates]
    by_id = {str(d["document_id"]): d for d in candidates}
    proposed = raw.get("selected_document_ids", [])
    if not isinstance(proposed, list) or not all(isinstance(x, str) for x in proposed):
        raise ValueError("selected_document_ids는 문자열 배열이어야 합니다.")
    unknown = [x for x in proposed if x not in by_id]
    if unknown:
        raise ValueError(f"후보에 없는 문서 ID를 LLM이 출력했습니다: {unknown[:2]}")
    reasons = raw.get("reasons", {})
    if not isinstance(reasons, dict):
        reasons = {}

    # 무엇보다 선택 항목의 문서를 우선 보존.
    selected = [d["document_id"] for d in candidates if str(d.get("plant_id")) == str(extraction["plant_id"])]
    for docid in proposed:
        if docid not in selected and len(selected) < 3:
            selected.append(docid)

    selected_docs, excluded_docs = [], []
    for docid in ids:
        doc = by_id[docid]
        item = {
            "document_id": docid,
            "plant_id": str(doc.get("plant_id", "")),
            "plant_name": str(doc.get("plant_name", "")),
            "title": str(doc.get("title", "")),
            "source_url": str(doc.get("source_url", "")),
            "reason": str(reasons.get(docid, "선택 식물의 문서이므로 반드시 포함" if str(doc.get("plant_id")) == str(extraction["plant_id"]) else "관련성 낮음"))[:220],
        }
        (selected_docs if docid in selected else excluded_docs).append(item)

    return {
        "plant_id": str(extraction["plant_id"]),
        "plant_name": str(extraction["plant_name"]),
        "candidate_count": len(candidates),
        "selected_count": len(selected_docs),
        "discarded_count": len(excluded_docs),
        "selected_documents": selected_docs,
        "discarded_documents": excluded_docs,
        "source_note": "농사로 실내정원용 식물 gardenDtl API 응답을 사전 수집해 저장한 로컬 문서 풀에서 후보 검색",
        "indexing_note": "현재는 후보 선별 결과만 기록. 선별 문서를 실제 색인 단계에 반영하는 작업은 다음 단계.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="F2004: 외부 문서 후보 검색 및 LLM 선별")
    parser.add_argument("--preview", action="store_true", help="GMS 호출 없이 후보와 프롬프트만 확인")
    parser.add_argument("--refresh", action="store_true", help="기존 선별 캐시 무시하고 다시 LLM 호출")
    parser.add_argument("--max-candidates", type=int, default=7)
    args = parser.parse_args()

    try:
        extraction = load_json(DATA / "extracted_queries_example.json")
        docs = load_json(DATA / "plant_documents.json")
        if not isinstance(docs, list) or not isinstance(extraction, dict):
            raise ValueError("입력 파일의 JSON 구조가 올바르지 않습니다.")
        if args.max_candidates < 2 or args.max_candidates > 15:
            raise ValueError("--max-candidates 범위는 2~15입니다.")
        candidates = rank_candidates(docs, extraction, args.max_candidates)
        prompt = prompt_for(extraction, candidates)
        if args.preview:
            print("[F2004 후보 문서 검색 결과 - LLM 호출 없음]")
            for d in candidates:
                print(f"- {d.get('document_id')} / {d.get('plant_name')} / {d.get('source_url')}")
            print("\n[프롬프트 2 - 시스템]\n" + SYSTEM_PROMPT)
            print("\n[프롬프트 2 - 입력]\n" + prompt)
            return 0

        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
        key = os.getenv("GMS_KEY", "").strip()
        if not key:
            raise ValueError(".env에 GMS_KEY를 설정해주세요.")

        # 동일 식물/검색어/후보 문서 상태이면 반복 호출하지 않는 캐시.
        cache_material = {
            "prompt_version": "f2004-v1", "selection": extraction,
            "candidates": [{"id": d.get("document_id"), "text": d.get("text"), "url": d.get("source_url")} for d in candidates],
        }
        key_hash = hashlib.sha256(json.dumps(cache_material, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        CACHE.mkdir(parents=True, exist_ok=True)
        cache_path = CACHE / f"{key_hash}.json"
        from_cache = cache_path.exists() and not args.refresh
        if from_cache:
            result = load_json(cache_path)
        else:
            from langchain_openai import ChatOpenAI
            from langchain_core.messages import HumanMessage, SystemMessage
            model = ChatOpenAI(
                model=os.getenv("GMS_MODEL", "gpt-5-nano").strip(),
                api_key=key,
                base_url=os.getenv("GMS_BASE_URL", "https://gms.ssafy.io/gmsapi/api.openai.com/v1/").strip(),
                timeout=60,
                max_retries=1,
            )
            response = model.invoke([SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=prompt)])
            content = response.content
            if isinstance(content, list):
                content = "\n".join(str(x.get("text", "")) if isinstance(x, dict) else str(x) for x in content)
            parsed = parse_response(str(content))
            result = verify_and_format(parsed, extraction, candidates)
            cache_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

        DATA.mkdir(parents=True, exist_ok=True)
        result_file = DATA / "selected_documents_example.json"
        result_file.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print("[프롬프트 2: 외부 문서 후보 선별 결과]")
        print(f"식물: {result['plant_name']} ({result['plant_id']})")
        print(f"후보 {result['candidate_count']}건 → 선택 {result['selected_count']}건 / 제외 {result['discarded_count']}건")
        if from_cache: print("(동일한 질의·문서 후보: 캐시 재사용, LLM 재호출 없음)")
        print("\n[선택 문서]")
        for d in result["selected_documents"]:
            print(f"✔ {d['title']} | ID={d['document_id']}")
            print(f"   URL: {d['source_url']}")
            print(f"   선정 근거: {d['reason']}")
        print("\n[제외 문서]")
        for d in result["discarded_documents"]:
            print(f"- {d['title']} | ID={d['document_id']}")
        print(f"\n결과 저장: {result_file}")
        print("안내: 기존 Chroma 색인은 변경하지 않았으며 선별→색인 연결은 후속 작업입니다.")
        return 0
    except Exception as exc:
        msg = str(exc).replace(os.getenv("GMS_KEY", "<redacted-not-present>"), "***") if os.getenv("GMS_KEY") else str(exc)
        print(f"실행 실패: {type(exc).__name__}: {msg[:240]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
