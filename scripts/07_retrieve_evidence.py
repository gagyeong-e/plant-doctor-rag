"""F2006: 식물 메타데이터 + 관련 문서 청크를 검색하고 근거 목록으로 병합.

Git Bash:
  python scripts/07_retrieve_evidence.py
  python scripts/07_retrieve_evidence.py --top-k 2
  python scripts/07_retrieve_evidence.py --question "관음죽 잎끝 갈변의 원인은?"

필요한 파일:
- data/plants.json, data/selected_documents_example.json (F2004 결과)
- chroma_db/plant_meta, chroma_db/plant_docs
- settings.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DB_PATH = ROOT / "chroma_db"
DEFAULT_QUESTION = "관음죽을 수경재배하는데 잎끝이 갈색으로 변했어. 왜 그럴까?"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_selected_ids(plant_id: str) -> tuple[set[str] | None, list[dict]]:
    """F2004 선별 결과는 같은 식물/질문 시연에만 적용한다.

    타 식물의 문서는 비교 후보로 표시만 하고, 현재 식물의 관리 근거로 사용하지 않는다.
    """
    path = DATA / "selected_documents_example.json"
    if not path.exists():
        return None, []
    result = read_json(path)
    if str(result.get("plant_id")) != plant_id:
        return None, []
    selected = result.get("selected_documents", [])
    own_ids = {
        str(item["document_id"]) for item in selected
        if str(item.get("plant_id")) == plant_id and item.get("document_id")
    }
    others = [
        item for item in selected if str(item.get("plant_id")) != plant_id
    ]
    return own_ids if own_ids else None, others


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="F2006: 두 컬렉션 근거 검색·병합")
    parser.add_argument("--plant-id", default="12963")
    parser.add_argument("--question", default=DEFAULT_QUESTION)
    parser.add_argument("--top-k", type=int, help="외부 문서 근거 수. 미지정 시 settings.json 사용")
    args = parser.parse_args()

    try:
        if not DB_PATH.is_dir():
            raise FileNotFoundError("chroma_db 폴더가 없습니다. 먼저 03_build_index.py를 실행하세요.")
        settings = read_json(ROOT / "settings.json")
        top_k = args.top_k if args.top_k is not None else int(settings["top_k_external"])
        if not 1 <= top_k <= 20:
            raise ValueError("--top-k는 1~20 범위로 지정하세요.")

        import chromadb
        from sentence_transformers import SentenceTransformer

        client = chromadb.PersistentClient(path=str(DB_PATH))
        meta_col = client.get_collection("plant_meta")
        docs_col = client.get_collection("plant_docs")
        plant_id = str(args.plant_id)

        # F2006: 선택 식물의 메타데이터는 질문과의 유사도에 상관없이 필수 포함.
        base = meta_col.get(
            ids=[f"plant:{plant_id}"], include=["documents", "metadatas"]
        )
        if not base["ids"]:
            raise LookupError(f"식물 ID {plant_id}가 plant_meta 컬렉션에 없습니다.")

        base_meta = (base.get("metadatas") or [{}])[0] or {}
        base_text = (base.get("documents") or [""])[0]
        name = str(base_meta.get("name", plant_id))

        # F2004 예시 파일은 앞 단계의 기본 관음죽 질문 전용이다.
        # 다른 질문에서는 이전 선별 결과를 잘못 재사용하지 않는다.
        own_selection, other_selection = (
            load_selected_ids(plant_id)
            if plant_id == "12963" and args.question == DEFAULT_QUESTION
            else (None, [])
        )

        model = SentenceTransformer(settings["embedding_model"])
        qvec = model.encode([args.question], normalize_embeddings=True).tolist()
        n_results = min(max(top_k * 4, top_k), docs_col.count())
        matches = (
            docs_col.query(
                query_embeddings=qvec,
                n_results=n_results,
                where={"plant_id": plant_id},
                include=["documents", "metadatas", "distances"],
            )
            if n_results > 0 else {"ids":[[]], "documents":[[]], "metadatas":[[]], "distances":[[]]}
        )

        evidence = [
            {
                "number": 1,
                "type": "metadata",
                "plant_id": plant_id,
                "title": str(base_meta.get("title", f"{name} 기본정보")),
                "source_url": str(base_meta.get("source_url", "")),
                "document_id": base["ids"][0],
                "text": base_text,
            }
        ]
        seen_ids = {base["ids"][0]}
        seen_texts = {clean_text(base_text)}

        for doc_id, body, md in zip(
            matches["ids"][0],
            matches["documents"][0],
            matches["metadatas"][0],
        ):
            md = md or {}
            # 타 식물 정보가 섞이지 않도록 방어적으로 재검증.
            if str(md.get("plant_id")) != plant_id:
                continue
            # F2004 선별 결과가 있다면 현재 식물용으로 선택된 문서만 근거에 사용.
            if own_selection is not None and str(md.get("document_id")) not in own_selection:
                continue
            normalized = clean_text(body or "")
            if not normalized or doc_id in seen_ids or normalized in seen_texts:
                continue
            seen_ids.add(doc_id)
            seen_texts.add(normalized)
            evidence.append(
                {
                    "number": len(evidence) + 1,
                    "type": "document",
                    "plant_id": plant_id,
                    "title": str(md.get("title", "")),
                    "source_url": str(md.get("source_url", "")),
                    "document_id": str(md.get("document_id", "")),
                    "chunk_id": str(doc_id),
                    "text": body,
                }
            )
            if len(evidence) - 1 >= top_k:
                break

        result = {
            "plant_id": plant_id,
            "plant_name": name,
            "question": args.question,
            "top_k_external": top_k,
            "f2004_selection_applied": own_selection is not None,
            "external_evidence_count": len(evidence) - 1,
            "evidence": evidence,
            "note": (
                "현재는 근거 검색·병합 테스트이며 LLM 답변 생성은 하지 않음. "
                "타 식물 문서의 관리법은 선택 식물에 대한 직접 근거로 사용하지 않음."
            ),
        }

        DATA.mkdir(parents=True, exist_ok=True)
        outfile = DATA / "retrieval_example.json"
        outfile.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("[F2006: 두 컬렉션 근거 병합 결과]")
        print(f"선택 식물: {name} (ID={plant_id})")
        print(f"질문: {args.question}")
        print(f"메타데이터 1건 + 외부 문서 청크 {len(evidence)-1}건")
        print(f"설정된 외부 근거 Top-k: {top_k}")
        print(f"F2004 선별 결과 적용: {'예' if own_selection is not None else '아니오'}")

        for item in evidence:
            print(f"\n[근거 {item['number']}] {item['title']} ({item['type']})")
            print(f"URL: {item['source_url']}")
            print(f"본문: {clean_text(item['text'])[:330]}")

        if other_selection:
            print("\n[참고] F2004에서 선택한 다른 식물 문서 "
                  f"{len(other_selection)}건은 현재 식물의 관리 근거에서 제외했습니다.")
        if len(evidence) == 1:
            print("\n검색된 외부 문서가 부족합니다. 상세 답변 대신 근거 부족 안내가 필요합니다.")
        print(f"\n결과 저장: {outfile}")
        print("※ 이 단계는 F2006 검색·병합 실습이며 F2004의 선별→사전 색인 흐름과 "
              "F2007 LangGraph 답변 생성은 다음 단계에서 연결합니다.")
        return 0
    except Exception as exc:
        print(f"실행 실패: {type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
