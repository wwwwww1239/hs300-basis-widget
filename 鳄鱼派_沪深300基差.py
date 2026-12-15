# -*- coding: utf-8 -*-
"""
鳄鱼派 · 沪深300 基差悬浮窗  v1.5.2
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
from tkinter import messagebox, simpledialog
try:
    import winsound
except Exception:
    winsound = None

import requests

# ================== 可调参数 ==================
REFRESH_SEC = 3       # 默认刷新间隔（秒），最小 1
EXTRA_QUARTERS = 3    # 探测后续季月合约数量
INTERVAL_CHOICES = (1, 2, 3, 5, 10, 30)
DEC_CHOICES = (0, 1, 2)       # 小数点位数：0 位整数（默认最清爽），1/2 位看细节
ALPHA_CHOICES = (1.0, 0.9, 0.8, 0.7, 0.55, 0.4)   # 窗口不透明度（100% = 实心黑）
DEFAULT_ALPHA = 1.0
SPARK_ALPHA_CHOICES = (1.0, 0.75, 0.55, 0.4, 0.25)   # 走势线不透明度（与底色混色实现）
DEFAULT_SPARK_ALPHA = 1.0   # 走势线默认不透明度（100% 实色清晰）
DEFAULT_SCALE = 1.725       # 默认缩放比例
# =============================================

APP_NAME = "鳄鱼派 沪深300基差"
APP_VERSION = "1.5.2"
APP_TITLE = "%s v%s" % (APP_NAME, APP_VERSION)
HEAD_TITLE = "鳄鱼派 · 沪深300基差"   # 默认标题（切换品种时随品种变化）
PRODUCTS = {
    "IF": {"name": "沪深300", "short": "300",  "spot": "sh000300", "title": "鳄鱼派 · 沪深300基差",  "compact_title": "300基差"},
    "IH": {"name": "上证50",  "short": "50",   "spot": "sh000016", "title": "鳄鱼派 · 上证50基差",   "compact_title": "50基差"},
    "IM": {"name": "中证1000", "short": "1000", "spot": "sh000852", "title": "鳄鱼派 · 中证1000基差", "compact_title": "1000基差"},
}
PRODUCT_ORDER = ("IF", "IH", "IM")
DEFAULT_PRODUCT = "IF"
DEFAULT_ENABLED_PRODUCTS = ("IF", "IM")   # 默认开启 沪深300 + 中证1000（右键可随时勾选上证50）
TOGGLE_COOLDOWN = 0.45   # 两次双击展开/收起之间的防抖间隔（秒），防误连点反复变大变小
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

# ---------- 多套配色主题（深色终端 / 浅色极简 / 纯黑高对比） ----------
THEMES = {
    "dark": {
        "label":     "深色终端",
        "bg":        "#0f131b",
        "bg2":       "#151b26",
        "hdr":       "#141a26",
        "hdr_line":  "#1f2736",
        "line":      "#252e3f",
        "fg":        "#edf1f7",
        "sub":       "#949eb3",
        "dim":       "#606a80",
        "up":        "#ff5c5c",   # 红 = 基差为正（现货升水）/ 上涨
        "down":      "#2fd07a",   # 绿 = 基差为负（期货升水）/ 下跌
        "hi_txt":    "#ff9d9d",
        "lo_txt":    "#5ff0ac",
        "warn":      "#f0b429",
        "err":       "#ff5c5c",
        "ok":        "#2fd07a",
        "spark":     "#4b8ff0",
        "bar":       "#2b4c7e",
        "btn_bg":    "#232c3d",
        "btn_close": "#c93b44",
        "grip":      "#5a6782",
    },
    "light": {
        "label":     "浅色极简",
        "bg":        "#f7f9fc",
        "bg2":       "#eef2f8",
        "hdr":       "#ebf0f7",
        "hdr_line":  "#dce3ee",
        "line":      "#cfd8e6",
        "fg":        "#18212f",
        "sub":       "#4f5d73",
        "dim":       "#7d8ba1",
        "up":        "#d9363e",
        "down":      "#139c57",
        "hi_txt":    "#d9363e",
        "lo_txt":    "#139c57",
        "warn":      "#d48806",
        "err":       "#d9363e",
        "ok":        "#139c57",
        "spark":     "#2b6fe8",
        "bar":       "#bfd4f7",
        "btn_bg":    "#dce4f0",
        "btn_close": "#e04850",
        "grip":      "#94a3b8",
    },
    "oled": {
        "label":     "纯黑高对比",
        "bg":        "#05070b",
        "bg2":       "#0d1118",
        "hdr":       "#0c1018",
        "hdr_line":  "#1b2230",
        "line":      "#242d3d",
        "fg":        "#ffffff",
        "sub":       "#a3aec2",
        "dim":       "#636e84",
        "up":        "#ff5252",
        "down":      "#2ee683",
        "hi_txt":    "#ff9999",
        "lo_txt":    "#62f5ae",
        "warn":      "#ffc53d",
        "err":       "#ff5252",
        "ok":        "#2ee683",
        "spark":     "#5aa0ff",
        "bar":       "#1f3b68",
        "btn_bg":    "#1e2636",
        "btn_close": "#d9363e",
        "grip":      "#687694",
    },
}
THEME_ORDER = ("dark", "light", "oled")
DEFAULT_THEME = "dark"
COL = THEMES[DEFAULT_THEME]
TRANSPARENT_KEY = "#010203"
SPARK_COL = COL["spark"]
SPARK_FILL = "#1e3f6b"

FN = "Microsoft YaHei UI"
FNUM = "Segoe UI"

COMPACT_W = 104          # 近正方形小方块：宽 104（高度维持 89）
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


def gen_fut_codes(prefix="IF"):
    """当月 + 下月 + 后续几个季月(3/6/9/12)，多探一档做容错。"""
    p = (prefix or DEFAULT_PRODUCT).upper()
    today = datetime.date.today()
    codes = [p + today.strftime("%y%m")]

    if today.month == 12:
        nm = today.replace(year=today.year + 1, month=1, day=1)
    else:
        nm = today.replace(month=today.month + 1, day=1)
    codes.append(p + nm.strftime("%y%m"))

    qm_list = (3, 6, 9, 12)
    y, m = nm.year, nm.month
    found = 0
    while found < EXTRA_QUARTERS:
        m += 1
        if m > 12:
            m = 1
            y += 1
        if m in qm_list:
            codes.append("%s%02d%02d" % (p, y % 100, m))
            found += 1

    seen, uniq = set(), []
    for c in codes:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


def gen_if_codes():
    return gen_fut_codes("IF")


_CODE_CACHE = {}


def get_codes(prefix="IF"):
    p = (prefix or DEFAULT_PRODUCT).upper()
    today = datetime.date.today()
    hit = _CODE_CACHE.get(p)
    if not hit or hit[0] != today:
        _CODE_CACHE[p] = (today, gen_fut_codes(p))
    return _CODE_CACHE[p][1]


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
        preclose = float(f[2])
        if price <= 0:
            # 09:25-09:30 集合竞价刚结束：只剩「今开」，最新价还是 0。
            # 这时候今开就是唯一的真实价格，拿它顶上，别整张卡掉成「获取失败」。
            price = op
        if price <= 0 and preclose <= 0:
            return None
        return {
            "price": price,
            "open": op,
            "preclose": preclose,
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
        pre_settle = float(f[14]) if len(f) > 14 and f[14] else 0.0
        pre_close = float(f[13]) if len(f) > 13 and f[13] else 0.0
        if pre_close <= 0:
            pre_close = pre_settle
        # 09:29-09:30 集合竞价刚结束：期货可以只有「今开」，还没成交价。
        # 这时用今开顶上，总比整张卡掉成「获取失败」好。
        if price <= 0 and op > 0:
            price = op
        # 盘前合约已切到今日但尚未出价时，price/oi/volume 可能都是 0，只要昨收和昨持仓还在就不能丢
        if (price <= 0 and pre_close <= 0) or (oi <= 0 and volume <= 0 and oi_y <= 0):
            return None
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


def build_snapshot(sess, product=DEFAULT_PRODUCT):
    """抓一次行情，算出基差。返回 dict；取不到数据时抛异常。

    相位 phase：
      pre   —— 盘前 / 非交易日，统一退回「昨收口径」：上交易日现货收盘 − 加权收盘
      live  —— 盘中且 90 秒内有新数据（含 09:29 期货竞价出价后窗口）
      stale —— 盘中但数据旧了（收盘后 / 断网）
    """
    prod = (product or DEFAULT_PRODUCT).upper()
    if prod not in PRODUCTS:
        prod = DEFAULT_PRODUCT
    spot_sym = PRODUCTS[prod]["spot"]
    codes = get_codes(prod)
    syms = [spot_sym] + ["CFF_RE_%s" % c.upper() for c in codes]
    raw = fetch_sina(sess, syms)

    spot = parse_spot(raw.get(spot_sym))
    if spot is None:
        raise RuntimeError("现货行情为空")

    cands = []
    for c in codes:
        info = parse_if(c, raw.get("CFF_RE_%s" % c.upper()))
        if info:
            cands.append(info)
    if not cands:
        raise RuntimeError("未取到 %s 合约行情" % prod)

    now = datetime.datetime.now()
    today = now.strftime("%Y-%m-%d")
    spot_day = spot["date"]

    try:
        data_dt = datetime.datetime.strptime("%s %s" % (spot["date"], spot["time"]),
                                             "%Y-%m-%d %H:%M:%S")
    except Exception:
        data_dt = now

    # 现货日期是不是「今天」且已有有效价格，决定这一刻到底算不算盘中
    same_day = spot_day >= today and spot["price"] > 0
    # 09:29-09:30 为股指期货集合竞价撮合完成后的窗口：现货时间可能停在 09:25，
    # 只要两边都已切到今日且出价，直接算 live，避免被误判为 stale/收盘。
    in_auction_ready = (
        now.weekday() < 5
        and datetime.time(9, 29) <= now.time() < datetime.time(9, 30)
    )
    phase = "live" if (same_day and (in_auction_ready or (now - data_dt).total_seconds() <= 90)) else (
        "stale" if same_day else "pre")

    # 09:29 之前一律按盘前：中金所 IF 期货集合竞价在 09:29 才出开盘价、日期才切到今天，
    # 之前现货已切日/期货仍停昨天，必须统一按昨收口径，避免正负乱跳或跨日相减。
    if _pre_open(now):
        phase = "pre"

    # 盘中：以现货的日期为准（只算已切到今日且已有有效价格的合约）
    live = cands
    if same_day:
        live = [c for c in cands if c["date"] == spot_day and c["price"] > 0]
        if not live:                       # 期货全停在昨天或尚未出价 -> 按盘前处理
            phase = "pre"

    drop_n = 0
    if phase == "pre":
        # 盘前 / 非交易日：目标是「上一个完整交易日收盘」，现货与各合约各自按自身日期
        # 与 today 独立对齐，彻底消除「现货先切日、期货仍停昨天」或「两边同时切日」导致的跨日错配：
        #   · 日期 >= today（已切到今天）：上交易日收盘在 preclose / (pre_close, oi_y)
        #   · 日期 <  today（停在上交易日）：上交易日收盘就是 price / (price, oi)
        spot_px = spot["preclose"] if spot_day >= today else spot["price"]
        valid_cands = [c for c in cands if not _is_expired_if(c, now.date(), spot_day)]
        old_days = [c["date"] for c in valid_cands if c["date"] < today]
        prev_day = spot_day if spot_day < today else (max(old_days) if old_days else "")

        ref = []
        for c in valid_cands:
            if c["date"] >= today:
                px, oi = c["pre_close"], (c["oi_y"] or c["oi"])
            elif not prev_day or c["date"] == prev_day:
                px, oi = c["price"], (c["oi"] or c["oi_y"])
            else:                      # 合约比上交易日还旧：那天它已停盘/到期，不算
                continue
            if px > 0 and oi > 0:
                ref.append((oi, c, px))
        if not ref:                    # 日期全乱时退回老口径，至少给个数字
            ref = [((c["oi_y"] or c["oi"]), c, c["pre_close"])
                   for c in valid_cands if c["pre_close"] > 0 and (c["oi_y"] or c["oi"]) > 0]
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
        # 上交易日收盘计入（已切日取 pre_close/oi_y，未切日取 price/oi），权重保持原样。
        live_cands = [c for c in cands if not _is_expired_if(c, now.date(), spot_day)]
        drop_n = len(live_cands) - len(live)
        fresh = set(id(c) for c in live)
        ref = []
        for c in live_cands:
            if id(c) in fresh:
                # 持仓为 0 的瞬间（集合竞价刚结束）退回昨持仓，别让权重塌掉
                ref.append(((c["oi"] or c["oi_y"]), c, c["price"]))
            elif c["date"] >= spot_day:
                ref.append(((c["oi_y"] or c["oi"]), c, c["pre_close"]))
            else:
                ref.append(((c["oi"] or c["oi_y"]), c, c["price"]))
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

    # 昨收基差 & 今日开盘基差（用于展开态显示「较昨收变化 / 开盘基差」）
    if phase == "pre":
        basis_pre = basis
        basis_chg = 0.0
        basis_open = None
    else:
        basis_pre = (spot["preclose"] - wp_pre) if (spot["preclose"] > 0 and wp_pre > 0) else None
        basis_chg = (basis - basis_pre) if basis_pre is not None else None
        open_num = open_den = 0.0
        for w, c, px in ref:
            op_px = c["open"] if c["open"] > 0 else px
            op_w = c["oi_y"] or w
            if op_px > 0 and op_w > 0:
                open_num += op_px * op_w
                open_den += op_w
        if spot["open"] > 0 and open_den > 0:
            basis_open = spot["open"] - (open_num / open_den)
        else:
            basis_open = None

    # 盘中：现货与各合约时间戳的最大偏差（秒），>120 秒基本就是有一侧没跟上
    # 09:29-09:30 竞价窗口内现货可能停在 09:25、期货在 09:29，属于正常时差不计为不同步
    skew = 0
    if phase != "pre" and now.time() >= datetime.time(9, 30):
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
        "product": prod,
        "spot": spot,
        "rows": rows,
        "wp": wp,
        "wp_pre": wp_pre,
        "wp_chg": wp - wp_pre,
        "wp_chg_pct": (wp - wp_pre) / wp_pre * 100.0 if wp_pre else 0.0,
        "basis": basis,
        "basis_pct": basis_pct,
        "basis_pre": basis_pre,
        "basis_chg": basis_chg,
        "basis_open": basis_open,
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


def fetch_spot_1m(sess, spot_sym="sh000300", n=480):
    """现货指数 1 分钟 K：{ 'YYYY-MM-DD HH:MM:SS': 收盘 }"""
    url = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
           "?symbol=%s&scale=1&ma=no&datalen=%s" % (spot_sym, str(n)))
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


_SPARK_CACHE = {}


def fetch_basis_series(sess, product=DEFAULT_PRODUCT, force=False):
    """最近一个交易日的 1 分钟基差曲线：[(HH:MM, 基差, synced), ...]

    口径和主数字完全一致：现货收盘 − Σ(合约收盘×该根持仓)/Σ持仓。
    支持多品种（IF / IH / IM），按品种独立缓存 SPARK_SEC 秒。
    synced=True 表示该分钟至少 50% 活跃持仓的期货合约已真实出线；
    末尾尚未出期货 K 线的分钟会被截断，避免用旧期货价减新现货造出假波动。
    """
    prod = (product or DEFAULT_PRODUCT).upper()
    if prod not in PRODUCTS:
        prod = DEFAULT_PRODUCT
    spot_sym = PRODUCTS[prod]["spot"]
    now = datetime.datetime.now()
    key = (now.strftime("%Y-%m-%d"), prod)
    cached = _SPARK_CACHE.get(prod)
    if not force and cached and cached["key"] == key \
            and time.time() - cached["ts"] < SPARK_SEC:
        return cached["pts"]

    codes = get_codes(prod)
    def _fetch_one(fn, *args):
        with requests.Session() as s:
            return fn(s, *args)

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, 1 + len(codes))) as pool:
        f_spot = pool.submit(_fetch_one, fetch_spot_1m, spot_sym, 480)
        f_futs = [pool.submit(_fetch_one, fetch_fut_1m, c) for c in codes]
        spot = f_spot.result()
        futs = [f.result() for f in f_futs]
        futs = [d for d in futs if d]

    fallback_pts = cached["pts"] if (cached and cached["key"] == key) else []
    if not spot or not futs:
        return fallback_pts

    spot_days = set(t[:10] for t in spot)
    fut_days = set()
    for d in futs:
        fut_days.update(t[:10] for t in d)
    common_days = spot_days & fut_days
    if not common_days:
        return fallback_pts

    pts = []
    for day in sorted(common_days, reverse=True):
        times = sorted(t for t in spot if t[:10] == day)
        if not times:
            continue
        active = [d for d in futs if any(t[:10] == day for t in d)]
        if not active:
            continue

        last = {}
        eff = {}
        for i, d in enumerate(active):
            prev_keys = [k for k in d if k[:10] < day and d[k][0] > 0 and d[k][1] > 0]
            if prev_keys:
                last[i] = d[max(prev_keys)]
                eff[i] = last[i]
        day_pts = []
        prev = None
        for t in times:
            sv = spot[t]
            if sv <= 0:
                continue
            deltas = []
            hits = []
            for i, d in enumerate(active):
                hit = d.get(t)
                if hit and hit[0] > 0 and hit[1] > 0:
                    if i in last:
                        deltas.append((hit[0] - last[i][0], hit[1]))
                    last[i] = hit
                    eff[i] = hit
                    hits.append((i, True, hit))
                elif i in eff:
                    hits.append((i, False, eff[i]))
            if len(hits) < len(active):
                continue
            real_oi = sum(h[2][1] for h in hits if h[1])
            tot_oi = sum(h[2][1] for h in hits)
            if tot_oi <= 0:
                continue
            # 移仓期各合约 K 线聚合进度不同步：只要至少 15% 持仓的合约已出线，
            # 就按已出线合约的平均涨跌同步平移未出线合约，避免整段被截成几分钟大空白
            synced = (real_oi >= tot_oi * 0.15)
            avg_delta = (sum(dv * w for dv, w in deltas) / sum(w for _, w in deltas)) if deltas else 0.0
            num = den = 0.0
            for i, is_real, (px, oi) in hits:
                if not is_real:
                    px = eff[i][0] + avg_delta
                    eff[i] = (px, oi)
                num += px * oi
                den += oi
            if den <= 0:
                continue
            v = sv - num / den
            max_step = max(SPARK_MAX_STEP, sv * 0.005)
            if synced and prev is not None and abs(v - prev) > max_step:
                v = prev
            day_pts.append((t[11:16], v, synced))
            if synced:
                prev = v
        # 截断末尾尚未出期货 1m K 线的未同步分钟，防止旧期货价配新现货产生假尖峰
        while day_pts and not day_pts[-1][2]:
            day_pts.pop()
        if day_pts:
            pts = day_pts
            break

    if pts:
        _SPARK_CACHE[prod] = {"key": key, "ts": time.time(), "pts": pts}
        return pts
    return fallback_pts


def _pre_open(now):
    """真正「未开盘」的时段：周末 / 交易日 09:29 之前。

    对齐 A 股现货与中金所 IF 股指期货的真实集合竞价时间：
      · 09:15 之前   ：还没开始集合竞价，两边数据都不属于今天
      · 09:15-09:25 ：A 股集合竞价撮合中，09:25 现货出今开
      · 09:25-09:29 ：中金所 IF 股指期货集合竞价（09:25-09:28 申报、09:28-09:29 撮合），
                      期间期货尚未出今日开盘价且日期停在昨天
      · 09:29 之后   ：两边竞价开盘价均已公布，立刻切出今日竞价基差大数字
    09:29 之前一律走「昨收口径」（上交易日现货收盘 − 加权收盘），界面显示「未开盘」。
    """
    if now.weekday() >= 5:
        return True
    return now.time() < datetime.time(9, 29)


def _in_trading_hours(now):
    if now.weekday() >= 5:
        return False
    t = now.time()
    return (datetime.time(9, 30) <= t <= datetime.time(11, 30)) or \
           (datetime.time(13, 0) <= t <= datetime.time(15, 0))


class Feed(threading.Thread):
    """后台抓行情线程，结果丢进 queue。"""

    def __init__(self, q, get_interval, get_product=lambda: DEFAULT_PRODUCT):
        super().__init__(daemon=True)
        self.q = q
        self.get_interval = get_interval
        self.get_product = get_product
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
            prod = self.get_product()
            try:
                self.q.put(("data", (prod, build_snapshot(sess, prod))))
            except Exception as e:
                self.q.put(("error", (prod, "%s: %s" % (type(e).__name__, e))))
            wait = max(0.4, float(self.get_interval()) - (time.time() - t0))
            self._wake.wait(wait)
            self._wake.clear()


class SparkFeed(threading.Thread):
    """低频走势线线程：并发拉取 1 分钟 K 线，避免阻塞主行情 3s 刷新。"""

    def __init__(self, q, get_product=lambda: DEFAULT_PRODUCT):
        super().__init__(daemon=True)
        self.q = q
        self.get_product = get_product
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
            prod = self.get_product()
            try:
                self.q.put(("spark", (prod, fetch_basis_series(sess, prod, force=force))))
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


def _is_win11():
    try:
        return sys.getwindowsversion().build >= 22000
    except Exception:
        return False


def apply_dwm_round(hwnd, border_hex=None):
    """Win11 原生 DWM 抗锯齿圆角（+ 可选边框色）；Win10 自动跳过。"""
    if not hwnd or not _is_win11():
        return False
    try:
        dwm = ctypes.windll.dwmapi
        pref = ctypes.c_int(2)          # DWMWCP_ROUND
        dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 33,
                                  ctypes.byref(pref), ctypes.sizeof(pref))
        if border_hex and len(border_hex) == 7 and border_hex.startswith("#"):
            r = int(border_hex[1:3], 16)
            g = int(border_hex[3:5], 16)
            b = int(border_hex[5:7], 16)
            colorref = ctypes.c_uint32(r | (g << 8) | (b << 16))
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 34,
                                      ctypes.byref(colorref), ctypes.sizeof(colorref))
        return True
    except Exception:
        return False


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
        raw_enabled = self.cfg.get("enabled_products")
        if isinstance(raw_enabled, list):
            en = [str(p).upper() for p in raw_enabled if str(p).upper() in PRODUCTS]
            # 按标准顺序去重
            self.enabled_products = [p for p in PRODUCT_ORDER if p in en] or list(DEFAULT_ENABLED_PRODUCTS)
        else:
            self.enabled_products = list(DEFAULT_ENABLED_PRODUCTS)
        prod = str(self.cfg.get("product", DEFAULT_PRODUCT) or DEFAULT_PRODUCT).upper()
        if prod not in PRODUCTS:
            prod = self.enabled_products[0]
        elif prod not in self.enabled_products:
            prod = self.enabled_products[0]
        self.product = prod
        self._last_toggle_ts = 0.0
        self._prod_btns = []        # 顶栏快捷品种切换按钮 [(x1,y1,x2,y2,pk,bg_id,txt_id,active), ...]
        th = str(self.cfg.get("theme", DEFAULT_THEME) or DEFAULT_THEME).lower()
        self.theme = th if th in THEMES else DEFAULT_THEME
        self.C = THEMES[self.theme]
        raw_alerts = self.cfg.get("alerts")
        self.alerts = dict(raw_alerts) if isinstance(raw_alerts, dict) else {}
        self._alert_state = None    # None / "hi" / "lo"
        self._alert_flash = 0
        self._alert_flash_on = False
        self._alert_job = None

        self.alive = True
        self.snap = None
        self.spark = []             # 当日基差 1 分钟曲线 [(HH:MM, 值, synced), ...]
        self._live_mins = {}        # 盘中实时采样分钟基差 {prod: {"date": str, "pts": {hhmm: val}}}
        self._spark_pts_px = []     # 走势线在内容坐标系里的点 [(x, y, hhmm, val), ...]
        # 纵轴的当前量程（向上多少 / 向下多少），由 _scale_tick 每分钟慢慢挪过去。
        self.scale_up = None
        self.scale_dn = None
        self.scale_target = (None, None)
        self._scale_min = None      # 上一次重算目标的分钟号，只在换分钟时重算
        self._scale_job = None
        self.err = None
        self.err_count = 0
        try:
            _d = int(self.cfg.get("decimals", 0))
            self.dec = _d if _d in DEC_CHOICES else 0
        except (TypeError, ValueError):
            self.dec = 0
        self.show_plus = bool(self.cfg.get("show_plus", False))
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
        self._btn_items = {}        # 顶部两个按钮 (bg_id, txt_id)
        self._grip_items = []       # 右下角缩放抓手，仅悬停/缩放时显现
        self._hover_grip = False
        self._hover_spark = None
        self._title_item = None
        self._title_default = (PRODUCTS[self.product]["title"], self.C["sub"])
        self._card_item = None
        self.W, self.H = COMPACT_W, COMPACT_H
        try:
            self.compact_w = min(320, max(92, int(self.cfg.get("compact_w", COMPACT_W))))
        except (TypeError, ValueError):
            self.compact_w = COMPACT_W
        try:
            self.compact_h = min(240, max(72, int(self.cfg.get("compact_h", COMPACT_H))))
        except (TypeError, ValueError):
            self.compact_h = COMPACT_H
        self.W, self.H = self.compact_w, self.compact_h
        self._tail_item = None
        self._tail_default = ("", self.C["sub"], None)
        self._tail_avail = 60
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
        self._upd_err_msg = ""      # 更新失败时的醒目提示（不覆盖更新说明）
        self._upd_gen = 0           # 下载任务代次，取消后作废旧线程回调
        self._upd_sess = None       # 当前下载 Session，取消时主动关闭以打断阻塞
        self._upd_text = None       # 更新说明可滚动文本框
        self._upd_sb = None         # 极简暗色自绘滚动条
        self._upd_sb_range = (0.0, 1.0)

        try:
            self.S = min(2.5, max(0.75, float(self.cfg.get("scale", DEFAULT_SCALE) or DEFAULT_SCALE)))
        except (TypeError, ValueError):
            self.S = DEFAULT_SCALE
        self._use_dwm = _is_win11()
        root.overrideredirect(True)
        if self._use_dwm:
            root.configure(bg=self.C["bg"])
        else:
            root.configure(bg=TRANSPARENT_KEY)
            try:
                root.attributes("-transparentcolor", TRANSPARENT_KEY)
            except Exception:
                root.configure(bg=self.C["bg"])
        root.attributes("-topmost", bool(self.topmost))

        # ---- 单窗口单 Canvas ----
        # Win11 使用原生 DWM 抗锯齿圆角；Win10 沿用 transparentcolor 圆角方案。
        cv_bg = self.C["bg"] if self._use_dwm else TRANSPARENT_KEY
        self.cv = tk.Canvas(root, bg=cv_bg, highlightthickness=0, bd=0,
                            width=COMPACT_W, height=COMPACT_H)
        self.cv.place(x=0, y=0, relwidth=1, relheight=1)

        self._apply_alpha()

        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        x = self.cfg.get("x")
        y = self.cfg.get("y")
        # 允许窗口保存在屏幕外（含多屏/副屏），仅当配置缺失或极端异常值时重置
        if not isinstance(x, int) or not isinstance(y, int) \
                or abs(x) > 30000 or abs(y) > 30000:
            x, y = sw - COMPACT_W - 60, 90
        self.pos = [x, y]
        self._last_size = None            # 上一次实际尺寸，用来判断展开时该往哪边长

        self.cv.bind("<Button-1>", self._on_press)
        self.cv.bind("<B1-Motion>", self._on_drag)
        self.cv.bind("<ButtonRelease-1>", self._on_release)
        self.cv.bind("<Double-Button-1>", self._on_double)
        self.cv.bind("<Button-3>", self._on_menu)
        self.cv.bind("<Motion>", self._on_hover)
        self.cv.bind("<Leave>", self._on_leave)

        self.q = queue.Queue()
        self.feed = Feed(self.q, lambda: self.interval, lambda: self.product)
        self.spark_feed = SparkFeed(self.q, lambda: self.product)
        self.feed.start()
        self.spark_feed.start()

        self.hwnd = get_hwnd(root)
        apply_tool_window(self.hwnd)
        if self._use_dwm:
            apply_dwm_round(self.hwnd, self.C["line"])

        self._apply_geometry()
        self.render()
        self.root.after(120, self._poll)
        self.root.after(1000, self._watchdog)
        self.root.after(8000, lambda: self.check_update_async(False))

    # ---------------- 布局 ----------------
    def _fmt_basis(self, v, signed=True):
        """基差点数：按设置的小数位（默认 0 位整数，最清爽）；signed=False 时正数省略 + 号。"""
        if v is None:
            return "--"
        if self.dec == 0 and abs(v) < 0.5:
            v = 0.0
        fmt = ("%+." if signed else "%.") + str(self.dec) + "f"
        return fmt % v

    def _fmt_pct(self, v):
        return "%+.2f%%" % v

    def _size(self):
        n = max(1, len(self.snap["rows"]) if self.snap else 3)
        if self.expanded:
            return EXPANDED_W, (268 - COMPACT_H + self.compact_h) + 20 * n
        return self.compact_w, self.compact_h

    def _apply_geometry(self, anchor=True):
        """anchor=True：仅当窗口原本完全在主屏幕内且展开会顶出右/下边时向内贴边展开；
        若窗口已在屏幕外（含副屏或手动拖出屏幕边缘），展开/收起一律保持原坐标不动。"""
        w, h = self._size()
        w = int(round(w * self.S))
        h = int(round(h * self.S))
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        pad = EDGE_PAD
        pw, ph = self._last_size if self._last_size else (w, h)
        x, y = self.pos[0], self.pos[1]
        inside_primary = (0 <= x and 0 <= y and x + pw <= sw and y + ph <= sh)
        if anchor and inside_primary:
            if x + w > sw - pad:                 # 右边放不下 -> 右边缘对齐，向左长
                x = max(pad, min(x + (pw - w), sw - w - pad))
            if y + h > sh - pad:                 # 下边放不下 -> 下边缘对齐，向上长
                y = max(pad, min(y + (ph - h), sh - h - pad))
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
        return cv.create_polygon(pts, smooth=True, splinesteps=24, **kw)

    def _top_round_rect(self, x1, y1, x2, y2, r, **kw):
        """仅顶部双圆角的矩形（用于标题栏微质感底色）。"""
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
               x2, y2, x2, y2, x1, y2, x1, y2,
               x1, y1 + r, x1, y1]
        cv = kw.pop("cv", None) or self.cv
        return cv.create_polygon(pts, smooth=True, splinesteps=20, **kw)

    def _btn(self, x, y, glyph, tag, size=9, fam=None):
        C = self.C
        bg = self._round_rect(x - 7, y - 7, x + 7, y + 7, 3.5,
                              fill="", outline="", tags=(tag + "_bg", "nodrag"))
        t = self.cv.create_text(x, y, text=glyph, fill=C["dim"],
                                font=self._font(size, "bold", fam), tags=(tag, "nodrag"))
        self._btn_items[tag] = (bg, t)

    def _set_grip_visible(self, on):
        st = "normal" if on else "hidden"
        for item in self._grip_items:
            try:
                self.cv.itemconfigure(item, state=st)
            except Exception:
                pass

    def _clear_spark_hover(self):
        if self._hover_spark is not None:
            self._hover_spark = None
            try:
                self.cv.delete("spark_hover")
            except Exception:
                pass
            if self._tail_item is not None:
                txt, col, fnt = self._tail_default
                try:
                    if fnt is not None:
                        self.cv.itemconfigure(self._tail_item, text=txt, fill=col, font=fnt)
                    else:
                        self.cv.itemconfigure(self._tail_item, text=txt, fill=col)
                except Exception:
                    pass

    def _draw_spark_hover(self, cx):
        """在走势线上绘制悬停准星，并将右下角临时切为该分钟的基差读数。"""
        pts = self._spark_pts_px
        if not pts:
            self._clear_spark_hover()
            return
        best = min(enumerate(pts), key=lambda item: (abs(item[1][0] - cx), -item[0]))[1]
        if self._hover_spark == best:
            return
        self._hover_spark = best
        px, py, hhmm, val = best[:4]
        is_live_pt = bool(best[4]) if len(best) >= 5 else False
        C = self.C
        S = self.S
        ch = self.compact_h
        try:
            self.cv.delete("spark_hover")
            guide_col = _blend_col(C["sub"], C["bg"], 0.45)
            self.cv.create_line(px * S, SPARK_TOP * S, px * S, (ch - 15) * S,
                                fill=guide_col, width=1, dash=(2, 2), tags=("spark_hover",))
            r = 2.8 * S
            dot_col = C["up"] if val > 0 else (C["down"] if val < 0 else C["fg"])
            self.cv.create_oval(px * S - r, py * S - r, px * S + r, py * S + r,
                                fill=dot_col, outline=C["bg"], width=max(1, int(round(S))),
                                tags=("spark_hover",))
            if self._tail_item is not None:
                htxt = "%s·%s%s" % (hhmm, self._fmt_basis(val), " 实时" if is_live_pt else "")
                h_avail = max(32, getattr(self, "_tail_avail", 60))
                h_sz = self._fit(htxt, 7.2, "bold", FNUM, h_avail, floor=4.8)
                self.cv.itemconfigure(
                    self._tail_item,
                    text=htxt,
                    fill=dot_col,
                    font=self._font(h_sz, "bold", FNUM),
                )
        except Exception:
            pass

    def _on_leave(self, e=None):
        C = self.C
        for tag, (bg, t) in self._btn_items.items():
            try:
                self.cv.itemconfigure(bg, fill="")
                self.cv.itemconfigure(t, fill=C["dim"])
            except Exception:
                pass
        for _, _, _, _, pk, bg_id, txt_id, active in self._prod_btns:
            try:
                if active:
                    self.cv.itemconfigure(bg_id, fill=_blend_col(C["spark"], C["hdr"], 0.28))
                    self.cv.itemconfigure(txt_id, fill=C["fg"])
                else:
                    self.cv.itemconfigure(bg_id, fill=_blend_col(C["btn_bg"], C["hdr"], 0.6))
                    self.cv.itemconfigure(txt_id, fill=C["sub"])
            except Exception:
                pass
        if self._hover_grip and self.resize is None:
            self._hover_grip = False
            self._set_grip_visible(False)
        self._clear_spark_hover()
        try:
            self.cv.configure(cursor="")
        except Exception:
            pass

    def _on_hover(self, e):
        """悬停交互：顶部按钮/品种胶囊高亮、右下角缩放抓手淡显、走势线悬停读数。"""
        C = self.C
        hit = self._hit(e.x, e.y)
        want = {"close": "btn_close", "toggle": "btn_toggle"}.get(hit)
        for tag, (bg, t) in self._btn_items.items():
            try:
                if tag == want:
                    if tag == "btn_close":
                        self.cv.itemconfigure(bg, fill=C["btn_close"])
                        self.cv.itemconfigure(t, fill="#ffffff")
                    else:
                        self.cv.itemconfigure(bg, fill=C["btn_bg"])
                        self.cv.itemconfigure(t, fill=C["fg"])
                else:
                    self.cv.itemconfigure(bg, fill="")
                    self.cv.itemconfigure(t, fill=C["dim"])
            except Exception:
                pass

        want_prod = hit[5:] if (hit and hit.startswith("prod:")) else None
        for _, _, _, _, pk, bg_id, txt_id, active in self._prod_btns:
            try:
                if pk == want_prod:
                    self.cv.itemconfigure(bg_id, fill=_blend_col(C["spark"], C["hdr"], 0.45))
                    self.cv.itemconfigure(txt_id, fill="#ffffff" if self.theme != "light" else C["fg"])
                elif active:
                    self.cv.itemconfigure(bg_id, fill=_blend_col(C["spark"], C["hdr"], 0.28))
                    self.cv.itemconfigure(txt_id, fill=C["fg"])
                else:
                    self.cv.itemconfigure(bg_id, fill=_blend_col(C["btn_bg"], C["hdr"], 0.6))
                    self.cv.itemconfigure(txt_id, fill=C["sub"])
            except Exception:
                pass

        # 缩放抓手：仅鼠标移近右下角（或正在缩放）时显现，平时绝不压字
        want_grip = (hit == "grip") or (self.resize is not None)
        if want_grip != self._hover_grip:
            self._hover_grip = want_grip
            self._set_grip_visible(want_grip)

        # 走势线悬停读数
        cx, cy = e.x / float(self.S), e.y / float(self.S)
        if not hit and self.drag is None and self.resize is None \
                and SPARK_TOP <= cy <= self.compact_h - 14 and self._spark_pts_px:
            self._draw_spark_hover(cx)
        else:
            self._clear_spark_hover()

        try:
            if hit == "grip":
                self.cv.configure(cursor="size_nw_se")
            elif hit == "edge_r":
                self.cv.configure(cursor="size_we")
            elif hit == "edge_b":
                self.cv.configure(cursor="size_ns")
            elif hit:
                self.cv.configure(cursor="hand2")
            else:
                self.cv.configure(cursor="")
        except Exception:
            pass

    # ---------------- 预警检测与边框提示 ----------------
    def _prod_alert(self, prod=None):
        p = prod or self.product
        d = self.alerts.get(p)
        if not isinstance(d, dict):
            return {"hi": None, "lo": None, "sound": True}
        return {
            "hi": d.get("hi"),
            "lo": d.get("lo"),
            "sound": bool(d.get("sound", True)),
        }

    def _border_col(self):
        C = self.C
        if self._alert_flash > 0:
            return C["warn"] if self._alert_flash_on else C["line"]
        if self._alert_state is not None:
            return C["warn"]
        return C["line"]

    def _alert_pulse_tick(self):
        self._alert_job = None
        if not self.alive:
            return
        if self._alert_flash <= 0:
            self._alert_flash_on = False
            self._apply_border_color()
            return
        self._alert_flash -= 1
        self._alert_flash_on = not self._alert_flash_on
        self._apply_border_color()
        self._alert_job = self.root.after(420, self._alert_pulse_tick)

    def _apply_border_color(self):
        bcol = self._border_col()
        if self._use_dwm:
            apply_dwm_round(self.hwnd, bcol)
        if self._card_item is not None:
            try:
                self.cv.itemconfigure(self._card_item, outline=bcol)
            except Exception:
                pass

    def _check_alert(self, snap):
        if not snap or snap.get("phase") == "pre":
            return
        cfg = self._prod_alert()
        hi, lo = cfg["hi"], cfg["lo"]
        if hi is None and lo is None:
            if self._alert_state is not None:
                self._alert_state = None
                self._apply_border_color()
            return
        b = float(snap["basis"])
        new_st = None
        if hi is not None and b >= float(hi):
            new_st = "hi"
        elif lo is not None and b <= float(lo):
            new_st = "lo"
        prev_st = self._alert_state
        self._alert_state = new_st
        if new_st is not None and new_st != prev_st:
            self._alert_flash = 8
            self._alert_flash_on = True
            if cfg.get("sound", True) and winsound is not None:
                try:
                    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                except Exception:
                    pass
            if self._alert_job is None:
                self._alert_job = self.root.after(420, self._alert_pulse_tick)
        self._apply_border_color()

    # ---------------- 绘制 ----------------
    def render(self):
        cv = self.cv
        C = self.C
        cv.delete("all")
        self._btn_items = {}
        self._grip_items = []
        self._hover_spark = None
        W, H = self._size()
        self.W, self.H = W, H
        s = self.snap
        status = self._status()
        bcol = self._border_col()

        # 卡片底色 + 顶栏微质感底带
        if self._use_dwm:
            self._card_item = cv.create_rectangle(
                0, 0, W, H, fill=C["bg"], outline=bcol, width=1)
            cv.create_rectangle(1, 1, W - 1, 22, fill=C["hdr"], outline="")
            apply_dwm_round(self.hwnd, bcol)
        else:
            self._card_item = self._round_rect(
                0.5, 0.5, W - 0.5, H - 0.5, 9, cv=cv,
                fill=C["bg"], outline=bcol, width=1)
            self._top_round_rect(1.5, 1.5, W - 1.5, 22, 8, cv=cv,
                                 fill=C["hdr"], outline="")
        cv.create_line(1.5, 22, W - 1.5, 22, fill=C["hdr_line"], width=1)

        # 走势线垫在文字下面（在单层 Canvas 上靠绘制顺序控制前后，透明度由混色模拟）
        self._render_spark(W, H)

        # --- 头部 ---
        self._prod_btns = []
        dot_col = {"live": C["ok"], "stale": C["warn"], "pre": C["sub"],
                   "error": C["err"], "init": C["dim"]}.get(status, C["dim"])
        if self._alert_state is not None:
            dot_col = C["warn"]
        cv.create_oval(6, 9, 12, 15, fill=dot_col, outline="")

        # 外置品种快捷切换按钮（仅当启用的品种数 >= 2 时显示；设置「只看某品种」时自动隐藏）
        # · 紧凑态：在 ▾ 左侧只放「其它可切品种」的小胶囊（如在 300 时放 [50] [1000]），一键直达
        # · 展开态：空间充足，把所有启用品种（含当前高亮）并排列出
        en_prods = [p for p in self.enabled_products if p in PRODUCTS]
        if len(en_prods) >= 2:
            pill_list = en_prods if W >= 200 else [p for p in en_prods if p != self.product]
        else:
            pill_list = []

        right_x = W - 36      # ▾ 按钮左沿留白
        pill_size = 6.2 if W < 200 else 6.8
        pill_bg_norm = _blend_col(C["btn_bg"], C["hdr"], 0.6)
        pill_bg_act = _blend_col(C["spark"], C["hdr"], 0.28)
        pill_bd = _blend_col(C["line"], C["hdr"], 0.65)
        for pk in reversed(pill_list):
            lbl = PRODUCTS[pk]["short"]
            lw = self._measure(lbl, pill_size, "bold", FNUM)
            pw_ = max(14, lw + 6)
            x2 = right_x
            x1 = x2 - pw_
            active = (pk == self.product)
            bg_id = self._round_rect(
                x1, 5.5, x2, 18.5, 3,
                fill=pill_bg_act if active else pill_bg_norm,
                outline=C["spark"] if active else pill_bd, width=0.6,
                tags=("prod_" + pk, "nodrag"),
            )
            txt_id = cv.create_text(
                (x1 + x2) / 2.0, 12, text=lbl,
                fill=C["fg"] if active else C["sub"],
                font=self._font(pill_size, "bold", FNUM),
                tags=("prod_" + pk, "nodrag"),
            )
            self._prod_btns.append((x1, 4.5, x2, 19.5, pk, bg_id, txt_id, active))
            right_x = x1 - 3

        # 标题：窄卡有快捷按钮时用简洁版「沪深300基差 / 中证1000基差 / 上证50基差」，否则用全称
        if W < 200 and pill_list:
            htxt = PRODUCTS[self.product]["compact_title"]
        else:
            htxt = PRODUCTS[self.product]["title"]
        hsize = 7.5 if W < 200 else 8.5
        havail = max(24, right_x - 15 - 2)
        self._title_avail = havail
        hsize = self._fit(htxt, hsize, "bold", FN, havail, floor=5.5)
        self._title_default = (htxt, C["sub"], self._font(hsize, "bold"))
        self._title_item = cv.create_text(
            15, 12, text=htxt, anchor="w", fill=C["sub"],
            font=self._font(hsize, "bold"))
        self._btn(W - 10, 12, "×", "btn_close", 10.5)
        self._btn(W - 27, 12, "▴" if self.expanded else "▾", "btn_toggle", 9)

        # --- 基差大数字 ---
        now_dt = datetime.datetime.now()
        pre_open = _pre_open(now_dt) or (
            status == "pre" and now_dt.weekday() < 5 and now_dt.time() < datetime.time(9, 30)
        )
        if s:
            basis = s["basis"]
            col = C["up"] if basis > 0 else (C["down"] if basis < 0 else C["fg"])
            if status == "error":
                col = C["dim"]
            txt = self._fmt_basis(basis, signed=self.show_plus)
            sub = ""
            sub_col = col
            foot = "%.2f → %.2f" % (s["spot"]["price"], s["wp"])
            tcol = C["dim"] if status == "pre" else C["sub"]
            tail = s["data_dt"].strftime("%H:%M")
            if status == "pre":
                tail += "·昨收"
            elif status == "live" and now_dt.weekday() < 5 and now_dt.time() < datetime.time(9, 30):
                tail = now_dt.strftime("%H:%M") + "·竞价"
            elif status == "stale":
                if not _in_trading_hours(s["data_dt"]):
                    dt_t = s["data_dt"].time()
                    if dt_t > datetime.time(15, 0):
                        tail = "15:00·收盘"
                    elif datetime.time(11, 30) < dt_t < datetime.time(13, 0):
                        tail = "11:30·午休"
                    elif dt_t < datetime.time(9, 30):
                        tail += "·竞价"
                    else:
                        tail += "·收盘"
                else:
                    tail += "·延迟"
            elif s.get("skew", 0) > 120 or s.get("drop_n", 0) > 0:
                tail += "·不同步"
            if pre_open:
                txt = "未开盘"
                col = C["sub"]
                sub = "昨收 " + self._fmt_basis(basis)
                sub_col = C["dim"]
                foot = ""
                tail = self._fmt_pct(s["basis_pct"])
                tcol = C["dim"]
        else:
            col, txt = C["dim"], "--.--"
            if pre_open:
                sub = "未开盘"
            else:
                sub = "获取失败，重试中…" if self.err else "正在获取行情…"
            foot, tail, sub_col, tcol = "", "", C["dim"], C["dim"]

        is_word = (txt == "未开盘")
        big_fam = FN if is_word else FNUM
        big_size = 13 if is_word else 29
        ch = self.compact_h
        foot_y = ch - 6
        big_y = 22 + (ch - 32) / 2.0
        big_size = self._fit(txt, big_size, "bold", big_fam, W - 2 * NUM_PAD, floor=9)
        sh_col = _blend_col("#000000", C["bg"], 0.72) if C["bg"] != "#f6f8fb" else _blend_col("#000000", C["bg"], 0.12)
        cv.create_text(W / 2.0 + 1.2, big_y + 1.4, text=txt, fill=sh_col, anchor="center",
                       font=self._font(big_size, "bold", big_fam))
        cv.create_text(W / 2.0, big_y, text=txt, fill=col, anchor="center",
                       font=self._font(big_size, "bold", big_fam))

        _b, _hi, _lo = self._spark_extremes()
        if _lo is not None:
            _ltxt = self._fmt_basis(_lo)
            _lsz = self._fit(_ltxt, 5.5, "bold", FNUM, 44, floor=4.0)
            self._foot_inset = self._measure(_ltxt, _lsz, "bold", FNUM) + 7
        else:
            self._foot_inset = 0
        lx, rx = 6 + getattr(self, "_foot_inset", 0), W - 6
        span = (rx - lx) - 8
        self._tail_avail = max(32, rx - lx - 2)
        sub_size, tail_size = 8.5, 7.0
        if tail:
            sw = self._measure(sub, sub_size, "bold", FN) if sub else 0
            tw = self._measure(tail, tail_size, "normal", FNUM)
            if sw + tw > span and sw + tw > 0:
                k = span * 0.92 / float(sw + tw)
                sub_size = max(5.5, sub_size * k)
                tail_size = max(5.5, tail_size * k)
        tail_fnt = self._font(tail_size, family=FNUM)
        if s is None:
            cv.create_text(W / 2.0, foot_y, text=sub, fill=sub_col, anchor="center",
                           font=self._font(sub_size, "bold"))
            self._tail_item = None
            self._tail_default = ("", tcol, tail_fnt)
        else:
            sub_w = self._measure(sub, sub_size, "bold", FN) if sub else 0
            tail_w = self._measure(tail, tail_size, "normal", FNUM) if tail else 0
            if sub:
                cv.create_text(lx, foot_y, text=sub, fill=sub_col, anchor="w",
                               font=self._font(sub_size, "bold"))
            self._tail_default = (tail, tcol, tail_fnt)
            self._tail_item = cv.create_text(
                rx, foot_y, text=tail, fill=tcol, anchor="e", font=tail_fnt)
            room = (rx - lx) - sub_w - tail_w - 10
            if foot and W >= 200 and self._measure(foot, 7.5, "normal", FNUM) <= room:
                cv.create_text(W / 2.0, foot_y, text=foot, fill=tcol, anchor="center",
                               font=self._font(7.5, family=FNUM))

        if self.expanded:
            self._render_detail(W)

        # 右下角缩放抓手：平时隐藏不挡字，仅鼠标移近右下角或拖拽缩放时才显现
        grip_st = "normal" if (self._hover_grip or self.resize is not None) else "hidden"
        for k in range(3):
            x2, y2 = W - 4 - k * 3, H - 4 - k * 3
            gid = cv.create_line(x2 - 3, y2, x2, y2 - 3,
                                 fill=C["grip"], width=1, capstyle="round",
                                 state=grip_st)
            self._grip_items.append(gid)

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

    def _spark_window(self):
        """计算走势线滚动窗口内的数据点与实时活动点，保证时间单调向右且不显示未收盘超前分钟。"""
        pts = list(self.spark or [])
        if len(pts) < 2:
            return None
        base = float(pts[0][1])
        s = self.snap
        tv = None
        if s and s.get("live") and s.get("data_dt"):
            tv = _sess_min_f(s["data_dt"])
        if tv is None:
            tv = _sess_min_f(datetime.datetime.now())
        if tv is None:
            tv = _sess_min(pts[-1][0])
        if tv is None:
            tv = 0.0

        lo = float(SPARK_WINDOW - SPARK_LEAD)
        hi = float(SESS_MIN - SPARK_WINDOW)
        L = min(max(tv - lo, 0.0), hi)

        cur_min_limit = int(tv) if (s and s.get("live")) else None
        live_mins_map = {}
        prod_live = self._live_mins.get(self.product)
        today_str = (s["data_dt"].strftime("%Y-%m-%d")
                     if (s and s.get("data_dt")) else datetime.datetime.now().strftime("%Y-%m-%d"))
        if prod_live and prod_live.get("date") == today_str:
            live_mins_map = prod_live.get("pts", {})

        raw_pts = []
        seen_i = set()
        for item in pts:
            hhmm, v = item[0], float(item[1])
            synced = bool(item[2]) if len(item) >= 3 else True
            i = _sess_min(hhmm)
            if i is None:
                continue
            if cur_min_limit is not None and i > cur_min_limit:
                continue
            if not synced:
                if hhmm in live_mins_map:
                    v = float(live_mins_map[hhmm])
                    synced = True
                else:
                    continue
            raw_pts.append((i, hhmm, v, synced, False))
            seen_i.add(i)

        # 用实时采样补齐历史 K 线末尾到当前分钟之间的空档
        if live_mins_map:
            last_hist_i = raw_pts[-1][0] if raw_pts else -1
            extra = []
            for hhmm, lv in live_mins_map.items():
                i = _sess_min(hhmm)
                if i is None or i <= last_hist_i or i in seen_i:
                    continue
                if cur_min_limit is not None and i > cur_min_limit:
                    continue
                extra.append((i, hhmm, float(lv), True, True))
            extra.sort(key=lambda x: x[0])
            raw_pts.extend(extra)

        pts_win = []
        prev_i = None
        for i, hhmm, v, synced, is_live_src in raw_pts:
            if i < L - 1e-6:
                prev_i = i
                continue
            gap_before = (not synced) or (prev_i is not None and (i - prev_i) > 1.5)
            pts_win.append((i, hhmm, v, gap_before, is_live_src))
            prev_i = i

        live_pt = None
        if s and tv is not None:
            live_i = min(tv, L + SPARK_WINDOW)
            if pts_win and live_i < pts_win[-1][0]:
                live_i = min(max(live_i, pts_win[-1][0]), L + SPARK_WINDOW)
            live_hh = s["data_dt"].strftime("%H:%M") if s.get("data_dt") else "最新"
            live_gap = bool(pts_win and (live_i - pts_win[-1][0]) > 1.5)
            live_pt = (live_i, live_hh, float(s["basis"]), live_gap)

        return base, tv, L, pts_win, live_pt

    def _spark_extremes(self):
        """返回走势窗口内（含活动点）的最高 / 最低基差文本，供左上、左下两处标注用。

        和 _render_spark 用同一套滚动窗口算法，所以标注画在哪一帧都对得上曲线。
        """
        win = self._spark_window()
        if win is None:
            return None, None, None
        base, _tv, _L, pts_win, live_pt = win
        vals = [v for _, _, v, _, _ in pts_win]
        if live_pt is not None:
            vals.append(live_pt[2])
        if not vals:
            return None, None, None
        return base, max(vals), min(vals)

    def _render_spark(self, W, H, live_only=False):
        """当日基差分时线：60 分钟滚动窗口 + 悬停读数点集 + 角落极值微胶囊。"""
        cv = self.cv
        C = self.C
        self._spark_pts_px = []
        spark_col = _blend_col(C["spark"], C["bg"], self.spark_alpha)
        gap_col = _blend_col("#e0a94f", C["bg"], max(0.55, self.spark_alpha))
        ch = self.compact_h
        x1, x2 = 1, W - 1
        y1 = SPARK_TOP
        y2 = ch - 15
        if x2 - x1 < 16 or y2 - y1 < 8:
            return
        win = self._spark_window()
        if win is None:
            cv.create_line(x1, (y1 + y2) / 2.0, x2, (y1 + y2) / 2.0,
                           fill=C["line"], width=1, dash=(2, 4))
            return

        base, tv, L, pts_win, live_pt = win

        def px(i):
            return x1 + (x2 - x1) * (i - L) / float(SPARK_WINDOW)

        xs, ys, hhmms, gaps, live_srcs = [], [], [], [], []
        for i, hhmm, v, gap_before, is_live_src in pts_win:
            xs.append(px(i))
            ys.append(v - base)
            hhmms.append(hhmm)
            gaps.append(gap_before)
            live_srcs.append(is_live_src)

        live = None
        if live_pt is not None:
            live = (px(live_pt[0]), live_pt[2] - base)

        n = len(ys)
        if n < 2 and live is None:
            cv.create_line(x1, (y1 + y2) / 2.0, x2, (y1 + y2) / 2.0,
                           fill=C["line"], width=1, dash=(2, 4))
            return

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
            return y2 - (v - bot) * (y2 - y1) / span

        tu, td = self.scale_target
        if tu is not None and td is not None and (
                abs(tu - top) > 1e-3 or abs(td - bot) > 1e-3):
            self._scale_kick()

        line_x = list(xs)
        line_y = [py(v) for v in ys]
        line_gap = list(gaps)
        for x_, y_, hh_, v_, lsrc_ in zip(xs, line_y, hhmms, ys, live_srcs):
            self._spark_pts_px.append((x_, y_, hh_, base + v_, lsrc_))
        if live:
            ly_live = py(live[1])
            line_x.append(live[0])
            line_y.append(ly_live)
            line_gap.append(live_pt[3])
            live_hh = live_pt[1]
            self._spark_pts_px.append((live[0], ly_live, live_hh, base + live[1], True))

        if len(line_x) >= 2:
            # 按是否跨越未同步空档分段绘制：已同步/已补完段为实线，未同步空档为琥珀虚线
            solid_poly = [line_x[0], line_y[0]]
            for k in range(1, len(line_x)):
                if line_gap[k]:
                    if len(solid_poly) >= 4:
                        cv.create_line(*solid_poly, fill=spark_col, width=2.2, joinstyle="round")
                    cv.create_line(line_x[k - 1], line_y[k - 1], line_x[k], line_y[k],
                                   fill=gap_col, width=1.8, dash=(3, 3), capstyle="round")
                    solid_poly = [line_x[k], line_y[k]]
                else:
                    solid_poly.extend([line_x[k], line_y[k]])
            if len(solid_poly) >= 4:
                cv.create_line(*solid_poly, fill=spark_col, width=2.2, joinstyle="round")

        # 角落极值文字 + 轻量底胶囊，避免最高点数字与走势蓝线糊在一起
        vmax = max(span_vals) if span_vals else 0.0
        vmin = min(span_vals) if span_vals else 0.0
        htxt = self._fmt_basis(base + vmax)
        ltxt = self._fmt_basis(base + vmin)
        hsize = self._fit(htxt, 5.5, "bold", FNUM, 44, floor=4.0)
        lsize = self._fit(ltxt, 5.5, "bold", FNUM, 44, floor=4.0)
        pill_bg = _blend_col(C["bg2"], C["bg"], 0.78)
        pill_bd = _blend_col(C["line"], C["bg"], 0.55)

        ext_col = _blend_col(C["fg"], C["bg"], 0.85)
        hw = self._measure(htxt, hsize, "bold", FNUM)
        hh = max(8.5, hsize * 1.45)
        self._round_rect(x1 + 1, y1 - 0.5, x1 + hw + 5, y1 + hh, 2.5,
                         fill=pill_bg, outline=pill_bd, width=0.6)
        cv.create_text(x1 + 3, y1 + hh / 2.0, text=htxt, anchor="w", fill=ext_col,
                       font=self._font(hsize, "bold", FNUM))

        lw = self._measure(ltxt, lsize, "bold", FNUM)
        lh = max(8.5, lsize * 1.45)
        self._round_rect(x1 + 1, ch - lh - 1.5, x1 + lw + 5, ch - 1, 2.5,
                         fill=pill_bg, outline=pill_bd, width=0.6)
        cv.create_text(x1 + 3, ch - lh / 2.0 - 1.2, text=ltxt, anchor="w",
                       fill=ext_col, font=self._font(lsize, "bold", FNUM))

        # 最新点：红点
        if live:
            lx2_, ly2_ = live[0], py(live[1])
            cx = min(max(lx2_, 2.5), W - 2.5)
            cv.create_oval(cx - 2.3, ly2_ - 2.3, cx + 2.3, ly2_ + 2.3,
                           fill=C["up"], outline=C["bg"], width=0.8)

    def _render_detail(self, W):
        cv = self.cv
        C = self.C
        s = self.snap
        y = self.compact_h

        cv.create_line(14, y + 6, W - 14, y + 6, fill=C["line"])

        def row_label(x, yy, text, col=None, size=9, weight="normal", anchor="w", fam=None):
            cv.create_text(x, yy, text=text, fill=col or C["sub"], anchor=anchor,
                           font=self._font(size, weight, fam))

        if not s:
            row_label(W / 2.0, y + 40, "等待行情数据…", C["dim"], 9, anchor="center")
            return

        sp = s["spot"]
        # 现货
        cv.create_text(16, y + 26, text="现货", anchor="w", fill=C["dim"],
                       font=self._font(8))
        cv.create_text(46, y + 26, text="%.2f" % sp["price"], anchor="w", fill=C["fg"],
                       font=self._font(11, "bold", FNUM))
        schg = sp["price"] - sp["preclose"]
        spct = schg / sp["preclose"] * 100 if sp["preclose"] else 0.0
        scol = C["up"] if schg > 0 else (C["down"] if schg < 0 else C["sub"])
        cv.create_text(W - 16, y + 26, text="%+.2f  %+.2f%%" % (schg, spct), anchor="e",
                       fill=scol, font=self._font(9, family=FNUM))
        row_label(16, y + 45,
                  "开 %.2f   高 %.2f   低 %.2f" % (sp["open"], sp["high"], sp["low"]),
                  C["dim"], 7.5)

        # 期货加权
        cv.create_text(16, y + 69, text="加权", anchor="w", fill=C["dim"],
                       font=self._font(8))
        cv.create_text(46, y + 69, text="%.2f" % s["wp"], anchor="w", fill=C["fg"],
                       font=self._font(11, "bold", FNUM))
        wcol = C["up"] if s["wp_chg"] > 0 else (C["down"] if s["wp_chg"] < 0 else C["sub"])
        cv.create_text(W - 16, y + 69, text="%+.2f  %+.2f%%" % (s["wp_chg"], s["wp_chg_pct"]),
                       anchor="e", fill=wcol, font=self._font(9, family=FNUM))

        # 今日基差对比（昨收 / 较昨收变化 / 开盘基差）
        by = y + 91
        b_pre = s.get("basis_pre")
        b_chg = s.get("basis_chg")
        b_open = s.get("basis_open")
        if b_open is None and self.spark:
            b_open = float(self.spark[0][1])
        if s.get("phase") == "pre":
            row_label(16, by, "昨收 %s" % self._fmt_basis(s["basis"]), C["sub"], 7.5, fam=FNUM)
            row_label(W - 16, by, "上交易日收盘口径", C["dim"], 7.5, anchor="e")
        else:
            pre_txt = ("昨收 %s" % self._fmt_basis(b_pre)) if b_pre is not None else "昨收 --"
            row_label(16, by, pre_txt, C["dim"], 7.5, fam=FNUM)
            if b_chg is not None:
                # 基差变大(+)红、变小(-)绿
                ccol = C["up"] if b_chg > 0 else (C["down"] if b_chg < 0 else C["sub"])
                row_label(W / 2.0, by, "较昨收 %s" % self._fmt_basis(b_chg),
                          ccol, 7.5, "bold", anchor="center", fam=FNUM)
            if b_open is not None:
                row_label(W - 16, by, "开盘 %s" % self._fmt_basis(b_open),
                          C["dim"], 7.5, anchor="e", fam=FNUM)

        cv.create_line(14, y + 106, W - 14, y + 106, fill=C["line"])

        # 合约表 + 隐形权重占比底条
        c_px, c_price, c_chg, c_oi = 16, 120, 172, 232
        hy = y + 120
        row_label(c_px, hy, "合约", C["dim"], 7.5)
        row_label(c_price, hy, "最新", C["dim"], 7.5, anchor="e")
        row_label(c_chg, hy, "涨跌", C["dim"], 7.5, anchor="e")
        row_label(c_oi, hy, "持仓", C["dim"], 7.5, anchor="e")
        row_label(W - 16, hy, "权重", C["dim"], 7.5, anchor="e")

        bar_col = _blend_col(C["bar"], C["bg"], 0.45)
        bar_max_w = max(36.0, (W - 14) - (c_oi + 6))   # 严格落在「权重」列内，绝不切穿「持仓」数字
        max_w = max((float(r["w"]) for r in s["rows"]), default=0.5)
        bar_norm = max(0.5, max_w)
        ry = y + 139
        for r in s["rows"]:
            # 横向权重进度底条（右对齐落在权重列内，一眼看清主力与远月占比）
            bw = max(4.0, bar_max_w * min(1.0, max(0.0, float(r["w"]) / bar_norm)))
            self._round_rect(W - 14 - bw, ry - 7.5, W - 14, ry + 7.5, 2.5,
                             fill=bar_col, outline="")
            rcol = C["up"] if r["chg"] > 0 else (C["down"] if r["chg"] < 0 else C["sub"])
            row_label(c_px, ry, r["code"], C["fg"], 8.5, "bold", fam=FNUM)
            row_label(c_price, ry, "%.2f" % r["price"], C["fg"], 8.5, anchor="e", fam=FNUM)
            row_label(c_chg, ry, "%+.2f" % r["chg"], rcol, 8.5, anchor="e", fam=FNUM)
            row_label(c_oi, ry, "{:,}".format(int(r["oi"])), C["sub"], 8.5, anchor="e", fam=FNUM)
            row_label(W - 16, ry, "%.1f%%" % (r["w"] * 100), C["sub"], 8.5, anchor="e", fam=FNUM)
            ry += 20

        dy = ry + 3
        cv.create_line(14, dy, W - 14, dy, fill=C["line"])
        amt = (" · 成交 %.0f亿" % (sp["amount"] / 1e8)) if sp.get("amount") else ""
        acfg = self._prod_alert()
        al_tag = ""
        if acfg["hi"] is not None or acfg["lo"] is not None:
            al_tag = " · 预警开"
        cv.create_text(W / 2.0, dy + 16,
                       text="持仓量加权(文华口径)%s%s · %ds" % (amt, al_tag, self.interval),
                       fill=C["dim"], anchor="center", font=self._font(7))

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
                    prod, snap = payload
                    if snap and snap.get("live") and snap.get("data_dt"):
                        dt_s = snap["data_dt"]
                        hhmm_s = dt_s.strftime("%H:%M")
                        if _sess_min(hhmm_s) is not None:
                            d_str = dt_s.strftime("%Y-%m-%d")
                            bucket = self._live_mins.get(prod)
                            if not bucket or bucket.get("date") != d_str:
                                bucket = {"date": d_str, "pts": {}}
                                self._live_mins[prod] = bucket
                            bucket["pts"][hhmm_s] = float(snap["basis"])
                    if prod == self.product:
                        self.snap = snap
                        self.err, self.err_count = None, 0
                        self._check_alert(snap)
                        dirty = True
                elif kind == "spark":
                    prod, pts = payload
                    if prod == self.product and pts:
                        self.spark = pts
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
                    if isinstance(payload, tuple) and len(payload) == 2:
                        prod, err_msg = payload
                        if prod != self.product:
                            continue
                    else:
                        err_msg = payload
                    self.err_count += 1
                    self.err = err_msg
                    dirty = True
        except queue.Empty:
            pass
        if self._updating and self._upd_mode == "progress" and self.upd_win is not None:
            if time.time() - self._upd_redraw >= 0.45:
                self._refresh_progress()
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
        """返回命中的按钮名：'close' / 'toggle' / 'prod:XX' / 'grip' / 'edge_r' / 'edge_b' / None"""
        s = self.S
        W = self.W * s
        H = self.H * s
        if x >= W - 22 * s and y >= H - 22 * s:
            return "grip"
        if abs(x - (W - 10 * s)) <= 8.5 * s and abs(y - 12 * s) <= 8.5 * s:
            return "close"
        if abs(x - (W - 27 * s)) <= 8.5 * s and abs(y - 12 * s) <= 8.5 * s:
            return "toggle"
        cx, cy = x / float(s), y / float(s)
        for x1, y1, x2, y2, pk, _, _, _ in self._prod_btns:
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                return "prod:" + pk
        if not self.expanded:
            if x >= W - 6 * s and y > 22 * s and y < H - 16 * s:
                return "edge_r"
            if y >= H - 6 * s and x < W - 16 * s:
                return "edge_b"
        return None

    def _on_press(self, e):
        hit = self._hit(e.x, e.y)
        if hit == "close":
            self.close()
            return
        if hit == "toggle":
            self.toggle()
            return
        if hit and hit.startswith("prod:"):
            self.set_product(hit[5:])
            return
        if hit == "grip":
            self.resize = ("scale", e.x_root, e.y_root, self.S)
            return
        if hit == "edge_r":
            self.resize = ("w", e.x_root, e.y_root, self.compact_w)
            return
        if hit == "edge_b":
            self.resize = ("h", e.x_root, e.y_root, self.compact_h)
            return
        self.drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def _on_drag(self, e):
        if self.resize is not None:
            mode, x0, y0, v0 = self.resize
            dx, dy = e.x_root - x0, e.y_root - y0
            if mode == "scale":
                bw, bh = self._size()
                if abs(dx) >= abs(dy):
                    ns = (bw * v0 + dx) / float(bw)
                else:
                    ns = (bh * v0 + dy) / float(bh)
                # 不再强制按主屏裁切，确保副屏/屏幕外也能自由缩放
                ns = min(2.5, max(0.75, ns))
                if abs(ns - self.S) >= 0.005:
                    self.S = round(ns, 3)
                    self._apply_geometry(anchor=False)
                    self.render()
            elif mode == "w":
                nw = min(320, max(92, int(round(v0 + dx / float(self.S)))))
                if nw != self.compact_w:
                    self.compact_w = nw
                    self._apply_geometry(anchor=False)
                    self.render()
            elif mode == "h":
                nh = min(240, max(72, int(round(v0 + dy / float(self.S)))))
                if nh != self.compact_h:
                    self.compact_h = nh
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
            self.cfg["compact_w"] = self.compact_w
            self.cfg["compact_h"] = self.compact_h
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
        now_ts = time.monotonic()
        if now_ts - self._last_toggle_ts < TOGGLE_COOLDOWN:
            return
        self._last_toggle_ts = now_ts
        self.expanded = not self.expanded
        self.cfg["expanded"] = self.expanded
        save_cfg(self.cfg)
        self._apply_geometry(anchor=True)     # 主屏贴边向内展开；屏幕外/副屏保持原坐标不动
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

        # 品种切换（当前切换 + 顶部快捷按钮自定义 + 一键只看单品种）
        psub = tk.Menu(m, tearoff=0)
        pvar = tk.StringVar(value=self.product)
        for pk in PRODUCT_ORDER:
            pinfo = PRODUCTS[pk]
            psub.add_radiobutton(
                label="切换到 %s (%s)" % (pinfo["name"], pk),
                variable=pvar, value=pk,
                command=lambda v=pk: self.set_product(v),
            )
        psub.add_separator()
        en_vars = []
        for pk in PRODUCT_ORDER:
            pinfo = PRODUCTS[pk]
            ev = tk.BooleanVar(value=(pk in self.enabled_products))
            en_vars.append(ev)
            psub.add_checkbutton(
                label="外置按钮包含 %s (%s)" % (pinfo["name"], pinfo["short"]),
                variable=ev,
                command=lambda v=pk, bv=ev: self.toggle_enabled_product(v, bv.get()),
            )
        psub.add_separator()
        for pk in PRODUCT_ORDER:
            pinfo = PRODUCTS[pk]
            psub.add_command(
                label="只看 %s" % pinfo["name"],
                command=lambda v=pk: self.set_only_product(v),
            )
        psub.add_command(label="显示全部三品种", command=lambda: self.set_enabled_products(list(PRODUCT_ORDER)))
        m.add_cascade(label="品种切换（%s）" % PRODUCTS[self.product]["name"], menu=psub)

        # 基差提醒（上限 / 下限 / 提示音）
        acfg = self._prod_alert()
        al_parts = []
        if acfg["lo"] is not None:
            al_parts.append("<%s" % self._fmt_basis(acfg["lo"]))
        if acfg["hi"] is not None:
            al_parts.append(">%s" % self._fmt_basis(acfg["hi"]))
        al_lbl = "基差提醒（%s）" % (" / ".join(al_parts) if al_parts else "未开启")
        alsub = tk.Menu(m, tearoff=0)
        hi_txt = ("当前 %s" % self._fmt_basis(acfg["hi"])) if acfg["hi"] is not None else "未设置"
        lo_txt = ("当前 %s" % self._fmt_basis(acfg["lo"])) if acfg["lo"] is not None else "未设置"
        alsub.add_command(label="设置上限提醒…（%s）" % hi_txt,
                          command=lambda: self.prompt_alert("hi"))
        alsub.add_command(label="设置下限提醒…（%s）" % lo_txt,
                          command=lambda: self.prompt_alert("lo"))
        sndvar = tk.BooleanVar(value=acfg["sound"])
        alsub.add_checkbutton(label="触发时播放提示音", variable=sndvar,
                              command=lambda: self.set_alert_sound(sndvar.get()))
        if al_parts:
            alsub.add_separator()
            alsub.add_command(label="清除当前品种提醒", command=self.clear_alert)
        m.add_cascade(label=al_lbl, menu=alsub)
        m.add_separator()

        # 外观主题
        tsub = tk.Menu(m, tearoff=0)
        tvar = tk.StringVar(value=self.theme)
        for tk_ in THEME_ORDER:
            tsub.add_radiobutton(
                label=THEMES[tk_]["label"],
                variable=tvar, value=tk_,
                command=lambda v=tk_: self.set_theme(v),
            )
        m.add_cascade(label="外观主题（%s）" % self.C["label"], menu=tsub)

        sub = tk.Menu(m, tearoff=0)
        ivar = tk.IntVar(value=self.interval)
        for iv in INTERVAL_CHOICES:
            sub.add_radiobutton(label="%d 秒" % iv, variable=ivar, value=iv,
                                command=lambda v=iv: self.set_interval(v))
        m.add_cascade(label="刷新间隔（当前 %ds）" % self.interval, menu=sub)
        m.add_command(label="立即刷新", command=self.refresh_now)
        dsub = tk.Menu(m, tearoff=0)
        dvar = tk.IntVar(value=self.dec)
        for dv in DEC_CHOICES:
            dlbl = "整数（0 位）" if dv == 0 else ("%d 位小数" % dv)
            dsub.add_radiobutton(label=dlbl, variable=dvar, value=dv,
                                 command=lambda v=dv: self.set_decimals(v))
        dec_cur = "整数" if self.dec == 0 else ("%d 位" % self.dec)
        m.add_cascade(label="小数点位数（当前 %s）" % dec_cur, menu=dsub)
        sp_var = tk.BooleanVar(value=self.show_plus)
        m.add_checkbutton(label="大数字正数显示 + 号", variable=sp_var,
                          command=self.toggle_show_plus)
        asub = tk.Menu(m, tearoff=0)
        avar = tk.DoubleVar(value=self.alpha)
        for av in ALPHA_CHOICES:
            asub.add_radiobutton(label="%d%%" % int(round(av * 100)), variable=avar, value=av,
                                 command=lambda v=av: self.set_alpha(v))
        m.add_cascade(label="窗口不透明度（当前 %d%%）" % int(round(self.alpha * 100)), menu=asub)
        ssub = tk.Menu(m, tearoff=0)
        svar = tk.DoubleVar(value=self.spark_alpha)
        for sv in SPARK_ALPHA_CHOICES:
            ssub.add_radiobutton(label="%d%%" % int(round(sv * 100)), variable=svar, value=sv,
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
        m.add_command(label="恢复默认大小（当前 %d×%d · %d%%）" % (
            self.compact_w, self.compact_h, int(round(self.S * 100))), command=self.reset_size)
        m.add_separator()
        m.add_command(label="退出", command=self.close)
        # 保留所有菜单变量引用，防止弹窗期间被 GC 导致单选/勾选标记消失
        self._menu_vars = [pvar, sndvar, tvar, ivar, dvar, avar, svar, topvar, autov] + en_vars
        return m

    def _on_menu(self, e):
        m = self._build_menu()
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def set_product(self, prod):
        p = str(prod or DEFAULT_PRODUCT).upper()
        if p not in PRODUCTS:
            return
        if p not in self.enabled_products:
            self.enabled_products = [k for k in PRODUCT_ORDER if k in self.enabled_products or k == p]
            self.cfg["enabled_products"] = list(self.enabled_products)
        if p == self.product:
            save_cfg(self.cfg)
            self.render()
            return
        self.product = p
        self.cfg["product"] = p
        save_cfg(self.cfg)
        self.snap = None
        self.spark = []
        self._spark_pts_px = []
        self.scale_up = None
        self.scale_dn = None
        self.scale_target = (None, None)
        self._scale_min = None
        self._alert_state = None
        self._alert_flash = 0
        self.err = None
        self.err_count = 0
        self.feed.kick()
        self.spark_feed.kick(force=True)
        self.render()

    def set_enabled_products(self, prods):
        en = [p for p in PRODUCT_ORDER if p in prods]
        if not en:
            en = [self.product]
        self.enabled_products = en
        self.cfg["enabled_products"] = list(en)
        if self.product not in en:
            self.set_product(en[0])
        else:
            save_cfg(self.cfg)
            self.render()

    def toggle_enabled_product(self, prod, on):
        en = list(self.enabled_products)
        if on:
            if prod not in en:
                en.append(prod)
        else:
            if len(en) <= 1 and prod in en:
                return   # 至少保留一个品种
            en = [p for p in en if p != prod]
        self.set_enabled_products(en)

    def set_only_product(self, prod):
        if prod not in PRODUCTS:
            return
        self.enabled_products = [prod]
        self.cfg["enabled_products"] = [prod]
        self.set_product(prod)

    def set_theme(self, th):
        t = str(th or DEFAULT_THEME).lower()
        if t not in THEMES or t == self.theme:
            return
        self.theme = t
        self.C = THEMES[t]
        self.cfg["theme"] = t
        save_cfg(self.cfg)
        if self._use_dwm:
            try:
                self.root.configure(bg=self.C["bg"])
                self.cv.configure(bg=self.C["bg"])
            except Exception:
                pass
        self.render()

    def prompt_alert(self, kind):
        acfg = self._prod_alert()
        cur = acfg[kind]
        label = "上限（基差 ≥ 此值时提醒）" if kind == "hi" else "下限（基差 ≤ 此值时提醒）"
        init = ("%.1f" % cur) if cur is not None else ""
        val = simpledialog.askstring(
            "%s · 基差提醒" % PRODUCTS[self.product]["name"],
            "输入%s：\n（留空点确定即清除该项）" % label,
            initialvalue=init,
            parent=self.root,
        )
        if val is None:
            return
        s = val.strip()
        if not s:
            acfg[kind] = None
        else:
            try:
                acfg[kind] = float(s)
            except ValueError:
                messagebox.showwarning(APP_NAME, "请输入有效数字（如 80 或 -10）。", parent=self.root)
                return
        self.alerts[self.product] = acfg
        self.cfg["alerts"] = self.alerts
        save_cfg(self.cfg)
        self._alert_state = None
        if self.snap:
            self._check_alert(self.snap)
        self.render()

    def set_alert_sound(self, on):
        acfg = self._prod_alert()
        acfg["sound"] = bool(on)
        self.alerts[self.product] = acfg
        self.cfg["alerts"] = self.alerts
        save_cfg(self.cfg)

    def clear_alert(self):
        acfg = self._prod_alert()
        acfg["hi"] = None
        acfg["lo"] = None
        self.alerts[self.product] = acfg
        self.cfg["alerts"] = self.alerts
        save_cfg(self.cfg)
        self._alert_state = None
        self._alert_flash = 0
        self.render()

    def set_interval(self, v):
        self.interval = int(v)
        self.cfg["interval"] = self.interval
        save_cfg(self.cfg)
        self.feed.kick()
        self.render()

    def set_decimals(self, v):
        try:
            _d = int(v)
        except (TypeError, ValueError):
            _d = 0
        self.dec = _d if _d in DEC_CHOICES else 0
        self.cfg["decimals"] = self.dec
        save_cfg(self.cfg)
        self.render()

    def toggle_show_plus(self):
        self.show_plus = not self.show_plus
        self.cfg["show_plus"] = self.show_plus
        save_cfg(self.cfg)
        self.render()

    def reset_size(self):
        self.S = DEFAULT_SCALE
        self.compact_w = COMPACT_W
        self.compact_h = COMPACT_H
        self.cfg["scale"] = self.S
        self.cfg["compact_w"] = self.compact_w
        self.cfg["compact_h"] = self.compact_h
        save_cfg(self.cfg)
        self._apply_geometry(anchor=True)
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
        cv.bind("<MouseWheel>", self._on_upd_wheel)

        txt = tk.Text(
            win, bg=COL["bg2"], fg=COL["sub"], bd=0, highlightthickness=0,
            wrap="word", cursor="arrow", padx=0, pady=0, relief="flat",
            font=self._font(8 * (self.S or 1.0)), selectbackground=COL["line"],
            selectforeground=COL["fg"], exportselection=False,
        )
        txt.configure(yscrollcommand=self._sync_upd_sb)
        txt.bind("<MouseWheel>", self._on_upd_wheel)
        txt.bind("<Key>", lambda e: "break")

        sb = tk.Canvas(win, bg=COL["bg2"], highlightthickness=0, bd=0, cursor="hand2")
        sb.bind("<Button-1>", self._on_upd_sb_click)
        sb.bind("<B1-Motion>", self._on_upd_sb_drag)

        self._upd_cv = cv
        self._upd_text = txt
        self._upd_sb = sb
        self.upd_win = win
        self._render_upd_popup()
        # 先画完再挂图标，保证首帧就有内容
        try:
            _apply_icon(win)
        except Exception:
            pass

    def _sync_upd_sb(self, first, last):
        self._upd_sb_range = (float(first), float(last))
        sb = self._upd_sb
        if sb is None or not sb.winfo_ismapped():
            return
        try:
            sb.delete("all")
            f, l = float(first), float(last)
            if f <= 0.0 and l >= 1.0:
                return
            w = max(4, sb.winfo_width())
            h = max(12, sb.winfo_height())
            y1 = max(0, int(round(f * h)))
            y2 = min(h, max(y1 + 14, int(round(l * h))))
            self._round_rect_cv(sb, 1, y1, w - 1, y2, 2,
                                fill=COL["line"], outline="")
        except Exception:
            pass

    def _on_upd_wheel(self, e):
        if self._upd_mode != "info" or self._upd_text is None:
            return
        try:
            delta = -1 if e.delta > 0 else 1
            self._upd_text.yview_scroll(delta * 2, "units")
        except Exception:
            pass
        return "break"

    def _on_upd_sb_click(self, e):
        self._scroll_upd_to_y(e.y)

    def _on_upd_sb_drag(self, e):
        self._scroll_upd_to_y(e.y)

    def _scroll_upd_to_y(self, py):
        sb = self._upd_sb
        txt = self._upd_text
        if sb is None or txt is None:
            return
        try:
            h = max(1, sb.winfo_height())
            f, l = self._upd_sb_range
            span = max(0.01, l - f)
            pos = (py / float(h)) - span / 2.0
            pos = max(0.0, min(1.0 - span, pos))
            txt.yview_moveto(pos)
        except Exception:
            pass

    def _hide_upd_text(self):
        for w in (self._upd_text, self._upd_sb):
            if w is not None:
                try:
                    w.place_forget()
                except Exception:
                    pass

    def _render_upd_popup(self):
        cv = self._upd_cv
        if cv is None or not self.releases:
            return
        cv.delete("all")
        if self._upd_mode == "progress":
            self._hide_upd_text()
            self._render_upd_progress(cv)
            if self.S != 1.0:
                cv.scale("all", 0, 0, self.S, self.S)
            return
        w, h = UPD_W, UPD_H
        s = self.S or 1.0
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
        err_h = 18 if self._upd_err_msg else 0
        if self._upd_err_msg:
            cv.create_text(14, by - 10, text=self._upd_err_msg, anchor="w",
                           fill=COL["up"], font=self._font(7.5), width=w - 28)

        notes = it.get("notes") or "（这个版本没填更新说明）"
        txt = self._upd_text
        sb = self._upd_sb
        if txt is not None and sb is not None:
            tx1, ty1 = 14, 52
            tw = w - 34
            th = max(36, by - ty1 - 8 - err_h)
            txt.configure(state="normal", font=self._font(8 * s))
            txt.delete("1.0", "end")
            txt.insert("1.0", notes)
            txt.yview_moveto(0.0)
            txt.configure(state="disabled")
            txt.place(x=int(tx1 * s), y=int(ty1 * s),
                      width=int(tw * s), height=int(th * s))
            sb_w = max(5, int(6 * s))
            sb.place(x=int((w - 16) * s), y=int(ty1 * s),
                     width=sb_w, height=int(th * s))
            self.upd_win.after_idle(lambda: self._sync_upd_sb(*txt.yview()))
        self._popup_msg = None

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
            hint = self._upd_status
            if not hint and done <= 0:
                if el < 3.0:
                    hint = "正在连接 GitHub…"
                else:
                    hint = "连接较慢（%ds），未开代理可能无法连接…" % int(el)
            if hint:
                cv.create_text(w / 2.0, h - 56, text=hint,
                               anchor="center", fill=COL["dim"], font=self._font(7.5))
            self._popup_btn(cv, w / 2.0 - 52, h - 44, w / 2.0 + 52, h - 16,
                            "取消", COL["fg"])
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
                    self._upd_err_msg = ""
                    self._render_upd_popup()
                return
            if ex >= 282:
                if self.upd_idx < len(self.releases) - 1:
                    self.upd_idx += 1
                    self._upd_err_msg = ""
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
        self._upd_text = None
        self._upd_sb = None
        self._upd_cv = None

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
        self._upd_err_msg = ""
        self._upd_gen += 1
        gen = self._upd_gen
        self._upd_done = 0
        self._upd_total = int(info.get("size") or 0)
        self._upd_t0 = time.time()
        self._upd_status = ""          # 清掉上一轮的「正在安装」
        self._render_upd_popup()
        threading.Thread(target=self._do_self_update, args=(info, gen), daemon=True).start()

    def _upd_progress(self, done, total):
        """下载进度回调（跑在下载线程里，只往队列丢，界面在主线程刷）。"""
        self.q.put(("progress", (done, total)))

    def _upd_cancelled(self):
        return bool(self._upd_cancel)

    def _set_upd_sess(self, sess):
        self._upd_sess = sess

    def _close_upd_sess_async(self):
        sess = self._upd_sess
        self._upd_sess = None
        if sess is not None:
            threading.Thread(target=lambda: self._safe_close(sess), daemon=True).start()

    @staticmethod
    def _safe_close(sess):
        try:
            sess.close()
        except Exception:
            pass

    def _do_self_update(self, info, gen):
        try:
            tmp = os.path.join(tempfile.gettempdir(),
                               "hs300_update_%s_%d.exe" % (info["version"], os.getpid()))
            download_release_asset(
                info, tmp,
                on_progress=lambda d, t: (self._upd_progress(d, t) if gen == self._upd_gen else None),
                should_cancel=lambda: self._upd_cancelled() or gen != self._upd_gen,
                on_session=self._set_upd_sess,
            )
            if gen != self._upd_gen:
                return
            # 下载完 -> 先切到「正在安装」，让用户看到进度条走满
            self.q.put(("progress", (os.path.getsize(tmp), os.path.getsize(tmp))))
            self.q.put(("installing", None))
            time.sleep(0.5)
            if gen != self._upd_gen:
                return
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
            if gen != self._upd_gen:
                return
            if "已取消" in str(e):
                self.q.put(("upd_cancel", None))
            else:
                self.q.put(("upderr", "更新失败：%s" % e))
        finally:
            if gen == self._upd_gen:
                self._upd_sess = None

    def _on_upd_cancel_click(self):
        self._upd_cancel = True
        self._upd_gen += 1
        self._upd_busy = False
        self._updating = False
        self._upd_status = ""
        self._close_upd_sess_async()
        self._upd_mode = "info"
        self._render_upd_popup()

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
        self._upd_err_msg = str(msg)
        try:
            self._render_upd_popup()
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


def _clean_notes(text, limit=4000):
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


def _fmt_dl_err(e):
    """把 requests 底层异常转成可读的中文提示。"""
    if isinstance(e, (requests.exceptions.ConnectTimeout, requests.exceptions.ReadTimeout)):
        return "连接 GitHub 超时，请检查网络或代理设置"
    if isinstance(e, (requests.exceptions.ProxyError, requests.exceptions.SSLError,
                      requests.exceptions.ConnectionError)):
        return "无法连接 GitHub，请确认网络或代理已开启"
    if isinstance(e, requests.exceptions.HTTPError) and e.response is not None:
        return "下载失败（HTTP %s）" % e.response.status_code
    return str(e)


def download_release_asset(info, dst, attempts=2, on_progress=None, should_cancel=None,
                           on_session=None):
    """下载 Release 附件到 dst，带进度回调、校验、快速取消和重试。返回 True / 抛异常。"""
    urls = [u for u in (info.get("exe"), info.get("api_exe")) if u]
    last = None
    total = int(info.get("size") or 0)
    for url in urls:
        api = "api.github.com" in url
        for _ in range(attempts):
            if should_cancel is not None and should_cancel():
                raise RuntimeError("已取消")
            sess = None
            try:
                headers = {"User-Agent": "hs300-basis-widget/%s" % APP_VERSION,
                           "Accept-Encoding": "identity"}   # 别让代理压缩二进制
                if api:
                    headers["Accept"] = "application/octet-stream"
                done = 0
                sess = requests.Session()
                if on_session is not None:
                    on_session(sess)
                with sess.get(url, stream=True, timeout=(8, 15), headers=headers) as r:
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
                if should_cancel is not None and should_cancel():
                    raise RuntimeError("已取消")
                last = e
                if "已取消" in str(e):
                    raise
                try:
                    if os.path.exists(dst):
                        os.remove(dst)
                except OSError:
                    pass
                for _ in range(10):
                    if should_cancel is not None and should_cancel():
                        raise RuntimeError("已取消")
                    time.sleep(0.1)
            finally:
                if sess is not None:
                    try:
                        sess.close()
                    except Exception:
                        pass
    raise RuntimeError(_fmt_dl_err(last) if last else "下载失败")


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
