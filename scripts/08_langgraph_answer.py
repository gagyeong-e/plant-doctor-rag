"""LangGraph 실제 질문 -> Chroma 근거 검색 -> GMS 답변 생성 -> 인용 검증."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag_core.retrieval import DATA, DEMO_QUESTION


def main() -> int:
    parser = argparse.ArgumentParser(description="F2007-F2008: LangGraph 근거 기반 답변")
    parser.add_argument("--plant-id", default="12963")
    parser.add_argument("--question", default=DEMO_QUESTION)
    parser.add_argument("--top-k", type=int, default=None, help="외부 문서 근거 개수")
    parser.add_argument("--preview", action="store_true", help="GMS 호출 없이 retrieve 결과만 확인")
    args = parser.parse_args()

    try:
        from rag_core.graph import build_graph
        from rag_core.retrieval import retrieve_evidence

        graph = build_graph()
        DATA.mkdir(parents=True, exist_ok=True)
        diagram_path = DATA / "rag_graph.mmd"
        diagram_path.write_text(graph.get_graph().draw_mermaid(), encoding="utf-8")
        print("[LangGraph 구성] START -> retrieve -> generate -> END")
        print(f"그래프 구조 저장: {diagram_path}")

        if args.preview:
            result = retrieve_evidence(args.plant_id, args.question, args.top_k)
            print(f"[미리보기] {result['plant_name']} / 근거 {len(result['evidence'])}건")
            for e in result["evidence"]:
                print(f"[근거 {e['number']}] {e['title']} ({e['type']})")
            print("GMS 미호출. 실제 답변은 --preview 없이 실행하세요.")
            return 0

        graph_input = {"plant_id": args.plant_id, "question": args.question}
        if args.top_k is not None:
            graph_input["top_k_external"] = args.top_k
        result = graph.invoke(graph_input)
        print(f"\n[질문] {result.get('plant_name', args.plant_id)}: {args.question}")
        print("\n[답변 생성 결과]\n" + result["answer"])
        print("\n[답변에서 실제로 인용한 출처]")
        if not result.get("used_sources"):
            print("출처 없음 - 검증 가능한 인용이 생성되지 않았습니다.")
        else:
            for item in result["used_sources"]:
                print(f"[근거 {item['number']}] [{item['type']}] {item['title']}")
                print(f"  URL: {item['source_url'] or '별도 URL 없음'}")
        print(f"\n인용 검증: {result.get('citation_check', '미확인')}")
        save_path = DATA / "rag_answer_example.json"
        save_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"결과 저장: {save_path}")
        return 0
    except Exception as exc:
        # 실제 키가 오류 메시지에 노출되는 것 방지
        key = os.getenv("GMS_KEY", "")
        details = str(exc)
        if key:
            details = details.replace(key, "***")
        print(f"실행 실패: {type(exc).__name__}: {details[:240]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
