#!/usr/bin/env python3
"""지도호·가가호·카리스마호·카리스마2호 낚시 예약 현황 크롤러 & 캘린더 생성기 & 텔레그램 알림"""

import requests
import urllib3
from bs4 import BeautifulSoup
import json
import re
import os
import sys
import html
import calendar
from datetime import datetime, date, timedelta, timezone

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Windows 콘솔 cp949에서 한자·특수문자(— 등) 출력 시 깨짐/크래시 방지
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

JIDO_BASE_URL = "http://www.newjidoho.com"
JIDO_URL      = f"{JIDO_BASE_URL}/index.php?mid=bk"
# 가가호 재포함 (2026-12-26) — 크롤링·캘린더 표시·텔레그램 알림 모두 활성화.
# data.json 키는 gagaho_reservations. 사이트는 항상 fleet 페이지였음(ship_filter="가가호").
GAGAHO_BASE_URL = "https://gagaho.sunsang24.com"
GAGAHO_URL     = f"{GAGAHO_BASE_URL}/ship/schedule_fleet"
CHARISMA_BASE_URL = "https://charisma.sunsang24.com"
# 2026-12-17 사이트 개편: /ship/schedule → /ship/schedule_fleet (fleet 페이지).
# 한 페이지에 카리스마호(ship_no 676)·카리스마2호(ship_no 2722) 두 배가 함께 표시되며,
# 예약이 열리면 li.remain에 "남은자리 N명 예약/ M명"/"예약마감" 표시 + data-schedule_no 부여,
# 열리기 전에는 data-schedule_no="0". 예약자 이름·어종은 service API(/v1/ship/schedule/{sno}/reservation)로 조회.
CHARISMA_URL     = f"{CHARISMA_BASE_URL}/ship/schedule_fleet"
# 하위 호환
BASE_URL = JIDO_BASE_URL
RESERVATION_URL = JIDO_URL

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = os.environ.get("TELEGRAM_CHAT_ID", "")
# 같은 알람(배·날짜·유형·값)을 이 시간(시간 단위) 안에는 재발송하지 않음
# push 실패로 데이터가 뒤처져도 매시간 같은 알람이 반복되는 스팸 방지
ALERT_DEDUPE_HOURS = int(os.environ.get("ALERT_DEDUPE_HOURS", "6"))
ALERT_STATE_FILE   = ".alert_state.json"
KST = timezone(timedelta(hours=9))

# 내 예약 이름 (파란색 ★ 내예약 표시)
# API는 "류상익님(2)" 실명+님+인원 형식, 일부 화면은 "류*익" 마스킹 형식 — 부분일치로 모두 커버
MY_OWN_NAMES = ["류상익", "류*익", "류*읻"]
# 동행자 이름 (이름 그대로 표시)
COMPANION_NAMES = ["박*교", "박완교", "이*병", "이성백", "이*백", "강*규", "강상규"]
MY_NAMES = MY_OWN_NAMES + COMPANION_NAMES

# 카리스마호 수동 지정 (API 인증 필요로 자동감지 불가 — 날짜별 수동 설정)
# "YYYYMMDD": {"my_booking": True} 또는 {"companions": ["이*백", "박*교"]}
CHARISMA_MANUAL = {
}

# 카리스마2호 수동 지정 (CHARISMA_MANUAL과 동일 형식)
CHARISMA2_MANUAL = {
}

# 크롤링·달력 표시 범위 — 2027년 12월 말까지 확인 (2026-12-25 요청)
CRAWL_END_DATE = date(2027, 12, 31)


def get_korean_holidays():
    """한국 공휴일 반환 (holidays 라이브러리 + 하드코딩 병합)"""
    h = {}

    # 1. holidays 라이브러리 시도
    try:
        import holidays as holidays_lib
        today = date.today()
        years = [today.year, today.year + 1]
        try:
            kr = holidays_lib.country_holidays("KR", years=years, language="ko")
        except (AttributeError, TypeError):
            try:
                kr = holidays_lib.country_holidays("KR", years=years)
            except AttributeError:
                kr = holidays_lib.KR(years=years)
        h.update(dict(kr))
    except ImportError:
        pass

    # 2. 하드코딩 목록 (라이브러리 미更新 공휴일 보완 — 항상 병합)
    entries = [
        (2025, 1, 1, "신정"),
        (2025, 1, 28, "설날 전날"), (2025, 1, 29, "설날"), (2025, 1, 30, "설날 다음날"),
        (2025, 3, 1, "삼일절"),
        (2025, 5, 5, "어린이날"), (2025, 5, 6, "어린이날 대체휴일"),
        (2025, 5, 13, "부처님오신날"),
        (2025, 6, 6, "현충일"),
        (2025, 8, 15, "광복절"),
        (2025, 10, 3, "개천절"),
        (2025, 10, 5, "추석 전날"), (2025, 10, 6, "추석"), (2025, 10, 7, "추석 다음날"),
        (2025, 10, 9, "한글날"),
        (2025, 12, 25, "성탄절"),
        (2026, 1, 1, "신정"),
        (2026, 1, 27, "설날 전날"), (2026, 1, 28, "설날"), (2026, 1, 29, "설날 다음날"),
        (2026, 3, 1, "삼일절"), (2026, 3, 2, "삼일절 대체휴일"),
        (2026, 5, 5, "어린이날"),
        (2026, 5, 24, "부처님오신날"), (2026, 5, 25, "부처님오신날 대체휴일"),
        (2026, 6, 3, "전국동시지방선거"),
        (2026, 6, 6, "현충일"),
        (2026, 7, 17, "제헌절"),
        (2026, 8, 15, "광복절"),
        (2026, 9, 24, "추석 전날"), (2026, 9, 25, "추석"), (2026, 9, 26, "추석 다음날"),
        (2026, 10, 3, "개천절"), (2026, 10, 5, "개천절 대체휴일"),
        (2026, 10, 9, "한글날"),
        (2026, 12, 25, "성탄절"),
        # 2027 (크롤링 범위 2027-12-31까지)
        (2027, 1, 1, "신정"),
        (2027, 2, 5, "설날 전날"), (2027, 2, 6, "설날"), (2027, 2, 7, "설날 다음날"),
        (2027, 2, 8, "설날 대체휴일"),
        (2027, 3, 1, "삼일절"),
        (2027, 5, 5, "어린이날"),
        (2027, 5, 13, "부처님오신날"),
        (2027, 6, 6, "현충일"), (2027, 6, 7, "현충일 대체휴일"),
        (2027, 7, 17, "제헌절"),
        (2027, 8, 15, "광복절"), (2027, 8, 16, "광복절 대체휴일"),
        (2027, 9, 14, "추석 전날"), (2027, 9, 15, "추석"), (2027, 9, 16, "추석 다음날"),
        (2027, 10, 3, "개천절"), (2027, 10, 4, "개천절 대체휴일"),
        (2027, 10, 9, "한글날"), (2027, 10, 11, "한글날 대체휴일"),
        (2027, 12, 25, "성탄절"), (2027, 12, 27, "성탄절 대체휴일"),
    ]
    for y, m, d, name in entries:
        h[date(y, m, d)] = name
    return h


def is_holiday(d, korean_holidays):
    return d.weekday() >= 5 or d in korean_holidays


def _get_full_text(elem):
    """요소의 텍스트 + img alt 텍스트를 합쳐서 반환 (BeautifulSoup get_text는 img alt 제외)"""
    text = elem.get_text()
    img_alts = [img.get("alt", "") for img in elem.find_all("img")]
    return text + " " + " ".join(img_alts)


# 어종·낚시종류 분리에 쓰는 어종 단어 목록 (긴 단어 우선 매칭)
FISH_WORDS = sorted([
    "갑오징어", "주꾸미", "쭈꾸미", "우럭", "광어", "농어", "참돔", "감성돔", "돌돔",
    "벵에돔", "백조기", "꽃게", "갈치", "숭어", "방어", "부시리", "대삼치", "삼치",
    "고등어", "볼락", "도다리", "붕장어", "아나고", "학꽁치", "열기", "문어",
    "오징어", "두족류", "참갑", "광갑", "쭈갑",
], key=len, reverse=True)


def _split_fish_type(text):
    """'참돔 타이라바' → ('참돔','타이라바') — 선두 어종 단어 기준으로 어종/낚시종류 분리, 실패 시 전체를 어종으로"""
    t = re.sub(r"\s+", " ", text).strip()
    if not t:
        return "", ""
    for w in FISH_WORDS:
        if t.startswith(w):
            rest = t[len(w):].strip(" ,·")
            if not rest:
                return w, ""
            # 공백·가운뎃점으로 분리됐거나, 나머지가 다른 어종이 아니면 낚시종류로 분리
            # (쉼표는 구분자 아님 — '광어,우럭,농어' 같은 복수 어종 목록을 쪼개지 않도록)
            if t[len(w)] in " ·" or not any(rest.startswith(f) for f in FISH_WORDS):
                return w, rest
    return t, ""


def _parse_divs(day_divs):
    """BeautifulSoup div 목록에서 날짜별 데이터 추출 (지도호 전용)"""
    results = {}
    for div in day_divs:
        date_str = div["id"].replace("new-div-", "")
        img = div.find("img", alt=re.compile(r"남은자리|예약완료"))
        remaining = None
        status = "no_data"
        if img:
            alt = img.get("alt", "")
            if "예약완료" in alt:
                remaining = 0
                status = "full"
            else:
                mm = re.search(r"남은자리 (\d+)명", alt)
                if mm:
                    remaining = int(mm.group(1))
                    status = "available" if remaining > 0 else "full"
        elif div.find("a", class_="btn_re"):
            status = "available"
        header_td = div.find("td", {"colspan": "2"})
        header_text = header_td.get_text(strip=True) if header_td else ""
        tide = ""
        if header_text:
            parts = header_text.split(",")
            if len(parts) >= 3:
                tide = parts[2].strip()
        # 낚시종류 추출 (예약현황 셀 내 '낚시종류' 라벨 옆 값, 예: 참돔 타이라바)
        fish = fish_type = ""
        fish_lbl = div.find("div", string=re.compile(r"^\s*낚시종류\s*$"))
        if fish_lbl:
            fish_td = fish_lbl.find_parent("td")
            val_td = fish_td.find_next_sibling("td") if fish_td else None
            if val_td:
                fish, fish_type = _split_fish_type(val_td.get_text(strip=True))
        # 예약·입금대기 행에서만 이름 추출 (취소 포함 행 제외, img alt 텍스트 포함)
        active_rows = [
            row for row in div.find_all("tr")
            if "취소" not in _get_full_text(row)
            and ("예약" in _get_full_text(row) or "입금대기" in _get_full_text(row))
        ]
        active_text = " ".join(row.get_text() for row in active_rows) if active_rows else ""
        all_names = re.findall(r'[\w*]+님', active_text)
        my_booking = any(any(name in r for r in all_names) for name in MY_OWN_NAMES)
        companions = [n for n in COMPANION_NAMES if any(n in r for r in all_names)]
        results[date_str] = {
            "date": date_str, "remaining": remaining, "status": status,
            "tide": tide, "my_booking": my_booking, "companions": companions,
            "fish": fish, "fish_type": fish_type,
        }
    return results


def _crawl_site(base_url, reservation_url, label=""):
    """범용 크롤러 — 월별 1·9·17·25일 청킹, 실패 시 1회 재시도"""
    session = requests.Session()
    session.verify = False
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "ko-KR,ko;q=0.9",
        "Referer": base_url,
    }

    today = date.today()
    end_date = CRAWL_END_DATE

    chunks = []
    cur = date(today.year, today.month, 1)
    while cur <= end_date:
        for start_day in [1, 9, 17, 25]:
            if date(cur.year, cur.month, start_day) <= end_date:
                chunks.append((cur.year, cur.month, start_day))
        m = cur.month + 1
        y = cur.year + (m - 1) // 12
        m = ((m - 1) % 12) + 1
        cur = date(y, m, 1)

    tag = f"[{label}] " if label else ""
    print(f"  {tag}총 {len(chunks)}개 청크 크롤링...")
    all_data = {}
    consecutive_failures = 0

    for year, month, start_day in chunks:
        if consecutive_failures >= 3:
            print(f"  {tag}연속 3회 실패 — 사이트 다운으로 판단, 나머지 스킵", file=sys.stderr)
            break
        url = f"{reservation_url}&year={year}&month={month:02d}&day={start_day:02d}"
        success = False
        for attempt in range(2):
            try:
                resp = session.get(url, headers=headers, timeout=(5, 10))
                resp.encoding = "utf-8"
                soup = BeautifulSoup(resp.text, "lxml")
                day_divs = soup.find_all("div", id=re.compile(r"^new-div-\d{8}$"))
                if not day_divs:
                    # 200 OK여도 예약 div가 없으면 점검/차단/에러 페이지 — 실패로 처리해 재시도
                    raise RuntimeError("빈 응답 — 예약 div 없음 (점검/차단 페이지 의심)")
                for date_str, info in _parse_divs(day_divs).items():
                    if date_str not in all_data:
                        all_data[date_str] = info
                print(f"  {tag}{year}-{month:02d}-{start_day:02d}: {len(day_divs)}일")
                success = True
                break
            except Exception as e:
                print(f"  {tag}오류 {year}-{month:02d}-{start_day:02d} (시도{attempt+1}): {e}", file=sys.stderr)
        if success:
            consecutive_failures = 0
        else:
            consecutive_failures += 1
            print(f"  {tag}{year}-{month:02d}-{start_day:02d}: 스킵")

    print(f"  {tag}수집 완료: {len(all_data)}일")
    return all_data


def crawl_reservations():
    """지도호 예약 현황 크롤링"""
    return _crawl_site(JIDO_BASE_URL, JIDO_URL, "지도호")


def crawl_gagaho():
    """가가호 예약 현황 크롤링 (SUNSANG24 플랫폼 + API 연동, 가가호 선박만 필터링)"""
    return _crawl_sunsang24(GAGAHO_BASE_URL, GAGAHO_URL, "가가호", ship_filter="가가호")


def _crawl_sunsang24(base_url, reservation_url, label, ship_filter=None):
    """SUNSANG24 플랫폼 크롤러 (카리스마호·카리스마2호·가가호 공통, fleet 페이지 구조)
    — ship_filter 지정 시 해당 선박 유닛만 파싱 (같은 날짜에 여러 배 표시).
    예약이 열리기 전엔 data-schedule_no="0"(no_data로 기록 → 오픈 시 알림 발송)."""
    session = requests.Session()
    session.verify = False
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "ko-KR,ko;q=0.9",
        "Referer": base_url,
    }
    api_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json",
        "Referer": base_url,
    }

    today = date.today()
    end_date = CRAWL_END_DATE
    end_ym = end_date.year * 100 + end_date.month

    months = []
    cur = date(today.year, today.month, 1)
    while cur <= end_date:
        months.append(cur.year * 100 + cur.month)
        m = cur.month + 1
        y = cur.year + (m - 1) // 12
        m = ((m - 1) % 12) + 1
        cur = date(y, m, 1)

    print(f"  [{label}] 총 {len(months)}개월 크롤링...")
    all_data = {}
    consecutive_failures = 0

    for ym in months:
        if consecutive_failures >= 3:
            print(f"  [{label}] 연속 3회 실패 — 사이트 다운으로 판단, 나머지 스킵", file=sys.stderr)
            break

        url = f"{reservation_url}/{ym}"
        success = False
        for attempt in range(2):
            try:
                resp = session.get(url, headers=headers, timeout=(5, 10))
                resp.encoding = "utf-8"
                soup = BeautifulSoup(resp.text, "lxml")

                # 날짜별 테이블 (fleet 페이지 — id="dYYYY-MM-DD")
                day_tables = soup.find_all("table", id=re.compile(r"^d\d{4}-\d{2}-\d{2}$"))
                if not day_tables:
                    # 200 OK여도 날짜 테이블이 없으면 점검/차단/에러 페이지 — 실패로 처리해 재시도
                    raise RuntimeError("빈 응답 — 날짜 테이블 없음 (점검/차단 페이지 의심)")
                api_count = 0
                count = 0
                for tbl in day_tables:
                    tbl_id = tbl.get("id", "")
                    date_str = tbl_id[1:].replace("-", "")

                    # 물때 추출 (날짜 테이블 수준)
                    tide_td = tbl.find("td", class_="date_info2")
                    tide = tide_td.get_text(strip=True) if tide_td else ""

                    # 선박 유닛 (같은 날짜에 여러 배 표시 — fleet 페이지)
                    for unit in tbl.find_all("table", class_=re.compile(r"ship_unit")):
                        info_td = unit.find("td", class_="ship_info")
                        title_div = info_td.find("div", class_="title") if info_td else None
                        title = title_div.get_text(strip=True) if title_div else ""
                        if ship_filter and ship_filter not in title:
                            continue  # 다른 선박 유닛

                        # 예약 버튼 — data-schedule_no: 0=미오픈, 양수=오픈
                        # 만석(예약마감)이면 버튼이 '대기하기'(btn_ship_reservation_awaiter)로 바뀜 —
                        # 접두 일치로 두 버튼 모두 잡고, 없으면 ul.reservation_detail의 data-schedule_no로 폴백
                        btn = unit.find("button", class_=re.compile(r"^btn_ship_reservation"))
                        schedule_no = btn.get("data-schedule_no", "0") if btn else "0"
                        if schedule_no in ("0", ""):
                            detail = unit.find("ul", class_="reservation_detail")
                            if detail:
                                schedule_no = detail.get("data-schedule_no", "0")

                        # 남은자리/예약마감/기상악화/점검일 등
                        remain_li = unit.find("li", class_="remain")
                        remain_text = remain_li.get_text(" ", strip=True) if remain_li else ""
                        st_span = remain_li.find("span", class_="shipping_status") if remain_li else None
                        st_code = st_span.get("data-status_code", "") if st_span else ""

                        remaining = None
                        status = "no_data"
                        if st_code in ("BAD_WEATHER", "CHECK", "CANCEL"):
                            pass  # 운항 없음 — no_data 유지 (오픈 시 알림 대상)
                        elif st_code == "END" or "예약마감" in remain_text:
                            remaining = 0
                            status = "full"
                        elif "남은자리" in remain_text:
                            nums = re.findall(r'(\d+)명', remain_text)
                            if nums:
                                try:
                                    remaining = int(nums[0])
                                    status = "available" if remaining > 0 else "full"
                                except ValueError:
                                    status = "available"

                        # 어종·낚시종류 + 예약자 이름 (오픈 일정은 service API로 조회)
                        fish = fish_type = ""
                        my_booking = False
                        companions = []
                        if schedule_no not in ("0", ""):
                            try:
                                api_url = f"https://service.sunsang24.com/v1/ship/schedule/{schedule_no}/reservation"
                                api_resp = session.get(api_url, headers=api_headers, timeout=(5, 10))
                                if api_resp.status_code == 200:
                                    api_data = api_resp.json()
                                    # 남은자리·상태 (HTML 예약마감 우선 — END 일정은 API remain이
                                    # 좌석 용량으로 나오는 경우 있음(가가호). HTML이 남은자리일 때만 API로 보정)
                                    if api_data.get("status_code") == "END" or status == "full":
                                        remaining = 0
                                        status = "full"
                                    else:
                                        rem_num = api_data.get("remain_embarkation_num")
                                        if rem_num is not None:
                                            remaining = int(rem_num)
                                            status = "available" if remaining > 0 else "full"
                                    # 어종·낚시종류
                                    fts = [x.get("name", "") for x in (api_data.get("fish_type") or []) if x.get("name")]
                                    fms = [x.get("name", "") for x in (api_data.get("fishing_method") or []) if x.get("name")]
                                    fish = ", ".join(fts)
                                    fish_type = ", ".join(fms)
                                    # 예약자 이름 (예약완료 + 입금대기 + 예약대기, 취소/취소대기 제외)
                                    res_users = api_data.get("reservation_users", {})
                                    all_names = []
                                    for category in ["end", "ready", "awaiter"]:
                                        for user in res_users.get(category, []):
                                            n = user.get("name", "")
                                            if n:
                                                all_names.append(n)
                                    my_booking = any(any(name in r for r in all_names) for name in MY_OWN_NAMES)
                                    companions = [n for n in COMPANION_NAMES if any(n in r for r in all_names)]
                                    api_count += 1
                            except Exception:
                                pass  # API 호출 실패 시 HTML 기반으로만 판단

                        # 어종·낚시종류 폴백 — API 미호출/실패 시 페이지의 li.fishspecies에서 추출
                        if not fish and not fish_type:
                            fish_li = unit.find("li", class_="fishspecies")
                            if fish_li:
                                txt = fish_li.get_text(" ", strip=True)
                                txt = re.sub(r"^어종\s*:\s*", "", txt)
                                parts = [p.strip() for p in txt.split("/") if p.strip()]
                                if parts:
                                    fish = parts[0]
                                    if len(parts) > 1:
                                        fish_type = ", ".join(parts[1:])

                        if date_str not in all_data:
                            all_data[date_str] = {
                                "date": date_str,
                                "remaining": remaining,
                                "status": status,
                                "tide": tide,
                                "my_booking": my_booking,
                                "companions": companions,
                                "fish": fish,
                                "fish_type": fish_type,
                            }
                            count += 1

                print(f"  [{label}] {ym}: {count}일 (API {api_count}건)")
                success = True
                break
            except Exception as e:
                print(f"  [{label}] 오류 {ym} (시도{attempt+1}): {e}", file=sys.stderr)

        if success:
            consecutive_failures = 0
        else:
            consecutive_failures += 1
            print(f"  [{label}] {ym}: 스킵")

    print(f"  [{label}] 수집 완료: {len(all_data)}일")
    return all_data


def crawl_charisma():
    """카리스마호 예약 현황 크롤링 (SUNSANG24 fleet 페이지 + API 연동)"""
    return _crawl_sunsang24(CHARISMA_BASE_URL, CHARISMA_URL, "카리스마호", ship_filter="카리스마호")


def crawl_charisma2():
    """카리스마2호 예약 현황 크롤링 (카리스마호와 같은 fleet 페이지, 선박 유닛 필터만 다름)"""
    return _crawl_sunsang24(CHARISMA_BASE_URL, CHARISMA_URL, "카리스마2호", ship_filter="카리스마2호")


# ─── HTML 생성 ───────────────────────────────────────────────

def _fish_badge_html(fish):
    """어종 배지 HTML — 앞의 어종 한 단어만 표시 (🐟 파랑), 전체 목록은 툴팁"""
    if not fish:
        return ""
    first = re.split(r"[,\s·]+", fish)[0]
    return f'<span class="b-fish" title="{html.escape(fish)}">🐟{html.escape(first)}</span>'


def _boat_row(cls_boat, status_cls, rem, link, my_booking=False, fish="", companions=None):
    """배 한 줄 HTML 생성 (물때는 날짜 옆에 별도 표시, 어종은 배지로 표시)
    동행자는 해당 배 줄 바로 위에 별도 라인으로 표시 — 여러 배 탭에서 어느 배와 가는지 구분되도록"""
    mine_cls  = " mine" if my_booking else ""
    star_html = '<span class="bstar">★</span>' if my_booking else ""
    comp_html = ""
    if companions:
        comp_html = (
            '<div class="bcomp">'
            + "".join(f'<span class="companion">{c}</span>' for c in companions)
            + "</div>"
        )
    return (
        comp_html +
        f'<a class="boat {cls_boat} {status_cls}{mine_cls}" href="{link}" target="_blank">'
        f'{star_html}'
        f'<span class="brem">{rem}</span>'
        f'{_fish_badge_html(fish)}'
        f'</a>'
    )


# 선박별 설정 (탭별 달력 생성에 사용)
BOATS = {
    "jido":      {"name": "지도호",    "cls": "jido",      "res_url": JIDO_URL},
    "gagaho":    {"name": "가가호",    "cls": "gagaho",    "res_url": GAGAHO_URL},
    "charisma":  {"name": "카리스마호",  "cls": "charisma",  "res_url": CHARISMA_URL},
    "charisma2": {"name": "카리스마2호", "cls": "charisma2", "res_url": CHARISMA_URL},
}


def _res_link(boat_key, year, month, day):
    """선박 예약 페이지 링크 — 선상24 플랫폼은 월별 페이지, 지도호는 일별 쿼리 파라미터"""
    res_url = BOATS[boat_key]["res_url"]
    if "sunsang24.com" in res_url:
        return f"{res_url}/{year}{month:02d}"
    return f"{res_url}&year={year}&month={month:02d}&day={day:02d}&mode=list#list"


def gen_boat_month(year, month, today, boat_datas, korean_holidays):
    """월 달력 생성 — boat_datas: [(boat_key, data), ...] 탭에 표시할 배 목록.
    카리스마 통합 탭은 [('charisma', …), ('charisma2', …)] 2개를 넘겨
    날짜 셀에 배 2줄을 위아래로 함께 표시한다 (2026-12-29 요청)."""
    mn = "1월 2월 3월 4월 5월 6월 7월 8월 9월 10월 11월 12월".split()[month - 1]
    rows = []
    for week in calendar.monthcalendar(year, month):
        cells = []
        for wd, day in enumerate(week):
            if day == 0:
                cells.append("<td></td>")
                continue
            d = date(year, month, day)
            ds = d.strftime("%Y%m%d")
            is_sat    = wd == 5
            is_sun    = wd == 6
            is_pub    = d in korean_holidays
            hname     = korean_holidays.get(d, "")

            cls = "past" if d < today else "base"
            if d == today:          cls += " today"
            if is_sat:              cls += " sat"
            if is_sun:              cls += " sun"
            if is_pub and not is_sun: cls += " hday"

            tide = ""
            any_mine = False
            companions = []
            boat_rows = []
            for boat_key, data in boat_datas:
                boat = BOATS[boat_key]
                rem = status_cls = ""
                my_booking = False
                fish = ""
                boat_comps = []
                if ds in data:
                    info = data[ds]
                    my_booking = info.get("my_booking", False)
                    fish = info.get("fish", "")
                    if d >= today:
                        st = info["status"]
                        if st == "full":
                            rem, status_cls = "마감", "full"
                        elif st == "available":
                            rem = f"{info['remaining']}명" if info["remaining"] is not None else "가능"
                            status_cls = "avail"
                        else:
                            status_cls = "empty"
                    else:
                        status_cls = "empty"
                    tide = tide or info.get("tide", "")
                    boat_comps = list(info.get("companions", []))
                    # 과거 날짜(배 줄 미표시)는 기존처럼 셀에 합산 표시 유지
                    companions.extend(boat_comps)
                else:
                    status_cls = "empty"

                if my_booking:
                    any_mine = True
                boat_rows.append(
                    _boat_row(boat["cls"], status_cls, rem,
                              _res_link(boat_key, year, month, day), my_booking, fish,
                              companions=boat_comps)
                )

            if any_mine: cls += " mine"

            tide_html      = f'<span class="tide">{tide}</span>' if tide else ""
            hname_html     = f'<span class="hname">{hname}</span>' if hname else ""
            # 오늘 이후는 배 줄마다 동행자가 따로 표시되므로 셀 공통 라인은 과거 날짜에만
            companion_html = ("".join(f'<span class="companion">{c}</span>' for c in companions)
                              if d < today else "")

            boats_html = ""
            if d >= today:
                boats_html = '<div class="boats">' + "".join(boat_rows) + '</div>'

            cells.append(
                f'<td><div class="cell {cls}" data-date="{ds}">'
                f'<div class="day-hd"><span class="num">{day}</span>{tide_html}</div>'
                f'{hname_html}{companion_html}'
                f'{boats_html}</div></td>'
            )
        rows.append(f'<tr>{"".join(cells)}</tr>')

    return (
        f'<div class="month"><div class="month-title">{year}년 {mn}</div>'
        f'<table><thead><tr>'
        f'<th>월</th><th>화</th><th>수</th><th>목</th><th>금</th>'
        f'<th class="sat">토</th><th class="sun">일</th>'
        f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
    )


def generate_html(jido_data, gagaho_data, charisma_data, charisma2_data, korean_holidays, last_run_at=None, last_changed_at=None):
    today = date.today()
    now_kst = datetime.now(KST)
    if last_run_at is None:
        last_run_at = now_kst
    if last_changed_at is None:
        last_changed_at = now_kst

    def holiday_available(data, res_url):
        result = []
        for ds, info in sorted(data.items()):
            d = date(int(ds[:4]), int(ds[4:6]), int(ds[6:8]))
            if info["status"] == "available" and is_holiday(d, korean_holidays) and d >= today:
                result.append((d, info, res_url))
        return result

    avail = {
        "jido":      holiday_available(jido_data, JIDO_URL),
        "gagaho":    holiday_available(gagaho_data, GAGAHO_URL),
        "charisma":  holiday_available(charisma_data, CHARISMA_URL),
        "charisma2": holiday_available(charisma2_data, CHARISMA_URL),
    }

    def make_alert_items(avail_list, res_url):
        items = []
        for d, info, _ in avail_list:
            hname = korean_holidays.get(d, "")
            wd    = "월화수목금토일"[d.weekday()]
            dtype = f"공휴일({hname})" if d.weekday() < 5 and hname else ""
            rem   = f"{info['remaining']}명 남음" if info["remaining"] is not None else "빈자리"
            # URL 패턴 분기: 선상24 플랫폼(카리스마호·가가호)은 월별 페이지, 지도호는 일별 쿼리 파라미터
            if "sunsang24.com" in res_url:
                link = f"{res_url}/{d.year}{d.month:02d}"
            else:
                link = f"{res_url}&year={d.year}&month={d.month:02d}&day={d.day:02d}&mode=list#list"
            dtype_html = f" [{dtype}]" if dtype else ""
            items.append(
                f'<li><a href="{link}" target="_blank">'
                f'📅 {d.month}월 {d.day}일 ({wd}){dtype_html} — {rem}</a></li>'
            )
        return "".join(items)

    # 탭 구성: 카리스마호·카리스마2호는 같은 사이트 fleet 페이지에서 함께 모니터링되므로
    # 통합 탭 하나에 묶고, 날짜 셀에 두 배를 위아래로 나란히 표시 (2026-12-29 요청)
    TABS = {
        "jido":     ["jido"],
        "gagaho":   ["gagaho"],
        "charisma": ["charisma", "charisma2"],
    }
    TAB_EMOJI = {"jido": "🟢", "gagaho": "🟠", "charisma": "🔵", "charisma2": "🟣"}
    TAB_DOT   = {
        "jido":      ("#c8f0c0", "#81c784"),
        "gagaho":    ("#ffe0b2", "#ffb74d"),
        "charisma":  ("#bbdefb", "#64b5f6"),
        "charisma2": ("#e1bee7", "#ab47bc"),
    }

    def legend_html(boat_keys):
        items = "".join(
            f'<div class="legend-item"><span class="dot" style="background:{TAB_DOT[bk][0]};border:1px solid {TAB_DOT[bk][1]}"></span>{BOATS[bk]["name"]} 예약가능</div>'
            for bk in boat_keys
        )
        return (
            f'<div class="legend">{items}'
            f'<div class="legend-item"><span class="dot" style="background:#ffcdd2;border:1px solid #ef9a9a"></span>마감</div>'
            f'<div class="legend-item"><span class="dot" style="background:#fff9c4;border:2px solid #f9a825"></span>오늘</div>'
            f'<div class="legend-item"><span class="dot" style="background:#e8eaf6;border:3px solid #1a237e"></span>내 예약</div>'
            f'<div class="legend-item"><span style="color:#0277bd;font-weight:bold">🐟 어종</span></div>'
            f'<div class="legend-item">📝 더블클릭·길게누르기 = 메모</div>'
            f'</div>'
        )

    boat_data = {
        "jido":      jido_data,
        "gagaho":    gagaho_data,
        "charisma":  charisma_data,
        "charisma2": charisma2_data,
    }
    boat_months = {key: [] for key in TABS}
    cur = date(today.year, today.month, 1)
    while cur <= CRAWL_END_DATE:
        for key, boat_keys in TABS.items():
            boat_months[key].append(gen_boat_month(
                cur.year, cur.month, today,
                [(bk, boat_data[bk]) for bk in boat_keys],
                korean_holidays))
        m = cur.month + 1
        y = cur.year + (m - 1) // 12
        m = ((m - 1) % 12) + 1
        cur = date(y, m, 1)

    tab_blocks = []
    for key, boat_keys in TABS.items():
        alert_html = ""
        for bk in boat_keys:
            if avail[bk]:
                alert_html += (
                    f'<div class="alert alert-{bk}">'
                    f'<h3>{TAB_EMOJI[bk]} {BOATS[bk]["name"]} 휴일·주말 빈자리</h3>'
                    f'<ul>{make_alert_items(avail[bk], BOATS[bk]["res_url"])}</ul></div>'
                )
        active = " active" if key == "jido" else ""
        tab_blocks.append(
            f'<div id="tab-{key}" class="tab-content{active}">'
            f'{alert_html}'
            f'{legend_html(boat_keys)}'
            f'<div class="months">{"".join(boat_months[key])}</div>'
            f'</div><!-- end tab-{key} -->'
        )
    tabs_html = "".join(tab_blocks)

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta http-equiv="refresh" content="1800">
<title>🎣 낚시 예약 현황 — 지도호·가가호·카리스마호·카리스마2호</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:'Malgun Gothic',AppleGothic,sans-serif;background:#eef4eb;padding:12px;color:#333}}
h1{{text-align:center;color:#1a5e0e;font-size:1.5em;margin:10px 0 4px}}
.subtitle{{text-align:center;font-size:.85em;color:#555;margin-bottom:12px}}
.subtitle a{{color:#1a5e0e;text-decoration:none;margin:0 4px}}
.tabs{{display:flex;justify-content:center;gap:0;max-width:600px;margin:0 auto 8px}}
.tab-btn{{padding:8px 20px;border:2px solid #ccc;background:#f5f5f5;cursor:pointer;font-size:.9em;font-weight:bold;transition:all .2s;border-radius:8px 8px 0 0;margin:0 2px;color:#666}}
.tab-btn.active{{background:#1a5e0e;color:#fff;border-color:#1a5e0e}}
.tab-btn.gagaho-tab.active{{background:#e65100;border-color:#e65100}}
.tab-btn.charisma-tab.active{{background:#0d47a1;border-color:#0d47a1}}
.tab-content{{display:none}}
.tab-content.active{{display:block}}
.alert{{border-radius:8px;padding:12px 16px;margin:0 auto 10px;max-width:1200px}}
.alert-jido{{background:#f1f8e9;border:2px solid #558b2f}}
.alert-gagaho{{background:#fff3e0;border:2px solid #e65100}}
.alert-charisma{{background:#e3f2fd;border:2px solid #1565c0}}
.alert-charisma2{{background:#f3e5f5;border:2px solid #6a1b9a}}
.alert h3{{margin-bottom:8px;font-size:1em}}
.alert-jido h3{{color:#33691e}}
.alert-gagaho h3{{color:#bf360c}}
.alert-charisma h3{{color:#0d47a1}}
.alert-charisma2 h3{{color:#4a148c}}
.alert ul{{list-style:none}}
.alert li{{padding:3px 0;font-size:.9em}}
.alert a{{color:#bf360c;font-weight:bold;text-decoration:none}}
.alert a:hover{{text-decoration:underline}}
.months{{display:flex;flex-wrap:wrap;gap:14px;justify-content:center;max-width:1200px;margin:0 auto}}
.month{{background:white;border-radius:10px;padding:14px;box-shadow:0 2px 8px rgba(0,0,0,.1);flex:1;min-width:400px;max-width:520px}}
.month-title{{text-align:center;font-weight:bold;color:#1a5e0e;font-size:1.05em;margin-bottom:10px}}
table{{width:100%;border-collapse:collapse;table-layout:fixed}}
th{{padding:5px 2px;text-align:center;font-size:.78em;color:#666;font-weight:normal}}
th.sat{{color:#1565c0}} th.sun{{color:#b71c1c}}
td{{padding:2px;height:auto;min-height:68px;vertical-align:top}}
.cell{{min-height:66px;border-radius:5px;padding:3px 2px;display:flex;flex-direction:column;align-items:center;cursor:default;transition:filter .15s}}
.cell:hover{{filter:brightness(.95)}}
.day-hd{{display:flex;align-items:baseline;justify-content:center;gap:2px;width:100%}}
.num{{font-weight:bold;font-size:.88em;line-height:1.3}}
.tide{{font-size:.58em;color:#888}}
.hname{{font-size:.58em;color:#c62828;line-height:1.1;margin-top:1px;text-align:center}}
.past{{background:#f5f5f5}} .past .num{{color:#bbb}}
.base{{background:#fafafa}} .base .num{{color:#555}}
.today{{background:#fff9c4!important;border:2px solid #f9a825!important}}
.today .num{{color:#e65100!important;font-size:1em}}
.mine{{background:#e8eaf6!important;border:3px solid #1a237e!important}}
.mine .num{{color:#1a237e!important}}
.mybadge{{font-size:.6em;background:#3949ab;color:#fff;border-radius:3px;padding:1px 3px;margin-top:2px;font-weight:bold;line-height:1.4}}
.boat.mine{{border:3px solid #1a237e!important;font-weight:bold}}
.companion{{font-size:.6em;background:#f57c00;color:#fff;border-radius:3px;padding:1px 3px;margin-top:1px;line-height:1.4}}
.bcomp{{display:flex;flex-wrap:wrap;gap:2px;justify-content:flex-start}}
.sat .num{{color:#1565c0}}
.sun .num{{color:#b71c1c!important}}
.hday .num{{color:#b71c1c!important}}
.boats{{width:100%;display:flex;flex-direction:column;gap:2px;margin-top:3px}}
.boat{{display:flex;align-items:center;gap:3px;padding:2px 4px;border-radius:3px;font-size:.68em;text-decoration:none;cursor:pointer;transition:filter .15s;flex-wrap:wrap}}
.boat:hover{{filter:brightness(.88)}}
.bstar{{font-weight:bold;color:#3949ab;margin-right:1px;flex:0 0 auto}}
.brem{{font-weight:bold;flex:0 0 auto}}
.b-fish{{color:#0277bd;font-size:.7em;font-weight:bold;line-height:1.25;flex:0 0 100%;white-space:normal;text-align:left}}
.jido.avail{{background:#c8f0c0;color:#1b5e20}}
.jido.full{{background:#ffcdd2;color:#b71c1c}}
.jido.empty{{background:#f0f0f0;color:#aaa}}
.gagaho.avail{{background:#ffe0b2;color:#e65100}}
.gagaho.full{{background:#ffcdd2;color:#b71c1c}}
.gagaho.empty{{background:#f0f0f0;color:#aaa}}
.charisma.avail{{background:#bbdefb;color:#0d47a1}}
.charisma.full{{background:#ffcdd2;color:#b71c1c}}
.charisma.empty{{background:#f0f0f0;color:#aaa}}
.charisma2.avail{{background:#e1bee7;color:#4a148c}}
.charisma2.full{{background:#ffcdd2;color:#b71c1c}}
.charisma2.empty{{background:#f0f0f0;color:#aaa}}
.legend{{display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin:0 auto 14px;max-width:900px}}
.legend-item{{display:flex;align-items:center;gap:4px;font-size:.78em}}
.dot{{width:12px;height:12px;border-radius:3px;display:inline-block}}
.foot{{text-align:center;color:#999;font-size:.78em;margin-top:14px;padding-bottom:8px}}
.note{{font-size:.6em;background:#e3f2fd;color:#0d47a1;border-radius:3px;padding:1px 3px;margin-top:1px;line-height:1.4;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.note-overlay{{position:fixed;top:0;left:0;width:100%;height:100%;background:rgba(0,0,0,.5);z-index:1000;display:flex;align-items:center;justify-content:center}}
.note-modal{{background:white;border-radius:10px;padding:20px;width:90%;max-width:400px;box-shadow:0 4px 20px rgba(0,0,0,.3)}}
.note-modal h3{{color:#1a5e0e;margin-bottom:12px;font-size:1em}}
.note-modal textarea{{width:100%;height:100px;border:1px solid #ccc;border-radius:5px;padding:8px;font-size:.9em;font-family:inherit;resize:vertical;box-sizing:border-box}}
.note-buttons{{display:flex;gap:8px;margin-top:12px;justify-content:flex-end}}
.note-buttons button{{padding:6px 16px;border:none;border-radius:5px;cursor:pointer;font-size:.9em}}
.btn-save{{background:#1a5e0e;color:white}}.btn-delete{{background:#c62828;color:white}}.btn-cancel{{background:#eee;color:#333}}
@media(max-width:480px){{.month{{min-width:100%;max-width:100%}}}}
</style>
</head>
<body>
<h1>🎣 낚시 예약 현황 — 지도호·가가호·카리스마호·카리스마2호</h1>
<p class="subtitle">
  <a href="{JIDO_URL}" target="_blank">지도호 예약 페이지 ↗</a>
  &nbsp;|&nbsp;
  <a href="{GAGAHO_URL}" target="_blank">가가호 예약 페이지 ↗</a>
  &nbsp;|&nbsp;
  <a href="{CHARISMA_URL}" target="_blank">카리스마호·카리스마2호 예약 페이지 ↗</a>
</p>
<div class="tabs">
  <button class="tab-btn jido-tab active" onclick="switchTab('jido')">🟢 지도호</button>
  <button class="tab-btn gagaho-tab" onclick="switchTab('gagaho')">🟠 가가호</button>
  <button class="tab-btn charisma-tab" onclick="switchTab('charisma')">🔵 카리스마 1·2호</button>
</div>
{tabs_html}
<p class="foot">
  🤖 마지막 자동실행: {last_run_at.strftime("%Y년 %m월 %d일 %H:%M")} KST
  &nbsp;|&nbsp;
  📊 데이터 변경: {last_changed_at.strftime("%Y년 %m월 %d일 %H:%M")} KST
  &nbsp;|&nbsp; 1시간마다 자동 갱신 · 30분마다 페이지 새로고침
  <br><a href="https://github.com/rainysea23/fishing/actions" target="_blank" style="color:#aaa;font-size:.9em">GitHub Actions 실행 이력 보기 ↗</a>
</p>
<script>
function switchTab(tab){{
  document.querySelectorAll('.tab-btn').forEach(function(b){{b.classList.remove('active');}});
  document.querySelectorAll('.tab-content').forEach(function(c){{c.classList.remove('active');}});
  document.querySelector('.tab-btn.'+tab+'-tab').classList.add('active');
  document.getElementById('tab-'+tab).classList.add('active');
}}
(function(){{
  var P='jido_note_';
  function label(ds){{return ds.slice(0,4)+'년 '+parseInt(ds.slice(4,6))+'월 '+parseInt(ds.slice(6,8))+'일';}}
  function updateNote(cell,note){{
    var el=cell.querySelector('.note');
    if(note){{if(!el){{el=document.createElement('span');el.className='note';cell.appendChild(el);}}el.textContent=note;}}
    else{{if(el)el.remove();}}
  }}
  function showModal(ds,cell){{
    var key=P+ds,current=localStorage.getItem(key)||'';
    var ov=document.createElement('div');ov.className='note-overlay';
    var mo=document.createElement('div');mo.className='note-modal';
    mo.innerHTML='<h3>📝 메모 — '+label(ds)+'</h3>'
      +'<textarea id="ni" placeholder="메모를 입력하세요..."></textarea>'
      +'<div class="note-buttons">'
      +'<button class="btn-cancel">취소</button>'
      +'<button class="btn-delete">삭제</button>'
      +'<button class="btn-save">저장</button>'
      +'</div>';
    ov.appendChild(mo);document.body.appendChild(ov);
    var ta=mo.querySelector('#ni');ta.value=current;ta.focus();
    var close=function(){{document.body.removeChild(ov);}};
    mo.querySelector('.btn-save').onclick=function(){{
      var v=ta.value.trim();
      if(v)localStorage.setItem(key,v);else localStorage.removeItem(key);
      updateNote(cell,v);close();
    }};
    mo.querySelector('.btn-delete').onclick=function(){{localStorage.removeItem(key);updateNote(cell,'');close();}};
    mo.querySelector('.btn-cancel').onclick=close;
    ov.addEventListener('click',function(e){{if(e.target===ov)close();}});
  }}
  document.querySelectorAll('div.cell[data-date]').forEach(function(cell){{
    var ds=cell.dataset.date;
    var note=localStorage.getItem(P+ds);
    if(note)updateNote(cell,note);
    // PC: 더블클릭
    cell.addEventListener('dblclick',function(e){{
      e.preventDefault();
      showModal(ds,cell);
    }});
    // 모바일: 길게 누르기 (0.6초)
    var t=null;
    cell.addEventListener('touchstart',function(e){{
      t=setTimeout(function(){{t=null;showModal(ds,cell);}},600);
    }},{{passive:true}});
    cell.addEventListener('touchend',function(){{if(t){{clearTimeout(t);t=null;}}}});
    cell.addEventListener('touchmove',function(){{if(t){{clearTimeout(t);t=null;}}}});
    cell.addEventListener('contextmenu',function(e){{e.preventDefault();}});
  }});
}})();
</script>
</body>
</html>"""


# ─── 텔레그램 ────────────────────────────────────────────────

def _load_alert_state():
    """알람 발송 이력 로드 (.alert_state.json — git 무시, VM에서는 reset --hard에도 유지)"""
    try:
        with open(ALERT_STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_alert_state(state):
    try:
        with open(ALERT_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
    except Exception:
        pass


def _parse_iso(s):
    """ISO 문자열 → KST datetime, 파싱 실패 시 과거(정리 대상)"""
    try:
        t = datetime.fromisoformat(s)
        if t.tzinfo is None:
            t = t.replace(tzinfo=KST)
        return t
    except Exception:
        return datetime(1970, 1, 1, tzinfo=KST)


def _alert_deduped(key, state):
    """key 알람이 ALERT_DEDUPE_HOURS 시간 내 발송된 적 있으면 True"""
    last = state.get(key, "")
    try:
        if (datetime.now(KST) - _parse_iso(last)).total_seconds() < ALERT_DEDUPE_HOURS * 3600:
            return True
    except Exception:
        pass
    return False


def send_telegram(message):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("텔레그램 미설정 — 알림 생략")
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        r = requests.post(
            url,
            json={"chat_id": TELEGRAM_CHAT_ID, "text": message, "parse_mode": "HTML"},
            timeout=10,
        )
        r.raise_for_status()
        print("Telegram 전송 완료!")
        return True
    except Exception as e:
        print(f"Telegram 오류: {e}", file=sys.stderr)
        return False


def notify_changes(new_data, old_data, korean_holidays, label="지도호", res_url=None):
    """이전 데이터와 비교해 변경된 휴일 날짜만 알림"""
    if res_url is None:
        res_url = JIDO_URL
    today = date.today()
    alerts = []

    for ds, new_info in sorted(new_data.items()):
        d = date(int(ds[:4]), int(ds[4:6]), int(ds[6:8]))
        if d < today or not is_holiday(d, korean_holidays):
            continue

        old_info      = old_data.get(ds, {})
        old_status    = old_info.get("status", "no_data")
        old_remaining = old_info.get("remaining")
        new_status    = new_info["status"]
        new_remaining = new_info.get("remaining")

        hname   = korean_holidays.get(d, "")
        wd      = "월화수목금토일"[d.weekday()]
        dtype   = "토요일" if d.weekday() == 5 else ("일요일" if d.weekday() == 6 else f"공휴일({hname})")
        rem_str = f"{new_remaining}명" if new_remaining is not None else "빈자리"

        if old_status == "full" and new_status == "available":
            alerts.append((f"{ds}|{label}|new_seat|{new_remaining}",
                           f"🆕 {d.year}/{d.month}/{d.day}({wd}) [{dtype}] 빈자리 생겼습니다! {rem_str}"))

        elif old_status == "available" and new_status == "available":
            if old_remaining is not None and new_remaining is not None:
                if new_remaining > old_remaining:
                    alerts.append((f"{ds}|{label}|change|{old_remaining}>{new_remaining}",
                                   f"📈 {d.year}/{d.month}/{d.day}({wd}) [{dtype}] {old_remaining}명→{new_remaining}명으로 증가"))
                elif new_remaining < old_remaining:
                    alerts.append((f"{ds}|{label}|change|{old_remaining}>{new_remaining}",
                                   f"📉 {d.year}/{d.month}/{d.day}({wd}) [{dtype}] {old_remaining}명→{new_remaining}명으로 감소"))

        elif old_status == "no_data" and new_status == "available":
            alerts.append((f"{ds}|{label}|open|{new_remaining}",
                           f"📅 {d.year}/{d.month}/{d.day}({wd}) [{dtype}] 예약 오픈! {rem_str}"))

    if alerts:
        # 중복 방지: 최근 ALERT_DEDUPE_HOURS 시간 내 같은 알람은 억제
        state = _load_alert_state()
        now = datetime.now(KST)
        cutoff = now - timedelta(hours=max(24, ALERT_DEDUPE_HOURS * 2))
        state = {k: v for k, v in state.items() if _parse_iso(v) >= cutoff}
        fresh = []
        suppressed = 0
        for key, text in alerts:
            if _alert_deduped(key, state):
                suppressed += 1
                continue
            state[key] = now.isoformat()
            fresh.append(text)
        if fresh:
            _save_alert_state(state)
            msg = (
                f"🎣 <b>{label} 빈자리 변경 알림</b>\n\n"
                + "\n".join(fresh)
                + f"\n\n<a href='{res_url}'>👉 예약하러 가기</a>"
            )
            send_telegram(msg)
            print(f"[{label}] 변경 알림 {len(fresh)}건 전송")
        else:
            print(f"[{label}] 동일 알람 {suppressed}건 억제 (최근 {ALERT_DEDUPE_HOURS}시간 내 발송 이력)")
    else:
        print(f"[{label}] 변경 없음 - 알림 생략")


# ─── 메인 ────────────────────────────────────────────────────

def main():
    # 이전 데이터 로드
    old_data_json      = {}
    old_jido           = {}
    old_gagaho         = {}
    old_charisma       = {}
    old_charisma2      = {}
    if os.path.exists("data.json"):
        try:
            with open("data.json", encoding="utf-8") as f:
                old_data_json = json.load(f)
                old_jido = old_data_json.get("reservations", {})
                old_gagaho = old_data_json.get("gagaho_reservations", {})
                old_charisma = old_data_json.get("charisma_reservations", {})
                old_charisma2 = old_data_json.get("charisma2_reservations", {})
        except Exception:
            pass

    if os.environ.get("SKIP_JIDO") == "1":
        # 해외 IP(Actions)는 지도호 사이트가 한국과 다른(오래된) 데이터를 주므로
        # 기존 데이터를 유지하고 크롤링을 건너뜀 — 지도호는 한국 IP(PC/VM)만 수집
        print("=== 지도호 크롤링 스킵 (SKIP_JIDO=1 — 기존 데이터 유지) ===")
        jido_data = dict(old_jido)
    else:
        print("=== 지도호 크롤링 ===")
        jido_data = crawl_reservations()
    print("=== 가가호 크롤링 ===")
    gagaho_data = crawl_gagaho()
    print("=== 카리스마호 크롤링 ===")
    charisma_data = crawl_charisma()
    print("=== 카리스마2호 크롤링 ===")
    charisma2_data = crawl_charisma2()

    # 빈/불완전 크롤링 가드 — 기존 데이터가 있는데 새 결과가 크게 줄었으면 기존 데이터 유지
    # (사이트 점검·차단으로 빈 응답이 와도 정상 페이지를 빈 데이터로 덮어쓰지 않도록)
    for label, new_data, old_data in [
        ("지도호", jido_data, old_jido),
        ("가가호", gagaho_data, old_gagaho),
        ("카리스마호", charisma_data, old_charisma),
        ("카리스마2호", charisma2_data, old_charisma2),
    ]:
        if old_data and len(new_data) < len(old_data) // 2:
            print(f"  [{label}] 크롤링 결과 비정상 ({len(new_data)}일) — 기존 데이터({len(old_data)}일) 유지",
                  file=sys.stderr)
            # 새로 수집한 날짜가 우선, 수집 못한 날짜만 기존 데이터로 채움
            for k, v in old_data.items():
                new_data.setdefault(k, v)

    # 수동 지정 병합 (API 인증 불가 대응)
    def merge_manual(data, manual):
        for ds, m in manual.items():
            if ds in data:
                if "my_booking" in m:
                    data[ds]["my_booking"] = m["my_booking"]
                if "companions" in m:
                    data[ds]["companions"] = m["companions"]
            else:
                data[ds] = {
                    "date": ds, "remaining": None, "status": "no_data",
                    "tide": "", "my_booking": m.get("my_booking", False),
                    "companions": m.get("companions", []),
                    "_manual": True,
                }

    merge_manual(charisma_data, CHARISMA_MANUAL)
    merge_manual(charisma2_data, CHARISMA2_MANUAL)

    kr_holidays = get_korean_holidays()
    now_kst = datetime.now(KST)

    changed = (jido_data != old_jido or gagaho_data != old_gagaho
               or charisma_data != old_charisma or charisma2_data != old_charisma2)
    if changed or not old_data_json.get("last_changed_at"):
        last_changed_at = now_kst
    else:
        try:
            last_changed_at = datetime.fromisoformat(old_data_json["last_changed_at"])
            if last_changed_at.tzinfo is None:
                last_changed_at = last_changed_at.replace(tzinfo=KST)
        except Exception:
            last_changed_at = now_kst

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(
            {
                "last_run_at":            now_kst.isoformat(),
                "last_changed_at":        last_changed_at.isoformat(),
                "updated_at":             now_kst.isoformat(),
                "reservations":           jido_data,
                "gagaho_reservations":    gagaho_data,
                "charisma_reservations":  charisma_data,
                "charisma2_reservations": charisma2_data,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    html = generate_html(jido_data, gagaho_data, charisma_data, charisma2_data, kr_holidays,
                         last_run_at=now_kst, last_changed_at=last_changed_at)
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)
    print("index.html 생성 완료")

    notify_changes(jido_data, old_jido, kr_holidays, label="지도호", res_url=JIDO_URL)
    notify_changes(gagaho_data, old_gagaho, kr_holidays, label="가가호", res_url=GAGAHO_URL)
    notify_changes(charisma_data, old_charisma, kr_holidays, label="카리스마호", res_url=CHARISMA_URL)
    notify_changes(charisma2_data, old_charisma2, kr_holidays, label="카리스마2호", res_url=CHARISMA_URL)


if __name__ == "__main__":
    main()
