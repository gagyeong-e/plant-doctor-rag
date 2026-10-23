"""RAG 그래프의 retrieve 노드에 같은 원문 URL 기준 출처 병합 기능을 연결한다.

변경되는 파일: rag_core/fast_consult_graph.py, consult_graph.py, graph.py
각 파일의 retrieve 반환 구조가 예상과 다르면 안전하게 중단한다.
기존 코드 백업: backups/citation_wiring/YYYY.../<파일명>

사용: python scripts/18_connect_source_citations.py --check
      python scripts/18_connect_source_citations.py
"""
from __future__ import annotations

import argparse
import ast
import datetime
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ("fast_consult_graph.py", "consult_graph.py", "graph.py")
IMPORT = "from .source_citations import group_by_source"


def dict_evidence_expr(node: ast.AST) -> ast.AST | None:
    if not isinstance(node, ast.Return) or not isinstance(node.value, ast.Dict):
        return None
    for key, value in zip(node.value.keys, node.value.values):
        if isinstance(key, ast.Constant) and key.value == "evidence":
            return value
    return None


def patch_content(src: str, filename: str) -> tuple[str, str]:
    tree = ast.parse(src, filename=filename)
    funcs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "retrieve"]
    if len(funcs) != 1:
        raise RuntimeError("최상위 retrieve 함수가 정확히 한 개 있어야 합니다")
    func = funcs[0]
    if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "group_by_source"
           for n in ast.walk(func)):
        return src, "이미 연결됨 (수정 생략)"
    returns = [n for n in ast.walk(func) if isinstance(n, ast.Return)]
    if len(returns) != 1:
        raise RuntimeError("retrieve 함수의 반환 경로가 예상과 다릅니다")
    ret = returns[0]
    val = dict_evidence_expr(ret)
    if isinstance(val, ast.Name) and val.id == "evidence":
        assignment = "evidence = group_by_source(evidence, result['plant_name'])"
    elif (isinstance(val, ast.Subscript) and isinstance(val.value, ast.Name)
          and val.value.id == "result" and isinstance(val.slice, ast.Constant)
          and val.slice.value == "evidence"):
        assignment = "result['evidence'] = group_by_source(result['evidence'], result['plant_name'])"
    else:
        raise RuntimeError("'evidence' 반환 변수가 예상과 다릅니다")
    # 안전: retrieve 함수 안에 반드시 result = ... 형태의 바인딩이 있어야 한다.
    result_found = any(isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'result' for t in n.targets)
                       for n in ast.walk(func))
    if not result_found:
        raise RuntimeError("retrieve 안에서 result 변수 할당을 찾지 못했습니다")
    lines = src.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in src else "\n"
    indent = lines[ret.lineno-1][:ret.col_offset]
    lines.insert(ret.lineno - 1, indent + "# 동일한 원문 URL을 하나의 근거 번호로 통합" + newline + indent + assignment + newline)
    text = "".join(lines)
    if IMPORT not in text:
        # future import 뒤에 들어가도록, 기존 retrieval import 바로 뒤에 한 줄 추가
        for i, line in enumerate(text.splitlines(keepends=True)):
            if line.startswith('from .retrieval import '):
                arr = text.splitlines(keepends=True)
                arr.insert(i+1, IMPORT + newline)
                text = ''.join(arr)
                break
        else:
            raise RuntimeError("기존 retrieval import 지점을 찾을 수 없습니다")
    compile(text, filename, 'exec')
    return text, "연결 코드 추가"


def run(check: bool):
    files = [ROOT/'rag_core'/f for f in TARGETS]
    srcmap: dict[Path, str] = {}
    for path in files:
        if not path.is_file():
            raise FileNotFoundError(f"필수 파일 없음: {path}")
        srcmap[path] = path.read_text(encoding='utf-8-sig')
    module = ROOT/'rag_core'/'source_citations.py'
    if not module.is_file():
        raise FileNotFoundError('rag_core/source_citations.py가 없습니다')
    compile(module.read_text(encoding='utf-8-sig'), str(module), 'exec')
    changed = {}
    for path, src in srcmap.items():
        new, message = patch_content(src, path.name)
        print(f"[{'확인' if check else '적용'}] {path.name}: {message}")
        if new != src:
            changed[path] = new
    if check:
        print(f"사전 확인 완료: 변경 대상 {len(changed)}개 / DB·API 변경 없음")
        return
    if not changed:
        print('모두 이미 적용된 상태입니다. 중복 수정하지 않았습니다.')
        return
    folder = ROOT/'backups'/'citation_wiring'/datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    folder.mkdir(parents=True,exist_ok=False)
    # 전체 원본 백업 후 교체; 임시 파일을 직접 같은 폴더에 쓰지 않아도 데이터 손상 위험은 낮음.
    for path in changed:
        shutil.copy2(path,folder/path.name)
    for path, new in changed.items():
        path.write_text(new,encoding='utf-8')
    print(f'적용 완료: {len(changed)}개 파일. 원본 백업: {folder}')
    print('확인: python scripts/15_test_source_citations.py')
    print('확인: grep -Rni "group_by_source" rag_core --include="*.py"')
    print('참고: 실제 답변 인용 품질과 중복 출처가 없는지는 Streamlit에서 새 질문으로 확인해야 합니다.')


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--check',action='store_true',help='수정 없이 패치 가능 여부 확인')
    args=parser.parse_args()
    try:
        run(args.check)
    except Exception as exc:
        print(f'[안전 중단] {type(exc).__name__}: {exc}')
        raise SystemExit(1)
