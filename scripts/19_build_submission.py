"""초록 주치의 제출 ZIP 빌더 (Windows Git Bash / Python 표준 라이브러리).

실행 예시:
  python scripts/19_build_submission.py --region 대전 --class 1반 --name 본인성명 --dry-run
  python scripts/19_build_submission.py --region 대전 --class 1반 --name 본인성명

절대로 .env, .venv, Git 기록, 백업 폴더/임시 캐시/로컬 로그를 넣지 않는다.
직접 수정/삭제하거나 API를 호출하지 않으며, 프로젝트 밖 '제출물/'에 ZIP을 만든다.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_TOP = {"rag_core", "scripts", "data", "chroma_db", "assets", "docs"}
DENIED_DIRS = {".git", ".venv", "venv", "__pycache__", "backups", "backup", "old", "logs", "log", "node_modules", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".idea", ".vscode", "f2003_cache", "f2004_cache", ".streamlit", "test_cache", "tmp", "temp"}
DENIED_EXTENSIONS = {".pyc", ".pyo", ".bak", ".old", ".log", ".key", ".pem", ".p12", ".pfx", ".sqlite-journal", ".sqlite-wal", ".sqlite-shm"}
DENIED_FRAGMENTS = ("api_secret", "private_key", "credentials", "token_cache", "backup", "before_", "_before", "~$")
DATA_EXT = {".json", ".jsonl", ".csv", ".txt", ".md"}
SCRIPT_EXT = {".py"}
ASSET_EXT = {".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif", ".css", ".js"}
DOC_EXT = {".md", ".txt", ".png", ".jpg", ".jpeg", ".svg", ".webp", ".pdf"}
CORE_REQUIRED = ["app_fast.py", "settings.json", ".env.example", "data/plants.json", "data/plant_documents.json", "scripts/17_submission_preflight.py", "rag_core/source_citations.py"]
DOCS_REQUIRED = ["docs/요구사항정의서_초안.md", "docs/RAG_파이프라인_설계서.md", "docs/요구사항_대조표.md", "docs/최종_QA_실행표.md", "docs/셀프_상호_체크리스트.md", "docs/출처_이용조건_점검표.md"]
TEXT_EXT = {".md", ".py", ".json", ".jsonl", ".yaml", ".yml", ".txt", ".toml", ".cfg", ".ini", ".csv", ".html", ".js", ".css"}
SECRET_PATTERNS = [
    re.compile(r"(?i)(?:GMS_KEY|NONGSARO_API_KEY|OPENAI_API_KEY|ANTHROPIC_API_KEY|AWS_SECRET_ACCESS_KEY|CLIENT_SECRET|ACCESS_TOKEN)[ \t]*[=:][ \t]*['\"]?([A-Za-z0-9_\-\.]{12,})"),
    re.compile(r"\b(?:sk-[A-Za-z0-9_\-]{16,}|AIza[0-9A-Za-z_-]{30,}|AKIA[0-9A-Z]{16})\b"),
    re.compile(r"(?i)(?:[?&]serviceKey=)[^&\s]{16,}"),
]


def valid_label(raw: str, label: str) -> str:
    val = raw.strip()
    if not val or not re.fullmatch(r"[가-힣A-Za-z0-9_-]{1,32}", val):
        raise SystemExit(f"[중단] {label}은(는) 한글·영문·숫자·하이픈으로만 입력하세요.")
    if val in {"반", "성명", "본인성명", "00반", "홍길동", "지역", "..."}:
        raise SystemExit(f"[중단] {label}에 실제 정보를 입력하세요. 예시 이름은 사용할 수 없습니다.")
    return val


def include(rel: Path, *, omit_db: bool) -> bool:
    parts = rel.parts
    if not parts:
        return False
    if len(parts) == 1:
        base = parts[0]
        return base in {"app_fast.py", "app.py", "settings.json", ".env.example", "requirements.txt", "pyproject.toml", "uv.lock"} or (base.startswith("requirements-") and base.endswith(".txt"))
    if parts[0] not in ALLOWED_TOP:
        return False
    if any(c in DENIED_DIRS or c.startswith(".git") for c in parts[:-1]):
        return False
    name = parts[-1].lower()
    if name.startswith(".") or name.endswith("~"):
        return False
    if any(x in name for x in DENIED_FRAGMENTS):
        return False
    if rel.suffix.lower() in DENIED_EXTENSIONS:
        return False
    if parts[0] == "rag_core" or parts[0] == "scripts":
        return rel.suffix.lower() in SCRIPT_EXT
    if parts[0] == "data":
        return rel.suffix.lower() in DATA_EXT
    if parts[0] == "assets":
        return rel.suffix.lower() in ASSET_EXT
    if parts[0] == "docs":
        return rel.suffix.lower() in DOC_EXT
    if parts[0] == "chroma_db":
        return not omit_db and name not in {"chroma.sqlite3-shm", "chroma.sqlite3-wal"}
    return False


def candidates(root: Path, omit_db: bool) -> list[Path]:
    found: list[Path] = []
    for name in ["app_fast.py", "app.py", "settings.json", ".env.example", "requirements.txt", "pyproject.toml", "uv.lock"]:
        f = root / name
        if f.is_file() and not f.is_symlink() and include(Path(name), omit_db=omit_db):
            found.append(Path(name))
    found.extend(Path(f.name) for f in sorted(root.glob("requirements-*.txt")) if f.is_file() and not f.is_symlink())
    for top in sorted(ALLOWED_TOP):
        d = root / top
        if not d.is_dir() or d.is_symlink():
            continue
        for dirpath, dirnames, filenames in os.walk(d, followlinks=False):
            dirnames[:] = sorted(k for k in dirnames if k not in DENIED_DIRS and not k.startswith("."))
            for filename in sorted(filenames):
                path = Path(dirpath) / filename
                if path.is_symlink():
                    continue
                rel = path.relative_to(root)
                if include(rel, omit_db=omit_db):
                    found.append(rel)
    return sorted(set(found), key=lambda f: f.as_posix())


def secret_hits(root: Path, filelist: list[Path]) -> list[str]:
    hits: list[str] = []
    for rel in filelist:
        if rel.suffix.lower() not in TEXT_EXT and rel.name != ".env.example":
            continue
        f = root / rel
        if f.stat().st_size > 8_000_000:
            hits.append(f"{rel} (텍스트 파일이 8MB를 넘어 자동 점검 불가)")
            continue
        s = f.read_text(encoding="utf-8", errors="replace")
        for pat in SECRET_PATTERNS:
            if pat.search(s):
                hits.append(f"{rel} (비밀키 패턴 검출, 값을 출력하지 않음)")
                break
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description="초록 주치의 SSAFY 제출용 ZIP 생성 (읽기 전용/비밀값 제외)")
    ap.add_argument("--region", default="대전", help="지역, 예: 대전")
    ap.add_argument("--class", dest="class_name", required=True, help="반 명칭: 실제 반 정보")
    ap.add_argument("--name", required=True, help="제출자 실제 성명")
    ap.add_argument("--outdir", type=Path, default=ROOT.parent / "제출물", help="제출 ZIP을 만들 위치 (기본: 프로젝트 폴더 옆 제출물/)")
    ap.add_argument("--omit-db", action="store_true", help="대용량 DB 제외, 재색인 절차가 필요한 코드 제출일 때만")
    ap.add_argument("--dry-run", action="store_true", help="ZIP 작성 없이 구성 및 주의사항 확인")
    args = ap.parse_args()
    region = valid_label(args.region, "지역")
    class_name = valid_label(args.class_name, "반")
    name = valid_label(args.name, "성명")
    readme = ROOT / "README_SUBMISSION_READY.md"
    if not readme.exists():
        readme = ROOT / "README.md"
    needed = CORE_REQUIRED + DOCS_REQUIRED
    missing = [x for x in needed if not (ROOT / x).is_file()]
    if missing:
        print("[중단] 필수 제출 파일 누락:")
        for m in missing:
            print(" -", m)
        return 2
    if not readme.exists():
        print("[중단] README가 없습니다.")
        return 2
    rels = candidates(ROOT, omit_db=args.omit_db)
    hits = secret_hits(ROOT, rels)
    if hits:
        print("[중단] 아래 파일에 비밀키 패턴/검사 불가 항목이 있습니다. 값은 출력하지 않습니다.")
        for h in hits: print(" -", h)
        return 3
    required_rel = [Path(x) for x in needed]
    if any(p not in rels for p in required_rel):
        print("[중단] 필수 파일이 ZIP 대상 목록에서 제외됩니다. 목록 규칙을 검토하세요.")
        for r in required_rel:
            if r not in rels: print(" -", r)
        return 3
    shots = [p for p in rels if p.parts[:2] == ("docs", "screenshots") and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".pdf"}]
    warnings = []
    if not shots: warnings.append("docs/screenshots/에 테스트 화면이 없습니다. 요구사항 검증 이미지 첨부 필요.")
    if args.omit_db: warnings.append("ChromaDB를 제외합니다. 새 실행 환경에서 색인 재현이 필요합니다.")
    else:
        dbfiles = [p for p in rels if p.parts[0] == "chroma_db"]
        if not dbfiles: warnings.append("ChromaDB 파일이 들어 있지 않습니다. 앱 바로 실행이 어려울 수 있습니다.")
    qa = ROOT / "docs" / "셀프_상호_체크리스트.md"
    qa_text = qa.read_text(encoding="utf-8", errors="replace")
    if qa_text.count("미확인") >= 8: warnings.append("셀프·상호 체크리스트가 대부분 미확인 상태입니다. 공식 양식 및 상호 점검 결과를 제출 전에 채우세요.")
    if "[작성]" in qa_text: warnings.append("셀프·상호 체크리스트에 [작성] 표시가 남아 있습니다.")
    license_doc = ROOT / "docs" / "출처_이용조건_점검표.md"
    if "[ ]" in license_doc.read_text(encoding="utf-8"):
        warnings.append("출처 이용조건 점검표에 미완료 항목이 있습니다. 데이터 재배포 범위를 확인하세요.")
    name_zip = f"AI 코어프로젝트 2_초록주치의_{region}_{class_name}_{name}.zip"
    size = sum((ROOT / rel).stat().st_size for rel in rels) + readme.stat().st_size
    print("=== 최종 제출 ZIP 구성 점검 ===")
    print("프로젝트:", ROOT)
    print("파일명:", name_zip)
    print(f"포함 파일 {len(rels) + 1}개 / 원본 파일 합계 {size / (1024*1024):.1f} MB / 스크린샷 {len(shots)}개")
    print("민감 파일: .env/.venv/.git/backup/log/cache/키 파일 제외 (텍스트 비밀키 검사 통과)")
    for w in warnings: print("[확인 필요]", w)
    print("[주의] 이미지 내부의 민감정보, 사용 자료의 재배포 권리는 자동 검사할 수 없습니다.")
    if args.dry_run:
        print("[DRY RUN] ZIP은 만들지 않았습니다.")
        return 0
    outdir = args.outdir.resolve()
    if ROOT == outdir or ROOT in outdir.parents:
        print("[중단] 출력 폴더를 프로젝트 바깥으로 지정하세요.")
        return 3
    outdir.mkdir(parents=True, exist_ok=True)
    target = outdir / name_zip
    if target.exists():
        print("[중단] 동일 이름 ZIP이 이미 있습니다. 기존 제출물을 확인하고 이름 충돌을 해소하세요:", target)
        return 3
    root_folder = "초록주치의/"
    try:
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
            z.write(readme, arcname=root_folder + "README.md")
            for rel in rels:
                z.write(ROOT / rel, arcname=root_folder + rel.as_posix())
        with zipfile.ZipFile(target) as z:
            bad = z.testzip()
            archived = z.namelist()
            forbidden = [x for x in archived if "/.env" in x and not x.endswith("/.env.example") or "/.venv/" in x or "/backups/" in x]
            if bad or forbidden or not any(x.endswith("/README.md") for x in archived):
                raise RuntimeError(f"ZIP 검사 실패: 손상={bad}, 제외규칙 위반={len(forbidden)}")
    except Exception:
        target.unlink(missing_ok=True)
        raise
    print("[생성 완료]", target)
    print("[ZIP 무결성] OK")
    if warnings:
        print("[중요] ZIP 생성은 성공했지만, 위 확인 필요 항목이 남아 있습니다. 검증 완료로 오해하지 마세요.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
