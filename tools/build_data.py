#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
노크24 데이터 빌드 스크립트
------------------------------------------------------------
입력 : 국민연금공단 '국민연금 가입 사업장 내역' 월별 CSV 3개 이상 (연속된 달)
출력 : data/noke24.sqlite  (서버가 읽는 파일)  +  data/build_report.txt (사업장명 없는 점검 요약)

사용 :
  python tools/build_data.py 파일1.csv 파일2.csv 파일3.csv ... [--out data/noke24.sqlite]
옵션 :
  --max-per-group 80     지역×업종 그룹마다 신호 점수 상위 N개만 저장 (등급 '상'은 항상 저장)
  --name-mode mask|corp|real   사업장명 표시 방식 (기본 mask)
                         mask: 모두 앞 글자만 표시 / corp: 법인(주식회사 등)·비개인 형태는 상호 표시, 개인사업장은 가림
                         real: 모두 상호 표시 (개인 성명으로 보이는 상호는 어느 방식이든 제외)
  --keep-real-names      --name-mode real 과 같음 (이전 옵션 이름)
  --personal-types 2     개인사업장으로 보는 사업장형태구분코드 (쉼표로 구분)
  --source real|synthetic   데이터 출처 표시 (합성 시연용 파일은 synthetic)

설명 :
  · 신호 점수 = 최근 월별 신규취득·상실 이력으로 '다음 달 신규취득 발생 확률'을 추정한 값 (대리 지표).
    채용 의도나 채용 확정을 뜻하지 않음.
  · 등급 : 전국 점수 순위 기준 상 = 상위 10%, 중 = 다음 20%, 하 = 나머지.
  · 공고 유무 : 고용24 채용정보 API 인증키 없이 구현하는 MVP에서는 합성 모의 공고(연번 6)로 대체함.
  · 사업장명은 report에 출력하지 않음. 개인 성명으로 보이는 상호는 저장하지 않음.
"""
import argparse
import datetime as dt
import json
import os
import random
import re
import sqlite3
import sys

import numpy as np
import pandas as pd

# ---------------------------------------------------------------- 컬럼 매핑 (사전 검증 스크립트와 동일 + 확장)
WANT = {
    "ym": ["자료생성년월"],
    "name": ["사업장명"],
    "brn": ["사업자등록번호"],
    "addr": ["사업장지번상세주소", "사업장도로명상세주소"],
    "sido": ["법정동주소광역시도코드"],
    "sgg": ["법정동주소광역시시군구코드"],
    "type": ["사업장형태구분코드"],
    "ind": ["사업장업종코드"],
    "indname": ["사업장업종코드명"],
    "quit": ["탈퇴일자"],
    "cnt": ["가입자수"],
    "new": ["신규취득자수"],
    "lost": ["상실가입자수"],
}
REQUIRED = ["name", "cnt", "new", "lost"]

SIDO_NORM = {
    "서울": "서울특별시", "서울시": "서울특별시", "서울특별시": "서울특별시",
    "부산": "부산광역시", "부산시": "부산광역시", "부산광역시": "부산광역시",
    "대구": "대구광역시", "대구시": "대구광역시", "대구광역시": "대구광역시",
    "인천": "인천광역시", "인천시": "인천광역시", "인천광역시": "인천광역시",
    "광주": "광주광역시", "광주시": "광주광역시", "광주광역시": "광주광역시",
    "대전": "대전광역시", "대전시": "대전광역시", "대전광역시": "대전광역시",
    "울산": "울산광역시", "울산시": "울산광역시", "울산광역시": "울산광역시",
    "세종": "세종특별자치시", "세종시": "세종특별자치시", "세종특별자치시": "세종특별자치시",
    "경기": "경기도", "경기도": "경기도",
    "강원": "강원특별자치도", "강원도": "강원특별자치도", "강원특별자치도": "강원특별자치도",
    "충북": "충청북도", "충청북도": "충청북도",
    "충남": "충청남도", "충청남도": "충청남도",
    "전북": "전북특별자치도", "전라북도": "전북특별자치도", "전북특별자치도": "전북특별자치도",
    "전남": "전라남도", "전라남도": "전라남도",
    "경북": "경상북도", "경상북도": "경상북도",
    "경남": "경상남도", "경상남도": "경상남도",
    "제주": "제주특별자치도", "제주도": "제주특별자치도", "제주특별자치도": "제주특별자치도",
}
SIDO_BY_CODE = {
    "11": "서울특별시", "26": "부산광역시", "27": "대구광역시", "28": "인천광역시", "29": "광주광역시",
    "30": "대전광역시", "31": "울산광역시", "36": "세종특별자치시", "41": "경기도", "42": "강원특별자치도",
    "51": "강원특별자치도", "43": "충청북도", "44": "충청남도", "45": "전북특별자치도", "52": "전북특별자치도",
    "46": "전라남도", "47": "경상북도", "48": "경상남도", "50": "제주특별자치도",
}
# 한국표준산업분류(10차) 중분류 — 데이터의 업종코드 앞 2자리와 대응. 없으면 데이터의 업종코드명으로 대체
IND2 = {
    "01": "농업", "02": "임업", "03": "어업", "05": "석탄·원유·천연가스 광업", "06": "금속 광업",
    "07": "비금속광물 광업", "08": "광업 지원 서비스업", "10": "식료품 제조업", "11": "음료 제조업",
    "12": "담배 제조업", "13": "섬유제품 제조업", "14": "의복·모피제품 제조업", "15": "가죽·가방·신발 제조업",
    "16": "목재·나무제품 제조업", "17": "펄프·종이제품 제조업", "18": "인쇄·기록매체 복제업",
    "19": "석유정제품 제조업", "20": "화학물질·화학제품 제조업", "21": "의료용 물질·의약품 제조업",
    "22": "고무·플라스틱제품 제조업", "23": "비금속 광물제품 제조업", "24": "1차 금속 제조업",
    "25": "금속가공제품 제조업", "26": "전자부품·컴퓨터·통신장비 제조업", "27": "의료·정밀·광학기기 제조업",
    "28": "전기장비 제조업", "29": "기타 기계·장비 제조업", "30": "자동차·트레일러 제조업",
    "31": "기타 운송장비 제조업", "32": "가구 제조업", "33": "기타 제품 제조업", "34": "산업용 기계·장비 수리업",
    "35": "전기·가스·증기 공급업", "36": "수도업", "37": "하수·폐수 처리업", "38": "폐기물 처리·재활용업",
    "39": "환경 정화·복원업", "41": "종합 건설업", "42": "전문직별 공사업", "45": "자동차·부품 판매업",
    "46": "도매·상품 중개업", "47": "소매업", "49": "육상 운송업", "50": "수상 운송업", "51": "항공 운송업",
    "52": "창고·운송관련 서비스업", "55": "숙박업", "56": "음식점·주점업", "58": "출판업",
    "59": "영상·오디오 제작·배급업", "60": "방송업", "61": "우편·통신업", "62": "컴퓨터 프로그래밍·시스템 통합업",
    "63": "정보서비스업", "64": "금융업", "65": "보험·연금업", "66": "금융·보험 관련 서비스업", "68": "부동산업",
    "70": "연구개발업", "71": "전문 서비스업", "72": "건축기술·엔지니어링 서비스업", "73": "기타 전문·과학·기술 서비스업",
    "74": "사업시설 관리·조경 서비스업", "75": "사업 지원 서비스업", "76": "임대업", "84": "공공행정·사회보장 행정",
    "85": "교육 서비스업", "86": "보건업", "87": "사회복지 서비스업", "90": "창작·예술·여가 서비스업",
    "91": "스포츠·오락 서비스업", "94": "협회·단체", "95": "개인·소비용품 수리업", "96": "기타 개인 서비스업",
}

CORP_MARK = r"(주식회사|\(주\)|㈜|유한회사|\(유\)|유한책임회사|합자회사|농업회사법인|사회적협동조합|\(사\)|\(재\))"
CORP_TOK = re.compile(r"(주식회사|\(주\)|㈜|유한|합자|합명|재단|사단|협회|조합|학교|학원|병원|의원|교회|센터|공사|공단|회사|법인|은행|사무소|상사|산업|전자|건설|물산)")

JOB_TITLES = {
    "제조": ["생산직 사원 모집", "설비 운영 보조 모집", "품질 관리 사원 모집"],
    "건설": ["현장 관리 보조 모집", "시공 보조 인력 모집"],
    "유통": ["매장 관리 사원 모집", "물류·재고 관리 사원 모집"],
    "운수": ["배송·물류 사원 모집", "운송 사무 보조 모집"],
    "음식숙박": ["주방 보조 모집", "홀 서비스 사원 모집"],
    "정보": ["소프트웨어 개발 보조 모집", "IT 운영 지원 모집"],
    "보건복지": ["요양·돌봄 인력 모집", "원무 사무 보조 모집"],
    "교육": ["교육 지원 인력 모집"],
    "기타": ["일반 사무 사원 모집", "현장 지원 인력 모집"],
}


def job_group(ind2):
    try:
        n = int(ind2)
    except Exception:
        return "기타"
    if 10 <= n <= 33:
        return "제조"
    if n in (41, 42):
        return "건설"
    if 45 <= n <= 47:
        return "유통"
    if 49 <= n <= 52:
        return "운수"
    if n in (55, 56):
        return "음식숙박"
    if 58 <= n <= 63:
        return "정보"
    if n in (86, 87):
        return "보건복지"
    if n == 85:
        return "교육"
    return "기타"


# ---------------------------------------------------------------- 로딩 (사전 검증 스크립트와 동일 로직)
def detect_encoding(path):
    if not os.path.exists(path):
        raise SystemExit(f"[오류] 파일이 없음: {path}  (파일 경로·이름을 확인하세요)")
    for enc in ("utf-8-sig", "cp949"):
        try:
            pd.read_csv(path, nrows=3000, encoding=enc, dtype=str)
            return enc
        except Exception:
            continue
    raise SystemExit(f"[오류] 인코딩을 확인할 수 없음: {path}")


def map_columns(header):
    found = {}
    stripped = {h.strip(): h for h in header}
    for key, cands in WANT.items():
        for c in cands:
            if c in stripped:
                found[key] = stripped[c]
                break
    return found


def num(s):
    return pd.to_numeric(s.astype(str).str.replace(",", "", regex=False).str.strip(), errors="coerce").fillna(0)


def load_month(path):
    enc = detect_encoding(path)
    head = pd.read_csv(path, nrows=0, encoding=enc)
    cols = map_columns(list(head.columns))
    missing = [k for k in REQUIRED if k not in cols]
    if missing:
        print(f"[오류] 필요한 컬럼을 찾지 못함: {missing}")
        print("파일의 컬럼명(헤더) =", list(head.columns))
        raise SystemExit(1)
    df = pd.read_csv(path, encoding=enc, usecols=list(cols.values()), dtype=str,
                     low_memory=False, encoding_errors="replace")
    df = df.rename(columns={v: k for k, v in cols.items()})
    for k in ("cnt", "new", "lost"):
        df[k] = num(df[k])
    ym = None
    if "ym" in df.columns:
        m = df["ym"].astype(str).str.replace(r"\D", "", regex=True).str[:6]
        m = m[m.str.len() == 6]
        if len(m):
            ym = m.mode().iloc[0]
    if ym is None:
        f = re.findall(r"(20\d{2})[-_.]?(\d{2})", path)
        ym = "".join(f[-1]) if f else path
    keycols = [c for c in ("name", "brn", "addr") if c in df.columns]
    key = pd.util.hash_pandas_object(df[keycols].fillna(""), index=False)
    df["key"] = key.values
    n_raw = len(df)
    df = df.sort_values("cnt", ascending=False).drop_duplicates("key")
    n_dup = n_raw - len(df)
    df = df.set_index("key")
    return ym, df, n_raw, n_dup


# ---------------------------------------------------------------- 특징·모델
def build_X(P, fidx, base):
    X = pd.DataFrame(index=base)
    for j, i in enumerate(fidx):
        d = P[i].reindex(base)
        X[f"new{j}"] = d["new"].fillna(0).values
        X[f"lost{j}"] = d["lost"].fillna(0).values
        X[f"cnt{j}"] = d["cnt"].fillna(0).values
    w = len(fidx)
    nc = [f"new{j}" for j in range(w)]
    lc = [f"lost{j}" for j in range(w)]
    cc = [f"cnt{j}" for j in range(w)]
    X["sum_new"] = X[nc].sum(axis=1)
    X["persist"] = (X[nc] > 0).sum(axis=1)
    X["sum_lost"] = X[lc].sum(axis=1)
    X["net"] = X["sum_new"] - X["sum_lost"]
    X["ratio"] = X["sum_new"] / X[cc].mean(axis=1).clip(lower=1)
    X["size"] = np.log1p(X[f"cnt{w - 1}"])
    st = P[fidx[-1]].reindex(base)
    for c in ("sido", "ind", "type"):
        if c in st.columns:
            X[c] = st[c].astype(str).str.strip()
    if "ind" in X.columns:
        X["ind"] = X["ind"].str.replace(r"\D", "", regex=True).str[:2]
    return X


def labeled_pair(P, fidx, lidx):
    last = P[fidx[-1]]
    base = last.index[last["cnt"] > 0].intersection(P[lidx].index)
    X = build_X(P, fidx, base)
    y = (P[lidx].reindex(base)["new"].fillna(0) > 0).astype(int).values
    return X, y


def auc(score, y):
    s = pd.Series(np.asarray(score, dtype=float))
    yy = np.asarray(y)
    n1 = int(yy.sum())
    n0 = len(yy) - n1
    if n1 == 0 or n0 == 0:
        return float("nan")
    r = s.rank(method="average").values
    return (r[yy == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)


def grade_from_score(score, seed=0):
    rng = np.random.default_rng(seed)
    s = pd.Series(np.asarray(score, dtype=float) + rng.random(len(score)) * 1e-9)
    r = s.rank(pct=True, ascending=True).values
    g = np.where(r > 0.90, "상", np.where(r > 0.70, "중", "하"))
    return g, r


def fit_model(Xs, ys, w):
    """GBM 학습. sklearn이 없으면 None(규칙 점수 사용)."""
    try:
        from sklearn.ensemble import HistGradientBoostingClassifier
    except Exception:
        return None
    feats = [f"new{j}" for j in range(w)] + [f"lost{j}" for j in range(w)] + ["sum_new", "persist", "sum_lost", "net", "ratio", "size"]
    cats = [c for c in ("sido", "ind", "type") if all(c in X.columns for X in Xs)]
    allv = {c: sorted(set(pd.concat([X[c] for X in Xs]).unique())) for c in cats}
    maps = {c: {v: i for i, v in enumerate(allv[c])} for c in cats}

    def enc(X):
        A = X[feats].copy()
        for c in cats:
            A[c] = X[c].map(maps[c]).astype(float)
        return A

    A = pd.concat([enc(X) for X in Xs])
    y = np.concatenate(ys)
    mask = [c in cats for c in A.columns]
    clf = HistGradientBoostingClassifier(max_depth=4, learning_rate=0.08, max_iter=200,
                                         categorical_features=mask if any(mask) else None, random_state=0)
    clf.fit(A, y)
    return lambda X: clf.predict_proba(enc(X))[:, 1]


# ---------------------------------------------------------------- 주소·이름 처리
def parse_addr(a):
    toks = str(a).replace(",", " ").split()
    if not toks:
        return None
    sido = SIDO_NORM.get(toks[0])
    if sido is None:
        return None
    rest = toks[1:]
    dong_pat = re.compile(r"(동|읍|면|가|리)$")
    if sido == "세종특별자치시":
        dong = rest[0] if rest and dong_pat.search(rest[0]) else ""
        return sido, "세종특별자치시", dong
    if not rest:
        return None
    sg, idx = rest[0], 1
    if sg.endswith("시") and len(rest) > 1 and rest[1].endswith("구"):
        sg, idx = sg + " " + rest[1], 2
    if not re.search(r"(시|군|구)$", sg.split()[0]):
        return None
    dong = rest[idx] if idx < len(rest) and dong_pat.search(rest[idx]) else ""
    return sido, sg, dong


def looks_like_person(name, typ, personal_types):
    n = re.sub(r"\s+", "", str(name))
    if not n or CORP_TOK.search(n):
        return False
    if re.fullmatch(r"[가-힣]{3}", n):
        return True
    if typ in personal_types and re.fullmatch(r"[가-힣]{2,4}", n):
        return True
    return False


def mask_name(name):
    parts = re.split(CORP_MARK, str(name).strip())
    out = []
    for p in parts:
        if re.fullmatch(CORP_MARK, p or ""):
            out.append(p)
            continue
        seg = p.strip()
        if not seg:
            continue
        out.append(seg[0] + "○" * (len(seg) - 1) if len(seg) > 1 else seg)
    s = ""
    for x in out:
        if s and not (s.endswith(("(주)", "㈜", "(유)", "(사)", "(재)")) or x in ("(주)", "㈜", "(유)", "(사)", "(재)")):
            s += " "
        s += x
    return s if s else "○○○"


def size_band(c):
    if c < 3:
        return "3명 미만"
    if c < 10:
        return "3~9명"
    if c < 50:
        return "10~49명"
    if c < 300:
        return "50~299명"
    return "300명 이상"


def make_post(bid, ind2, region_label, build_date, seed):
    """합성 모의 공고 (고용24 채용정보 목록 응답을 참고한 구조). 실제 공고가 아님."""
    r = random.Random(bid * 7919 + seed)
    x = r.random()
    if x >= 0.40:
        return "none", ""
    if x >= 0.28:
        return "unknown", ""
    titles = JOB_TITLES[job_group(ind2)]
    reg = build_date - dt.timedelta(days=r.randint(1, 20))
    close = build_date + dt.timedelta(days=r.randint(5, 30))
    item = {
        "wanted_no": f"MOCK-{bid:07d}",
        "title": r.choice(titles),
        "region": region_label,
        "career": r.choice(["경력 무관", "경력 무관", "경력 1년 이상"]),
        "education": r.choice(["학력 무관", "학력 무관", "고졸", "대졸"]),
        "pay_type": "월급",
        "pay": f"월 {r.choice([230, 250, 270, 290, 310, 330])}만원 이상",
        "reg_date": reg.isoformat(),
        "close_date": close.isoformat(),
    }
    return "has", json.dumps(item, ensure_ascii=False)


# ---------------------------------------------------------------- 메인
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out", default=os.path.join("data", "noke24.sqlite"))
    ap.add_argument("--max-per-group", type=int, default=80)
    ap.add_argument("--keep-real-names", action="store_true")
    ap.add_argument("--name-mode", choices=["mask", "corp", "real"], default=None)
    ap.add_argument("--personal-types", default="2")
    ap.add_argument("--source", default="real", choices=["real", "synthetic"])
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    if len(a.files) < 3:
        raise SystemExit("월별 CSV가 최소 3개 필요함 (연속된 달 권장)")
    personal_types = {s.strip() for s in a.personal_types.split(",") if s.strip()}
    name_mode = a.name_mode or ("real" if a.keep_real_names else "mask")

    loaded = [load_month(f) for f in a.files]
    loaded.sort(key=lambda t: t[0])
    months = [t[0] for t in loaded]
    P = [t[1] for t in loaded]
    K = len(P)
    rep = []
    pr = rep.append
    pr(f"[노크24 데이터 빌드 요약] {dt.datetime.now():%Y-%m-%d %H:%M}  출처={a.source}")
    for (ym, df, n_raw, n_dup) in loaded:
        pr(f"  - {ym}: 사업장 {len(df):,}개 (중복 제거 {n_dup:,}행)")
    ints = [int(m[:4]) * 12 + int(m[4:6]) for m in months if m.isdigit() and len(m) == 6]
    if len(ints) == K and any(ints[i + 1] - ints[i] != 1 for i in range(K - 1)):
        pr("  ※ 월이 연속되지 않음: 결과 해석에 유의")

    w = min(K - 2, 3)
    # 학습 쌍 2개 : 특징[K-2-w..K-3]→정답 K-2 / 특징[K-1-w..K-2]→정답 K-1
    ftr, ltr = list(range(K - 2 - w, K - 2)), K - 2
    fte, lte = list(range(K - 1 - w, K - 1)), K - 1
    Xtr, ytr = labeled_pair(P, ftr, ltr)
    Xte, yte = labeled_pair(P, fte, lte)

    # 등급별 사후 검증(과거 구간 학습 → 이후 구간 평가) : 화면의 '과거 검증' 근거 수치
    grade_hit = None
    model_name = "규칙(최근 신규취득 합)"
    pred_eval = fit_model([Xtr], [ytr], w)
    if pred_eval is not None:
        p = pred_eval(Xte)
        g, _ = grade_from_score(p, 0)
        grade_hit = {"상": float(yte[g == "상"].mean()), "중": float(yte[g == "중"].mean()),
                     "하": float(yte[g == "하"].mean()), "base": float(yte.mean()),
                     "n": int(len(yte)), "auc": float(auc(p, yte))}
        model_name = "GBM(HistGradientBoosting)"
    else:
        g, _ = grade_from_score(Xte["sum_new"].values, 0)
        grade_hit = {"상": float(yte[g == "상"].mean()), "중": float(yte[g == "중"].mean()),
                     "하": float(yte[g == "하"].mean()), "base": float(yte.mean()),
                     "n": int(len(yte)), "auc": float(auc(Xte["sum_new"].values, yte))}
    pr(f"· 점수 모델: {model_name}, 특징 {w}개월 창. 과거 검증(대리 정답: 다음 달 신규취득 발생): "
       f"기준 {grade_hit['base']*100:.1f}% | 상 {grade_hit['상']*100:.1f}% 중 {grade_hit['중']*100:.1f}% 하 {grade_hit['하']*100:.1f}% | AUC {grade_hit['auc']:.3f} (n={grade_hit['n']:,})")

    # 서비스용 점수 : 두 쌍으로 학습, 가장 최근 창으로 채점
    L = P[-1]
    nq = L["quit"].fillna("").astype(str).str.strip() if "quit" in L.columns else pd.Series("", index=L.index)
    elig = L.index[(L["cnt"] > 0) & (nq == "")]
    fS = list(range(K - w, K))
    XS = build_X(P, fS, elig)
    predict = fit_model([Xtr, Xte], [ytr, yte], w)
    score = predict(XS) if predict is not None else XS["sum_new"].values / (1.0 + XS["sum_new"].max())
    grade, rpct = grade_from_score(score, 1)
    pr(f"· 채점 대상(최근월 가입 사업장): {len(elig):,}개, 상 {int((grade=='상').sum()):,} / 중 {int((grade=='중').sum()):,} / 하 {int((grade=='하').sum()):,}")

    # 속성
    S = L.reindex(elig)
    typ = S["type"].astype(str).str.strip() if "type" in S.columns else pd.Series("", index=elig)
    names = S["name"].astype(str)
    hide = np.array([looks_like_person(n, t, personal_types) for n, t in zip(names.values, typ.values)])
    pr(f"· 개인 성명으로 보이는 상호 제외: {int(hide.sum()):,}개")

    addr = S["addr"] if "addr" in S.columns else pd.Series("", index=elig)
    parsed = [parse_addr(x) for x in addr.fillna("").values]
    n_ok = sum(1 for x in parsed if x)
    pr(f"· 주소에서 시·군·구 추출 성공 {n_ok:,}/{len(parsed):,}")
    sidocode = S["sido"].astype(str).str.strip().str[:2] if "sido" in S.columns else pd.Series("", index=elig)
    sggcode = S["sgg"].astype(str).str.strip() if "sgg" in S.columns else pd.Series("", index=elig)
    sido_l, sgg_l, dong_l = [], [], []
    for pz, sc, gc in zip(parsed, sidocode.values, sggcode.values):
        if pz:
            sido_l.append(pz[0]); sgg_l.append(pz[1]); dong_l.append(pz[2])
        else:
            sido_l.append(SIDO_BY_CODE.get(sc, f"시도코드 {sc}" if sc else "지역 미상"))
            sgg_l.append(f"시군구코드 {gc}" if gc and gc != "nan" else "시군구 미상")
            dong_l.append("")
    ind = S["ind"].astype(str).str.replace(r"\D", "", regex=True).str[:2] if "ind" in S.columns else pd.Series("", index=elig)
    indname = S["indname"].astype(str).str.strip() if "indname" in S.columns else pd.Series("", index=elig)

    D = pd.DataFrame({
        "name": names.values, "typ": typ.values, "sido": sido_l, "sgg": sgg_l, "dong": dong_l,
        "ind2": ind.values, "ind_name": indname.values, "cnt": S["cnt"].astype(int).values,
        "score": score, "grade": grade, "rpct": rpct, "hide": hide,
        "new3": XS["sum_new"].astype(int).values, "persist3": XS["persist"].astype(int).values,
        "lost3": XS["sum_lost"].astype(int).values, "net3": XS["net"].astype(int).values,
    }, index=elig)
    # 최근 6개월 신규취득 시계열
    m6 = list(range(max(0, K - 6), K))
    series = np.column_stack([P[i].reindex(elig)["new"].fillna(0).astype(int).values for i in m6])
    D["series"] = [",".join(map(str, row)) for row in series]
    pr(f"· 시계열 월: {', '.join(months[i] for i in m6)}")

    D = D[~D["hide"]].copy()
    D["region_key"] = D["sido"] + "|" + D["sgg"]
    D["grp_rank"] = D.groupby(["region_key", "ind2"])["score"].rank(method="first", ascending=False)
    keep = (D["grp_rank"] <= a.max_per_group) | (D["grade"] == "상")
    n_before = len(D)
    D = D[keep].sort_values("score", ascending=False).reset_index(drop=True)
    D["id"] = np.arange(1, len(D) + 1)
    pr(f"· 저장 대상: {len(D):,}개 (그룹당 상위 {a.max_per_group}개 + 상 등급 / 제외 전 {n_before:,}개)")

    # 지역·업종 표
    reg = D.groupby(["sido", "sgg"]).size().reset_index(name="n")
    reg = reg.sort_values(["sido", "sgg"]).reset_index(drop=True)
    reg["id"] = np.arange(1, len(reg) + 1)
    rid = {(r.sido, r.sgg): r.id for r in reg.itertuples()}
    D["region_id"] = [rid[(s, g)] for s, g in zip(D["sido"], D["sgg"])]
    ind_lab = {}
    for code, grp in D.groupby("ind2"):
        lab = IND2.get(code)
        if not lab:
            vc = grp["ind_name"].replace("", np.nan).dropna().value_counts()
            lab = (vc.index[0] if len(vc) else f"업종코드 {code}")
        ind_lab[code] = lab

    build_date = dt.date.today()
    base_month = months[-1]
    base_fmt = f"{base_month[:4]}-{base_month[4:6]}" if len(base_month) == 6 and base_month.isdigit() else base_month
    months_fmt = [f"{months[i][:4]}-{months[i][4:6]}" for i in m6]

    # SQLite 저장
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    if os.path.exists(a.out):
        os.remove(a.out)
    con = sqlite3.connect(a.out)
    cur = con.cursor()
    cur.executescript("""
    CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE region(id INTEGER PRIMARY KEY, sido TEXT, name TEXT, n INTEGER);
    CREATE TABLE industry(code TEXT PRIMARY KEY, label TEXT);
    CREATE TABLE biz(id INTEGER PRIMARY KEY, name TEXT, region_id INTEGER, dong TEXT, ind2 TEXT, ind_name TEXT,
      cnt INTEGER, series TEXT, new3 INTEGER, persist3 INTEGER, lost3 INTEGER, net3 INTEGER,
      score REAL, grade TEXT, top_pct REAL, size_band TEXT, post_state TEXT, post_json TEXT);
    """)
    cur.executemany("INSERT INTO region VALUES(?,?,?,?)", [(int(r.id), r.sido, r.sgg, int(r.n)) for r in reg.itertuples()])
    cur.executemany("INSERT INTO industry VALUES(?,?)", list(ind_lab.items()))
    reg_label = {int(r.id): f"{r.sido} {r.sgg}" for r in reg.itertuples()}
    def shown_name(name, typ_):
        if name_mode == "real":
            return name
        if name_mode == "corp" and (re.search(CORP_MARK, str(name)) or str(typ_).strip() not in personal_types):
            return name
        return mask_name(name)

    rows, n_real = [], 0
    for r in D.itertuples():
        nm = shown_name(r.name, r.typ)
        n_real += int(nm == r.name)
        ps, pj = make_post(int(r.id), r.ind2, reg_label[int(r.region_id)], build_date, a.seed)
        rows.append((int(r.id), nm, int(r.region_id), r.dong, r.ind2, r.ind_name, int(r.cnt), r.series,
                     int(r.new3), int(r.persist3), int(r.lost3), int(r.net3), float(r.score), r.grade,
                     round((1.0 - float(r.rpct)) * 100 + 0.05, 1), size_band(int(r.cnt)), ps, pj))
    cur.executemany("INSERT INTO biz VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    pr(f"· 사업장명 표시 방식: {name_mode} (상호 그대로 표시 {n_real:,}개 / 가림 {len(rows) - n_real:,}개)")
    cur.execute("CREATE INDEX ix_biz_rgi ON biz(region_id, ind2, score DESC)")
    cur.execute("CREATE INDEX ix_biz_rg ON biz(region_id, score DESC)")
    meta = {
        "base_month": base_fmt, "months": json.dumps(months_fmt), "source": a.source,
        "mask_names": "0" if name_mode == "real" else "1", "name_mode": name_mode, "built_at": dt.datetime.now().isoformat(timespec="seconds"),
        "grade_hit": json.dumps(grade_hit), "n_eligible": str(len(elig)), "n_kept": str(len(D)),
        "window_months": str(w), "model": model_name,
    }
    cur.executemany("INSERT INTO meta VALUES(?,?)", list(meta.items()))
    con.commit()
    con.close()
    size_mb = os.path.getsize(a.out) / 1e6
    pr(f"· 저장: {a.out} ({size_mb:.1f}MB), 지역 {len(reg):,}개, 업종 {len(ind_lab):,}개")
    if size_mb > 60:
        pr("  ※ 60MB 초과: --max-per-group 값을 줄이면 파일이 작아짐")
    pr("· 가림 처리 예시 (실제 이름 아님 — 형식 확인용): " + mask_name("주식회사 한국테크놀로지") + " / " + mask_name("(주)가나다식품"))

    # 점검용(사업장명 없음)
    pr("· 시도별 저장 사업장 수 (상위 8): " + ", ".join(f"{k} {v:,}" for k, v in D["sido"].value_counts().head(8).items()))
    top_sgg = D.groupby(["sido", "sgg"]).size().sort_values(ascending=False).head(5)
    pr("· 시군구 표기 점검 (상위 5): " + ", ".join(f"{s} {g} {n:,}" for (s, g), n in top_sgg.items()))
    pr("· 업종 중분류 표기 점검 (상위 8): 코드→표기→데이터의 대표 업종명")
    for code in D["ind2"].value_counts().head(8).index:
        vc = D[D["ind2"] == code]["ind_name"].replace("", np.nan).dropna().value_counts()
        pr(f"   {code} → {ind_lab[code]} → {vc.index[0] if len(vc) else '(업종명 없음)'}")
    pr("※ 대리 지표(다음 달 신규취득 발생)에 기반한 참고 점수이며 채용 확정·계획을 뜻하지 않음. 사업장명은 report에 출력하지 않음.")
    text = "\n".join(rep)
    print(text)
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(a.out)), "build_report.txt"), "w", encoding="utf-8") as f:
            f.write(text + "\n")
    except Exception:
        pass


if __name__ == "__main__":
    main()
