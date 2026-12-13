import re
from datetime import datetime, timedelta

import gspread
import MetaTrader5 as mt5
import pandas as pd
from google.oauth2.service_account import Credentials

# ==================== 1. ตั้งค่า GOOGLE SHEETS ====================
SHEET_URL = "https://docs.google.com/spreadsheets/d/1MGYSRrx3bhBX3vW00BsqjizsiIQaa7pozc0JOQhzX7Q/edit"
TAB_NAME = "Trading Log"
SYNC_LOG_TAB = "SyncLog"  # แท็บซ่อนไว้เก็บ ticket ที่บันทึกแล้ว (กันซ้ำแบบแม่นยำ)
CREDENTIALS_FILE = "credentials.json"

# แถวที่ใช้เป็น "ต้นแบบสูตร" (แถวนี้ต้องมีสูตรครบทุกคอลัมน์ auto อยู่แล้วในชีต)
FORMULA_TEMPLATE_ROW = 4
FIRST_DATA_ROW = 4  # แถวแรกที่เป็นข้อมูลจริง (แถว 1-3 คือหัวตาราง)

# ตั้งเป็น True เพื่อ "ล้างข้อมูลตัวอย่าง/เดิม" แล้วเริ่มบันทึกใหม่ตั้งแต่แถว FIRST_DATA_ROW
# ใช้ครั้งเดียวตอนรีเซ็ตชีต แล้วเปลี่ยนกลับเป็น False ก่อนรันรอบถัดไป
# (ไม่งั้นทุกครั้งที่รันจะทับข้อมูลเดิมที่แถว FIRST_DATA_ROW ซ้ำ ไม่สะสมต่อกัน)
RESET_AND_START_FROM_FIRST_ROW = False

scope = [
    "https://spreadsheets.google.com/feeds",
    "https://www.googleapis.com/auth/drive",
]
creds = Credentials.from_service_account_file(CREDENTIALS_FILE, scopes=scope)
client = gspread.authorize(creds)

spreadsheet = client.open_by_url(SHEET_URL)
sheet = spreadsheet.worksheet(TAB_NAME)

# หา/สร้างแท็บสำหรับกันเทรดซ้ำ (เก็บ ticket ที่เคย sync แล้วจริง ๆ)
try:
    sync_log = spreadsheet.worksheet(SYNC_LOG_TAB)
except gspread.exceptions.WorksheetNotFound:
    sync_log = spreadsheet.add_worksheet(title=SYNC_LOG_TAB, rows=5000, cols=1)
    sync_log.update("A1", [["synced_ticket"]])

if RESET_AND_START_FROM_FIRST_ROW:
    # ล้างข้อมูลเก่า/ตัวอย่างในช่องกรอกเอง (A-L ยกเว้นคอลัมน์สูตร I) ตั้งแต่ FIRST_DATA_ROW ถึงท้ายสุด
    last_row = sheet.row_count
    sheet.batch_update(
        [
            {"range": f"A{FIRST_DATA_ROW}:H{last_row}", "values": [[""] * 8] * (last_row - FIRST_DATA_ROW + 1)},
            {"range": f"J{FIRST_DATA_ROW}:L{last_row}", "values": [[""] * 3] * (last_row - FIRST_DATA_ROW + 1)},
        ],
        value_input_option="RAW",
    )
    # ล้างประวัติ ticket ที่เคย sync ด้วย เพราะข้อมูลเก่าถูกล้างไปแล้ว
    sync_log.resize(rows=1)  # เหลือแค่ header แถวเดียว
    synced_tickets = set()
    print(f"ล้างข้อมูลเดิมตั้งแต่แถว {FIRST_DATA_ROW} เรียบร้อย จะเริ่มบันทึกใหม่จากแถว {FIRST_DATA_ROW}")
else:
    synced_tickets = set(sync_log.col_values(1)[1:])  # ข้าม header

# ==================== 2. เชื่อมต่อ MT5 ====================
if not mt5.initialize():
    print("MT5 Initialize failed:", mt5.last_error())
    quit()

acc = mt5.account_info()
print(f"เชื่อมต่อ MT5 สำเร็จ: พอร์ต {acc.login}")

# ==================== 3. ดึงประวัติคำสั่งเทรด ====================
utc_from = datetime.now() - timedelta(days=7)
utc_to = datetime.now()

deals = mt5.history_deals_get(utc_from, utc_to)
orders = mt5.history_orders_get(utc_from, utc_to)

if deals is None or len(deals) == 0:
    print("ไม่พบประวัติ Deals ในช่วงนี้")
    mt5.shutdown()
    quit()

df_deals = pd.DataFrame(list(deals), columns=deals[0]._asdict().keys())
df_deals = df_deals[df_deals["type"].isin([mt5.DEAL_TYPE_BUY, mt5.DEAL_TYPE_SELL])]
df_deals = df_deals[df_deals["symbol"] != ""].copy()

order_sl_tp = {}
if orders is not None and len(orders) > 0:
    for o in orders:
        order_sl_tp[o.position_id] = {"sl": o.sl, "tp": o.tp}


def get_asset_type(sym_info):
    """เดาว่าเป็น Forex หรือ Index จาก path ของ symbol ใน MT5
    (ปรับ mapping ตรงนี้ได้ถ้า broker คุณจัดหมวดไม่ตรง)"""
    if sym_info and sym_info.path:
        path_lower = sym_info.path.lower()
        if "index" in path_lower or "indices" in path_lower:
            return "Index"
    return "Forex"


# ==================== 4. เตรียมข้อมูลเทรดใหม่ (เฉพาะที่ยังไม่เคย sync) ====================
new_trades = []  # each: dict of only the manual-input columns
for pos_id, group in df_deals.groupby("position_id"):
    group = group.sort_values("time")
    in_deal = group[group["entry"] == 0]
    out_deal = group[group["entry"].isin([1, 3])]  # 1=OUT ปกติ, 3=OUT_BY (ปิดแบบหักล้าง/netting)

    if in_deal.empty or out_deal.empty:
        continue

    open_row = in_deal.iloc[0]
    close_row = out_deal.iloc[-1]
    exit_ticket = str(close_row["ticket"])

    if exit_ticket in synced_tickets:
        continue

    symbol = open_row["symbol"]
    sym_info = mt5.symbol_info(symbol)

    new_trades.append(
        {
            "ticket": exit_ticket,
            "date": pd.to_datetime(close_row["time"], unit="s").strftime("%Y-%m-%d %H:%M"),
            "pair": symbol,
            "type": get_asset_type(sym_info),
            "direction": "Long" if open_row["type"] == 0 else "Short",
            "entry": open_row["price"],
            "sl": order_sl_tp.get(pos_id, {}).get("sl", 0.0) or "",
            "tp": order_sl_tp.get(pos_id, {}).get("tp", 0.0) or "",
            "lot": open_row["volume"],
            "contract_size": sym_info.trade_contract_size if sym_info else "",
            "exit": close_row["price"],
        }
    )

if not new_trades:
    print("ไม่มีไม้ใหม่ที่ต้องบันทึก (sync ครบแล้ว)")
    mt5.shutdown()
    quit()

# ==================== 5. หาแถวว่างจริง (ดูจากคอลัมน์ A เท่านั้น ไม่ให้สูตรหลอก) ====================
date_col = sheet.col_values(1)  # คอลัมน์ A: Date
next_row = max(len(date_col) + 1, FIRST_DATA_ROW)

last_row_needed = next_row + len(new_trades) - 1
if last_row_needed > sheet.row_count:
    sheet.add_rows(last_row_needed - sheet.row_count + 500)  # ขยายเผื่อไว้เยอะๆ

# ดึง "สูตรต้นแบบ" จากแถวตัวอย่าง (คอลัมน์ auto: I, M, N, P, Q, R, S)
template_formulas = sheet.get(
    f"A{FORMULA_TEMPLATE_ROW}:X{FORMULA_TEMPLATE_ROW}", value_render_option="FORMULA"
)[0]
# index 0-based: A=0 ... X=23
AUTO_COLS_IDX = {"I": 8, "M": 12, "N": 13, "P": 15, "Q": 16, "R": 17, "S": 18}


def formula_for_row(col_letter, target_row):
    template = template_formulas[AUTO_COLS_IDX[col_letter]]
    # แทนที่เลขแถวต้นแบบด้วยแถวเป้าหมาย เฉพาะที่ตามหลังตัวอักษรคอลัมน์ (A-Z) เท่านั้น
    pattern = re.compile(rf"([A-Z]{{1,2}}){FORMULA_TEMPLATE_ROW}(?!\d)")
    return pattern.sub(rf"\g<1>{target_row}", template)


# ==================== 6. เตรียม batch update (เขียนเฉพาะช่องที่จำเป็น + ต่อสูตร) ====================
batch_data = []
newly_synced = []

for i, t in enumerate(new_trades):
    row = next_row + i

    # ช่องกรอกเอง: A-H
    batch_data.append(
        {
            "range": f"A{row}:H{row}",
            "values": [[t["date"], t["pair"], t["type"], t["direction"], "", t["entry"], t["sl"], t["tp"]]],
        }
    )
    # ช่องกรอกเอง: J-L (ข้าม I เพราะเป็นสูตร)
    batch_data.append(
        {
            "range": f"J{row}:L{row}",
            "values": [[t["lot"], t["contract_size"], t["exit"]]],
        }
    )
    # ต่อสูตร auto ให้ครบทุกแถวใหม่ (กันกรณีเกินแถว 503 ที่สูตรหมด)
    batch_data.append({"range": f"I{row}", "values": [[formula_for_row("I", row)]]})
    batch_data.append(
        {
            "range": f"M{row}:N{row}",
            "values": [[formula_for_row("M", row), formula_for_row("N", row)]],
        }
    )
    batch_data.append(
        {
            "range": f"P{row}:S{row}",
            "values": [
                [
                    formula_for_row("P", row),
                    formula_for_row("Q", row),
                    formula_for_row("R", row),
                    formula_for_row("S", row),
                ]
            ],
        }
    )
    newly_synced.append(t["ticket"])

sheet.batch_update(batch_data, value_input_option="USER_ENTERED")

# บันทึก ticket ที่เพิ่ง sync ไว้กันซ้ำรอบหน้า
sync_log.append_rows([[tk] for tk in newly_synced], value_input_option="USER_ENTERED")

print(f"บันทึกสำเร็จทั้งหมด {len(new_trades)} รายการลง Google Sheet! (แถว {next_row} ถึง {next_row + len(new_trades) - 1})")

mt5.shutdown()