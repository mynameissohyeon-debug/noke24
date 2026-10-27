#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
합성 시연·테스트용 '국민연금 가입 사업장 내역' 월별 CSV 생성기 (실제 사업장·개인정보 아님)
사용 : python tools/gen_synth_csv.py --n 40000 --out synth
"""
import argparse
import os

import numpy as np
import pandas as pd

COLS = ["자료생성년월", "사업장명", "사업자등록번호", "사업장가입상태코드", "우편번호", "사업장지번상세주소",
        "사업장도로명상세주소", "고객법정동주소코드", "고객행정동주소코드", "법정동주소광역시도코드",
        "법정동주소광역시시군구코드", "법정동주소광역시시군구읍면동코드", "사업장형태구분코드", "사업장업종코드",
        "사업장업종코드명", "적용일자", "재등록일자", "탈퇴일자", "가입자수", "당월고지금액", "신규취득자수", "상실가입자수"]

PLACES = [
    ("11", "서울특별시", ["강남구", "마포구", "금천구", "구로구"], ["역삼동", "서교동", "가산동", "구로동"]),
    ("26", "부산광역시", ["해운대구", "사하구", "강서구"], ["우동", "신평동", "대저동"]),
    ("27", "대구광역시", ["달서구", "북구"], ["성서동", "산격동"]),
    ("28", "인천광역시", ["남동구", "서구"], ["논현동", "가좌동"]),
    ("29", "광주광역시", ["북구", "광산구"], ["용봉동", "하남동"]),
    ("30", "대전광역시", ["유성구", "대덕구"], ["봉명동", "오정동"]),
    ("41", "경기도", ["수원시 팔달구", "성남시 분당구", "화성시", "평택시"], ["인계동", "정자동", "동탄동", "포승읍"]),
    ("44", "충청남도", ["천안시 서북구", "아산시"], ["성성동", "탕정면"]),
    ("48", "경상남도", ["창원시 성산구", "김해시"], ["성주동", "장유동"]),
    ("50", "제주특별자치도", ["제주시", "서귀포시"], ["연동", "동홍동"]),
]
INDS = [("10", "식료품 제조업"), ("25", "금속가공제품 제조업"), ("46", "도매 및 상품 중개업"),
        ("47", "소매업"), ("49", "육상 운송업"), ("52", "창고 및 운송관련 서비스업"),
        ("56", "음식점 및 주점업"), ("62", "컴퓨터 프로그래밍, 시스템 통합 및 관리업"),
        ("86", "보건업"), ("41", "종합 건설업")]
SUF = ["물류", "식품", "정밀", "테크", "상사", "산업", "푸드", "시스템", "건설", "메디"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40000)
    ap.add_argument("--out", default="synth")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rng = np.random.default_rng(a.seed)
    N = a.n
    p = rng.beta(0.6, 6, N)
    base = rng.integers(3, 200, N)
    pl = rng.integers(0, len(PLACES), N)
    sg_i = [int(rng.integers(0, len(PLACES[i][2]))) for i in pl]
    sido_code = [PLACES[i][0] for i in pl]
    addr = [f"{PLACES[i][1]} {PLACES[i][2][j]} {PLACES[i][3][j % len(PLACES[i][3])]} {rng.integers(1, 999)}-{rng.integers(1, 30)}"
            for i, j in zip(pl, sg_i)]
    ind_i = rng.integers(0, len(INDS), N)
    ind_code = [f"{INDS[i][0]}{rng.integers(100, 999)}" for i in ind_i]
    ind_name = [INDS[i][1] for i in ind_i]
    typ = rng.choice(["1", "2"], N, p=[0.8, 0.2])
    names = []
    for i in range(N):
        if typ[i] == "2" and i % 9 == 0:
            names.append(["김가상", "이시연", "박테스"][i % 3])      # 개인 성명형 상호(제외 규칙 테스트용, 가상)
        elif i % 3 == 0:
            names.append(f"(주)가상{SUF[i % len(SUF)]}{i}")
        elif i % 3 == 1:
            names.append(f"주식회사 시연{SUF[(i + 3) % len(SUF)]}{i}")
        else:
            names.append(f"시연{SUF[(i + 5) % len(SUF)]}{i}")
    brn = [f"{rng.integers(100000, 999999)}****" for _ in range(N)]
    cnt = base.copy()
    yms = ["202604", "202605", "202606", "202607", "202608"]
    for k, ym in enumerate(yms):
        hire = rng.random(N) < p
        new = np.where(hire, rng.poisson(2, N) + 1, 0)
        lost = np.where(rng.random(N) < 0.15, rng.poisson(1, N) + 1, 0)
        cnt = np.maximum(cnt + new - lost, 1)
        keep = rng.random(N) > 0.01
        df = pd.DataFrame({c: "" for c in COLS}, index=range(N))
        df["자료생성년월"] = ym
        df["사업장명"] = names
        df["사업자등록번호"] = brn
        df["사업장지번상세주소"] = addr
        df["법정동주소광역시도코드"] = sido_code
        df["법정동주소광역시시군구코드"] = [f"{500 + j:03d}" for j in sg_i]
        df["사업장형태구분코드"] = typ
        df["사업장업종코드"] = ind_code
        df["사업장업종코드명"] = ind_name
        df["가입자수"] = [f"{x:,}" if x >= 1000 else str(x) for x in cnt]
        df["신규취득자수"] = new
        df["상실가입자수"] = lost
        df = df[keep]
        df = pd.concat([df, df.iloc[:50]])
        enc = "cp949" if k % 2 == 0 else "utf-8-sig"
        df.to_csv(os.path.join(a.out, f"m{ym}.csv"), index=False, encoding=enc)
    print("ok", a.out)


if __name__ == "__main__":
    main()
