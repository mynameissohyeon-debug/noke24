# -*- coding: utf-8 -*-
"""노크24 웹 서버 (FastAPI).

- 로그인 없음. 개인정보 수집 없음.
- 엔노이아 키는 서버 환경변수로만 사용하며 화면·응답·로그로 내보내지 않는다.
- AI 호출 실패·한도 초과 시 기본 문장(템플릿)으로 대체하고, 화면에 출처(AI/기본 문장)를 표시한다.
"""

# ============================================================================
# 파일  app/main.py — 웹 서버 본체 (FastAPI)
# 역할  화면 파일 제공 + 데이터 조회 API(/api/…) + AI 설명·지원 문구 API. DB 는 읽기 전용(mode=ro)으로만 연다. 로그인·개인정보 저장 없음.
#
# 구역  (Ctrl+F 로 "§번호" 를 검색)
#   §1  설정·로그·DB 경로
#   §2  DB 연결·메타 정보
#   §3  보안 헤더
#   §4  요청 제한·캐시
#   §5  DB 행 → 화면용 데이터
#   §6  조회 API
#   §7  AI 설명·지원 문구 API
#   §8  화면 파일 제공
#
# 자주 고치는 곳
#   · AI 호출 한도(IP당 10분, 하루 전체) → 코드가 아니라 Render 환경변수 AI_PER_IP_10MIN / AI_DAILY_CAP (아래 ※ 참고)
#   · 한 번에 가져오는 사업장 수·건너뛰기 상한 → api_search 의 Query(le=50 / le=2000). app.js CONFIG.PAGE_SIZE 는 이 한도 이하여야 함
#   · 지원 문구 입력 길이 → DraftIn 의 max_length (index.html 의 maxlength 와 같게)
#   · 화면에 새 값 추가 → brief()/detail() 에 키 추가 → app.js 에서 읽기
#   · 보안 헤더 → security_headers()   /   설명 결과 캐시 크기 → cache_put 의 3000
#   ※ AI_DAILY_CAP: 코드 기본값 1500 / .env.example 1500 / render.yaml 100 으로 서로 다름. 실제 적용값은 Render 화면의 환경변수.
#
# 함께 봐야 하는 곳
#   · app/static/app.js — brief/detail/get_meta 가 주는 키 이름을 그대로 읽음 (이름을 바꾸면 app.js 도 수정)
#   · app/textgen.py(설명·문구 만들기), app/ennoia.py(AI 호출)
#   · tools/build_data.py — 이 서버가 읽는 SQLite 표(biz, region, industry, meta, eis)의 원본. 열을 바꾸면 BIZ_SQL·brief·detail 도 확인
#
# 주의  이 머리말과 구역 표시는 주석입니다. 지워도 동작은 같지만, 고친 뒤에는 목록과 맞는지 확인하세요.
# 확인  python tests/smoke_test.py   (프로젝트 루트에서, data/noke24.sqlite 필요)
# ============================================================================
import gzip
import json
import logging
import os
import shutil
import sqlite3
import tempfile
import threading
import time
from collections import OrderedDict, deque
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import textgen
from .ennoia import EnnoiaClient, EnnoiaError

# ============================================================================
# §1  설정·로그·DB 경로 — 환경변수(DB_PATH, CONTACT_EMAIL, AI_PER_IP_10MIN, AI_DAILY_CAP), 압축 DB(.gz) 자동 풀기
# ============================================================================
log = logging.getLogger("noke24")
# Render 로그에서 AI 호출 소요시간이 보이도록 INFO 이상을 표준 출력으로 내보냄(프롬프트·접속자 정보는 기록하지 않음)
if not log.handlers:
    _lh = logging.StreamHandler()
    _lh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(_lh)
log.setLevel(logging.INFO)
log.propagate = False
BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
DB_PATH = os.environ.get("DB_PATH", str(BASE_DIR / "data" / "noke24.sqlite"))


def _resolve_db(path):
    """`<path>.gz` 압축본이 있으면 임시 폴더에 풀어 그 파일을 사용(깃허브 업로드 한도·저장소 용량 때문에 압축본으로 보관). 없으면 path 그대로."""
    gz = path + ".gz"
    if not os.path.exists(gz):
        return path
    try:
        st = os.stat(gz)
        out = os.path.join(tempfile.gettempdir(), f"noke24-{int(st.st_mtime)}-{st.st_size}.sqlite")
        if not os.path.exists(out):
            part = f"{out}.{os.getpid()}.part"
            with gzip.open(gz, "rb") as src, open(part, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            os.replace(part, out)
        return out
    except Exception:
        log.exception("압축된 데이터 파일을 읽지 못했습니다")
        return path


DB_FILE = _resolve_db(DB_PATH)
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "").strip()
AI_PER_IP = int(os.environ.get("AI_PER_IP_10MIN", "12"))      # IP당 10분 AI 생성 횟수
AI_DAILY_CAP = int(os.environ.get("AI_DAILY_CAP", "1500"))    # 서버 전체 하루 AI 생성 횟수(토큰 보호)

app = FastAPI(title="노크24", docs_url=None, redoc_url=None, openapi_url=None)
ennoia = EnnoiaClient()

# ============================================================================
# §2  DB 연결·메타 정보 — db(): 읽기 전용 연결, get_meta(): 기준월·검증 수치·공고 출처(60초 보관)
# ============================================================================
_local = threading.local()


def db():
    con = getattr(_local, "con", None)
    if con is None:
        if not os.path.exists(DB_FILE):
            raise HTTPException(503, "데이터 파일이 아직 준비되지 않았습니다.")
        con = sqlite3.connect(f"file:{DB_FILE}?mode=ro", uri=True, check_same_thread=False)
        con.row_factory = sqlite3.Row
        _local.con = con
    return con


_meta_cache = {"t": 0, "v": None}


def get_meta():
    if _meta_cache["v"] is not None and time.time() - _meta_cache["t"] < 60:
        return _meta_cache["v"]
    rows = db().execute("SELECT key, value FROM meta").fetchall()
    m = {r["key"]: r["value"] for r in rows}
    out = {
        "base_month": m.get("base_month", ""),
        "months": json.loads(m.get("months", "[]")),
        "source": m.get("source", "real"),
        "mask_names": m.get("mask_names", "1") == "1",
        "name_mode": m.get("name_mode", "mask" if m.get("mask_names", "1") == "1" else "real"),
        "grade_hit": json.loads(m.get("grade_hit", "null")),
        "zero_hit": json.loads(m.get("zero_hit", "null")),     # 신규취득 0·상실 있음 유형의 등급별 과거 검증(없을 수 있음)
        "window_months": int(m.get("window_months", "3")),
        "model": m.get("model", ""),
        "post_source": m.get("post_source", "mock"),          # 'work24' = 고용24 채용정보(OpenAPI) 수집본, 'mock' = 합성 모의 공고(명세 연번 6)
        "post_asof": m.get("post_asof", ""),
    }
    _meta_cache.update(t=time.time(), v=out)
    return out


# ============================================================================
# §3  보안 헤더 — CSP 등. 외부 주소(글꼴·CDN) 허용은 권장하지 않음
# ============================================================================
@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    elif request.url.path.startswith("/static/"):
        # 화면 파일은 매번 갱신 여부를 확인(바뀌지 않았으면 304로 가볍게 응답) → 배포 직후 옛 파일이 남지 않음
        resp.headers["Cache-Control"] = "no-cache"
    return resp


# ============================================================================
# §4  요청 제한·캐시 — IP당 AI 호출 제한(Limiter), 하루 상한(daily_ok), 설명 결과 캐시(최대 3000건)
# ============================================================================
class Limiter:
    def __init__(self, n, window):
        self.n, self.window, self.hits, self.lock = n, window, {}, threading.Lock()

    def allow(self, key):
        now = time.time()
        with self.lock:
            q = self.hits.setdefault(key, deque())
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.n:
                return False
            q.append(now)
            if len(self.hits) > 5000:
                self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] <= self.window}
            return True


ai_limiter = Limiter(AI_PER_IP, 600)
_daily = {"day": "", "n": 0}
_daily_lock = threading.Lock()
_cache = OrderedDict()
_cache_lock = threading.Lock()


def client_ip(request: Request):
    xff = request.headers.get("x-forwarded-for", "")
    return (xff.split(",")[0].strip() if xff else (request.client.host if request.client else "?")) or "?"


def daily_ok():
    day = time.strftime("%Y-%m-%d")
    with _daily_lock:
        if _daily["day"] != day:
            _daily.update(day=day, n=0)
        if _daily["n"] >= AI_DAILY_CAP:
            return False
        _daily["n"] += 1
        return True


def cache_get(k):
    with _cache_lock:
        v = _cache.get(k)
        if v is not None:
            _cache.move_to_end(k)
        return v


def cache_put(k, v):
    with _cache_lock:
        _cache[k] = v
        while len(_cache) > 3000:
            _cache.popitem(last=False)


# ============================================================================
# §5  DB 행 → 화면용 데이터 — brief(): 목록 카드, detail(): 상세. 화면에 새 값을 주려면 여기에 키를 추가하고 app.js 에서 사용
# ============================================================================
def brief(r):
    return {
        "id": r["id"], "name": r["name"], "region": r["region"], "dong": r["dong"],
        "ind_label": r["ind_label"], "ind_name": r["ind_name"], "grade": r["grade"],
        "cnt": r["cnt"], "new3": r["new3"], "persist3": r["persist3"], "lost3": r["lost3"], "post": r["post_state"],
    }


BIZ_SQL = """SELECT b.*, r.sido || ' ' || r.name AS region, COALESCE(i.label, b.ind2) AS ind_label
             FROM biz b JOIN region r ON r.id=b.region_id LEFT JOIN industry i ON i.code=b.ind2 """


def detail(r):
    meta = get_meta()
    months = meta["months"]
    series = [int(x) for x in (r["series"] or "").split(",") if x != ""]
    d = brief(r)
    d.update({
        "top_pct": r["top_pct"], "size_band": r["size_band"], "net3": r["net3"],
        "series": series, "series_months": months[-len(series):] if series else [],
        "base_month": meta["base_month"], "window_months": meta["window_months"],
    })
    item = None
    if r["post_state"] == "has" and r["post_json"]:
        try:
            item = json.loads(r["post_json"])
        except ValueError:
            item = None
    d["post_detail"] = {"state": r["post_state"], "synthetic": meta["post_source"] != "work24", "asof": meta["post_asof"], "item": item}
    return d


def get_biz(bid):
    row = db().execute(BIZ_SQL + "WHERE b.id=?", (bid,)).fetchone()
    if not row:
        raise HTTPException(404, "사업장을 찾을 수 없습니다.")
    return row


# ============================================================================
# §6  조회 API — /healthz, /api/meta, /api/regions, /api/industries, /api/search, /api/biz/{id}
# ============================================================================
@app.api_route("/healthz", methods=["GET", "HEAD"])
def healthz():
    return {"ok": True}


@app.get("/api/meta")
def api_meta():
    m = get_meta()
    return {**m, "contact_email": CONTACT_EMAIL, "ai_enabled": ennoia.enabled}


@app.get("/api/regions")
def api_regions():
    rows = db().execute("SELECT id, sido, name, n FROM region ORDER BY sido, name").fetchall()
    out, cur = [], None
    for r in rows:
        if cur is None or cur["sido"] != r["sido"]:
            cur = {"sido": r["sido"], "items": []}
            out.append(cur)
        cur["items"].append({"id": r["id"], "name": r["name"], "n": r["n"]})
    return out


@app.get("/api/industries")
def api_industries(region_id: int = Query(0, ge=0)):
    if region_id:
        rows = db().execute(
            "SELECT b.ind2 AS code, COALESCE(i.label, b.ind2) AS label, COUNT(*) AS n FROM biz b "
            "LEFT JOIN industry i ON i.code=b.ind2 WHERE b.region_id=? GROUP BY b.ind2 ORDER BY n DESC", (region_id,)).fetchall()
    else:
        rows = db().execute(
            "SELECT b.ind2 AS code, COALESCE(i.label, b.ind2) AS label, COUNT(*) AS n FROM biz b "
            "LEFT JOIN industry i ON i.code=b.ind2 GROUP BY b.ind2 ORDER BY n DESC").fetchall()
    return [{"code": r["code"], "label": r["label"], "n": r["n"]} for r in rows]


@app.get("/api/search")
def api_search(region_id: int = Query(..., ge=1), ind2: str = Query("", max_length=4),
               grade: str = Query("", max_length=1), no_post: bool = False,
               limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0, le=2000)):
    where, args = ["b.region_id=?"], [region_id]
    if ind2:
        where.append("b.ind2=?"); args.append(ind2)
    if grade in ("상", "중", "하"):
        where.append("b.grade=?"); args.append(grade)
    if no_post:
        where.append("b.post_state='none'")
    w = " WHERE " + " AND ".join(where)
    total = db().execute("SELECT COUNT(*) FROM biz b" + w, args).fetchone()[0]
    rows = db().execute(BIZ_SQL + w + " ORDER BY b.score DESC LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
    return {"total": total, "items": [brief(r) for r in rows]}


@app.get("/api/biz/{bid}")
def api_biz(bid: int):
    return detail(get_biz(bid))


# ============================================================================
# §7  AI 설명·지원 문구 API — 한도 확인 → 엔노이아 호출 → 출력 검사 → 실패 시 기본 문장 (POST /api/biz/{id}/explain, /draft)
# ============================================================================
def _generate(kind, key, prompt, fallback, request):
    """AI 생성 → 검사 → 실패 시 기본 문장. (text, source) 반환"""
    if not ennoia.enabled:
        return fallback, "template"
    if not ai_limiter.allow(client_ip(request)):
        log.info("ai %s limited: ip", kind)
        return fallback, "limited"
    if not daily_ok():
        log.info("ai %s limited: daily cap %s", kind, AI_DAILY_CAP)
        return fallback, "limited"
    t0 = time.perf_counter()
    try:
        raw = ennoia.complete(prompt)
    except EnnoiaError as e:
        log.warning("ai %s failed: %s (%.1fs)", kind, e, time.perf_counter() - t0)
        return fallback, "template"
    dt = time.perf_counter() - t0
    txt = textgen.clean_output(raw)
    if txt is None:
        log.warning("ai %s output rejected by guard (%.1fs)", kind, dt)
        return fallback, "template"
    log.info("ai %s ok %.1fs chars=%d", kind, dt, len(txt))
    return txt, "ai"


@app.post("/api/biz/{bid}/explain")
def api_explain(bid: int, request: Request):
    row = get_biz(bid)
    ck = f"x:{bid}:{get_meta()['base_month']}"
    hit = cache_get(ck)
    if hit:
        return {**hit, "cached": True}
    d = detail(row)
    facts = textgen.build_facts(d, get_meta())
    text, src = _generate("explain", ck, textgen.prompt_explain(facts), textgen.template_explain(facts), request)
    out = {"text": text, "source": src, "cached": False}
    if src == "ai":          # AI 결과만 캐시(한도·장애 때의 기본 문장은 캐시하지 않음)
        cache_put(ck, {"text": text, "source": src})
    return out


class DraftIn(BaseModel):
    job: str = Field("", max_length=60)
    intro: str = Field("", max_length=200)
    career: str = Field("", max_length=4)       # 경력구분(합성 구직자 프로필): 신입 / 경력 / 미선택
    want_ind: str = Field("", max_length=30)    # 희망업종(검색에서 고른 업종명)


@app.post("/api/biz/{bid}/draft")
def api_draft(bid: int, body: DraftIn, request: Request):
    row = get_biz(bid)
    d = detail(row)
    facts = textgen.build_facts(d, get_meta())
    job, intro = body.job.strip(), body.intro.strip()
    career = body.career.strip() if body.career.strip() in ("신입", "경력") else ""
    want_ind = " ".join(body.want_ind.split())
    text, src = _generate("draft", f"d:{bid}", textgen.prompt_draft(facts, job, intro, career, want_ind),
                          textgen.template_draft(facts, job, intro, career, want_ind), request)
    return {"text": text, "source": src}


# ============================================================================
# §8  화면 파일 제공 — / 는 index.html, /static/ 은 style.css·app.js·글꼴
# ============================================================================
@app.api_route("/", methods=["GET", "HEAD"])
def index():
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
