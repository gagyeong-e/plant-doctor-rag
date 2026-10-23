"""실제 수집한 식물 메타데이터와 종별 설명문서 두 컬렉션을 ChromaDB로 임베딩 색인.

첫 실행 시 다국어 임베딩 모델 다운로드가 필요하여 시간이 걸립니다.
실행: python scripts\03_build_index.py
"""
from __future__ import annotations
import json
from pathlib import Path
import chromadb
from langchain_text_splitters import RecursiveCharacterTextSplitter
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
SETTINGS = json.loads((ROOT/'settings.json').read_text(encoding='utf-8'))
DB_PATH = ROOT/'chroma_db'


def load(name):
    return json.loads((DATA/name).read_text(encoding='utf-8'))


def to_meta_text(p):
    """항목 1개 = 색인 텍스트 1개, 기본 속성을 빠뜨리지 않고 조합."""
    labels = {
        'plant_id': '식물 ID', 'name':'식물명', 'scientific_name':'학명',
        'family_name':'식물 과', 'care_level':'관리 난이도', 'light_requirement':'적정 광량',
        'growth_temperature':'생육 온도', 'humidity':'습도', 'growth_form':'생육 형태',
        'watering_spring':'봄 물주기', 'watering_summer':'여름 물주기',
        'watering_autumn':'가을 물주기', 'watering_winter':'겨울 물주기',
        'winter_min_temperature':'겨울 최저온도', 'recommended_placement':'추천 배치',
        'english_name':'영문명', 'trade_name':'유통명', 'origin':'원산지',
        'care_level_code':'관리 난이도 코드', 'light_requirement_code':'광량 코드',
        'growth_temperature_code':'생육 온도 코드', 'humidity_code':'습도 코드',
        'water_spring_code':'봄 물주기 코드', 'water_summer_code':'여름 물주기 코드',
        'water_autumn_code':'가을 물주기 코드', 'water_winter_code':'겨울 물주기 코드',
    }
    return '\n'.join(f'{v}: {p[k]}' for k,v in labels.items() if p.get(k) not in ('',None,[],{}))


def add_batch(collection, model, rows, batch):
    for start in range(0, len(rows), batch):
        current = rows[start:start+batch]
        embeddings = model.encode([r['text'] for r in current], normalize_embeddings=True, show_progress_bar=False).tolist()
        collection.add(
            ids=[r['id'] for r in current], documents=[r['text'] for r in current],
            metadatas=[r['meta'] for r in current], embeddings=embeddings)
        print(f'  {collection.name}: {start + len(current)}/{len(rows)}')


def main():
    plants, docs = load('plants.json'), load('plant_documents.json')
    ids = [str(p.get('plant_id','')) for p in plants]
    if len(set(ids)) < 100 or len(set(ids))!=len(ids):
        raise ValueError('고유 식물 메타데이터 100건 이상이 필요하고 ID 중복이 없어야 합니다.')
    meta_rows=[]
    for p in plants:
        pid=str(p['plant_id'])
        meta_rows.append({'id':f'plant:{pid}', 'text':to_meta_text(p), 'meta':{
            'plant_id':pid, 'name':str(p.get('name','')), 'source_type':'항목 메타데이터',
            'source_url':str(p.get('source_url','')), 'title':str(p.get('name',''))+' 기본정보'}})
    doc_rows=[]
    splitter=RecursiveCharacterTextSplitter(chunk_size=int(SETTINGS['chunk_size']), chunk_overlap=int(SETTINGS['chunk_overlap']), separators=['\n\n','\n','. ',' ', ''])
    meta_ids = set(ids)
    for d in docs:
        pid=str(d.get('plant_id',''))
        if pid not in meta_ids or not d.get('text'):
            continue
        docid=str(d.get('document_id',f'{pid}:detail'))
        chunks=splitter.split_text(d['text'].strip())
        for i,part in enumerate(chunks):
            doc_rows.append({'id':f'{pid}:{docid}:{i:03d}', 'text':part, 'meta':{
                'plant_id':pid, 'plant_name':str(d.get('plant_name','')),
                'source_type':'외부 API 상세문서', 'document_id':docid,
                'title':str(d.get('title','')), 'source_url':str(d.get('source_url','')),
                'chunk_index':i,
            }})
    if len({r['meta']['plant_id'] for r in doc_rows}) < 100:
        raise ValueError('서술형 문서가 연결된 고유 식물이 100건 미만입니다.')
    print(f'색인 예정: 메타데이터 {len(meta_rows)}개 / 외부 청크 {len(doc_rows)}개')
    print('다국어 임베딩 모델 로드:', SETTINGS['embedding_model'])
    model=SentenceTransformer(SETTINGS['embedding_model'])
    client=chromadb.PersistentClient(path=str(DB_PATH))
    # 재실행 시 기존 항목과 충돌하거나 찌꺼기가 남지 않도록 해당 두 컬렉션만 재생성.
    for name in ('plant_meta','plant_docs'):
        try: client.delete_collection(name)
        except Exception: pass
    col1=client.create_collection('plant_meta', metadata={'hnsw:space':'cosine'})
    col2=client.create_collection('plant_docs', metadata={'hnsw:space':'cosine'})
    add_batch(col1, model, meta_rows, int(SETTINGS['batch_size']))
    add_batch(col2, model, doc_rows, int(SETTINGS['batch_size']))
    report={
        'metadata_indexed':col1.count(), 'document_chunks_indexed':col2.count(),
        'unique_document_plants':len({r['meta']['plant_id'] for r in doc_rows}),
        'model':SETTINGS['embedding_model'], 'chunk_size':SETTINGS['chunk_size'],
        'chunk_overlap':SETTINGS['chunk_overlap']}
    (DATA/'index_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('색인 완료:',json.dumps(report,ensure_ascii=False,indent=2))

if __name__ == '__main__': main()
