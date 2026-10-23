"""식물 ID 필터 기반 의미 검색 테스트. 선정된 항목 메타데이터는 항상 포함한다."""
from __future__ import annotations
import json
from pathlib import Path
import chromadb
from sentence_transformers import SentenceTransformer

ROOT=Path(__file__).resolve().parents[1]
SETTINGS=json.loads((ROOT/'settings.json').read_text(encoding='utf-8'))

def main():
    model=SentenceTransformer(SETTINGS['embedding_model'])
    client=chromadb.PersistentClient(path=str(ROOT/'chroma_db'))
    meta=client.get_collection('plant_meta')
    docs=client.get_collection('plant_docs')
    pid='12963' # 관음죽
    q='관음죽 수경재배 잎끝이 갈색으로 변하는 이유는?'
    base=meta.get(ids=[f'plant:{pid}'],include=['documents','metadatas'])
    print('\n[항상 포함할 선택 식물 메타데이터]')
    if not base['ids']:
        print('해당 식물 ID가 없습니다. 데이터에서 ID를 확인하세요.');return
    print(base['documents'][0])
    vec=model.encode([q],normalize_embeddings=True).tolist()
    result=docs.query(query_embeddings=vec,n_results=int(SETTINGS['top_k_external']),where={'plant_id':pid},include=['documents','metadatas','distances'])
    print('\n[관련 외부 문서 청크 Top-k]')
    if not result['ids'][0]:
        print('검색된 문서 없음');return
    seen=set()
    for i,(id_, body, metadata) in enumerate(zip(result['ids'][0],result['documents'][0],result['metadatas'][0]),1):
        if id_ in seen:continue
        seen.add(id_)
        print(f'\n[{i}] {metadata.get("title")}')
        print('URL:',metadata.get('source_url'))
        print(body[:650])
    print('\n※ 이 스크립트는 검색 테스트이며 LLM 답변 생성은 아직 수행하지 않습니다.')
if __name__ == '__main__':main()
