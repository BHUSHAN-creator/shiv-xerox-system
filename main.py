from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, Response
import sqlite3
import os
import shutil
import json
import threading
from datetime import datetime
from typing import List, Optional
import pandas as pd
from PIL import Image, ImageEnhance, ImageOps

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
    from psycopg2.pool import ThreadedConnectionPool
except ImportError:
    psycopg2 = None
    ThreadedConnectionPool = None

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
BACKUP_DIR = "auto_backups"
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(REPORT_DIR, exist_ok=True)
os.makedirs(BACKUP_DIR, exist_ok=True)

app.mount("/files", StaticFiles(directory=UPLOAD_DIR), name="files")
app.mount("/reports_download", StaticFiles(directory=REPORT_DIR), name="reports_download")


def normalize_pg_url(raw_url: str) -> str:
    if not raw_url:
        return ""
    if raw_url.startswith("postgres://"):
        raw_url = "postgresql://" + raw_url[len("postgres://") :]
    if "://" in raw_url and "@" in raw_url:
        scheme, rest = raw_url.split("://", 1)
        userinfo, hostpart = rest.rsplit("@", 1)
        if ":" in userinfo:
            user, pwd = userinfo.split(":", 1)
            pwd = pwd.replace("@", "%40")
            raw_url = f"{scheme}://{user}:{pwd}@{hostpart}"
    return raw_url


DATABASE_URL = normalize_pg_url(os.environ.get("DATABASE_URL", "").strip())
USE_PG = bool(DATABASE_URL and psycopg2 is not None)
PG_POOL = None


def get_pg_pool():
    global PG_POOL
    if USE_PG and PG_POOL is None and ThreadedConnectionPool is not None:
        PG_POOL = ThreadedConnectionPool(
            minconn=1,
            maxconn=10,
            dsn=DATABASE_URL,
            sslmode="require",
            connect_timeout=10,
        )
    return PG_POOL


class PooledConnection:
    def __init__(self, conn, pool=None):
        self._conn = conn
        self._pool = pool

    def cursor(self, *args, **kwargs):
        return self._conn.cursor(*args, **kwargs)

    def commit(self):
        return self._conn.commit()

    def rollback(self):
        return self._conn.rollback()

    def close(self):
        if self._pool is not None:
            try:
                self._pool.putconn(self._conn)
                return
            except Exception:
                pass
        self._conn.close()


def get_db():
    if USE_PG:
        pool = get_pg_pool()
        if pool is not None:
            try:
                conn = pool.getconn()
                if conn.closed:
                    pool.putconn(conn, close=True)
                    conn = pool.getconn()
                return PooledConnection(conn, pool)
            except Exception:
                pass
        return PooledConnection(psycopg2.connect(DATABASE_URL, sslmode="require"))
    conn = sqlite3.connect("shiv_xerox_smart.db")
    conn.row_factory = sqlite3.Row
    return conn


def q_sql(sql: str) -> str:
    return sql.replace("?", "%s") if USE_PG else sql


def _backup_worker():
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor) if USE_PG else conn.cursor()
        cur.execute("SELECT * FROM print_orders ORDER BY id DESC")
        orders = [dict(r) for r in cur.fetchall()]
        cur.execute("SELECT * FROM customer_udhari ORDER BY id DESC")
        udhari = [dict(r) for r in cur.fetchall()]
        cur.execute("SELECT * FROM shop_rates")
        rates = [dict(r) for r in cur.fetchall()]
        conn.close()

        snap = {
            "backup_time": datetime.now().strftime("%d-%m-%Y %H:%M:%S"),
            "print_orders": orders,
            "customer_udhari": udhari,
            "shop_rates": rates,
        }
        with open(os.path.join(BACKUP_DIR, "latest_full_backup.json"), "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print("Backup note:", e)


def save_auto_backup_snapshot(async_mode: bool = True):
    if async_mode:
        threading.Thread(target=_backup_worker, daemon=True).start()
    else:
        _backup_worker()


def init_db():
    conn = get_db()
    cursor = conn.cursor()

    if USE_PG:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS print_orders (
                id SERIAL PRIMARY KEY,
                token_no TEXT,
                customer_name TEXT,
                file_names TEXT,
                print_type TEXT,
                print_side TEXT,
                pages_info TEXT,
                total_pages INTEGER,
                amount DOUBLE PRECISION,
                paid_amount DOUBLE PRECISION,
                due_amount DOUBLE PRECISION,
                payment_mode TEXT,
                status TEXT,
                order_time TEXT,
                is_deleted INTEGER DEFAULT 0
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS customer_udhari (
                id SERIAL PRIMARY KEY,
                customer_name TEXT,
                service_desc TEXT,
                total_amount DOUBLE PRECISION,
                paid_amount DOUBLE PRECISION,
                due_amount DOUBLE PRECISION,
                entry_date TEXT,
                status TEXT,
                is_deleted INTEGER DEFAULT 0
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS shop_rates (
                id SERIAL PRIMARY KEY,
                service_name TEXT UNIQUE,
                rate DOUBLE PRECISION
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS gov_schemes (
                id SERIAL PRIMARY KEY,
                title TEXT,
                url TEXT,
                description TEXT
            )
        """)
    else:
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
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS gov_schemes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT,
                url TEXT,
                description TEXT
            )
        """)

    default_rates = [
        ("bw_single", 2.0),
        ("bw_double", 3.5),
        ("color_single", 10.0),
        ("color_double", 18.0),
        ("photo_print", 10.0),
        ("a3_multiplier", 2.0),
    ]
    for name, r in default_rates:
        if USE_PG:
            cursor.execute(
                "INSERT INTO shop_rates (service_name, rate) VALUES (%s, %s) ON CONFLICT (service_name) DO NOTHING",
                (name, r),
            )
        else:
            cursor.execute(
                "INSERT OR IGNORE INTO shop_rates (service_name, rate) VALUES (?, ?)",
                (name, r),
            )

    cursor.execute("SELECT COUNT(*) FROM gov_schemes")
    row_count = cursor.fetchone()[0]
    if row_count == 0:
        default_schemes = [
            ("MahaDBT पोर्टल", "https://mahadbt.maharashtra.gov.in/", "शेतकरी व विद्यार्थी शिष्यवृत्ती व विविध अनुदान योजना"),
            ("MahaSARTHI (सारथी)", "https://mahasarthi.maharashtra.gov.in/", "छत्रपती शाहू महाराज संशोधन, प्रशिक्षण व मानव विकास संस्था योजना"),
            ("आपले सरकार सेवा केंद्र", "https://aaplesarkar.mahaonline.gov.in/", "जात, उत्पन्न, रहिवासी दाखला व सर्व शासकीय प्रमाणपत्रे"),
            ("AgriStack फार्मर आयडी पोर्टल", "https://mhfr.agristack.gov.in/", "शेतकरी ओळखपत्र (Farmer ID) नोंदणी व तपासणी"),
        ]
        for t, u, d in default_schemes:
            cursor.execute(q_sql("INSERT INTO gov_schemes (title, url, description) VALUES (?, ?, ?)"), (t, u, d))

    conn.commit()
    conn.close()


try:
    init_db()
except Exception as e:
    print("Startup DB init warning:", e)


@app.get("/favicon.ico")
def serve_favicon():
    if os.path.exists("logo.png"):
        return FileResponse("logo.png")
    return Response(status_code=204)


@app.get("/ping")
def ping():
    return {
        "status": "alive",
        "db_mode": "Cloud PostgreSQL (Supabase Permanent)" if USE_PG else "Local SQLite",
        "time": datetime.now().strftime("%d-%m-%Y %H:%M"),
    }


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


@app.get("/backup-json")
def download_json_backup():
    save_auto_backup_snapshot(async_mode=False)
    path = os.path.join(BACKUP_DIR, "latest_full_backup.json")
    return FileResponse(path, media_type="application/json", filename=f"Shiv_Xerox_Backup_{datetime.now().strftime('%Y%m%d')}.json")


@app.post("/restore-json-backup")
async def restore_json_backup(file: UploadFile = File(...)):
    raw = await file.read()
    snap = json.loads(raw.decode("utf-8"))
    conn = get_db()
    cur = conn.cursor()
    for u in snap.get("customer_udhari", []):
        cur.execute(
            q_sql("INSERT INTO customer_udhari (customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date, status, is_deleted) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"),
            (
                u.get("customer_name", ""),
                u.get("service_desc", ""),
                float(u.get("total_amount", 0)),
                float(u.get("paid_amount", 0)),
                float(u.get("due_amount", 0)),
                u.get("entry_date", ""),
                u.get("status", "Due"),
                int(u.get("is_deleted", 0)),
            ),
        )
    for o in snap.get("print_orders", []):
        cur.execute(
            q_sql("INSERT INTO print_orders (token_no, customer_name, file_names, print_type, print_side, pages_info, total_pages, amount, paid_amount, due_amount, payment_mode, status, order_time, is_deleted) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"),
            (
                o.get("token_no", ""),
                o.get("customer_name", ""),
                o.get("file_names", ""),
                o.get("print_type", "B/W"),
                o.get("print_side", "Single Side"),
                o.get("pages_info", ""),
                int(o.get("total_pages", 1)),
                float(o.get("amount", 0)),
                float(o.get("paid_amount", 0)),
                float(o.get("due_amount", 0)),
                o.get("payment_mode", "Cash"),
                o.get("status", "Completed"),
                o.get("order_time", ""),
                int(o.get("is_deleted", 0)),
            ),
        )
    conn.commit()
    conn.close()
    save_auto_backup_snapshot(async_mode=True)
    return {"status": "restored_successfully"}


@app.get("/get-rates")
def get_rates():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT service_name, rate FROM shop_rates")
    rates = {row[0]: row[1] for row in cursor.fetchall()}
    conn.close()
    return rates


@app.post("/update-rate/{service_name}/{new_rate}")
def update_rate(service_name: str, new_rate: float):
    conn = get_db()
    cursor = conn.cursor()
    if USE_PG:
        cursor.execute(
            "INSERT INTO shop_rates (service_name, rate) VALUES (%s, %s) ON CONFLICT (service_name) DO UPDATE SET rate = EXCLUDED.rate",
            (service_name, new_rate),
        )
    else:
        cursor.execute(
            "INSERT OR REPLACE INTO shop_rates (service_name, rate) VALUES (?, ?)",
            (service_name, new_rate),
        )
    conn.commit()
    conn.close()
    save_auto_backup_snapshot(async_mode=True)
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
    files: List[UploadFile] = File(...),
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

        conn = get_db()
        cursor = conn.cursor()

        cursor.execute("SELECT COALESCE(MAX(id), 0) FROM print_orders")
        next_num = cursor.fetchone()[0] + 101
        token_no = f"SHIV-{next_num}"
        current_time = datetime.now().strftime("%d-%m-%Y %H:%M")

        cursor.execute(
            q_sql("""
                INSERT INTO print_orders (token_no, customer_name, file_names, print_type, print_side, pages_info, total_pages, amount, paid_amount, due_amount, payment_mode, status, order_time, is_deleted)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """),
            (token_no, customer_name, files_str, print_type, print_side, pages_info, total_pages, amount, actual_paid, due_amount, payment_mode, status, current_time),
        )

        conn.commit()
        conn.close()
        save_auto_backup_snapshot(async_mode=True)
        return {"status": "success", "token_no": token_no}
    except Exception as e:
        print("CRITICAL ERROR:", str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/owner-orders")
def get_orders():
    conn = get_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor) if USE_PG else conn.cursor()

    cursor.execute("SELECT * FROM print_orders WHERE is_deleted = 0 ORDER BY id DESC")
    orders = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT * FROM customer_udhari WHERE is_deleted = 0 ORDER BY id DESC")
    udhari = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT COALESCE(SUM(paid_amount), 0) AS s FROM print_orders WHERE status = 'Completed' AND is_deleted = 0")
    total_income = float((cursor.fetchone()["s"] if USE_PG else cursor.fetchone()[0]) or 0.0)

    cursor.execute("SELECT COALESCE(SUM(paid_amount), 0) AS s FROM customer_udhari WHERE is_deleted = 0")
    udhari_paid = float((cursor.fetchone()["s"] if USE_PG else cursor.fetchone()[0]) or 0.0)

    cursor.execute("SELECT COALESCE(SUM(paid_amount), 0) AS s FROM print_orders WHERE payment_mode = 'Cash' AND status = 'Completed' AND is_deleted = 0")
    total_cash = float((cursor.fetchone()["s"] if USE_PG else cursor.fetchone()[0]) or 0.0)

    cursor.execute("SELECT COALESCE(SUM(paid_amount), 0) AS s FROM print_orders WHERE payment_mode = 'UPI' AND status = 'Completed' AND is_deleted = 0")
    total_online = float((cursor.fetchone()["s"] if USE_PG else cursor.fetchone()[0]) or 0.0)

    cursor.execute("SELECT COALESCE(SUM(due_amount), 0) AS s FROM print_orders WHERE status = 'Due' AND is_deleted = 0")
    print_due = float((cursor.fetchone()["s"] if USE_PG else cursor.fetchone()[0]) or 0.0)

    cursor.execute("SELECT COALESCE(SUM(due_amount), 0) AS s FROM customer_udhari WHERE is_deleted = 0")
    udhari_due = float((cursor.fetchone()["s"] if USE_PG else cursor.fetchone()[0]) or 0.0)

    conn.close()
    return JSONResponse(
        content={
            "db_mode": "Cloud PostgreSQL (Supabase Permanent)" if USE_PG else "Local SQLite",
            "total_income": total_income + udhari_paid,
            "total_cash": total_cash,
            "total_online": total_online,
            "total_due": print_due + udhari_due,
            "orders": orders,
            "udhari": udhari,
        },
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.get("/download-excel-report")
def download_excel_report():
    conn = get_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor) if USE_PG else conn.cursor()
    cursor.execute("SELECT token_no, customer_name, print_type, total_pages, amount, paid_amount, due_amount, payment_mode, status, order_time FROM print_orders WHERE is_deleted = 0 ORDER BY id DESC")
    orders_rows = [dict(r) for r in cursor.fetchall()]
    cursor.execute("SELECT customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date, status FROM customer_udhari WHERE is_deleted = 0 ORDER BY id DESC")
    udhari_rows = [dict(r) for r in cursor.fetchall()]
    conn.close()

    order_cols = ["token_no", "customer_name", "print_type", "total_pages", "amount", "paid_amount", "due_amount", "payment_mode", "status", "order_time"]
    udhari_cols = ["customer_name", "service_desc", "total_amount", "paid_amount", "due_amount", "entry_date", "status"]

    df_orders = pd.DataFrame(orders_rows, columns=order_cols)
    df_udhari = pd.DataFrame(udhari_rows, columns=udhari_cols)

    file_path = os.path.join(REPORT_DIR, "Shiv_Xerox_Complete_Report.xlsx")
    with pd.ExcelWriter(file_path, engine="openpyxl") as writer:
        df_orders.to_excel(writer, sheet_name="Print_Orders", index=False)
        df_udhari.to_excel(writer, sheet_name="Udhari_KhataBook", index=False)
    return FileResponse(
        file_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=f"Shiv_Xerox_Backup_{datetime.now().strftime('%Y%m%d')}.xlsx",
    )


@app.post("/update-status/{order_id}/{new_status}")
def update_status(order_id: int, new_status: str):
    conn = get_db()
    cursor = conn.cursor()
    if new_status == "Completed":
        cursor.execute(q_sql("UPDATE print_orders SET status = ?, paid_amount = amount, due_amount = 0.0 WHERE id = ?"), (new_status, order_id))
    elif new_status == "Due":
        cursor.execute(q_sql("UPDATE print_orders SET status = ?, paid_amount = 0.0, due_amount = amount WHERE id = ?"), (new_status, order_id))
    else:
        cursor.execute(q_sql("UPDATE print_orders SET status = ?, paid_amount = 0.0, due_amount = 0.0 WHERE id = ?"), (new_status, order_id))
    conn.commit()
    conn.close()
    save_auto_backup_snapshot(async_mode=True)
    return {"status": "success"}


@app.post("/add-udhari")
def add_udhari(
    customer_name: str = Form(...),
    service_desc: str = Form(...),
    total_amount: float = Form(...),
    paid_amount: float = Form(...),
    entry_date: Optional[str] = Form(None),
):
    conn = get_db()
    cursor = conn.cursor()
    due_amount = max(0.0, total_amount - paid_amount)
    status = "Due" if due_amount > 0 else "Completed"
    if not entry_date:
        entry_date = datetime.now().strftime("%d-%m-%Y %H:%M")

    cursor.execute(
        q_sql("""
            INSERT INTO customer_udhari (customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date, status, is_deleted)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0)
        """),
        (customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date, status),
    )
    conn.commit()
    conn.close()
    save_auto_backup_snapshot(async_mode=True)
    return {"status": "success"}


@app.post("/edit-udhari/{udhari_id}")
def edit_udhari(
    udhari_id: int,
    customer_name: str = Form(...),
    service_desc: str = Form(...),
    total_amount: float = Form(...),
    paid_amount: float = Form(...),
    entry_date: str = Form(...),
):
    conn = get_db()
    cursor = conn.cursor()
    due_amount = max(0.0, total_amount - paid_amount)
    status = "Due" if due_amount > 0 else "Completed"

    cursor.execute(
        q_sql("""
            UPDATE customer_udhari
            SET customer_name = ?, service_desc = ?, total_amount = ?, paid_amount = ?, due_amount = ?, entry_date = ?, status = ?
            WHERE id = ?
        """),
        (customer_name, service_desc, total_amount, paid_amount, due_amount, entry_date, status, udhari_id),
    )
    conn.commit()
    conn.close()
    save_auto_backup_snapshot(async_mode=True)
    return {"status": "edited"}


@app.delete("/delete-order/{order_id}")
def delete_order(order_id: int):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(q_sql("UPDATE print_orders SET is_deleted = 1 WHERE id = ?"), (order_id,))
    conn.commit()
    conn.close()
    save_auto_backup_snapshot(async_mode=True)
    return {"status": "moved_to_recycle_bin"}


@app.delete("/delete-udhari/{udhari_id}")
def delete_udhari(udhari_id: int):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(q_sql("UPDATE customer_udhari SET is_deleted = 1 WHERE id = ?"), (udhari_id,))
    conn.commit()
    conn.close()
    save_auto_backup_snapshot(async_mode=True)
    return {"status": "moved_to_recycle_bin"}


@app.get("/recycle-bin")
def get_recycle_bin():
    conn = get_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor) if USE_PG else conn.cursor()
    cursor.execute("SELECT * FROM print_orders WHERE is_deleted = 1 ORDER BY id DESC")
    orders = [dict(row) for row in cursor.fetchall()]
    cursor.execute("SELECT * FROM customer_udhari WHERE is_deleted = 1 ORDER BY id DESC")
    udhari = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return {"orders": orders, "udhari": udhari}


@app.post("/restore-item/{item_type}/{item_id}")
def restore_item(item_type: str, item_id: int):
    conn = get_db()
    cursor = conn.cursor()
    if item_type == "order":
        cursor.execute(q_sql("UPDATE print_orders SET is_deleted = 0 WHERE id = ?"), (item_id,))
    elif item_type == "udhari":
        cursor.execute(q_sql("UPDATE customer_udhari SET is_deleted = 0 WHERE id = ?"), (item_id,))
    conn.commit()
    conn.close()
    save_auto_backup_snapshot(async_mode=True)
    return {"status": "restored"}


@app.delete("/permanent-delete/{item_type}/{item_id}")
def permanent_delete_item(item_type: str, item_id: int):
    conn = get_db()
    cursor = conn.cursor()
    if item_type == "order":
        cursor.execute(q_sql("DELETE FROM print_orders WHERE id = ?"), (item_id,))
    elif item_type == "udhari":
        cursor.execute(q_sql("DELETE FROM customer_udhari WHERE id = ?"), (item_id,))
    conn.commit()
    conn.close()
    save_auto_backup_snapshot(async_mode=True)
    return {"status": "permanently_deleted"}


@app.get("/schemes")
def get_schemes():
    conn = get_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor) if USE_PG else conn.cursor()
    cursor.execute("SELECT * FROM gov_schemes ORDER BY id DESC")
    items = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return items


@app.post("/add-scheme")
def add_scheme(title: str = Form(...), url: str = Form(...), description: str = Form(...)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(q_sql("INSERT INTO gov_schemes (title, url, description) VALUES (?, ?, ?)"), (title, url, description))
    conn.commit()
    conn.close()
    return {"status": "added"}


@app.post("/edit-scheme/{scheme_id}")
def edit_scheme(scheme_id: int, title: str = Form(...), url: str = Form(...), description: str = Form(...)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(q_sql("UPDATE gov_schemes SET title = ?, url = ?, description = ? WHERE id = ?"), (title, url, description, scheme_id))
    conn.commit()
    conn.close()
    return {"status": "updated"}


@app.delete("/delete-scheme/{scheme_id}")
def delete_scheme(scheme_id: int):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(q_sql("DELETE FROM gov_schemes WHERE id = ?"), (scheme_id,))
    conn.commit()
    conn.close()
    return {"status": "deleted"}