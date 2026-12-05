import json
import io
import logging
import os
import uuid
from datetime import datetime
from pathlib import Path

from flask import Flask, abort, flash, redirect, render_template, request, send_file, send_from_directory, url_for
from PIL import Image, UnidentifiedImageError
from werkzeug.utils import secure_filename

from modules.database import ScreeningDatabase
from modules.face_checker import compare_faces
from modules.forensics import analyze_image
from modules.ocr_validator import DOCUMENT_TYPES, analyze_document
from modules.reporting import build_screening_report, calculate_risk_assessment
from modules.samples import ensure_sample_documents


ROOT = Path(__file__).resolve().parent
INSTANCE = ROOT / "instance"
UPLOADS = INSTANCE / "uploads"
HEATMAPS = INSTANCE / "heatmaps"
ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png"}

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
app = Flask(__name__, instance_path=str(INSTANCE))
app.config.update(
    SECRET_KEY=os.environ.get("FLASK_SECRET_KEY", "local-prototype-change-this-key"),
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,
)
os.makedirs(INSTANCE, exist_ok=True)
os.makedirs(UPLOADS, exist_ok=True)
os.makedirs(HEATMAPS, exist_ok=True)
os.makedirs(ROOT / "static" / "uploads", exist_ok=True)
ensure_sample_documents(ROOT / "sample_docs")
database = ScreeningDatabase(INSTANCE / "screening.db")


def allowed_image(upload):
    extension = Path(secure_filename(upload.filename or "")).suffix.lower().lstrip(".")
    if extension not in ALLOWED_EXTENSIONS:
        return False
    try:
        image = Image.open(upload.stream)
        if image.width * image.height > 25_000_000:
            upload.stream.seek(0)
            return False
        image.verify()
        upload.stream.seek(0)
    except (UnidentifiedImageError, OSError, ValueError):
        upload.stream.seek(0)
        return False
    return True


def get_screening(screening_id):
    record = database.get_record(screening_id)
    if record is None:
        abort(404)
    record["risk_assessment"] = calculate_risk_assessment(record)
    record["risk_level"] = record["risk_assessment"]["tier"]
    record["forensics"]["risk_assessment"] = record["risk_assessment"]
    return record


@app.errorhandler(413)
def file_too_large(_error):
    flash("Each uploaded image must be 8 MB or smaller.", "error")
    return redirect(url_for("index"))


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        document = request.files.get("document")
        reference = request.files.get("reference")
        document_type = request.form.get("document_type", "")
        if not document or not document.filename:
            flash("Choose an identity document image to screen.", "error")
            return redirect(url_for("index"))
        if document_type not in DOCUMENT_TYPES:
            flash("Choose a supported document type.", "error")
            return redirect(url_for("index"))
        if not allowed_image(document):
            flash("The document must be a readable JPG or PNG image.", "error")
            return redirect(url_for("index"))
        if reference and reference.filename and not allowed_image(reference):
            flash("The reference face photo must be a readable JPG or PNG image.", "error")
            return redirect(url_for("index"))

        screening_id = uuid.uuid4().hex
        image_name = screening_id + Path(secure_filename(document.filename)).suffix.lower()
        image_path = UPLOADS / image_name
        document.save(image_path)
        reference_path = None
        if reference and reference.filename:
            reference_name = screening_id + "_reference" + Path(secure_filename(reference.filename)).suffix.lower()
            reference_path = UPLOADS / reference_name
            reference.save(reference_path)

        heatmap_name = screening_id + "_ela.png"
        heatmap_path = HEATMAPS / heatmap_name
        clone_name = screening_id + "_clones.png"
        clone_path = HEATMAPS / clone_name
        try:
            forensic = analyze_image(image_path, heatmap_path, clone_path)
            ocr_result = analyze_document(image_path, document_type)
            face_result = compare_faces(image_path, reference_path)
        except (OSError, ValueError) as error:
            logging.exception("Screening analysis failed")
            image_path.unlink(missing_ok=True)
            if reference_path:
                reference_path.unlink(missing_ok=True)
            heatmap_path.unlink(missing_ok=True)
            clone_path.unlink(missing_ok=True)
            flash("The image could not be analyzed. Please try another JPG or PNG.", "error")
            return redirect(url_for("index"))

        image_hash = forensic["image_hash"]
        duplicate = database.find_duplicate(ocr_result["fields"].get("id_number"), image_hash)
        record = {
            "id": screening_id,
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "document_type": ocr_result["detected_document_type"],
            "image_name": image_name,
            "heatmap_name": heatmap_name,
            "reference_name": reference_path.name if reference_path else None,
            "image_hash": image_hash,
            "risk_level": "",
            "forensics": forensic,
            "ocr": ocr_result,
            "face": face_result,
            "duplicate": duplicate,
        }
        record["risk_assessment"] = calculate_risk_assessment(record)
        record["risk_level"] = record["risk_assessment"]["tier"]
        record["forensics"]["risk_assessment"] = record["risk_assessment"]
        database.save_record(record)
        return redirect(url_for("result", screening_id=screening_id))

    return render_template("index.html", document_types=DOCUMENT_TYPES)


@app.route("/result/<screening_id>")
def result(screening_id):
    record = get_screening(screening_id)
    return render_template(
        "result.html",
        record=record,
        forensic_breakdown=record["risk_assessment"]["breakdown"],
    )


@app.route("/dashboard")
def dashboard():
    records = database.list_records()
    for record in records:
        record["risk_assessment"] = calculate_risk_assessment(record)
        record["risk_level"] = record["risk_assessment"]["tier"]
        record["forensics"]["risk_assessment"] = record["risk_assessment"]
    query = request.args.get("q", "").strip().casefold()
    selected_type = request.args.get("type", "")
    if query:
        records = [
            record for record in records
            if query in " ".join(
                str(value) for value in (
                    record["document_type"],
                    record["risk_level"],
                    record["ocr"]["fields"].get("name", ""),
                    record["ocr"]["fields"].get("id_number", ""),
                )
            ).casefold()
        ]
    if selected_type:
        records = [record for record in records if record["document_type"] == selected_type]
    return render_template(
        "dashboard.html",
        records=records,
        document_types=DOCUMENT_TYPES[1:],
        query=request.args.get("q", ""),
        selected_type=selected_type,
    )


@app.route("/report/<screening_id>")
def report(screening_id):
    record = get_screening(screening_id)
    report_bytes = build_screening_report(record)
    return send_file(io.BytesIO(report_bytes), mimetype="application/pdf", as_attachment=True,
                     download_name=f"screening-report-{screening_id[:8]}.pdf")


@app.route("/media/<kind>/<filename>")
def media(kind, filename):
    safe_name = secure_filename(filename)
    if safe_name != filename:
        abort(404)
    if kind == "upload":
        return send_from_directory(UPLOADS, safe_name)
    if kind == "heatmap":
        return send_from_directory(HEATMAPS, safe_name)
    if kind == "clone":
        return send_from_directory(HEATMAPS, safe_name)
    abort(404)


@app.route("/samples/<filename>")
def sample(filename):
    if filename not in {"valid_id.png", "tampered_id.png"}:
        abort(404)
    return send_from_directory(ROOT / "sample_docs", filename)


@app.route("/health")
def health():
    return {"status": "ok", "database": database.backend}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
