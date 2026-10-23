"""위키백과 외부 문서 후보 수집: 검증용 2개 식물 (자동 색인 전 단계).

Git Bash (프로젝트 최상위 폴더에서):
    python scripts/09_wikipedia_candidates.py
    python scripts/09_wikipedia_candidates.py --refresh

중요: .env에 WIKI_CONTACT=실제 본인의 연락 가능한 메일/홈페이지/위키 사용자 URL 필요.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
API_URL = "https://ko.wikipedia.org/w/api.php"

# 초기에는 웹에서 학명과 페이지 존재가 확인된 항목 두 개만 파일 후보로 수집.
PILOT = [("12963", "관음죽"), ("16449", "몬스테라")]


def normalized(s: str) -> str:
    return " ".join(str(s).casefold().split())


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def get_page(session, name: str) -> dict | None:
    params = {
        "action": "query",
        "prop": "extracts|info",
        "titles": name,
        "explaintext": 1,
        "inprop": "url",
        "redirects": 1,
        "format": "json",
        "formatversion": 2,
    }
    for attempt in range(3):
        r = session.get(API_URL, params=params, timeout=20)
        if r.status_code in (429, 503):
            raw = r.headers.get("Retry-After", "5")
            try:
                delay = min(max(int(raw), 5), 30)
            except ValueError:
                delay = 5 * (attempt + 1)
            time.sleep(delay)
            continue
        r.raise_for_status()
        payload = r.json()
        if payload.get("error"):
            raise RuntimeError(str(payload["error"])[:160])
        pages = payload.get("query", {}).get("pages", [])
        return pages[0] if pages else None
    raise RuntimeError("위키백과 API 제한(429/503). 잠시 후 재시도해 주세요.")


def collect() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="기존 후보 캐시 새로고침")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    contact = os.getenv("WIKI_CONTACT", "").strip()
    if not contact or contact.lower() in {"example@example.com", "your-contact"}:
        raise ValueError(
            ".env에 WIKI_CONTACT=본인이 관리하는 이메일 주소 또는 "
            "실제로 존재하는 개인 홈페이지/위키 사용자 페이지 URL을 추가하세요."
        )
    session = requests.Session()
    session.headers.update({
        "User-Agent": f"SSAFYHouseplantRAG/0.1 ({contact}) python-requests/{requests.__version__}",
        "Accept": "application/json",
    })

    plants = {str(p["plant_id"]): p for p in read_json(DATA / "plants.json")}
    outfile = DATA / "wikipedia_candidates.json"
    saved = read_json(outfile) if outfile.exists() and not args.refresh else []
    by_id = {str(x["plant_id"]): x for x in saved}
    errors = []

    for pid, title in PILOT:
        if pid not in plants:
            print(f"[건너뜀] {title}: plant_id={pid}가 plants.json에 없습니다.")
            continue
        if pid in by_id:
            print(f"[캐시 사용] {title}")
            continue
        scientific = str(plants[pid].get("scientific_name") or "").strip()
        if not scientific:
            print(f"[검토 필요] {title}: 원본 메타데이터에 학명이 없습니다.")
            continue
        try:
            page = get_page(session, title)
            if not page or page.get("missing"):
                print(f"[없음] {title}: 한국어 위키백과 개별 문서 없음")
                continue
            got_title = str(page.get("title", "")).strip()
            body = str(page.get("extract", "")).strip()
            if normalized(got_title) != normalized(title):
                print(f"[검토 필요] {title}: 제목이 '{got_title}'로 이동됨")
                continue
            if normalized(scientific) not in normalized(body):
                print(f"[검토 필요] {title}: 위키 본문에서 학명 '{scientific}' 일치를 확인하지 못함")
                continue
            if len(body) < 60:
                print(f"[검토 필요] {title}: 본문이 너무 짧음 ({len(body)}자)")
                continue

            by_id[pid] = {
                "document_id": f"wikipedia:ko:{page['pageid']}",
                "plant_id": pid,
                "plant_name": str(plants[pid].get("name", title)),
                "title": f"위키백과: {got_title}",
                "source_type": "한국어 위키백과",
                "source_url": str(page.get("fullurl", f"https://ko.wikipedia.org/wiki/{title}")),
                "revision_id": str(page.get("lastrevid", "")),
                "license": "CC BY-SA 4.0 (문서별 추가 조건 확인 필요)",
                "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
                "attribution_url": f"https://ko.wikipedia.org/w/index.php?title={title}&action=history",
                "collected_at_utc": datetime.now(timezone.utc).isoformat(),
                "matching_scientific_name": scientific,
                "text": body,
            }
            print(f"[후보 확보] {title}: 학명={scientific}, {len(body)}자, {by_id[pid]['source_url']}")
        except (requests.RequestException, RuntimeError, ValueError) as exc:
            msg = f"{title}: {type(exc).__name__} - {str(exc)[:130]}"
            errors.append(msg)
            print("[요청 오류]", msg)
        time.sleep(1.1)  # 순차 요청, Wikimedia 서버 부담 완화

    DATA.mkdir(parents=True, exist_ok=True)
    ordered = [by_id[pid] for pid, _ in PILOT if pid in by_id]
    outfile.write_text(json.dumps(ordered, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n위키백과 후보 확보 {len(ordered)}건 / 저장: {outfile}")
    print("참고: 이 파일은 후보 검증 결과입니다. 아직 plant_documents.json 또는 ChromaDB에는 추가하지 않았습니다.")
    print("참고: API 텍스트 재사용 시 저작자 표시·라이선스 링크·변경 여부 표기가 필요합니다.")
    if errors:
        print(f"경고: 일부 API 호출 오류 {len(errors)}건. 필요하면 --refresh로 다시 시도하세요.")
        return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(collect())
    except Exception as exc:
        print(f"실행 실패: {type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        raise SystemExit(1)
