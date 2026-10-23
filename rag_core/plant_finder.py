"""F2011: 한국어 자연어 조건 → ChromaDB plant_meta 검색 → 실제 메타데이터 엄격 검증.

지원 예시:
- 햇빛이 적고 물을 자주 안 줘도 되는 식물
- 초보자도 키우기 쉬운 식물
- 햇빛이 잘 드는 곳에서 키우기 좋은 식물

지원하지 않는 조건은 임의로 추정하지 않는다. 예: 반려동물 독성, 꽃 색, 가격 등.
LLM/API 호출 없음. 217건 규모 데이터의 구조화 검증에 적합.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from .retrieval import DATA, DB_PATH, embedding_model, load_json, settings

SUPPORTED = {
    'low_light': '햇빛이 적은 환경',
    'bright_light': '밝은 햇빛 환경',
    'less_watering': '물을 자주 주지 않아도 되는 편',
    'easy_care': '초보자도 관리하기 쉬운 편',
}

SAMPLE_QUERIES = [
    '햇빛이 적고 물을 자주 안 줘도 되는 식물',
    '초보자도 키우기 쉬운 식물',
    '햇빛이 잘 드는 곳에서 키울 식물',
]


def extract_conditions(query: str) -> dict[str, bool]:
    """확실한 한국어 단서만 조건으로 추출. 허용되지 않는 해석은 배제."""
    q = re.sub(r'\s+', ' ', str(query or '').strip().lower())
    low_light = bool(re.search(
        r'햇빛.{0,9}(적|부족|없|안\s*들|거의\s*없|필요\s*없|많이\s*필요\s*없)'
        r'|빛.{0,6}(적|부족|없|안\s*들|안\s*드)'
        r'|그늘|반음지|음지|저조도|어두운|북향', q
    ))
    bright_light = bool(re.search(
        r'햇빛.{0,7}(많|잘\s*들|잘\s*드|풍부|충분)|양지|고광도|햇볕.{0,7}(좋|많|잘\s*들|잘\s*드)', q
    )) and not low_light
    less_water = bool(re.search(
        r'물.{0,13}(자주\s*(?:안|못|않)|자주\s*주지\s*않|자주\s*안\s*줘|적게|거의\s*안|덜\s*줘|많이\s*안|잘\s*안\s*줘|많이\s*필요\s*없)'
        r'|물주기.{0,10}(적|드물|뜸|간격.{0,2}길|자주.{0,3}(?:안|못))'
        r'|가끔\s*물|건조.{0,8}(잘\s*견디|강)|물\s*적게', q
    ))
    easy_care = bool(re.search(r'초보|입문|키우기\s*쉬|관리.{0,6}쉬|손\s*안\s*가|손이\s*덜\s*가', q))
    return {k:v for k,v in {
        'low_light': low_light,
        'bright_light': bright_light,
        'less_watering': less_water,
        'easy_care': easy_care,
    }.items() if v}


def normal(text: Any) -> str:
    return (str(text or '').lower().replace(' ', '').replace(',', '')
            .replace('∼','~').replace('–','~').replace('-','~'))


def light_ok(p: dict, low: bool) -> bool:
    text = normal(p.get('light_requirement'))
    if not text: return False
    if low:
        return any(t in text for t in ('낮은광도', '저광도', '300~800lux', '음지', '반그늘', '반음지'))
    return any(t in text for t in ('높은광도', '고광도', '1500~10000lux', '양지'))


def water_ok(p: dict) -> bool:
    """봄·여름 둘 다 흙이 충분히 말랐을 때 물을 주는 경우에만 인정.

    '토양 표면이 말랐을 때'는 '물을 자주 주지 않아도 됨'의 근거로 인정하지 않음.
    수경재배에 그대로 일반화할 수 없음.
    """
    fields = ('watering_spring', 'watering_summer')
    dry_patterns = (
        '흙대부분말랐을때', '흙이대부분말랐을때', '흙이거의말랐을때',
        '흙이완전히말랐을때', '흙전체가말랐을때', '토양대부분말랐을때',
        '토양이대부분말랐을때', '완전히마른뒤', '완전히말랐을때',
        '화분흙대부분말랐을때', '화분흙이대부분말랐을때',
    )
    values = [normal(p.get(f)) for f in fields]
    return all(value and any(pattern in value for pattern in dry_patterns) for value in values)


def care_ok(p: dict) -> bool:
    text=normal(p.get('care_level'))
    return any(x in text for x in ('초보자','초보','쉬움','쉬운','낮음','쉽게')) and not any(x in text for x in ('경험자','전문가'))


def reasons_for(p: dict, constraints: dict[str, bool]) -> tuple[bool,list[dict]]:
    reasons=[]
    for key in constraints:
        if key in ('low_light','bright_light'):
            field='light_requirement'
            match=light_ok(p, key=='low_light')
            label='광량'
            value=str(p.get(field) or '').strip()
        elif key == 'less_watering':
            match=water_ok(p)
            label='봄·여름 물주기'
            value=f"봄: {p.get('watering_spring') or '정보 없음'} / 여름: {p.get('watering_summer') or '정보 없음'}"
        elif key == 'easy_care':
            match=care_ok(p)
            label='관리 난이도'
            value=str(p.get('care_level') or '').strip()
        else:
            return False, []
        if not match:
            return False, []
        reasons.append({'condition':SUPPORTED[key], 'field_label':label, 'source_value':value})
    return bool(reasons), reasons


@lru_cache(maxsize=1)
def _plants() -> dict[str,dict]:
    path=DATA/'plants.json'
    if not path.is_file():
        raise FileNotFoundError('data/plants.json이 없습니다.')
    raw=load_json(path)
    return {str(p['plant_id']):p for p in raw if p.get('plant_id')}


def condition_alternatives(plants: dict[str, dict], indexed_ids: list[str],
                           conditions: dict[str, bool], top_n: int = 4) -> list[dict]:
    """복합 조건에 정확히 부합하는 후보가 0건일 때, 조건별 검증 후보 표시.

    대체 식물은 모든 조건을 만족한다고 주장하지 않는다.
    기존에 점검한 필드에 근거해 각 조건만 따로 검증한다.
    """
    groups = []
    for key in conditions:
        matched_items = []
        for pid in indexed_ids:
            plant = plants.get(pid)
            if not plant:
                continue
            matched, reasons = reasons_for(plant, {key: True})
            if not matched:
                continue
            matched_items.append({
                'plant_id': pid,
                'name': str(plant.get('name') or pid),
                'scientific_name': str(plant.get('scientific_name') or ''),
                'source_url': str(plant.get('source_url') or ''),
                'reasons': reasons,
            })
        groups.append({
            'condition': SUPPORTED[key],
            'matched_total': len(matched_items),
            'results': matched_items[:max(1,min(20,int(top_n)))],
        })
    return groups


def search_plants(query: str, top_n: int=6) -> dict:
    """색인(ChromaDB)에서 후보 검색 후 실제 메타데이터로 모든 조건을 재검증."""
    query=str(query or '').strip()
    if not query:
        return {'query':query, 'conditions':[], 'results':[], 'matched_total':0,
                'message':'찾고 싶은 식물 조건을 입력해 주세요.'}
    constraints=extract_conditions(query)
    if not constraints:
        return {'query':query, 'conditions':[], 'results':[], 'matched_total':0,
                'message':('현재는 햇빛이 적은 환경, 햇빛이 많은 환경, 물주기 빈도, '
                           '관리 난이도 조건을 지원해요. 반려동물 독성·가격 등은 데이터로 확인할 수 없어 추천하지 않아요.')}
    if not DB_PATH.is_dir():
        raise FileNotFoundError('chroma_db/ 디렉터리가 없습니다.')
    import chromadb
    cfg=settings()
    client=chromadb.PersistentClient(path=str(DB_PATH))
    col=client.get_collection('plant_meta')
    if col.count()==0:
        raise LookupError('plant_meta 컬렉션이 비어 있습니다.')
    # ChromaDB의 query(n_results=count())가 전체 레코드를 반드시 반환한다고
    # 가정하지 않는다. 데이터가 217건이므로 get()으로 전체 색인·임베딩을
    # 수집한 뒤, 직접 코사인 유사도로 정렬하여 누락 없이 조건을 검증한다.
    # 임베딩은 색인할 때 정규화하여 저장했으므로 dot product = cosine similarity.
    full_index = col.get(include=['metadatas', 'embeddings'])
    raw_ids = full_index.get('ids') or []
    raw_metas = full_index.get('metadatas')
    raw_vectors = full_index.get('embeddings')
    if raw_metas is None or raw_vectors is None:
        raise RuntimeError('메타데이터/임베딩을 가져오지 못했습니다. plant_meta 색인을 확인해 주세요.')
    if len(raw_ids) != len(raw_metas) or len(raw_ids) != len(raw_vectors):
        raise RuntimeError('ChromaDB의 IDs, 메타데이터, 임베딩 건수가 일치하지 않습니다.')

    model = embedding_model(str(cfg['embedding_model']))
    query_vector = model.encode([query], normalize_embeddings=True).tolist()[0]
    indexed_scores = {}
    for chroma_id, md, vector in zip(raw_ids, raw_metas, raw_vectors):
        md = md or {}
        pid = str(md.get('plant_id') or str(chroma_id).removeprefix('plant:'))
        score = sum(float(x) * float(y) for x, y in zip(query_vector, vector))
        if pid not in indexed_scores or score > indexed_scores[pid]:
            indexed_scores[pid] = score

    indexed_ids = sorted(indexed_scores, key=indexed_scores.get, reverse=True)
    indexed_set = set(indexed_ids)
    plants = _plants()
    filtered=[]
    for pid in indexed_ids:
        p=plants.get(pid)
        if not p: continue
        matched,reasons=reasons_for(p,constraints)
        if not matched: continue
        filtered.append({
            'plant_id':pid, 'name':str(p.get('name') or pid),
            'scientific_name':str(p.get('scientific_name') or ''),
            'source_url':str(p.get('source_url') or ''),
            'reasons':reasons,
        })
    alternatives = (condition_alternatives(plants, indexed_ids, constraints, top_n=4)
                    if not filtered and len(constraints) >= 2 else [])
    return {
        'query':query,
        'conditions':[SUPPORTED[k] for k in constraints],
        'indexed_candidates':len(indexed_set),
        'index_records':len(raw_ids),
        'matched_total':len(filtered),
        'results':filtered[:max(1,min(20,int(top_n)))],
        'alternatives': alternatives,
        'message':('두 조건을 모두 만족하는 식물은 현재 기준에서 확인되지 않았어요. '
                   '아래는 조건별로 하나씩 만족하는 참고 후보예요.'
                   if alternatives else
                   ('조건을 충족하는 식물이 확인되지 않았어요. 조건을 하나 줄여서 다시 검색해보세요.'
                    if not filtered else '')),
        'note':'관리 추천은 봄·여름의 흙 재배 기준 정보이며, 수경재배에 그대로 적용할 수 없어요.',
    }
