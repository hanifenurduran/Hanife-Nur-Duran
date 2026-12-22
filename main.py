import math
import os
import sqlite3
from datetime import datetime
from functools import wraps
from flask import (
    Flask,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "excavatrack-super-secret-key-2026")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "harfiyat.db")

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "123"

OPERATOR_USERNAME = "operator"
OPERATOR_PASSWORD = "123"
OPERATOR_DEFAULT_NAME = "Saha Operatörü"

SITE_LAT = 40.5914
SITE_LON = 36.9517
MAX_RADIUS_METERS = 500

ALLOWED_SHIFT_STATUSES = {"Planlandı", "Devam Ediyor", "Tamamlandı"}


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def add_audit_log(conn, message):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "INSERT INTO audit_logs (description, created_at) VALUES (?, ?)",
        (message, now_str),
    )


def get_table_columns(conn, table_name):
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {r["name"] for r in rows}


def build_safe_insert(conn, table_name, known_values, fallback_by_col=None):
    """
    Tablodaki mevcut sütunları ve NOT NULL kısıtlarını kontrol eder.
    Eksik olan zorunlu (NOT NULL) sütunlara güvenli varsayılan değer atar.
    """
    fallback_by_col = fallback_by_col or {}
    info_rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    cols = []
    vals = []

    for r in info_rows:
        col_name = r["name"]
        col_type = (r["type"] or "").upper()
        is_notnull = bool(r["notnull"])
        has_default = r["dflt_value"] is not None
        is_pk = r["pk"] == 1

        if is_pk and "INT" in col_type:
            continue

        if col_name in known_values and known_values[col_name] is not None:
            cols.append(col_name)
            vals.append(known_values[col_name])
        elif col_name in fallback_by_col:
            cols.append(col_name)
            vals.append(fallback_by_col[col_name])
        elif is_notnull and not has_default:
            if "INT" in col_type or "REAL" in col_type or "NUM" in col_type or "DEC" in col_type:
                cols.append(col_name)
                vals.append(0)
            else:
                cols.append(col_name)
                vals.append("")

    placeholders = ", ".join(["?"] * len(cols))
    cols_sql = ", ".join(cols)
    sql = f"INSERT INTO {table_name} ({cols_sql}) VALUES ({placeholders})"
    return sql, vals


def ensure_columns(conn):
    now_default = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 1. sites tablosu
    s_cols = get_table_columns(conn, "sites")
    if "address" not in s_cols:
        conn.execute("ALTER TABLE sites ADD COLUMN address TEXT NOT NULL DEFAULT ''")
    if "location" not in s_cols:
        conn.execute("ALTER TABLE sites ADD COLUMN location TEXT NOT NULL DEFAULT ''")
    if "created_at" not in s_cols:
        conn.execute(f"ALTER TABLE sites ADD COLUMN created_at TEXT NOT NULL DEFAULT '{now_default}'")

    s_cols_after = get_table_columns(conn, "sites")
    if "location" in s_cols_after and "address" in s_cols_after:
        conn.execute(
            "UPDATE sites SET location = address WHERE (location IS NULL OR location = '') AND address IS NOT NULL"
        )
        conn.execute(
            "UPDATE sites SET address = location WHERE (address IS NULL OR address = '') AND location IS NOT NULL"
        )

    # 2. machines tablosu
    m_cols = get_table_columns(conn, "machines")
    if "plate" not in m_cols:
        conn.execute("ALTER TABLE machines ADD COLUMN plate TEXT NOT NULL DEFAULT ''")
    if "machine_type" not in m_cols:
        conn.execute("ALTER TABLE machines ADD COLUMN machine_type TEXT NOT NULL DEFAULT 'kamyon'")
    if "site_name" not in m_cols:
        conn.execute("ALTER TABLE machines ADD COLUMN site_name TEXT NOT NULL DEFAULT 'Merkez Şantiye'")
    if "status" not in m_cols:
        conn.execute("ALTER TABLE machines ADD COLUMN status TEXT NOT NULL DEFAULT 'Aktif Çalışıyor'")
    if "created_at" not in m_cols:
        conn.execute(f"ALTER TABLE machines ADD COLUMN created_at TEXT NOT NULL DEFAULT '{now_default}'")

    m_cols_after = get_table_columns(conn, "machines")
    if "type" in m_cols_after:
        conn.execute(
            "UPDATE machines SET machine_type = type WHERE (machine_type IS NULL OR machine_type = '') AND type IS NOT NULL"
        )
        conn.execute(
            "UPDATE machines SET type = machine_type WHERE (type IS NULL OR type = '') AND machine_type IS NOT NULL"
        )
    if "site" in m_cols_after:
        conn.execute(
            "UPDATE machines SET site_name = site WHERE (site_name IS NULL OR site_name = '') AND site IS NOT NULL"
        )
        conn.execute(
            "UPDATE machines SET site = site_name WHERE (site IS NULL OR site = '') AND site_name IS NOT NULL"
        )
    if "operator_name" in m_cols_after:
        conn.execute(
            "UPDATE machines SET operator_name = '' WHERE operator_name IS NULL"
        )

    # 3. trips tablosu
    t_cols = get_table_columns(conn, "trips")
    if "plate" not in t_cols:
        conn.execute("ALTER TABLE trips ADD COLUMN plate TEXT NOT NULL DEFAULT ''")
    if "machine_type" not in t_cols:
        conn.execute("ALTER TABLE trips ADD COLUMN machine_type TEXT NOT NULL DEFAULT 'kamyon'")
    if "site_name" not in t_cols:
        conn.execute("ALTER TABLE trips ADD COLUMN site_name TEXT NOT NULL DEFAULT 'Merkez Şantiye'")
    if "material" not in t_cols:
        conn.execute("ALTER TABLE trips ADD COLUMN material TEXT NOT NULL DEFAULT 'Hafriyat Toprağı'")
    if "trip_count" not in t_cols:
        conn.execute("ALTER TABLE trips ADD COLUMN trip_count INTEGER NOT NULL DEFAULT 1")
    if "created_at" not in t_cols:
        conn.execute(f"ALTER TABLE trips ADD COLUMN created_at TEXT NOT NULL DEFAULT '{now_default}'")

    t_cols_after = get_table_columns(conn, "trips")
    if "machine_plate" in t_cols_after:
        conn.execute(
            "UPDATE trips SET plate = machine_plate WHERE (plate IS NULL OR plate = '') AND machine_plate IS NOT NULL"
        )
        conn.execute(
            "UPDATE trips SET machine_plate = plate WHERE (machine_plate IS NULL OR machine_plate = '') AND plate IS NOT NULL"
        )
    if "trip_date" in t_cols_after:
        conn.execute(
            "UPDATE trips SET created_at = trip_date WHERE (created_at IS NULL OR created_at = '') AND trip_date IS NOT NULL"
        )
        conn.execute(
            "UPDATE trips SET trip_date = substr(created_at, 1, 10) WHERE (trip_date IS NULL OR trip_date = '') AND created_at IS NOT NULL"
        )

    # 4. shifts (Görev & Vardiya Kontrolü) tablosu
    sh_cols = get_table_columns(conn, "shifts")
    if "operator_name" not in sh_cols:
        conn.execute(f"ALTER TABLE shifts ADD COLUMN operator_name TEXT NOT NULL DEFAULT '{OPERATOR_DEFAULT_NAME}'")
    if "plate" not in sh_cols:
        conn.execute("ALTER TABLE shifts ADD COLUMN plate TEXT NOT NULL DEFAULT ''")
    if "site_name" not in sh_cols:
        conn.execute("ALTER TABLE shifts ADD COLUMN site_name TEXT NOT NULL DEFAULT 'Merkez Şantiye'")
    if "shift_type" not in sh_cols:
        conn.execute("ALTER TABLE shifts ADD COLUMN shift_type TEXT NOT NULL DEFAULT 'Gündüz Vardiyası'")
    if "shift_hours" not in sh_cols:
        conn.execute("ALTER TABLE shifts ADD COLUMN shift_hours TEXT NOT NULL DEFAULT '08:00 - 16:00'")
    if "task_description" not in sh_cols:
        conn.execute("ALTER TABLE shifts ADD COLUMN task_description TEXT NOT NULL DEFAULT ''")
    if "status" not in sh_cols:
        conn.execute("ALTER TABLE shifts ADD COLUMN status TEXT NOT NULL DEFAULT 'Planlandı'")
    if "created_at" not in sh_cols:
        conn.execute(f"ALTER TABLE shifts ADD COLUMN created_at TEXT NOT NULL DEFAULT '{now_default}'")


def normalize_trip_row(row_dict):
    plate_val = (
        row_dict.get("plate")
        or row_dict.get("machine_plate")
        or row_dict.get("plaka")
        or "-"
    )
    type_val = (
        row_dict.get("machine_type")
        or row_dict.get("type")
        or row_dict.get("tur")
        or "kamyon"
    )
    site_val = (
        row_dict.get("site_name")
        or row_dict.get("site")
        or row_dict.get("santiye")
        or "Merkez Şantiye"
    )
    material_val = row_dict.get("material") or "Hafriyat Toprağı"
    try:
        count_val = max(1, int(row_dict.get("trip_count") or 1))
    except (TypeError, ValueError):
        count_val = 1
    date_val = (
        row_dict.get("created_at")
        or row_dict.get("trip_date")
        or datetime.now().strftime("%Y-%m-%d %H:%M")
    )
    return {
        "id": row_dict.get("id"),
        "plate": str(plate_val),
        "machine_type": str(type_val),
        "site_name": str(site_val),
        "material": str(material_val),
        "trip_count": count_val,
        "created_at": str(date_val),
    }


def normalize_shift_row(row_dict):
    status_val = row_dict.get("status") or "Planlandı"
    if status_val not in ALLOWED_SHIFT_STATUSES:
        status_val = "Planlandı"
    return {
        "id": row_dict.get("id"),
        "operator_name": str(row_dict.get("operator_name") or OPERATOR_DEFAULT_NAME),
        "plate": str(row_dict.get("plate") or "-"),
        "site_name": str(row_dict.get("site_name") or "Merkez Şantiye"),
        "shift_type": str(row_dict.get("shift_type") or "Gündüz Vardiyası"),
        "shift_hours": str(row_dict.get("shift_hours") or "08:00 - 16:00"),
        "task_description": str(row_dict.get("task_description") or ""),
        "status": status_val,
        "created_at": str(row_dict.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    }


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sites (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                address TEXT NOT NULL,
                location TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS machines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                plate TEXT NOT NULL UNIQUE,
                machine_type TEXT NOT NULL,
                site_name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Aktif Çalışıyor',
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS trips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                plate TEXT NOT NULL,
                machine_type TEXT NOT NULL DEFAULT 'kamyon',
                site_name TEXT NOT NULL,
                material TEXT NOT NULL DEFAULT 'Hafriyat Toprağı',
                trip_count INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS shifts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                operator_name TEXT NOT NULL,
                plate TEXT NOT NULL,
                site_name TEXT NOT NULL,
                shift_type TEXT NOT NULL DEFAULT 'Gündüz Vardiyası',
                shift_hours TEXT NOT NULL DEFAULT '08:00 - 16:00',
                task_description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Planlandı',
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                description TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS operator_locations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                operator_name TEXT NOT NULL,
                machine_plate TEXT NOT NULL,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                accuracy_m REAL,
                distance_m REAL,
                location_status TEXT NOT NULL,
                recorded_at TEXT NOT NULL
            )
        """)
        ensure_columns(conn)
        conn.commit()


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("logged_in"):
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": "Oturum açmanız gerekiyor."}), 401
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("logged_in"):
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": "Oturum açmanız gerekiyor."}), 401
            return redirect(url_for("login"))
        if session.get("role") != "admin":
            return jsonify({"ok": False, "error": "Bu işlem yalnızca yönetici içindir."}), 403
        return f(*args, **kwargs)

    return decorated


def haversine_meters(lat1, lon1, lat2, lon2):
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    )
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = (request.form.get("password") or "").strip()

        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session["logged_in"] = True
            session["role"] = "admin"
            session["user_display"] = "Admin"
            session["operator_name"] = ""
            with get_db() as conn:
                add_audit_log(conn, "Admin ExcavaTrack sistemine giriş yaptı.")
                conn.commit()
            return redirect(url_for("index"))

        if username == OPERATOR_USERNAME and password == OPERATOR_PASSWORD:
            session["logged_in"] = True
            session["role"] = "operator"
            session["user_display"] = OPERATOR_DEFAULT_NAME
            session["operator_name"] = OPERATOR_DEFAULT_NAME
            with get_db() as conn:
                add_audit_log(conn, f"{OPERATOR_DEFAULT_NAME} ExcavaTrack sistemine giriş yaptı.")
                conn.commit()
            return redirect(url_for("index"))

        error = "Kullanıcı adı veya şifre hatalı. (Admin: admin/123 • Operatör: operator/123)"

    login_path = os.path.join(BASE_DIR, "templates", "login.html")
    if os.path.exists(login_path):
        return render_template("login.html", error=error)

    return f"""
    <!DOCTYPE html>
    <html lang="tr">
    <head>
      <meta charset="UTF-8" />
      <meta name="viewport" content="width=device-width, initial-scale=1.0" />
      <title>ExcavaTrack - Giriş Yap</title>
      <style>
        * {{ box-sizing: border-box; font-family: "Segoe UI", Tahoma, sans-serif; }}
        body {{
          margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
          background: linear-gradient(135deg, #fff5f7 0%, #fff8f0 100%); padding: 20px; color: #2c161d;
        }}
        .login-card {{
          width: 100%; max-width: 400px; background: #fff; border: 1.5px solid #f2d5de;
          border-radius: 18px; padding: 28px; box-shadow: 0 12px 30px rgba(124, 13, 40, 0.08);
        }}
        h1 {{ margin: 0 0 6px; color: #7c0d28; font-size: 22px; }}
        p {{ margin: 0 0 18px; color: #6b4e57; font-size: 13.5px; }}
        label {{ display: block; font-size: 13px; font-weight: 700; margin-bottom: 6px; color: #4a1525; }}
        input {{
          width: 100%; padding: 11px 12px; border: 1.5px solid #e6cbd3; border-radius: 10px;
          margin-bottom: 14px; font-size: 14px;
        }}
        button {{
          width: 100%; padding: 12px; border: none; border-radius: 10px;
          background: linear-gradient(135deg, #83102b, #be123c); color: #fff;
          font-size: 15px; font-weight: 700; cursor: pointer;
        }}
        .err {{
          background: #ffe4e6; color: #9f1239; padding: 10px 12px; border-radius: 10px;
          font-size: 13px; font-weight: 600; margin-bottom: 14px;
        }}
        .hint {{
          margin-top: 14px; font-size: 12px; color: #6b4e57; line-height: 1.5;
          background: #fff8f3; border: 1px solid #f2d5de; border-radius: 10px; padding: 10px;
        }}
      </style>
    </head>
    <body>
      <form class="login-card" method="post">
        <h1>ExcavaTrack</h1>
        <p>Saha &amp; Filo Yönetimi Girişi</p>
        {"<div class='err'>" + error + "</div>" if error else ""}
        <label for="username">Kullanıcı Adı</label>
        <input id="username" name="username" type="text" placeholder="admin veya operator" required />
        <label for="password">Şifre</label>
        <input id="password" name="password" type="password" placeholder="123" required />
        <button type="submit">Giriş Yap</button>
        <div class="hint">
          <strong>Admin:</strong> <code>admin</code> / <code>123</code><br />
          <strong>Operatör:</strong> <code>operator</code> / <code>123</code>
        </div>
      </form>
    </body>
    </html>
    """


@app.route("/logout")
def logout():
    user_name = session.get("user_display", "Admin")
    session.clear()
    with get_db() as conn:
        add_audit_log(conn, f"{user_name} sistemden çıkış yaptı.")
        conn.commit()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    return render_template(
        "index.html",
        user_display=session.get("user_display", "Admin"),
        role=session.get("role", "admin"),
        default_operator_name=session.get("operator_name", ""),
    )


@app.route("/api/dashboard", methods=["GET"])
@login_required
def api_dashboard():
    q = (request.args.get("q") or "").strip().lower()
    with get_db() as conn:
        ensure_columns(conn)
        sites = [dict(r) for r in conn.execute("SELECT * FROM sites ORDER BY id DESC").fetchall()]
        machines = [dict(r) for r in conn.execute("SELECT * FROM machines ORDER BY id DESC").fetchall()]
        raw_trips = [dict(r) for r in conn.execute("SELECT * FROM trips ORDER BY id DESC").fetchall()]
        raw_shifts = [dict(r) for r in conn.execute("SELECT * FROM shifts ORDER BY id DESC").fetchall()]
        logs = [dict(r) for r in conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 50").fetchall()]
        last_loc = conn.execute("SELECT * FROM operator_locations ORDER BY id DESC LIMIT 1").fetchone()

    for m in machines:
        if not m.get("machine_type") and m.get("type"):
            m["machine_type"] = m["type"]
        if not m.get("site_name") and m.get("site"):
            m["site_name"] = m["site"]

    trips = [normalize_trip_row(r) for r in raw_trips]
    shifts = [normalize_shift_row(r) for r in raw_shifts]

    if session.get("role") == "operator" and session.get("operator_name"):
        op_lower = session["operator_name"].strip().lower()
        shifts = [
            sh for sh in shifts
            if op_lower in sh["operator_name"].lower() or "operatör" in sh["operator_name"].lower()
        ]

    if q:
        sites = [s for s in sites if q in (s.get("name") or "").lower() or q in (s.get("address") or "").lower()]
        machines = [
            m for m in machines
            if q in (m.get("plate") or "").lower()
            or q in (m.get("site_name") or "").lower()
            or q in (m.get("machine_type") or "").lower()
        ]
        trips = [
            t for t in trips
            if q in t["plate"].lower()
            or q in t["site_name"].lower()
            or q in t["material"].lower()
        ]
        shifts = [
            sh for sh in shifts
            if q in sh["operator_name"].lower()
            or q in sh["plate"].lower()
            or q in sh["site_name"].lower()
            or q in sh["shift_type"].lower()
            or q in sh["task_description"].lower()
            or q in sh["status"].lower()
        ]

    total_trip_runs = sum(int(t.get("trip_count") or 1) for t in trips)
    active_shift_count = sum(1 for sh in shifts if sh["status"] == "Devam Ediyor")

    return jsonify({
        "site_count": len(sites),
        "machine_count": len(machines),
        "trip_count": len(trips),
        "total_trip_runs": total_trip_runs,
        "shift_count": len(shifts),
        "active_shift_count": active_shift_count,
        "sites": sites,
        "machines": machines,
        "trips": trips,
        "shifts": shifts,
        "logs": logs,
        "last_location": dict(last_loc) if last_loc else None,
    })


@app.route("/api/shifts", methods=["GET"])
@login_required
def api_list_shifts():
    with get_db() as conn:
        ensure_columns(conn)
        rows = [dict(r) for r in conn.execute("SELECT * FROM shifts ORDER BY id DESC LIMIT 100").fetchall()]
    shifts = [normalize_shift_row(r) for r in rows]
    if session.get("role") == "operator" and session.get("operator_name"):
        op_lower = session["operator_name"].strip().lower()
        shifts = [
            sh for sh in shifts
            if op_lower in sh["operator_name"].lower() or "operatör" in sh["operator_name"].lower()
        ]
    return jsonify({"ok": True, "shifts": shifts})


@app.route("/api/shifts", methods=["POST"])
@admin_required
def api_add_shift():
    data = request.get_json(silent=True) or {}
    operator_name = (data.get("operator_name") or "").strip() or OPERATOR_DEFAULT_NAME
    plate = " ".join((data.get("plate") or "").strip().upper().split())
    site_name = (data.get("site_name") or "").strip()
    shift_type = (data.get("shift_type") or "Gündüz Vardiyası").strip()
    shift_hours = (data.get("shift_hours") or "08:00 - 16:00").strip()
    task_description = (data.get("task_description") or "").strip()
    status = (data.get("status") or "Planlandı").strip()

    if not plate:
        return jsonify({"ok": False, "error": "Makine plakası zorunludur."}), 400
    if not task_description:
        return jsonify({"ok": False, "error": "Görev tanımı zorunludur."}), 400
    if status not in ALLOWED_SHIFT_STATUSES:
        status = "Planlandı"

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with get_db() as conn:
            ensure_columns(conn)
            if not site_name:
                m_row = conn.execute(
                    "SELECT * FROM machines WHERE REPLACE(UPPER(TRIM(plate)), ' ', '') = REPLACE(?, ' ', '')",
                    (plate,),
                ).fetchone()
                if m_row:
                    m_dict = dict(m_row)
                    site_name = m_dict.get("site_name") or m_dict.get("site") or ""
                if not site_name:
                    s_row = conn.execute("SELECT name FROM sites ORDER BY id ASC LIMIT 1").fetchone()
                    site_name = s_row["name"] if s_row else "Merkez Şantiye"

            sql, vals = build_safe_insert(
                conn,
                "shifts",
                known_values={
                    "operator_name": operator_name,
                    "plate": plate,
                    "site_name": site_name,
                    "shift_type": shift_type,
                    "shift_hours": shift_hours,
                    "task_description": task_description,
                    "status": status,
                    "created_at": now_str,
                },
            )
            cur = conn.execute(sql, vals)
            new_id = cur.lastrowid
            add_audit_log(
                conn,
                f"Vardiya atandı (#{new_id}): {operator_name} | {plate} ({site_name} - {shift_type}, {shift_hours}) -> {status}",
            )
            conn.commit()
    except sqlite3.IntegrityError as exc:
        return jsonify({"ok": False, "error": f"Veritabanı kısıtı hatası: {exc}"}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Vardiya kaydedilemedi: {exc}"}), 500

    return jsonify({"ok": True, "id": new_id})


@app.route("/api/shifts/<int:shift_id>/status", methods=["POST", "PATCH"])
@login_required
def api_update_shift_status(shift_id):
    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip()
    if new_status not in ALLOWED_SHIFT_STATUSES:
        return jsonify({"ok": False, "error": "Geçersiz vardiya durumu."}), 400

    try:
        with get_db() as conn:
            ensure_columns(conn)
            row = conn.execute("SELECT * FROM shifts WHERE id = ?", (shift_id,)).fetchone()
            if not row:
                return jsonify({"ok": False, "error": "Vardiya kaydı bulunamadı."}), 404
            r_dict = dict(row)
            plate_label = r_dict.get("plate") or f"#{shift_id}"
            actor = session.get("user_display") or ("Admin" if session.get("role") == "admin" else OPERATOR_DEFAULT_NAME)

            conn.execute("UPDATE shifts SET status = ? WHERE id = ?", (new_status, shift_id))
            add_audit_log(
                conn,
                f"Vardiya durumu güncellendi (#{shift_id} - {plate_label}) [{actor}]: {new_status}",
            )
            conn.commit()
        return jsonify({"ok": True, "id": shift_id, "status": new_status})
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Vardiya durumu güncellenemedi: {exc}"}), 500


@app.route("/api/shifts/<int:shift_id>", methods=["DELETE", "POST"])
@app.route("/api/shifts/<int:shift_id>/delete", methods=["DELETE", "POST"])
@admin_required
def api_delete_shift(shift_id):
    try:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM shifts WHERE id = ?", (shift_id,)).fetchone()
            if not row:
                return jsonify({"ok": False, "error": "Vardiya kaydı bulunamadı."}), 404
            r_dict = dict(row)
            plate_label = r_dict.get("plate") or "-"
            site_label = r_dict.get("site_name") or "-"
            conn.execute("DELETE FROM shifts WHERE id = ?", (shift_id,))
            add_audit_log(conn, f"Vardiya kaydı silindi: #{shift_id} - {plate_label} ({site_label})")
            conn.commit()
        return jsonify({"ok": True, "deleted_id": shift_id})
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Vardiya silme hatası: {exc}"}), 500


@app.route("/api/sites", methods=["POST"])
@admin_required
def api_add_site():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    address = (data.get("address") or "").strip()
    if not name or not address:
        return jsonify({"ok": False, "error": "Şantiye adı ve adres zorunludur."}), 400

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with get_db() as conn:
            ensure_columns(conn)
            existing = conn.execute(
                "SELECT id FROM sites WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))",
                (name,),
            ).fetchone()
            if existing:
                return jsonify({"ok": False, "error": f'"{name}" şantiyesi veritabanında zaten kayıtlı.'}), 400

            sql, vals = build_safe_insert(
                conn,
                "sites",
                known_values={
                    "name": name,
                    "address": address,
                    "location": address,
                    "created_at": now_str,
                },
            )
            conn.execute(sql, vals)
            add_audit_log(conn, f"Şantiye eklendi: {name} ({address})")
            conn.commit()
    except sqlite3.IntegrityError as exc:
        return jsonify({"ok": False, "error": f"Veritabanı kısıtı hatası: {exc}"}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Şantiye eklenemedi: {exc}"}), 500

    return jsonify({"ok": True})


@app.route("/api/sites/<int:site_id>", methods=["DELETE", "POST"])
@app.route("/api/sites/<int:site_id>/delete", methods=["DELETE", "POST"])
@admin_required
def api_delete_site(site_id):
    try:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
            if not row:
                return jsonify({"ok": False, "error": "Şantiye kaydı bulunamadı."}), 404
            site_name = row["name"]
            conn.execute("DELETE FROM sites WHERE id = ?", (site_id,))
            add_audit_log(conn, f"Şantiye silindi: #{site_id} - {site_name}")
            conn.commit()

        return jsonify({"ok": True, "deleted_id": site_id})
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Şantiye silme hatası: {exc}"}), 500


@app.route("/api/machines", methods=["POST"])
@admin_required
def api_add_machine():
    data = request.get_json(silent=True) or {}
    plate = " ".join((data.get("plate") or "").strip().upper().split())
    machine_type = (data.get("machine_type") or "kamyon").strip()
    site_name = (data.get("site_name") or "").strip()
    status = (data.get("status") or "Aktif Çalışıyor").strip()

    if not plate or not machine_type:
        return jsonify({"ok": False, "error": "Plaka ve makine türü zorunludur."}), 400

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with get_db() as conn:
            ensure_columns(conn)
            if not site_name:
                first_site = conn.execute("SELECT name FROM sites ORDER BY id ASC LIMIT 1").fetchone()
                site_name = first_site["name"] if first_site else "Merkez Şantiye"

            existing = conn.execute(
                "SELECT id FROM machines WHERE REPLACE(UPPER(TRIM(plate)), ' ', '') = REPLACE(?, ' ', '')",
                (plate,),
            ).fetchone()
            if existing:
                return jsonify({"ok": False, "error": f'"{plate}" plakası zaten kayıtlı.'}), 400

            sql, vals = build_safe_insert(
                conn,
                "machines",
                known_values={
                    "plate": plate,
                    "machine_type": machine_type,
                    "type": machine_type,
                    "site_name": site_name,
                    "site": site_name,
                    "status": status,
                    "operator_name": "",
                    "created_at": now_str,
                },
            )
            conn.execute(sql, vals)
            add_audit_log(conn, f"Makine eklendi: {plate} ({machine_type} - {site_name} - {status})")
            conn.commit()
    except sqlite3.IntegrityError as exc:
        return jsonify({"ok": False, "error": f"Veritabanı kısıtı hatası: {exc}"}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Makine eklenemedi: {exc}"}), 500

    return jsonify({"ok": True})


@app.route("/api/machines/<int:machine_id>/status", methods=["POST"])
@admin_required
def api_update_machine_status(machine_id):
    data = request.get_json(silent=True) or {}
    status = (data.get("status") or "").strip()
    if not status:
        return jsonify({"ok": False, "error": "Durum seçilmelidir."}), 400

    try:
        with get_db() as conn:
            ensure_columns(conn)
            row = conn.execute("SELECT * FROM machines WHERE id = ?", (machine_id,)).fetchone()
            if not row:
                return jsonify({"ok": False, "error": "Makine bulunamadı."}), 404
            plate_label = dict(row).get("plate") or f"#{machine_id}"
            conn.execute("UPDATE machines SET status = ? WHERE id = ?", (status, machine_id))
            add_audit_log(conn, f"Makine durumu güncellendi: {plate_label} -> {status}")
            conn.commit()
        return jsonify({"ok": True})
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Durum güncellenemedi: {exc}"}), 500


@app.route("/api/machines/<int:machine_id>", methods=["DELETE", "POST"])
@app.route("/api/machines/<int:machine_id>/delete", methods=["DELETE", "POST"])
@admin_required
def api_delete_machine(machine_id):
    try:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM machines WHERE id = ?", (machine_id,)).fetchone()
            if not row:
                return jsonify({"ok": False, "error": "Makine bulunamadı."}), 404
            plate_label = dict(row).get("plate") or f"#{machine_id}"
            conn.execute("DELETE FROM machines WHERE id = ?", (machine_id,))
            add_audit_log(conn, f"Makine silindi: {plate_label}")
            conn.commit()
        return jsonify({"ok": True})
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Makine silinemedi: {exc}"}), 500


@app.route("/api/trips", methods=["POST"])
@admin_required
def api_add_trip():
    data = request.get_json(silent=True) or {}
    plate = " ".join((data.get("plate") or "").strip().upper().split())
    site_name = (data.get("site_name") or "").strip()
    material = (data.get("material") or "Hafriyat Toprağı").strip()
    try:
        trip_count = max(1, int(data.get("trip_count") or 1))
    except (TypeError, ValueError):
        trip_count = 1

    if not plate:
        return jsonify({"ok": False, "error": "Makine plakası zorunludur."}), 400

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        with get_db() as conn:
            ensure_columns(conn)
            m_row = conn.execute(
                "SELECT * FROM machines WHERE REPLACE(UPPER(TRIM(plate)), ' ', '') = REPLACE(?, ' ', '')",
                (plate,),
            ).fetchone()
            m_dict = dict(m_row) if m_row else {}
            machine_type = (
                m_dict.get("machine_type")
                or m_dict.get("type")
                or (data.get("machine_type") or "kamyon")
            )
            if not site_name:
                site_name = m_dict.get("site_name") or m_dict.get("site") or "Merkez Şantiye"

            sql, vals = build_safe_insert(
                conn,
                "trips",
                known_values={
                    "plate": plate,
                    "machine_plate": plate,
                    "machine_type": machine_type,
                    "site_name": site_name,
                    "material": material,
                    "trip_count": trip_count,
                    "created_at": now_str,
                    "trip_date": now_str[:10],
                    "volume_m3": 0,
                },
            )
            conn.execute(sql, vals)
            add_audit_log(conn, f"Sefer kaydı: {plate} ({site_name} - {material} - {trip_count} Sefer)")
            conn.commit()
    except sqlite3.IntegrityError as exc:
        return jsonify({"ok": False, "error": f"Veritabanı kısıtı hatası: {exc}"}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Sefer kaydedilemedi: {exc}"}), 500

    return jsonify({"ok": True})


@app.route("/api/trips/<int:trip_id>", methods=["DELETE", "POST"])
@app.route("/api/trips/<int:trip_id>/delete", methods=["DELETE", "POST"])
@admin_required
def api_delete_trip(trip_id):
    try:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
            if not row:
                return jsonify({"ok": False, "error": "Sefer kaydı bulunamadı."}), 404
            r_dict = dict(row)
            plate_label = r_dict.get("plate") or r_dict.get("machine_plate") or "-"
            site_label = r_dict.get("site_name") or "-"
            conn.execute("DELETE FROM trips WHERE id = ?", (trip_id,))
            add_audit_log(conn, f"Sefer kaydı silindi: #{trip_id} - {plate_label} ({site_label})")
            conn.commit()

        return jsonify({"ok": True, "deleted_id": trip_id})
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Veritabanı silme hatası: {exc}"}), 500


@app.route("/api/locations", methods=["GET"])
@login_required
def api_list_locations():
    with get_db() as conn:
        if session.get("role") == "operator" and session.get("operator_name"):
            rows = conn.execute(
                "SELECT * FROM operator_locations WHERE operator_name = ? ORDER BY id DESC LIMIT 50",
                (session["operator_name"],),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM operator_locations ORDER BY id DESC LIMIT 50"
            ).fetchall()
    return jsonify([dict(row) for row in rows])


@app.route("/api/location-update", methods=["POST"])
@login_required
def api_location_update():
    data = request.get_json(silent=True) or {}
    machine_plate = " ".join((data.get("machine_plate") or "").strip().upper().split())
    is_auto = bool(data.get("is_auto", False))

    if session.get("role") == "operator" and session.get("operator_name"):
        operator_name = session["operator_name"]
    else:
        operator_name = (data.get("operator_name") or "").strip() or OPERATOR_DEFAULT_NAME

    try:
        latitude = float(data["latitude"])
        longitude = float(data["longitude"])
        accuracy_m = float(data.get("accuracy_m") or 0.0)
    except (KeyError, TypeError, ValueError):
        return jsonify({"ok": False, "error": "Geçersiz konum verisi."}), 400

    if not machine_plate:
        return jsonify({"ok": False, "error": "Makine plakası zorunludur."}), 400

    distance_m = round(haversine_meters(latitude, longitude, SITE_LAT, SITE_LON), 1)
    location_status = "SAHA İÇİNDE" if distance_m <= MAX_RADIUS_METERS else "SAHA DIŞINDA"
    recorded_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    try:
        with get_db() as conn:
            sql, vals = build_safe_insert(
                conn,
                "operator_locations",
                known_values={
                    "operator_name": operator_name,
                    "machine_plate": machine_plate,
                    "latitude": latitude,
                    "longitude": longitude,
                    "accuracy_m": accuracy_m,
                    "distance_m": distance_m,
                    "location_status": location_status,
                    "recorded_at": recorded_at,
                },
            )
            cursor = conn.execute(sql, vals)
            if not is_auto:
                add_audit_log(
                    conn,
                    f"GPS konum kaydı: {machine_plate} ({operator_name}) -> {location_status} ({distance_m} m)",
                )
            conn.commit()
            new_id = cursor.lastrowid
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Konum kaydedilemedi: {exc}"}), 500

    return jsonify({
        "ok": True,
        "id": new_id,
        "distance_m": distance_m,
        "location_status": location_status,
        "recorded_at": recorded_at,
    })


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5000, debug=True)