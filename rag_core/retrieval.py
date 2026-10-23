"""F2006: 두 ChromaDB 컬렉션을 검색하고 식물별 근거를 병합.

기존 07_retrieve_evidence.py의 컬렉션 구조를 그대로 사용한다.
위키백과 자료 추가 시에도 plant_docs 컬렉션을 사용하도록 설계.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DB_PATH = ROOT / "chroma_db"

# 기존 06_select_documents.py의 관음죽 데모 질문과 07 코드에 맞춘 범위.
DEMO_QUESTION = "관음죽을 수경재배하는데 잎끝이 갈색으로 변했어. 왜 그럴까?"


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def settings() -> dict:
    return load_json(ROOT / "settings.json")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


@lru_cache(maxsize=2)
def embedding_model(model_name: str):
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(model_name)


def demo_selected_document_ids(plant_id: str, question: str) -> set[str] | None:
    """기존 F2004 실험 결과는 정확히 해당 식물+질문일 때만 사용.

    데모 파일을 다른 질문/식물에 잘못 재활용하지 않는다.
    위키 문서까지 실시간 후보선별하는 기능은 후속 통합 과제.
    """
    if plant_id != "12963" or question != DEMO_QUESTION:
        return None
    path = DATA / "selected_documents_example.json"
    if not path.exists():
        return None
    saved = load_json(path)
    if str(saved.get("plant_id")) != plant_id:
        return None
    selected = {
        str(item["document_id"])
        for item in saved.get("selected_documents", [])
        if str(item.get("plant_id")) == plant_id and item.get("document_id")
    }
    return selected if selected else None


def retrieve_evidence(plant_id: str, question: str, top_k_external: int | None = None,
                      allowed_doc_ids: list[str] | set[str] | None = None) -> dict:
    if not DB_PATH.is_dir():
        raise FileNotFoundError("chroma_db 폴더가 없습니다. 먼저 03_build_index.py를 실행하세요.")
    cfg = settings()
    k = int(top_k_external if top_k_external is not None else cfg.get("top_k_external", 4))
    if not 1 <= k <= 20:
        raise ValueError("외부 근거 Top-k는 1~20이어야 합니다.")
    if not question.strip():
        raise ValueError("질문이 비어 있습니다.")

    import chromadb
    client = chromadb.PersistentClient(path=str(DB_PATH))
    meta_col = client.get_collection("plant_meta")
    docs_col = client.get_collection("plant_docs")

    plant_id = str(plant_id)
    meta = meta_col.get(ids=[f"plant:{plant_id}"], include=["documents", "metadatas"])
    if not meta["ids"]:
        raise LookupError(f"식물 ID {plant_id}에 해당하는 색인 정보가 없습니다.")
    meta_record = (meta.get("metadatas") or [{}])[0] or {}
    meta_text = (meta.get("documents") or [""])[0]
    plant_name = str(meta_record.get("name") or plant_id)
    evidence = [{
        "number": 1,
        "type": "metadata",
        "plant_id": plant_id,
        "title": str(meta_record.get("title") or f"{plant_name} 기본정보"),
        "source_url": str(meta_record.get("source_url") or ""),
        "document_id": str(meta["ids"][0]),
        "text": meta_text,
    }]

    # 질문과 식물명을 같이 임베딩하면 타 식물 문서 검색을 줄이면서 질의를 명확히 할 수 있다.
    model = embedding_model(str(cfg["embedding_model"]))
    vector = model.encode([f"{plant_name} {question}"], normalize_embeddings=True).tolist()
    matching_doc_count = docs_col.count()  # 다중 문서 분할 후에도 안전한 상한
    selected_ids = set(str(x) for x in allowed_doc_ids) if allowed_doc_ids is not None else None
    # F2004 전체 상담 모드: 선별 결과를 검색 AFTER가 아닌 BEFORE에 필터링.
    # 따라서 사전 색인된 다른 문서가 top-k 자리를 차지하는 문제를 막는다.
    where = {"plant_id": plant_id}
    if selected_ids is not None and selected_ids:
        where = {"$and": [{"plant_id": plant_id},
                           {"document_id": {"$in": sorted(selected_ids)}}]}
    if matching_doc_count > 0 and (selected_ids is None or selected_ids):
        matches = docs_col.query(
            query_embeddings=vector,
            n_results=min(max(k * 5, k), matching_doc_count),
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        seen_chunks = {evidence[0]["document_id"]}
        seen_texts = {normalize(meta_text)}
        rows = zip(
            matches.get("ids", [[]])[0],
            matches.get("documents", [[]])[0],
            matches.get("metadatas", [[]])[0],
        )
        for chunk_id, body, md in rows:
            md = md or {}
            # 타 식물 문서가 관음죽 전용 사실인 것처럼 보이지 않도록 원칙적으로 분리.
            if str(md.get("plant_id")) != plant_id:
                continue
            doc_id = str(md.get("document_id") or "")
            if selected_ids is not None and doc_id not in selected_ids:
                continue
            text = normalize(body)
            if not text or chunk_id in seen_chunks or text in seen_texts:
                continue
            seen_chunks.add(chunk_id)
            seen_texts.add(text)
            evidence.append({
                "number": len(evidence) + 1,
                "type": "document",
                "plant_id": plant_id,
                "title": str(md.get("title") or "상세 문서"),
                "source_url": str(md.get("source_url") or ""),
                "document_id": doc_id,
                "chunk_id": str(chunk_id),
                "source_type": str(md.get("source_type") or "외부 설명 문서"),
                "text": body,
            })
            if len(evidence) - 1 >= k:
                break

    return {
        "plant_id": plant_id,
        "plant_name": plant_name,
        "question": question,
        "top_k_external": k,
        "f2004_demo_selection_applied": selected_ids is not None,
        "evidence": evidence,
    }
