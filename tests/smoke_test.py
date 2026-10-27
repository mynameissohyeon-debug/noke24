# -*- coding: utf-8 -*-
"""스모크 테스트: 서버 API, 보안 헤더, 기본 문장 대체, 엔노이아 모의 서버 연동, 한도, 출력 검사.

실행:  python tests/smoke_test.py     (프로젝트 루트에서, data/noke24.sqlite 필요)
외부 네트워크를 쓰지 않습니다. (엔노이아는 로컬 모의 서버로 대체)
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

FAILS = []


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {info}" if info and not cond else ""))
    if not cond:
        FAILS.append(name)


# ---------------------------------------------------------------- 모의 엔노이아 서버
MODE = {"shape": "choices", "calls": 0, "status": 200, "text": None, "auth": []}


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("content-length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        MODE["calls"] += 1
        MODE["auth"].append((self.headers.get("apiKey"), self.headers.get("project"), self.path, body.get("multiAgentId")))
        if MODE["status"] != 200:
            self.send_response(MODE["status"]); self.end_headers(); self.wfile.write(b"{}"); return
        prompt = body["messages"][0]["content"][0]["text"]
        txt = MODE["text"] or (
            "수원시 팔달구의 도매 및 소매업 사업장으로, 최근 석 달 동안 국민연금 신규취득이 6명 확인되었습니다. "
            "세 달 모두 신규취득이 있어 신호가 상 등급입니다. 참고용 신호이며 채용 계획을 뜻하지 않으니 공식 채널에서 확인해 주세요."
            if "TASK=EXPLAIN" in prompt else
            "안녕하세요. 수원시에서 물류 분야 일자리를 찾는 구직자입니다. 공개 자료를 보고 문의드립니다. 혹시 지원 가능한 직무가 있는지 안내해 주시면 감사하겠습니다.")
        shape = MODE["shape"]
        if shape == "choices":
            out = {"choices": [{"message": {"role": "assistant", "content": txt}}]}
        elif shape == "messages":
            out = {"messages": [{"role": "user", "content": [{"type": "text", "text": "x"}]},
                                {"role": "assistant", "content": [{"type": "text", "text": txt}]}]}
        elif shape == "sse":
            data = "".join(f"data: {json.dumps({'text': t}, ensure_ascii=False)}\n\n" for t in [txt[:20], txt[20:]]) + "data: [DONE]\n\n"
            self.send_response(200); self.send_header("content-type", "text/event-stream"); self.end_headers()
            self.wfile.write(data.encode("utf-8")); return
        else:
            out = {"answer": txt}
        b = json.dumps(out, ensure_ascii=False).encode("utf-8")
        self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(b)


srv = HTTPServer(("127.0.0.1", 0), Mock)
threading.Thread(target=srv.serve_forever, daemon=True).start()
MOCK_URL = f"http://127.0.0.1:{srv.server_address[1]}"

# ---------------------------------------------------------------- 1) AI 끔(키 없음) 상태
os.environ.pop("ENNOIA_API_KEY", None)
os.environ.pop("ENNOIA_PROJECT", None)
os.environ.pop("ENNOIA_AGENT_ID", None)
os.environ["CONTACT_EMAIL"] = "contact@example.com"
os.environ["AI_PER_IP_10MIN"] = "4"
os.environ["AI_DAILY_CAP"] = "6"

from fastapi.testclient import TestClient  # noqa: E402

from app import main, textgen  # noqa: E402
from app.ennoia import EnnoiaClient, _extract_text  # noqa: E402

c = TestClient(main.app)

r = c.get("/healthz")
check("healthz", r.status_code == 200 and r.json() == {"ok": True})
r = c.get("/")
check("index 200 html", r.status_code == 200 and "노크24" in r.text)
for h in ("content-security-policy", "x-content-type-options", "x-frame-options", "referrer-policy"):
    check(f"header {h}", h in r.headers)
check("static app.js", c.get("/static/app.js").status_code == 200)
check("docs disabled", c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404)

m = c.get("/api/meta").json()
check("meta fields", all(k in m for k in ("base_month", "months", "source", "grade_hit", "window_months", "contact_email", "ai_enabled")))
check("meta ai_enabled False without key", m["ai_enabled"] is False)
check("meta contact", m["contact_email"] == "contact@example.com")
check("api no-store", c.get("/api/meta").headers.get("cache-control") == "no-store")

regs = c.get("/api/regions").json()
check("regions nonempty", len(regs) > 0 and regs[0]["items"][0]["id"] >= 1)
rid = regs[0]["items"][0]["id"]
inds = c.get(f"/api/industries?region_id={rid}").json()
check("industries", len(inds) > 0 and all({"code", "label", "n"} <= set(i) for i in inds))

s = c.get(f"/api/search?region_id={rid}&limit=5").json()
check("search total/items", s["total"] >= len(s["items"]) > 0)
scores = [i["grade"] for i in s["items"]]
check("search sorted by score (grades non-increasing)", scores == sorted(scores, key={"상": 0, "중": 1, "하": 2}.get))
s2 = c.get(f"/api/search?region_id={rid}&grade=상&no_post=true&limit=50").json()
check("filter grade+no_post", all(i["grade"] == "상" and i["post"] == "none" for i in s2["items"]))
s3 = c.get(f"/api/search?region_id={rid}&ind2={inds[0]['code']}&limit=50").json()
check("filter ind2", s3["total"] == inds[0]["n"])
p1 = c.get(f"/api/search?region_id={rid}&limit=3&offset=0").json()["items"]
p2 = c.get(f"/api/search?region_id={rid}&limit=3&offset=3").json()["items"]
check("paging distinct", not ({i["id"] for i in p1} & {i["id"] for i in p2}))
check("search validation", c.get("/api/search").status_code == 422 and c.get(f"/api/search?region_id={rid}&limit=999").status_code == 422)
check("sql-injection-ish param safe", c.get(f"/api/search?region_id={rid}&ind2=%27%3BDROP").status_code in (200, 422))

bid = s["items"][0]["id"]
d = c.get(f"/api/biz/{bid}").json()
check("detail fields", all(k in d for k in ("series", "series_months", "top_pct", "size_band", "post_detail", "window_months")))
check("series aligns months", len(d["series"]) == len(d["series_months"]))
check("detail 404", c.get("/api/biz/999999999").status_code == 404)

# 모든 상세에서 사업장명이 '사람 이름 같은 형태'가 아닌지(가명·가림 정책 표본 점검)
import re  # noqa: E402
bad = [i["name"] for i in s["items"] if re.fullmatch(r"[가-힣]{3}", i["name"] or "")]
check("no 3-hangul person-like names in sample", not bad, str(bad[:3]))

e = c.post(f"/api/biz/{bid}/explain").json()
check("explain template", e["source"] == "template" and "참고" in e["text"] and "뜻하지 않" in e["text"])
dr = c.post(f"/api/biz/{bid}/draft", json={"job": "물류", "intro": "신입입니다"}).json()
check("draft template", dr["source"] == "template" and "물류" in dr["text"] and "신입입니다" in dr["text"])
check("draft validation (too long)", c.post(f"/api/biz/{bid}/draft", json={"job": "가" * 61, "intro": ""}).status_code == 422)
check("draft empty ok", c.post(f"/api/biz/{bid}/draft", json={}).status_code == 200)

# ---------------------------------------------------------------- 2) 엔노이아 연동(모의)
main.ennoia = EnnoiaClient.__new__(EnnoiaClient)
main.ennoia.key, main.ennoia.project, main.ennoia.agent = "KEY-SECRET-123", "PROJ", "AGENT"
main.ennoia.version, main.ennoia.base, main.ennoia.timeout, main.ennoia.mode = "1", MOCK_URL, 5.0, "auto"
check("ennoia enabled", main.ennoia.enabled)

for shape in ("choices", "messages", "answer", "sse"):
    MODE.update(shape=shape, calls=0)
    main._cache.clear()
    main.ai_limiter.hits.clear(); main._daily.update(day="", n=0)
    e = c.post(f"/api/biz/{bid}/explain").json()
    check(f"ai explain parse [{shape}]", e["source"] == "ai" and "신호" in e["text"], str(e)[:100])
check("request headers/path", MODE["auth"][-1] == ("KEY-SECRET-123", "PROJ", "/api/multi-agents/chat/AGENT/1/completions/dispatch", "AGENT"))

# 캐시: 같은 사업장 설명은 AI 재호출 안 함
MODE.update(shape="choices", calls=0)
main._cache.clear(); main.ai_limiter.hits.clear(); main._daily.update(day="", n=0)
c.post(f"/api/biz/{bid}/explain"); e2 = c.post(f"/api/biz/{bid}/explain").json()
check("explain cached", MODE["calls"] == 1 and e2.get("cached") is True)

# 단정 표현 → 기본 문장으로 대체
MODE.update(text="이 사업장은 곧 채용합니다. 반드시 지원하세요. 신호가 매우 높습니다. 지금 바로 연락해 보세요.", calls=0)
main._cache.clear(); main.ai_limiter.hits.clear(); main._daily.update(day="", n=0)
e = c.post(f"/api/biz/{bid}/explain").json()
check("banned phrase -> template", e["source"] == "template" and "곧 채용합니다" not in e["text"])
# URL/전화 → 기본 문장
MODE.update(text="안녕하세요. 문의드립니다. 자세한 사항은 http://example.com 또는 010-1234-5678 로 연락 주세요. 감사합니다.")
dr = c.post(f"/api/biz/{bid}/draft", json={"job": "사무", "intro": ""}).json()
check("contact in output -> template", dr["source"] == "template")
MODE.update(text=None)

# 장애(500) → 기본 문장
MODE.update(status=500)
main._cache.clear(); main.ai_limiter.hits.clear(); main._daily.update(day="", n=0)
e = c.post(f"/api/biz/{bid}/explain").json()
check("ai 500 -> template", e["source"] == "template")
MODE.update(status=200)

# IP당 한도(4회) → limited
main._cache.clear(); main.ai_limiter.hits.clear(); main._daily.update(day="", n=0)
srcs = [c.post(f"/api/biz/{bid}/draft", json={"job": "사무", "intro": ""}).json()["source"] for _ in range(6)]
check("per-ip limit", srcs[:4] == ["ai"] * 4 and srcs[4:] == ["limited"] * 2, str(srcs))
# 전체 일일 한도(6회)
main.ai_limiter.hits.clear(); main._daily.update(day=main._daily["day"], n=5)
srcs = [c.post(f"/api/biz/{bid}/draft", json={"job": "사무", "intro": ""}).json()["source"] for _ in range(2)]
check("daily cap", srcs == ["ai", "limited"], str(srcs))

# 키가 응답/오류 어디에도 새지 않는지
blob = json.dumps([c.get("/api/meta").json(), c.post(f"/api/biz/{bid}/explain").json()], ensure_ascii=False)
check("key not leaked", "KEY-SECRET-123" not in blob)

# ---------------------------------------------------------------- 3) 단위: 추출기·출력 검사
check("extract choices", _extract_text({"choices": [{"message": {"content": "안녕"}}]}) == "안녕")
check("extract nested content list", _extract_text({"output": {"content": [{"type": "text", "text": "가나다"}]}}) == "가나다")
ok = "이 수치는 참고용 신호이며 채용 확정이 아닙니다. 공식 채널에서 직접 확인해 주세요. 충분히 긴 문장입니다."
check("negated '채용 확정이 아닙니다' allowed", textgen.clean_output(ok) is not None)
check("assertive '채용 확정' blocked", textgen.clean_output("이 사업장은 채용 확정 상태이며 지원하면 됩니다. 충분히 긴 문장입니다 정말로.") is None)
check("too short rejected", textgen.clean_output("짧음") is None)

print()
print("실패 없음" if not FAILS else f"실패 {len(FAILS)}건: {FAILS}")
sys.exit(1 if FAILS else 0)
