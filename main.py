from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import sqlite3
import os
import shutil
import json
from datetime import datetime
from typing import List, Optional
import pandas as pd
from PIL import Image, ImageEnhance, ImageOps

app = FastAPI(title="शिव झेरॉक्स अँड डिजिटल मल्टी सर्व्हिस - Smart Business Kiosk")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOAD_DIR = "uploaded_files"
REPORT_DIR = "reports"
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(REPORT_DIR, exist_ok=True)

app.mount("/files", StaticFiles(directory=UPLOAD_DIR), name="files")
app.mount("/reports_download", StaticFiles(directory=REPORT_DIR), name="reports_download")

@app.get("/ping")
def ping():
    return {"status": "alive", "time": datetime.now().strftime("%d-%m-%Y %H:%M")}

@app.get("/")
@app.get("/customer.html")
def serve_customer():
    return FileResponse("customer.html", headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

@app.get("/owner.html")
def serve_owner():
    return FileResponse("owner.html", headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

@app.get("/logo.png")
def serve_logo():
    if os.path.exists("logo.png"):
        return FileResponse("logo.png")
    raise HTTPException(status_code=404, detail="Logo not found")

def init_db():
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS print_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token_no TEXT,
            customer_name TEXT,
            file_names TEXT,
            print_type TEXT,
            print_side TEXT,
            pages_info TEXT,
            total_pages INTEGER,
            amount REAL,
            paid_amount REAL,
            due_amount REAL,
            payment_mode TEXT,
            status TEXT,
            order_time TEXT,
            is_deleted INTEGER DEFAULT 0
        )
    """)
    try:
        cursor.execute("ALTER TABLE print_orders ADD COLUMN is_deleted INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS customer_udhari (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_name TEXT,
            service_desc TEXT,
            total_amount REAL,
            paid_amount REAL,
            due_amount REAL,
            entry_date TEXT,
            status TEXT,
            is_deleted INTEGER DEFAULT 0
        )
    """)
    try:
        cursor.execute("ALTER TABLE customer_udhari ADD COLUMN is_deleted INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS shop_rates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            service_name TEXT UNIQUE,
            rate REAL
        )
    """)
    default_rates = [
        ("bw_single", 2.0),
        ("bw_double", 3.5),
        ("color_single", 10.0),
        ("color_double", 18.0),
        ("photo_print", 10.0),
        ("a3_multiplier", 2.0)
    ]
    for name, r in default_rates:
        cursor.execute("INSERT OR IGNORE INTO shop_rates (service_name, rate) VALUES (?, ?)", (name, r))

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS gov_schemes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            url TEXT,
            description TEXT
        )
    """)
    cursor.execute("SELECT COUNT(*) FROM gov_schemes")
    if cursor.fetchone()[0] == 0:
        default_schemes = [
            ("MahaDBT पोर्टल", "https://mahadbt.maharashtra.gov.in/", "शेतकरी व विद्यार्थी शिष्यवृत्ती व विविध अनुदान योजना"),
            ("MahaSARTHI (सारथी)", "https://mahasarthi.maharashtra.gov.in/", "छत्रपती शाहू महाराज संशोधन, प्रशिक्षण व मानव विकास संस्था योजना"),
            ("आपले सरकार सेवा केंद्र", "https://aaplesarkar.mahaonline.gov.in/", "जात, उत्पन्न, रहिवासी दाखला व सर्व शासकीय प्रमाणपत्रे"),
            ("AgriStack फार्मर आयडी पोर्टल", "https://mhfr.agristack.gov.in/", "शेतकरी ओळखपत्र (Farmer ID) नोंदणी व तपासणी")
        ]
        cursor.executemany("INSERT INTO gov_schemes (title, url, description) VALUES (?, ?, ?)", default_schemes)

    conn.commit()
    conn.close()

init_db()

@app.get("/get-rates")
def get_rates():
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    cursor.execute("SELECT service_name, rate FROM shop_rates")
    rates = {row[0]: row[1] for row in cursor.fetchall()}
    conn.close()
    return rates

@app.post("/update-rate/{service_name}/{new_rate}")
def update_rate(service_name: str, new_rate: float):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    cursor.execute("INSERT OR REPLACE INTO shop_rates (service_name, rate) VALUES (?, ?)", (service_name, new_rate))
    conn.commit()
    conn.close()
    return {"status": "success"}

def enhance_image_for_xerox(input_path, output_path, print_type="B/W"):
    try:
        img = Image.open(input_path)
        img = ImageOps.exif_transpose(img)
        if img.format in ["JPEG", "PNG", "JPG", "BMP", "WEBP"]:
            if print_type == "B/W":
                img = img.convert("L")
                img = ImageEnhance.Contrast(img).enhance(1.8)
                img = ImageEnhance.Sharpness(img).enhance(2.0)
                img = ImageOps.autocontrast(img, cutoff=2)
            else:
                if img.mode in ("RGBA", "P"):
                    img = img.convert("RGB")
                img = ImageEnhance.Contrast(img).enhance(1.15)
                img = ImageEnhance.Sharpness(img).enhance(1.5)
            img.save(output_path, quality=95)
        else:
            shutil.copy(input_path, output_path)
    except Exception as e:
        print("Image enhancement note:", e)
        shutil.copy(input_path, output_path)

@app.post("/upload-order")
async def upload_order(
    customer_name: str = Form(...),
    print_type: str = Form(...),
    print_side: str = Form(...),
    pages_info: str = Form(...),
    total_pages: int = Form(...),
    amount: float = Form(...),
    paid_amount: float = Form(0.0),
    payment_mode: str = Form(...),
    file_settings_json: Optional[str] = Form("[]"),
    files: List[UploadFile] = File(...)
):
    try:
        saved_filenames = []
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        try:
            settings_list = json.loads(file_settings_json)
        except Exception:
            settings_list = []

        for idx, file in enumerate(files):
            raw_name = f"raw_{timestamp}_{idx}_{file.filename}"
            raw_path = os.path.join(UPLOAD_DIR, raw_name)

            with open(raw_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)

            clean_name = f"clean_{timestamp}_{idx}_{file.filename}"
            clean_path = os.path.join(UPLOAD_DIR, clean_name)

            f_type = settings_list[idx].get("print_type", print_type) if idx < len(settings_list) else print_type
            enhance_image_for_xerox(raw_path, clean_path, f_type)
            saved_filenames.append(clean_name)

        files_str = ",".join(saved_filenames)
        actual_paid = paid_amount if payment_mode == "UPI" else 0.0
        due_amount = max(0.0, amount - actual_paid)
        status = "Completed" if due_amount == 0 else "Due"

        conn = sqlite3.connect("shiv_xerox_smart.db")
        cursor = conn.cursor()

        cursor.execute("SELECT COALESCE(MAX(id), 0) FROM print_orders")
        next_num = cursor.fetchone()[0] + 101
        token_no = f"SHIV-{next_num}"
        current_time = datetime.now().strftime("%d-%m-%Y %H:%M")

        cursor.execute("""
            INSERT INTO print_orders (token_no, customer_name, file_names, print_type, print_side, pages_info, total_pages, amount, paid_amount, due_amount, payment_mode, status, order_time, is_deleted)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        """, (token_no, customer_name, files_str, print_type, print_side, pages_info, total_pages, amount, actual_paid, due_amount, payment_mode, status, current_time))

        conn.commit()
        conn.close()

        return {"status": "success", "token_no": token_no}
    except Exception as e:
        print("CRITICAL ERROR:", str(e))
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/owner-orders")
def get_orders():
    conn = sqlite3.connect("shiv_xerox_smart.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM print_orders WHERE is_deleted = 0 ORDER BY id DESC")
    orders = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT * FROM customer_udhari WHERE is_deleted = 0 ORDER BY id DESC")
    udhari = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT SUM(paid_amount) FROM print_orders WHERE status = 'Completed' AND is_deleted = 0")
    total_income = cursor.fetchone()[0] or 0.0

    cursor.execute("SELECT SUM(paid_amount) FROM customer_udhari WHERE is_deleted = 0")
    udhari_paid = cursor.fetchone()[0] or 0.0

    cursor.execute("SELECT SUM(paid_amount) FROM print_orders WHERE payment_mode = 'Cash' AND status = 'Completed' AND is_deleted = 0")
    total_cash = cursor.fetchone()[0] or 0.0

    cursor.execute("SELECT SUM(paid_amount) FROM print_orders WHERE payment_mode = 'UPI' AND status = 'Completed' AND is_deleted = 0")
    total_online = cursor.fetchone()[0] or 0.0

    cursor.execute("SELECT SUM(due_amount) FROM print_orders WHERE status = 'Due' AND is_deleted = 0")
    print_due = cursor.fetchone()[0] or 0.0

    cursor.execute("SELECT SUM(due_amount) FROM customer_udhari WHERE is_deleted = 0")
    udhari_due = cursor.fetchone()[0] or 0.0

    conn.close()
    return {
        "total_income": total_income + udhari_paid,
        "total_cash": total_cash,
        "total_online": total_online,
        "total_due": print_due + udhari_due,
        "orders": orders,
        "udhari": udhari
    }

@app.get("/download-excel-report")
def download_excel_report():
    conn = sqlite3.connect("shiv_xerox_smart.db")
    df = pd.read_sql_query("SELECT token_no, customer_name, print_type, total_pages, amount, paid_amount, due_amount, payment_mode, status, order_time FROM print_orders WHERE is_deleted = 0", conn)
    conn.close()

    file_path = os.path.join(REPORT_DIR, "Shiv_Xerox_Report.xlsx")
    df.to_excel(file_path, index=False)
    return FileResponse(file_path, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', filename="Shiv_Xerox_Report.xlsx")

@app.post("/update-status/{order_id}/{new_status}")
def update_status(order_id: int, new_status: str):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()

    if new_status == 'Completed':
        cursor.execute("UPDATE print_orders SET status = ?, paid_amount = amount, due_amount = 0.0 WHERE id = ?", (new_status, order_id))
    elif new_status == 'Due':
        cursor.execute("UPDATE print_orders SET status = ?, paid_amount = 0.0, due_amount = amount WHERE id = ?", (new_status, order_id))
    else:
        cursor.execute("UPDATE print_orders SET status = ?, paid_amount = 0.0, due_amount = 0.0 WHERE id = ?", (new_status, order_id))

    conn.commit()
    conn.close()
    return {"status": "success"}

@app.post("/add-udhari")
def add_udhari(
    customer_name: str = Form(...),
    service_desc: str = Form(...),
    total_amount: float = Form(...),
    paid_amount: float = Form(...),
    entry_date: Optional[str] = Form(None)
):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    due_amount = max(0.0, total_amount - paid_amount)
    status = "Due" if due_amount > 0 else "Completed"
    if not entry_date:
        entry_date = datetime.now().strftime("%d-%m-%Y %H:%M")

    cursor.execute("""
        INSERT INTO customer_udhari (customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date, status, is_deleted)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0)
    """, (customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date, status))

    conn.commit()
    conn.close()
    return {"status": "success"}

@app.post("/edit-udhari/{udhari_id}")
def edit_udhari(
    udhari_id: int,
    customer_name: str = Form(...),
    service_desc: str = Form(...),
    total_amount: float = Form(...),
    paid_amount: float = Form(...),
    entry_date: str = Form(...)
):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    due_amount = max(0.0, total_amount - paid_amount)
    status = "Due" if due_amount > 0 else "Completed"

    cursor.execute("""
        UPDATE customer_udhari 
        SET customer_name = ?, service_desc = ?, total_amount = ?, paid_amount = ?, due_amount = ?, entry_date = ?, status = ?
        WHERE id = ?
    """, (customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date, status, udhari_id))

    conn.commit()
    conn.close()
    return {"status": "edited"}

@app.delete("/delete-order/{order_id}")
def delete_order(order_id: int):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE print_orders SET is_deleted = 1 WHERE id = ?", (order_id,))
    conn.commit()
    conn.close()
    return {"status": "moved_to_recycle_bin"}

@app.delete("/delete-udhari/{udhari_id}")
def delete_udhari(udhari_id: int):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE customer_udhari SET is_deleted = 1 WHERE id = ?", (udhari_id,))
    conn.commit()
    conn.close()
    return {"status": "moved_to_recycle_bin"}

@app.get("/recycle-bin")
def get_recycle_bin():
    conn = sqlite3.connect("shiv_xerox_smart.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM print_orders WHERE is_deleted = 1 ORDER BY id DESC")
    orders = [dict(row) for row in cursor.fetchall()]
    cursor.execute("SELECT * FROM customer_udhari WHERE is_deleted = 1 ORDER BY id DESC")
    udhari = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return {"orders": orders, "udhari": udhari}

@app.post("/restore-item/{item_type}/{item_id}")
def restore_item(item_type: str, item_id: int):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    if item_type == "order":
        cursor.execute("UPDATE print_orders SET is_deleted = 0 WHERE id = ?", (item_id,))
    elif item_type == "udhari":
        cursor.execute("UPDATE customer_udhari SET is_deleted = 0 WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return {"status": "restored"}

@app.delete("/permanent-delete/{item_type}/{item_id}")
def permanent_delete_item(item_type: str, item_id: int):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    if item_type == "order":
        cursor.execute("DELETE FROM print_orders WHERE id = ?", (item_id,))
    elif item_type == "udhari":
        cursor.execute("DELETE FROM customer_udhari WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return {"status": "permanently_deleted"}

@app.get("/schemes")
def get_schemes():
    conn = sqlite3.connect("shiv_xerox_smart.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM gov_schemes ORDER BY id DESC")
    items = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return items

@app.post("/add-scheme")
def add_scheme(title: str = Form(...), url: str = Form(...), description: str = Form(...)):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    cursor.execute("INSERT INTO gov_schemes (title, url, description) VALUES (?, ?, ?)", (title, url, description))
    conn.commit()
    conn.close()
    return {"status": "added"}

@app.post("/edit-scheme/{scheme_id}")
def edit_scheme(scheme_id: int, title: str = Form(...), url: str = Form(...), description: str = Form(...)):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE gov_schemes SET title = ?, url = ?, description = ? WHERE id = ?", (title, url, description, scheme_id))
    conn.commit()
    conn.close()
    return {"status": "updated"}

@app.delete("/delete-scheme/{scheme_id}")
def delete_scheme(scheme_id: int):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    cursor.execute("DELETE FROM gov_schemes WHERE id = ?", (scheme_id,))
    conn.commit()
    conn.close()
    return {"status": "deleted"}