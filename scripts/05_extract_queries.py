"""Day 2 / F2003: 사용자 질문에서 식물별 검색어 추출 (SSAFY GMS).

실행:
  python scripts/05_extract_queries.py --preview
  python scripts/05_extract_queries.py
  python scripts/05_extract_queries.py --plant-id 12963 --question "관음죽 잎끝이 갈색이고 수경재배 중이야"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
DEFAULT_QUESTION = '관음죽을 수경재배하는데 잎끝이 갈색으로 변했어. 왜 그럴까?'
DEFAULT_PLANT_ID = '12963'

SYSTEM_PROMPT = """당신은 실내 식물 관리 자료를 찾아주는 검색어 설계 전문가입니다.
사용자의 질문과 *이미 선택된* 식물을 분석하여 외부 재배·관리 문서를 검색할 검색어를 추출하세요.

규칙:
- **진단하거나 관리법을 지어내지 마세요.** 이 단계는 검색어 추출만 수행합니다.
- 선택된 식물 ID/이름은 변경하지 마세요. 사용자가 다른 식물을 언급해도 선택된 식물 중심으로 작성합니다.
- 모든 검색어는 선택된 식물명과 연결되어야 합니다.
- 질문에서 확인한 증상과 환경(수경재배/화분/빛/물주기 등)을 분리하세요.
- 충분히 알 수 없는 환경을 단정하지 말고 필요한 확인 질문을 0~2개 작성하세요.
- 순수 JSON 객체만 반환하세요. 설명, 마크다운, 코드펜스를 쓰지 마세요.
- 출력 형식: {"plant_id":"문자열", "plant_name":"문자열", "search_queries":["..."], "symptoms":["..."], "environment":["..."], "clarifying_questions":["..."]}
- search_queries는 구체적인 검색어 2~5개, 배열의 모든 값은 문자열이어야 합니다.
"""


def build_user_prompt(plant_id: str, plant_name: str, question: str) -> str:
    return (f'선택 식물 ID: {plant_id}\n선택 식물명: {plant_name}\n'
            f'사용자 질문: {question}\n\n반드시 선택 식물명을 포함한 검색어를 작성하세요.')


def parse_json_text(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith('```'):
        cleaned = re.sub(r'^```(?:json)?\s*|\s*```$', '', cleaned, flags=re.I).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        # 일부 모델의 부연 설명/코드펜스가 있는 경우 JSON 부분만 추출
        decoder = json.JSONDecoder()
        start = cleaned.find('{')
        if start < 0:
            raise ValueError('LLM 응답에서 JSON 객체를 찾을 수 없습니다.')
        data, _ = decoder.raw_decode(cleaned[start:])
    if not isinstance(data, dict):
        raise ValueError('응답 최상위는 JSON 객체여야 합니다.')
    return data


def validate_result(raw: dict, plant_id: str, plant_name: str) -> dict:
    if str(raw.get('plant_id', '')) != plant_id or str(raw.get('plant_name', '')).strip() != plant_name:
        raise ValueError('LLM 응답이 선택한 식물 ID/이름과 일치하지 않습니다.')
    queries = raw.get('search_queries')
    if not isinstance(queries, list) or not all(isinstance(x, str) for x in queries):
        raise ValueError('search_queries는 문자열 배열이어야 합니다.')
    # 항목 자체의 문서는 항상 검색 대상으로: 모델이 누락해도 별도 보장
    mandatory_query = f'{plant_name} 재배 관리'
    result_queries = [mandatory_query]
    for query in queries:
        q = query.strip()
        if not q:
            continue
        if plant_name not in q:
            q = f'{plant_name} {q}'
        if q not in result_queries:
            result_queries.append(q)
    if len(result_queries) < 2:
        raise ValueError('상세 검색어가 부족합니다. 재시도하거나 질문을 구체화하세요.')
    result = {'plant_id':plant_id, 'plant_name':plant_name, 'search_queries':result_queries[:6]}
    for key in ('symptoms', 'environment', 'clarifying_questions'):
        val = raw.get(key, [])
        if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
            raise ValueError(f'{key}는 문자열 배열이어야 합니다.')
        result[key] = [v.strip() for v in val if v.strip()][:2 if key == 'clarifying_questions' else 8]
    return result


def get_plant_name(plant_id: str) -> str:
    path = DATA / 'plants.json'
    if not path.exists():
        raise FileNotFoundError('data/plants.json 파일이 없습니다. 먼저 1일 차 수집 단계를 완료하세요.')
    plants = json.loads(path.read_text(encoding='utf-8'))
    for plant in plants:
        if str(plant.get('plant_id')) == plant_id:
            name = str(plant.get('name') or plant.get('plant_name') or '').strip()
            if name:
                return name
    raise LookupError(f'plant_id={plant_id} 식물을 찾을 수 없습니다.')


def main() -> int:
    parser = argparse.ArgumentParser(description='F2003 식물 관리 문서 검색어 추출')
    parser.add_argument('--plant-id', default=DEFAULT_PLANT_ID)
    parser.add_argument('--question', default=DEFAULT_QUESTION)
    parser.add_argument('--preview', action='store_true', help='LLM 호출 없이 프롬프트만 확인')
    args = parser.parse_args()

    try:
        plant_name = get_plant_name(args.plant_id)
        user_prompt = build_user_prompt(args.plant_id, plant_name, args.question)
        if args.preview:
            print('[검색어 추출 프롬프트 미리보기 - 실제 LLM 호출 없음]')
            print('SYSTEM:\n', SYSTEM_PROMPT)
            print('USER:\n', user_prompt)
            return 0

        from dotenv import load_dotenv
        load_dotenv(ROOT / '.env')
        api_key = os.getenv('GMS_KEY', '').strip()
        if not api_key:
            raise ValueError('GMS_KEY가 없습니다. .env에 SSAFY GMS 인증키를 추가하세요. 농사로 인증키와는 다른 키입니다.')
        from langchain_openai import ChatOpenAI
        model = ChatOpenAI(
            model=os.getenv('GMS_MODEL', 'gpt-5-nano').strip(),
            api_key=api_key,
            base_url=os.getenv('GMS_BASE_URL', 'https://gms.ssafy.io/gmsapi/api.openai.com/v1/').strip(),
            timeout=50,
            max_retries=1,
        )
        from langchain_core.messages import HumanMessage, SystemMessage
        response = model.invoke([SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=user_prompt)])
        content = response.content
        if isinstance(content, list):
            content = '\n'.join(str(part.get('text','')) if isinstance(part,dict) else str(part) for part in content)
        parsed = parse_json_text(str(content))
        result = validate_result(parsed, args.plant_id, plant_name)
        print('[프롬프트 1: 검색어 추출 결과]')
        print(json.dumps(result, ensure_ascii=False, indent=2))
        DATA.mkdir(exist_ok=True)
        path = DATA / 'extracted_queries_example.json'
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'\n결과 저장: {path}')
        print('참고: 아직 후보 문서 선별(F2004)이나 답변 생성(F2007)은 수행하지 않았습니다.')
        return 0
    except Exception as exc:
        # 키·프롬프트·내부 트레이스가 콘솔에 출력되지 않도록 간결한 오류만 표시
        print(f'실행 실패: {type(exc).__name__}: {str(exc)[:240]}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
