"""전체 상담 F2003·F2004 JSON 문제 분리 검사. API 키·원문 응답 미출력.

Git Bash: python scripts/14_test_planning_json.py
같은 질문이면 캐시를 재사용합니다.
"""
from __future__ import annotations
import argparse
import sys
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rag_core.consultation import existing_script, extract, select_docs
from rag_core.graph import make_model
from rag_core.retrieval import DATA, load_json

DEFAULT_QUESTION = '관음죽의 학명과 특징, 수경재배할 때 잎끝이 갈색으로 변하는 원인을 근거와 함께 알려줘.'


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--plant-id', default='12963')
    cli.add_argument('--question', default=DEFAULT_QUESTION)
    args = cli.parse_args()
    plants = load_json(DATA / 'plants.json')
    chosen = next((p for p in plants if str(p.get('plant_id')) == args.plant_id), None)
    if not chosen:
        raise LookupError('선택 식물이 없습니다.')
    name = str(chosen.get('name') or chosen.get('plant_name'))
    model = make_model()
    print(f'[전체 상담 진단] {name}({args.plant_id})', flush=True)
    started = perf_counter()
    try:
        extracted, qcache = extract(args.plant_id, name, args.question, model)
        print(f'✅ F2003 검색어 추출 성공 / 검색어 {len(extracted.get("search_queries", []))}개 / '
              f'캐시 {"사용" if qcache else "새 생성"} / {perf_counter()-started:.1f}초', flush=True)
    except Exception as exc:
        print(f'❌ F2003 실패: {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
        return 1
    t2 = perf_counter()
    try:
        selected, scache = select_docs(extracted, model)
        print(f'✅ F2004 문서 선별 성공 / 후보 {selected["candidate_count"]}개 · '
              f'선택 {selected["selected_count"]}개 / 캐시 {"사용" if scache else "새 생성"} / '
              f'{perf_counter()-t2:.1f}초', flush=True)
        print('선택 문서: ' + ', '.join(str(x['document_id']) for x in selected['selected_documents']),
              flush=True)
    except Exception as exc:
        print(f'❌ F2004 실패: {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
        return 1
    print('✅ 전체 상담 계획 단계 통과. 이제 웹앱에서 빠른 상담 OFF로 테스트하세요.', flush=True)
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
