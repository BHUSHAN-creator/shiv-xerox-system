from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import sqlite3
import os
import shutil
from datetime import datetime
from typing import List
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

@app.get("/")
@app.get("/customer.html")
def serve_customer():
    return FileResponse("customer.html")

@app.get("/owner.html")
def serve_owner():
    return FileResponse("owner.html")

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
            order_time TEXT
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS customer_udhari (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_name TEXT,
            service_desc TEXT,
            total_amount REAL,
            paid_amount REAL,
            due_amount REAL,
            entry_date TEXT,
            status TEXT
        )
    """)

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
        ("color_double", 18.0)
    ]
    for name, r in default_rates:
        cursor.execute("INSERT OR IGNORE INTO shop_rates (service_name, rate) VALUES (?, ?)", (name, r))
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
    cursor.execute("UPDATE shop_rates SET rate = ? WHERE service_name = ?", (new_rate, service_name))
    conn.commit()
    conn.close()
    return {"status": "success"}

def enhance_image_for_xerox(input_path, output_path):
    try:
        img = Image.open(input_path)
        if img.format in ["JPEG", "PNG", "JPG", "BMP", "WEBP"]:
            img = img.convert("L")
            enhancer_contrast = ImageEnhance.Contrast(img)
            img = enhancer_contrast.enhance(2.0)
            enhancer_sharpness = ImageEnhance.Sharpness(img)
            img = enhancer_sharpness.enhance(2.5)
            img = ImageOps.autocontrast(img, cutoff=2)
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
    files: List[UploadFile] = File(...)
):
    try:
        saved_filenames = []
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        for file in files:
            raw_name = f"raw_{timestamp}_{file.filename}"
            raw_path = os.path.join(UPLOAD_DIR, raw_name)
            
            with open(raw_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
            
            clean_name = f"clean_{timestamp}_{file.filename}"
            clean_path = os.path.join(UPLOAD_DIR, clean_name)
            
            enhance_image_for_xerox(raw_path, clean_path)
            saved_filenames.append(clean_name)
            
            try:
                os.startfile(clean_path, "print")
            except Exception as print_err:
                print(f"Auto-print note: {print_err}")

        files_str = ",".join(saved_filenames)
        actual_paid = amount
        due_amount = 0.0
        status = "Completed"

        conn = sqlite3.connect("shiv_xerox_smart.db")
        cursor = conn.cursor()
        
        cursor.execute("SELECT COUNT(*) FROM print_orders")
        count = cursor.fetchone()[0] + 101
        token_no = f"SHIV-{count}"
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M")

        cursor.execute("""
            INSERT INTO print_orders (token_no, customer_name, file_names, print_type, print_side, pages_info, total_pages, amount, paid_amount, due_amount, payment_mode, status, order_time)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
    
    cursor.execute("SELECT * FROM print_orders ORDER BY id DESC")
    orders = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT * FROM customer_udhari ORDER BY id DESC")
    udhari = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT SUM(paid_amount) FROM print_orders WHERE status = 'Completed'")
    total_income = cursor.fetchone()[0] or 0.0

    cursor.execute("SELECT SUM(paid_amount) FROM print_orders WHERE payment_mode = 'Cash' AND status = 'Completed'")
    total_cash = cursor.fetchone()[0] or 0.0

    cursor.execute("SELECT SUM(paid_amount) FROM print_orders WHERE payment_mode = 'UPI' AND status = 'Completed'")
    total_online = cursor.fetchone()[0] or 0.0

    cursor.execute("SELECT SUM(due_amount) FROM print_orders WHERE status = 'Due'")
    print_due = cursor.fetchone()[0] or 0.0

    cursor.execute("SELECT SUM(due_amount) FROM customer_udhari WHERE status = 'Due'")
    udhari_due = cursor.fetchone()[0] or 0.0

    conn.close()
    return {
        "total_income": total_income,
        "total_cash": total_cash,
        "total_online": total_online,
        "total_due": print_due + udhari_due,
        "orders": orders,
        "udhari": udhari
    }

@app.get("/download-excel-report")
def download_excel_report():
    conn = sqlite3.connect("shiv_xerox_smart.db")
    df = pd.read_sql_query("SELECT token_no, customer_name, print_type, total_pages, amount, paid_amount, due_amount, payment_mode, status, order_time FROM print_orders", conn)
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
    paid_amount: float = Form(...)
):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    due_amount = total_amount - paid_amount
    status = "Due" if due_amount > 0 else "Completed"
    entry_date = datetime.now().strftime("%Y-%m-%d %H:%M")

    cursor.execute("""
        INSERT INTO customer_udhari (customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date, status)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date, status))
    
    conn.commit()
    conn.close()
    return {"status": "success"}

@app.delete("/delete-order/{order_id}")
def delete_order(order_id: int):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    cursor.execute("DELETE FROM print_orders WHERE id = ?", (order_id,))
    conn.commit()
    conn.close()
    return {"status": "deleted"}

@app.delete("/delete-udhari/{udhari_id}")
def delete_udhari(udhari_id: int):
    conn = sqlite3.connect("shiv_xerox_smart.db")
    cursor = conn.cursor()
    cursor.execute("DELETE FROM customer_udhari WHERE id = ?", (udhari_id,))
    conn.commit()
    conn.close()
    return {"status": "deleted"}