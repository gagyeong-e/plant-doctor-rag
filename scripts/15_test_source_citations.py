"""외부 API 호출 없이 실제 원문 페이지 기준 중복 인용 테스트.

실행: python scripts/15_test_source_citations.py
"""
from __future__ import annotations
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rag_core.source_citations import group_by_source

U = 'https://www.nongsaro.go.kr/portal/ps/psz/psza/contentSub.ps?cntntsNo=12963&menuId=PS00376'
W = 'https://ko.wikipedia.org/wiki/%EA%B4%80%EC%9D%8C%EC%A3%BD'
base = [
    {'type':'metadata','plant_id':'12963','number':1,'title':'관음죽 기본정보','source_url':U,'document_id':'plant:12963','text':'학명 Rhapis excelsa, 습도 40~70%'},
    {'type':'document','plant_id':'12963','number':2,'title':'관음죽 상세관리','source_url':U,'document_id':'nongsaro:12963:detail','text':'수경재배와 잎끝 갈변 관리'},
]
merged = group_by_source(base,'관음죽')
assert len(merged)==1, merged
assert merged[0]['number']==1
assert len(merged[0]['source_parts'])==2
assert 'Rhapis excelsa' in merged[0]['text'] and '수경재배' in merged[0]['text']
assert merged[0]['source_url']==U
print('[성공] 같은 농사로 원문: 내부 근거 2건 → 화면 출처 1곳')

wiki= {'type':'document','plant_id':'12963','number':3,'title':'위키백과 관음죽','source_url':W,'document_id':'wikipedia:ko:1079266','text':'Rhapis excelsa의 식물 특징'}
merged=group_by_source(base+[wiki],'관음죽')
assert len(merged)==2
assert [e['number'] for e in merged]==[1,2]
assert merged[0]['source_url']==U and merged[1]['source_url']==W
assert merged[1]['type']=='위키백과'
print('[성공] 농사로 1곳 + 위키백과 1곳 → 화면 출처 2곳')

# 같은 문서의 2개 청크라도 한 페이지 -> 한 인용 번호.
wiki2 = dict(wiki, text='관음죽의 분류학적 설명')
assert len(group_by_source(base+[wiki,wiki2],'관음죽'))==2
print('[성공] 한 원문이 여러 청크로 검색되어도 출처 수는 늘지 않음')
print('모든 테스트 통과. 기존 ChromaDB나 GMS 요청은 변경하지 않았습니다.')
