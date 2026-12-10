#!/usr/bin/env python3
"""產生 data/quotes.json：上市、上櫃股票與 ETF 的最新行情。

1. 代碼清單與前一交易日收盤：證交所、櫃買中心 OpenAPI（每日更新）
2. 當日行情：證交所 MIS 即時系統批次查詢（盤中為最新成交，收盤後為當日收盤），
   含開盤、最高、最低、成交量、昨收、漲跌停。

輸出格式：
{"updated": "...", "q": {"2330": [名稱, 價格, 漲跌, 市場, 開, 高, 低, 量(張), 日期YYYYMMDD, 時間HH:MM:SS, 昨收], ...}}
只用標準函式庫，供 GitHub Actions 執行。
"""
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

TWSE = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TPEX = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"
TWSE_HOLIDAY = "https://openapi.twse.com.tw/v1/holidaySchedule/holidaySchedule"
TWSE_PUNISH = "https://openapi.twse.com.tw/v1/announcement/punish"
TWSE_NOTICE = "https://openapi.twse.com.tw/v1/announcement/notice"
TWSE_STOP_MARGIN = "https://openapi.twse.com.tw/v1/exchangeReport/BFI84U"
TWSE_STOP_DT = "https://openapi.twse.com.tw/v1/exchangeReport/TWTBAU1"
TWSE_EXDIV = "https://openapi.twse.com.tw/v1/exchangeReport/TWT48U_ALL"
TWSE_BWIBBU = "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"
TWSE_LIMITS = "https://openapi.twse.com.tw/v1/exchangeReport/TWT84U"
TWSE_NOLIMIT = "https://openapi.twse.com.tw/v1/exchangeReport/TWT88U"
TWSE_FUND_MASTER = "https://openapi.twse.com.tw/v1/opendata/t187ap47_L"
TPEX_PERATIO = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis"
TPEX_PUNISH = "https://www.tpex.org.tw/openapi/v1/tpex_disposal_information"
TPEX_NOTICE = "https://www.tpex.org.tw/openapi/v1/tpex_trading_warning_information"
TPEX_STOP_MARGIN = "https://www.tpex.org.tw/openapi/v1/tpex_margin_trading_term"
TPEX_STOP_DT = "https://www.tpex.org.tw/openapi/v1/tpex_intraday_trading_pre"
TPEX_EXDIV = "https://www.tpex.org.tw/openapi/v1/tpex_exright_prepost"
TPEX_NOLIMIT = "https://www.tpex.org.tw/openapi/v1/tpex_ipo_no_limit"
MIS_HOME = "https://mis.twse.com.tw/stock/index.jsp"
MIS_API = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
MIS_ETF = "https://mis.twse.com.tw/stock/data/all_etf.txt"
SITCA_NAV = "https://www.sitca.org.tw/ROC/Industry/IN2106.aspx?pid=IN2213_02"
TAIFEX_SSF = "https://openapi.taifex.com.tw/v1/SingleStockFuturesMargining"
TAIFEX_ETF_FUT = "https://openapi.taifex.com.tw/v1/SingleStockFuturesETFMargining"
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "quotes.json")
META_OUT = os.path.join(os.path.dirname(__file__), "..", "data", "meta.json")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
TW = timezone(timedelta(hours=8))

opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def get(url, referer=None):
    headers = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
    if referer:
        headers["Referer"] = referer
    with opener.open(urllib.request.Request(url, headers=headers), timeout=60) as r:
        return r.read().decode("utf-8-sig")


def num(v):
    try:
        n = float(str(v).replace(",", "").strip())
        return n if n == n else None
    except (TypeError, ValueError):
        return None


def roc_to_ymd(s):
    """'1151009' -> '20261009'"""
    s = str(s or "").strip()
    if len(s) == 7 and s.isdigit():
        return f"{int(s[:3]) + 1911}{s[3:]}"
    return s if len(s) == 8 and s.isdigit() else ""


def load_daily():
    q, errors = {}, []
    try:
        for x in json.loads(get(TWSE)):
            code, p = (x.get("Code") or "").strip(), num(x.get("ClosingPrice"))
            if code and p:
                vol = num(x.get("TradeVolume"))
                q[code] = [x.get("Name", "").strip(), p, num(x.get("Change")) or 0, "tse",
                           num(x.get("OpeningPrice")), num(x.get("HighestPrice")), num(x.get("LowestPrice")),
                           round(vol / 1000) if vol else None, roc_to_ymd(x.get("Date")), "", None]
    except Exception as e:  # noqa: BLE001
        errors.append(f"TWSE daily: {e}")
    try:
        for x in json.loads(get(TPEX)):
            code, p = (x.get("SecuritiesCompanyCode") or "").strip(), num(x.get("Close"))
            if code and p and code not in q:
                vol = num(x.get("TradingShares"))
                q[code] = [(x.get("CompanyName") or "").strip(), p, num(x.get("Change")) or 0, "otc",
                           num(x.get("Open")), num(x.get("High")), num(x.get("Low")),
                           round(vol / 1000) if vol else None, roc_to_ymd(x.get("Date")), "", None]
    except Exception as e:  # noqa: BLE001
        errors.append(f"TPEx daily: {e}")
    for c, v in q.items():
        v[10] = round(v[1] - v[2], 4) if v[1] is not None else None
    return q, errors


def first(s):
    return num(str(s or "").split("_")[0])


def apply_mis(q):
    """以 MIS 批次查詢覆蓋當日行情。回傳成功筆數。"""
    try:
        get(MIS_HOME)  # 取得 session cookie
    except Exception as e:  # noqa: BLE001
        print(f"MIS home: {e}", file=sys.stderr)
    keys = [f"{v[3]}_{c}.tw" for c, v in q.items()]
    ok = 0
    for i in range(0, len(keys), 60):
        chunk = keys[i:i + 60]
        url = f"{MIS_API}?ex_ch={urllib.parse.quote('|'.join(chunk), safe='|_.')}&json=1&delay=0&_={int(time.time() * 1000)}"
        try:
            data = json.loads(get(url, referer=MIS_HOME))
        except Exception as e:  # noqa: BLE001
            print(f"MIS chunk {i}: {e}", file=sys.stderr)
            time.sleep(1)
            continue
        for it in data.get("msgArray", []):
            code = (it.get("c") or "").strip()
            if code not in q:
                continue
            prev = num(it.get("y"))
            tr = it.get("trade") or {}
            last = num(it.get("z")) or num(tr.get("z")) or first(it.get("b")) or first(it.get("a"))
            if not last and not prev:
                continue
            price = last or prev
            v = q[code]
            v[0] = (it.get("n") or v[0]).strip()
            v[1] = price
            v[2] = round(price - prev, 4) if prev else v[2]
            v[4], v[5], v[6] = num(it.get("o")), num(it.get("h")), num(it.get("l"))
            v[7] = int(num(it.get("v")) or 0) or None
            v[8] = (it.get("d") or v[8] or "").strip()
            v[9] = (it.get("t") or tr.get("t") or "").strip()
            v[10] = prev
            ok += 1
        time.sleep(0.4)
    return ok


def fetch_json(url, label):
    try:
        data = json.loads(get(url))
        return data if isinstance(data, list) else []
    except Exception as e:  # noqa: BLE001
        print(f"TWSE {label}: {e}", file=sys.stderr)
        return []


def build_meta(q):
    """從證交所 OpenAPI 彙整休市日與個股輔助資訊（處置／注意、停資停券、當沖暫停、除權息、PE/殖利率/PB、官方漲跌停）。"""
    holidays = set()
    for row in fetch_json(TWSE_HOLIDAY, "holiday"):
        name = (row.get("Name") or "").strip()
        ymd = roc_to_ymd(row.get("Date"))
        if ymd and "開始交易" not in name and "最後交易" not in name:
            holidays.add(ymd)

    m = {}
    def entry(code):
        return m.setdefault(code, {})

    for row in fetch_json(TWSE_BWIBBU, "bwibbu"):
        code = (row.get("Code") or "").strip()
        if code not in q:
            continue
        pe, dy, pb = num(row.get("PEratio")), num(row.get("DividendYield")), num(row.get("PBratio"))
        if pe is not None or dy is not None or pb is not None:
            e = entry(code)
            if pe is not None:
                e["pe"] = round(pe, 2)
            if dy is not None:
                e["dy"] = round(dy, 2)
            if pb is not None:
                e["pb"] = round(pb, 2)

    for row in fetch_json(TWSE_LIMITS, "twt84u"):
        code = (row.get("Code") or "").strip()
        if code not in q:
            continue
        hi, lo = num(row.get("TodayLimitUp")), num(row.get("TodayLimitDown"))
        if hi and lo:
            e = entry(code)
            e["hi"] = hi
            e["lo"] = lo

    for row in fetch_json(TWSE_NOLIMIT, "twt88u"):
        code = (row.get("SecurCode") or "").strip()
        if code not in q:
            continue
        s, e_d = roc_to_ymd(row.get("1stTradingDate")), roc_to_ymd(row.get("5thTradingDate"))
        if s and e_d:
            entry(code)["noLimit"] = [s, e_d]

    for row in fetch_json(TWSE_PUNISH, "punish"):
        code = (row.get("Code") or "").strip()
        if code not in q:
            continue
        period = (row.get("DispositionPeriod") or "").strip()
        entry(code)["punish"] = period or "處置中"

    for row in fetch_json(TWSE_NOTICE, "notice"):
        code = (row.get("Code") or "").strip()
        if code in q:
            entry(code)["notice"] = True

    for row in fetch_json(TWSE_STOP_MARGIN, "bfi84u"):
        code = (row.get("Code") or "").strip()
        if code not in q:
            continue
        s, e_d = roc_to_ymd(row.get("StartDate")), roc_to_ymd(row.get("EndDate"))
        reason = (row.get("Reason") or "").strip()
        if s and e_d:
            entry(code)["stopMargin"] = [s, e_d, reason]

    for row in fetch_json(TWSE_STOP_DT, "twtbau1"):
        code = (row.get("Code") or "").strip()
        if code not in q:
            continue
        s, e_d = roc_to_ymd(row.get("StartDate")), roc_to_ymd(row.get("EndDate"))
        reason = (row.get("Reason") or "").strip()
        if s and e_d:
            entry(code)["stopDtSell"] = [s, e_d, reason]

    today_ymd = datetime.now(TW).strftime("%Y%m%d")

    for row in fetch_json(TWSE_EXDIV, "twt48u"):
        code = (row.get("Code") or "").strip()
        if code not in q:
            continue
        ymd = roc_to_ymd(row.get("Date"))
        kind = (row.get("Exdividend") or "").strip().lstrip("除")
        cash = num(row.get("CashDividend"))
        if ymd and ymd >= today_ymd:
            entry(code)["exDiv"] = [ymd, kind, round(cash, 4) if cash is not None else None]

    # ── 櫃買中心（上櫃 OTC）OpenAPI ──
    for row in fetch_json(TPEX_PERATIO, "tpex_peratio"):
        code = (row.get("SecuritiesCompanyCode") or "").strip()
        if code not in q:
            continue
        pe, dy, pb = num(row.get("PriceEarningRatio")), num(row.get("YieldRatio")), num(row.get("PriceBookRatio"))
        if pe is not None or dy is not None or pb is not None:
            e = entry(code)
            if pe is not None:
                e["pe"] = round(pe, 2)
            if dy is not None:
                e["dy"] = round(dy, 2)
            if pb is not None:
                e["pb"] = round(pb, 2)

    for row in fetch_json(TPEX_PUNISH, "tpex_punish"):
        code = (row.get("SecuritiesCompanyCode") or "").strip()
        if code not in q:
            continue
        raw_p = (row.get("DispositionPeriod") or "").strip()
        if "~" in raw_p:
            parts = [p.strip() for p in raw_p.split("~", 1)]
            fmt = lambda d: f"{d[:3]}/{d[3:5]}/{d[5:]}" if len(d) == 7 and d.isdigit() else d
            period = f"{fmt(parts[0])}～{fmt(parts[1])}"
        else:
            period = raw_p
        entry(code)["punish"] = period or "處置中"

    for row in fetch_json(TPEX_NOTICE, "tpex_notice"):
        code = (row.get("SecuritiesCompanyCode") or "").strip()
        if code in q:
            entry(code)["notice"] = True

    for row in fetch_json(TPEX_STOP_MARGIN, "tpex_stop_margin"):
        code = (row.get("SecuritiesCompanyCode") or "").strip()
        if code not in q:
            continue
        s = roc_to_ymd(row.get("ShortSaleSuspensionStartDate"))
        e_d = roc_to_ymd(row.get("ShortSaleSuspensionEndDate"))
        reason = (row.get("Reason") or "").strip() or "暫停融券"
        if s and e_d:
            entry(code)["stopMargin"] = [s, e_d, reason]

    for row in fetch_json(TPEX_STOP_DT, "tpex_stop_dt"):
        code = (row.get("SecuritiesCompanyCode") or "").strip()
        if code not in q:
            continue
        s = roc_to_ymd(row.get("FirstDayToSuspendSellThenBuy"))
        e_d = roc_to_ymd(row.get("DayOfReinstatingSellThenBuy"))
        reason = (row.get("Reason") or "").strip()
        if s and e_d:
            entry(code)["stopDtSell"] = [s, e_d, reason]

    for row in fetch_json(TPEX_EXDIV, "tpex_exdiv"):
        code = (row.get("SecuritiesCompanyCode") or "").strip()
        if code not in q:
            continue
        ymd = roc_to_ymd(row.get("ExRrightsExDividendDate"))
        kind = (row.get("ExRrightsExDividend") or "").strip().lstrip("除")
        cash = num(row.get("CashDividend"))
        if ymd and ymd >= today_ymd:
            entry(code)["exDiv"] = [ymd, kind, round(cash, 4) if cash is not None else None]

    for row in fetch_json(TPEX_NOLIMIT, "tpex_nolimit"):
        code = (row.get("SecuritiesCompanyCode") or "").strip()
        if code not in q:
            continue
        s = roc_to_ymd(row.get("StartDateForStabilizationOperation"))
        e_d = roc_to_ymd(row.get("EndDateForStabilizationOperation"))
        alt = roc_to_ymd(row.get("UnderwritingPrice"))
        if s and e_d == s and alt and alt > s:
            e_d = alt
        if s and e_d:
            entry(code)["noLimit"] = [s, e_d]

    # ── ETF 收盤／預估淨值（先抓證交所 all_etf.txt 涵蓋全市場上市＋上櫃 ETF，再以投信投顧公會 SITCA 當日公告正式淨值覆蓋）──
    latest_ymd = ""
    for v in q.values():
        d = v[8] if len(v) > 8 else ""
        if len(d) == 8 and d.isdigit() and d > latest_ymd:
            latest_ymd = d

    try:
        raw = get(f"{MIS_ETF}?{int(time.time() * 1000)}", referer="https://mis.twse.com.tw/stock/etf_nav.jsp?ex=tse")
        etf_data = json.loads(raw)
        for g in etf_data.get("a1") or []:
            for it in (g or {}).get("msgArray") or []:
                code = str((it or {}).get("a") or "").strip().upper()
                if code not in q:
                    continue
                nv = num(it.get("f"))
                if not nv:
                    continue
                pnv = num(it.get("h"))
                ymd = roc_to_ymd(it.get("i"))
                tm = str(it.get("j") or "").strip()
                entry(code)["nav"] = [round(nv, 4), round(pnv, 4) if pnv is not None else None, ymd, 0, tm]
    except Exception as e:  # noqa: BLE001
        print(f"MIS all_etf: {e}", file=sys.stderr)

    if latest_ymd:
        try:
            tax_to_code = {}
            for r in fetch_json(TWSE_FUND_MASTER, "t187ap47_L"):
                tid = (r.get("基金統一編號") or "").strip()
                code = (r.get("基金代號") or "").strip().upper()
                if tid and code in q:
                    tax_to_code[tid] = code
            if tax_to_code:
                sitca_opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
                page = sitca_opener.open(urllib.request.Request(SITCA_NAV, headers={"User-Agent": UA}), timeout=20).read().decode("utf-8", errors="replace")
                flds = dict(re.findall(r'<input[^>]+name="([^"]+)"[^>]*value="([^"]*)"', page))
                if "__VIEWSTATE" in flds and "__EVENTVALIDATION" in flds:
                    payload = urllib.parse.urlencode({
                        "__VIEWSTATE": flds["__VIEWSTATE"],
                        "__VIEWSTATEGENERATOR": flds.get("__VIEWSTATEGENERATOR", ""),
                        "__EVENTVALIDATION": flds["__EVENTVALIDATION"],
                        "ctl00$ContentPlaceHolder1$txtQ_Date": latest_ymd,
                        "ctl00$ContentPlaceHolder1$ddlQ_Comid": "",
                        "ctl00$ContentPlaceHolder1$BtnQuery": "查詢",
                    }).encode()
                    req = urllib.request.Request(
                        SITCA_NAV, data=payload,
                        headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded", "Referer": SITCA_NAV},
                    )
                    res_html = sitca_opener.open(req, timeout=25).read().decode("utf-8", errors="replace")
                    for tr in re.findall(r"<tr[^>]*class=DT(?:odd|even)[^>]*>(.*?)</tr>", res_html, re.S):
                        tds = [re.sub(r"<[^>]+>", "", td).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
                        if len(tds) >= 9 and tds[4] in tax_to_code:
                            nv = num(tds[7])
                            if nv:
                                pnv = num(tds[8])
                                entry(tax_to_code[tds[4]])["nav"] = [round(nv, 4), round(pnv, 4) if pnv is not None else None, latest_ymd, 1, ""]
        except Exception as e:  # noqa: BLE001
            print(f"SITCA nav: {e}", file=sys.stderr)

    # ── 期交所 OpenAPI：個股期貨／ETF 期貨契約對照（標準型優先，其次小型）──
    fut_map = {}
    for url, label in ((TAIFEX_SSF, "taifex_ssf"), (TAIFEX_ETF_FUT, "taifex_etf_fut")):
        for row in fetch_json(url, label):
            code = (row.get("UnderlyingSecurityCode") or "").strip().upper()
            cid = (row.get("Contract") or "").strip().upper()
            cname = (row.get("ContractName") or "").strip()
            if code in q and cid:
                lst = fut_map.setdefault(code, [])
                if not any(x[0] == cid for x in lst):
                    lst.append([cid, cname])
    for code, lst in fut_map.items():
        lst.sort(key=lambda x: (1 if x[1].startswith("小型") else 0, x[0]))
        entry(code)["fut"] = lst[:2]

    return {"holidays": sorted(holidays), "m": m}


def write_if_changed(path, payload, compare_keys):
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
            if all(old.get(k) == json.loads(json.dumps(payload[k], ensure_ascii=False)) for k in compare_keys):
                return False
    except (OSError, ValueError):
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    return True


def main():
    q, errors = load_daily()
    for e in errors:
        print(e, file=sys.stderr)
    print(f"daily list: {len(q)}")
    if len(q) < 500:
        print("Too few codes; keeping previous file.", file=sys.stderr)
        sys.exit(0)
    ok = apply_mis(q)
    print(f"MIS updated: {ok}")
    for c in ("2330", "0050", "00981A", "6488"):
        print(c, q.get(c))

    now_str = datetime.now(TW).strftime("%Y-%m-%d %H:%M")
    if write_if_changed(OUT, {"updated": now_str, "q": q}, ("q",)):
        print(f"Wrote {len(q)} quotes")
    else:
        print("No quotes change; skip write.")

    meta = build_meta(q)
    print(f"meta: {len(meta['holidays'])} holidays, {len(meta['m'])} stocks")
    if meta["holidays"] or meta["m"]:
        if write_if_changed(META_OUT, {"updated": now_str, **meta}, ("holidays", "m")):
            print(f"Wrote meta.json ({len(meta['m'])} stocks)")
        else:
            print("No meta change; skip write.")


if __name__ == "__main__":
    main()
