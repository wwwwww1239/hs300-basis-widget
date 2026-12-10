# -*- coding: utf-8 -*-
"""
鳄鱼派 · 沪深300 基差悬浮窗  v1.4.0
================================================================
基差 = 沪深300 现货指数 − IF 全挂牌合约「持仓量加权」价
     （与文华财经 "300股指加权" 口径一致，自动换月、自动跳过已到期合约）
数据源：新浪财经免费行情（无需账号、免费）

功能
----
· 无边框小浮窗，始终置顶；加了 WS_EX_TOOLWINDOW，按 Win+D（显示桌面）不会被最小化
· 默认只显示基差 + 当日基差走势小曲线；点右上角 ▾ 展开详情（现货 / 期货加权 / 各合约持仓权重）
· 左键拖动移动；右下角拖动缩放；双击切换展开/收起；右键菜单（刷新间隔 / 置顶 / 开机自启 / 退出）
· 位置、展开状态、刷新间隔、缩放比例自动记忆

运行
----
双击本文件即可（会自动用 pythonw 无控制台启动）
命令行调试： python 鳄鱼派_沪深300基差.py --console
退出：点右上角 × 或右键菜单 → 退出

License: MIT
"""

import concurrent.futures
import ctypes
import datetime
import hashlib
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from tkinter import messagebox

import requests

# ================== 可调参数 ==================
REFRESH_SEC = 3       # 默认刷新间隔（秒），最小 1
EXTRA_QUARTERS = 3    # 探测后续季月合约数量
INTERVAL_CHOICES = (1, 2, 3, 5, 10, 30)
DEC_CHOICES = (1, 2)          # 小数点位数：1 位省空间（默认），2 位看细节
ALPHA_CHOICES = (1.0, 0.9, 0.8, 0.7, 0.55, 0.4)   # 窗口不透明度（100% = 实心黑）
DEFAULT_ALPHA = 1.0
SPARK_ALPHA_CHOICES = (1.0, 0.75, 0.55, 0.4, 0.25)   # 走势线不透明度（与底色混色实现）
DEFAULT_SPARK_ALPHA = 0.55  # 走势线默认半透明：叠在数字后面不会抢戏
# =============================================

APP_NAME = "鳄鱼派 沪深300基差"
APP_VERSION = "1.4.0"
APP_TITLE = "%s v%s" % (APP_NAME, APP_VERSION)
HEAD_TITLE = "鳄鱼派 · 沪深300基差"   # 窗体内左上角标题
REPO = "wwwwww1239/hs300-basis-widget"
REPO_URL = "https://github.com/" + REPO
UPDATE_API = "https://api.github.com/repos/%s/releases/latest" % REPO
RELEASES_API = "https://api.github.com/repos/%s/releases?per_page=10" % REPO
CFG_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "HS300BasisWidget")
CFG_PATH = os.path.join(CFG_DIR, "settings.json")

UPD_W, UPD_H = 324, 190      # 更新提示浮层尺寸（带更新说明和翻页按钮）
EDGE_PAD = 8                 # 面板离屏幕边缘留的余量

HEADERS = {
    "Referer": "https://finance.sina.com.cn",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
}

# ---------- 配色（深色） ----------
COL = {
    "bg":    "#0f131b",
    "bg2":   "#151b26",
    "line":  "#242c3b",
    "fg":    "#e9edf5",
    "sub":   "#8b94a8",
    "dim":   "#5a6377",
    "up":    "#ff5c5c",   # 红 = 基差为正（现货升水）/ 上涨
    "down":  "#2fd07a",   # 绿 = 基差为负（期货升水）/ 下跌
    "warn":  "#f0b429",
    "err":   "#ff5c5c",
    "ok":    "#2fd07a",
}
TRANSPARENT_KEY = "#010203"
SPARK_COL = "#4b8ff0"      # 迷你走势线的颜色（中性蓝，不和红绿涨跌抢）
SPARK_FILL = "#1e3f6b"     # 走势线下方面积的填充色（半透明由这一层的 -alpha 决定）

FN = "Microsoft YaHei UI"
FNUM = "Segoe UI"

COMPACT_W = 156          # 长方形：宽 156
COMPACT_H = 89           # 104 → 89：切掉零轴下方那条永远空着的背景带（方案 2b）
SPARK_H = 20             # 走势曲线区域的最小高度（现在曲线铺满整张卡，作为下限用）
SPARK_TOP = 24           # 走势区域的上边界：与标题留出呼吸感
SESS_MIN = 240           # 一个交易日的分钟数：09:30-11:30 + 13:00-15:00
SPARK_WINDOW = 60        # 走势横轴只显示最近 60 分钟（1 小时滚动窗口）
SPARK_LEAD = 6           # 活动点停在窗口右侧留 6 分钟余量（≈90% 处）
COMPACT_FOOT_Y = COMPACT_H - 6   # 底部那行（百分比 / 数据时间）的基线
SPARK_SEC = 60           # 走势曲线刷新间隔（秒），比行情慢，省请求
SPARK_MAX_STEP = 15.0    # 相邻两分钟基差允许的最大变化，超过视为数据抖动
SCALE_MIN_SPAN = 1.0     # 纵轴量程下限（基差点）：再小就成一条噪音了
SCALE_SLACK_PAD = 0.06   # 顶 / 底各留 6% 的空，最高最低不会正好压在边框上
SCALE_EASE = 0.18        # 每帧走剩余距离的比例：约 0.3 秒滑到位，看得见但不突兀
SCALE_TICK_MS = 33       # 校准动画的帧间隔（约 30fps）
NUM_PAD = 3              # 大数字左右最小留白：数字挤不下就贴到边上，靠缩字号解决
HEAD_SUB = "鳄鱼派"       # 窄卡片上的短标题（全名在展开态用）
EXPANDED_W = 306
#                         ↑ 卡片高度是「内容高度」，乘了 S 之后才变成像素


# ==================================================================
#                        行情数据层（口径同原脚本）
# ==================================================================
def _if_expiry(code):
    """计算 IFYYMM 的理论到期日（当月第三个周五）。"""
    try:
        ym = code[-4:]
        y = 2000 + int(ym[:2])
        m = int(ym[2:])
        d1 = datetime.date(y, m, 1)
        first_fri = 1 + (4 - d1.weekday()) % 7
        return datetime.date(y, m, first_fri + 14)
    except Exception:
        return None


def _is_expired_if(c, now_date, spot_day):
    """已过第三个周五且日期落后于现货日，说明已交割到期（排除节假日顺延误杀）。"""
    exp = _if_expiry(c.get("code", ""))
    return bool(exp and now_date > exp and c.get("date", "") < spot_day)


def gen_if_codes():
    """当月 + 下月 + 后续几个季月(3/6/9/12)，多探一档做容错。"""
    today = datetime.date.today()
    codes = [today.strftime("IF%y%m")]

    if today.month == 12:
        nm = today.replace(year=today.year + 1, month=1, day=1)
    else:
        nm = today.replace(month=today.month + 1, day=1)
    codes.append(nm.strftime("IF%y%m"))

    qm_list = (3, 6, 9, 12)
    y, m = nm.year, nm.month
    found = 0
    while found < EXTRA_QUARTERS:
        m += 1
        if m > 12:
            m = 1
            y += 1
        if m in qm_list:
            codes.append("IF%02d%02d" % (y % 100, m))
            found += 1

    seen, uniq = set(), []
    for c in codes:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


_CODE_CACHE = {"day": None, "codes": []}


def get_codes():
    today = datetime.date.today()
    if _CODE_CACHE["day"] != today:
        _CODE_CACHE["day"] = today
        _CODE_CACHE["codes"] = gen_if_codes()
    return _CODE_CACHE["codes"]


def fetch_sina(sess, symbols):
    """新浪行情：返回 {key: [field, ...]}"""
    url = "http://hq.sinajs.cn/list=" + ",".join(symbols)
    resp = sess.get(url, headers=HEADERS, timeout=8)
    resp.encoding = "gbk"
    out = {}
    for line in resp.text.strip().split("\n"):
        if '="' not in line:
            continue
        head, body = line.split('="', 1)
        key = head.split("hq_str_")[-1]
        out[key] = body.rstrip('";').split(",")
    return out


def parse_spot(f):
    """
    sh000300 字段： [0]名称 [1]今开 [2]昨收 [3]最新 [4]最高 [5]最低
                   [8]成交量 [9]成交额 [30]日期 [31]时间
    """
    if not f or len(f) < 32:
        return None
    try:
        price = float(f[3])
        op = float(f[1])
        if price <= 0:
            # 09:25-09:30 集合竞价刚结束：只剩「今开」，最新价还是 0。
            # 这时候今开就是唯一的真实价格，拿它顶上，别整张卡掉成「获取失败」。
            price = op
        if price <= 0:
            return None
        return {
            "price": price,
            "open": op,
            "preclose": float(f[2]),
            "high": float(f[4]),
            "low": float(f[5]),
            "amount": float(f[9]),
            "date": f[30],
            "time": f[31],
        }
    except (ValueError, IndexError):
        return None


def parse_if(code, f):
    """
    CFF_RE_IFxxxx 字段： [0]今开 [1]最高 [2]最低 [3]最新 [4]成交量
                        [6]持仓量 [13]昨收盘 [14]昨结算 [15]昨持仓
                        [36]日期 [37]时间 [49]合约名称
    涨跌以「昨收盘」为基准 —— 与文华终端显示一致（若昨收缺失才退回昨结算）。

    ⚠️ 这里踩过一次坑：早先按「[14] 是昨收盘」写，实际 [14] 是**昨结算**，
    [13] 才是昨收。用 [14] 加权算出来的基差会比行情软件低 2.8 点
    （实测 IF2612 昨收 3995.0 / 昨结算 3998.8），盘前和开盘价对不上就是这么来的。
    核对方法：新浪 getDailyKLine 的 c（收盘）== f[13]。
    """
    if not f or len(f) < 38:
        return None
    try:
        price = float(f[3])
        volume = float(f[4])
        oi = float(f[6])
        oi_y = float(f[15]) if len(f) > 15 and f[15] else 0.0
        op = float(f[0])
        # 09:25-09:30 集合竞价刚结束：期货可以只有「今开」，还没成交价。
        # 这时用今开顶上，总比整张卡掉成「获取失败」好。
        if price <= 0 and op > 0:
            price = op
        # 盘前合约还没成交：持仓/成交量都是 0，但昨持仓还在，不能直接丢掉
        if price <= 0 or (oi <= 0 and volume <= 0 and oi_y <= 0):
            return None
        pre_settle = float(f[14]) if len(f) > 14 and f[14] else 0.0
        pre_close = float(f[13]) if len(f) > 13 and f[13] else 0.0
        if pre_close <= 0:
            pre_close = pre_settle
        return {
            "code": code,
            "price": price,
            "pre_settle": pre_settle,
            "pre_close": pre_close,
            "oi_y": oi_y,
            "open": op,
            "high": float(f[1]),
            "low": float(f[2]),
            "volume": volume,
            "oi": oi,
            "date": f[36],
            "time": f[37] if len(f) > 37 else "",
        }
    except (ValueError, IndexError):
        return None


def build_snapshot(sess):
    """抓一次行情，算出基差。返回 dict；取不到数据时抛异常。

    相位 phase：
      pre   —— 盘前 / 非交易日。现货常常还挂在昨天 15:00 的收盘，
               而 IF 合约已经切到今天（09:00 就换了日期），
               此时「今天的期货 − 昨天的现货」全是错的，
               所以统一退回「昨收口径」：现货昨收 − Σ(昨收×昨持仓)/Σ昨持仓
      live  —— 盘中且 90 秒内有新数据
      stale —— 盘中但数据旧了（收盘后 / 断网）
    """
    codes = get_codes()
    syms = ["sh000300"] + ["CFF_RE_%s" % c.upper() for c in codes]
    raw = fetch_sina(sess, syms)

    spot = parse_spot(raw.get("sh000300"))
    if spot is None:
        raise RuntimeError("现货行情为空")

    cands = []
    for c in codes:
        info = parse_if(c, raw.get("CFF_RE_%s" % c.upper()))
        if info:
            cands.append(info)
    if not cands:
        raise RuntimeError("未取到 IF 合约行情")

    now = datetime.datetime.now()
    today = now.strftime("%Y-%m-%d")
    spot_day = spot["date"]

    try:
        data_dt = datetime.datetime.strptime("%s %s" % (spot["date"], spot["time"]),
                                             "%Y-%m-%d %H:%M:%S")
    except Exception:
        data_dt = now

    # 现货日期是不是「今天」，决定这一刻到底算不算盘中
    same_day = spot_day >= today
    phase = "live" if (same_day and (now - data_dt).total_seconds() <= 90) else (
        "stale" if same_day else "pre")

    # 09:30 之前一律按盘前：这段期货已经切到今天、现货还没开盘，
    # 「今天期货 − 昨天现货」会一段时间为正一段为负，正是 09:15-09:30 乱跳的原因
    if _pre_open(now):
        phase = "pre"

    # 盘中：以现货的日期为准（不再用期货的 max，免得合约日期参差时权重被砍）
    live = cands
    if same_day:
        live = [c for c in cands if c["date"] == spot_day]
        if not live:                       # 期货全停在昨天 -> 按盘前处理
            phase = "pre"

    drop_n = 0
    if phase == "pre":
        # 盘前最难的一件事：让「现货」和「各合约」指向**同一天**。
        #   · 现货已经切到今天 → spot.preclose 就是昨天收盘
        #   · 现货还停在前一天 → spot.price 才是那一天的收盘
        #     （此时 preclose 是前两天的收盘，拿它去减期货今早的昨收，
        #       会凭空少掉一整天的涨跌 —— 今早「未开盘」时副行显示 +53.8、
        #       而走势线标 +77.1，两个数对不上就是这么来的。）
        # 合约侧同理：合约日期比现货新（09:00 就换月了）时，合约的
        # pre_close / oi_y 正好对到现货那一天；两边日期相同（周末、非交易日）
        # 就得用 price / oi，否则反而又早了一天。
        spot_px = spot["preclose"] if spot_day >= today else spot["price"]
        ref = []
        for c in cands:
            if _is_expired_if(c, now.date(), spot_day):
                continue
            if c["date"] > spot_day:
                px, oi = c["pre_close"], (c["oi_y"] or c["oi"])
            elif c["date"] == spot_day:
                px, oi = c["price"], (c["oi"] or c["oi_y"])
            else:                      # 合约比现货还旧：那天它已经到期，不算
                continue
            if px > 0 and oi > 0:
                ref.append((oi, c, px))
        if not ref:                    # 日期全乱时退回老口径，至少给个数字
            ref = [((c["oi_y"] or c["oi"]), c, c["pre_close"])
                   for c in cands if c["pre_close"] > 0]
        if not ref:
            raise RuntimeError("合约昨收为空")
        tot_oi = sum(w for w, _, _ in ref)
        if tot_oi <= 0:
            raise RuntimeError("合约持仓为 0")
        wp = sum(px * w for w, _, px in ref) / tot_oi
        tot_oi_y = sum(c["oi_y"] for _, c, _ in ref)
        if tot_oi_y > 0:
            wp_pre = sum(c["pre_close"] * c["oi_y"] for _, c, _ in ref) / tot_oi_y
        else:
            wp_pre = wp
    else:
        # 盘中：某个合约停更（日期没跟上）时**不能**把它从权重里剔掉再重新归一。
        # 剔掉之后剩下的远月权重会突然占满（远月比近月低一百多点），基差瞬间
        # 窜到 +181.5 / +40 —— 主人昨天看到的假振幅就是这个。停更的那个按
        # 昨收计入，权重保持原样，数字就不会跳。
        live_cands = [c for c in cands if not _is_expired_if(c, now.date(), spot_day)]
        drop_n = len(live_cands) - len(live)
        fresh = set(id(c) for c in live)
        ref = []
        for c in live_cands:
            if id(c) in fresh:
                # 持仓为 0 的瞬间（集合竞价刚结束）退回昨持仓，别让权重塌掉
                ref.append(((c["oi"] or c["oi_y"]), c, c["price"]))
            else:
                ref.append(((c["oi_y"] or c["oi"]), c, c["pre_close"]))
        ref = [r for r in ref if r[0] > 0 and r[2] > 0]
        if not ref:
            # 极端兜底：所有合约都没价格/持仓，宁可退回昨收口径也不要整张卡报错
            ref = [((c["oi_y"] or c["oi"] or 1.0), c, c["pre_close"])
                   for c in cands if c["pre_close"] > 0]
        if not ref:
            raise RuntimeError("合约权重为空")
        tot_oi = sum(w for w, _, _ in ref)
        if tot_oi <= 0:
            raise RuntimeError("合约持仓为 0")
        wp = sum(px * w for w, _, px in ref) / tot_oi
        # 加权基准价：文华用「昨日持仓量 × 昨日收盘」加权（换手导致的权重变化不影响当日涨跌）
        tot_oi_y = sum(c["oi_y"] for _, c, _ in ref)
        if tot_oi_y > 0:
            wp_pre = sum(c["pre_close"] * c["oi_y"] for _, c, _ in ref) / tot_oi_y
        else:
            wp_pre = sum(c["pre_close"] * c["oi"] for _, c, _ in ref) / tot_oi
        spot_px = spot["price"]

    rows = []
    for w, c, px in ref:
        rows.append({
            "code": c["code"],
            "price": px,
            "chg": px - c["pre_close"],
            "oi": w,
            "vol": c["volume"],
            "w": w / tot_oi,
        })
    rows.sort(key=lambda r: -r["oi"])

    basis = spot_px - wp
    basis_pct = basis / spot_px * 100.0 if spot_px else 0.0

    # 盘中：现货与各合约时间戳的最大偏差（秒），>120 秒基本就是有一侧没跟上
    skew = 0
    if phase != "pre":
        def _sec(t):
            try:
                return int(t[0:2]) * 3600 + int(t[3:5]) * 60 + int(t[6:8])
            except (ValueError, IndexError, TypeError):
                return None
        s0 = _sec(spot["time"])
        if s0 is not None:
            for c in live:
                s1 = _sec(c["time"])
                if s1 is not None and s1 > 0:
                    skew = max(skew, abs(s1 - s0))

    if phase == "pre":
        spot = dict(spot)
        spot["price"] = spot_px

    return {
        "spot": spot,
        "rows": rows,
        "wp": wp,
        "wp_pre": wp_pre,
        "wp_chg": wp - wp_pre,
        "wp_chg_pct": (wp - wp_pre) / wp_pre * 100.0 if wp_pre else 0.0,
        "basis": basis,
        "basis_pct": basis_pct,
        "tot_oi": tot_oi,
        "data_dt": data_dt,
        "phase": phase,
        "live": phase == "live",
        "skew": skew,
        "drop_n": drop_n,
        "ts": now,
    }


def _get_text(sess, url):
    r = sess.get(url, headers=HEADERS, timeout=8)
    r.encoding = "utf-8"
    return r.text


def fetch_spot_1m(sess, n=480):
    """沪深300 现货 1 分钟 K：{ 'YYYY-MM-DD HH:MM:SS': 收盘 }

    为什么用 1 分钟而不是 5 分钟：5 分钟一根，一天只有 48 个点，
    曲线粗、形状还每刷新一次跟着重排；1 分钟一天 240 个点，
    才画得出行情软件那种分时线的形状。
    """
    url = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
           "?symbol=sh000300&scale=1&ma=no&datalen=" + str(n))
    try:
        arr = json.loads(_get_text(sess, url))
    except Exception:
        return {}
    out = {}
    for b in arr or []:
        try:
            out[str(b.get("day") or "")] = float(b.get("close"))
        except (TypeError, ValueError):
            continue
    return out


def fetch_fut_1m(sess, code):
    """单个 IF 合约 1 分钟 K：{ 'YYYY-MM-DD HH:MM:SS': (收盘, 持仓量) }"""
    url = ("https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var t/"
           "InnerFuturesNewService.getFewMinLine?symbol=" + code + "&type=1")
    try:
        txt = _get_text(sess, url)
    except Exception:
        return {}
    m = re.search(r"var t\((\[.*\])\)", txt, re.S)
    if not m:
        return {}
    try:
        arr = json.loads(m.group(1))
    except Exception:
        return {}
    out = {}
    for b in arr or []:
        try:
            out[str(b.get("d") or "")] = (float(b.get("c")), float(b.get("p")))
        except (TypeError, ValueError):
            continue
    return out


def _sess_min(hhmm):
    """HH:MM → 当日「第几个交易分钟」（0-239）。午休（11:30-13:00）不占横轴。"""
    try:
        h, m = int(hhmm[0:2]), int(hhmm[3:5])
    except (ValueError, IndexError):
        return None
    t = h * 60 + m
    am, pm = 9 * 60 + 30, 13 * 60
    if am <= t <= 11 * 60 + 30:
        return t - am
    if pm <= t <= 15 * 60:
        return 120 + (t - pm)
    return None


def _sess_min_f(now):
    """和 _sess_min 同口径，但带秒的小数分钟——走势线的活动点要用它走位。"""
    t = now.hour * 60 + now.minute + now.second / 60.0
    am, pm = 9 * 60 + 30, 13 * 60
    if am <= t <= 11 * 60 + 30:
        return t - am
    if pm <= t <= 15 * 60:
        return 120 + (t - pm)
    if 11 * 60 + 30 < t < pm:
        return 120.0          # 午休：停在上午收盘那一刻
    return None


_SPARK_CACHE = {"key": None, "ts": 0.0, "pts": []}


def fetch_basis_series(sess, force=False):
    """最近一个交易日的 1 分钟基差曲线：[(HH:MM, 基差), ...]

    口径和主数字完全一致：现货收盘 − Σ(合约收盘×该根持仓)/Σ持仓。
    1 分钟 K 每天 240 根（09:30~11:30、13:00~15:00），现货和期货的
    时间戳能一一对上，直接 join 就行。
    结果缓存 SPARK_SEC 秒，失败时退回上一次的曲线。
    """
    now = datetime.datetime.now()
    key = now.strftime("%Y-%m-%d")
    if not force and _SPARK_CACHE["key"] == key \
            and time.time() - _SPARK_CACHE["ts"] < SPARK_SEC:
        return _SPARK_CACHE["pts"]

    codes = get_codes()
    def _fetch_one(fn, *args):
        with requests.Session() as s:
            return fn(s, *args)

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, 1 + len(codes))) as pool:
        f_spot = pool.submit(_fetch_one, fetch_spot_1m, 480)
        f_futs = [pool.submit(_fetch_one, fetch_fut_1m, c) for c in codes]
        spot = f_spot.result()
        futs = [f.result() for f in f_futs]
        futs = [d for d in futs if d]

    if not spot:
        return _SPARK_CACHE["pts"] if _SPARK_CACHE["key"] == key else []
    if not futs:
        return _SPARK_CACHE["pts"] if _SPARK_CACHE["key"] == key else []

    day = max(t[:10] for t in spot)
    times = sorted(t for t in spot if t[:10] == day)
    if not times:
        return _SPARK_CACHE["pts"] if _SPARK_CACHE["key"] == key else []

    # 权重口径必须和大数字完全一致：每分钟用「这一分钟的持仓」加权。
    #
    # 唯一的改动是缺数据时**不剔除、不重新归一**：
    # 旧写法 `if not hit: continue` 会让缺根的那一分钟把该合约从分母里摘掉，
    # 剩下全是比近月低一百几十点的远月，基差瞬间窜到 +181.5 / +40 ——
    # 主人两次截图里的假振幅都是这么来的，1 分钟 K 里确实会漏根
    # （实测 12-10 有 9 根缺 IF2701，12-09 缺 IF2699 附近的 13:59）。
    # 现在缺根就沿用该合约最近的「价格 + 持仓」占位，分母几乎不变，
    # 曲线只会平滑过渡，不会整段跳变。收盘那一根四个合约都在，
    # 最后一个点因此和卡片上的大数字严格相等（走势线末点＝大数字）。
    # 只把「当天真有 K 线」的合约算进权重。IF2709 这种新挂牌合约新浪
    # 常常只返回 3 个字段（连日期都没有），它一整天都不该参与加权。
    active = [d for d in futs if any(t[:10] == day for t in d)]

    last = {}
    for i, d in enumerate(active):
        prev_keys = [k for k in d if k[:10] < day and d[k][0] > 0 and d[k][1] > 0]
        if prev_keys:
            last[i] = d[max(prev_keys)]
    pts = []
    prev = None
    for t in times:
        sv = spot[t]
        if sv <= 0:
            continue
        num = den = 0.0
        miss = 0
        for i, d in enumerate(active):
            hit = d.get(t)
            if hit and hit[0] > 0 and hit[1] > 0:
                last[i] = hit
            else:
                hit = last.get(i)
            if not hit:
                miss += 1         # 这个合约当天还没出现过有效价（开盘那一刻）
                continue
            px, oi = hit
            num += px * oi
            den += oi
        if den <= 0:
            continue
        if miss:
            # 少任何一个合约，分母就不对了：剩下的全是比近月低一百几十点的
            # 远月，基差会瞬间窜到 +180 / +40（主人看到的假振幅就是这么来的）。
            # 这一分钟宁可空着，也不给一个错的点。
            continue
        v = sv - num / den
        if prev is not None and abs(v - prev) > SPARK_MAX_STEP:
            # 基差一分钟跳 15 点在这个品种上不可能是真行情，是某一路数据抖了。
            # 钉住上一个点，别让一个毛刺把整条曲线压成一条直线。
            v = prev
        pts.append((t[11:16], v))
        prev = v

    if pts:
        _SPARK_CACHE.update({"key": key, "ts": time.time(), "pts": pts})
    return pts


def _pre_open(now):
    """真正「未开盘」的时段：周末 / 交易日 09:25 之前。

    口径按主人的要求收窄了：
      · 09:15 之前   —— 还没开始集合竞价，两边数据都不属于今天
      · 09:15-09:25 —— 集合竞价撮合中，没有成交价，强行相减只会乱跳
      · 09:25 之后   —— 竞价已出结果，现货有了今开、期货也有了最新价，
                        就该正常出数字，不能再顶着「未开盘」不动
    这段一律走「昨收口径」（昨收 − Σ(昨收×昨持仓)/Σ持仓），并且界面写「未开盘」。
    """
    if now.weekday() >= 5:
        return True
    return now.time() < datetime.time(9, 25)


def _in_trading_hours(now):
    if now.weekday() >= 5:
        return False
    t = now.time()
    return (datetime.time(9, 30) <= t <= datetime.time(11, 30)) or \
           (datetime.time(13, 0) <= t <= datetime.time(15, 0))


class Feed(threading.Thread):
    """后台抓行情线程，结果丢进 queue。"""

    def __init__(self, q, get_interval):
        super().__init__(daemon=True)
        self.q = q
        self.get_interval = get_interval
        self._stop = threading.Event()
        self._wake = threading.Event()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def kick(self):
        self._wake.set()

    def run(self):
        sess = requests.Session()
        while not self._stop.is_set():
            t0 = time.time()
            try:
                self.q.put(("data", build_snapshot(sess)))
            except Exception as e:
                self.q.put(("error", "%s: %s" % (type(e).__name__, e)))
            wait = max(0.4, float(self.get_interval()) - (time.time() - t0))
            self._wake.wait(wait)
            self._wake.clear()


class SparkFeed(threading.Thread):
    """低频走势线线程：并发拉取 1 分钟 K 线，避免阻塞主行情 3s 刷新。"""

    def __init__(self, q):
        super().__init__(daemon=True)
        self.q = q
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._force = False

    def stop(self):
        self._stop.set()
        self._wake.set()

    def kick(self, force=False):
        if force:
            self._force = True
        self._wake.set()

    def run(self):
        sess = requests.Session()
        while not self._stop.is_set():
            force = self._force
            self._force = False
            try:
                self.q.put(("spark", fetch_basis_series(sess, force=force)))
            except Exception:
                pass
            self._wake.wait(SPARK_SEC)
            self._wake.clear()


# ==================================================================
#                        配置 / 系统小工具
# ==================================================================
def load_cfg():
    try:
        with open(CFG_PATH, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_cfg(d):
    try:
        os.makedirs(os.path.dirname(CFG_PATH), exist_ok=True)
        tmp = CFG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CFG_PATH)
    except Exception:
        pass


def _startup_lnk():
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup", APP_NAME + ".lnk")


def autostart_enabled():
    return os.path.exists(_startup_lnk())


def set_autostart(on):
    """在「启动」文件夹里建立/删除快捷方式。返回 (ok, msg)。"""
    lnk = _startup_lnk()
    try:
        if not on:
            if os.path.exists(lnk):
                os.remove(lnk)
            return True, "已关闭开机自启"
        if getattr(sys, "frozen", False):     # PyInstaller 打包后的 exe
            exe = sys.executable or ""
            script = ""
            wd = os.path.dirname(exe)
        else:
            exe = sys.executable or ""
            if exe.lower().endswith("python.exe"):
                pyw = exe[:-len("python.exe")] + "pythonw.exe"
                if os.path.exists(pyw):
                    exe = pyw
            script = os.path.abspath(__file__)
            wd = os.path.dirname(script)
        q = lambda s: s.replace("'", "''")
        args = ('"%s"' % q(script)) if script else ""
        ps = (
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
            "$s.TargetPath='%s';$s.Arguments='%s';"
            "$s.WorkingDirectory='%s';$s.IconLocation='%s,0';$s.Save()"
        ) % (q(lnk), q(exe), args, q(wd), q(exe))
        os.makedirs(os.path.dirname(lnk), exist_ok=True)
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True, timeout=40, creationflags=0x08000000)
        if os.path.exists(lnk):
            return True, "已加入开机自启"
        return False, (r.stderr.decode("mbcs", "ignore") or "创建快捷方式失败")[:120]
    except Exception as e:
        return False, str(e)[:120]


def _blend_col(fg_hex, bg_hex, alpha):
    """按 alpha 把前景色混入背景色，用于在单层 Canvas 上模拟走势线半透明。"""
    a = min(1.0, max(0.0, float(alpha)))
    r1, g1, b1 = int(fg_hex[1:3], 16), int(fg_hex[3:5], 16), int(fg_hex[5:7], 16)
    r2, g2, b2 = int(bg_hex[1:3], 16), int(bg_hex[3:5], 16), int(bg_hex[5:7], 16)
    return "#%02x%02x%02x" % (
        int(round(r2 + (r1 - r2) * a)),
        int(round(g2 + (g1 - g2) * a)),
        int(round(b2 + (b1 - b2) * a)),
    )


# ---------------- Win32：置顶 + 防 Win+D ----------------
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_TOPMOST = 0x00000008
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x0001, 0x0002, 0x0010, 0x0020


_U32 = ctypes.windll.user32
try:
    from ctypes import wintypes
    _U32.GetParent.argtypes = [wintypes.HWND]
    _U32.GetParent.restype = wintypes.HWND
    _U32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _U32.GetWindowLongW.restype = ctypes.c_long
    _U32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    _U32.SetWindowLongW.restype = ctypes.c_long
    _U32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    _U32.SetWindowPos.restype = wintypes.BOOL
    _U32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _U32.ShowWindow.restype = wintypes.BOOL
    _U32.IsIconic.argtypes = [wintypes.HWND]
    _U32.IsIconic.restype = wintypes.BOOL
    _U32.IsWindowVisible.argtypes = [wintypes.HWND]
    _U32.IsWindowVisible.restype = wintypes.BOOL
    # 右键菜单那几个调用必须声明句柄类型：64 位下不声明会把 HWND 截成 32 位，
    # 结果「查得到窗口、顶不上去」，菜单照样被卡片盖住。
    _U32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
    _U32.EnumWindows.restype = wintypes.BOOL
    _U32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _U32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _U32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _U32.GetClassNameW.restype = ctypes.c_int
    _U32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _U32.SetForegroundWindow.restype = wintypes.BOOL
except Exception:
    pass


def get_hwnd(root):
    try:
        h = _U32.GetParent(root.winfo_id())
        return h or root.winfo_id()
    except Exception:
        return 0


def apply_tool_window(hwnd):
    """WS_EX_TOOLWINDOW：不出现在任务栏 / Alt+Tab，且 Win+D(显示桌面) 不会被最小化。"""
    if not hwnd:
        return
    try:
        style = _U32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        new = (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
        if new != style:
            _U32.SetWindowLongW(hwnd, GWL_EXSTYLE, ctypes.c_long(new))
        _U32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0,
                          SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED)
    except Exception:
        pass


    # Tk 的弹出菜单是进程内的「#32768」类窗口，在单窗口下随 root 置顶，不再被子层遮挡。
MENU_CLASS = "#32768"


# ==================================================================
#                              界面
# ==================================================================
class BasisWidget:
    def __init__(self, root):
        self.root = root
        self.cfg = load_cfg()
        self.interval = int(self.cfg.get("interval", REFRESH_SEC) or REFRESH_SEC)
        self.expanded = bool(self.cfg.get("expanded", False))
        self.topmost = bool(self.cfg.get("topmost", True))
        self.alive = True
        self.snap = None
        self.spark = []             # 当日基差 5 分钟曲线 [(HH:MM, 值), ...]
        # 纵轴的当前量程（向上多少 / 向下多少），由 _tick_scale 每分钟慢慢挪过去。
        # None = 还没量过，第一次 _render_spark 会直接吸到目标值。
        self.scale_up = None
        self.scale_dn = None
        self.scale_target = (None, None)
        self._scale_min = None      # 上一次重算目标的分钟号，只在换分钟时重算
        self._scale_job = None
        self.err = None
        self.err_count = 0
        try:
            self.dec = 2 if int(self.cfg.get("decimals", 1)) >= 2 else 1
        except (TypeError, ValueError):
            self.dec = 1
        try:
            self.alpha = min(1.0, max(0.0, float(self.cfg.get("alpha", DEFAULT_ALPHA))))
        except (TypeError, ValueError):
            self.alpha = DEFAULT_ALPHA
        try:
            self.spark_alpha = min(1.0, max(0.0, float(
                self.cfg.get("spark_alpha", DEFAULT_SPARK_ALPHA))))
        except (TypeError, ValueError):
            self.spark_alpha = DEFAULT_SPARK_ALPHA
        self._fnt_cache = {}
        self._btn_items = {}        # 顶部两个按钮的 canvas item（悬停高亮用）
        self.W, self.H = COMPACT_W, COMPACT_H
        self.drag = None
        self.resize = None
        self.autostart_var = None
        self.update = None          # 发现的可用新版本
        self.releases = []          # 最近几个版本（含更新说明），弹窗左右翻页用
        self.upd_idx = 0            # 当前翻到第几个
        self.upd_win = None         # 更新提示小窗
        self._upd_busy = False
        self._updating = False      # 正在下载/安装更新
        self._upd_mode = "info"     # info = 看说明 / progress = 下载中
        self._upd_cancel = False    # 用户点了「取消下载」
        self._upd_done = 0
        self._upd_total = 0
        self._upd_t0 = 0.0
        self._upd_redraw = 0.0
        self._upd_status = ""       # 进度条下方的状态行

        try:
            self.S = min(2.5, max(0.75, float(self.cfg.get("scale", 1.0) or 1.0)))
        except (TypeError, ValueError):
            self.S = 1.0
        if "scale" not in self.cfg:
            # 首次运行：按系统 DPI 放大，125% 屏上默认 1.25 倍，避免字太小
            try:
                self.S = min(2.0, max(1.0, round(root.winfo_fpixels("1i") / 96.0, 2)))
            except Exception:
                self.S = 1.0
        root.overrideredirect(True)
        root.configure(bg=TRANSPARENT_KEY)
        try:
            root.attributes("-transparentcolor", TRANSPARENT_KEY)
        except Exception:
            root.configure(bg=COL["bg"])
        root.attributes("-topmost", bool(self.topmost))

        # ---- 单窗口单 Canvas ----
        # 卡片底色、走势线、文字全部画在同一个 Canvas 上，彻底避免多窗口分层导致的
        # Z 序缝隙、拖动错位以及右键菜单被遮挡问题。走势线透明度由混色模拟。
        self.cv = tk.Canvas(root, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0,
                            width=COMPACT_W, height=COMPACT_H)
        self.cv.place(x=0, y=0, relwidth=1, relheight=1)

        self._apply_alpha()

        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        x = self.cfg.get("x")
        y = self.cfg.get("y")
        if not isinstance(x, int) or not isinstance(y, int) or x < -50 or y < -50 \
                or x > sw - 40 or y > sh - 40:
            x, y = sw - COMPACT_W - 60, 90
        self.pos = [x, y]
        self._last_size = None            # 上一次实际尺寸，用来判断展开时该往哪边长

        self.cv.bind("<Button-1>", self._on_press)
        self.cv.bind("<B1-Motion>", self._on_drag)
        self.cv.bind("<ButtonRelease-1>", self._on_release)
        self.cv.bind("<Double-Button-1>", self._on_double)
        self.cv.bind("<Button-3>", self._on_menu)
        self.cv.bind("<Motion>", self._on_hover)

        self.q = queue.Queue()
        self.feed = Feed(self.q, lambda: self.interval)
        self.spark_feed = SparkFeed(self.q)
        self.feed.start()
        self.spark_feed.start()

        self.hwnd = get_hwnd(root)
        apply_tool_window(self.hwnd)

        self._apply_geometry()
        self.render()
        self.root.after(120, self._poll)
        self.root.after(1000, self._watchdog)
        self.root.after(8000, lambda: self.check_update_async(False))

    # ---------------- 布局 ----------------
    def _fmt_basis(self, v):
        """基差点数：按设置的小数位（默认 1 位，省空间）。"""
        return ("%+." + str(self.dec) + "f") % v

    def _fmt_pct(self, v):
        return "%+.2f%%" % v

    def _size(self):
        n = max(1, len(self.snap["rows"]) if self.snap else 3)
        if self.expanded:
            return EXPANDED_W, 248 + 20 * n
        return COMPACT_W, COMPACT_H

    def _apply_geometry(self, anchor=True):
        """anchor=True：贴边时保持「靠边的那条边」不动，朝屏幕内部长，
        这样点开详情不会把整个面板挤到旁边，收起后也会回到原位。"""
        w, h = self._size()
        w = int(round(w * self.S))
        h = int(round(h * self.S))
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        pad = EDGE_PAD
        pw, ph = self._last_size if self._last_size else (w, h)
        x, y = self.pos[0], self.pos[1]
        if anchor:
            if x + w > sw - pad:                 # 右边放不下 -> 右边缘对齐，向左长
                x = max(pad, min(x + (pw - w), sw - w - pad))
            if y + h > sh - pad:                 # 下边放不下 -> 下边缘对齐，向上长
                y = max(pad, min(y + (ph - h), sh - h - pad))
        if x + w > sw - pad:                     # 屏幕都装不下，只能贴左/上
            x = pad
        if y + h > sh - pad:
            y = pad
        if x < -10:
            x = -10
        if y < -10:
            y = -10
        self._last_size = (w, h)
        self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        try:
            self.root.update_idletasks()
        except Exception:
            pass

    def _font(self, size, weight="normal", family=None):
        """字号一律用「像素」形式（Tk 里负数 = 像素，正数 = 点）。

        1.2.x 用的是点数，Tk 会再乘一次系统 DPI/72：125% 屏上等于放大 1.67 倍，
        再乘本程序的 self.S 就是 S²，卡片只按 S 长，于是 4K/150% 屏上文字互相压住。
        改成像素后文字只随 self.S 线性变化，和卡片同步。
        96/72 = 4/3 是把原来「点」的字号换算成等价的像素，100% 屏视觉不变。
        """
        px = max(1, int(round(size * self.S * 96.0 / 72.0)))
        return (family or FN, -px, weight)

    def _measure(self, text, size, weight="normal", family=None):
        """量一段文字在「内容坐标」里占多宽（不含 S 的外层缩放）。"""
        if not text:
            return 0
        key = (family or FN, size, weight, text)
        f = self._fnt_cache.get(key)
        if f is None:
            px = max(1, int(round(size * 96.0 / 72.0)))
            f = tkfont.Font(root=self.root, family=family or FN, size=-px, weight=weight)
            self._fnt_cache[key] = f
        return f.measure(text)

    def _fit(self, text, size, weight="normal", family=None, avail=None, floor=10):
        """卡片宽度固定后，文字太长就等比缩字号，缩到 floor 为止。"""
        if not text or not avail or avail <= 0:
            return size
        w = self._measure(text, size, weight, family)
        if w <= avail:
            return size
        return max(floor, int(size * avail / float(w)))

    def _round_rect(self, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
               x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
               x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        cv = kw.pop("cv", None) or self.cv
        return cv.create_polygon(pts, smooth=True, splinesteps=20, **kw)

    def _btn(self, x, y, glyph, tag, size=9, fam=None):
        t = self.cv.create_text(x, y, text=glyph, fill=COL["dim"],
                                font=self._font(size, "bold", fam), tags=(tag, "nodrag"))
        self._btn_items[tag] = t

    def _on_hover(self, e):
        """鼠标划过按钮时点亮它。"""
        hit = self._hit(e.x, e.y)
        want = {"close": "btn_close", "toggle": "btn_toggle"}.get(hit)
        for tag, item in self._btn_items.items():
            try:
                self.cv.itemconfigure(item,
                                      fill=COL["fg"] if tag == want else COL["dim"])
            except Exception:
                pass
        try:
            self.cv.configure(cursor="hand2" if hit else "")
        except Exception:
            pass

    # ---------------- 绘制 ----------------
    def render(self):
        cv = self.cv
        cv.delete("all")
        self._btn_items = {}
        W, H = self._size()
        self.W, self.H = W, H
        s = self.snap
        status = self._status()

        # 卡片底色画在最底层
        self._round_rect(0.5, 0.5, W - 0.5, H - 0.5, 12, cv=cv,
                         fill=COL["bg"], outline=COL["line"], width=1)

        # 走势线垫在文字下面（在单层 Canvas 上靠绘制顺序控制前后，透明度由混色模拟）
        self._render_spark(W, H)

        # --- 头部（窄卡片用短标题，展开后位置够宽再显示全名） ---
        dot_col = {"live": COL["ok"], "stale": COL["warn"], "pre": COL["sub"],
                   "error": COL["err"], "init": COL["dim"]}.get(status, COL["dim"])
        cv.create_oval(6, 12, 12, 18, fill=dot_col, outline="")
        # 标题：窄卡也显示全名「鳄鱼派 · 沪深300基差」，放不下就自动缩字号，
        # 不再退回「鳄鱼派」三个字（之前正是因为退回短标题才看着像被截断）。
        htxt = HEAD_TITLE
        hsize = 7.5 if W < 200 else 8.5
        havail = (W - 36) - 15 - 2          # 右边 ▾ 在 W-27，再留一点喘气
        hsize = self._fit(htxt, hsize, "bold", FN, havail, floor=6)
        cv.create_text(15, 15, text=htxt, anchor="w", fill=COL["sub"],
                       font=self._font(hsize, "bold"))
        self._btn(W - 9, 14, "×", "btn_close", 11)
        self._btn(W - 27, 14, "▴" if self.expanded else "▾", "btn_toggle", 9)

        # --- 基差大数字 ---
        pre_open = _pre_open(datetime.datetime.now())
        if s:
            basis = s["basis"]
            col = COL["up"] if basis > 0 else (COL["down"] if basis < 0 else COL["fg"])
            if status == "error":
                col = COL["dim"]
            txt = self._fmt_basis(basis)
            sub = self._fmt_pct(s["basis_pct"])
            sub_col = col
            foot = "%.2f → %.2f" % (s["spot"]["price"], s["wp"])
            tcol = COL["dim"] if status == "pre" else COL["sub"]
            tail = s["data_dt"].strftime("%H:%M")
            if status == "pre":
                tail += "·昨收"
            elif status == "stale":
                if not _in_trading_hours(s["data_dt"]):
                    dt_t = s["data_dt"].time()
                    if dt_t > datetime.time(15, 0):
                        tail = "15:00·收盘"
                    elif datetime.time(11, 30) < dt_t < datetime.time(13, 0):
                        tail = "11:30·午休"
                    else:
                        tail += "·收盘"
                else:
                    tail += "·延迟"
            elif s.get("skew", 0) > 120 or s.get("drop_n", 0) > 0:
                tail += "·不同步"
            if pre_open:
                # 09:30 之前不算基差：期货已切到今日、现货还是昨收，
                # 两边相减正负乱跳，直接显示「未开盘」，昨收口径放在副行。
                txt = "未开盘"
                col = COL["sub"]
                sub = "昨收 " + self._fmt_basis(basis)
                sub_col = COL["dim"]
                foot = ""
                tail = self._fmt_pct(s["basis_pct"])
                tcol = COL["dim"]
        else:
            col, txt = COL["dim"], "--.--"
            if pre_open:
                sub = "未开盘"
            else:
                sub = "获取失败，重试中…" if self.err else "正在获取行情…"
            foot, tail, sub_col, tcol = "", "", COL["dim"], COL["dim"]

        # 大数字：卡片宽度固定，数字变长就自动缩字号（不再撑宽卡片）
        # 「未开盘」是状态词不是数字：用正文字体、字号压到标签一档，
        # 不然三个汉字会比 +71.8 还抢眼，把整张卡顶满。
        is_word = (txt == "未开盘")
        big_fam = FN if is_word else FNUM
        big_size = 13 if is_word else 29
        big_size = self._fit(txt, big_size, "bold", big_fam, W - 2 * NUM_PAD, floor=9)
        cv.create_text(W / 2.0, 50, text=txt, fill=col, anchor="center",
                       font=self._font(big_size, "bold", big_fam))
        # 底部一行：左段（百分比 / 昨收）· 右段（时间）· 中间够宽才塞「现货→加权」
        # 两段先按各自基准字号量宽，合起来放不下就按同一比例一起缩，
        # 这样任何极端数字都不会让左右两段压在一起（之前只缩左段，右段仍会顶上去）。
        # 左下角要压一个「最低基差」，底部这行百分比得给它让出左边那一格，
        # 否则两个数字会叠在一起（72 贴最底，百分比往右移）。
        _b, _hi, _lo = self._spark_extremes()
        if _lo is not None:
            _ltxt = self._fmt_basis(_lo)
            _lsz = self._fit(_ltxt, 5.5, "bold", FNUM, 44, floor=4.0)
            self._foot_inset = self._measure(_ltxt, _lsz, "bold", FNUM) + 5
        else:
            self._foot_inset = 0
        lx, rx = 6 + getattr(self, "_foot_inset", 0), W - 6
        span = (rx - lx) - 8
        sub_size, tail_size = 8.5, 7.0
        if tail:
            sw = self._measure(sub, sub_size, "bold", FN) if sub else 0
            tw = self._measure(tail, tail_size, "normal", FNUM)
            if sw + tw > span and sw + tw > 0:
                # 0.92 是安全余量：_measure 量的是字宽，Canvas bbox 还会再胖一点，
                # 卡到刚好等于 span 时两边仍会擦到，所以留 8% 空。
                k = span * 0.92 / float(sw + tw)
                sub_size = max(5.5, sub_size * k)
                tail_size = max(5.5, tail_size * k)
        if s is None:
            cv.create_text(W / 2.0, COMPACT_FOOT_Y, text=sub, fill=sub_col, anchor="center",
                           font=self._font(sub_size, "bold"))
        else:
            sub_w = self._measure(sub, sub_size, "bold", FN) if sub else 0
            tail_w = self._measure(tail, tail_size, "normal", FNUM) if tail else 0
            if sub:
                cv.create_text(lx, COMPACT_FOOT_Y, text=sub, fill=sub_col, anchor="w",
                               font=self._font(sub_size, "bold"))
            if tail:
                cv.create_text(rx, COMPACT_FOOT_Y, text=tail, fill=tcol, anchor="e",
                               font=self._font(tail_size, family=FNUM))
            room = (rx - lx) - sub_w - tail_w - 10
            if foot and self._measure(foot, 7.5, "normal", FNUM) <= room:
                cv.create_text(W / 2.0, COMPACT_FOOT_Y, text=foot, fill=tcol, anchor="center",
                               font=self._font(7.5, family=FNUM))

        if self.expanded:
            self._render_detail(W)

        # 右下角缩放抓手（三道斜线，拖它就能整体放大/缩小）
        # 原来从 (W-9,H-9) 起画 6px 长，斜线末端顶到 y≈83，正好啃掉 y=84
        # 那行「15:35·收盘」的字尾。缩到 3px、整体再往角里收 4px。
        for k in range(3):
            x2, y2 = W - 5 - k * 3, H - 5 - k * 3
            cv.create_line(x2 - 3, y2, x2, y2 - 3,
                           fill="#43506b", width=1, capstyle="round")

        if self.S != 1.0:
            cv.scale("all", 0, 0, self.S, self.S)

    # ---------- 纵轴量程：每分钟慢慢校准到「最高点贴顶、最低点贴底」 ----------
    def _scale_target_for(self, vals):
        """窗口内极值 → 目标量程 (顶, 底)。

        纵轴不再以开盘基差为 0 分上下两段，而是直接按「面板内这一小时的真实
        最高 / 最低」铺满整个走势区：最高点贴顶、最低点贴底，趋势线因此被拉高，
        小波动也看得出形状。两侧各留 6% 余量，避免曲线正好压在边框上。

        为什么不用「取整档位」：取整会让量程在档位边界上整段跳一格，
        而主人要的是「慢慢挪」。这里直接取真实极值 + 余量，
        平滑交给 _scale_tick 做——目标变了也只是缓缓滑过去。
        """
        vs = list(vals)
        if not vs:
            return None, None
        hi = max(vs)
        lo = min(vs)
        # 波动小到几乎没有时，别把 0.1 的噪声放大成锯齿：至少给 SCALE_MIN_SPAN 的高度
        if hi - lo < SCALE_MIN_SPAN:
            mid = (hi + lo) / 2.0
            hi = mid + SCALE_MIN_SPAN / 2.0
            lo = mid - SCALE_MIN_SPAN / 2.0
        pad = (hi - lo) * SCALE_SLACK_PAD
        return hi + pad, lo - pad

    def _scale_kick(self):
        """按需启动校准动画：已经在跑就不重复排。"""
        if self._scale_job is None and self.alive:
            self._scale_job = self.root.after(SCALE_TICK_MS, self._scale_tick)

    def _scale_tick(self):
        """一帧：当前量程向目标量程靠拢。量程一动就重画一遍曲线。"""
        self._scale_job = None
        if not self.alive:
            return
        tu, td = self.scale_target
        if tu is None or self.scale_up is None:
            return
        mu = tu - self.scale_up
        md = td - self.scale_dn
        # 差值已经小到画不出来（<0.3px）就直接吸过去，避免永远在抖。
        # 收敛这一帧用 -1 占住 _scale_job，render() 里的 _scale_kick 就不会再排下一帧。
        if abs(mu) < 1e-3 and abs(md) < 1e-3:
            self.scale_up, self.scale_dn = tu, td
            self._scale_job = -1
            try:
                self.render()
            finally:
                self._scale_job = None
            return
        self.scale_up += mu * SCALE_EASE
        self.scale_dn += md * SCALE_EASE
        self.render()
        self._scale_kick()

    def _spark_extremes(self):
        """返回走势窗口内（含活动点）的最高 / 最低基差文本，供左上、左下两处标注用。

        和 _render_spark 用同一套滚动窗口算法，所以标注画在哪一帧都对得上曲线。
        """
        pts = list(self.spark or [])
        if len(pts) < 2:
            return None, None, None
        base = float(pts[0][1])
        tv = _sess_min_f(datetime.datetime.now())
        if tv is None:
            tv = _sess_min(pts[-1][0])
        if tv is None:
            tv = 0.0
        lo = float(SPARK_WINDOW - SPARK_LEAD)
        hi = float(SESS_MIN - SPARK_WINDOW)
        L = min(max(tv - lo, 0.0), hi)
        vals = []
        for hhmm, v in pts:
            i = _sess_min(hhmm)
            if i is None or i < L - 1e-6:
                continue
            vals.append(float(v))
        s = self.snap
        if s:
            vals.append(float(s["basis"]))
        if not vals:
            return None, None, None
        return base, max(vals), min(vals)

    def _render_spark(self, W, H, live_only=False):
        """当日基差分时线：按行情软件的规矩画，垫在大数字后面。

        旧版是「把当天所有点按序号均分横轴」，所以每刷新一次、点数一变，
        整条曲线的形状就跟着重排，看起来像乱变。现在改成：

          · 横轴只显示最近 1 小时（60 分钟滚动窗口），09:30 从最左开始长，
            活动点走到窗口右侧剩 6 分钟的位置（≈90%）后整条线开始左移，
            14:54 窗口右沿顶到 15:00 收盘就停住，最后 6 分钟活动点走到右边缘
          · 纵轴以「开盘那一刻的基差」为 0，画的是当日基差相对开盘的涨落
          · 左右顶到卡片边缘，底边贴着底部文字行的下沿
          · 不填面积、不画 0 轴，只留一条线；最高 / 最低基差贴左右角
        """
        cv = self.cv
        spark_col = _blend_col(SPARK_COL, COL["bg"], self.spark_alpha)
        x1, x2 = 0, W
        y1 = SPARK_TOP
        y2 = COMPACT_H - 15        # 贴住底部文字行的下沿，不留悬空的黑边
        if x2 - x1 < 16 or y2 - y1 < 8:
            return
        pts = list(self.spark or [])
        if len(pts) < 2:
            cv.create_line(x1, (y1 + y2) / 2.0, x2, (y1 + y2) / 2.0,
                           fill=COL["line"], width=1, dash=(2, 4))
            return

        base = float(pts[0][1])

        # --- 滚动窗口：左沿 L，右沿 L+SPARK_WINDOW ---
        tv = _sess_min_f(datetime.datetime.now())
        if tv is None:                     # 盘外 / 盘前：窗口钉在最后一根上
            tv = _sess_min(pts[-1][0])
        if tv is None:
            tv = 0.0
        lo = float(SPARK_WINDOW - SPARK_LEAD)
        hi = float(SESS_MIN - SPARK_WINDOW)
        L = min(max(tv - lo, 0.0), hi)

        def px(i):
            return x1 + (x2 - x1) * (i - L) / float(SPARK_WINDOW)

        xs, ys = [], []
        for hhmm, v in pts:
            i = _sess_min(hhmm)
            if i is None or i < L - 1e-6:
                continue
            xs.append(px(i))
            ys.append(float(v) - base)

        # 活动点：当前时刻 + 当前基差，跟着 3 秒一次的刷新跳
        s = self.snap
        live = None
        if s and tv is not None:
            live = (px(min(tv, L + SPARK_WINDOW)), float(s["basis"]) - base)

        n = len(ys)
        if n < 2 and live is None:
            cv.create_line(x1, (y1 + y2) / 2.0, x2, (y1 + y2) / 2.0,
                           fill=COL["line"], width=1, dash=(2, 4))
            return

        # 纵轴量程：直接取「面板内这一小时的真实最高 / 最低」铺满走势区，
        # 最高点贴顶、最低点贴底，趋势线被拉高，小波动也看得出来。
        # 目标值每分钟只重算一次（跟着分钟走），实际值由 _scale_tick 分帧挪过去，
        # 所以曲线是缓缓移动的，不会跟着每 3 秒的行情一跳一跳。
        span_vals = list(ys) + ([live[1]] if live else [])
        cur_min = int(tv)
        if (self.scale_up is None or self._scale_min != cur_min):
            self._scale_min = cur_min
            self.scale_target = self._scale_target_for(span_vals)
        if self.scale_up is None or self.scale_dn is None:
            self.scale_up, self.scale_dn = self.scale_target
        top, bot = self.scale_up, self.scale_dn
        span = float(top - bot) or 1.0

        def py(v):
            # 线性映射：top 在 y1，bot 在 y2，中间按比例
            return y2 - (v - bot) * (y2 - y1) / span

        # 校准动画：把「还要挪多少」交给 _scale_tick 分帧完成（render 里排，
        # 避免在画到一半的时候重入 render）
        tu, td = self.scale_target
        if tu is not None and td is not None and (
                abs(tu - top) > 1e-3 or abs(td - bot) > 1e-3):
            self._scale_kick()

        # 曲线 + 活动点合成一条折线再描，收尾不会缺一格
        line_x = list(xs)
        line_y = [py(v) for v in ys]
        if live:
            line_x.append(live[0])
            line_y.append(py(live[1]))

        if len(line_x) >= 2:
            poly = []
            for i in range(len(line_x)):
                poly.extend([line_x[i], line_y[i]])
            cv.create_line(*poly, fill=spark_col, width=2.4, joinstyle="round")

        # 0 轴和面积都不画了，只留一条线；曲线本身铺满走势区
        # 左上角标当日最高基差、左下角标最低基差（都是绝对基差，不是相对开盘）
        vmax = max(span_vals) if span_vals else 0.0
        vmin = min(span_vals) if span_vals else 0.0
        htxt = self._fmt_basis(base + vmax)
        ltxt = self._fmt_basis(base + vmin)
        # 字号 5.5 而不是 6.0：再大就会压到走势线本身，这块地方只有 40px 宽
        hsize = self._fit(htxt, 5.5, "bold", FNUM, 44, floor=4.0)
        lsize = self._fit(ltxt, 5.5, "bold", FNUM, 44, floor=4.0)
        # 标注画在文字层（实心），不跟着「走势线不透明度」一起变淡
        tcv = self.cv
        tcv.create_text(x1 + 1.5, y1, text=htxt, anchor="nw", fill="#ff9d9d",
                        font=self._font(hsize, "bold", FNUM))
        # 最低基差贴着卡片最底边，和左下角百分比同一水平线，横向错开不打架
        tcv.create_text(x1 + 1.5, COMPACT_H - 1, text=ltxt, anchor="sw",
                        fill="#5ff0ac", font=self._font(lsize, "bold", FNUM))

        # 最新点：红点（去掉原来的最高 / 最低两个点）
        if live:
            lx2_, ly2_ = live[0], py(live[1])
            cx = min(max(lx2_, 2.0), W - 2.0)
            cv.create_oval(cx - 2.2, ly2_ - 2.2, cx + 2.2, ly2_ + 2.2,
                           fill=COL["up"], outline="")

    def _render_detail(self, W):
        cv = self.cv
        s = self.snap
        y = COMPACT_H

        cv.create_line(14, y + 8, W - 14, y + 8, fill=COL["line"])

        def row_label(x, yy, text, col=COL["sub"], size=9, weight="normal", anchor="w", fam=None):
            cv.create_text(x, yy, text=text, fill=col, anchor=anchor,
                           font=self._font(size, weight, fam))

        if not s:
            row_label(W / 2.0, y + 40, "等待行情数据…", COL["dim"], 9, anchor="center")
            return

        sp = s["spot"]
        # 现货
        cv.create_text(16, y + 30, text="现货", anchor="w", fill=COL["dim"],
                       font=self._font(8))
        cv.create_text(46, y + 30, text="%.2f" % sp["price"], anchor="w", fill=COL["fg"],
                       font=self._font(11, "bold", FNUM))
        schg = sp["price"] - sp["preclose"]
        spct = schg / sp["preclose"] * 100 if sp["preclose"] else 0.0
        scol = COL["up"] if schg > 0 else (COL["down"] if schg < 0 else COL["sub"])
        cv.create_text(W - 16, y + 30, text="%+.2f  %+.2f%%" % (schg, spct), anchor="e",
                       fill=scol, font=self._font(9, family=FNUM))
        row_label(16, y + 50,
                  "开 %.2f   高 %.2f   低 %.2f" % (sp["open"], sp["high"], sp["low"]),
                  COL["dim"], 7.5)

        # 期货加权
        cv.create_text(16, y + 76, text="加权", anchor="w", fill=COL["dim"],
                       font=self._font(8))
        cv.create_text(46, y + 76, text="%.2f" % s["wp"], anchor="w", fill=COL["fg"],
                       font=self._font(11, "bold", FNUM))
        wcol = COL["up"] if s["wp_chg"] > 0 else (COL["down"] if s["wp_chg"] < 0 else COL["sub"])
        cv.create_text(W - 16, y + 76, text="%+.2f  %+.2f%%" % (s["wp_chg"], s["wp_chg_pct"]),
                       anchor="e", fill=wcol, font=self._font(9, family=FNUM))

        cv.create_line(14, y + 92, W - 14, y + 92, fill=COL["line"])

        # 合约表
        c_px, c_price, c_chg, c_oi = 16, 120, 172, 232
        hy = y + 106
        row_label(c_px, hy, "合约", COL["dim"], 7.5)
        row_label(c_price, hy, "最新", COL["dim"], 7.5, anchor="e")
        row_label(c_chg, hy, "涨跌", COL["dim"], 7.5, anchor="e")
        row_label(c_oi, hy, "持仓", COL["dim"], 7.5, anchor="e")
        row_label(W - 16, hy, "权重", COL["dim"], 7.5, anchor="e")

        ry = y + 124
        for r in s["rows"]:
            rcol = COL["up"] if r["chg"] > 0 else (COL["down"] if r["chg"] < 0 else COL["sub"])
            row_label(c_px, ry, r["code"], COL["fg"], 8.5, "bold", fam=FNUM)
            row_label(c_price, ry, "%.2f" % r["price"], COL["fg"], 8.5, anchor="e", fam=FNUM)
            row_label(c_chg, ry, "%+.2f" % r["chg"], rcol, 8.5, anchor="e", fam=FNUM)
            row_label(c_oi, ry, "{:,}".format(int(r["oi"])), COL["sub"], 8.5, anchor="e", fam=FNUM)
            row_label(W - 16, ry, "%.1f%%" % (r["w"] * 100), COL["sub"], 8.5, anchor="e", fam=FNUM)
            ry += 20

        dy = ry + 2
        cv.create_line(14, dy, W - 14, dy, fill=COL["line"])
        amt = (" · 成交 %.0f亿" % (sp["amount"] / 1e8)) if sp.get("amount") else ""
        cv.create_text(W / 2.0, dy + 16,
                       text="持仓量加权(文华口径)%s · %ds" % (amt, self.interval),
                       fill=COL["dim"], anchor="center", font=self._font(7))

    # ---------------- 状态 / 数据轮询 ----------------
    def _status(self):
        if self.err and (self.snap is None or self.err_count >= 3):
            return "error"
        if self.snap is None:
            return "init"
        return self.snap.get("phase") or ("live" if self.snap.get("live") else "stale")

    def _poll(self):
        if not self.alive:
            return
        dirty = False
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "data":
                    self.snap = payload
                    self.err, self.err_count = None, 0
                    dirty = True
                elif kind == "spark":
                    self.spark = payload or []
                    dirty = True
                elif kind == "update":
                    self._on_update_info(payload[0], payload[1])
                elif kind == "progress":
                    self._upd_done, self._upd_total = payload
                    self._refresh_progress()
                elif kind == "installing":
                    self._on_upd_installing()
                elif kind == "upd_cancel":
                    self._on_upd_cancelled()
                elif kind == "upderr":
                    self._on_upd_err(payload)
                elif kind == "quit":
                    self.close()
                    return
                else:
                    self.err_count += 1
                    self.err = payload
                    dirty = True
        except queue.Empty:
            pass
        if dirty:
            if self._size() != (self.W, self.H):
                self._apply_geometry()
            self.render()
        self.root.after(180, self._poll)

    def _watchdog(self):
        """Win+D / 被其它窗口压下去时，自动把浮窗重新显示并置顶。"""
        if not self.alive:
            return
        try:
            if self.topmost and self.hwnd:
                if _U32.IsIconic(self.hwnd):
                    _U32.ShowWindow(self.hwnd, 9)          # SW_RESTORE
                elif not _U32.IsWindowVisible(self.hwnd):
                    _U32.ShowWindow(self.hwnd, 4)          # SW_SHOWNOACTIVATE
                if not (_U32.GetWindowLongW(self.hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST):
                    _U32.SetWindowPos(self.hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0,
                                      SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        except Exception:
            pass
        self.root.after(900, self._watchdog)

    # ---------------- 交互 ----------------
    def _hit(self, x, y):
        """返回命中的按钮名：'close' / 'toggle' / 'grip' / None"""
        s = self.S
        W = self.W * s
        H = self.H * s
        if x >= W - 22 * s and y >= H - 22 * s:
            return "grip"
        if abs(x - (W - 9 * s)) <= 9 * s and abs(y - 14 * s) <= 9 * s:
            return "close"
        if abs(x - (W - 27 * s)) <= 9 * s and abs(y - 14 * s) <= 9 * s:
            return "toggle"
        return None

    def _on_press(self, e):
        hit = self._hit(e.x, e.y)
        if hit == "close":
            self.close()
            return
        if hit == "toggle":
            self.toggle()
            return
        if hit == "grip":
            self.resize = (e.x_root, e.y_root, self.S)
            return
        self.drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def _on_drag(self, e):
        if self.resize is not None:
            x0, y0, s0 = self.resize
            bw, bh = self._size()
            dx, dy = e.x_root - x0, e.y_root - y0
            if abs(dx) >= abs(dy):
                ns = (bw * s0 + dx) / float(bw)
            else:
                ns = (bh * s0 + dy) / float(bh)
            # 拖到什么程度就长多大，但不许把窗口顶出屏幕（左上角固定不动）
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            ns = min(ns, (sw - EDGE_PAD - self.root.winfo_x()) / float(bw),
                     (sh - EDGE_PAD - self.root.winfo_y()) / float(bh))
            ns = min(2.5, max(0.75, ns))
            if abs(ns - self.S) >= 0.005:
                self.S = round(ns, 3)
                self._apply_geometry(anchor=False)
                self.render()
            return
        if self.drag is None:
            return
        x = e.x_root - self.drag[0]
        y = e.y_root - self.drag[1]
        self.pos = [x, y]
        self.root.geometry("+%d+%d" % (x, y))

    def _on_release(self, e):
        if self.resize is not None:
            self.resize = None
            self.cfg["scale"] = self.S
            save_cfg(self.cfg)
        if self.drag is not None:
            self.cfg["x"], self.cfg["y"] = self.pos[0], self.pos[1]
            save_cfg(self.cfg)
        self.drag = None

    def _on_double(self, e):
        if self._hit(e.x, e.y):
            return
        self.toggle()

    def toggle(self):
        self.expanded = not self.expanded
        self.cfg["expanded"] = self.expanded
        save_cfg(self.cfg)
        self._apply_geometry(anchor=True)     # 贴边展开时朝屏幕里长，不把面板挤走
        self.render()

    def _build_menu(self):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label=APP_TITLE, state="disabled")
        if self.update:
            m.add_command(label="⬆ 新版本 v%s · 点此更新" % self.update["version"],
                          command=self.do_update)
        else:
            m.add_command(label="检查更新（当前 v%s）" % APP_VERSION,
                          command=lambda: self.check_update_async(True))
        m.add_separator()
        m.add_command(label="收起详情" if self.expanded else "展开详情", command=self.toggle)
        m.add_separator()
        sub = tk.Menu(m, tearoff=0)
        for iv in INTERVAL_CHOICES:
            sub.add_radiobutton(label="%d 秒" % iv, value=iv,
                                command=lambda v=iv: self.set_interval(v))
        m.add_cascade(label="刷新间隔（当前 %ds）" % self.interval, menu=sub)
        m.add_command(label="立即刷新", command=self.refresh_now)
        dsub = tk.Menu(m, tearoff=0)
        for dv in DEC_CHOICES:
            dsub.add_radiobutton(label="%d 位小数" % dv, value=dv,
                                 command=lambda v=dv: self.set_decimals(v))
        m.add_cascade(label="小数点位数（当前 %d 位）" % self.dec, menu=dsub)
        asub = tk.Menu(m, tearoff=0)
        for av in ALPHA_CHOICES:
            asub.add_radiobutton(label="%d%%" % int(round(av * 100)), value=av,
                                 command=lambda v=av: self.set_alpha(v))
        m.add_cascade(label="窗口不透明度（当前 %d%%）" % int(round(self.alpha * 100)), menu=asub)
        ssub = tk.Menu(m, tearoff=0)
        for sv in SPARK_ALPHA_CHOICES:
            ssub.add_radiobutton(label="%d%%" % int(round(sv * 100)), value=sv,
                                 command=lambda v=sv: self.set_spark_alpha(v))
        m.add_cascade(label="走势线不透明度（当前 %d%%）" % int(round(self.spark_alpha * 100)),
                      menu=ssub)
        m.add_separator()

        topvar = tk.BooleanVar(value=self.topmost)
        m.add_checkbutton(label="始终置顶", variable=topvar, command=lambda: self.set_topmost(topvar.get()))
        autov = tk.BooleanVar(value=autostart_enabled())
        m.add_checkbutton(label="开机自启动", variable=autov,
                          command=lambda: self.set_autostart(autov.get()))
        m.add_command(label="回到屏幕右上角", command=self.reset_pos)
        m.add_separator()
        m.add_command(label="退出", command=self.close)
        return m

    def _on_menu(self, e):
        m = self._build_menu()
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def set_interval(self, v):
        self.interval = int(v)
        self.cfg["interval"] = self.interval
        save_cfg(self.cfg)
        self.feed.kick()
        self.render()

    def set_decimals(self, v):
        self.dec = 2 if int(v) >= 2 else 1
        self.cfg["decimals"] = self.dec
        save_cfg(self.cfg)
        self.render()

    def _apply_alpha(self):
        a = min(1.0, max(0.0, float(self.alpha)))
        try:
            self.root.attributes("-alpha", a)      # 卡片底色层
        except Exception:
            pass

    def set_alpha(self, v):
        """窗口不透明度：单窗口下直接作用于整个浮窗。"""
        self.alpha = min(1.0, max(0.0, float(v)))
        self.cfg["alpha"] = self.alpha
        save_cfg(self.cfg)
        self._apply_alpha()

    def set_spark_alpha(self, v):
        """走势线不透明度：通过与底色混色实现，重绘即可生效。"""
        self.spark_alpha = min(1.0, max(0.0, float(v)))
        self.cfg["spark_alpha"] = self.spark_alpha
        save_cfg(self.cfg)
        self.render()

    def refresh_now(self):
        self.feed.kick()
        self.spark_feed.kick(force=True)

    # ---------------- 在线更新 ----------------
    def check_update_async(self, manual=False):
        if self._upd_busy:
            return
        self._upd_busy = True

        def job():
            try:
                rels = fetch_releases(force=manual)
            except Exception as e:
                rels = ("err", str(e))
            if isinstance(rels, tuple):
                self.q.put(("upderr", rels[1]))
            else:
                self.q.put(("update", (rels, manual)))

        threading.Thread(target=job, daemon=True).start()

    def _on_update_info(self, rels, manual):
        self._upd_busy = False
        if not rels:
            if manual:
                messagebox.showinfo(APP_NAME, "没查到 Release：可能没发布，或网络连不上 GitHub。")
            return
        latest = rels[0]
        if _ver_tuple(latest["version"]) <= _ver_tuple(APP_VERSION):
            if manual:
                messagebox.showinfo(APP_NAME, "当前已是最新版本 v%s。" % APP_VERSION)
            return
        if not manual and self.cfg.get("skip_version") == latest["version"]:
            return
        self.releases = rels
        self.upd_idx = 0
        self.update = latest
        self._show_update_popup()

    def _show_update_popup(self):
        if not self.releases:
            return
        if self.upd_win is not None:
            try:
                self.upd_win.destroy()
            except Exception:
                pass
            self.upd_win = None
        w, h = int(UPD_W * self.S), int(UPD_H * self.S)
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=TRANSPARENT_KEY)
        try:
            win.attributes("-transparentcolor", TRANSPARENT_KEY)
        except Exception:
            win.configure(bg=COL["bg"])
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        # 用窗口的实际位置（贴边展开时 self.pos 可能和真实坐标不一样）
        try:
            wx, wy = self.root.winfo_x(), self.root.winfo_y()
            ww, wh = self.root.winfo_width(), self.root.winfo_height()
        except Exception:
            wx, wy, ww = self.pos[0], self.pos[1], int(self.W * self.S)
            wh = int(self.H * self.S)
        x = max(0, min(wx, sw - w))
        y = wy + wh + 8
        if y + h > sh - 40:
            y = max(0, wy - h - 8)
        win.geometry("%dx%d+%d+%d" % (w, h, x, y))

        cv = tk.Canvas(win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        cv.bind("<Button-1>", self._on_upd_click)
        self._upd_cv = cv
        self.upd_win = win
        self._render_upd_popup()
        # 先画完再挂图标，保证首帧就有内容
        try:
            _apply_icon(win)
        except Exception:
            pass

    def _render_upd_popup(self):
        cv = self._upd_cv
        if cv is None or not self.releases:
            return
        cv.delete("all")
        if self._upd_mode == "progress":
            self._render_upd_progress(cv)
            if self.S != 1.0:
                cv.scale("all", 0, 0, self.S, self.S)
            return
        w, h = UPD_W, UPD_H
        it = self.releases[self.upd_idx]
        newest = (self.upd_idx == 0)
        self._round_rect_cv(cv, 0.5, 0.5, w - 0.5, h - 0.5, 10,
                            fill=COL["bg2"], outline=COL["line"], width=1)
        title = ("发现新版本 v%s" % it["version"]) if newest else ("v%s · 更新说明" % it["version"])
        cv.create_text(14, 20, text=title, anchor="w", fill=COL["fg"],
                       font=self._font(10, "bold"))
        cv.create_text(w - 16, 19, text="×", fill=COL["dim"],
                       font=self._font(11, "bold"), tags=("close",))
        meta = [x for x in (it.get("date"), "最新" if newest else
                            ("当前安装版" if it["version"] == APP_VERSION else "")) if x]
        cv.create_text(14, 38, text=" · ".join(meta), anchor="w", fill=COL["dim"],
                       font=self._font(7))

        by = h - 40
        notes = it.get("notes") or "（这个版本没填更新说明）"
        tid = cv.create_text(14, 54, text=notes, anchor="nw", width=w - 28,
                             justify="left", fill=COL["sub"], font=self._font(8))
        for _ in range(14):                      # 说明太长就截断，别压到按钮上
            try:
                bb = cv.bbox(tid)
            except Exception:
                break
            if not bb or bb[3] <= by - 10:
                break
            notes = notes[:max(14, int(len(notes) * 0.86))].rstrip() + "…"
            cv.itemconfigure(tid, text=notes)
        self._popup_msg = tid

        self._popup_btn(cv, 14, by, 128, by + 26,
                        "立即更新" if newest else "打开网页",
                        COL["ok"] if newest else COL["sub"])
        self._popup_btn(cv, 134, by, 206, by + 26, "以后再说", COL["dim"])
        cv.create_text(232, by + 13, text="‹", tags=("prev",),
                       fill=COL["fg"] if self.upd_idx > 0 else COL["dim"],
                       font=self._font(13, "bold"))
        cv.create_text(258, by + 13, text="%d / %d" % (self.upd_idx + 1, len(self.releases)),
                       fill=COL["dim"], font=self._font(7))
        cv.create_text(300, by + 13, text="›", tags=("next",),
                       fill=COL["fg"] if self.upd_idx < len(self.releases) - 1 else COL["dim"],
                       font=self._font(13, "bold"))
        if self.S != 1.0:
            cv.scale("all", 0, 0, self.S, self.S)

    def _refresh_progress(self):
        now = time.time()
        if now - self._upd_redraw < 0.08:      # 刷新节流，别把界面刷爆
            return
        self._upd_redraw = now
        if self.upd_win is None:
            return
        try:
            self._render_upd_popup()
        except Exception:
            pass

    def _render_upd_progress(self, cv):
        w, h = UPD_W, UPD_H
        it = self.releases[0]
        total = float(self._upd_total or 0)
        done = float(min(self._upd_done, total)) if total else float(self._upd_done)
        ratio = (done / total) if total > 0 else 0.0
        ratio = max(0.0, min(1.0, ratio))
        self._round_rect_cv(cv, 0.5, 0.5, w - 0.5, h - 0.5, 10,
                            fill=COL["bg2"], outline=COL["line"], width=1)
        cv.create_text(14, 20, text="正在更新到 v%s" % it.get("version", ""),
                       anchor="w", fill=COL["fg"], font=self._font(10, "bold"))
        cv.create_text(w / 2.0, 62, text="%d%%" % int(round(ratio * 100)),
                       anchor="center", fill=COL["fg"], font=self._font(22, "bold", FNUM))
        bx1, bx2, by1, by2 = 20, w - 20, 90, 98
        self._round_rect_cv(cv, bx1, by1, bx2, by2, 4,
                            fill="#1b2230", outline="", width=0)
        if ratio > 0.001:
            self._round_rect_cv(cv, bx1, by1, bx1 + max(8.0, (bx2 - bx1) * ratio), by2, 4,
                                fill=COL["ok"], outline="", width=0)

        def _mb(n):
            return "%.1f" % (n / 1048576.0)
        speed = ""
        el = time.time() - (self._upd_t0 or time.time())
        if el > 0.8 and done < total:
            speed = "   ·   %.1f MB/s" % (done / 1048576.0 / el)
        cv.create_text(20, 114, anchor="w", fill=COL["sub"], font=self._font(8),
                       text="%s / %s MB%s" % (_mb(done), _mb(total), speed))
        if ratio >= 0.999:
            cv.create_text(w / 2.0, h - 56,
                           text=self._upd_status or "下载完成，正在重启…",
                           anchor="center", fill=COL["ok"], font=self._font(8))
        else:
            self._popup_btn(cv, w / 2.0 - 52, h - 44, w / 2.0 + 52, h - 16,
                            "取消", COL["dim"])
        self._popup_msg = None

    def _on_upd_click(self, e):
        s = self.S or 1.0
        ex, ey = e.x / s, e.y / s          # 画布按 S 整体放大过，判断前先缩回来
        w, h = UPD_W, UPD_H
        if self._upd_mode == "progress":   # 下载中只认「取消」按钮
            if h - 48 <= ey <= h - 12 and abs(ex - w / 2.0) <= 60:
                self._on_upd_cancel_click()
            return
        by = h - 40
        if by <= ey <= by + 26:
            if 14 <= ex <= 128:
                if self.upd_idx == 0:
                    self.update = self.releases[0]
                    self.do_update()
                else:
                    webbrowser.open(self.releases[self.upd_idx]["url"])
                return
            if 134 <= ex <= 206:
                self.cfg["skip_version"] = self.releases[0]["version"]
                save_cfg(self.cfg)
                self._close_upd_popup()
                return
            if 212 <= ex <= 246:
                if self.upd_idx > 0:
                    self.upd_idx -= 1
                    self._render_upd_popup()
                return
            if ex >= 282:
                if self.upd_idx < len(self.releases) - 1:
                    self.upd_idx += 1
                    self._render_upd_popup()
                return
        if ex >= w - 30 and ey <= 34:
            self._close_upd_popup()


    def _round_rect_cv(self, cv, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
               x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
               x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return cv.create_polygon(pts, smooth=True, splinesteps=20, **kw)

    def _popup_btn(self, cv, x1, y1, x2, y2, text, col):
        self._round_rect_cv(cv, x1, y1, x2, y2, 7, fill=COL["line"], outline="")
        return cv.create_text((x1 + x2) / 2.0, (y1 + y2) / 2.0, text=text,
                              fill=col, font=self._font(8, "bold"))

    def _close_upd_popup(self):
        if self.upd_win is not None:
            try:
                self.upd_win.destroy()
            except Exception:
                pass
            self.upd_win = None

    def do_update(self):
        info = self.update
        if not info:
            return
        if self._updating:          # 防止重复点，两个线程同时写同一个临时文件会把它写坏
            return
        if not getattr(sys, "frozen", False):
            webbrowser.open(info["url"])
            self._close_upd_popup()
            messagebox.showinfo(APP_NAME, "当前是源码模式，已在浏览器打开下载页。\n"
                                          "（用 exe 运行时可以自动更新）")
            return
        if not info.get("exe"):
            webbrowser.open(info["url"])
            self._close_upd_popup()
            return
        self._updating = True
        self._upd_mode = "progress"
        self._upd_cancel = False
        self._upd_done = 0
        self._upd_total = int(info.get("size") or 0)
        self._upd_t0 = time.time()
        self._upd_status = ""          # 清掉上一轮的「正在安装」
        self._render_upd_popup()
        threading.Thread(target=self._do_self_update, args=(info,), daemon=True).start()

    def _upd_progress(self, done, total):
        """下载进度回调（跑在下载线程里，只往队列丢，界面在主线程刷）。"""
        self.q.put(("progress", (done, total)))

    def _upd_cancelled(self):
        return bool(self._upd_cancel)

    def _do_self_update(self, info):
        try:
            tmp = os.path.join(tempfile.gettempdir(),
                               "hs300_update_%s_%d.exe" % (info["version"], os.getpid()))
            download_release_asset(info, tmp,
                                   on_progress=self._upd_progress,
                                   should_cancel=self._upd_cancelled)
            # 下载完 -> 先切到「正在安装」，让用户看到进度条走满
            self.q.put(("progress", (os.path.getsize(tmp), os.path.getsize(tmp))))
            self.q.put(("installing", None))
            time.sleep(0.5)
            # 装到旧 exe 旁边、用带版本号的新文件名：
            # 绝不覆盖正在运行的自己（覆盖会让新进程读到半截文件，报 python313.dll 解压失败）
            src_exe = os.path.abspath(sys.executable)
            target_dir = os.path.dirname(src_exe)
            new_exe = os.path.join(target_dir,
                                   "eyupai-hs300-basis-v%s.exe" % info["version"])
            if os.path.abspath(new_exe).lower() == src_exe.lower():
                new_exe = os.path.join(target_dir,
                                       "eyupai-hs300-basis-v%s-new.exe" % info["version"])
            shutil.copyfile(tmp, new_exe)
            if os.path.getsize(new_exe) != os.path.getsize(tmp):
                raise RuntimeError("复制不完整")
            _release_single_instance()
            subprocess.Popen([new_exe, "--updated"], cwd=target_dir, close_fds=True)
            self.q.put(("quit", None))
        except Exception as e:
            if "已取消" in str(e):
                self.q.put(("upd_cancel", None))
            else:
                self.q.put(("upderr", "更新失败：%s" % e))

    def _on_upd_cancel_click(self):
        self._upd_cancel = True
        try:
            self._upd_cv.itemconfigure(self._popup_msg, text="正在取消…")
        except Exception:
            pass

    def _on_upd_cancelled(self):
        self._upd_busy = False
        self._updating = False
        self._upd_cancel = False
        self._upd_mode = "info"
        self._render_upd_popup()

    def _on_upd_installing(self):
        self._upd_mode = "progress"
        self._upd_done = self._upd_total
        self._upd_status = "正在安装，程序即将重启…"
        try:
            self._render_upd_popup()
        except Exception:
            pass

    def _on_upd_err(self, msg):
        self._upd_busy = False
        self._updating = False      # 正在下载/安装更新
        self._upd_mode = "info"     # 回到说明卡片，别把错误挤在进度条里
        try:
            self._render_upd_popup()
        except Exception:
            pass
        if getattr(self, "_upd_cv", None) is not None:
            try:
                self._upd_cv.itemconfigure(self._popup_msg, text=str(msg)[:34])
                return
            except Exception:
                pass
        try:
            messagebox.showwarning(APP_NAME, str(msg))
        except Exception:
            pass

    def set_topmost(self, on):
        self.topmost = bool(on)
        self.cfg["topmost"] = self.topmost
        save_cfg(self.cfg)
        try:
            self.root.attributes("-topmost", self.topmost)
        except Exception:
            pass
        if self.topmost:
            apply_tool_window(self.hwnd)

    def set_autostart(self, on):
        ok, msg = set_autostart(on)
        if not ok:
            print(msg)
            try:
                messagebox.showwarning(APP_NAME, msg)
            except Exception:
                pass

    def reset_pos(self):
        sw = self.root.winfo_screenwidth()
        self.pos = [sw - int(COMPACT_W * self.S) - 60, 90]
        self._apply_geometry()
        self.cfg["x"], self.cfg["y"] = self.pos
        save_cfg(self.cfg)

    def close(self):
        self.alive = False
        try:
            self.cfg["x"], self.cfg["y"] = self.pos[0], self.pos[1]
            self.cfg["expanded"] = self.expanded
            self.cfg["interval"] = self.interval
            self.cfg["topmost"] = self.topmost
            save_cfg(self.cfg)
        except Exception:
            pass
        try:
            self.feed.stop()
        except Exception:
            pass
        try:
            self.spark_feed.stop()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass
        _release_single_instance()


# ==================================================================
#                        在线更新
# ==================================================================
def _ver_tuple(v):
    """'v1.2.3' -> (1, 2, 3)"""
    out = []
    for p in str(v).strip().lstrip("vV").split("."):
        n = ""
        for ch in p:
            if ch.isdigit():
                n += ch
            else:
                break
        out.append(int(n) if n else 0)
    while len(out) < 3:
        out.append(0)
    return tuple(out[:3])


def _clean_notes(text, limit=400):
    """把 Release 的 markdown 正文压成几行纯文本。"""
    if not text:
        return ""
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    t = t.replace("**", "").replace("__", "").replace("`", "")
    out = []
    for ln in t.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("<!--") or ln.startswith("```"):
            continue
        ln = ln.lstrip("#").strip()
        ln = re.sub(r"^[-*+]\s+", "· ", ln)
        if ln:
            out.append(ln)
        if len("\n".join(out)) > limit:
            break
    s = "\n".join(out).strip()
    return (s[:limit] + "…") if len(s) > limit else s


def _fetch_releases_web(timeout=8):
    """GitHub API 限流(403)时的网页兜底：抓 /releases/latest 重定向拿最新版本号与 exe 链接。"""
    try:
        r = requests.get(REPO_URL + "/releases/latest", timeout=timeout,
                         headers={"User-Agent": "hs300-basis-widget/%s" % APP_VERSION},
                         allow_redirects=True)
        r.raise_for_status()
        if "/releases/tag/" not in r.url:
            return []
        tag = r.url.rstrip("/").rsplit("/", 1)[-1]
        ver = tag.lstrip("vV")
        if _ver_tuple(ver) == (0, 0, 0):
            return []
        exe_url = ""
        m = re.search(r'href="([^"]*/releases/download/[^"]+\.exe)"', r.text)
        if m:
            u = m.group(1)
            exe_url = u if u.startswith("http") else ("https://github.com" + u)
        if not exe_url:
            exe_url = "%s/releases/download/%s/eyupai-hs300-basis-v%s.exe" % (REPO_URL, tag, ver)
        return [{
            "version": ver,
            "name": tag,
            "notes": "（GitHub API 限流，已通过网页通道获取最新版本）",
            "url": r.url,
            "exe": exe_url,
            "api_exe": "",
            "size": 0,
            "digest": "",
            "date": "",
        }]
    except Exception:
        return []


def fetch_releases(timeout=8, force=False):
    """最近 10 个 Release（含更新说明）-> [{version,notes,url,exe,date}]，新到旧。

    结果缓存 1 小时，避免每次启动都打 GitHub API（未登录限 60 次/小时）。
    手动检查更新时传 force=True 跳过缓存；API 403 限流时自动退回网页通道。
    """
    cache_path = os.path.join(CFG_DIR, "releases.json")
    if not force:
        try:
            if os.path.exists(cache_path):
                with open(cache_path, "r", encoding="utf-8") as f:
                    cache = json.load(f)
                if time.time() - float(cache.get("ts") or 0) < 3600:
                    if cache.get("list"):
                        return cache["list"]
        except (OSError, ValueError, TypeError):
            pass
    out = []
    try:
        r = requests.get(RELEASES_API, timeout=timeout,
                         headers={"User-Agent": "hs300-basis-widget/%s" % APP_VERSION,
                                  "Accept": "application/vnd.github+json"})
        r.raise_for_status()
        data = r.json()
        for it in data if isinstance(data, list) else []:
            if not isinstance(it, dict) or it.get("draft"):
                continue
            best = None
            for a in (it.get("assets") or []):
                if not str(a.get("name", "")).lower().endswith(".exe"):
                    continue
                if (a.get("size") or 0) > 3 * 1024 * 1024:
                    best = a
                    break
            out.append({
                "version": str(it.get("tag_name", "")).strip().lstrip("vV"),
                "name": it.get("name") or "",
                "notes": _clean_notes(it.get("body") or ""),
                "url": it.get("html_url") or REPO_URL + "/releases",
                "exe": (best or {}).get("browser_download_url") or "",
                "api_exe": (best or {}).get("url") or "",
                "size": (best or {}).get("size") or 0,
                "digest": (best or {}).get("digest") or "",
                "date": str(it.get("published_at") or "")[:10],
            })
    except Exception:
        out = []
    if not out:
        out = _fetch_releases_web(timeout)
    if not out:
        return []
    out.sort(key=lambda x: _ver_tuple(x["version"]), reverse=True)
    try:
        os.makedirs(CFG_DIR, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "list": out}, f)
    except OSError:
        pass
    return out


def fetch_latest_release(timeout=8):
    """兼容旧调用：只要最新一个。"""
    rels = fetch_releases(timeout)
    return rels[0] if rels else None


def _verify_download(path, info):
    """核对下载结果：大小必须一致；Release 提供了 sha256 摘要就再比一次。"""
    size = os.path.getsize(path)
    want = int(info.get("size") or 0)
    if want and size != want:
        raise RuntimeError("文件大小不对（%d / %d 字节）" % (size, want))
    with open(path, "rb") as f:
        if f.read(2) != b"MZ":
            raise RuntimeError("下载到的不是 exe")
    digest = str(info.get("digest") or "")
    if digest.startswith("sha256:"):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for blk in iter(lambda: f.read(1 << 20), b""):
                h.update(blk)
        if h.hexdigest().lower() != digest[7:].strip().lower():
            raise RuntimeError("文件校验失败（sha256 对不上，可能下载被中断或被代理改过）")
    return True


def download_release_asset(info, dst, attempts=3, on_progress=None, should_cancel=None):
    """下载 Release 附件到 dst，带进度回调、校验和重试。返回 True / 抛异常。"""
    urls = [u for u in (info.get("exe"), info.get("api_exe")) if u]
    last = None
    total = int(info.get("size") or 0)
    for url in urls:
        api = "api.github.com" in url
        for _ in range(attempts):
            try:
                headers = {"User-Agent": "hs300-basis-widget/%s" % APP_VERSION,
                           "Accept-Encoding": "identity"}   # 别让代理压缩二进制
                if api:
                    headers["Accept"] = "application/octet-stream"
                done = 0
                with requests.get(url, stream=True, timeout=180, headers=headers) as r:
                    r.raise_for_status()
                    clen = int(r.headers.get("Content-Length") or 0)
                    if clen:
                        total = clen
                    with open(dst, "wb") as f:
                        for chunk in r.iter_content(65536):
                            if should_cancel is not None and should_cancel():
                                raise RuntimeError("已取消")
                            if chunk:
                                f.write(chunk)
                                done += len(chunk)
                                if on_progress is not None:
                                    on_progress(done, total)
                _verify_download(dst, info)
                if on_progress is not None:
                    on_progress(total or os.path.getsize(dst), total or os.path.getsize(dst))
                return True
            except Exception as e:
                last = e
                if "已取消" in str(e):
                    raise
                try:
                    if os.path.exists(dst):
                        os.remove(dst)
                except OSError:
                    pass
                time.sleep(1.5)
    raise RuntimeError(str(last) if last else "下载失败")


# ==================================================================
def _relaunch_hidden():
    """双击 .py 时用 pythonw 重启自己，避免留下黑色控制台窗口。"""
    if os.name != "nt" or "--console" in sys.argv:
        return
    exe = sys.executable or ""
    if not exe.lower().endswith("python.exe"):
        return
    pyw = exe[:-len("python.exe")] + "pythonw.exe"
    if not os.path.exists(pyw):
        return
    try:
        subprocess.Popen([pyw, os.path.abspath(__file__)] + [a for a in sys.argv[1:] if a != "--console"],
                         cwd=os.path.dirname(os.path.abspath(__file__)), close_fds=True)
        sys.exit(0)
    except Exception:
        pass


_MUTEX_HANDLE = None


def _release_single_instance():
    global _MUTEX_HANDLE
    h = _MUTEX_HANDLE
    if h:
        _MUTEX_HANDLE = None
        try:
            k32 = ctypes.windll.kernel32
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            k32.CloseHandle(h)
        except Exception:
            pass


def _single_instance(wait_sec=0.0, name="Local\\HS300BasisWidget_mutex"):
    global _MUTEX_HANDLE
    deadline = time.time() + max(0.0, float(wait_sec))
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    while True:
        try:
            h = k32.CreateMutexW(None, False, name)
            err = k32.GetLastError()
            if err != 183:   # ERROR_ALREADY_EXISTS
                _MUTEX_HANDLE = h
                return True
            if h:
                k32.CloseHandle(h)
            if time.time() >= deadline:
                return False
            time.sleep(0.15)
        except Exception:
            return True


def _res_path(name):
    """兼容 PyInstaller：打包后资源在 sys._MEIPASS 里。"""
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, name)


def _apply_icon(root):
    for name in ("鳄鱼派.ico", "icon.ico"):
        p = _res_path(name)
        if os.path.exists(p):
            try:
                root.iconbitmap(default=p)
                return
            except Exception:
                pass


def main():
    _relaunch_hidden()
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    if not _single_instance(wait_sec=3.0 if "--updated" in sys.argv else 0.0):
        return
    if "--updated" in sys.argv and getattr(sys, "frozen", False) and autostart_enabled():
        try:
            set_autostart(True)
        except Exception:
            pass

    root = tk.Tk()
    root.title(APP_TITLE)
    _apply_icon(root)
    BasisWidget(root)
    root.mainloop()


if __name__ == "__main__":
    main()
