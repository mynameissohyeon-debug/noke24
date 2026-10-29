#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NPS 오픈API V2 정합성 점검  (1차 데이터 활용 명세 연번 2: 국민연금 가입 사업장 내역 오픈API V2)

목적
  월별 CSV(연번 1)의 신규취득·상실 수치가 오픈API V2 '기간별 현황'과 일치하는지 표본으로 대조하고,
  일치율만 data/nps_api_check.json 에 기록한다. (검증 결과표·발표자료용)

주의 (활용가이드 v2.0)
  - '오픈API로 제공되는 데이터는 통계자료로 활용할 수 없음' → API 값은 서비스 화면·점수에 쓰지 않고 대조에만 쓴다.
  - 3인 이상 법인사업장만 조회됨 / 제공시점 기준 최근 1년치만 제공 / 초당 30건, 기능별 일 10,000건.
  - 인증키는 환경변수 NPS_API_KEY 로만 읽는다. 화면·로그·결과 파일에 출력하지 않는다.

사용
  (Windows PowerShell)  $env:NPS_API_KEY="발급받은 키"
  (Mac/Linux)           export NPS_API_KEY="발급받은 키"
  python tools/verify_nps_api.py --probe 3월.csv 4월.csv ... 8월.csv      # 응답 구조만 확인(사업장명은 가림)
  python tools/verify_nps_api.py --n 200 3월.csv 4월.csv ... 8월.csv      # 표본 200개 대조
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_data as bd  # noqa: E402  (월별 CSV 로더 재사용)

DEFAULT_BASE = "https://apis.data.go.kr/B552015/NpsBplcInfoInqireServiceV2"
OP_BASS = "getBassInfoSearchV2"
OP_PD = ("getPdAcctoSttusInfoSearchV2", "getPdAcctoSttuInfoSearchV2")   # 활용가이드 표기가 둘로 나뉘어 있어 순서대로 시도


class ApiError(Exception):
    pass


class Api:
    def __init__(self, key, base=None, pause=0.05, timeout=20):
        if not key:
            raise SystemExit("[오류] 환경변수 NPS_API_KEY 가 없습니다. (키는 채팅·코드에 적지 말고 환경변수로만 지정)")
        self.key = urllib.parse.unquote(key) if "%" in key else key     # Encoding 키를 넣어도 동작
        self.base = (base or os.environ.get("NPS_API_BASE") or DEFAULT_BASE).rstrip("/")
        self.pause, self.timeout, self.calls = pause, timeout, 0

    def call(self, op, params):
        q = {k: v for k, v in params.items() if v not in (None, "")}
        q["serviceKey"], q["dataType"] = self.key, "json"
        url = f"{self.base}/{op}?" + urllib.parse.urlencode(q)
        time.sleep(self.pause)
        self.calls += 1
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "noke24-verify"}), timeout=self.timeout) as r:
                raw = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:                 # 주소(키 포함)는 메시지에 넣지 않는다
            raise ApiError(f"HTTP {e.code}")
        except Exception as e:
            raise ApiError(f"접속 실패: {type(e).__name__}")
        try:
            j = json.loads(raw)
            resp = j["response"]
        except Exception:
            raise ApiError("JSON이 아닌 응답: " + raw[:80].replace(self.key, "***"))
        hdr = resp.get("header", {})
        if str(hdr.get("resultCode", "")) not in ("00", "0"):
            raise ApiError(f"결과코드 {hdr.get('resultCode')} {hdr.get('resultMsg', '')}")
        return resp.get("body", {}) or {}

    @staticmethod
    def items(body):
        it = body.get("items")
        if isinstance(it, dict):
            it = it.get("item", [])
        if isinstance(it, dict):
            return [it]
        return it if isinstance(it, list) else []

    def bass(self, name, brn6, sido, sgg):
        out, page = [], 1
        while page <= 5:
            b = self.call(OP_BASS, {"wkplNm": name, "bzowrRgstNo": brn6, "ldongAddrMgplDgCd": sido,
                                    "ldongAddrMgplSgguCd": sgg, "pageNo": page, "numOfRows": 100})
            rows = self.items(b)
            out += rows
            try:
                total = int(b.get("totalCount", len(out)))
            except (TypeError, ValueError):
                total = len(out)
            if len(out) >= total or not rows:
                break
            page += 1
        return out

    def period(self, seq, ym):
        last = None
        for op in OP_PD:
            try:
                return self.items(self.call(op, {"seq": seq, "dataCrtYm": ym, "pageNo": 1, "numOfRows": 10}))
            except ApiError as e:
                last = e
                if "HTTP 404" not in str(e) and "결과코드" not in str(e):
                    raise
        raise last


# ---------------------------------------------------------------- 표본
def digits(s):
    return "".join(ch for ch in str(s) if ch.isdigit())


def candidates(b):
    """기준월 표에서 API로 조회 가능성이 높은 사업장(3인 이상 법인, 탈퇴 아님, 사업자번호 6자리 이상, 동일 키 1건뿐)"""
    m = (b["cnt"] >= 3) & (b["name"].astype(str).str.len() > 0)
    if "type" in b.columns:
        m &= b["type"].astype(str).str.strip().str[:1].eq("1")
    if "quit" in b.columns:
        m &= b["quit"].isna() | b["quit"].astype(str).str.strip().eq("")
    c = b[m].copy()
    c["brn6"] = c["brn"].map(digits).str[:6] if "brn" in c.columns else ""
    c = c[c["brn6"].str.len() == 6]
    grp = c.groupby(["name", "brn6", "sido", "sgg"])["cnt"].transform("size")
    return c[grp == 1]


def pick(cand, dfs, months, n, seed):
    rng = np.random.default_rng(seed)
    pool = cand.sample(min(len(cand), max(n * 6, 50)), random_state=int(rng.integers(0, 2**31 - 1)))

    def act(key):
        return sum(int(d.loc[key, "new"]) + int(d.loc[key, "lost"]) for ym, d in dfs.items() if key in d.index)

    pool = pool.assign(_act=[act(k) for k in pool.index])
    hi, lo = pool[pool["_act"] > 0], pool[pool["_act"] == 0]
    h = min(len(hi), (n + 1) // 2)
    sel = pd.concat([hi.head(h), lo.head(n - h)])
    if len(sel) < n:                                           # 한쪽이 모자라면 나머지로 채움
        sel = pd.concat([sel, pool.drop(sel.index).head(n - len(sel))])
    return sel.head(n)


def mask(o):
    """probe 출력용: 이름·주소·사업자번호는 가림"""
    if isinstance(o, dict):
        return {k: ("***" if k in ("wkplNm", "wkplRoadNmDtlAddr", "bzowrRgstNo") else mask(v)) for k, v in o.items()}
    if isinstance(o, list):
        return [mask(x) for x in o[:3]]
    return o


# ---------------------------------------------------------------- 실행
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--n", type=int, default=200, help="표본 사업장 수")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--probe", action="store_true", help="응답 구조만 확인하고 끝냄")
    ap.add_argument("--out", default=os.path.join("data", "nps_api_check.json"))
    ap.add_argument("--base", default=None)
    a = ap.parse_args(argv)

    api = Api(os.environ.get("NPS_API_KEY", ""), base=a.base)
    loaded = sorted((bd.load_month(f) for f in a.files), key=lambda t: t[0])
    months = [t[0] for t in loaded]
    dfs = {t[0]: t[1] for t in loaded}
    base = months[-1]
    print(f"[월] {', '.join(months)}  (기준월 {base})")
    cand = candidates(dfs[base])
    print(f"[후보] 3인 이상 법인·동일 키 1건: {len(cand):,}개")
    if not len(cand):
        raise SystemExit("[오류] 후보 사업장이 없습니다. 파일/컬럼(사업자등록번호·형태구분코드)을 확인하세요.")

    if a.probe:
        row = cand.sample(1, random_state=a.seed).iloc[0]
        print("--- 사업장 정보조회(getBassInfoSearchV2) 응답 구조 (이름·주소·번호는 *** 로 가림) ---")
        rows = api.bass(row["name"], row["brn6"], row["sido"], row["sgg"])
        print(json.dumps(mask(rows), ensure_ascii=False, indent=1)[:1800])
        print(f"조회 건수: {len(rows)}  (월별로 여러 줄이 나오는 것이 정상)")
        for it in rows[:2]:
            ym, seq = str(it.get("dataCrtYm", "")), it.get("seq")
            print(f"--- 기간별 현황 {ym} 응답 ---")
            print(json.dumps(mask(api.period(seq, ym)), ensure_ascii=False, indent=1)[:600])
        print(f"(호출 {api.calls}회) 위 출력은 사업장명이 가려져 있어 그대로 붙여 넣어도 됩니다.")
        return None

    sample = pick(cand, dfs, months, a.n, a.seed)
    st = {"sample": int(len(sample)), "matched": 0, "ambiguous": 0, "unmatched": 0, "errors": 0,
          "pairs": 0, "both_zero_pairs": 0, "new_agree": 0, "lost_agree": 0, "both_agree": 0,
          "nonzero_pairs": 0, "nonzero_both_agree": 0, "new_within1": 0, "lost_within1": 0}
    first_err = None
    for i, (key, row) in enumerate(sample.iterrows(), 1):
        try:
            items = [x for x in api.bass(row["name"], row["brn6"], row["sido"], row["sgg"])
                     if str(x.get("wkplNm", "")).strip() == str(row["name"]).strip()
                     and str(x.get("bzowrRgstNo", ""))[:6] == row["brn6"]
                     and str(x.get("ldongAddrMgplSgguCd", row["sgg"])) == str(row["sgg"])]
            by = {}
            for x in items:
                by.setdefault(str(x.get("dataCrtYm", "")), []).append(x)
            if not by:
                st["unmatched"] += 1
                continue
            if any(len(v) > 1 for v in by.values()):          # 같은 이름·번호·지역에 사업장이 둘 이상 → 동일성 불확실, 제외
                st["ambiguous"] += 1
                continue
            st["matched"] += 1
            for ym in months:
                if ym not in by or key not in dfs[ym].index:
                    continue
                res = api.period(by[ym][0].get("seq"), ym)
                if not res:
                    continue
                an, al = int(float(res[0].get("nwAcqzrCnt", 0) or 0)), int(float(res[0].get("lssJnngpCnt", 0) or 0))
                fn, fl = int(dfs[ym].loc[key, "new"]), int(dfs[ym].loc[key, "lost"])
                st["pairs"] += 1
                ok_n, ok_l = fn == an, fl == al
                st["new_agree"] += ok_n
                st["lost_agree"] += ok_l
                st["both_agree"] += ok_n and ok_l
                st["new_within1"] += abs(fn - an) <= 1
                st["lost_within1"] += abs(fl - al) <= 1
                if fn == 0 and fl == 0 and an == 0 and al == 0:
                    st["both_zero_pairs"] += 1
                else:
                    st["nonzero_pairs"] += 1
                    st["nonzero_both_agree"] += ok_n and ok_l
        except ApiError as e:
            st["errors"] += 1
            first_err = first_err or str(e)
            if st["errors"] >= 5 and st["matched"] == 0:
                raise SystemExit(f"[중단] 오류가 반복됩니다: {first_err}")
        if i % 20 == 0:
            print(f"  … {i}/{len(sample)} 처리 (호출 {api.calls}회)")

    def rate(x, y):
        return round(x / y, 4) if y else None

    out = {
        "checked_at": dt.datetime.now().isoformat(timespec="seconds"), "api": "NpsBplcInfoInqireServiceV2",
        "months": months, **st,
        "new_agree_rate": rate(st["new_agree"], st["pairs"]), "lost_agree_rate": rate(st["lost_agree"], st["pairs"]),
        "both_agree_rate": rate(st["both_agree"], st["pairs"]),
        "nonzero_both_agree_rate": rate(st["nonzero_both_agree"], st["nonzero_pairs"]),
        "note": "표본(3인 이상 법인) 대조 결과이며 API 값은 화면·점수에 사용하지 않음(통계자료 활용 불가 조건). 사업장명·번호는 저장하지 않음.",
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("\n[결과] 표본 {sample} → 매칭 {matched} / 동일성 불확실 {ambiguous} / 미조회 {unmatched} / 오류 {errors}".format(**st))
    print(f"[대조] 사업장×월 {st['pairs']}건: 신규취득 일치 {out['new_agree_rate']}, 상실 일치 {out['lost_agree_rate']}, 둘 다 {out['both_agree_rate']}")
    print(f"[대조] 0이 아닌 값이 있는 {st['nonzero_pairs']}건만 보면 둘 다 일치 {out['nonzero_both_agree_rate']}")
    print(f"[저장] {a.out}  (이름·번호 없음, 집계만)  / 호출 {api.calls}회")
    if first_err:
        print(f"[참고] 첫 오류: {first_err}")
    return out


if __name__ == "__main__":
    main()
