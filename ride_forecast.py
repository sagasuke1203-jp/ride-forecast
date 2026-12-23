"""宮ヶ瀬 朝ライド 週末予報 → LINEグループへ送信

使い方:
  python ride_forecast.py build   予報を取って判定し、画像と文面を作る
  python ride_forecast.py send    作った画像のURLが見えるのを待って、LINEへpushする

環境変数:
  DRY_RUN=1                  send で送信せず、送る内容を表示するだけ
  FONT_PATH / FONT_BOLD_PATH 日本語フォント（省略時は自動で探す）
  OUT_DIR                    画像の出力先（既定 docs/ride）
  PAGES_BASE_URL             例 https://<user>.github.io/<repo>  （send で使う）
  LINE_CHANNEL_ACCESS_TOKEN  （send で使う。Secretsから）
  LINE_GROUP_ID              （send で使う。Secretsから）
"""
import datetime as dt
import json
import math
import os
import sys
import time
import uuid
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

LAT, LON = 35.54, 139.23
JST = dt.timezone(dt.timedelta(hours=9))
MODELS = ["jma_seamless", "ecmwf_ifs025", "gfs_seamless"]  # 主モデルの優先順
VARS = ["temperature_2m", "apparent_temperature", "precipitation", "precipitation_probability",
        "snowfall", "wind_speed_10m", "wind_gusts_10m"]
API = "https://api.open-meteo.com/v1/forecast"
RUN_HOURS = range(4, 9)  # 走る時間 4〜8時
WD = "月火水木金土日"

OUT_DIR = Path(os.environ.get("OUT_DIR", "docs/ride"))
STATE = Path(os.environ.get("STATE_FILE", "out/latest.json"))


# ---------------------------------------------------------------- 予報データ
def fetch():
    params = {
        "latitude": LAT, "longitude": LON, "hourly": ",".join(VARS), "models": ",".join(MODELS),
        "wind_speed_unit": "ms", "timezone": "Asia/Tokyo", "past_days": 2, "forecast_days": 10,
    }
    r = requests.get(API, params=params, timeout=30)
    r.raise_for_status()
    return r.json()["hourly"]


class Series:
    """時刻 'YYYY-MM-DDTHH:00' → 値 を、変数・モデルごとに引けるようにする"""

    def __init__(self, hourly):
        self.idx = {t: i for i, t in enumerate(hourly["time"])}
        self.h = hourly

    def _val(self, var, model, key):
        arr = self.h.get(f"{var}_{model}")
        i = self.idx.get(key)
        if arr is None or i is None:
            return None
        return arr[i]

    def model_vals(self, var, model, keys):
        return [v for v in (self._val(var, model, k) for k in keys) if v is not None]

    def prim(self, var, keys):
        """主モデル（値のある最初のモデル）の値"""
        for m in MODELS:
            v = self.model_vals(var, m, keys)
            if v:
                return v
        return []

    def prim_at(self, var, key):
        v = self.prim(var, [key])
        return v[0] if v else None

    def all_models(self, var, keys):
        out = []
        for m in MODELS:
            out += self.model_vals(var, m, keys)
        return out


def keys(day, hours):
    return [f"{day.isoformat()}T{h:02d}:00" for h in hours]


# ---------------------------------------------------------------- 判定
def sunrise(day, lat=LAT, lon=LON):
    n = day.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eq = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                   - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    dec = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
           + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    la = math.radians(lat)
    ha = math.degrees(math.acos(math.cos(math.radians(90.833)) / (math.cos(la) * math.cos(dec))
                                - math.tan(la) * math.tan(dec)))
    mins = round((720 - 4 * (lon + ha) - eq + 540) % 1440)
    return f"{mins // 60}:{mins % 60:02d}"


def clothing(t):
    if t < 0:
        return "冬ジャケット・起毛タイツ・冬用キャップ・手袋2枚重ね"
    if t < 10:
        return "冬ジャケット・起毛タイツ・ビーニー・厚手手袋"
    if t < 15:
        return "長袖ジャージ・膝ウォーマー・ジレ・長指手袋"
    if t < 25:
        return "半袖＋アームウォーマー・ビブショーツ・ジレ・指切り手袋"
    return "半袖・ビブショーツ・日焼け対策・指切り手袋"


def judge_day(s, day, today):
    prev = day - dt.timedelta(days=1)
    run = keys(day, RUN_HOURS)
    before = keys(prev, range(24)) + keys(day, range(4))

    temps = s.prim("temperature_2m", run)
    if not temps:
        return {"date": day, "nodata": True, "sunrise": sunrise(day)}

    tmin = min(temps)
    tstart = s.prim_at("temperature_2m", run[0])
    winds = s.prim("wind_speed_10m", run)
    wind = max(winds) if winds else None
    gusts = s.all_models("wind_gusts_10m", run)
    gust = max(gusts) if gusts else None
    feels = s.prim("apparent_temperature", run)
    feel = min(feels) if feels else None
    rain = sum(s.prim("precipitation", run))
    probs = s.all_models("precipitation_probability", run)
    prob = max(probs) if probs else None
    wet = sum(s.prim("precipitation", before)) >= 0.5 or rain >= 0.5

    if tmin <= 3 and wet:
        freeze = "高"
    elif tmin <= 0 or (tmin <= 5 and wet):
        freeze = "中"
    else:
        freeze = "低"

    p = prob or 0
    w = wind or 0
    if freeze == "高" or rain >= 0.5 or p >= 60 or w >= 8:
        verdict = "×"
    elif freeze == "中" or w >= 5 or p >= 30:
        verdict = "△"
    else:
        verdict = "○"

    # 確度
    mtmins, mrain = [], []
    for m in MODELS:
        t = s.model_vals("temperature_2m", m, run)
        if t:
            mtmins.append(min(t))
            mrain.append(sum(s.model_vals("precipitation", m, run)) >= 0.5)
    spread = max(mtmins) - min(mtmins) if mtmins else 0
    split = len(set(mrain)) > 1
    lead = (day - today).days
    if lead >= 5 or spread > 4 or (split and lead > 2):
        conf = "C"
    elif lead <= 2 and spread <= 2 and not split and len(mtmins) >= 2:
        conf = "A"
    else:
        conf = "B"

    concerns = []
    if freeze != "低":
        concerns.append(f"路面凍結 {freeze}")
    if rain >= 0.5:
        concerns.append(f"走る時間に雨 {rain:.1f}mm")
    if p >= 30:
        concerns.append(f"降水確率 {p:.0f}%")
    if w >= 5:
        concerns.append(f"風 {w:.0f}m/s")

    # 前日・前夜
    pk = keys(prev, range(24))
    pt = s.prim("temperature_2m", pk)
    pr = s.prim("precipitation", pk)
    prev_info = {
        "tmax": max(pt) if pt else None, "tmin": min(pt) if pt else None,
        "rain": sum(pr), "rain_hours": sum(1 for v in pr if v >= 0.1),
        "snow": sum(s.prim("snowfall", pk)),
    }
    nk = keys(prev, range(18, 24)) + keys(day, range(4))
    nt = s.prim("temperature_2m", nk)
    night = {"tmin": min(nt) if nt else None, "rain": sum(s.prim("precipitation", nk)),
             "snow": sum(s.prim("snowfall", nk))}

    # 前日6時〜当日4時の雨を3時間ごとに（最後は3〜4時の1時間）
    buckets = []
    for d0, h0, h1 in [(prev, 6, 9), (prev, 9, 12), (prev, 12, 15), (prev, 15, 18),
                       (prev, 18, 21), (prev, 21, 24), (day, 0, 3), (day, 3, 4)]:
        buckets.append((h0, sum(s.prim("precipitation", keys(d0, range(h0, h1))))))
    # 最後に雨（0.1mm以上）が降った時刻と、走り出し（4時）までの時間
    last_rain = None
    seq = [(prev, h) for h in range(24)] + [(day, h) for h in range(4)]
    for i, (d0, h) in enumerate(seq):
        v = s.prim_at("precipitation", f"{d0.isoformat()}T{h:02d}:00")
        if v is not None and v >= 0.1:
            last_rain = {"day": "当日" if d0 == day else "前日", "hour": h, "dry_hours": len(seq) - i - 1}

    chart_keys = keys(day, range(11))
    return {
        "date": day, "nodata": False, "verdict": verdict, "conf": conf, "freeze": freeze,
        "tmin": tmin, "tstart": tstart, "feel": feel, "wind": wind, "gust": gust,
        "rain": rain, "prob": prob, "concerns": concerns, "lead": lead,
        "spread": spread, "split": split, "nmodels": len(mtmins),
        "prev": prev_info, "night": night, "sunrise": sunrise(day),
        "buckets": buckets, "last_rain": last_rain,
        "chart_temp": [s.prim_at("temperature_2m", k) for k in chart_keys],
        "chart_rain": [s.prim_at("precipitation", k) for k in chart_keys],
    }


def target_days(today):
    sat = today + dt.timedelta(days=(5 - today.weekday()) % 7)
    return [sat, sat + dt.timedelta(days=1)]


# ---------------------------------------------------------------- 文面
VERDICT_TEXT = {"○": "○行ける", "△": "△注意", "×": "×見送り"}


def n0(v, unit=""):
    return "-" if v is None else f"{round(v)}{unit}"


def mdw(day):
    return f"{day.month}/{day.day}({WD[day.weekday()]})"


def rain_stop(r):
    lr = r["last_rain"]
    if lr is None:
        return "前日から雨なし"
    if lr["dry_hours"] == 0:
        return "走り出しまで雨"
    day, hour = lr["day"], lr["hour"] + 1  # その1時間の終わりに雨がやんだ
    if hour == 24:
        day, hour = "当日", 0
    return f"雨やみ{day}{hour}時ごろ（走り出し{lr['dry_hours']}時間前）"


def make_text(results):
    lines = ["宮ヶ瀬 朝ライド（4〜8時）"]
    for r in results:
        if r["nodata"]:
            lines.append(f"■{mdw(r['date'])} 予報データなし")
            continue
        head = f"■{mdw(r['date'])} {VERDICT_TEXT[r['verdict']]}（確度{r['conf']}）"
        if r["freeze"] != "低":
            head += f" 路面凍結 {r['freeze']}"
        lines.append(head)
        lines.append(f"最低{n0(r['tmin'], '°')}（体感{n0(r['feel'], '°')}） 風{n0(r['wind'], 'm')} "
                     f"突風{n0(r['gust'], 'm')} 雨{n0(r['prob'], '%')}")
        lines.append(f"走る時間の雨{r['rain']:.1f}mm・{rain_stop(r)}")
    lines.append("詳しくは画像を見てね")
    lines.append("※参考の予報です（データ: Open-Meteo）")
    return "\n".join(lines)


# ---------------------------------------------------------------- 画像
# 白地の明るい配色（スマホで明るい場所でも読みやすいように）
BG, PANEL, INK, GRAY, MUTED, BAND = "#EEF1F5", "#FFFFFF", "#111827", "#374151", "#6B7280", "#EEF3FA"
LINE_C = "#D9DEE5"  # パネルの枠線
COLOR = {"○": "#15803D", "△": "#B45309", "×": "#DC2626", None: "#6B7280"}
LABEL = {"○": "○ 行ける", "△": "△ 注意", "×": "× 見送り"}
AMBER, BLUE = "#E07B00", "#2563EB"
RAIN_BG, RAIN_INK = "#DBEAFE", "#1E3A8A"  # 雨のマスの背景と数字
W, H = 1080, 1860

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/YuGothM.ttc",
    "C:/Windows/Fonts/meiryo.ttc",
]
BOLD_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "C:/Windows/Fonts/YuGothB.ttc",
    "C:/Windows/Fonts/meiryob.ttc",
]


def find_font(env, cands):
    for p in [os.environ.get(env)] + cands:
        if p and Path(p).exists():
            return p
    sys.exit(f"日本語フォントが見つかりません（{env} で指定してください）")


_fonts = {}


def font(size, bold=False):
    key = (size, bold)
    if key not in _fonts:
        path = find_font("FONT_BOLD_PATH", BOLD_CANDIDATES) if bold else find_font("FONT_PATH", FONT_CANDIDATES)
        _fonts[key] = ImageFont.truetype(path, size)  # .ttc の index 0 は日本語(JP)
    return _fonts[key]


def draw_chart(d, x0, x1, y0, y1, temps, rains):
    """0〜10時の気温の折れ線と雨の棒。y0〜y1 は描画範囲"""
    px = lambda i: x0 + (x1 - x0) * i / 10
    d.rectangle((px(4) - 20, y0, px(8) + 20, y1 + 6), fill=BAND)
    d.text(((px(4) + px(8)) / 2, y0 + 6), "走る時間 4〜8時", font=font(22), fill=MUTED, anchor="ma")
    d.text((x0 - 20, y0 + 6), "オレンジ＝気温　青＝雨", font=font(22), fill=MUTED)

    cy0, cy1 = y0 + 70, y1 - 10  # 線の上下（ラベルの分だけ余白）
    for i, r in enumerate(rains):
        if r and r >= 0.1:
            bh = max(6, min(45 * r, 70))  # 1mm≒45px、約1.5mm以上は頭打ち（気温の線と重なりすぎないように）
            d.rounded_rectangle((px(i) - 14, cy1 - bh, px(i) + 14, cy1), radius=6, fill=BLUE)
    tv = [t for t in temps if t is not None]
    if tv:
        lo, hi = min(tv) - 1, max(tv) + 1
        if hi - lo < 6:
            mid = (hi + lo) / 2
            lo, hi = mid - 3, mid + 3
        py = lambda t: cy1 - (cy1 - cy0) * (t - lo) / (hi - lo)
        pts = [(px(i), py(t)) for i, t in enumerate(temps) if t is not None]
        if len(pts) > 1:
            d.line(pts, fill=AMBER, width=6, joint="curve")
        for i, t in enumerate(temps):
            if t is None:
                continue
            x, y = px(i), py(t)
            d.ellipse((x - 7, y - 7, x + 7, y + 7), fill=AMBER)
            d.text((x, y - 16), f"{round(t)}°", font=font(22), fill=INK, anchor="ms")
    for i in range(11):
        d.text((px(i), y1 + 14), f"{i}時", font=font(20), fill=MUTED, anchor="ma")
        r = rains[i] if i < len(rains) else None
        mm = "-" if r is None else ("0" if r < 0.05 else f"{r:.1f}")
        d.text((px(i), y1 + 42), mm, font=font(20, True), fill=BLUE if r and r >= 0.1 else MUTED, anchor="ma")
    d.text((x0 - 20, y1 + 42), "mm", font=font(18), fill=MUTED, anchor="ra")


def draw_panel(d, y, h, r):
    color = COLOR[None if r["nodata"] else r["verdict"]]
    d.rounded_rectangle((48, y, W - 48, y + h), radius=36, fill=PANEL, outline=LINE_C, width=2)
    d.rounded_rectangle((76, y + 32, 88, y + h - 32), radius=6, fill=color)
    x = 120
    day = r["date"]
    d.text((x, y + 28), f"{day.month}/{day.day}（{WD[day.weekday()]}）", font=font(44, True), fill=INK)
    if r["nodata"]:
        d.text((W - 96, y + 32), "予報なし", font=font(44, True), fill=color, anchor="ra")
        d.text((x, y + 110), "時間ごとの予報がまだ出ていません", font=font(30), fill=GRAY)
        return
    d.text((W - 96, y + 30), LABEL[r["verdict"]], font=font(48, True), fill=color, anchor="ra")
    concern = "・".join(r["concerns"]) if r["concerns"] else "気になる点なし"
    d.text((x, y + 96), f"確度 {r['conf']}　{concern}", font=font(28), fill=GRAY)

    draw_chart(d, 150, W - 120, y + 146, y + 358, r["chart_temp"], r["chart_rain"])

    cols = [("最低", n0(r["tmin"], "°")), ("体感", n0(r["feel"], "°")), ("風", n0(r["wind"], "m/s")),
            ("突風", n0(r["gust"], "m/s")), ("降水確率", n0(r["prob"], "%"))]
    cw = (W - 96 - x) / 5
    for k, (a, b) in enumerate(cols):
        d.text((x + k * cw, y + 452), a, font=font(24), fill=GRAY)
        d.text((x + k * cw, y + 482), b, font=font(38, True), fill=INK)

    p, nt = r["prev"], r["night"]
    pd_ = day - dt.timedelta(days=1)
    snow = lambda v: f"・雪{v:.0f}cm" if v >= 0.5 else ""
    d.text((x, y + 542), f"前日 {pd_.month}/{pd_.day}：最高{n0(p['tmax'], '°')}・最低{n0(p['tmin'], '°')}"
           f"・雨{p['rain']:.1f}mm（{p['rain_hours']}時間）{snow(p['snow'])}　前夜最低{n0(nt['tmin'], '°')}",
           font=font(26), fill=GRAY)
    draw_rain_strip(d, x, W - 96, y + 584, r)
    d.text((x, y + 718), f"日の出 {r['sunrise']}　4時の気温 {n0(r['tstart'], '°')}", font=font(26), fill=MUTED)


def draw_rain_strip(d, x0, x1, y, r):
    """前日6時〜当日4時の雨を3時間ごとのマスで。雨のマスは青く塗る"""
    lr = r["last_rain"]
    head = "前日〜走り出しまでの雨　" + rain_stop(r)
    d.text((x0, y), head, font=font(24, True), fill=INK if lr else GRAY)
    cells = r["buckets"]
    cw = (x1 - x0) / len(cells)
    for k, (h0, mm) in enumerate(cells):
        cx0, cy0 = x0 + k * cw, y + 38
        wet = mm >= 0.1
        # 雨のマスは薄い青の背景＋青い枠、下の青い棒は量に比例
        d.rounded_rectangle((cx0 + 3, cy0, cx0 + cw - 3, cy0 + 80), radius=10,
                            fill=RAIN_BG if wet else "#F3F4F6", outline=BLUE if wet else LINE_C, width=2)
        label = ("前" if k < 6 else "当") + f"{h0}時"
        d.text((cx0 + cw / 2, cy0 + 8), label, font=font(20), fill=RAIN_INK if wet else MUTED, anchor="ma")
        d.text((cx0 + cw / 2, cy0 + 34), f"{mm:.1f}", font=font(28, True), fill=RAIN_INK if wet else MUTED, anchor="ma")
        if wet:
            bw = (cw - 22) * min(mm / 3, 1)  # 3mm以上で満タン
            d.rounded_rectangle((cx0 + 11, cy0 + 68, cx0 + 11 + max(bw, 8), cy0 + 74), radius=3, fill=BLUE)


def make_image(results, now, path):
    heights = [190 if r["nodata"] else 756 for r in results]  # 予報なしの日は小さいパネル
    H = 168 + sum(h + 16 for h in heights) + 140
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((64, 44), "宮ヶ瀬 朝ライド 週末予報", font=font(56, True), fill=INK)
    d.text((64, 118), f"{now.month}/{now.day}（{WD[now.weekday()]}）{now:%H:%M} 作成　Open-Meteo（気象庁・ECMWF・GFS）",
           font=font(26), fill=GRAY)
    y = 168
    for r, ph in zip(results, heights):
        draw_panel(d, y, ph, r)
        y += ph + 16
    d.text((64, y + 6), "服装の目安（走る時間の最低気温で）", font=font(26, True), fill=GRAY)
    rows = {}  # 服装が同じ日は1行にまとめる
    for r in results:
        if not r["nodata"]:
            rows.setdefault(clothing(r["tmin"]), []).append(f"{WD[r['date'].weekday()]}{n0(r['tmin'], '°')}")
    for k, (wear, days) in enumerate(rows.items()):
        d.text((64, y + 44 + k * 36), f"{'・'.join(days)}：{wear}", font=font(26), fill=INK)
    img.save(path)
    small = img.resize((240, round(240 * H / W)), Image.LANCZOS)
    small_path = path.with_name(path.stem + "_s.png")
    small.save(small_path)
    return path, small_path


# ---------------------------------------------------------------- 送信
def wait_until_public(urls, timeout=600):
    end = time.time() + timeout
    pending = list(urls)
    while pending and time.time() < end:
        pending = [u for u in pending if requests.head(u, timeout=15, allow_redirects=True).status_code != 200]
        if pending:
            print("公開待ち:", ", ".join(pending))
            time.sleep(15)
    if pending:
        sys.exit("画像のURLが公開されませんでした: " + ", ".join(pending))


def push_line(text, img_url, prev_url):
    token = os.environ["LINE_CHANNEL_ACCESS_TOKEN"]
    to = os.environ["LINE_GROUP_ID"]
    body = {"to": to, "messages": [
        {"type": "text", "text": text},
        {"type": "image", "originalContentUrl": img_url, "previewImageUrl": prev_url},
    ]}
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
               "X-Line-Retry-Key": str(uuid.uuid4())}  # 再試行しても二重に届かないように
    for attempt in range(3):
        try:
            r = requests.post("https://api.line.me/v2/bot/message/push", headers=headers,
                              data=json.dumps(body), timeout=30)
        except requests.RequestException as e:
            print("通信エラー:", e)
        else:
            if r.status_code == 200:
                print("送信しました", r.headers.get("x-line-request-id", ""))
                return
            if r.status_code == 409:  # 同じリトライキーで受付済み
                print("受付済みでした（409）")
                return
            print("LINEのエラー", r.status_code, r.text)
            if r.status_code < 500:
                break
        time.sleep(10 * (attempt + 1))
    sys.exit(1)


# ---------------------------------------------------------------- main
def build():
    now = dt.datetime.now(JST)
    today = now.date()
    s = Series(fetch())
    results = [judge_day(s, d, today) for d in target_days(today)]
    text = make_text(results)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    img, small = make_image(results, now, OUT_DIR / f"{now:%Y%m%d_%H%M}.png")
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"text": text, "image": img.name, "preview": small.name},
                                ensure_ascii=False, indent=2), encoding="utf-8")
    print(text)
    print("画像:", img, small)
    for r in results:
        if not r["nodata"]:
            print(f"[{r['date']}] spread={r['spread']:.1f} split={r['split']} lead={r['lead']} models={r['nmodels']}")


def send():
    st = json.loads(STATE.read_text(encoding="utf-8"))
    base = os.environ["PAGES_BASE_URL"].rstrip("/")
    sub = OUT_DIR.name  # docs/ride → ride
    img_url, prev_url = f"{base}/{sub}/{st['image']}", f"{base}/{sub}/{st['preview']}"
    if os.environ.get("DRY_RUN") == "1":
        print("DRY_RUN: 送信しません\n", st["text"], "\n", img_url, "\n", prev_url)
        return
    wait_until_public([img_url, prev_url])
    push_line(st["text"], img_url, prev_url)


if __name__ == "__main__":
    {"build": build, "send": send}[sys.argv[1] if len(sys.argv) > 1 else "build"]()
