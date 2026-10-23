"""기존 raw_details.json에서 농사로 실제 응답 필드명을 사용해 plants.json 보완.

이미 API로 받아온 데이터만 사용합니다. 재수집은 하지 않습니다.
한 번만 실행하면 plants_before_enrichment.json 백업을 남깁니다.
"""
from __future__ import annotations
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'data'

def load(name):
    with (DATA/name).open(encoding='utf-8') as f: return json.load(f)

def main():
    original=load('plants.json')
    details=load('raw_details.json')
    if not isinstance(details,dict):
        raise ValueError('raw_details.json 형식은 식물 ID를 키로 하는 딕셔너리여야 합니다.')
    mapping={
        'scientific_name': ['plntbneNm'],
        'english_name': ['plntzrNm'],
        'trade_name': ['distbNm'],
        'family_name': ['fmlNm'],
        'origin': ['orgplceInfo'],
        'care_level': ['managelevelCodeNm'],
        'light_requirement': ['lighttdemanddoCodeNm'],
        'growth_temperature': ['grwhTpCodeNm'],
        'humidity': ['hdCodeNm'],
        'growth_form': ['grwhstleCodeNm'],
        'watering_spring': ['watercycleSprngCodeNm'],
        'watering_summer': ['watercycleSummerCodeNm'],
        'watering_autumn': ['watercycleAutumnCodeNm'],
        'watering_winter': ['watercycleWinterCodeNm'],
        'winter_min_temperature': ['winterLwetTpCodeNm'],
        'recommended_placement': ['postngplaceCodeNm'],
    }
    backup=DATA/'plants_before_enrichment.json'
    if not backup.exists():
        backup.write_text(json.dumps(original,ensure_ascii=False,indent=2),encoding='utf-8')
    enriched=[]
    for item in original:
        p=dict(item)
        d=details.get(str(p['plant_id']),{})
        for out,candidates in mapping.items():
            found=next((d[c] for c in candidates if d.get(c)), None)
            if found is not None: p[out]=found
        enriched.append(p)
    (DATA/'plants.json').write_text(json.dumps(enriched,ensure_ascii=False,indent=2),encoding='utf-8')
    print('메타데이터 정리 완료:',len(enriched),'건')
    for k in ('name','scientific_name','care_level','light_requirement',
              'growth_temperature','humidity','watering_spring','watering_summer',
              'watering_autumn','watering_winter'):
        n=sum(bool(row.get(k)) for row in enriched)
        print(f'{k}: {n}/{len(enriched)}개 값 확인')
    print('백업:',backup)

if __name__=='__main__':main()
