"""농사로 실내정원용 식물: 목록 + 종별 상세문서 수집.

실제 API 응답 검증 없이 추정값으로 항목을 생성하지 않습니다.
승인된 인증키는 .env에서만 읽으며 URL/오류 로그에는 출력하지 않습니다.

사용법: python scripts/01_collect_plants.py --limit 5
       python scripts/01_collect_plants.py
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
load_dotenv(ROOT / ".env")

PUBLIC_DETAIL_URL = (
    "https://www.nongsaro.go.kr/portal/ps/psz/psza/contentSub.ps"
    "?cntntsNo={id}&menuId=PS00376"
)

# 문서 후보: 메타데이터의 기본 필드와 구분해서 RAG2에 사용할 서술형 필드.
TEXT_FIELDS = {
    "adviceInfo": "재배 조언",
    "managelevelCodeNm": "관리 수준",
    "dlthtsManageInfo": "병해충 관리",
    "speclmanageInfo": "특별관리",
    "spclmanageInfo": "특별관리",
    "fncltyInfo": "식물 설명 및 기능",
    "etcEraInfo": "기타 관리 및 시기",
    "prpgtEraInfo": "번식 시기",
    "soilInfo": "토양 정보",
    "frtlzrInfo": "비료 관리",
    "toxctyInfo": "독성 관련 정보",
    "leafInfo": "잎 특성",
}

# 원래 코드값을 유지한다. CODE 표준표 조회가 없는데도 임의로 변환하면 오정보가 된다.
BASIC_FIELDS = {
    "plntbneNm": "scientific_name",
    "plntzrNm": "english_name",
    "distbNm": "trade_name",
    "fmlCode": "family_code",
    "orgplceInfo": "origin",
    "managelevelCode": "care_level_code",
    "lighttdemanddoCode": "light_requirement_code",
    "grwhTpCode": "growth_temperature_code",
    "grwhstleCode": "growth_form_code",
    "hdCode": "humidity_code",
    "waterCycleSprngCode": "water_spring_code",
    "waterCycleSummerCode": "water_summer_code",
    "waterCycleAutumnCode": "water_autumn_code",
    "waterCycleWinterCode": "water_winter_code",
}


def scrub_error(e: Exception, key: str) -> str:
    s = str(e)
    if key:
        s = s.replace(key, "[REDACTED]").replace(quote(key, safe=""), "[REDACTED]")
    s = re.sub(r"apiKey=[^&\s]+", "apiKey=[REDACTED]", s)
    return s[:500]


def normalize_text(raw: str | None) -> str:
    if raw is None:
        return ""
    v = html.unescape(raw)
    v = re.sub(r"<[^>]+>", " ", v)
    return re.sub(r"\s+", " ", v).strip()


def fields_of(node: ET.Element) -> dict[str, str]:
    return {child.tag.split("}")[-1]: normalize_text(child.text or "") for child in node if len(child) == 0}


def parse_xml(data: bytes) -> ET.Element:
    root = ET.fromstring(data)
    # 인증 문제를 0건 데이터로 잘못 해석하지 않도록 구조 점검
    error_tags = ["resultMsg", "errorMsg", "message"]
    for tag in error_tags:
        e = root.find(".//" + tag)
        if e is not None and e.text and any(x in e.text.lower() for x in ("invalid", "denied", "error", "인증", "오류")):
            raise ValueError(f"API 오류 응답: {normalize_text(e.text)[:150]}")
    return root


def items_from_xml(root: ET.Element) -> list[dict[str, str]]:
    return [fields_of(n) for n in root.findall(".//item")]


def create_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=0.6, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=("GET",))
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.mount("http://", HTTPAdapter(max_retries=retry))
    s.headers.update({"User-Agent": "SSAFY-Plant-RAG-Educational/1.0"})
    return s


def request_xml(s: requests.Session, base: str, endpoint: str, key: str, **params: object) -> ET.Element:
    url = base.rstrip("/") + "/" + endpoint
    try:
        resp = s.get(url, params={"apiKey": key, **params}, timeout=(10, 30))
        resp.raise_for_status()
        return parse_xml(resp.content)
    except Exception as e:
        raise RuntimeError(f"{endpoint} 요청 실패: {scrub_error(e, key)}") from None


def fetch_list(s: requests.Session, base: str, key: str, rows: int, delay: float) -> list[dict[str, str]]:
    all_items: dict[str, dict[str, str]] = {}
    for page in range(1, 31):
        root = request_xml(s, base, "gardenList", key, pageNo=page, numOfRows=rows)
        items = items_from_xml(root)
        if not items:
            if page == 1:
                raise RuntimeError("목록 0건: API 키·권한·요청주소·응답 구조를 확인하세요.")
            break
        added = 0
        for item in items:
            pid = item.get("cntntsNo", "").strip()
            name = item.get("cntntsSj", "").strip()
            if pid and name and pid not in all_items:
                all_items[pid] = item
                added += 1
        print(f"목록 {page}페이지: {len(items)}건 응답, 신규 {added}건, 누적 {len(all_items)}건")
        total_node = root.find(".//totalCount")
        has_total = total_node is not None and (total_node.text or "").isdigit()
        if has_total and len(all_items) >= int(total_node.text):
            break
        if added == 0:
            break
        # 서버가 numOfRows를 무시하고 기본 10건만 보내더라도 totalCount까지 계속 진행.
        if not has_total and len(items) < rows:
            break
        time.sleep(delay)
    return list(all_items.values())


def fetch_detail(s: requests.Session, base: str, key: str, pid: str) -> dict[str, str]:
    root = request_xml(s, base, "gardenDtl", key, cntntsNo=pid)
    items = items_from_xml(root)
    if items:
        return items[0]
    body = root.find(".//body")
    if body is not None:
        d = fields_of(body)
        if d:
            return d
    return fields_of(root)


def build_records(list_items: list[dict[str, str]], details: dict[str, dict[str, str]]) -> tuple[list, list]:
    now = datetime.now(timezone.utc).isoformat()
    metadata, documents = [], []
    for item in list_items:
        pid, name = item["cntntsNo"], item["cntntsSj"]
        d = details.get(pid, {})
        url = PUBLIC_DETAIL_URL.format(id=quote(pid, safe=""))
        basic = {output: d.get(field) or None for field, output in BASIC_FIELDS.items()}
        meta = {
            "plant_id": pid,
            "name": name,
            **basic,
            "source_name": "농촌진흥청 농사로 실내정원용 식물 API",
            "source_url": url,
            "collected_at_utc": now,
        }
        metadata.append(meta)
        blocks = []
        for field, label in TEXT_FIELDS.items():
            if d.get(field):
                blocks.append(f"{label}: {d[field]}")
        # 항목 자체 문서를 반드시 포함하되, 실제 설명 텍스트가 없는 경우 공백 문서로 위장하지 않는다.
        if blocks:
            documents.append({
                "document_id": f"nongsaro:{pid}:detail",
                "plant_id": pid,
                "plant_name": name,
                "title": f"{name} 재배·관리 상세정보",
                "source_type": "공공데이터 API 상세 응답",
                "source_url": url,
                "collected_at_utc": now,
                "text": "\n".join(blocks),
                "source_fields": [f for f in TEXT_FIELDS if d.get(f)],
            })
    return metadata, documents


def write_json(name: str, rows: object) -> None:
    (DATA_DIR / name).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, default=0, help="상세조회할 항목 수. 0=전체")
    p.add_argument("--page-size", type=int, default=100)
    p.add_argument("--delay", type=float, default=0.3, help="API 호출 간격(초)")
    args = p.parse_args()
    key = os.environ.get("NONGSARO_API_KEY", "").strip()
    base = os.environ.get("NONGSARO_BASE_URL", "https://api.nongsaro.go.kr/service/garden").strip()
    if not key or key.startswith("여기에_"):
        print("오류: .env 파일에 NONGSARO_API_KEY=새_인증키를 입력하세요.")
        return 2
    if not base.startswith("https://"):
        print("경고: HTTPS가 아닌 주소입니다. 인증키가 평문으로 전송될 수 있습니다.")
    session = create_session()
    try:
        entries = fetch_list(session, base, key, max(1, min(1000, args.page_size)), args.delay)
    except Exception as e:
        print(scrub_error(e, key))
        return 1
    if args.limit > 0:
        entries = entries[:args.limit]
    write_json("garden_list.json", entries)
    details: dict[str, dict[str, str]] = {}
    failures: list[dict] = []
    for i, it in enumerate(entries, 1):
        pid = it["cntntsNo"]
        try:
            details[pid] = fetch_detail(session, base, key, pid)
        except Exception as e:
            failures.append({"plant_id": pid, "error": scrub_error(e, key)})
        if i == 1 or i % 20 == 0 or i == len(entries):
            print(f"상세 수집 진행: {i}/{len(entries)} (성공 {len(details)}, 실패 {len(failures)})")
        if i < len(entries):
            time.sleep(args.delay)
    metadata, documents = build_records(entries, details)
    write_json("plants.json", metadata)
    write_json("plant_documents.json", documents)
    write_json("raw_details.json", details)
    write_json("fetch_failures.json", failures)
    total = len({m["plant_id"] for m in metadata})
    linked = len({d["plant_id"] for d in documents})
    report = {
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "metadata_count": len(metadata),
        "unique_plant_ids": total,
        "detail_fetch_success": len(details),
        "detail_fetch_failures": len(failures),
        "linked_detail_documents": len(documents),
        "linked_unique_plants": linked,
        "metadata_100_pass": total >= 100,
        "all_items_have_details": total > 0 and linked == total,
        "linked_document_100_pass": linked >= 100,
        "details_with_pest_field": sum(bool(d.get("dlthtsManageInfo")) for d in details.values()),
        "details_with_special_care_field": sum(bool(d.get("speclmanageInfo") or d.get("spclmanageInfo")) for d in details.values()),
        "sample_detail_keys": sorted({key for d in list(details.values())[:3] for key in d}),
        "source_notes": [
            "원본: 농촌진흥청 농사로 실내정원용 식물 API",
            "API 데이터 및 웹페이지/이미지에는 서로 다른 이용 조건이 적용될 수 있음. 재배포 전 각각 확인 필요.",
            "이 단계에서 외부 설명 문서는 API 상세 텍스트만 색인 대상으로 준비함. 후보 선별 프롬프트 구현은 별도 과제.",
        ],
    }
    write_json("verification_report.json", report)
    print("\n====== 수집 검증 결과 ======")
    for k in ("metadata_count", "unique_plant_ids", "detail_fetch_success", "linked_detail_documents", "metadata_100_pass", "linked_document_100_pass", "all_items_have_details"):
        print(f"{k}: {report[k]}")
    print(f"결과 폴더: {DATA_DIR}")
    if not report["metadata_100_pass"]:
        print("주의: 100건 미달! 아직 조건 1을 충족하지 못했습니다.")
        return 3
    if not report["all_items_have_details"]:
        print("주의: 일부 항목에 설명 문서가 없습니다. 연결 검증을 계속해야 합니다.")
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("사용자 중단")
        sys.exit(130)
