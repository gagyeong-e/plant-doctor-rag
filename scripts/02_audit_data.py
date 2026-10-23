"""수집한 식물 217건의 고유 ID, 상세문서 연결성, 문서 설명량 검증.

실행: python scripts\02_audit_data.py
"""
from __future__ import annotations
import json
import statistics
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'

def read_json(name: str):
    p = DATA / name
    if not p.exists():
        raise FileNotFoundError(f'필요 파일 없음: {p} (1단계 수집부터 실행하세요)')
    with p.open(encoding='utf-8') as fp:
        return json.load(fp)


def main():
    plants = read_json('plants.json')
    docs = read_json('plant_documents.json')
    meta_ids = [str(p.get('plant_id', '')).strip() for p in plants]
    doc_ids = [str(d.get('plant_id', '')).strip() for d in docs]
    meta_set, doc_set = set(meta_ids), set(doc_ids)
    texts = [str(d.get('text', '')).strip() for d in docs]
    lengths = [len(t) for t in texts]
    fields = Counter(f for d in docs for f in d.get('source_fields', []))
    report = {
        'audited_at_utc': datetime.now(timezone.utc).isoformat(),
        'metadata_rows': len(plants),
        'unique_metadata_ids': len(meta_set),
        'document_rows': len(docs),
        'unique_linked_plant_ids': len(meta_set & doc_set),
        'duplicate_metadata_ids': sorted(x for x, n in Counter(meta_ids).items() if n>1),
        'missing_doc_plant_ids': sorted(meta_set - doc_set),
        'docs_with_unknown_plant_id': sorted(doc_set - meta_set),
        'docs_missing_source_url': sum(not d.get('source_url') for d in docs),
        'docs_le_50_char': sum(n<=50 for n in lengths),
        'docs_le_100_char': sum(n<=100 for n in lengths),
        'median_text_chars': statistics.median(lengths) if lengths else 0,
        'doc_field_counts': dict(sorted(fields.items())),
        'pass_metadata_100': len(meta_set)>=100,
        'pass_linked_docs_100': len(meta_set & doc_set)>=100,
    }
    out = DATA/'data_quality_report.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('\n=== 데이터 품질 검증 ===')
    for k in ('metadata_rows','unique_metadata_ids','document_rows','unique_linked_plant_ids',
              'docs_le_50_char','docs_le_100_char','median_text_chars','docs_missing_source_url',
              'pass_metadata_100','pass_linked_docs_100'):
        print(f'{k}: {report[k]}')
    print('저장:', out)
    if not (report['pass_metadata_100'] and report['pass_linked_docs_100']):
        raise SystemExit('100건 확보 또는 연결 조건이 충족되지 않았습니다.')

if __name__ == '__main__': main()
