"""외부 지식 노트 및 기존 ChromaDB 출처 중복 여부 점검 (읽기 전용)."""
from __future__ import annotations
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from rag_core.document_sources import independently_verified_notes, all_source_documents


def main():
    notes=independently_verified_notes()
    pool=all_source_documents()
    print(f"[추가 참고문서] {len(notes)}건 / [전체 외부 원문 후보] {len(pool)}건")
    for d in notes:
        print(f" - {d['plant_name']} / {d['source_type']} / {d['source_url']}")
    own=[d for d in pool if str(d.get('plant_id'))=='12963']
    print(f"[관음죽] 외부 문서 후보 {len(own)}건")
    norm=lambda s: str(s or '').strip().lower().rstrip('/')
    urls=[norm(d.get('source_url')) for d in own]
    print(f"[원문 URL 중복 검사] 후보 {len(urls)}건 / 고유 원문 URL {len(set(urls))}곳")
    import chromadb
    db=chromadb.PersistentClient(path=str(ROOT/'chroma_db'))
    meta=db.get_collection('plant_meta')
    docs=db.get_collection('plant_docs')
    m=meta.get(ids=['plant:12963'],include=['documents','metadatas'])
    d=docs.get(where={'plant_id':'12963'},include=['documents','metadatas'])
    if not m['ids']:
        print('[오류] 관음죽 plant_meta 누락')
        return 1
    meta_url=norm((m['metadatas'][0] or {}).get('source_url'))
    same_page=sum(meta_url==norm((md or {}).get('source_url')) for md in d['metadatas'])
    print(f"[기존 DB 출처 중복] 관음죽 메타데이터와 같은 원문 URL의 상세 청크: {same_page}건")
    import re
    normtext=lambda t: re.sub(r"\s+", " ", str(t or "")).strip()
    meta_text=normtext(m['documents'][0])
    same_text=sum(meta_text==normtext(text) for text in (d['documents'] or []))
    print(f"[본문 완전 중복 검사] 동일한 공백 정규화 텍스트 청크: {same_text}건")
    print('※ URL이 같으면 화면상 원문 출처는 하나입니다. 본문 동일성은 별도 판정합니다.')
    print('※ 같은 URL이면 내용이 달라도 별개 출처가 아닙니다. 실제 답변에서는 URL 기준으로 묶어 표시하세요.')
    print('※ 이 점검은 데이터를 지우거나 수정하지 않습니다.')
    return 0

if __name__=='__main__':
    raise SystemExit(main())
