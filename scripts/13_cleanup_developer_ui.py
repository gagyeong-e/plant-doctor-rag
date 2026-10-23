"""초록 주치의 제출용 UI 정리: 개발자용 옵션 접기 및 정확한 출처 문구.

Git Bash 프로젝트 최상위에서:
    python scripts/13_cleanup_developer_ui.py --check
    python scripts/13_cleanup_developer_ui.py

app_fast.py만 변경. 변경 전 app_fast.before_ui_cleanup.bak 자동 백업.
프로젝트 파일 구조가 예상과 다르면 오류로 중단하며 원본은 그대로 유지.
"""
from __future__ import annotations
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "app_fast.py"
BACKUP = ROOT / "app_fast.before_ui_cleanup.bak"

OLD = """    fast_mode = st.checkbox("⚡ 빠른 상담 (실험용)", value=True)
    optimize_generation = st.checkbox(
        "🛠️ GMS 답변 속도 개선 실험", value=True,
        help="ON: 추론 강도/출력 길이를 제한하며 GMS 호출별 시간을 기록합니다. OFF: 원래 답변 생성 코드를 사용합니다.",
    )
    st.caption("속도 비교 시 '빠른 상담' 설정을 동일하게 유지하고, GMS 개선 설정만 ON/OFF 해보세요.")
    if fast_mode:
        st.caption("검색어 추출·후보 선별용 GMS 호출을 생략해 속도를 비교해요. F2003/4 기능은 실행하지 않습니다.")
    else:
        st.caption("전체 검증 모드: F2003·F2004·F2006~F2008을 모두 실행합니다.")"""

NEW = """    # 정식 상담에서는 F2003/F2004 검색어·문서 선별을 생략하지 않는다.
    # 성능 비교 옵션은 사용자에게 기본 노출하지 않고 개발자 설정에 둔다.
    with st.expander("🔧 개발자 설정", expanded=False):
        fast_mode = st.checkbox(
            "⚡ 빠른 상담 (F2003·F2004 생략)", value=False,
            help="개발/속도 비교 전용. 켜면 필수 검색어 추출·문서 선별 프롬프트를 실행하지 않습니다.",
        )
        optimize_generation = st.checkbox(
            "GMS 답변 속도 최적화", value=True,
            help="ON: 지원되는 추론 강도와 출력 토큰 설정을 적용합니다. OFF: 기존 답변 생성 방식입니다.",
        )
        st.caption("기본값은 필수 프롬프트를 모두 수행하는 정식 상담 + GMS 답변 최적화입니다.")
        if fast_mode:
            st.warning("현재는 속도 테스트용 간편 경로입니다. F2003·F2004를 실행하지 않아요.")"""

OLD_FOOTER = "자료 출처: 농촌진흥청 농사로 식물 관리 API. 위키백과 후보는 아직 색인되지 않았습니다. 빠른 모드는 필수 프롬프트 시연을 대체하지 않습니다."
NEW_FOOTER = ("자료 출처: 농촌진흥청 농사로 식물 관리 API 및 선별 색인된 일부 한국어 위키백과 문서. "
              "위키백과 정보는 문서별로 출처·편집 이력·CC BY-SA 라이선스를 확인해야 합니다. "
              "개발자 설정의 빠른 상담은 필수 프롬프트 검증을 대체하지 않습니다.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="파일이 패치 가능한지 검사만 수행")
    args = parser.parse_args()
    if not TARGET.is_file():
        raise SystemExit("app_fast.py를 찾지 못했습니다. 프로젝트 최상위에 파일이 있는지 확인하세요.")
    original = TARGET.read_text(encoding="utf-8-sig")
    if 'with st.expander("🔧 개발자 설정", expanded=False):' in original:
        print("이미 정리된 버전입니다. 파일을 변경하지 않습니다.")
        return
    if original.count(OLD) != 1:
        raise SystemExit("사이드바 코드가 예상과 달라 패치를 중단했습니다. app_fast.py를 수정하지 않았습니다.")
    updated = original.replace(OLD, NEW)
    if OLD_FOOTER in updated:
        updated = updated.replace(OLD_FOOTER, NEW_FOOTER)
    else:
        print("참고: 기존 출처 안내 문구가 달라, 출처 안내 문구는 자동 변경하지 않습니다.")
    # 파일을 덮어쓰기 전에 문법 검사. 오류가 있다면 원본 보존.
    compile(updated, str(TARGET), "exec")
    if args.check:
        print("[검사 통과] 기존 app_fast.py는 안전하게 패치 가능합니다. 아직 변경하지 않았습니다.")
        return
    if not BACKUP.exists():
        BACKUP.write_text(original, encoding="utf-8")
        print("백업 생성:", BACKUP)
    else:
        print("기존 백업 유지:", BACKUP)
    TARGET.write_text(updated, encoding="utf-8")
    print("완료: 개발자 설정 접기 / 빠른 상담 기본 OFF / GMS 최적화 기본 ON")
    print("완료: 현재 위키백과 색인 상태에 맞는 출처 안내 (일치하는 문구에 한함)")
    print("변경된 파일:", TARGET)


if __name__ == "__main__":
    main()
