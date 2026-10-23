"""F2004→F2005: 외부 문서 후보 선별 후 선정 문서만 청킹·증분 upsert.

기본 사용 (Git Bash, 프로젝트 최상위 폴더):
  python scripts/11_select_index_documents.py --preview
  python scripts/11_select_index_documents.py
  python scripts/11_select_index_documents.py  # 재실행 중복 건수 확인

다른 식물 테스트:
  python scripts/11_select_index_documents.py --plant-id 16449 --question "몬스테라의 잎 관리와 적절한 햇빛은?"

!!! 기존 03_build_index.py는 두 컬렉션을 삭제 후 재생성하므로 여기서 사용하지 않는다 !!!
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rag_core.consultation import existing_script, extract, select_docs
from rag_core.document_sources import all_source_documents, candidate_documents
from rag_core.graph import make_model
from rag_core.retrieval import DATA, DB_PATH, DEMO_QUESTION, load_json


def get_plant(plant_id: str) -> dict:
    for plant in load_json(DATA / "plants.json"):
        if str(plant.get("plant_id")) == str(plant_id):
            return plant
    raise LookupError(f"식물 {plant_id}는 plants.json에 없습니다.")


def extraction_for(plant_id: str, question: str, plant_name: str, *, preview: bool, fresh: bool):
    """관음죽 기본 질문은 이미 F2003에서 추출한 검증 파일을 재사용."""
    example_path = DATA / "extracted_queries_example.json"
    if plant_id == "12963" and question == DEMO_QUESTION and not fresh and example_path.exists():
        old = load_json(example_path)
        if str(old.get("plant_id")) == plant_id:
            return old, "이전 F2003 실험 결과 재사용", True
    if preview:
        # 미리보기에서는 LLM을 부르지 않는다. 실제 색인 시 F2003로 새로 추출.
        obj = {"plant_id": plant_id, "plant_name": plant_name,
               "search_queries": [f"{plant_name} 재배 관리", question],
               "symptoms": [], "environment": []}
        return obj, "미리보기 임시 검색어 (LLM 호출 없음)", False
    extraction, hit = extract(plant_id, plant_name, question, make_model())
    return extraction, "F2003 캐시" if hit else "F2003 GMS 새 추출", hit


def safe_index(selected_docs: list[dict], *, chunk_size: int, chunk_overlap: int):
    """오래된 동일 문서 청크만 갱신. 다른 식물·다른 문서의 색인은 그대로."""
    if not DB_PATH.is_dir():
        raise FileNotFoundError("chroma_db가 없습니다. 기존 ChromaDB 색인을 먼저 준비하세요.")
    import chromadb
    from sentence_transformers import SentenceTransformer
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    client = chromadb.PersistentClient(path=str(DB_PATH))
    col = client.get_collection("plant_docs")
    meta_col = client.get_collection("plant_meta")
    if meta_col.count() < 100:
        raise RuntimeError("plant_meta 색인이 비정상적으로 적습니다. 중단합니다.")

    settings = load_json(ROOT / "settings.json")
    model = SentenceTransformer(str(settings["embedding_model"]))
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size, chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    before = col.count()
    by_doc = []
    all_new = 0
    for doc in selected_docs:
        pid = str(doc["plant_id"])
        did = str(doc["document_id"])
        # 현재 식물 또는 타 식물의 원문은 항상 자기 소유 식물 ID로만 색인.
        if not meta_col.get(ids=[f"plant:{pid}"], include=[])["ids"]:
            raise LookupError(f"{did}의 식물 ID {pid}가 plant_meta에 존재하지 않습니다.")
        parts = splitter.split_text(str(doc["text"]).strip())
        if not parts:
            continue
        ids = [f"{pid}:{did}:{i:03d}" for i in range(len(parts))]
        where = {"$and": [{"plant_id": pid}, {"document_id": did}]}
        original_ids = set(col.get(where=where, include=[])["ids"])
        source_type = str(doc.get("source_type") or "외부 설명 문서")
        metas = []
        for i, _ in enumerate(parts):
            md = {
                "plant_id": pid,
                "plant_name": str(doc.get("plant_name", "")),
                "source_type": source_type,
                "document_id": did,
                "title": str(doc.get("title", "")),
                "source_url": str(doc.get("source_url", "")),
                "chunk_index": i,
                "f2004_selected": True,
            }
            if source_type == "한국어 위키백과":
                md.update({
                    "license": str(doc.get("license", "CC BY-SA")),
                    "license_url": str(doc.get("license_url", "")),
                    "attribution_url": str(doc.get("attribution_url", "")),
                    "revision_id": str(doc.get("revision_id", "")),
                })
            metas.append(md)
        embeddings = model.encode(parts, normalize_embeddings=True, show_progress_bar=False).tolist()
        col.upsert(ids=ids, documents=parts, metadatas=metas, embeddings=embeddings)
        stale = sorted(original_ids - set(ids))
        if stale:
            col.delete(ids=stale)
        by_doc.append({
            "document_id": did, "plant_id": pid, "title": str(doc.get("title", "")),
            "source_type": source_type, "source_url": str(doc.get("source_url", "")),
            "chunks": len(parts), "previous_chunks": len(original_ids), "removed_stale_chunks": len(stale),
        })
        all_new += len(parts)
        print(f"  ✓ [{pid}] {doc.get('title')} / 새 청크 {len(parts)}건, 이전 청크 {len(original_ids)}건")
    after = col.count()
    return {"before_count": before, "after_count": after, "delta": after - before,
            "upserted_chunks": all_new, "documents": by_doc,
            "plant_meta_count_unchanged": meta_col.count()}


def main():
    parser = argparse.ArgumentParser(description="F2004/5 선정 외부 문서 → 청킹 → ChromaDB 증분 색인")
    parser.add_argument("--plant-id", default="12963")
    parser.add_argument("--question", default=DEMO_QUESTION)
    parser.add_argument("--preview", action="store_true", help="GMS 호출이나 ChromaDB 갱신 없이 후보만 확인")
    parser.add_argument("--fresh-extraction", action="store_true", help="기존 F2003 예제 재사용 대신 GMS 재실행")
    parser.add_argument("--chunk-size", type=int, default=None)
    parser.add_argument("--chunk-overlap", type=int, default=None)
    args = parser.parse_args()
    pid = str(args.plant_id).strip()
    cfg = load_json(ROOT / "settings.json")
    size = args.chunk_size if args.chunk_size is not None else int(cfg.get("chunk_size", 500))
    overlap = args.chunk_overlap if args.chunk_overlap is not None else int(cfg.get("chunk_overlap", 80))
    if size < 100 or size > 5000 or overlap < 0 or overlap >= size:
        raise ValueError("청크 크기는 100~5000, 중복은 0 이상 청크 크기 미만이어야 합니다.")
    plant = get_plant(pid)
    name = str(plant.get("name", ""))
    extraction, extraction_source, extraction_cached = extraction_for(
        pid, args.question, name, preview=args.preview, fresh=args.fresh_extraction)
    script06 = existing_script("06_select_documents.py")
    candidates = candidate_documents(extraction, script06.rank_candidates)
    print(f"[F2004] {name}({pid}) / 검색어 추출: {extraction_source}")
    print(f"후보 총 {len(candidates)}건 (농사로+위키백과; 대상 식물 원문은 필수)")
    for d in candidates:
        print(f"  - {d.get('document_id')} | {d.get('plant_name')} | {d.get('title')}")
    if args.preview:
        print("[미리보기] GMS를 호출하거나 DB를 수정하지 않았습니다.")
        print(f"설정 청크 크기 {size}, overlap {overlap}. 실제 실행하려면 --preview 없이 다시 실행하세요.")
        return 0

    # 런타임 상담에서도 사용되는 동일한 프롬프트2 + 캐시를 이용한다.
    selection, selection_cached = select_docs(extraction, make_model())
    pool = {str(d["document_id"]): d for d in all_source_documents()}
    selected_list = selection["selected_documents"]
    selected_ids = [str(d["document_id"]) for d in selected_list]
    selected_docs = [pool[x] for x in selected_ids if x in pool]
    # 자신의 원문은 LLM이 빼거나 누락하더라도 필수 색인.
    own_ids = {str(d["document_id"]) for d in candidates if str(d.get("plant_id")) == pid}
    if not own_ids.issubset(set(selected_ids)):
        raise RuntimeError("F2004 필수 문서가 선별되지 않았습니다. DB 갱신을 중단합니다.")
    if len(selected_docs) != len(selected_ids):
        raise RuntimeError("F2004 결과와 원문 ID가 다릅니다. DB 갱신을 중단합니다.")
    print(f"[선별 결과] 선택 {selection['selected_count']}건 / 제외 {selection['discarded_count']}건")
    if selection_cached:
        print("(선별 캐시 재사용: GMS 프롬프트 2 재호출 없음)")
    for d in selected_list:
        print(f"  ✔ {d['title']} / {d['document_id']}")
    for d in selection['discarded_documents']:
        print(f"  ✕ {d['title']} / {d['document_id']}")
    print(f"[F2005] 청크 size={size} / overlap={overlap} / plant_docs만 증분 색인")
    counts = safe_index(selected_docs, chunk_size=size, chunk_overlap=overlap)
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "plant_id": pid, "plant_name": name, "question": args.question,
        "extraction_source": extraction_source, "extraction_cache_hit": extraction_cached,
        "selection_cache_hit": selection_cached,
        "candidate_count": selection["candidate_count"],
        "selected_count": selection["selected_count"],
        "discarded_count": selection["discarded_count"],
        "mandatory_target_document_ids": sorted(own_ids),
        "selected": selected_list, "discarded": selection["discarded_documents"],
        "chunk_size": size, "chunk_overlap": overlap,
        "index": counts,
        "note": (
            "기존 217개 상세 문서 색인은 보존하고, 이번에 프롬프트2로 선택한 문서만 "
            "새로 upsert했습니다. 기존에 전량 색인된 미선별 농사로 원문은 남아 있으므로 "
            "전체 plant_docs가 선택 문서만 담는다는 의미는 아닙니다. "
            "전체 상담 모드에서는 해당 질문의 선택된 자체 문서 ID로 검색을 제한합니다."
        ),
    }
    path = DATA / "f2004_f2005_index_report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[색인 건수] plant_docs: {counts['before_count']} → {counts['after_count']} (차이 {counts['delta']:+d})")
    print(f"[유지 확인] plant_meta: {counts['plant_meta_count_unchanged']}")
    print(f"[결과 저장] {path}")
    print("[검증] 동일 명령을 한 번 더 실행하면 색인 건수가 늘지 않아야 합니다.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        raw = str(exc)
        key = os.getenv("GMS_KEY", "")
        if key:
            raw = raw.replace(key, "[REDACTED]")
        print(f"실행 실패: {type(exc).__name__}: {raw[:230]}", file=sys.stderr)
        raise SystemExit(1)
