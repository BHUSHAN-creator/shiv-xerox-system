from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from typing import List, Optional
import sqlite3
import os
import shutil
from datetime import datetime
from PIL import Image, ImageEnhance, ImageOps
import io
import csv

app = FastAPI()

# CORS सेटअप जेणेकरून सर्व डिव्हाइसवरून कनेक्शन फास्ट राहील
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOAD_DIR = "uploaded_files"
os.makedirs(UPLOAD_DIR, exist_ok=True)
DB_NAME = "shiv_xerox.db"

def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    cursor = conn.cursor()
    
    # 1. Orders टेबल (is_deleted कॉलमसह Recycle Bin साठी)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token_no TEXT,
            customer_name TEXT,
            file_names TEXT,
            print_type TEXT,
            pages_info TEXT,
            amount REAL,
            paid_amount REAL,
            due_amount REAL,
            payment_mode TEXT,
            status TEXT DEFAULT 'Completed',
            order_time TEXT,
            is_deleted INTEGER DEFAULT 0
        )
    """)
    
    # जुन्या डेटाबेसमध्ये is_deleted कॉलम नसेल तर ऍड करणे
    try:
        cursor.execute("ALTER TABLE orders ADD COLUMN is_deleted INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass

    # 2. KhataBook (उधारी) टेबल (is_deleted कॉलमसह Recycle Bin साठी)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS udhari (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_name TEXT,
            service_desc TEXT,
            total_amount REAL,
            paid_amount REAL,
            due_amount REAL,
            entry_date TEXT,
            is_deleted INTEGER DEFAULT 0
        )
    """)
    try:
        cursor.execute("ALTER TABLE udhari ADD COLUMN is_deleted INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass

    # 3. Rates टेबल
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS rates (
            service_name TEXT PRIMARY KEY,
            rate REAL
        )
    """)
    default_rates = [
        ("bw_single", 2.0),
        ("bw_double", 3.0),
        ("color_single", 10.0),
        ("color_double", 15.0)
    ]
    for s_name, r_val in default_rates:
        cursor.execute("INSERT OR IGNORE INTO rates (service_name, rate) VALUES (?, ?)", (s_name, r_val))

    # 4. सरकारी योजना (CSC Schemes) टेबल
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS schemes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            url TEXT,
            description TEXT
        )
    """)
    cursor.execute("SELECT COUNT(*) FROM schemes")
    if cursor.fetchone()[0] == 0:
        default_schemes = [
            ("MahaDBT पोर्टल", "https://mahadbt.maharashtra.gov.in/", "शेतकरी व विद्यार्थी शिष्यवृत्ती व विविध अनुदान योजना"),
            ("MahaSARTHI (सारथी)", "https://mahasarthi.maharashtra.gov.in/", "छत्रपती शाहू महाराज संशोधन, प्रशिक्षण व मानव विकास संस्था योजना"),
            ("आपले सरकार सेवा केंद्र", "https://aaplesarkar.mahaonline.gov.in/", "जात, उत्पन्न, रहिवासी दाखला व सर्व शासकीय प्रमाणपत्रे")
        ]
        cursor.executemany("INSERT INTO schemes (title, url, description) VALUES (?, ?, ?)", default_schemes)

    conn.commit()
    conn.close()

init_db()

# ---------------------------------------------------------
# 1. सुपरफास्ट Wake-up Ping & Static Files (HTML / Logo)
# ---------------------------------------------------------
@app.get("/ping")
def ping():
    return {"status": "alive", "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

@app.get("/")
def serve_home():
    if os.path.exists("customer.html"):
        return FileResponse("customer.html")
    return {"message": "Shiv Xerox & Digital Multi Service API Running"}

@app.get("/customer.html")
def serve_customer():
    return FileResponse("customer.html")

@app.get("/owner.html")
def serve_owner():
    return FileResponse("owner.html")

@app.get("/logo.png")
def serve_logo():
    if os.path.exists("logo.png"):
        return FileResponse("logo.png")
    raise HTTPException(status_code=404, detail="Logo not found")

# ---------------------------------------------------------
# 2. Image Enhancement (Auto HD Clear & Aadhaar Merge Support)
# ---------------------------------------------------------
def enhance_document_image(image_bytes: bytes) -> bytes:
    img = Image.open(io.BytesIO(image_bytes))
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")
    enhancer_sharp = ImageEnhance.Sharpness(img)
    img = enhancer_sharp.enhance(1.5)
    enhancer_contrast = ImageEnhance.Contrast(img)
    img = enhancer_contrast.enhance(1.2)
    output = io.BytesIO()
    img.save(output, format="JPEG", quality=92)
    return output.getvalue()

@app.post("/upload-order")
async def upload_order(
    customer_name: str = Form(...),
    print_type: str = Form(...),
    sides: str = Form(...),
    paper_size: str = Form(...),
    copies: int = Form(...),
    total_pages: int = Form(...),
    amount: float = Form(...),
    paid_amount: float = Form(...),
    payment_mode: str = Form(...),
    files: List[UploadFile] = File(...)
):
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT COUNT(*) FROM orders")
    count = cursor.fetchone()[0] + 101
    token_no = f"SHIV-{count}"
    
    saved_files = []
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    for idx, file in enumerate(files):
        ext = os.path.splitext(file.filename)[1].lower()
        clean_filename = f"{token_no}_{timestamp}_{idx+1}{ext}"
        file_path = os.path.join(UPLOAD_DIR, clean_filename)
        content = await file.read()
        
        if ext in [".jpg", ".jpeg", ".png", ".webp"]:
            try:
                enhanced_bytes = enhance_document_image(content)
                clean_filename = f"{token_no}_{timestamp}_{idx+1}.jpg"
                file_path = os.path.join(UPLOAD_DIR, clean_filename)
                with open(file_path, "wb") as f:
                    f.write(enhanced_bytes)
            except Exception:
                with open(file_path, "wb") as f:
                    f.write(content)
        else:
            with open(file_path, "wb") as f:
                f.write(content)
                
        saved_files.append(clean_filename)
        
    due_amount = max(0.0, amount - paid_amount)
    status = "Completed" if due_amount == 0 else "Due"
    pages_info = f"{sides} | {paper_size} | {copies} कॉपी ({total_pages} पाने)"
    order_time = datetime.now().strftime("%Y-%m-%d %H:%M")
    
    cursor.execute("""
        INSERT INTO orders (token_no, customer_name, file_names, print_type, pages_info, amount, paid_amount, due_amount, payment_mode, status, order_time, is_deleted)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
    """, (token_no, customer_name, ",".join(saved_files), print_type, pages_info, amount, paid_amount, due_amount, payment_mode, status, order_time))
    
    conn.commit()
    conn.close()
    
    return {"status": "success", "token_no": token_no, "files": saved_files}

@app.get("/files/{filename}")
def get_uploaded_file(filename: str):
    file_path = os.path.join(UPLOAD_DIR, filename)
    if os.path.exists(file_path):
        return FileResponse(file_path)
    raise HTTPException(status_code=404, detail="File not found")

# ---------------------------------------------------------
# 3. Owner Orders & Dashboard Data (Active + Recycle Bin)
# ---------------------------------------------------------
@app.get("/owner-orders")
def get_owner_orders():
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM orders WHERE is_deleted = 0 ORDER BY id DESC")
    orders = [dict(row) for row in cursor.fetchall()]
    
    cursor.execute("SELECT * FROM udhari WHERE is_deleted = 0 ORDER BY id DESC")
    udhari = [dict(row) for row in cursor.fetchall()]
    
    total_income = sum(o["paid_amount"] for o in orders if o["status"] != "Cancelled") + sum(u["paid_amount"] for u in udhari)
    total_cash = sum(o["paid_amount"] for o in orders if o["payment_mode"] == "Cash" and o["status"] != "Cancelled")
    total_online = sum(o["paid_amount"] for o in orders if o["payment_mode"] != "Cash" and o["status"] != "Cancelled")
    total_due = sum(o["due_amount"] for o in orders if o["status"] != "Cancelled") + sum(u["due_amount"] for u in udhari)
    
    conn.close()
    return {
        "total_income": total_income,
        "total_cash": total_cash,
        "total_online": total_online,
        "total_due": total_due,
        "orders": orders,
        "udhari": udhari
    }

@app.post("/update-status/{order_id}/{new_status}")
def update_order_status(order_id: int, new_status: str):
    conn = get_db()
    cursor = conn.cursor()
    if new_status == "Completed":
        cursor.execute("UPDATE orders SET status = ?, paid_amount = amount, due_amount = 0 WHERE id = ?", (new_status, order_id))
    else:
        cursor.execute("UPDATE orders SET status = ? WHERE id = ?", (new_status, order_id))
    conn.commit()
    conn.close()
    return {"status": "updated"}

# Soft Delete Order -> Moves to Recycle Bin
@app.delete("/delete-order/{order_id}")
def soft_delete_order(order_id: int):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE orders SET is_deleted = 1 WHERE id = ?", (order_id,))
    conn.commit()
    conn.close()
    return {"status": "moved_to_recycle_bin"}

# ---------------------------------------------------------
# 4. KhataBook Full CRUD (Add, Full Edit, Soft Delete)
# ---------------------------------------------------------
@app.post("/add-udhari")
def add_udhari(
    customer_name: str = Form(...),
    service_desc: str = Form(...),
    total_amount: float = Form(...),
    paid_amount: float = Form(...),
    entry_date: Optional[str] = Form(None)
):
    conn = get_db()
    cursor = conn.cursor()
    due_amount = max(0.0, total_amount - paid_amount)
    if not entry_date:
        entry_date = datetime.now().strftime("%Y-%m-%d")
    cursor.execute("""
        INSERT INTO udhari (customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date, is_deleted)
        VALUES (?, ?, ?, ?, ?, ?, 0)
    """, (customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date))
    conn.commit()
    conn.close()
    return {"status": "added"}

@app.post("/edit-udhari/{udhari_id}")
def edit_udhari(
    udhari_id: int,
    customer_name: str = Form(...),
    service_desc: str = Form(...),
    total_amount: float = Form(...),
    paid_amount: float = Form(...),
    entry_date: str = Form(...)
):
    conn = get_db()
    cursor = conn.cursor()
    due_amount = max(0.0, total_amount - paid_amount)
    cursor.execute("""
        UPDATE udhari 
        SET customer_name = ?, service_desc = ?, total_amount = ?, paid_amount = ?, due_amount = ?, entry_date = ?
        WHERE id = ?
    """, (customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date, udhari_id))
    conn.commit()
    conn.close()
    return {"status": "edited"}

@app.delete("/delete-udhari/{udhari_id}")
def soft_delete_udhari(udhari_id: int):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE udhari SET is_deleted = 1 WHERE id = ?", (udhari_id,))
    conn.commit()
    conn.close()
    return {"status": "moved_to_recycle_bin"}

# ---------------------------------------------------------
# 5. Recycle Bin APIs (View, Restore, Permanent Delete)
# ---------------------------------------------------------
@app.get("/recycle-bin")
def get_recycle_bin():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE is_deleted = 1 ORDER BY id DESC")
    deleted_orders = [dict(row) for row in cursor.fetchall()]
    cursor.execute("SELECT * FROM udhari WHERE is_deleted = 1 ORDER BY id DESC")
    deleted_udhari = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return {"orders": deleted_orders, "udhari": deleted_udhari}

@app.post("/restore-item/{item_type}/{item_id}")
def restore_item(item_type: str, item_id: int):
    conn = get_db()
    cursor = conn.cursor()
    if item_type == "order":
        cursor.execute("UPDATE orders SET is_deleted = 0 WHERE id = ?", (item_id,))
    elif item_type == "udhari":
        cursor.execute("UPDATE udhari SET is_deleted = 0 WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return {"status": "restored"}

@app.delete("/permanent-delete/{item_type}/{item_id}")
def permanent_delete_item(item_type: str, item_id: int):
    conn = get_db()
    cursor = conn.cursor()
    if item_type == "order":
        cursor.execute("DELETE FROM orders WHERE id = ?", (item_id,))
    elif item_type == "udhari":
        cursor.execute("DELETE FROM udhari WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return {"status": "permanently_deleted"}

# ---------------------------------------------------------
# 6. सरकारी योजना (CSC Schemes Full CRUD)
# ---------------------------------------------------------
@app.get("/schemes")
def get_schemes():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM schemes ORDER BY id DESC")
    items = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return items

@app.post("/add-scheme")
def add_scheme(title: str = Form(...), url: str = Form(...), description: str = Form(...)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO schemes (title, url, description) VALUES (?, ?, ?)", (title, url, description))
    conn.commit()
    conn.close()
    return {"status": "added"}

@app.post("/edit-scheme/{scheme_id}")
def edit_scheme(scheme_id: int, title: str = Form(...), url: str = Form(...), description: str = Form(...)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE schemes SET title = ?, url = ?, description = ? WHERE id = ?", (title, url, description, scheme_id))
    conn.commit()
    conn.close()
    return {"status": "updated"}

@app.delete("/delete-scheme/{scheme_id}")
def delete_scheme(scheme_id: int):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM schemes WHERE id = ?", (scheme_id,))
    conn.commit()
    conn.close()
    return {"status": "deleted"}

# ---------------------------------------------------------
# 7. Rates & Excel Report
# ---------------------------------------------------------
@app.get("/get-rates")
def get_rates():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM rates")
    rates = {row["service_name"]: row["rate"] for row in cursor.fetchall()}
    conn.close()
    return rates

@app.post("/update-rate/{service_name}/{new_rate}")
def update_rate(service_name: str, new_rate: float):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE rates SET rate = ? WHERE service_name = ?", (new_rate, service_name))
    conn.commit()
    conn.close()
    return {"status": "updated"}

@app.get("/download-excel-report")
def download_excel_report():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE is_deleted = 0 ORDER BY id DESC")
    orders = cursor.fetchall()
    conn.close()
    
    report_path = "shiv_xerox_report.csv"
    with open(report_path, mode="w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["Token No", "Customer Name", "Print Type", "Details", "Total Amount", "Paid Amount", "Due Amount", "Payment Mode", "Status", "Date & Time"])
        for o in orders:
            writer.writerow([o["token_no"], o["customer_name"], o["print_type"], o["pages_info"], o["amount"], o["paid_amount"], o["due_amount"], o["payment_mode"], o["status"], o["order_time"]])
            
    return FileResponse(report_path, filename="Shiv_Xerox_Report.csv", media_type="text/csv")