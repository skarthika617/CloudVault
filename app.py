

from flask import Flask, render_template, request, redirect, url_for, send_file, flash
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
from supabase import create_client
import os
import sqlite3
from io import BytesIO

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

if not SUPABASE_URL or not SUPABASE_KEY:
    raise ValueError("Supabase credentials missing in .env")

supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

BUCKET_NAME = "cloud-files"

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "cloudvault_local_secret")

UPLOAD_FOLDER = "uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024


def get_db():
    conn = sqlite3.connect("storage.db")
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            size INTEGER NOT NULL
        )
    """)
    conn.commit()
    conn.close()
init_db()


@app.route("/")
def index():
    conn = get_db()
    files = conn.execute(
        "SELECT * FROM files ORDER BY id DESC"
    ).fetchall()
    conn.close()

    return render_template("index.html", files=files)


@app.route("/upload", methods=["POST"])
def upload():
    file = request.files.get("file")

    if not file or not file.filename:
        flash("Please select a file!")
        return redirect(url_for("index"))

    filename = secure_filename(file.filename)

    if not filename:
        flash("Invalid filename!")
        return redirect(url_for("index"))

    conn = get_db()

    existing = conn.execute(
        "SELECT id FROM files WHERE filename = ?", (filename,)
    ).fetchone()

    if existing:
        conn.close()
        flash("A file with this name already exists!")
        return redirect(url_for("index"))

    try:
        file_data = file.read()
        file_size = len(file_data)

        supabase.storage.from_(BUCKET_NAME).upload(
            path=filename,
            file=file_data,
            file_options={
                "content-type": file.mimetype or "application/octet-stream",
                "upsert": "false"
            }
        )

        conn.execute(
            "INSERT INTO files (filename, size) VALUES (?, ?)",
            (filename, file_size)
        )
        conn.commit()
        flash("File uploaded successfully to cloud storage!")

    except Exception as e:
        print("Upload error:", str(e))
        flash("Upload failed. Please try again.")

    finally:
        conn.close()

    return redirect(url_for("index"))


@app.route("/download/<int:file_id>")
def download(file_id):
    conn = get_db()
    file = conn.execute(
        "SELECT * FROM files WHERE id = ?", (file_id,)
    ).fetchone()
    conn.close()

    if not file:
        return "File not found", 404

    filename = file["filename"]

    try:
        file_data = supabase.storage.from_(BUCKET_NAME).download(filename)

        return send_file(
            BytesIO(file_data),
            as_attachment=True,
            download_name=filename
        )

    except Exception as e:
        print("Cloud download error:", str(e))

        # Support older files stored locally
        local_path = os.path.join(UPLOAD_FOLDER, filename)

        if os.path.isfile(local_path):
            return send_file(local_path, as_attachment=True)

        return "File not found in cloud storage", 404


@app.route("/delete/<int:file_id>", methods=["POST"])
def delete(file_id):
    conn = get_db()

    file = conn.execute(
        "SELECT * FROM files WHERE id = ?", (file_id,)
    ).fetchone()

    if not file:
        conn.close()
        flash("File not found!")
        return redirect(url_for("index"))

    filename = file["filename"]

    try:
        supabase.storage.from_(BUCKET_NAME).remove([filename])

        local_path = os.path.join(UPLOAD_FOLDER, filename)

        if os.path.isfile(local_path):
            os.remove(local_path)

        conn.execute(
            "DELETE FROM files WHERE id = ?", (file_id,)
        )
        conn.commit()

        flash("File deleted successfully!")

    except Exception as e:
        print("Delete error:", str(e))
        flash("Unable to delete file. Please try again.")

    finally:
        conn.close()

    return redirect(url_for("index"))


@app.errorhandler(413)
def too_large(error):
    flash("File size must be below 20 MB!")
    return redirect(url_for("index"))


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
