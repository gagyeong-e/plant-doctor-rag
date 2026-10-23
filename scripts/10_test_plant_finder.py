"""F2011 자동 확인용 CLI. 실제 plant_meta 색인 데이터를 사용하며 GMS 호출 없음."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rag_core.plant_finder import search_plants

p=argparse.ArgumentParser()
p.add_argument('--query',default='햇빛이 적고 물을 자주 안 줘도 되는 식물')
a=p.parse_args()
result=search_plants(a.query,top_n=8)
print('F2011 자연어 검색:', result['query'])
print('추출 조건:', ', '.join(result['conditions']) or '(지원 조건 없음)')
print('메타데이터 색인 후보:',result.get('indexed_candidates',0))
print('조건 일치:',result['matched_total'],'종')
for item in result['results']:
    print(f" - {item['name']} (ID={item['plant_id']})")
    for x in item['reasons']:
        print(f"   {x['field_label']}: {x['source_value']}")
if result.get('message'):print(result['message'])
output=ROOT/'data'/'f2011_search_example.json'
output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print('검증 결과 저장:', output)
