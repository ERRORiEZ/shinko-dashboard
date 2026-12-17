import streamlit as st
import pandas as pd
import numpy as np
import time
import io
import os
import gzip
import html
import urllib.request
import urllib.parse
import urllib.error
import json
from numbers import Number

# ==========================================
# ฟังก์ชันช่วยแปลง ค.ศ. เป็น พ.ศ. (ภาษาไทย)
# ==========================================
THAI_MONTHS = {
    1: 'มกราคม', 2: 'กุมภาพันธ์', 3: 'มีนาคม', 4: 'เมษายน',
    5: 'พฤษภาคม', 6: 'มิถุนายน', 7: 'กรกฎาคม', 8: 'สิงหาคม',
    9: 'กันยายน', 10: 'ตุลาคม', 11: 'พฤศจิกายน', 12: 'ธันวาคม'
}


def to_thai_date_str(dt):
    if pd.isna(dt):
        return 'N/A'
    if hasattr(dt, 'strftime'):
        return f"{dt.day} {THAI_MONTHS.get(dt.month, '')} {dt.year + 543}"
    return str(dt)


def to_thai_month_str(year_month_str):
    try:
        parts = year_month_str.split('-')
        return f"{THAI_MONTHS.get(int(parts[1]), '')} {int(parts[0]) + 543}"
    except Exception:
        return year_month_str


def to_thai_year_str(year_str):
    try:
        return str(int(year_str) + 543)
    except Exception:
        return year_str


def fmt_num(x):
    """จัดรูปแบบตัวเลข (รองรับ numpy ทุกชนิด)"""
    if isinstance(x, (Number, np.number)) and not isinstance(x, bool):
        if pd.isna(x):
            return "N/A"
        return f"{x:,.0f}" if float(x).is_integer() else f"{x:,.2f}"
    return x


def is_num(x):
    return isinstance(x, (Number, np.number)) and not isinstance(x, bool)


def to_numeric_smart(series, min_ratio=0.5):
    """แปลงเป็นตัวเลขเฉพาะเมื่อข้อมูลส่วนใหญ่แปลงได้ ไม่งั้นคงเป็นข้อความเดิม
    (แก้ปัญหาการเดาจากชื่อคอลัมน์ เช่น running_time ที่เป็นตัวเลขแต่มีคำว่า time)"""
    converted = pd.to_numeric(
        series.astype(str).str.replace(',', '', regex=False).str.strip(),
        errors='coerce'
    )
    non_null = series.notna().sum()
    if non_null == 0:
        return converted
    if converted.notna().sum() / non_null >= min_ratio:
        return converted
    return series


# ==========================================
# 1. ตั้งค่าหน้าเว็บและสไตล์ (CSS)
# ==========================================
st.set_page_config(
    page_title="Turbine Monitoring System",
    page_icon="⚙️",
    layout="wide",
    initial_sidebar_state="expanded"
)

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

    html, body, .stMarkdown, p, label {
        font-family: 'Inter', 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif !important;
    }

    /* ให้ไอคอนของ Streamlit (ลูกศร sidebar ฯลฯ) ใช้ฟอนต์ไอคอนของตัวเอง ไม่ถูกทับด้วย Inter */
    [data-testid="stIconMaterial"],
    .material-icons,
    .material-symbols-rounded,
    .material-symbols-outlined {
        font-family: 'Material Symbols Rounded', 'Material Symbols Outlined', 'Material Icons' !important;
    }

    /* คงขนาดและระยะห่างแท็บเท่าเดิม แต่ให้ตัดขึ้นบรรทัดใหม่ได้หากจอแคบ */
    [data-baseweb="tab-list"] {
        flex-wrap: wrap;
        gap: 1rem;
    }

    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}

    h1, h2, h3 {
        color: #1E3A8A;
        font-family: 'Inter', 'Segoe UI', sans-serif !important;
        font-weight: 700;
    }

    .latest-time { color: #e11d48; font-weight: bold; font-size: 1.2rem; }
    .status-live { color: #10b981; font-weight: bold; }
</style>
""", unsafe_allow_html=True)

st.title("⚙️ ELECTRIC TURBINE")
st.markdown("ระบบมอนิเตอร์ สรุปผล และวางแผนซ่อมบำรุงกังหันไอน้ำ")
st.markdown("---")


# ==========================================
# 2. ตั้งค่าการเชื่อมต่อ Supabase (อ่านจาก secrets ไม่ฝังในโค้ด)
# ==========================================
def get_secret(name):
    try:
        return st.secrets[name]
    except Exception:
        return os.environ.get(name)


# ใช้ค่าจาก secrets/environment ก่อน ถ้าไม่มีให้ใช้ค่าเริ่มต้นด้านล่าง
SUPABASE_URL = get_secret("SUPABASE_URL") or "https://egjpkwgyrhsmajkumnyc.supabase.co"
SUPABASE_KEY = get_secret("SUPABASE_KEY") or "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImVnanBrd2d5cmhzbWFqa3VtbnljIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTI1MjkzOTYsImV4cCI6MjEwODEwNTM5Nn0.klAeK81K7_ZI_1Z5ow8CeIcJLZ26LxoReJzcf-ETPGo"

if not SUPABASE_URL or not SUPABASE_KEY:
    st.error(
        "ยังไม่ได้ตั้งค่า SUPABASE_URL / SUPABASE_KEY\n\n"
        "สร้างไฟล์ `.streamlit/secrets.toml` แล้วใส่:\n\n"
        "```toml\nSUPABASE_URL = \"[https://xxxx.supabase.co](https://xxxx.supabase.co)\"\nSUPABASE_KEY = \"your-anon-key\"\n```\n"
        "หากรันบน Streamlit Cloud ให้ใส่ในเมนู Settings → Secrets",
        icon="🚨"
    )
    st.stop()

MAX_ROWS = 20000    # จำนวนแถวสูงสุดที่ดึง (ใหม่สุดก่อน)
PAGE_SIZE = 1000    # Supabase จำกัดแถวต่อ request
CACHE_TTL_SEC = 45  # สั้นกว่ารอบ auto_refresh (60 วิ) เพื่อไม่ให้ดึงติดแคชเก่า


def fetch_table(table, max_rows=MAX_ROWS, since_iso=None, order_col="created_at"):
    """ดึงข้อมูลพร้อม pagination, gzip และรองรับดึงเฉพาะแถวใหม่"""
    rows, offset = [], 0
    params = ["select=*"]
    if order_col:
        params.append(f"order={urllib.parse.quote(order_col, safe='')}.desc")
    if since_iso and order_col:
        params.append(f"{urllib.parse.quote(order_col, safe='')}=gt.{urllib.parse.quote(str(since_iso), safe='')}")
    query_str = "&".join(params)

    while offset < max_rows:
        limit_left = min(PAGE_SIZE, max_rows - offset)
        url = f"{SUPABASE_URL}/rest/v1/{table}?{query_str}"
        req = urllib.request.Request(url, headers={
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "Accept-Encoding": "gzip",
            "Range-Unit": "items",
            "Range": f"{offset}-{offset + limit_left - 1}",
        })
        with urllib.request.urlopen(req, timeout=20) as response:
            raw = response.read()
            if response.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.decompress(raw)
            batch = json.loads(raw.decode("utf-8"))
        rows.extend(batch)
        if len(batch) < limit_left:
            break
        offset += limit_left
    return rows


def process_shinko_df(raw_rows):
    if not raw_rows:
        return pd.DataFrame()
    frame = pd.DataFrame(raw_rows)
    if 'created_at' in frame.columns:
        frame['created_at'] = pd.to_datetime(frame['created_at'], utc=True, errors='coerce').dt.tz_convert('Asia/Bangkok')
        frame['date_only'] = frame['created_at'].dt.date
        frame['year_month'] = frame['created_at'].dt.strftime('%Y-%m')
        frame['year_only'] = frame['created_at'].dt.strftime('%Y')

    skip_cols = ['id', 'created_at', 'date_only', 'year_month', 'year_only']
    for col in frame.columns:
        if col not in skip_cols:
            frame[col] = to_numeric_smart(frame[col])

    if 'created_at' in frame.columns:
        frame = frame.sort_values('created_at').reset_index(drop=True)
    return frame


def load_data(force_full=False):
    """ดึงข้อมูล shinko_data แบบประหยัด Egress: โหลดเต็มครั้งแรก แล้วดึงเพิ่มเฉพาะแถวใหม่"""
    now_ts = time.time()
    cached_df = st.session_state.get("shinko_df")
    last_check = st.session_state.get("shinko_last_check", 0)
    last_raw_ts = st.session_state.get("shinko_last_raw_ts")

    if (not force_full) and (cached_df is not None) and (not cached_df.empty) and (now_ts - last_check < CACHE_TTL_SEC):
        return cached_df, None

    try:
        if force_full or cached_df is None or cached_df.empty or not last_raw_ts:
            new_rows = fetch_table("shinko_data", max_rows=MAX_ROWS)
            merged = process_shinko_df(new_rows)
            if not new_rows:
                st.session_state["shinko_last_raw_ts"] = None
        else:
            new_rows = fetch_table("shinko_data", max_rows=PAGE_SIZE, since_iso=last_raw_ts)
            if new_rows:
                new_df = process_shinko_df(new_rows)
                merged = pd.concat([cached_df, new_df], ignore_index=True)
                if 'id' in merged.columns and merged['id'].notna().all():
                    merged = merged.drop_duplicates(subset=['id'], keep='last')
                elif 'created_at' in merged.columns:
                    merged = merged.drop_duplicates(subset=['created_at'], keep='last')
                skip_cols = ['id', 'created_at', 'date_only', 'year_month', 'year_only']
                for col in merged.columns:
                    if col not in skip_cols and not pd.api.types.is_numeric_dtype(merged[col]):
                        merged[col] = to_numeric_smart(merged[col])
                if 'created_at' in merged.columns:
                    merged = merged.sort_values('created_at').reset_index(drop=True)
                if len(merged) > MAX_ROWS:
                    merged = merged.iloc[-MAX_ROWS:].reset_index(drop=True)
            else:
                merged = cached_df

        if new_rows:
            valid_ts_pairs = []
            for r in new_rows:
                raw_t = r.get('created_at')
                if raw_t:
                    parsed_t = pd.to_datetime(raw_t, utc=True, errors='coerce')
                    if pd.notna(parsed_t):
                        valid_ts_pairs.append((parsed_t, raw_t))
            if valid_ts_pairs:
                st.session_state["shinko_last_raw_ts"] = max(valid_ts_pairs, key=lambda x: x[0])[1]

        st.session_state["shinko_df"] = merged
        st.session_state["shinko_last_check"] = now_ts
        return merged, None
    except Exception as e:
        st.session_state["shinko_last_check"] = now_ts - max(0, CACHE_TTL_SEC - 15)
        if cached_df is not None and not cached_df.empty:
            return cached_df, str(e)
        return pd.DataFrame(), str(e)


@st.cache_data(ttl=60)
def load_logs_data():
    """ดึง turbine_logs รองรับกรณีไม่มีคอลัมน์ created_at (fallback ดึงไม่เรียงลำดับ)"""
    try:
        try:
            rows = fetch_table("turbine_logs", max_rows=200, order_col="created_at")
        except urllib.error.HTTPError as he:
            if he.code == 400:
                rows = fetch_table("turbine_logs", max_rows=200, order_col=None)
            else:
                raise
        df_logs = pd.DataFrame(rows)
        if not df_logs.empty:
            ts_col = next(
                (c for c in ('created_at', 'event_time', 'timestamp', 'log_time', 'time', 'date') if c in df_logs.columns),
                None
            )
            if ts_col:
                parsed = pd.to_datetime(df_logs[ts_col], utc=True, errors='coerce')
                if parsed.notna().any():
                    df_logs[ts_col] = parsed.dt.tz_convert('Asia/Bangkok')
                    df_logs = df_logs.sort_values(ts_col, ascending=False, na_position='last')
        return df_logs, None
    except Exception as e:
        return pd.DataFrame(), str(e)


def pick_log_text(row, keys, default=""):
    """เลือกข้อความจากคอลัมน์แรกที่มีค่าจริง (ข้าม None/NaN/ช่องว่าง)"""
    for k in keys:
        if k in row.index:
            v = row[k]
            if v is not None and not (not isinstance(v, str) and pd.isna(v)):
                s = str(v).strip()
                if s and s.lower() not in ("none", "nan"):
                    return s
    return default


def detect_recent_events_from_shinko(frame, max_events=8):
    """ตรวจจับเหตุการณ์สำคัญจาก shinko_data อัตโนมัติ (ใช้เสริมเมื่อ turbine_logs ยังว่าง)"""
    events = []
    if frame.empty:
        return events

    work = frame.tail(min(len(frame), 2000)).copy()
    for c in work.select_dtypes(include=['number']).columns:
        if c != 'id':
            work[c] = work[c].replace(NO_SIGNAL_VALUE, np.nan)

    latest = work.iloc[-1]
    latest_ts = latest.get('created_at', None)
    latest_ts_str = latest_ts.strftime('%Y-%m-%d %H:%M:%S') if pd.notna(latest_ts) and hasattr(latest_ts, 'strftime') else 'N/A'

    # 1) ค่าเกินเกณฑ์ ALARM/TRIP ปัจจุบัน
    exclude = {'id', 'created_at', 'date_only', 'year_month', 'year_only'}
    for col in latest.index:
        if col in exclude:
            continue
        val = latest[col]
        if not is_num(val) or pd.isna(val):
            continue
        title = get_display_title(str(col).upper().replace('_', ' '))
        unit = get_unit(str(col))
        breach = get_breach(val, get_limits(title))
        if breach:
            status, limit, direction, b_unit = breach
            cond = "ต่ำกว่าเกณฑ์" if direction == "L" else "สูงกว่าเกณฑ์"
            th_t = thai_name(title)
            ev_msg = f"{status}: {title} ({th_t})" if th_t else f"{status}: {title}"
            events.append({
                "sort_ts": latest_ts if pd.notna(latest_ts) else pd.Timestamp.min.tz_localize('Asia/Bangkok'),
                "time": latest_ts_str,
                "level": status,
                "color": C_TRIP if status == "TRIP" else C_ALARM,
                "msg": ev_msg,
                "cause": f"ค่าปัจจุบัน {fmt_num(val)} {unit} ({cond} {limit:,} {b_unit})".strip(),
            })

    # 2) การเปลี่ยนแปลงของตัวนับ starts / trips / alarms และสถานะเดิน-หยุดเครื่อง
    col_starts = next((c for c in work.columns if "start" in c.lower() and "time" not in c.lower()), None)
    col_trips = find_col(work, "trip")
    col_alarms = find_col(work, "alarm")
    col_speed = find_col(work, "speed")

    if 'created_at' in work.columns and len(work) >= 2:
        for col, label, lvl, color in (
            (col_trips, "ตรวจพบจำนวนครั้งทริปเพิ่มขึ้น", "TRIP", C_TRIP),
            (col_alarms, "ตรวจพบจำนวนครั้งแจ้งเตือนเพิ่มขึ้น", "ALARM", C_ALARM),
            (col_starts, "ตรวจพบการสตาร์ทเครื่องเพิ่มขึ้น", "START", "#0284c7"),
        ):
            if col and pd.api.types.is_numeric_dtype(work[col]):
                s = work[col].dropna()
                d = s.diff()
                for idx in d[d > 0].tail(3).index:
                    ts = work.loc[idx, 'created_at']
                    ts_s = ts.strftime('%Y-%m-%d %H:%M:%S') if pd.notna(ts) and hasattr(ts, 'strftime') else 'N/A'
                    events.append({
                        "sort_ts": ts if pd.notna(ts) else pd.Timestamp.min.tz_localize('Asia/Bangkok'),
                        "time": ts_s,
                        "level": lvl,
                        "color": color,
                        "msg": label,
                        "cause": f"เพิ่มขึ้น +{int(d.loc[idx])} ครั้ง (สะสม {int(s.loc[idx])} ครั้ง)",
                    })

        if col_speed and pd.api.types.is_numeric_dtype(work[col_speed]):
            sp = work[col_speed].dropna()
            if len(sp) >= 2:
                prev_sp = sp.shift(1)
                trans_mask = prev_sp.notna() & ((sp >= STOPPED_SPEED_RPM) != (prev_sp >= STOPPED_SPEED_RPM))
                for idx in sp[trans_mask].tail(3).index:
                    ts = work.loc[idx, 'created_at']
                    ts_s = ts.strftime('%Y-%m-%d %H:%M:%S') if pd.notna(ts) and hasattr(ts, 'strftime') else 'N/A'
                    started = bool(sp.loc[idx] >= STOPPED_SPEED_RPM)
                    events.append({
                        "sort_ts": ts if pd.notna(ts) else pd.Timestamp.min.tz_localize('Asia/Bangkok'),
                        "time": ts_s,
                        "level": "RUN" if started else "STOP",
                        "color": "#10b981" if started else "#64748b",
                        "msg": "เครื่องเริ่มเดิน (Start Running)" if started else "เครื่องหยุดเดิน (Stopped)",
                        "cause": f"ความเร็วรอบ {fmt_num(sp.loc[idx])} RPM",
                    })

    # 3) เวลาสตาร์ทล่าสุดจากคอลัมน์ last_start_time
    col_last_start = next((c for c in work.columns if "start" in c.lower() and "time" in c.lower()), None)
    if col_last_start:
        ls_val = pick_log_text(latest, (col_last_start,), "")
        if ls_val and ls_val != str(NO_SIGNAL_VALUE):
            parsed_ls = pd.to_datetime(ls_val, errors='coerce')
            if pd.notna(parsed_ls):
                ls_sort = parsed_ls.tz_localize('Asia/Bangkok') if parsed_ls.tzinfo is None else parsed_ls.tz_convert('Asia/Bangkok')
            else:
                ls_sort = latest_ts if pd.notna(latest_ts) else pd.Timestamp.min.tz_localize('Asia/Bangkok')
            starts_val = safe_num_val(latest, col_starts, np.nan) if col_starts else np.nan
            ls_cause = f"จำนวนครั้งสตาร์ทสะสม {fmt_num(starts_val)} ครั้ง" if pd.notna(starts_val) else ""
            events.append({
                "sort_ts": ls_sort,
                "time": ls_val,
                "level": "START",
                "color": "#06b6d4",
                "msg": "วัน-เวลาที่สตาร์ทเครื่องล่าสุด (Last Start-Up)",
                "cause": ls_cause,
            })

    events.sort(key=lambda e: e["sort_ts"], reverse=True)
    return events[:max_events]


df, db_error = load_data()
df_logs, logs_error = load_logs_data()

# ==========================================
# แจ้งเตือนเมื่อข้อมูลไม่อัปเดต (ส่วนขยาย Chrome ส่งข้อมูลทุก 1 นาที)
# ==========================================
STALE_MINUTES = 5         # เตือนเมื่อแถวล่าสุดเก่ากว่ากี่นาที
NO_SIGNAL_VALUE = -10000  # ค่าที่ระบบ Shinko ส่งมาเมื่ออ่านเซนเซอร์ไม่ได้
STOPPED_SPEED_RPM = 100   # ต่ำกว่านี้ถือว่าเครื่องน่าจะหยุดอยู่


def fmt_age(minutes):
    minutes = int(minutes)
    if minutes < 60:
        return f"{minutes} นาที"
    if minutes < 1440:
        return f"{minutes // 60} ชั่วโมง {minutes % 60} นาที"
    return f"{minutes // 1440} วัน {(minutes % 1440) // 60} ชั่วโมง"


def find_col(frame, *keywords):
    """ค้นหาชื่อคอลัมน์ใน DataFrame จากคำสำคัญทั้งหมด (ไม่สนตัวพิมพ์เล็ก-ใหญ่)"""
    for col in frame.columns:
        low = str(col).lower()
        if all(k.lower() in low for k in keywords):
            return col
    return None


def safe_num_val(row, col, default=np.nan):
    if not col or col not in row.index:
        return default
    v = row[col]
    if not is_num(v) or pd.isna(v) or float(v) == NO_SIGNAL_VALUE:
        return default
    return float(v)


if not df.empty and 'created_at' in df.columns:
    _latest_ts = df['created_at'].max()
    if pd.notna(_latest_ts):
        _age_min = (pd.Timestamp.now(tz='Asia/Bangkok') - _latest_ts).total_seconds() / 60
        if _age_min > STALE_MINUTES:
            st.error(
                f"**ขณะนี้ข้อมูลไม่อัปเดต** บันทึกเมื่อวันที่ {to_thai_date_str(_latest_ts)} "
                f"เวลา {_latest_ts.strftime('%H:%M:%S')} น. (ผ่านมาแล้ว {fmt_age(_age_min)})",
                icon="⚠️"
            )

# เตรียมค่าเริ่มต้นอัตโนมัติสำหรับแถบตั้งค่าซ่อมบำรุง (อิงจากข้อมูลจริงในฐานข้อมูล)
_col_run = find_col(df, "running") if not df.empty else None
_col_oil_p = find_col(df, "lub", "press") if not df.empty else None
_col_flow = find_col(df, "inlet", "flow") if not df.empty else None
_col_gen = find_col(df, "generator", "output") if not df.empty else None
_col_spd = find_col(df, "speed") if not df.empty else None

_auto_run_min = safe_num_val(df.iloc[-1], _col_run, 0.0) if not df.empty else 0.0
_auto_oil_base = 1.50
_auto_ssc_base = 5.00

if not df.empty:
    if _col_oil_p:
        _oil_s = pd.to_numeric(df[_col_oil_p], errors='coerce').replace(NO_SIGNAL_VALUE, np.nan)
        if _col_spd:
            _spd_s = pd.to_numeric(df[_col_spd], errors='coerce').replace(NO_SIGNAL_VALUE, np.nan)
            _oil_run = _oil_s[_spd_s >= STOPPED_SPEED_RPM].dropna()
        else:
            _oil_run = _oil_s[_oil_s > 0.7].dropna()
        if not _oil_run.empty:
            _auto_oil_base = max(0.85, round(float(_oil_run.quantile(0.75)), 2))

    if _col_flow and _col_gen:
        _fl = pd.to_numeric(df[_col_flow], errors='coerce').replace(NO_SIGNAL_VALUE, np.nan)
        _gn = pd.to_numeric(df[_col_gen], errors='coerce').replace(NO_SIGNAL_VALUE, np.nan)
        _valid_mask = (_gn > 500) & (_fl > 0)
        if _valid_mask.any():
            _ssc_hist = (_fl[_valid_mask] / _gn[_valid_mask]).replace([np.inf, -np.inf], np.nan).dropna()
            if not _ssc_hist.empty:
                _auto_ssc_base = max(0.0001, round(float(_ssc_hist.quantile(0.25)), 4))

# ==========================================
# 3. ส่วน Sidebar
# ==========================================
with st.sidebar:
    st.header("⚡ ควบคุมระบบ")
    auto_refresh = st.toggle("เปิดโหมดดึงข้อมูลอัตโนมัติ (ทุกๆ 60 วินาที)", value=False)

    if auto_refresh:
        st.success("ระบบกำลังดึงข้อมูลอัตโนมัติ", icon="✅")
    else:
        st.info("ระบบหยุดดึงข้อมูลอัตโนมัติ", icon="ℹ️")

    if st.button("🔄 ดึงข้อมูลทันที (Manual)", use_container_width=True):
        st.cache_data.clear()
        for _k in ("shinko_df", "shinko_last_check", "shinko_last_raw_ts"):
            st.session_state.pop(_k, None)
        st.rerun()

    st.markdown("---")
    st.header("⚙️ ตั้งค่าระบบ")
    electric_rate = st.number_input("💵 อัตราค่าไฟ (บาท/หน่วย)", value=4.0, step=0.1)

    # หน่วยของคอลัมน์ watt_hour (ข้อมูลมาจากเว็บอื่น จึงให้เลือกเอง)
    WH_UNITS = {"Wh": 0.001, "kWh": 1.0, "MWh": 1000.0}  # ตัวคูณแปลงเป็น kWh
    wh_unit = st.selectbox(
        "🔌 หน่วยของ WATT HOUR",
        list(WH_UNITS.keys()),
        index=2,
        help="ถ้าไม่แน่ใจ ให้เทียบผลที่ได้กับกำลังผลิตจริง"
    )

    st.subheader("📊 เลือกการสรุปผล")
    summary_mode = st.radio("สรุปผล", ["Latest (24 ชม. ล่าสุด)", "Daily (รายวัน)", "Monthly (รายเดือน)", "Yearly (รายปี)"])

    selected_target = None
    has_df = not df.empty
    if summary_mode == "Daily (รายวัน)":
        days = sorted(df['date_only'].dropna().unique(), reverse=True) if has_df and 'date_only' in df.columns else []
        selected_target = st.selectbox("เลือกวันที่", days, format_func=to_thai_date_str) if days else None
    elif summary_mode == "Monthly (รายเดือน)":
        months = sorted(df['year_month'].dropna().unique(), reverse=True) if has_df and 'year_month' in df.columns else []
        selected_target = st.selectbox("เลือกเดือน", months, format_func=to_thai_month_str) if months else None
    elif summary_mode == "Yearly (รายปี)":
        years = sorted(df['year_only'].dropna().unique(), reverse=True) if has_df and 'year_only' in df.columns else []
        selected_target = st.selectbox("เลือกปี", years, format_func=to_thai_year_str) if years else None

    st.markdown("---")
    with st.expander("🛠️ ตั้งค่าซ่อมบำรุงและสเปกเครื่อง", expanded=False):
        rated_kw = st.number_input("กำลังผลิตสูงสุดของเครื่อง (kW)", min_value=100.0, value=18000.0, step=500.0)
        run_time_unit = st.selectbox("หน่วยของ RUNNING TIME", ["นาที (min)", "ชั่วโมง (hr)"], index=0)
        _curr_run_hr_est = (_auto_run_min / 60.0) if run_time_unit.startswith("นาที") else _auto_run_min

        st.markdown("**🛢️ ไส้กรองน้ำมันหล่อลื่น (Filter)**")
        filter_life_spec_hr = st.number_input("อายุไส้กรองตามคู่มือ (ชม.)", min_value=200.0, value=2000.0, step=200.0)
        default_last_filter_hr = max(0.0, round(_curr_run_hr_est - min(_curr_run_hr_est, filter_life_spec_hr * 0.6), 1))
        last_filter_change_hr = st.number_input(
            "เลขชั่วโมงตอนเปลี่ยนไส้กรองล่าสุด (ชม.)",
            min_value=0.0,
            value=float(default_last_filter_hr),
            step=100.0,
            help="กรอกตามประวัติเปลี่ยนจริง หรือลองลดเลขนี้เพื่อเทสต์การแจ้งเตือน"
        )
        baseline_oil_press = st.number_input(
            "แรงดันน้ำมันปกติหลังเปลี่ยนไส้กรอง (barG)",
            min_value=0.80,
            value=float(_auto_oil_base),
            step=0.05,
            format="%.2f",
            help="ดึงค่าปกติจากข้อมูลช่วงเครื่องเดินมาให้แล้ว (เตือนที่ 0.70 / ทริปที่ 0.50 barG)"
        )

        st.markdown("**🔧 ประสิทธิภาพและแบริ่ง**")
        baseline_ssc = st.number_input(
            "ค่าปกติอัตราใช้ไอน้ำ (Baseline SSC)",
            min_value=0.0001,
            value=float(_auto_ssc_base),
            step=0.05,
            format="%.4f",
            help="ดึงจากช่วงที่เครื่องเดินประหยัดไอน้ำสุดในฐานข้อมูล (Flow / kW)"
        )
        bearing_alarm_temp = st.number_input("เกณฑ์เตือนความร้อนแบริ่ง (°C)", min_value=50.0, value=75.0, step=1.0)

    if has_df:
        st.caption(f"โหลดข้อมูล {len(df):,} แถว (สูงสุด {MAX_ROWS:,} แถวล่าสุด)")
    st.caption("Developed for Senior Project")


# ==========================================
# เกณฑ์ค่า RATED / ALARM / TRIP
# ==========================================
def get_limits(title):
    """คืนค่า dict: rated, unit, alarm=(ค่า, 'H'/'L'), trip=(ค่า, 'H'/'L')"""
    t = title.upper()
    if "GENERATOR" in t and "OUTPUT" in t:
        return {"rated": (18000, "kW")}
    if "SPEED" in t:
        return {"rated": (1500, "RPM"), "trip": (1635, "H", "RPM")}
    if "INLET" in t and "PRESS" in t:
        return {"rated": (40, "barG"), "alarm": (34, "L", "barG"), "trip": (30, "L", "barG")}
    if "EXH" in t and "PRESS" in t:
        return {"rated": (1.5, "barG"), "alarm": (2.5, "H", "barG"), "trip": (3, "H", "barG")}
    if "LUB" in t and "PRESS" in t:
        return {"alarm": (0.7, "L", "barG"), "trip": (0.5, "L", "barG")}
    if "CONT" in t and "PRESS" in t:
        return {"alarm": (7, "L", "barG")}
    if "INLET" in t and "TEMP" in t:
        return {"rated": (440, "°C")}
    if "LUB" in t and "OUTLET" in t and "TEMP" in t:
        return {"alarm": (50, "H", "°C")}
    if "BEARING" in t and "TEMP" in t:
        return {"alarm": (75, "H", "°C")}
    return {}


C_ALARM, C_TRIP = "#f59e0b", "#ef4444"


def get_threshold_tags(limits):
    def tag_l(label, val):
        return (f'<div style="display:flex;align-items:center;gap:8px;margin-bottom:4px;">'
                f'<span style="background-color:#38bdf8;color:white;padding:4px 8px;border-radius:4px;font-size:0.8rem;font-weight:600;">{label}</span>'
                f'<span style="color:#334155;font-size:0.95rem;font-weight:600;">{val}</span></div>')

    def tag_r(label, val, bg):
        return (f'<div style="display:flex;align-items:center;justify-content:flex-end;gap:6px;margin-bottom:4px;">'
                f'<span style="background-color:{bg};color:white;padding:2px 6px;border-radius:4px;font-size:0.75rem;font-weight:600;">{label}</span>'
                f'<span style="color:#334155;font-size:0.85rem;font-weight:600;">{val}</span></div>')

    left, right = "", ""
    if "rated" in limits:
        v, u = limits["rated"]
        left = tag_l("RATED", f"{v:,} {u}")
    items = []
    if "trip" in limits and limits["trip"][1] == "H":
        items.append(("TRIP(H)", limits["trip"], C_TRIP))
    if "alarm" in limits and limits["alarm"][1] == "H":
        items.append(("ALARM(H)", limits["alarm"], C_ALARM))
    if "alarm" in limits and limits["alarm"][1] == "L":
        items.append(("ALARM(L)", limits["alarm"], C_ALARM))
    if "trip" in limits and limits["trip"][1] == "L":
        items.append(("TRIP(L)", limits["trip"], C_TRIP))
    for label, (v, _d, u), color in items:
        right += tag_r(label, f"{v:,} {u}", color)
    return left, right


def get_alarm_status(val, limits):
    """คืน 'TRIP' / 'ALARM' / None ตามค่าที่วัดได้"""
    if not is_num(val) or pd.isna(val):
        return None
    for key, name in (("trip", "TRIP"), ("alarm", "ALARM")):
        if key in limits:
            limit, direction = limits[key][0], limits[key][1]
            if (direction == "H" and val >= limit) or (direction == "L" and val <= limit):
                return name
    return None


def get_unit(col_name):
    name = col_name.lower()
    if 'watt_hour' in name or 'watthour' in name:
        return wh_unit
    if 'running' in name:
        return "hr" if run_time_unit.startswith("ชั่วโมง") else "min"
    if 'time' in name or 'date' in name or 'stamp' in name:
        return ""
    if 'temp' in name:
        return "°C"
    if 'press' in name:
        return "barG"
    if 'speed' in name or 'rpm' in name:
        return "RPM"
    if 'watt' in name or 'power' in name or 'generator' in name:
        return "kW"
    if 'rate' in name:
        return "%"
    if 'flow' in name:
        return "m³/h"
    return ""


# คำแปลภาษาไทย (ศัพท์วิศวกรรม) ของชื่อพารามิเตอร์
THAI_PARAM_NAMES = {
    "GENERATOR OUTPUT": "กำลังไฟฟ้าของเครื่องกำเนิดไฟฟ้า",
    "OPERATING RATE": "อัตราการเดินเครื่อง",
    "WATT HOUR": "พลังงานไฟฟ้าสะสม",
    "STARTS": "จำนวนครั้งการสตาร์ท",
    "TRIPS": "จำนวนครั้งที่ทริป (หยุดเครื่องฉุกเฉิน)",
    "ALARMS": "จำนวนครั้งที่แจ้งเตือน (อะลาร์ม)",
    "RUNNING TIME": "เวลาเดินเครื่องสะสม",
    "TURBINE SPEED": "ความเร็วรอบกังหัน",
    "INLET STEAM FLOW": "อัตราการไหลของไอน้ำขาเข้า",
    "ACTUATOR DEMAND": "สัญญาณสั่งงานแอกชูเอเตอร์",
    "INLET STEAM PRESS": "ความดันไอน้ำขาเข้า",
    "AVG 1ST STAGE STEAM PRESS": "ความดันไอน้ำเฉลี่ยที่สเตจแรก",
    "EXH STEAM PRESS": "ความดันไอน้ำขาออก",
    "LUB OIL PRESS": "ความดันน้ำมันหล่อลื่น",
    "CONT OIL PRESS": "ความดันน้ำมันควบคุม",
    "INLET STEAM TEMP": "อุณหภูมิไอน้ำขาเข้า",
    "EXH STEAM TEMP": "อุณหภูมิไอน้ำขาออก",
    "LUB OIL OUTLET TEMP": "อุณหภูมิน้ำมันหล่อลื่นขาออก",
    "TURBINE THRUST BEARING TEMP": "อุณหภูมิแบริ่งรับแรงตามแนวแกนของกังหัน",
    "TURBINE BEARING GOV TEMP": "อุณหภูมิแบริ่งกังหันด้านโกเวอร์เนอร์",
    "TURBINE BEARING CP TEMP": "อุณหภูมิแบริ่งกังหันด้านคัปปลิง",
    "PINION BEARING TBN TEMP": "อุณหภูมิแบริ่งพิเนียนด้านกังหัน",
    "WHEEL BEARING TBN TEMP": "อุณหภูมิแบริ่งวีลเกียร์ด้านกังหัน",
    # ชื่อหัวการ์ดในหน้า Live Status
    "THE LAST START UP DATE TIME": "วัน-เวลาที่สตาร์ทเครื่องล่าสุด",
    "THE NUMBER OF STARTS": "จำนวนครั้งการสตาร์ท",
    "THE NUMBER OF TRIPS": "จำนวนครั้งที่ทริป (หยุดเครื่องฉุกเฉิน)",
    "THE NUMBER OF ALARMS": "จำนวนครั้งที่แจ้งเตือน (อะลาร์ม)",
    "TURBINE RUNNING TIME": "เวลาเดินเครื่องสะสมของกังหัน",
}


def thai_name(name):
    """คืนคำแปลไทยของชื่อพารามิเตอร์ (ไม่มีในรายการจะคืน None)"""
    return THAI_PARAM_NAMES.get(str(name).upper().replace('_', ' ').strip())


def thai_title_html(name):
    """บรรทัดคำแปลไทยใต้ชื่อบนหัวการ์ด"""
    th = thai_name(name)
    if not th:
        return ''
    return f'<div style="font-weight:400;font-size:0.8rem;letter-spacing:0;">({html.escape(th)})</div>'


def get_display_title(raw_name):
    """แปลงชื่อคอลัมน์ (ตัวพิมพ์ใหญ่ เว้นวรรค) เป็นชื่อหัวการ์ดที่ใช้แสดง"""
    if "START" in raw_name and "TIME" in raw_name:
        return "THE LAST START UP DATE TIME"
    if "START" in raw_name:
        return "THE NUMBER OF STARTS"
    if "TRIP" in raw_name:
        return "THE NUMBER OF TRIPS"
    if "ALARM" in raw_name:
        return "THE NUMBER OF ALARMS"
    if "RUNNING" in raw_name or "RUN" in raw_name:
        return "TURBINE RUNNING TIME"
    return raw_name


def get_breach(val, limits):
    """ถ้าค่าเกินเกณฑ์ คืน (สถานะ, ค่าเกณฑ์, ทิศทาง H/L, หน่วย) ไม่เกินคืน None"""
    if not is_num(val) or pd.isna(val):
        return None
    for key, name in (("trip", "TRIP"), ("alarm", "ALARM")):
        if key in limits:
            limit, direction, unit = limits[key]
            if (direction == "H" and val >= limit) or (direction == "L" and val <= limit):
                return name, limit, direction, unit
    return None


def build_alert_panel(row, pdm_items=None):
    """สร้างกล่องแจ้งเตือนลอยมุมขวาล่าง รวมทั้งเซนเซอร์ (ALARM/TRIP) และแจ้งเตือนซ่อมบำรุง"""
    exclude = {'id', 'created_at', 'date_only', 'year_month', 'year_only'}
    trips, alarms, nosig = [], [], []
    speed_val = None
    has_low = False
    pdm_items = pdm_items or []

    for col in row.index:
        if col in exclude:
            continue
        val = row[col]
        col_s = str(col)
        if 'speed' in col_s.lower() and is_num(val):
            speed_val = val
        title = get_display_title(col_s.upper().replace('_', ' '))
        unit = get_unit(col_s)

        if is_num(val) and not pd.isna(val) and val == NO_SIGNAL_VALUE:
            nosig.append((title, unit))
            continue

        breach = get_breach(val, get_limits(title))
        if breach:
            status, limit, direction, b_unit = breach
            has_low = has_low or direction == "L"
            item = (title, val, unit, limit, direction, b_unit)
            (trips if status == "TRIP" else alarms).append(item)

    pdm_crit = [item for item in pdm_items if item.get("severity") == "critical"]
    pdm_warn = [item for item in pdm_items if item.get("severity") != "critical"]
    n_pdm = len(pdm_crit) + len(pdm_warn)

    # ----- สีและหัวข้อของกล่อง -----
    n_alert = len(trips) + len(alarms) + n_pdm
    if trips or pdm_crit:
        color, head = C_TRIP, f"🔔 แจ้งเตือน ({n_alert})"
    elif alarms or pdm_warn:
        color, head = C_ALARM, f"🔔 แจ้งเตือน ({n_alert})"
    elif nosig:
        color, head = "#64748b", f"🔔 สัญญาณขาด ({len(nosig)})"
    else:
        color, head = "#10b981", "🔔 ปกติ ✓"

    chips = []
    if trips:
        chips.append(f"TRIP {len(trips)}")
    if alarms:
        chips.append(f"ALARM {len(alarms)}")
    if n_pdm:
        chips.append(f"ซ่อมบำรุง {n_pdm}")
    if nosig:
        chips.append(f"ไม่มีสัญญาณ {len(nosig)}")
    summary = " | ".join(chips) if chips else "ทุกค่าปกติ"

    def row_html(tag, tag_color, title, line2, line3=""):
        th = thai_name(title)
        th_html = f'<div style="font-size:11px;color:#64748b;">({html.escape(th)})</div>' if th else ''
        l3 = f'<div style="font-size:11px;color:#64748b;">{line3}</div>' if line3 else ''
        return (
            '<div style="display:flex;gap:8px;padding:7px 0;border-top:1px solid #e2e8f0;">'
            f'<span style="background:{tag_color};color:#fff;padding:1px 6px;border-radius:4px;'
            f'font-size:11px;font-weight:700;height:fit-content;white-space:nowrap;">{html.escape(tag)}</span>'
            '<div style="flex:1;min-width:0;">'
            f'<div style="font-weight:600;font-size:12px;color:#0f172a;">{html.escape(title)}</div>'
            f'{th_html}'
            f'<div style="font-size:12px;font-weight:600;color:{tag_color};">{line2}</div>{l3}'
            '</div></div>'
        )

    body = ""
    for tag, tag_color, items in (("TRIP", C_TRIP, trips), ("ALARM", C_ALARM, alarms)):
        for title, val, unit, limit, direction, b_unit in items:
            cond = "ต่ำกว่าเกณฑ์" if direction == "L" else "สูงกว่าเกณฑ์"
            body += row_html(
                tag, tag_color, title,
                html.escape(f"{fmt_num(val)} {unit}".strip()),
                html.escape(f"{cond} {limit:,} {b_unit}"),
            )

    if pdm_crit or pdm_warn:
        body += (
            '<div style="margin-top:6px;padding:4px 0 2px 0;font-size:11px;font-weight:700;'
            'color:#1e3a8a;border-top:1px dashed #cbd5e1;">🔧 แจ้งเตือนซ่อมบำรุง</div>'
        )
        for item in pdm_crit + pdm_warn:
            t_color = C_TRIP if item.get("severity") == "critical" else C_ALARM
            body += row_html(
                item.get("tag", "ซ่อมบำรุง"),
                t_color,
                item.get("title", ""),
                html.escape(item.get("line2", "")),
                html.escape(item.get("line3", "")),
            )

    for title, unit in nosig:
        body += row_html("NO SIGNAL", "#64748b", title, html.escape(f"อ่านค่าไม่ได้ ({NO_SIGNAL_VALUE:,})"))

    if not body:
        body = '<div style="padding:8px 0;font-size:12px;color:#475569;">ไม่พบค่าผิดปกติหรือรายการต้องซ่อมบำรุง</div>'

    note = ""
    if has_low and speed_val is not None and speed_val < STOPPED_SPEED_RPM:
        note = (
            '<div style="margin-top:6px;padding:6px 8px;background:#f1f5f9;border-radius:6px;font-size:11px;color:#475569;">'
            f'ℹ️ ความเร็วรอบกังหัน {html.escape(str(fmt_num(speed_val)))} RPM เครื่องอาจหยุดอยู่ '
            'ค่าที่ต่ำกว่าเกณฑ์ (เช่น ความดัน) จึงเป็นเรื่องปกติของช่วงที่เครื่องหยุด</div>'
        )

    ts = row.get('created_at', None)
    foot = ""
    if ts is not None and pd.notna(ts) and hasattr(ts, 'strftime'):
        age = (pd.Timestamp.now(tz='Asia/Bangkok') - ts).total_seconds() / 60
        stale = f' <span style="color:#dc2626;font-weight:600;">⚠ ข้อมูลเก่า {fmt_age(age)}</span>' if age > STALE_MINUTES else ''
        foot = (f'<div style="margin-top:6px;font-size:11px;color:#64748b;">ข้อมูล ณ {to_thai_date_str(ts)} '
                f'{ts.strftime("%H:%M:%S")} น.{stale}</div>')

    css = (
        '<style>'
        '#alert-fab{position:fixed;right:20px;bottom:90px;z-index:999;font-family:Inter,Tahoma,sans-serif;}'
        f'#alert-fab details{{background:#fff;border:2px solid {color};border-radius:999px;'
        'box-shadow:0 6px 18px rgba(0,0,0,0.22);overflow:hidden;}'
        '#alert-fab details[open]{border-radius:12px;width:min(360px,90vw);}'
        f'#alert-fab summary{{cursor:pointer;list-style:none;padding:7px 14px;background:{color};'
        'color:#fff;font-weight:700;font-size:13px;white-space:nowrap;user-select:none;}'
        '#alert-fab summary::-webkit-details-marker{display:none;}'
        '#alert-fab details.trip:not([open]){animation:alertpulse 1.6s infinite;}'
        '@keyframes alertpulse{0%{box-shadow:0 0 0 0 rgba(239,68,68,.6);}'
        '70%{box-shadow:0 0 0 14px rgba(239,68,68,0);}100%{box-shadow:0 0 0 0 rgba(239,68,68,0);}}'
        '</style>'
    )
    trip_cls = ' class="trip"' if (trips or pdm_crit) else ''
    return (
        css +
        '<div id="alert-fab">'
        f'<details{trip_cls}>'
        f'<summary>{head}</summary>'
        '<div style="padding:8px 14px 10px 14px;max-height:55vh;overflow-y:auto;">'
        f'<div style="font-size:12px;font-weight:700;color:{color};padding-bottom:2px;">{html.escape(summary)}</div>'
        f'{body}{note}{foot}</div></details></div>'
    )


def render_area_chart(series, color="#3b82f6", max_points=400, y_fmt=",.0f"):
    """วาดกราฟพื้นที่ด้วย SVG เอง ไม่พึ่ง altair ใช้เมื่อ st.area_chart ใช้ไม่ได้"""
    s = series.dropna()
    if s.empty:
        st.info("ไม่มีข้อมูลสำหรับสร้างกราฟ")
        return
    if len(s) > max_points:
        s = s.iloc[::int(np.ceil(len(s) / max_points))]

    W, H, L, R, T, B = 1000, 280, 75, 15, 15, 35
    t0 = s.index[0]
    xs = np.array([(t - t0).total_seconds() for t in s.index], dtype=float)
    ys = s.to_numpy(dtype=float)
    x_span = xs[-1] if xs[-1] > 0 else 1.0
    y_lo, y_hi = min(0.0, float(ys.min())), float(ys.max())
    if y_hi <= y_lo:
        y_hi = y_lo + 1.0

    def px(x):
        return L + (x / x_span) * (W - L - R)

    def py(y):
        return T + (1 - (y - y_lo) / (y_hi - y_lo)) * (H - T - B)

    pts = [(px(x), py(y)) for x, y in zip(xs, ys)]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    base_y = py(max(y_lo, 0.0))
    area = f"{pts[0][0]:.1f},{base_y:.1f} {line} {pts[-1][0]:.1f},{base_y:.1f}"

    grid = ""
    for k in range(5):
        v = y_lo + (y_hi - y_lo) * k / 4
        gy = py(v)
        grid += (f'<line x1="{L}" y1="{gy:.1f}" x2="{W - R}" y2="{gy:.1f}" stroke="#e2e8f0" stroke-width="1"/>'
                 f'<text x="{L - 8}" y="{gy + 4:.1f}" text-anchor="end" font-size="12" fill="#64748b">{format(v, y_fmt)}</text>')

    t_first, t_last = s.index[0], s.index[-1]
    labels = (f'<text x="{L}" y="{H - 10}" text-anchor="start" font-size="12" fill="#64748b">{t_first.strftime("%d/%m %H:%M")}</text>'
              f'<text x="{W - R}" y="{H - 10}" text-anchor="end" font-size="12" fill="#64748b">{t_last.strftime("%d/%m %H:%M")}</text>')

    svg = (f'<svg viewBox="0 0 {W} {H}" style="width:100%;height:auto;max-height:340px;" xmlns="http://www.w3.org/2000/svg">'
           f'{grid}<polygon points="{area}" fill="{color}" fill-opacity="0.35"/>'
           f'<polyline points="{line}" fill="none" stroke="{color}" stroke-width="2"/>{labels}</svg>')
    st.markdown(svg, unsafe_allow_html=True)


def safe_line_or_area_chart(series, color="#3b82f6", kind="line", y_fmt=",.2f"):
    s = series.dropna()
    if s.empty:
        st.info("ไม่มีข้อมูลในช่วงเวลานี้สำหรับสร้างกราฟ")
        return
    try:
        if kind == "area":
            st.area_chart(s, color=color)
        else:
            st.line_chart(s, color=color)
    except Exception:
        render_area_chart(s, color=color, y_fmt=y_fmt)


def get_filtered_period(frame):
    """คืน (filtered_df, mode_label) ตามตัวเลือกใน Sidebar"""
    if frame.empty or 'created_at' not in frame.columns:
        return frame.copy(), "ภาพรวมทั้งหมด"
    if summary_mode.startswith("Latest"):
        end_t = frame['created_at'].max()
        if pd.isna(end_t):
            return frame.copy(), "24 ชั่วโมงล่าสุด"
        return frame[frame['created_at'] >= end_t - pd.Timedelta(hours=24)], "24 ชั่วโมงล่าสุด"
    if summary_mode == "Daily (รายวัน)" and selected_target:
        return frame[frame['date_only'] == selected_target], f"ประจำวันที่ {to_thai_date_str(selected_target)}"
    if summary_mode == "Monthly (รายเดือน)" and selected_target:
        return frame[frame['year_month'] == selected_target], f"ประจำเดือน {to_thai_month_str(selected_target)}"
    if summary_mode == "Yearly (รายปี)" and selected_target:
        return frame[frame['year_only'] == selected_target], f"ประจำปี {to_thai_year_str(selected_target)}"
    return frame.copy(), "ภาพรวมทั้งหมด"


HEADER_COLORS = ["#f87171", "#a855f7", "#38bdf8", "#ec4899", "#3b82f6", "#10b981"]
pdm_fab_items = []  # รายการแจ้งเตือนจากแท็บที่ 2 สำหรับแสดงในปุ่มลอยมุมขวาล่างทุกแท็บ

# ==========================================
# 4. สร้าง 4 แท็บหลัก (เปลี่ยนเฉพาะชื่อแถบ 2)
# ==========================================
tab1, tab2, tab3, tab4 = st.tabs([
    "🔴 สถานะเครื่องจักรขณะนี้ (Live Status)",
    "🔧 ติดตามสมรรถนะและสภาพเครื่อง (Performance)",
    "📊 สรุปผลภาพรวม (Summary)",
    "📂 อัปโหลดไฟล์ Excel (Custom Upload)"
])

# ---------------- แท็บที่ 1: สถานะเครื่องจักรขณะนี้ ----------------
with tab1:
    if db_error:
        st.error(f"เกิดข้อผิดพลาดในการเชื่อมต่อฐานข้อมูล Supabase: {db_error}", icon="🚨")
    if df.empty:
        if not db_error:
            st.warning("ยังไม่มีข้อมูลในระบบ หรือตารางว่างเปล่า...", icon="⏳")
    else:
        latest_data = df.iloc[-1]
        latest_ts_val = latest_data.get('created_at', None)
        if 'created_at' in df.columns and pd.notna(latest_ts_val):
            latest_time = latest_ts_val.strftime('%H:%M:%S')
            latest_date_thai = to_thai_date_str(latest_ts_val)
        else:
            latest_time = 'N/A'
            latest_date_thai = 'N/A'

        st.subheader(f"🔴 มอนิเตอร์ขณะนี้ (ประจำวันที่ {latest_date_thai})")
        if auto_refresh:
            st.markdown(f"สถานะ: <span class='status-live'>ออนไลน์ ●</span> | อัปเดตข้อมูลล่าสุดเมื่อเวลา: <span class='latest-time'>{latest_time}</span>", unsafe_allow_html=True)
        else:
            st.markdown(f"สถานะ: ออฟไลน์ ○ | อัปเดตข้อมูลล่าสุดเมื่อเวลา: <span class='latest-time'>{latest_time}</span>", unsafe_allow_html=True)
        st.markdown("<br>", unsafe_allow_html=True)

        with st.expander("📖 คำอธิบายสัญลักษณ์"):
            st.markdown(
                "- **RATED** = ค่าพิกัดออกแบบของเครื่อง\n"
                "- **ALARM(H) / ALARM(L)** = แจ้งเตือนเมื่อค่าสูงเกิน (H) หรือต่ำกว่า (L) ค่าที่กำหนด\n"
                "- **TRIP(H) / TRIP(L)** = ทริป คือระบบสั่งหยุดเครื่องอัตโนมัติเมื่อค่าสูงเกิน (H) หรือต่ำกว่า (L) ค่าที่กำหนด\n"
                "- **barG** = ความดันเกจ (บาร์เกจ), **kW** = กิโลวัตต์, **RPM** = รอบต่อนาที, "
                "**°C** = องศาเซลเซียส, **m³/h** = ลูกบาศก์เมตรต่อชั่วโมง, **min** = นาที, **hr** = ชั่วโมง"
            )

        exclude_cols = ['id', 'created_at', 'date_only', 'year_month', 'year_only']
        all_sensor_cols = [col for col in latest_data.index if col not in exclude_cols]

        num_columns = 2
        for i in range(0, len(all_sensor_cols), num_columns):
            cols = st.columns(num_columns)
            for j in range(num_columns):
                if i + j >= len(all_sensor_cols):
                    continue
                col_name = all_sensor_cols[i + j]
                val = latest_data[col_name]

                raw_name = str(col_name).upper().replace('_', ' ')
                display_title = get_display_title(raw_name)

                unit = get_unit(col_name)
                if val is None or (not isinstance(val, str) and pd.isna(val)):
                    display_val = "N/A"
                elif is_num(val):
                    display_val = f"{fmt_num(val)} {unit}".strip()
                else:
                    display_val = f"{val} {unit}".strip()

                bg_color = HEADER_COLORS[(i + j) % len(HEADER_COLORS)]
                limits = get_limits(display_title)
                left_tags, right_tags = get_threshold_tags(limits)

                status = get_alarm_status(val, limits)
                border = "1px solid #e2e8f0"
                badge = ""
                value_color = "#0f172a"
                if status == "TRIP":
                    border, value_color = f"2px solid {C_TRIP}", C_TRIP
                    badge = f'<span style="background:{C_TRIP};color:white;padding:2px 8px;border-radius:4px;font-size:0.75rem;margin-left:8px;">TRIP (ทริป)</span>'
                elif status == "ALARM":
                    border, value_color = f"2px solid {C_ALARM}", C_ALARM
                    badge = f'<span style="background:{C_ALARM};color:white;padding:2px 8px;border-radius:4px;font-size:0.75rem;margin-left:8px;">ALARM (แจ้งเตือน)</span>'

                card_html = (
                    f'<div style="background-color:#ffffff;border:{border};border-radius:12px;box-shadow:0 4px 6px rgba(0,0,0,0.03);overflow:hidden;margin-bottom:20px;">'
                    f'<div style="background-color:{bg_color};color:white;padding:10px 15px;font-weight:600;font-size:0.95rem;text-align:center;letter-spacing:0.5px;">{html.escape(display_title)}{badge}{thai_title_html(display_title)}</div>'
                    f'<div style="padding:18px 20px;display:flex;align-items:center;justify-content:space-between;min-height:80px;">'
                    f'<div style="flex:1;">{left_tags}</div>'
                    f'<div style="flex:1.5;text-align:center;color:{value_color};font-size:1.8rem;font-weight:700;">{html.escape(display_val)}</div>'
                    f'<div style="flex:1;">{right_tags}</div></div></div>'
                )
                cols[j].markdown(card_html, unsafe_allow_html=True)

        st.markdown("<br><hr>", unsafe_allow_html=True)
        st.subheader("📋 บันทึกเหตุการณ์สำคัญ (Event Summary)")
        if logs_error:
            st.warning(f"ดึงบันทึกเหตุการณ์จากตาราง turbine_logs ไม่สำเร็จ: {logs_error}", icon="⚠️")

        if not df_logs.empty:
            latest_log = df_logs.iloc[0]
            ts_col = next(
                (c for c in ('created_at', 'event_time', 'timestamp', 'log_time', 'time', 'date') if c in latest_log.index),
                None
            )
            log_time = latest_log.get(ts_col, 'N/A') if ts_col else 'N/A'
            if pd.notna(log_time) and hasattr(log_time, 'strftime'):
                log_time_str = log_time.strftime('%Y-%m-%d %H:%M:%S')
            else:
                log_time_str = str(log_time) if log_time not in (None, '') else 'N/A'

            log_msg = html.escape(pick_log_text(latest_log, ('message', 'event', 'title', 'event_name', 'detail'), 'Turbine event occurred.'))
            log_cause = html.escape(pick_log_text(latest_log, ('cause', 'description', 'reason', 'note'), ''))
            cause_html = f'<div style="font-size:1.05rem;color:#e11d48;font-weight:700;">{log_cause}</div>' if log_cause else ''

            event_card_html = (
                '<div style="background-color:#ffffff;border:1px solid #e2e8f0;border-radius:12px;'
                'box-shadow:0 4px 6px rgba(0,0,0,0.03);overflow:hidden;margin-top:15px;">'
                '<div style="background-color:#06b6d4;color:white;padding:12px 20px;font-weight:600;font-size:1.1rem;text-align:center;">'
                '⚠ Event Summary (สรุปเหตุการณ์)</div>'
                '<div style="padding:25px;text-align:center;color:#1e293b;">'
                f'<div style="font-size:1.15rem;font-weight:600;margin-bottom:10px;color:#334155;">{html.escape(log_time_str)}</div>'
                f'<div style="font-size:1.05rem;margin-bottom:8px;font-weight:500;">{log_msg}</div>'
                f'{cause_html}'
                '</div></div>'
            )
            st.markdown(event_card_html, unsafe_allow_html=True)

            if len(df_logs) > 1:
                with st.expander(f"ดูบันทึกเหตุการณ์ย้อนหลัง ({min(len(df_logs), 10)} รายการล่าสุด)"):
                    st.dataframe(df_logs.head(10), use_container_width=True, hide_index=True)
        else:
            auto_events = detect_recent_events_from_shinko(df)
            if auto_events:
                rows_html = ""
                for ev in auto_events:
                    cause_line = f'<div style="font-size:0.9rem;color:#475569;">{html.escape(ev["cause"])}</div>' if ev["cause"] else ''
                    rows_html += (
                        '<div style="display:flex;align-items:flex-start;gap:10px;padding:10px 0;border-top:1px solid #e2e8f0;">'
                        f'<span style="background:{ev["color"]};color:#fff;padding:2px 8px;border-radius:4px;font-size:0.75rem;font-weight:700;white-space:nowrap;">{html.escape(ev["level"])}</span>'
                        '<div style="flex:1;min-width:0;">'
                        f'<div style="font-size:0.95rem;font-weight:600;color:#0f172a;">{html.escape(ev["msg"])}</div>'
                        f'{cause_line}'
                        '</div>'
                        f'<div style="font-size:0.85rem;color:#64748b;white-space:nowrap;">{html.escape(ev["time"])}</div>'
                        '</div>'
                    )
                fallback_card_html = (
                    '<div style="background-color:#ffffff;border:1px solid #e2e8f0;border-radius:12px;'
                    'box-shadow:0 4px 6px rgba(0,0,0,0.03);overflow:hidden;margin-top:10px;">'
                    '<div style="background-color:#06b6d4;color:white;padding:12px 20px;font-weight:600;font-size:1.05rem;text-align:center;">'
                    '⚠ Event Summary (ตรวจจับอัตโนมัติจากข้อมูลเครื่อง)</div>'
                    f'<div style="padding:6px 20px 14px 20px;">{rows_html}</div></div>'
                )
                st.markdown(fallback_card_html, unsafe_allow_html=True)
                st.caption("ℹ️ ตาราง turbine_logs ยังว่างอยู่ (หรือยังไม่ได้เปิดสิทธิ์ SELECT ใน RLS) ระบบจึงดึงเหตุการณ์จากข้อมูล shinko_data มาแสดงแทนชั่วคราว")
            else:
                st.info("ไม่มีบันทึกเหตุการณ์ (Log) ในตาราง turbine_logs — หากมีข้อมูลอยู่แล้ว ให้ตรวจสิทธิ์ RLS (SELECT สำหรับ anon) ใน Supabase", icon="ℹ️")

# ---------------- แท็บที่ 2: ติดตามสมรรถนะและสภาพเครื่อง ----------------
with tab2:
    if df.empty:
        st.warning("ยังไม่มีข้อมูลในระบบ", icon="⏳")
    else:
        # กรองค่าสัญญาณขาด (-10000) ออกก่อนคำนวณทุกตัวแปร
        eng_all = df.copy()
        for c in eng_all.select_dtypes(include=['number']).columns:
            if c != 'id':
                eng_all[c] = eng_all[c].replace(NO_SIGNAL_VALUE, np.nan)

        eng_period, eng_mode_label = get_filtered_period(eng_all)
        if eng_period.empty:
            eng_period = eng_all.copy()

        latest_eng = eng_all.iloc[-1]

        # ค้นหาชื่อคอลัมน์สำคัญในตาราง shinko_data
        col_gen = find_col(eng_all, "generator", "output")
        col_speed = find_col(eng_all, "speed")
        col_flow = find_col(eng_all, "inlet", "flow")
        col_in_p = find_col(eng_all, "inlet", "press")
        col_exh_p = find_col(eng_all, "exh", "press")
        col_act = find_col(eng_all, "actuator")
        col_oil_p = find_col(eng_all, "lub", "press")
        col_oil_t = find_col(eng_all, "lub", "outlet", "temp") or find_col(eng_all, "lub", "temp")
        col_run = find_col(eng_all, "running")
        col_wh = find_col(eng_all, "watt", "hour") or find_col(eng_all, "watthour")
        col_starts = find_col(eng_all, "start") if find_col(eng_all, "starts") is None else find_col(eng_all, "starts")
        if col_starts and "time" in col_starts.lower():
            col_starts = next((c for c in eng_all.columns if "start" in c.lower() and "time" not in c.lower()), None)
        col_trips = find_col(eng_all, "trip")
        col_alarms = find_col(eng_all, "alarm")

        # อ่านค่าล่าสุด (ปลอดภัยต่อ NaN และ -10000)
        curr_kw = safe_num_val(latest_eng, col_gen, 0.0)
        curr_speed = safe_num_val(latest_eng, col_speed, 0.0)
        curr_flow = safe_num_val(latest_eng, col_flow, 0.0)
        curr_in_p = safe_num_val(latest_eng, col_in_p, np.nan)
        curr_exh_p = safe_num_val(latest_eng, col_exh_p, np.nan)
        curr_act = safe_num_val(latest_eng, col_act, np.nan)
        curr_oil_p = safe_num_val(latest_eng, col_oil_p, np.nan)
        curr_oil_t = safe_num_val(latest_eng, col_oil_t, np.nan)
        raw_run = safe_num_val(latest_eng, col_run, 0.0)
        curr_run_hr = (raw_run / 60.0) if run_time_unit.startswith("นาที") else raw_run
        total_starts = int(safe_num_val(latest_eng, col_starts, 0.0))
        total_trips = int(safe_num_val(latest_eng, col_trips, 0.0))
        total_alarms = int(safe_num_val(latest_eng, col_alarms, 0.0))

        is_running = (curr_speed >= STOPPED_SPEED_RPM) or (curr_kw >= 200.0)

        # ---------------------------------------------------------------------
        # 1) คำนวณอายุไส้กรองน้ำมันหล่อลื่น (Lube Oil Filter)
        # ---------------------------------------------------------------------
        OIL_ALARM_LOW = 0.70   # barG
        OIL_TRIP_LOW = 0.50    # barG
        OIL_TEMP_ALARM = 50.0  # °C

        filter_used_hr = max(0.0, curr_run_hr - last_filter_change_hr)
        filter_remain_hr = max(0.0, filter_life_spec_hr - filter_used_hr)
        time_life_pct = max(0.0, min(100.0, (filter_remain_hr / filter_life_spec_hr) * 100.0))

        if is_running and pd.notna(curr_oil_p) and baseline_oil_press > OIL_ALARM_LOW:
            usable_span = baseline_oil_press - OIL_ALARM_LOW
            press_drop_bar = max(0.0, baseline_oil_press - curr_oil_p)
            press_drop_pct = (press_drop_bar / baseline_oil_press) * 100.0
            condition_life_pct = max(0.0, min(100.0, ((curr_oil_p - OIL_ALARM_LOW) / usable_span) * 100.0))
        else:
            press_drop_bar = 0.0
            press_drop_pct = 0.0
            condition_life_pct = time_life_pct

        oil_temp_penalty = 0.0
        if is_running and pd.notna(curr_oil_t) and curr_oil_t > 47.0:
            oil_temp_penalty = min(25.0, (curr_oil_t - 47.0) * 8.0)

        effective_filter_life = max(0.0, min(time_life_pct, condition_life_pct) - oil_temp_penalty)
        est_days_filter = filter_remain_hr / 24.0
        if is_running and pd.notna(curr_oil_p):
            if curr_oil_p <= OIL_ALARM_LOW:
                est_days_filter = 0.0
            elif condition_life_pct <= 25.0:
                est_days_filter = min(est_days_filter, 3.0)

        # ---------------------------------------------------------------------
        # 2) คำนวณอัตราการใช้ไอน้ำและประสิทธิภาพกังหัน (SSC)
        # ---------------------------------------------------------------------
        if is_running and curr_kw > 200.0 and curr_flow > 0:
            curr_ssc = curr_flow / curr_kw
            ssc_degradation_pct = ((curr_ssc - baseline_ssc) / baseline_ssc) * 100.0
            turbine_eff_index = max(0.0, min(100.0, 100.0 - max(0.0, ssc_degradation_pct * 3.0)))
        else:
            curr_ssc = np.nan
            ssc_degradation_pct = 0.0
            turbine_eff_index = 100.0

        # ---------------------------------------------------------------------
        # 3) เช็กความร้อนแบริ่งทั้ง 5 จุด + คำนวณอัตราเพิ่มอุณหภูมิ
        # ---------------------------------------------------------------------
        bearing_cols = [c for c in eng_all.columns if "bearing" in str(c).lower() and "temp" in str(c).lower()]
        bearing_rows = []
        max_bearing_name, max_bearing_val = "-", 0.0
        urgent_bearing_pred = None  # (name, slope, hrs_to_alarm)

        recent_win = eng_all.tail(60)
        for bcol in bearing_cols:
            bname_raw = str(bcol).upper().replace('_', ' ')
            bname_th = thai_name(bname_raw) or bname_raw
            bval = safe_num_val(latest_eng, bcol, np.nan)
            slope_hr = 0.0
            hrs_to_alarm = None

            if pd.notna(bval):
                if bval > max_bearing_val:
                    max_bearing_val = bval
                    max_bearing_name = bname_th

                if 'created_at' in recent_win.columns:
                    sub = recent_win[['created_at', bcol]].dropna()
                    if len(sub) >= 5:
                        t_hr = (sub['created_at'] - sub['created_at'].iloc[0]).dt.total_seconds() / 3600.0
                        if float(t_hr.max() - t_hr.min()) > 0.05 and float(np.std(t_hr)) > 1e-6:
                            try:
                                slope_hr = float(np.polyfit(t_hr.to_numpy(dtype=float), sub[bcol].to_numpy(dtype=float), 1)[0])
                                if is_running and slope_hr > 0.15 and bval < bearing_alarm_temp:
                                    hrs_to_alarm = (bearing_alarm_temp - bval) / slope_hr
                                    if urgent_bearing_pred is None or hrs_to_alarm < urgent_bearing_pred[2]:
                                        urgent_bearing_pred = (bname_th, slope_hr, hrs_to_alarm)
                            except Exception:
                                slope_hr = 0.0

                margin = bearing_alarm_temp - bval
                if bval >= bearing_alarm_temp:
                    b_status = "✖ เกินเกณฑ์"
                elif margin <= 5.0 or (hrs_to_alarm is not None and hrs_to_alarm <= 24.0):
                    b_status = "⚠ ร้อนขึ้น"
                else:
                    b_status = "✓ ปกติ"

                bearing_rows.append({
                    "จุดวัดแบริ่ง": bname_th,
                    "อุณหภูมิ (°C)": round(bval, 2),
                    "เกณฑ์เตือน (°C)": bearing_alarm_temp,
                    "ห่างเกณฑ์ (°C)": round(margin, 2),
                    "แนวโน้ม (°C/ชม.)": round(slope_hr, 3),
                    "สถานะ": b_status,
                })

        if max_bearing_val > 0:
            bearing_health = max(0.0, min(100.0, ((bearing_alarm_temp - max_bearing_val) / max(1.0, bearing_alarm_temp - 40.0)) * 100.0))
        else:
            bearing_health = 100.0

        # สภาพเครื่องโดยรวม (0 - 100%)
        machine_health = (effective_filter_life * 0.30) + (turbine_eff_index * 0.40) + (bearing_health * 0.30)

        # ---------------------------------------------------------------------
        # 4) ดัชนีการผลิตไฟฟ้าในช่วงเวลาที่เลือก
        # ---------------------------------------------------------------------
        period_kwh = 0.0
        if col_wh and col_wh in eng_period.columns and pd.api.types.is_numeric_dtype(eng_period[col_wh]):
            _wh_series = eng_period.sort_values('created_at')[col_wh].dropna()
            _diffs = _wh_series.diff().clip(lower=0)
            period_kwh = float(_diffs.sum()) * WH_UNITS[wh_unit]

        period_hours = 0.0
        if 'created_at' in eng_period.columns and len(eng_period) >= 2:
            period_hours = max(0.0, (eng_period['created_at'].max() - eng_period['created_at'].min()).total_seconds() / 3600.0)

        avg_kw = float(eng_period[col_gen].dropna().mean()) if col_gen and not eng_period[col_gen].dropna().empty else 0.0
        peak_kw = float(eng_period[col_gen].dropna().max()) if col_gen and not eng_period[col_gen].dropna().empty else 0.0

        if period_kwh > 0 and period_hours > 0 and rated_kw > 0:
            capacity_factor = min(100.0, (period_kwh / (rated_kw * period_hours)) * 100.0)
        elif rated_kw > 0:
            capacity_factor = min(100.0, max(0.0, (avg_kw / rated_kw) * 100.0))
        else:
            capacity_factor = 0.0

        load_factor = min(100.0, (avg_kw / peak_kw) * 100.0) if peak_kw > 0 else 0.0

        if col_speed and not eng_period[col_speed].dropna().empty:
            availability_factor = float((eng_period[col_speed].dropna() >= STOPPED_SPEED_RPM).mean() * 100.0)
        elif col_gen and not eng_period[col_gen].dropna().empty:
            availability_factor = float((eng_period[col_gen].dropna() >= 200.0).mean() * 100.0)
        else:
            availability_factor = 0.0

        mtbf_hr = (curr_run_hr / total_trips) if total_trips > 0 else curr_run_hr
        co2_ton = (period_kwh * 0.4999) / 1000.0  # เกณฑ์ TGO ประเทศไทย
        cost_saving_baht = period_kwh * electric_rate

        # =====================================================================
        # ส่วนแสดงผลแท็บที่ 2 + ส่งแจ้งเตือนไปปุ่มลอยมุมขวาล่าง
        # =====================================================================
        st.subheader(f"🔧 สรุปสภาพและติดตามสมรรถนะเครื่อง ({eng_mode_label})")

        pdm_alerts = []
        if is_running and pd.notna(curr_oil_p) and curr_oil_p <= OIL_ALARM_LOW:
            pdm_alerts.append(("error", f"**ตรวจเช็กระบบน้ำมัน / เปลี่ยนไส้กรองด่วน:** แรงดันน้ำมันตกเหลือ **{curr_oil_p:.2f} barG** (ต่ำกว่าเกณฑ์ {OIL_ALARM_LOW:.2f} barG)"))
            pdm_fab_items.append({
                "severity": "critical",
                "tag": "FILTER",
                "title": "ไส้กรองน้ำมัน (เปลี่ยนด่วน)",
                "line2": f"แรงดันตกเหลือ {curr_oil_p:.2f} barG",
                "line3": f"ต่ำกว่าเกณฑ์ {OIL_ALARM_LOW:.2f} barG",
            })
        elif effective_filter_life <= 20.0:
            pdm_alerts.append(("error", f"**ถึงรอบเปลี่ยนไส้กรองน้ำมัน:** อายุคงเหลือ **{effective_filter_life:.1f}%** ควรเปลี่ยนภายใน **{est_days_filter:.1f} วัน**"))
            pdm_fab_items.append({
                "severity": "critical",
                "tag": "FILTER",
                "title": "ไส้กรองน้ำมัน (ถึงรอบเปลี่ยน)",
                "line2": f"อายุเหลือ {effective_filter_life:.1f}%",
                "line3": f"ควรเปลี่ยนภายใน ~{est_days_filter:.1f} วัน",
            })
        elif effective_filter_life <= 35.0:
            pdm_alerts.append(("warning", f"**ใกล้ถึงรอบเปลี่ยนไส้กรองน้ำมัน:** อายุเหลือ **{effective_filter_life:.1f}%** ควรเตรียมอะไหล่ไว้ (อีกประมาณ **{est_days_filter:.0f} วัน**)"))
            pdm_fab_items.append({
                "severity": "warning",
                "tag": "FILTER",
                "title": "ไส้กรองน้ำมัน (ใกล้ครบกำหนด)",
                "line2": f"อายุเหลือ {effective_filter_life:.1f}%",
                "line3": f"เตรียมอะไหล่ไว้ (อีก ~{est_days_filter:.0f} วัน)",
            })

        if is_running and pd.notna(curr_ssc):
            if ssc_degradation_pct >= 8.0:
                pdm_alerts.append(("error", f"**เครื่องกินไอน้ำสูงกว่าปกติ +{ssc_degradation_pct:.1f}%:** ควรวางแผนตรวจสอบใบพัดหรือซีล (Overhaul)"))
                pdm_fab_items.append({
                    "severity": "critical",
                    "tag": "SSC HIGH",
                    "title": "เครื่องกินไอน้ำสูง (ควรตรวจสอบ)",
                    "line2": f"SSC สูงกว่าปกติ +{ssc_degradation_pct:.1f}%",
                    "line3": f"ตอนนี้ {curr_ssc:.4f} (ปกติ {baseline_ssc:.4f})",
                })
            elif ssc_degradation_pct >= 5.0:
                pdm_alerts.append(("warning", f"**เริ่มกินไอน้ำมากขึ้น (+{ssc_degradation_pct:.1f}%):** ลองเช็กวาล์วควบคุมกับแรงดันไอน้ำ"))
                pdm_fab_items.append({
                    "severity": "warning",
                    "tag": "SSC",
                    "title": "เครื่องเริ่มกินไอน้ำมากขึ้น",
                    "line2": f"SSC สูงกว่าปกติ +{ssc_degradation_pct:.1f}%",
                    "line3": "เช็กวาล์วควบคุมและแรงดันไอน้ำ",
                })

        if max_bearing_val >= bearing_alarm_temp:
            pdm_alerts.append(("error", f"**แบริ่งร้อนเกินเกณฑ์:** {max_bearing_name} อยู่ที่ **{max_bearing_val:.1f} °C** (เกณฑ์เตือน {bearing_alarm_temp:.0f} °C)"))
            if max_bearing_val < 75.0:
                pdm_fab_items.append({
                    "severity": "critical",
                    "tag": "BEARING",
                    "title": f"{max_bearing_name}",
                    "line2": f"{max_bearing_val:.1f} °C",
                    "line3": f"เกินเกณฑ์ที่ตั้งไว้ {bearing_alarm_temp:.0f} °C",
                })
        elif urgent_bearing_pred is not None and urgent_bearing_pred[2] <= 24.0:
            b_nm, b_sl, b_hr = urgent_bearing_pred
            warmup_note = " (หากเครื่องเพิ่งสตาร์ท อาจเป็นช่วงอุ่นเครื่อง)" if b_sl > 5.0 else ""
            pdm_alerts.append(("warning", f"**แบริ่งร้อนขึ้นเร็ว:** {b_nm} เพิ่มขึ้น **+{b_sl:.2f} °C/ชม.** อาจแตะ {bearing_alarm_temp:.0f} °C ในอีก **{b_hr:.1f} ชม.**{warmup_note}"))
            pdm_fab_items.append({
                "severity": "warning",
                "tag": "BEARING",
                "title": f"{b_nm} (ร้อนขึ้นเร็ว)",
                "line2": f"อาจแตะ {bearing_alarm_temp:.0f} °C ในอีก {b_hr:.1f} ชม.",
                "line3": f"เพิ่มขึ้น +{b_sl:.2f} °C/ชม.",
            })

        if pdm_alerts:
            for level, msg in pdm_alerts:
                if level == "error":
                    st.error(msg, icon="🚨")
                else:
                    st.warning(msg, icon="⚠️")
        else:
            st_txt = "เครื่องเดินปกติ" if is_running else "เครื่องหยุดอยู่ (Standby)"
            st.success(f"**{st_txt} (สภาพรวม {machine_health:.1f}%):** ทุกจุดอยู่ในเกณฑ์ปกติ", icon="✅")

        # การ์ดสรุป 4 ตัวหลัก
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("🩺 สภาพเครื่องโดยรวม", f"{machine_health:.1f} %", "รวมไส้กรอง + ไอน้ำ + แบริ่ง", delta_color="off")
        m2.metric("🛢️ อายุไส้กรองน้ำมัน", f"{effective_filter_life:.1f} %", f"เปลี่ยนอีก ~{est_days_filter:.0f} วัน", delta_color="off")
        m3.metric(
            "🔧 ประสิทธิภาพกังหัน",
            f"{turbine_eff_index:.1f} %" if is_running else "Standby",
            f"ใช้ไอน้ำ {ssc_degradation_pct:+.1f}% จากปกติ" if (is_running and pd.notna(curr_ssc)) else "เครื่องหยุดเดิน",
            delta_color="inverse" if is_running else "off"
        )
        m4.metric("⚡ Capacity Factor", f"{capacity_factor:.1f} %", f"Load Factor: {load_factor:.1f}%", delta_color="off")

        st.markdown("---")

        # ---------------------------------------------------------------------
        # หมวดที่ 1: ไส้กรองน้ำมันหล่อลื่น
        # ---------------------------------------------------------------------
        st.subheader("1. 🛢️ ไส้กรองน้ำมันหล่อลื่น (Lube Oil Filter)")
        fc1, fc2 = st.columns(2)
        with fc1:
            st.markdown("**นับตามชั่วโมงเดินเครื่อง**")
            st.write(f"- ชั่วโมงเดินเครื่องสะสม: **{curr_run_hr:,.1f} ชม.**")
            st.write(f"- ใช้ไปแล้วตั้งแต่เปลี่ยนล่าสุด: **{filter_used_hr:,.1f} / {filter_life_spec_hr:,.0f} ชม.**")
            st.progress(max(0, min(100, int(round(time_life_pct)))))
            st.caption(f"เหลืออีก **{filter_remain_hr:,.1f} ชม.** (ประมาณ {filter_remain_hr / 24.0:,.1f} วัน)")

        with fc2:
            st.markdown("**ดูจากแรงดันและอุณหภูมิน้ำมัน**")
            oil_p_str = f"{curr_oil_p:.2f} barG" if pd.notna(curr_oil_p) else "N/A"
            oil_t_str = f"{curr_oil_t:.1f} °C" if pd.notna(curr_oil_t) else "N/A"
            st.write(f"- แรงดันน้ำมันตอนนี้: **{oil_p_str}** (ปกติ {baseline_oil_press:.2f} | เตือน {OIL_ALARM_LOW:.2f} barG)")
            st.write(f"- แรงดันตกจากปกติ: **{press_drop_pct:.1f}%** | อุณหภูมิน้ำมันขาออก: **{oil_t_str}** (เตือน {OIL_TEMP_ALARM:.0f} °C)")
            st.progress(max(0, min(100, int(round(condition_life_pct)))))
            if not is_running:
                st.caption("ℹ️ ตอนนี้เครื่องหยุดอยู่ ระบบจึงนับอายุไส้กรองจากชั่วโมงเดินเครื่องไปก่อน")
            else:
                st.caption("ระบบยึดตัวที่เหลือน้อยกว่า (ชั่วโมง หรือ แรงดัน) เพื่อเตือนก่อนไส้กรองตัน")

        if col_oil_p and 'created_at' in eng_period.columns:
            st.markdown("**กราฟแรงดันน้ำมันหล่อลื่นย้อนหลัง**")
            oil_series = eng_period.set_index('created_at')[col_oil_p]
            safe_line_or_area_chart(oil_series, color="#0ea5e9", kind="line", y_fmt=",.2f")

        st.markdown("---")

        # ---------------------------------------------------------------------
        # หมวดที่ 2: สมรรถนะกังหันและความร้อนแบริ่ง
        # ---------------------------------------------------------------------
        st.subheader("2. 🔧 สมรรถนะกังหันและความร้อนแบริ่ง")
        ec1, ec2 = st.columns([1.05, 1.35])
        with ec1:
            st.markdown("**อัตราการใช้ไอน้ำ (SSC)**")
            ssc_str = f"{curr_ssc:.4f}" if pd.notna(curr_ssc) else "Standby"
            act_str = f"{curr_act:.1f} %" if pd.notna(curr_act) else "N/A"
            in_p_str = f"{curr_in_p:.2f} barG" if pd.notna(curr_in_p) else "N/A"
            exh_p_str = f"{curr_exh_p:.2f} barG" if pd.notna(curr_exh_p) else "N/A"

            st.write(f"- กำลังผลิตตอนนี้: **{curr_kw:,.1f} kW** | วาล์วควบคุม (Actuator): **{act_str}**")
            st.write(f"- อัตราใช้ไอน้ำ (SSC): **{ssc_str}** (ค่าปกติ: **{baseline_ssc:.4f}**)")
            st.write(f"- แรงดันไอน้ำเข้า / ออก: **{in_p_str}** / **{exh_p_str}**")
            st.info(
                "**เกณฑ์ประเมินสมรรถนะและสภาพเครื่อง:**\n"
                "- **SSC สูงกว่าปกติ 5–8%:** ควรเช็กแรงดันไอน้ำและวาล์วควบคุม\n"
                "- **SSC สูงเกิน 8% ต่อเนื่อง** (วาล์วเปิดกว้างขึ้นแต่ได้ไฟเท่าเดิม): "
                "อาจมีคราบเกาะใบพัดหรือซีลรั่ว ควรวางแผนตรวจสอบเครื่อง",
                icon="ℹ️"
            )

        with ec2:
            st.markdown("**อุณหภูมิแบริ่งทั้ง 5 จุด**")
            if bearing_rows:
                st.dataframe(pd.DataFrame(bearing_rows), use_container_width=True, hide_index=True)
            else:
                st.info("ไม่พบข้อมูลอุณหภูมิแบริ่งในฐานข้อมูล", icon="ℹ️")

        if col_flow and col_gen and 'created_at' in eng_period.columns:
            valid_eff = eng_period[(eng_period[col_gen] > 200) & (eng_period[col_flow] > 0)].copy()
            if not valid_eff.empty:
                st.markdown("**กราฟอัตราใช้ไอน้ำ (SSC) ย้อนหลัง** *(ค่ายิ่งต่ำยิ่งประหยัดไอน้ำ)*")
                valid_eff["SSC"] = valid_eff[col_flow] / valid_eff[col_gen]
                safe_line_or_area_chart(valid_eff.set_index('created_at')["SSC"], color="#8b5cf6", kind="line", y_fmt=",.3f")

        st.markdown("---")

        # ---------------------------------------------------------------------
        # หมวดที่ 3: ดัชนีการผลิตไฟฟ้าและความเสถียร
        # ---------------------------------------------------------------------
        st.subheader("3. ⚡ ดัชนีการผลิตไฟฟ้าและความเสถียร")
        p1, p2, p3, p4 = st.columns(4)
        p1.metric("Capacity Factor", f"{capacity_factor:.1f} %", f"พิกัด {rated_kw:,.0f} kW", delta_color="off")
        p2.metric("Load Factor", f"{load_factor:.1f} %", f"เฉลี่ย {avg_kw:,.0f} / สูงสุด {peak_kw:,.0f} kW", delta_color="off")
        p3.metric("ความพร้อมใช้งาน (Availability)", f"{availability_factor:.1f} %", f"สตาร์ท {total_starts} | ทริป {total_trips} ครั้ง", delta_color="off")
        p4.metric("MTBF (เฉลี่ยต่อการทริป)", f"{mtbf_hr:,.1f} ชม.", f"แจ้งเตือนสะสม {total_alarms} ครั้ง", delta_color="off")

        e1, e2, e3 = st.columns(3)
        e1.metric("⚡ พลังงานที่ผลิตได้", f"{period_kwh / 1000.0:,.3f} MWh", f"{period_kwh:,.0f} kWh", delta_color="off")
        e2.metric("💰 ประหยัดค่าไฟได้", f"{cost_saving_baht:,.2f} บาท", f"คิดที่ {electric_rate:.2f} บาท/หน่วย", delta_color="off")
        e3.metric("🌱 ลดการปล่อยคาร์บอน", f"{co2_ton:,.2f} tCO₂e", "อิงเกณฑ์ TGO (0.4999 kgCO₂/kWh)", delta_color="off")

        with st.expander("📐 สูตรคำนวณที่ใช้ในหน้านี้"):
            st.markdown("**1. อัตราการใช้ไอน้ำต่อกำลังผลิต (SSC)**")
            st.latex(r"\text{SSC} = \frac{\dot{Q}_{\text{steam}}}{P_{\text{gen}}}, \qquad \%\text{Degradation} = \frac{\text{SSC}_{\text{actual}} - \text{SSC}_{\text{base}}}{\text{SSC}_{\text{base}}} \times 100")
            st.markdown("**2. อายุไส้กรองน้ำมันหล่อลื่น (นับชั่วโมงเทียบกับแรงดันตก)**")
            st.latex(r"\text{Life}_{\text{time}} = \frac{t_{\text{spec}} - (t_{\text{run}} - t_{\text{last}})}{t_{\text{spec}}} \times 100, \qquad \text{Life}_{\text{cond}} = \frac{P_{\text{oil}} - P_{\text{alarm}}}{P_{\text{base}} - P_{\text{alarm}}} \times 100")
            st.markdown("**3. Capacity Factor และ Load Factor**")
            st.latex(r"\text{CF (\%)} = \frac{E_{\text{gen}}\ (\text{kWh})}{P_{\text{rated}}\ (\text{kW}) \times T\ (\text{hr})} \times 100, \qquad \text{LF (\%)} = \frac{P_{\text{avg}}}{P_{\text{peak}}} \times 100")
            st.markdown("**4. MTBF และเวลาที่แบริ่งจะร้อนถึงเกณฑ์เตือน**")
            st.latex(r"\text{MTBF} = \frac{t_{\text{running}}}{N_{\text{trips}}}, \qquad t_{\text{alarm}} = \frac{T_{\text{alarm}} - T_{\text{current}}}{dT/dt}")

# ---------------- แท็บที่ 3: สรุปผลภาพรวม ----------------
with tab3:
    if df.empty:
        st.warning("ไม่พบข้อมูลในระบบ...", icon="⏳")
    else:
        # กรองค่าสัญญาณขาด (-10000) ออกก่อนสรุปสถิติ คำนวณ MWh และวาดกราฟ
        clean_df = df.copy()
        for c in clean_df.select_dtypes(include=['number']).columns:
            if c != 'id':
                clean_df[c] = clean_df[c].replace(NO_SIGNAL_VALUE, np.nan)

        filtered_df, mode_label = get_filtered_period(clean_df)

        if filtered_df.empty:
            st.warning(f"ไม่พบข้อมูลในช่วง {mode_label}", icon="⏳")
        else:
            sum_col_wh = find_col(filtered_df, "watt", "hour") or find_col(filtered_df, "watthour")
            sum_col_gen = find_col(filtered_df, "generator", "output")

            total_production_mwh = 0.0
            total_kwh = 0.0
            if sum_col_wh and pd.api.types.is_numeric_dtype(filtered_df[sum_col_wh]):
                # ตัด NaN ก่อน diff เพื่อให้ได้ส่วนต่างครบข้ามช่วงที่สัญญาณหาย และ clip>=0 กันมิเตอร์รีเซ็ต
                wh_valid = filtered_df.sort_values('created_at')[sum_col_wh].dropna()
                diffs = wh_valid.diff().clip(lower=0)
                total_kwh = float(diffs.sum()) * WH_UNITS[wh_unit]
                total_production_mwh = total_kwh / 1000.0
            total_revenue = total_kwh * electric_rate

            st.subheader(f"📌 สรุปผลการดำเนินงาน ({mode_label})")
            col1, col2, col3 = st.columns(3)
            col1.metric("⚡ พลังงานที่ผลิตได้ (MWh)", f"{total_production_mwh:,.3f}")
            col2.metric("💰 รายได้โดยประมาณ (บาท)", f"{total_revenue:,.2f}")
            col3.metric("⏱️ จำนวนข้อมูลทั้งหมด (รายการ)", f"{len(filtered_df):,}")

            st.markdown("<br>", unsafe_allow_html=True)
            st.subheader("📈 แนวโน้มกำลังการผลิต (Generator Output)")
            if sum_col_gen and sum_col_gen in filtered_df.columns:
                chart_data = filtered_df.set_index('created_at')[sum_col_gen]
                safe_line_or_area_chart(chart_data, color="#3b82f6", kind="area", y_fmt=",.0f")
            else:
                st.info("ไม่พบข้อมูล Generator Output สำหรับสร้างกราฟ", icon="ℹ️")

            st.markdown("<br>", unsafe_allow_html=True)
            st.subheader("📊 ตารางสรุปค่าสถิติ (Statistics)")

            numeric_cols = [c for c in filtered_df.select_dtypes(include=['number']).columns if c != 'id']
            if numeric_cols:
                summary_df = filtered_df[numeric_cols].agg(['mean', 'max', 'min']).T
                summary_df.columns = ['ค่าเฉลี่ย (Mean)', 'ค่าสูงสุด (Max)', 'ค่าต่ำสุด (Min)']
                units_list = [get_unit(str(c)) for c in summary_df.index]
                summary_df.index = [str(c).upper().replace('_', ' ') for c in summary_df.index]

                display_summary_df = summary_df.apply(lambda s: s.map(fmt_num))
                display_summary_df.index = [f"{n} ({thai_name(n)})" if thai_name(n) else n for n in display_summary_df.index]
                table_df = display_summary_df.reset_index()
                table_df.columns = ['พารามิเตอร์ (Parameter)'] + list(display_summary_df.columns)
                st.dataframe(table_df, use_container_width=True, hide_index=True)

                export_df = summary_df.reset_index()
                export_df.columns = ['พารามิเตอร์ (Parameter)', 'ค่าเฉลี่ย (Mean)', 'ค่าสูงสุด (Max)', 'ค่าต่ำสุด (Min)']
                export_df.insert(1, 'หน่วย (Unit)', units_list)
                export_df['พารามิเตอร์ (Parameter)'] = export_df['พารามิเตอร์ (Parameter)'].map(
                    lambda n: f"{n}\n({THAI_PARAM_NAMES[n]})" if n in THAI_PARAM_NAMES else n
                )

                HEADER_ROW = 6  # แถว 1-4 เป็นหัวรายงาน, แถว 5 เว้นว่าง, แถว 6 เป็นหัวตาราง
                t_min, t_max = filtered_df['created_at'].min(), filtered_df['created_at'].max()

                output = io.BytesIO()
                with pd.ExcelWriter(output, engine='openpyxl') as writer:
                    export_df.to_excel(writer, index=False, startrow=HEADER_ROW - 1, sheet_name='Summary')
                    worksheet = writer.sheets['Summary']

                    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
                    side = Side(style='thin', color='000000')
                    thin_border = Border(left=side, right=side, top=side, bottom=side)
                    header_fill = PatternFill(start_color='BFDBFE', end_color='BFDBFE', fill_type='solid')
                    zebra_fill = PatternFill(start_color='F1F5F9', end_color='F1F5F9', fill_type='solid')
                    header_font = Font(name='Tahoma', size=11, bold=True, color='334155')
                    cell_font = Font(name='Tahoma', size=11, color='1E293B')

                    # ----- หัวรายงาน -----
                    worksheet.cell(row=1, column=1, value="สรุปผลการดำเนินงาน ELECTRIC TURBINE").font = Font(name='Tahoma', size=14, bold=True, color='1E3A8A')
                    worksheet.cell(row=2, column=1, value=f"ช่วงเวลาที่สรุป: {mode_label}").font = cell_font
                    t_range_txt = (
                        f"ข้อมูลตั้งแต่ {to_thai_date_str(t_min)} {t_min.strftime('%H:%M')} น. "
                        f"ถึง {to_thai_date_str(t_max)} {t_max.strftime('%H:%M')} น. ({len(filtered_df):,} รายการ)"
                        if pd.notna(t_min) and pd.notna(t_max) else f"จำนวนข้อมูล {len(filtered_df):,} รายการ"
                    )
                    worksheet.cell(row=3, column=1, value=t_range_txt).font = cell_font
                    worksheet.cell(row=4, column=1, value=(
                        f"พลังงานที่ผลิตได้ {total_production_mwh:,.3f} MWh | "
                        f"รายได้โดยประมาณ {total_revenue:,.2f} บาท (อัตรา {electric_rate:,.2f} บาท/หน่วย)"
                    )).font = cell_font

                    # ----- หัวตาราง -----
                    n_cols = len(export_df.columns)
                    for col_num in range(1, n_cols + 1):
                        cell = worksheet.cell(row=HEADER_ROW, column=col_num)
                        cell.font, cell.fill, cell.border = header_font, header_fill, thin_border
                        cell.alignment = Alignment(horizontal='left' if col_num == 1 else ('center' if col_num == 2 else 'right'), vertical='center')

                    # ----- ข้อมูล -----
                    for row_num in range(HEADER_ROW + 1, HEADER_ROW + len(export_df) + 1):
                        for col_num in range(1, n_cols + 1):
                            cell = worksheet.cell(row=row_num, column=col_num)
                            cell.font, cell.border = cell_font, thin_border
                            if (row_num - HEADER_ROW) % 2 == 0:
                                cell.fill = zebra_fill
                            cell.alignment = Alignment(horizontal='left' if col_num == 1 else ('center' if col_num == 2 else 'right'), vertical='center', wrap_text=(col_num == 1))
                            if col_num == 1 and '\n' in str(cell.value):
                                worksheet.row_dimensions[row_num].height = 32
                            if col_num > 2 and is_num(cell.value):
                                cell.number_format = '#,##0' if float(cell.value).is_integer() else '#,##0.00'

                    for column in worksheet.columns:
                        max_len_col = max(max(len(line) for line in str(c.value or '').split('\n')) for c in column if c.row >= HEADER_ROW)
                        worksheet.column_dimensions[column[0].column_letter].width = max(max_len_col + 6, 16)

                    worksheet.freeze_panes = f"A{HEADER_ROW + 1}"

                st.download_button(
                    label="📥 ดาวน์โหลดตารางสรุปผล Excel (.xlsx)",
                    data=output.getvalue(),
                    file_name=f"turbine_summary_{summary_mode.split()[0].lower()}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True
                )


# ---------------- แท็บที่ 4: อัปโหลดไฟล์ Excel ----------------
def load_uploaded_table(name, data):
    """อ่านไฟล์ Excel/CSV แล้วหาแถวหัวตารางเอง (รองรับไฟล์ที่มีหัวรายงานอยู่ด้านบน)"""
    import csv
    if name.lower().endswith('.csv'):
        text = None
        for enc in ('utf-8-sig', 'cp874', 'utf-8'):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            text = data.decode('utf-8', errors='replace')
        rows = list(csv.reader(io.StringIO(text)))
        width = max((len(r) for r in rows), default=0)
        raw = pd.DataFrame([r + [None] * (width - len(r)) for r in rows])
        raw = raw.replace(r'^\s*$', np.nan, regex=True)
    else:
        raw = pd.read_excel(io.BytesIO(data), header=None)

    raw = raw.dropna(how='all').dropna(axis=1, how='all').reset_index(drop=True)
    if raw.empty:
        return pd.DataFrame()

    counts = raw.notna().sum(axis=1)
    need = max(1, int(np.ceil(0.6 * counts.head(40).max())))
    hdr = next(i for i in range(len(raw)) if counts.iloc[i] >= need)

    names, seen = [], {}
    for j, v in enumerate(raw.iloc[hdr].tolist()):
        n = '' if pd.isna(v) else ' '.join(str(v).split())
        if not n:
            n = f"คอลัมน์ {j + 1}"
        if n in seen:
            seen[n] += 1
            n = f"{n} ({seen[n]})"
        else:
            seen[n] = 1
        names.append(n)

    table = raw.iloc[hdr + 1:].copy()
    table.columns = names
    table = table.dropna(how='all').reset_index(drop=True)

    for col in table.columns:
        col_data = to_numeric_smart(table[col])
        if pd.api.types.is_numeric_dtype(col_data):
            nn = col_data.dropna()
            if len(nn) and (nn % 1 == 0).all():
                col_data = col_data.astype('Int64')
        else:
            col_data = col_data.map(lambda v: '' if pd.isna(v) else str(v))
        table[col] = col_data
    return table


@st.cache_resource
def get_upload_store():
    """ที่เก็บไฟล์ที่อัปโหลดบนเซิร์ฟเวอร์ (ใช้ร่วมกันทุกคนที่เปิดเว็บ และหายเมื่อแอปรีสตาร์ท)"""
    return {}


with tab4:
    st.subheader("📂 อัปโหลดไฟล์ Excel ของคุณเพื่อแสดงตารางข้อมูล")
    st.markdown("อัปโหลดไฟล์ Excel (`.xlsx`) หรือ (`.csv`) ด้านล่างนี้ ")

    upload_store = get_upload_store()
    if "uploader_key" not in st.session_state:
        st.session_state["uploader_key"] = 0

    uploaded_file = st.file_uploader(
        "ลากไฟล์มาวางที่นี่ หรือคลิกเพื่อเลือกไฟล์", type=["xlsx", "csv"],
        key=f"custom_excel_uploader_{st.session_state['uploader_key']}"
    )
    if uploaded_file is not None:
        _data = uploaded_file.getvalue()
        if upload_store.get("name") != uploaded_file.name or upload_store.get("data") != _data:
            upload_store["name"], upload_store["data"] = uploaded_file.name, _data

    if upload_store.get("data") is not None:
        c_info, c_btn = st.columns([4, 1])
        c_info.caption(f"📄 ไฟล์ที่แสดงอยู่: {upload_store['name']} ")
        if c_btn.button("🗑️ ล้างไฟล์ที่แสดงอยู่", use_container_width=True):
            upload_store.clear()
            st.session_state["uploader_key"] += 1
            st.rerun()

        try:
            with st.spinner("กำลังอ่านไฟล์..."):
                up_df = load_uploaded_table(upload_store["name"], upload_store["data"])
            if up_df.empty:
                st.warning("อ่านไฟล์ได้ แต่ไม่พบข้อมูล", icon="⚠️")
            else:
                st.success(f"อ่านไฟล์สำเร็จ: {len(up_df):,} แถว {len(up_df.columns):,} คอลัมน์", icon="✅")
                st.dataframe(up_df, use_container_width=True, hide_index=True)
        except Exception as e:
            st.error(f"เกิดข้อผิดพลาดในการอ่านไฟล์: {e}", icon="🚨")
    else:
        st.info("ยังไม่ได้อัปโหลดไฟล์ กรุณาอัปโหลดไฟล์ Excel ในช่องด้านบน", icon="ℹ️")

# ==========================================
# กล่องแจ้งเตือนลอย (แสดงทุกแท็บ มุมขวาล่าง รวมแจ้งเตือนซ่อมบำรุงด้วย)
# ==========================================
if not df.empty:
    st.markdown(build_alert_panel(df.iloc[-1], pdm_items=pdm_fab_items), unsafe_allow_html=True)

# ==========================================
# 5. ระบบ Auto-Refresh (ทุก 60 วินาที)
# ==========================================
if auto_refresh:
    try:
        from streamlit_autorefresh import st_autorefresh
        st_autorefresh(interval=60_000, key="turbine_autorefresh")
    except ImportError:
        st.sidebar.warning("แนะนำ: pip install streamlit-autorefresh เพื่อให้ refresh ไม่ค้างหน้า", icon="⚠️")
        time.sleep(60)
        st.cache_data.clear()
        st.session_state["shinko_last_check"] = 0
        st.rerun()
