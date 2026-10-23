"""근거 레코드는 유지하면서 실제 원문 페이지별 인용번호를 부여한다.

예: 농사로 기본정보와 상세설명이 같은 URL이라면 [근거 1] 한 출처로 묶는다.
위키백과의 다른 URL은 [근거 2]로 분리한다.
"""
from __future__ import annotations

from collections import OrderedDict
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def source_key(item: dict) -> str:
    """동일한 https 원문 페이지의 fragment / 쿼리 순서 차이를 정규화한다.

    URL이 없을 때는 서로 다른 문서를 억지로 합치지 않는다.
    """
    raw = str(item.get('source_url') or '').strip()
    try:
        parsed = urlsplit(raw)
        if parsed.scheme.lower() in {'http', 'https'} and parsed.hostname:
            query = urlencode(sorted(parse_qsl(parsed.query, keep_blank_values=True)))
            return urlunsplit(('https', parsed.netloc.lower(), parsed.path.rstrip('/') or '/', query, ''))
    except ValueError:
        pass
    return 'unknown:' + str(item.get('document_id') or item.get('chunk_id') or id(item))


def display_source(item: dict) -> str:
    url = str(item.get('source_url') or '')
    if 'wikipedia.org' in urlsplit(url).netloc.lower():
        return '위키백과'
    if 'nongsaro.go.kr' in urlsplit(url).netloc.lower():
        return '농사로'
    return str(item.get('source_type') or '원문 출처')


def group_by_source(evidence: list[dict], plant_name: str = '') -> list[dict]:
    """서로 다른 식물 정보를 결합하지 않고 원문 URL 기준 인용만 통합.

    기존 증거들의 서술/URL을 보존하고, 별도 source_parts에 항목 출처를 기록한다.
    """
    groups: OrderedDict[str, dict] = OrderedDict()
    for item in evidence:
        key = source_key(item)
        if key not in groups:
            origin = display_source(item)
            groups[key] = {
                'number': len(groups) + 1,
                'type': origin,
                'source_type': origin,
                'title': f'{origin} · {plant_name}' if plant_name else str(item.get('title') or origin),
                'plant_id': str(item.get('plant_id') or ''),
                'source_url': str(item.get('source_url') or ''),
                'document_id': str(item.get('document_id') or ''),
                'source_parts': [],
                'text': '',
            }
        group = groups[key]
        label = str(item.get('title') or item.get('type') or '원문 자료')
        part = {
            'title': label,
            'kind': str(item.get('type') or ''),
            'document_id': str(item.get('document_id') or ''),
        }
        if part not in group['source_parts']:
            group['source_parts'].append(part)
        body = str(item.get('text') or '').strip()
        if body:
            section = f'[{label}]\n{body}'
            sections = group.setdefault('_sections', set())
            if section not in sections:
                sections.add(section)
                group['text'] += ('\n\n' if group['text'] else '') + section

    result = []
    for group in groups.values():
        group.pop('_sections', None)
        if group['type'] == '농사로':
            kinds = {p['kind'] for p in group['source_parts']}
            suffix = ('기본정보·재배관리' if {'metadata', 'document'} <= kinds
                      else '기본정보' if 'metadata' in kinds else '재배관리 자료')
            group['title'] = f"농사로 · {plant_name} ({suffix})" if plant_name else f'농사로 ({suffix})'
        result.append(group)
    return result
