"""초록 주치의 제출 전 읽기 전용 점검.

- 프로젝트 파일/데이터/ChromaDB를 수정하지 않음
- 실제 API를 호출하지 않음
- .env, 키의 실제 값, 문서 원문을 출력하지 않음
- Git Bash: python scripts/17_submission_preflight.py
"""
from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PASS, WARN, FAIL = "PASS", "CHECK", "FAIL"
results = []


def report(status: str, name: str, details: str = "") -> None:
    results.append((status, name, details))
    print(f"[{status}] {name}" + (f" — {details}" if details else ""))


def json_file(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def safe_import_chromadb():
    try:
        import chromadb
        return chromadb
    except Exception:
        return None


def main():
    print("=== 초록 주치의 최종 QA 사전점검 (읽기 전용) ===")
    required = [
        "app_fast.py", "settings.json", ".env.example",
        "scripts/01_collect_plants.py", "scripts/03_build_index.py",
        "scripts/05_extract_queries.py", "scripts/06_select_documents.py",
        "scripts/11_select_index_documents.py", "scripts/12_verify_external_index.py",
        "rag_core/graph.py", "rag_core/consultation.py", "rag_core/consult_graph.py",
        "rag_core/fast_consult_graph.py", "rag_core/optimized_generation.py",
        "rag_core/plant_finder.py", "rag_core/retrieval.py",
        "rag_core/document_sources.py", "rag_core/source_citations.py",
        "data/plants.json", "data/plant_documents.json",
    ]
    missing = [x for x in required if not (ROOT / x).is_file()]
    report(PASS if not missing else FAIL, "핵심 파일 존재", "모두 있음" if not missing else "누락: " + ", ".join(missing[:12]))

    # 문법 검사만 실시: py_compile과 달리 pycache 파일 생성 없음
    checked, broken = 0, []
    for p in list((ROOT / "scripts").glob("*.py")) + list((ROOT / "rag_core").glob("*.py")) + [ROOT / "app_fast.py"]:
        if p.is_file():
            try:
                ast.parse(p.read_text(encoding="utf-8-sig"), filename=p.name)
                checked += 1
            except (SyntaxError, UnicodeError) as exc:
                broken.append(p.name + ": " + type(exc).__name__)
    report(PASS if not broken else FAIL, "Python 문법 검사", f"정상 {checked}개" if not broken else ", ".join(broken))

    try:
        plants = json_file(DATA / "plants.json")
        ids = [str(p.get("plant_id", "")) for p in plants] if isinstance(plants, list) else []
        report(PASS if len(ids) >= 100 and len(set(ids)) == len(ids) else FAIL,
               "식물 메타데이터 수·ID 중복", f"레코드 {len(ids)}건 / 고유 ID {len(set(ids))}건")
    except (OSError, json.JSONDecodeError) as exc:
        report(FAIL, "식물 메타데이터", type(exc).__name__)

    try:
        docs = json_file(DATA / "plant_documents.json")
        report(PASS if isinstance(docs, list) and len(docs) >= 100 else FAIL,
               "농사로 상세 문서", f"{len(docs)}건" if isinstance(docs, list) else "리스트 아님")
    except (OSError, json.JSONDecodeError) as exc:
        report(FAIL, "농사로 상세 문서", type(exc).__name__)

    chromadb = safe_import_chromadb()
    db_dir = ROOT / "chroma_db"
    if not db_dir.is_dir():
        report(WARN, "ChromaDB", "폴더 없음: DB 미포함 제출이면 재구성 절차를 제공해야 함")
    elif chromadb is None:
        report(WARN, "ChromaDB", "chromadb 패키지 없음: 설치 후 다시 점검")
    else:
        try:
            client = chromadb.PersistentClient(path=str(db_dir))
            mc = client.get_collection("plant_meta")
            dc = client.get_collection("plant_docs")
            meta_n, docs_n = mc.count(), dc.count()
            report(PASS if meta_n >= 100 else FAIL, "ChromaDB 컬렉션", f"plant_meta={meta_n}, plant_docs={docs_n}")
            if meta_n != 217 or docs_n != 276:
                report(WARN, "마지막 실험 수치와 차이", "현재 색인 수가 예전 검증값(217 / 276)과 다름; 원인이 의도적인지 점검")
            found = dc.get(where={"plant_id": "12963"}, include=["metadatas"])
            metas = found.get("metadatas") or []
            sources = sorted({str(m.get("source_type") or "") for m in metas if isinstance(m, dict)})
            report(PASS if len(sources) >= 3 else WARN, "관음죽 외부 출처 종류", ", ".join(sources) or "해당 청크 없음")
        except Exception as exc:
            report(FAIL, "ChromaDB 읽기", type(exc).__name__ + ": 컬렉션 또는 경로 확인 필요")

    # 실제 비밀키 자체와 .env 내용은 절대 출력하지 않음.
    env = ROOT / ".env"
    report(WARN, "실제 .env 파일", "로컬에서만 보관, 최종 ZIP에 제외" if env.exists() else "로컬 .env 없음; 실행 시 별도 설정 필요")
    ig = ROOT / ".gitignore"
    try:
        txt = ig.read_text(encoding="utf-8")
        has_env = ".env" in txt
        has_venv = ".venv" in txt
        report(PASS if has_env and has_venv else WARN, ".gitignore", ".env / .venv 제외 규칙 확인" if has_env and has_venv else "키·가상환경 제외 규칙을 확인")
    except OSError:
        report(WARN, ".gitignore", "없음")

    # 권리·내용·오류 시나리오: 자동으로 통과 판정할 수 없는 수동 QA.
    report(WARN, "수동 필수 QA", "식물별 대화 복원, 검색→상담 연결, 키/색인 누락, 무인용 안내, 출처 권리조건 확인")
    print("\n=== 요약 ===")
    print("PASS:", sum(x[0] == PASS for x in results),
          "CHECK:", sum(x[0] == WARN for x in results),
          "FAIL:", sum(x[0] == FAIL for x in results))
    print("이 스크립트는 코드를 고치거나 색인을 다시 만들지 않습니다.")
    return 1 if any(x[0] == FAIL for x in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
