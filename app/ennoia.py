# -*- coding: utf-8 -*-
"""엔노이아 에이전트 호출 클라이언트.

- 키·ID는 서버 환경변수로만 읽는다. 화면·로그·응답에 절대 내보내지 않는다.
- 호출 형식은 OT 영상의 '코드 보기' 예제를 따름:
    POST {BASE}/api/multi-agents/chat/{agentId}/{version}/completions/dispatch
    headers: project, apiKey, Content-Type, Accept
    body   : {"multiAgentId":..., "multiAgentVersion":..., "messages":[{"role":"user","content":[{"type":"text","text":...}]}]}
- 응답 JSON 구조는 에이전트마다 다를 수 있어 여러 형태를 허용해 텍스트를 뽑는다.
  (구조 확인: tools/ennoia_probe.py)
"""

# ============================================================================
# 파일  app/ennoia.py — 엔노이아 에이전트 호출 클라이언트
# 역할  엔노이아(생성형 AI) 서버에 요청을 보내고, 응답에서 문장만 뽑는다. 키·ID 는 서버 환경변수로만 읽고 어디에도 출력하지 않는다.
#
# 구역  (Ctrl+F 로 "§번호" 를 검색)
#   §1  오류 형식과 응답 해석
#   §2  호출 클라이언트
#
# 자주 고치는 곳
#   · 환경변수 이름·기본값 → EnnoiaClient.__init__ (ENNOIA_API_KEY / PROJECT / AGENT_ID / AGENT_VERSION / BASE / TIMEOUT, LLM_MODE). 값은 Render 화면에서 입력
#   · 응답 모양이 바뀌어 문장을 못 뽑을 때 → _extract_text   (모양 확인은 tools/ennoia_probe.py)
#   · 대기 한도 ENNOIA_TIMEOUT(기본 25초) → 화면 app.js COPY 의 '25초' 문구와 같게 맞춤
#
# 함께 봐야 하는 곳
#   · app/main.py — _generate() 가 complete() 를 호출
#   · docs/ennoia_agent_prompt.md — 엔노이아 에이전트에 붙여 넣는 지침
#   · tools/ennoia_probe.py — 실제 연결·응답 모양 점검
#
# 주의  이 머리말과 구역 표시는 주석입니다. 지워도 동작은 같지만, 고친 뒤에는 목록과 맞는지 확인하세요.
# 확인  python tests/smoke_test.py   (모의 서버로 확인, 외부 접속 없음)
# ============================================================================
import json
import logging
import os

import httpx

log = logging.getLogger("noke24.ennoia")


# ============================================================================
# §1  오류 형식과 응답 해석 — EnnoiaError, _extract_text(여러 응답 구조 허용), _parse_sse(스트림 응답)
# ============================================================================
class EnnoiaError(Exception):
    pass


def _extract_text(obj):
    """다양한 응답 구조에서 어시스턴트 텍스트를 추출."""
    if isinstance(obj, str):
        return obj
    if isinstance(obj, list):
        # 마지막 어시스턴트 메시지 우선
        for it in reversed(obj):
            if isinstance(it, dict) and str(it.get("role", "")).lower() in ("assistant", "ai", "model"):
                t = _extract_text(it.get("content", it))
                if t:
                    return t
        parts = [_extract_text(it) for it in obj]
        parts = [p for p in parts if p]
        return "\n".join(parts) if parts else ""
    if isinstance(obj, dict):
        if obj.get("type") == "text" and isinstance(obj.get("text"), str):
            return obj["text"]
        if isinstance(obj.get("choices"), list) and obj["choices"]:
            c = obj["choices"][0]
            if isinstance(c, dict):
                t = _extract_text(c.get("message") or c.get("delta") or c)
                if t:
                    return t
        for k in ("output", "answer", "result", "response", "content", "text", "message", "messages", "data"):
            if k in obj:
                t = _extract_text(obj[k])
                if t:
                    return t
    return ""


def _parse_sse(raw):
    chunks = []
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            chunks.append(_extract_text(json.loads(payload)))
        except Exception:
            chunks.append(payload)
    return "".join(c for c in chunks if c)


# ============================================================================
# §2  호출 클라이언트 — 환경변수 읽기, enabled(AI 사용 가능 여부), complete()
# ============================================================================
class EnnoiaClient:
    def __init__(self):
        self.key = os.environ.get("ENNOIA_API_KEY", "").strip()
        self.project = os.environ.get("ENNOIA_PROJECT", "").strip()
        self.agent = os.environ.get("ENNOIA_AGENT_ID", "").strip()
        self.version = os.environ.get("ENNOIA_AGENT_VERSION", "1").strip() or "1"
        self.base = os.environ.get("ENNOIA_BASE", "https://api.ennoia.so").rstrip("/")
        self.timeout = float(os.environ.get("ENNOIA_TIMEOUT", "25"))
        self.mode = os.environ.get("LLM_MODE", "auto").strip().lower()  # auto | template

    @property
    def enabled(self):
        return self.mode != "template" and all([self.key, self.project, self.agent])

    def complete(self, prompt):
        if not self.enabled:
            raise EnnoiaError("disabled")
        url = f"{self.base}/api/multi-agents/chat/{self.agent}/{self.version}/completions/dispatch"
        headers = {
            "project": self.project,
            "apiKey": self.key,
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
        }
        body = {
            "multiAgentId": self.agent,
            "multiAgentVersion": self.version,
            "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}]}],
        }
        try:
            r = httpx.post(url, headers=headers, json=body, timeout=self.timeout)
        except httpx.HTTPError as e:
            raise EnnoiaError(f"network:{type(e).__name__}") from None
        if r.status_code >= 400:
            raise EnnoiaError(f"http:{r.status_code}")
        ctype = r.headers.get("content-type", "")
        if "event-stream" in ctype:
            text = _parse_sse(r.text)
        else:
            try:
                text = _extract_text(r.json())
            except ValueError:
                text = r.text
        text = (text or "").strip()
        if not text:
            raise EnnoiaError("empty")
        return text
