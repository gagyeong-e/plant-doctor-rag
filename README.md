# 🌱 초록 주치의 — 근거 기반 반려식물 상태 상담 서비스

> **식물의 이상 신호를 이해하고, 증상·재배 환경에 맞는 관리 방법을 실제 문서 근거와 함께 안내하는 RAG 서비스**

## 1. 서비스 소개

- **대상**: 실내 반려식물을 기르는 사용자
- **핵심 문제**: 잎끝 갈변, 황변, 과습·건조, 해충 의심 등 문제의 원인이 여러 가지여서 신뢰할 자료와 추가 확인 질문이 필요함
- **핵심 해결**: 식물별 메타데이터와 외부 관리 문서를 검색한 뒤, 확정 진단을 지양하며 가능한 원인·확인 사항·권장 관리를 출처와 함께 제공
- **면책**: 이미지 진단 및 식물 병명 확진 서비스가 아니며, 문서가 뒷받침하지 않는 내용은 단정하지 않음

## 2. 사용자 기능

1. **식물별 상담(F2009)** — 217종 중 식물을 선택하고 식물별 대화를 분리하여 관리(실제 식물 전환·복귀 검증)
2. **상태 점검(F2010)** — 증상·재배 방식·물 종류 객관식 + 추가 서술형 입력, 문헌 기반 관리 안내
3. **자유 상담(F2007~F2008)** — RAG 검색·LangGraph 2노드로 답변하고 실제 인용 출처 표시
4. **조건으로 식물 찾기(F2011)** — 자연어에서 광량·물주기 조건을 해석해 실제 메타데이터 충족 식물만 표시; 복합조건 0건은 조건별 후보로 명확히 구분. 결과 식물→상담 연결까지 실사용 검증
5. **진행·오류 안내(F2012)** — 검색·답변 진행 상태 및 일부 오류 메시지 제공. 누락 상황별 최종 실험 결과는 검증표 참조

**권장 설정**: 개발자 설정에서 `빠른 상담 = OFF`, `GMS 답변 속도 최적화 = ON`. 빠른 상담 ON은 실험용이며 필수 프롬프트 1·2를 생략함.

## 3. 기술 구성

- **언어/웹**: Python, Streamlit
- **LLM**: SSAFY GMS / GPT-5 nano (로컬 `.env`에서 모델과 주소 설정)
- **오케스트레이션**: LangGraph (`retrieve` → `generate`), LangChain
- **검색/저장**: ChromaDB의 `plant_meta`, `plant_docs` 2개 컬렉션
- **임베딩**: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`
- **자료 원천**: 농촌진흥청 농사로 API, 한국어 위키백과, NC State Extension 사실관계 참고 노트

## 4. 현재 데이터 검증 기준(2026-10-22 로컬 테스트)

| 항목 | 확인 결과 |
|---|---|
| 식물 메타데이터 원본 및 색인 | 각 217건 |
| 외부 상세 문서 원본 | 농사로 217건 |
| `plant_docs` 청크 수(기본 청킹 복구 후) | 276건 |
| 관음죽(12963) 외부 원문 | 농사로·한국어 위키백과·NC State Extension 각각 1건, 총 3건 (NC 원문 링크 방문까지 검증) |
| F2004 관음죽 선별 예시 | 후보 7, 선택 3, 제외 4 |
| 청크 크기 실험 | 500/80:276 → 250/50:281 → 500/80:276 |
| GMS 성능 실험(빠른 상담) | 생성 OFF:40.35초 / 최적화 ON:17.75초 (단회 측정) |

> **정확한 범위**: 관음죽의 선별 후 증분 색인을 입증함. 이전에 전체 색인한 농사로 217건은 선별 전 색인된 기록이 남아 있으므로 '전 항목 선별 후 색인 완료'라고 주장하지 않음.

## 5. 설치 및 실행 (Windows / VS Code Git Bash)

프로젝트 루트에서 기존 가상환경을 활성화한다.

```bash
source .venv/Scripts/activate
python -m pip install -r requirements-data.txt
python -m pip install -r requirements-index.txt
python -m pip install -r requirements-graph.txt
python -m pip install -r requirements-ui.txt
python -m streamlit run app_fast.py --server.fileWatcherType=none
```

가상환경이 없는 경우에만 `python -m venv .venv`를 먼저 실행한다. 위 네 requirements 파일은 **실제 프로젝트에 존재하는지 점검** 후 사용한다.

### 환경변수

`.env.example`을 참고해 `.env`를 **로컬에서만** 생성하고 다음을 설정한다. 실제 키는 공개 저장소나 제출 ZIP에 넣지 않는다.

```dotenv
NONGSARO_API_KEY=발급받은_키
NONGSARO_BASE_URL=https://api.nongsaro.go.kr/service/garden
GMS_KEY=발급받은_키
GMS_MODEL=gpt-5-nano
GMS_BASE_URL=https://gms.ssafy.io/gmsapi/api.openai.com/v1/
WIKI_CONTACT=관리하는_연락처_또는_사용자페이지_URL
```

> 샘플 문자열은 실제 인증키가 아니다. GMS URL과 사용 모델은 사용자의 SSAFY 환경 및 발급 조건에 따라 점검한다.

### 데이터 준비 및 색인

데이터 원본이 없는 **새 환경**에서는 먼저 농사로 키를 설정하고 자료를 수집한다. **이미 색인한 사용자는 아래 스크립트를 불필요하게 재실행하지 않는다.**

```bash
python scripts/01_collect_plants.py
python scripts/02_enrich_metadata.py
python scripts/02_audit_data.py
python scripts/03_build_index.py
```

`03_build_index.py`는 기존 컬렉션을 **재생성할 수 있으므로** 현재 개발 DB에서 무심코 실행하면 안 된다. 위키백과 후보와 추가 노트를 `data/`에 준비한 다음 **증분 색인**으로 연결한다.

```bash
python scripts/11_select_index_documents.py --preview
python scripts/11_select_index_documents.py
python scripts/12_verify_external_index.py --plant-id 12963
```

**현재 제출 ZIP에 ChromaDB를 포함할지 여부는 제출 용량·권리·재현 가능성을 확인한 뒤 결정한다.** ChromaDB를 제외하면 데이터 재생성 절차를 충분히 제공해야 한다.

## 6. 제출용 주요 점검

```bash
python scripts/17_submission_preflight.py
python scripts/14_test_planning_json.py
python scripts/15_test_source_citations.py
python scripts/10_test_plant_finder.py --query '햇빛이 잘 드는 곳에서 키울 식물'
```

테스트 항목과 미확인 사항은 `docs/최종_QA_실행표.md`, 기능별 상태는 `docs/요구사항_대조표.md`에 기재.

## 7. RAG 작동 개요

1. 프롬프트 1(F2003): 선택 식물·사용자 질문에서 검색어, 증상, 재배 환경, 추가 질문 추출(JSON)
2. 프롬프트 2(F2004): 외부 문서 후보에서 관련 문서 선별(JSON); 선택 식물 자체의 문서는 필수 포함
3. F2005: 선택 문서를 청킹(기본 500자 / overlap 80자)·`plant_docs`에 증분 upsert
4. F2006: `plant_meta` 식물 메타데이터 필수 포함 + `plant_docs` 의미 검색, 중복 제거·식물 ID 필터
5. 프롬프트 3(F2007): LangGraph 검색·생성 2노드; 제공된 근거만 사용
6. F2008: 사용된 `[근거 n]`만 화면에 표시, 동일 원문 URL은 한 출처로 통합

## 8. 알려진 제한 / 개선 후보

- 현재 시연은 관음죽 중심의 외부 자료 3곳 결합을 검증함; 217종 모두에 별도 위키백과·NC State 자료가 확보된 것은 아님.
- F2004 선별이 런타임에 적용되고 관음죽에 증분 색인을 검증했으나, 전체 농사로 문서가 그 순서로 처음 색인된 것은 아님.
- 인용 **번호 유효성**은 확인하지만, **주장과 근거의 의미적 적합성**을 자동 보증하지 않음.
- 증상 문진 객관식은 고정형이며, 모델의 추가 질문을 동적 객관식으로 자동 변환하지 않음.
- '빠른 상담 ON'은 전체 필수 프롬프트 검증이 아닌 비교 실험 모드.
- 식물별 해충·병해 증상의 설명 밀도가 다르므로 근거가 부족하면 확정 판단하지 않음.
- 응답 시간은 GMS 상태·캐시·모델 로딩에 따라 달라짐. 17.75초는 단회 측정값이며 보장값이 아님.

## 9. 라이선스 및 출처

`docs/출처_이용조건_점검표.md`에 **실제 이용한 각 원문 URL, 저작자 표기·문서 이력·권리 확인 사항**을 작성. 위키백과 원문·이미지의 재배포 범위를 별도로 확인해야 한다.

## 10. 최종 사용자 QA 결과(2026-10-22)

- 관음죽에서 다른 식물로 변경했다가 돌아와도 종별 대화가 섞이지 않고 복원됨: **통과**.
- 자연어 조건 탐색 결과에서 선택한 식물의 상담 화면으로 이동: **통과**.
- 같은 농사로 URL은 하나의 출처로 통합되고, NC State Extension 원문 링크는 실제 브라우저에서 열림: **통과**.
- F2012의 API 키 누락·색인 없음 재현, F2008 무인용 안내: **최종 별도 점검 필요**.

## 11. 프로젝트 산출물

- `docs/요구사항정의서_초안.md`
- `docs/RAG_파이프라인_설계서.md`
- `docs/요구사항_대조표.md`
- `docs/최종_QA_실행표.md`
- `docs/출처_이용조건_점검표.md`
- `docs/셀프_상호_체크리스트.md`
- `docs/screenshots/` (사용자 PC에서 확인·캡처한 화면 첨부)

*현재 검증 근거를 반영한 제출용 README 초안이다. 미검증 항목 및 출처 권리 조건은 제출 전에 최종 검토한다.*
