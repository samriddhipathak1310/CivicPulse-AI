
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session
import sqlite3
import json
from pathlib import Path
from uuid import uuid4
from werkzeug.utils import secure_filename
from ai_detector import analyze_image, predict_category

app = Flask(__name__)

app.secret_key = "CivicPulse-Demo-Secret-2026"
ADMIN_PASSWORD = "admin123"

BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "database" / "civicpulse.db"
UPLOAD_FOLDER = BASE_DIR / "static" / "uploads"
TEMP_FOLDER = UPLOAD_FOLDER / "temp"

for folder in (DATABASE_PATH.parent, UPLOAD_FOLDER, TEMP_FOLDER):
    folder.mkdir(parents=True, exist_ok=True)

app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}


# DATABASE
def get_db():
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    connection = get_db()

    connection.execute("""
        CREATE TABLE IF NOT EXISTS complaints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            location TEXT NOT NULL,
            description TEXT,
            image_filename TEXT,
            severity INTEGER DEFAULT 50,
            duration_days INTEGER DEFAULT 1,
            reports_count INTEGER DEFAULT 1,
            obstruction INTEGER DEFAULT 50,
            status TEXT DEFAULT 'Pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    columns = {
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(complaints)"
        ).fetchall()
    }

    complaint_migrations = {
        "ai_detections": "TEXT",
        "ai_category": "TEXT",
        "ai_confidence": "REAL",
        "citizen_name": "TEXT"
    }

    for column, data_type in complaint_migrations.items():
        if column not in columns:
            connection.execute(
                f"ALTER TABLE complaints ADD COLUMN {column} {data_type}"
            )

    connection.execute("""
        CREATE TABLE IF NOT EXISTS complaint_submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            complaint_id INTEGER NOT NULL,
            description TEXT,
            image_filename TEXT,
            severity INTEGER DEFAULT 50,
            obstruction INTEGER DEFAULT 50,
            ai_detections TEXT,
            ai_category TEXT,
            ai_confidence REAL,
            citizen_name TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    submission_columns = {
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(complaint_submissions)"
        ).fetchall()
    }

    if "citizen_name" not in submission_columns:
        connection.execute(
            "ALTER TABLE complaint_submissions ADD COLUMN citizen_name TEXT"
        )

    # Preserve existing complaints during migration.
    connection.execute("""
        INSERT INTO complaint_submissions (
            complaint_id, description, image_filename,
            severity, obstruction, ai_detections,
            ai_category, ai_confidence, created_at
        )
        SELECT
            c.id, c.description, c.image_filename,
            c.severity, c.obstruction, c.ai_detections,
            c.ai_category, c.ai_confidence, c.created_at
        FROM complaints c
        WHERE NOT EXISTS (
            SELECT 1 FROM complaint_submissions s
            WHERE s.complaint_id = c.id
        )
    """)

    connection.commit()
    connection.close()


# HELPERS
def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def analyze_uploaded_image(image_path):
    detections = analyze_image(image_path)
    category, confidence = predict_category(detections)
    return detections, category, confidence


def calculate_impact(complaint):
    severity = min(100, max(1, int(complaint["severity"])))
    duration = min(100, max(0, int(complaint["duration_days"])) * 10)

    count = max(1, int(complaint["reports_count"]))
    community_signal = min(100, 20 + (count - 1) * 20)

    obstruction = min(100, max(1, int(complaint["obstruction"])))

    score = (
        0.30 * severity
        + 0.15 * duration
        + 0.35 * community_signal
        + 0.20 * obstruction
    )

    return min(100, round(score))


def get_priority(score):
    if score >= 70:
        return "High"
    elif score >= 40:
        return "Medium"
    return "Low"


def get_department(category):
    departments = {
        "Pothole": "Road Maintenance Department",
        "Road Damage": "Road Maintenance Department",
        "Garbage": "Solid Waste Management",
        "Waterlogging": "Drainage Department",
        "Open Manhole": "Water and Sewerage Department",
        "Streetlight": "Electrical Department"
    }

    return departments.get(category, "Municipal Department")


def get_dashboard_data():
    connection = get_db()

    complaints = connection.execute("""
        SELECT * FROM complaints ORDER BY id DESC
    """).fetchall()

    submissions = connection.execute("""
        SELECT * FROM complaint_submissions
        ORDER BY complaint_id, created_at, id
    """).fetchall()

    connection.close()

    grouped = {}

    for submission in submissions:
        item = dict(submission)

        try:
            item["ai_detections"] = json.loads(
                item.get("ai_detections") or "[]"
            )
        except (ValueError, TypeError):
            item["ai_detections"] = []

        grouped.setdefault(item["complaint_id"], []).append(item)

    reports = []

    for row in complaints:
        complaint = dict(row)

        try:
            complaint["ai_detections"] = json.loads(
                complaint.get("ai_detections") or "[]"
            )
        except (ValueError, TypeError):
            complaint["ai_detections"] = []

        complaint["submissions"] = grouped.get(
            complaint["id"], []
        )

        complaint["impact"] = calculate_impact(complaint)
        complaint["priority"] = get_priority(complaint["impact"])
        complaint["department"] = get_department(complaint["category"])

        reports.append(complaint)

    stats = {
        "total": sum(int(r["reports_count"]) for r in reports),
        "issues": len(reports),
        "pending": sum(r["status"] == "Pending" for r in reports),
        "progress": sum(r["status"] == "In Progress" for r in reports),
        "resolved": sum(r["status"] == "Resolved" for r in reports),
        "high": sum(r["priority"] == "High" for r in reports)
    }

    return reports, stats


# HOMEPAGE
@app.route("/")
def home():
    return render_template("index.html")


# REPORT PAGE - SHOW FORM
@app.route("/report", methods=["GET"])
def report_page():
    return render_template("report.html")


# AI IMAGE ANALYSIS
@app.route("/analyze-image", methods=["POST"])
def analyze_image_route():
    image = request.files.get("image")

    if not image or not image.filename:
        return jsonify({"error": "Please select an image."}), 400

    if not allowed_file(image.filename):
        return jsonify({"error": "Use JPG, JPEG, PNG or WEBP."}), 400

    filename = secure_filename(image.filename)
    image_path = TEMP_FOLDER / f"{uuid4().hex}_{filename}"

    try:
        image.save(image_path)
        detections, category, confidence = analyze_uploaded_image(image_path)

        return jsonify({
            "detections": detections,
            "category": category,
            "confidence": confidence,
            "message": (
                "Road damage prediction available."
                if category != "Unable to identify"
                else "No road damage confidently identified. Please select a category manually."
            )
        })

    except Exception:
        app.logger.exception("Image analysis failed")
        return jsonify({
            "error": "AI analysis failed. You can still select a category manually."
        }), 500

    finally:
        image_path.unlink(missing_ok=True)


# SUBMIT COMPLAINT
@app.route("/report", methods=["POST"])
def report():
    citizen_name = request.form.get("citizen_name", "").strip()
    category = request.form.get("category", "").strip()
    location = request.form.get("location", "").strip()
    description = request.form.get("description", "").strip()

    if not citizen_name or not location or not description:
        flash("Please complete your name, location and description.")
        return redirect(url_for("report_page"))

    try:
        severity = int(request.form.get("severity", 50))
        obstruction = int(request.form.get("obstruction", 50))
    except ValueError:
        flash("Please enter valid severity and obstruction values.")
        return redirect(url_for("report_page"))

    if not (1 <= severity <= 100 and 1 <= obstruction <= 100):
        flash("Severity and obstruction must be between 1 and 100.")
        return redirect(url_for("report_page"))

    image = request.files.get("image")
    image_filename = None
    detections = []
    ai_category = "Not analyzed"
    ai_confidence = 0

    if image and image.filename:
        if not allowed_file(image.filename):
            flash("Upload JPG, JPEG, PNG or WEBP images only.")
            return redirect(url_for("report_page"))

        extension = image.filename.rsplit(".", 1)[1].lower()
        image_filename = f"{uuid4().hex}.{extension}"
        image_path = UPLOAD_FOLDER / image_filename
        image.save(image_path)

        try:
            detections, ai_category, ai_confidence = (
                analyze_uploaded_image(image_path)
            )
        except Exception:
            app.logger.exception("AI analysis failed during submission")
            ai_category = "Analysis unavailable"

    if not category:
        if ai_category in {"Pothole", "Road Damage"} and ai_confidence >= 25:
            category = ai_category
        else:
            if image_filename:
                (UPLOAD_FOLDER / image_filename).unlink(missing_ok=True)

            flash("AI could not identify the issue. Please select a category.")
            return redirect(url_for("report_page"))

    connection = get_db()

    duplicate = connection.execute("""
        SELECT * FROM complaints
        WHERE LOWER(category) = LOWER(?)
        AND LOWER(TRIM(location)) = LOWER(TRIM(?))
        AND status != 'Resolved'
        ORDER BY id
        LIMIT 1
    """, (category, location)).fetchone()

    if duplicate:
        complaint_id = duplicate["id"]
        new_count = int(duplicate["reports_count"]) + 1

        raised_severity = min(
            100,
            max(int(duplicate["severity"]), severity) + 8
        )

        raised_obstruction = max(
            int(duplicate["obstruction"]), obstruction
        )

        connection.execute("""
            UPDATE complaints
            SET reports_count = ?, severity = ?, obstruction = ?
            WHERE id = ?
        """, (
            new_count,
            raised_severity,
            raised_obstruction,
            complaint_id
        ))

        connection.execute("""
            INSERT INTO complaint_submissions (
                complaint_id, description, image_filename,
                severity, obstruction, ai_detections,
                ai_category, ai_confidence, citizen_name
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            complaint_id,
            description,
            image_filename,
            severity,
            obstruction,
            json.dumps(detections),
            ai_category,
            ai_confidence,
            citizen_name
        ))

        connection.commit()
        connection.close()

        flash(
            f"Your report was added to CP{complaint_id}. "
            f"This issue now has {new_count} community reports."
        )

        return redirect(url_for("citizen_dashboard"))

    cursor = connection.execute("""
        INSERT INTO complaints (
            category, location, description, image_filename,
            severity, duration_days, reports_count, obstruction,
            ai_detections, ai_category, ai_confidence, citizen_name
        )
        VALUES (?, ?, ?, ?, ?, 1, 1, ?, ?, ?, ?, ?)
    """, (
        category,
        location,
        description,
        image_filename,
        severity,
        obstruction,
        json.dumps(detections),
        ai_category,
        ai_confidence,
        citizen_name
    ))

    complaint_id = cursor.lastrowid

    connection.execute("""
        INSERT INTO complaint_submissions (
            complaint_id, description, image_filename,
            severity, obstruction, ai_detections,
            ai_category, ai_confidence, citizen_name
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        complaint_id,
        description,
        image_filename,
        severity,
        obstruction,
        json.dumps(detections),
        ai_category,
        ai_confidence,
        citizen_name
    ))

    connection.commit()
    connection.close()

    flash(f"Complaint CP{complaint_id} submitted successfully.")
    return redirect(url_for("citizen_dashboard"))


# CITIZEN DASHBOARD
@app.route("/citizen-dashboard")
def citizen_dashboard():
    reports, stats = get_dashboard_data()

    return render_template(
        "citizen_dashboard.html",
        reports=reports,
        stats=stats
    )


# ADMIN LOGIN
@app.route("/admin-login", methods=["GET", "POST"])
def admin_login():

    # Require a fresh login whenever the login page is opened.
    if request.method == "GET":
        session.pop("is_admin", None)

    error = None

    if request.method == "POST":
        password = request.form.get("password", "")

        if password == ADMIN_PASSWORD:
            session.clear()
            session["is_admin"] = True
            session.permanent = True

            flash("Welcome, Administrator!")

            return redirect(url_for("dashboard"))

        error = "Incorrect password. Please try again."

    return render_template("admin_login.html", error=error)


# ADMIN LOGOUT
@app.route("/admin-logout")
def admin_logout():
    session.clear()
    return redirect(url_for("home"))


# ADMIN DASHBOARD - LOGIN REQUIRED
@app.route("/dashboard")
def dashboard():

    if session.get("is_admin") is not True:
        return redirect(url_for("admin_login"))

    reports, stats = get_dashboard_data()

    return render_template(
        "dashboard.html",
        reports=reports,
        stats=stats
    )


# UPDATE STATUS - ADMIN ONLY
@app.route("/update-status/<int:complaint_id>", methods=["POST"])
def update_status(complaint_id):

    if session.get("is_admin") is not True:
        return redirect(url_for("admin_login"))

    status = request.form.get("status")

    if status not in {"Pending", "In Progress", "Resolved"}:
        flash("Invalid status.")
        return redirect(url_for("dashboard"))

    connection = get_db()

    connection.execute("""
        UPDATE complaints
        SET status = ?
        WHERE id = ?
    """, (status, complaint_id))

    connection.commit()
    connection.close()

    flash("Complaint status updated.")
    return redirect(url_for("dashboard"))


@app.errorhandler(413)
def file_too_large(error):
    flash("Image is too large. Maximum size is 8 MB.")
    return redirect(url_for("report_page"))


if __name__ == "__main__":
    init_db()
    app.run(debug=True)


