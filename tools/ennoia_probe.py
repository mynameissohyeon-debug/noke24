# -*- coding: utf-8 -*-
"""엔노이아 에이전트 연결 점검 (Colab/로컬에서 1회 실행).

목적: 배포한 에이전트가 응답하는지, 응답 JSON이 어떤 모양인지, 우리 서버가 텍스트를 뽑을 수 있는지 확인.
안전: 키는 getpass(화면에 안 보임)로 입력받거나 환경변수에서 읽고, 어디에도 출력하지 않습니다.
      출력 결과는 값이 짧게 잘려 있어 그대로 채팅에 붙여 넣어도 키가 노출되지 않습니다.

사용:  python tools/ennoia_probe.py
"""
import getpass
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import httpx  # noqa: E402

from app import textgen  # noqa: E402
from app.ennoia import EnnoiaClient, EnnoiaError, _extract_text  # noqa: E402


def ask(name, secret=False, default=""):
    v = os.environ.get(name, "").strip()
    if v:
        return v
    prompt = f"{name} 입력{' (보이지 않습니다)' if secret else ''}{f' [기본 {default}]' if default else ''}: "
    v = (getpass.getpass(prompt) if secret else input(prompt)).strip()
    return v or default


def shape(obj, depth=0, maxd=5):
    """값은 40자까지만, 구조(키·타입·길이)만 보여준다."""
    pad = "  " * depth
    if depth > maxd:
        return pad + "…"
    if isinstance(obj, dict):
        lines = []
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                lines.append(f"{pad}{k}: {type(v).__name__}({len(v)})")
                lines.append(shape(v, depth + 1, maxd))
            else:
                lines.append(f"{pad}{k}: {short(v)}")
        return "\n".join(lines)
    if isinstance(obj, list):
        lines = []
        for i, v in enumerate(obj[:3]):
            if isinstance(v, (dict, list)):
                lines.append(f"{pad}[{i}] {type(v).__name__}({len(v)})")
                lines.append(shape(v, depth + 1, maxd))
            else:
                lines.append(f"{pad}[{i}] {short(v)}")
        if len(obj) > 3:
            lines.append(f"{pad}… (+{len(obj) - 3})")
        return "\n".join(lines)
    return pad + short(obj)


def short(v):
    s = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
    s = s.replace("\n", "\\n")
    return (s[:40] + "…") if len(s) > 40 else s


SAMPLE = {
    "id": 1, "name": "(주) 가○○○○", "region": "경기도 수원시 팔달구", "dong": "인계동",
    "ind_label": "도매 및 소매업", "ind_name": "", "grade": "상", "cnt": 48, "new3": 6, "persist3": 3, "post": "none",
    "top_pct": 4.2, "size_band": "30~99명", "net3": 4, "series": [1, 2, 3], "series_months": ["2026-06", "2026-07", "2026-08"],
    "base_month": "2026-08", "window_months": 3,
}
META = {"months": ["2026-04", "2026-05", "2026-06", "2026-07", "2026-08"], "window_months": 3, "base_month": "2026-08",
        "grade_hit": {"상": 0.767, "중": 0.387, "하": 0.099, "base": 0.223}}


def main():
    print("엔노이아 연결 점검 — 입력한 값은 이 화면에 출력되지 않습니다.\n")
    os.environ["ENNOIA_API_KEY"] = ask("ENNOIA_API_KEY", secret=True)
    os.environ["ENNOIA_PROJECT"] = ask("ENNOIA_PROJECT")
    os.environ["ENNOIA_AGENT_ID"] = ask("ENNOIA_AGENT_ID")
    os.environ["ENNOIA_AGENT_VERSION"] = ask("ENNOIA_AGENT_VERSION", default="1")
    c = EnnoiaClient()
    if not c.enabled:
        print("입력이 비어 있습니다. 다시 실행하세요.")
        return

    facts = textgen.build_facts(SAMPLE, META)
    tests = [("EXPLAIN", textgen.prompt_explain(facts)),
             ("DRAFT", textgen.prompt_draft(facts, "물류·배송 사무", "관련 자격증을 준비 중인 신입 구직자입니다."))]

    # 1) 원시 응답 구조 확인
    url = f"{c.base}/api/multi-agents/chat/{c.agent}/{c.version}/completions/dispatch"
    headers = {"project": c.project, "apiKey": c.key, "Content-Type": "application/json; charset=utf-8", "Accept": "application/json"}
    body = {"multiAgentId": c.agent, "multiAgentVersion": c.version,
            "messages": [{"role": "user", "content": [{"type": "text", "text": tests[0][1]}]}]}
    try:
        r = httpx.post(url, headers=headers, json=body, timeout=60)
    except httpx.HTTPError as e:
        print(f"[네트워크 오류] {type(e).__name__}")
        return
    print(f"[HTTP] {r.status_code}  content-type={r.headers.get('content-type', '')}  bytes={len(r.content)}")
    if r.status_code >= 400:
        print("본문(앞 200자):", r.text[:200].replace(c.key, "***"))
        print("→ 401/403: 키·프로젝트 값 확인, 404: 에이전트 ID/버전 확인, 에이전트가 '배포'되었는지 확인")
        return
    try:
        j = r.json()
        print("[응답 JSON 구조]")
        print(shape(j))
        print("\n[서버가 뽑아낸 텍스트(앞 80자)]", repr(_extract_text(j)[:80]))
    except ValueError:
        print("[JSON 아님] 앞 120자:", r.text[:120].replace("\n", "\\n"))

    # 2) 실제 서비스 경로로 두 작업 시험 (템플릿 대체 없이 AI 출력만 검사)
    print("\n[서비스 경로 시험]")
    for name, prompt in tests:
        try:
            raw = c.complete(prompt)
        except EnnoiaError as e:
            print(f"- {name}: 호출 실패 ({e})")
            continue
        ok = textgen.clean_output(raw)
        print(f"- {name}: 길이 {len(raw)}자, 출력 검사 {'통과' if ok else '탈락(단정 표현·연락처·길이 중 하나)'}")
        print("  앞 120자:", raw[:120].replace("\n", "\\n"))
    print("\n끝. 위 출력에는 키가 포함되지 않습니다.")


if __name__ == "__main__":
    main()
