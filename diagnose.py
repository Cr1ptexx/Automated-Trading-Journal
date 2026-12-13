from datetime import datetime, timedelta

import MetaTrader5 as mt5
import pandas as pd

if not mt5.initialize():
    print("MT5 Initialize failed:", mt5.last_error())
    quit()

acc = mt5.account_info()
print(f"เชื่อมต่อ MT5 สำเร็จ: พอร์ต {acc.login}")
print("Margin mode:", acc.margin_mode)  # 0=netting, 2=hedging (ตัวเลขอาจต่างกันตาม build)

utc_from = datetime.now() - timedelta(hours=18)
utc_to = datetime.now()

deals = mt5.history_deals_get(utc_from, utc_to)
if deals is None or len(deals) == 0:
    print("ไม่พบประวัติ Deals ในช่วงนี้")
    mt5.shutdown()
    quit()

df = pd.DataFrame(list(deals), columns=deals[0]._asdict().keys())
df = df[df["symbol"] != ""].copy()

# ชื่อ entry type ให้อ่านง่าย
entry_names = {0: "IN (เปิด)", 1: "OUT (ปิด)", 2: "INOUT", 3: "OUT_BY (หักล้าง/netting)"}
df["entry_name"] = df["entry"].map(entry_names)

type_names = {0: "BUY", 1: "SELL", 2: "BALANCE", 6: "IN/OUT other"}
df["type_name"] = df["type"].map(lambda x: type_names.get(x, f"other({x})"))

print("\n=== รายละเอียด deals ทั้งหมดในช่วง 2 ชม.ล่าสุด ===")
print(
    df[["ticket", "position_id", "time", "symbol", "type_name", "entry", "entry_name", "volume", "price"]]
    .sort_values("time")
    .to_string(index=False)
)

print("\n=== สรุปต่อ position_id ===")
for pos_id, group in df.groupby("position_id"):
    entries = group["entry"].tolist()
    print(f"position_id={pos_id}: entries={entries} (จำนวนดีล={len(group)})")

mt5.shutdown()