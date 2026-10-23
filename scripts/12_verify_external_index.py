"""F2004/F2005 검증: 문서 청크 건수, 출처 URL, 문서 ID, 위키 색인 여부.

Git Bash:
  python scripts/12_verify_external_index.py --plant-id 12963
  python scripts/12_verify_external_index.py --plant-id 16449
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
DB_PATH = ROOT / 'chroma_db'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--plant-id', default='12963')
    args = parser.parse_args()
    import chromadb
    client = chromadb.PersistentClient(path=str(DB_PATH))
    meta = client.get_collection('plant_meta')
    docs = client.get_collection('plant_docs')
    pid = str(args.plant_id)
    record = meta.get(ids=[f'plant:{pid}'], include=['metadatas'])
    if not record.get('ids'):
        raise LookupError(f'식물 ID {pid}가 메타데이터 색인에 없습니다.')
    plant_name = (record['metadatas'][0] or {}).get('name', pid)
    found = docs.get(where={'plant_id': pid}, include=['metadatas', 'documents'])
    rows = list(zip(found['ids'], found['metadatas'], found['documents']))
    source_counts = Counter(str((md or {}).get('source_type', '')) for _, md, _ in rows)
    print('[F2004/F2005 실제 ChromaDB 확인]')
    print(f'식물: {plant_name} ({pid})')
    print(f'메타데이터 전체: {meta.count()}건')
    print(f'plant_docs 전체 청크: {docs.count()}건')
    print(f'해당 식물 외부문서 청크: {len(rows)}건')
    print('출처별 청크:', dict(source_counts))
    by_doc = {}
    for chunk_id, md, body in rows:
        md = md or {}
        did = str(md.get('document_id', ''))
        entry = by_doc.setdefault(did, {'title': md.get('title', ''),
             'url': md.get('source_url', ''), 'type': md.get('source_type', ''),
             'license': md.get('license', ''), 'attribution_url': md.get('attribution_url', ''),
             'chunks': 0, 'max_chars': 0, 'ids': []})
        entry['chunks'] += 1
        entry['max_chars'] = max(entry['max_chars'], len(body or ''))
        entry['ids'].append(chunk_id)
    print(f'고유 외부문서: {len(by_doc)}건')
    for did, item in sorted(by_doc.items()):
        print(f'  - [{item["type"]}] {item["title"]} / 문서 {did}')
        print(f'    청크 {item["chunks"]}건 / 가장 긴 청크 {item["max_chars"]}자')
        print(f'    URL: {item["url"]}')
        if item['license']:
            print(f'    라이선스: {item["license"]} / 문서 역사: {item["attribution_url"]}')
    report = DATA / 'f2004_f2005_index_report.json'
    if report.exists():
        r = json.loads(report.read_text(encoding='utf-8-sig'))
        if str(r.get('plant_id')) == pid:
            print(f'\n[마지막 F2004/5 실행 보고서] 후보 {r["candidate_count"]}, 선택 {r["selected_count"]}, 제외 {r["discarded_count"]}')
            print('선택 문서가 원문으로 색인됐는지:')
            for item in r['selected']:
                did = str(item['document_id'])
                present = did in by_doc if str(item['plant_id']) == pid else None
                if present is True:
                    status = '확인됨'
                elif present is False:
                    status = '누락 — 색인 스크립트 재실행 필요'
                else:
                    status = '다른 식물의 원문이므로 해당 식물 ID 아래 색인됨'
                print(f'  {did}: {status}')
        else:
            print(f'\n마지막 실행 보고서는 다른 식물({r.get("plant_id")})에 관한 것입니다.')
    if not any(str(did).startswith('wikipedia:ko:') for did in by_doc):
        print('\n[참고] 이 식물에 연결된 위키백과 문서는 아직 색인되어 있지 않습니다.')
    print('\n[주의] 기존 217개 농사로 상세 문서 청크는 이전 전체 색인에서 남아 있습니다.')
    print('이번 단계는 선택된 원문을 증분 upsert하므로 기존 문서를 삭제하지 않습니다.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
