import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


RISK_WEIGHTS = {
    "ela_tampering": 15,
    "noise_consistency": 10,
    "copy_move": 15,
    "screen_recapture": 10,
    "metadata": 5,
    "face_background": 7,
    "checksum_date_logic": 20,
    "face_match": 5,
    "duplicate_record": 13,
}
STATUS_POINTS = {"pass": 0.0, "warning": 0.2, "suspicious": 1.0}
RISK_TIERS = {
    "low": "Low Risk",
    "moderate": "Moderate Risk – Manual Review",
    "high": "High Risk – Forgery Indicators Detected",
}


def build_forensic_breakdown(record):
    forensic_checks = record.get("forensics", {}).get("checks", {})
    ocr_checks = record.get("ocr", {}).get("checks", {})
    breakdown = []

    def add(name, key, fallback):
        source = forensic_checks.get(key, {})
        breakdown.append({
            "key": key,
            "name": name,
            "status": source.get("status", "warning"),
            "message": source.get("message", fallback),
            "score": source.get("score", 20),
            "weight": RISK_WEIGHTS[key],
        })

    add("ELA tampering & hotspots", "ela_tampering", "ELA hotspot analysis was not available.")
    add("Noise consistency", "noise_consistency", "Block noise comparison was not available.")
    add("Copy-move cloning", "copy_move", "ORB clone analysis was not available.")
    add("Screen recapture & glare", "screen_recapture", "FFT/glare analysis was not available.")
    add("Editing software metadata", "metadata", "Metadata inspection was not available.")
    add("Face/background lighting", "face_background", "Portrait/background comparison was not available.")

    semantic_checks = [
        ocr_checks.get("pan_semantic", {}),
        ocr_checks.get("aadhaar_checksum", {}),
        ocr_checks.get("date_logic", {}),
    ]
    statuses = [check.get("status", "pass") for check in semantic_checks]
    combined_status = (
        "suspicious" if "suspicious" in statuses
        else "warning" if "warning" in statuses
        else "pass"
    )
    semantic_messages = [
        check.get("message", "")
        for check in semantic_checks
        if check.get("status", "pass") != "pass" and check.get("message")
    ]
    breakdown.append({
        "key": "checksum_date_logic",
        "name": "Checksum & date logic",
        "status": combined_status,
        "message": " ".join(semantic_messages) if semantic_messages else "Applicable checksum and date logic checks passed.",
        "score": max((check.get("score", 0) for check in semantic_checks), default=0),
        "weight": RISK_WEIGHTS["checksum_date_logic"],
    })

    face = record.get("face", {})
    face_status = face.get("status", "")
    if face.get("similarity") is not None and face_status == "Possible match":
        status, message = "pass", f'Possible face match ({face["similarity"]}% histogram similarity).'
    elif face_status == "Low similarity":
        status, message = "suspicious", f'Low face similarity ({face.get("similarity")}%); verify images manually.'
    else:
        status = "warning"
        message = face_status or "Face comparison was not available."
    breakdown.append({
        "key": "face_match",
        "name": "Face match",
        "status": status,
        "message": message,
        "score": 65 if status == "suspicious" else 20 if status == "warning" else 0,
        "weight": RISK_WEIGHTS["face_match"],
    })

    duplicate = record.get("duplicate", {})
    is_duplicate = bool(duplicate.get("is_duplicate"))
    breakdown.append({
        "key": "duplicate_record",
        "name": "Duplicate record",
        "status": "suspicious" if is_duplicate else "pass",
        "message": (
            "Potential match found in prior screening records."
            if is_duplicate else "No matching prior ID number or image hash found."
        ),
        "score": 85 if is_duplicate else 0,
        "weight": RISK_WEIGHTS["duplicate_record"],
    })
    return breakdown


def calculate_risk_assessment(record):
    breakdown = build_forensic_breakdown(record)
    score = round(sum(
        entry["weight"] * STATUS_POINTS.get(entry["status"], STATUS_POINTS["warning"])
        for entry in breakdown
    ))
    if score < 10:
        tier = RISK_TIERS["low"]
    elif score < 50:
        tier = RISK_TIERS["moderate"]
    else:
        tier = RISK_TIERS["high"]
    return {"score": min(100, max(0, score)), "tier": tier, "breakdown": breakdown}


def build_screening_report(record):
    risk_assessment = record.get("risk_assessment")
    if not risk_assessment:
        risk_assessment = calculate_risk_assessment(record)
    risk_level = risk_assessment["tier"]
    response = io.BytesIO()
    document = SimpleDocTemplate(
        response,
        pagesize=letter,
        rightMargin=0.65 * inch,
        leftMargin=0.65 * inch,
    )
    styles = getSampleStyleSheet()
    story = [
        Paragraph("Identity Document Screening Report", styles["Title"]),
        Paragraph(
            "Preliminary automated assessment — human review is required for decisions.",
            styles["Normal"],
        ),
        Spacer(1, 16),
    ]
    fields = record["ocr"]["fields"]
    rows = [
        ["Screening reference", record["id"]],
        ["Screened at", record["created_at"]],
        ["Document type", record["document_type"]],
        ["Requested type", record["ocr"].get("requested_document_type", record["document_type"])],
        ["Preliminary risk", risk_level],
        ["Weighted risk score", f'{risk_assessment["score"]} / 100'],
        ["Name", fields.get("name") or "Not detected"],
        ["Date of birth", fields.get("dob") or "Not detected"],
        ["ID number", fields.get("id_number") or "Not detected"],
        ["Date of issue", fields.get("issue_date") or "Not detected"],
        ["Expiry / validity date", fields.get("expiry_date") or "Not detected"],
        ["OCR source", record["ocr"].get("engine", "Unknown")],
        ["Face comparison", record["face"]["status"]],
        ["Duplicate check", "Duplicate found" if record["duplicate"]["is_duplicate"] else "No duplicate found"],
        ["Image alteration score", f'{record["forensics"]["ela_score"]} / 100'],
        ["Blur score", f'{record["forensics"]["blur_score"]}'],
        ["Contrast score", f'{record["forensics"]["contrast_score"]}'],
    ]
    table = Table(rows, colWidths=[1.8 * inch, 4.8 * inch])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#edf2f7")),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#243247")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d7dee8")),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.extend([
        table,
        Spacer(1, 14),
        Paragraph("Forensic &amp; Forgery Detection Breakdown", styles["Heading2"]),
    ])
    breakdown_rows = [["Check", "Status", "Weight", "Explanation"]]
    for entry in risk_assessment["breakdown"]:
        breakdown_rows.append([
            entry["name"],
            entry["status"].title(),
            f'{entry["weight"]}%',
            Paragraph(entry["message"], styles["BodyText"]),
        ])
    breakdown_table = Table(
        breakdown_rows,
        colWidths=[1.35 * inch, 0.8 * inch, 0.55 * inch, 3.9 * inch],
        repeatRows=1,
    )
    breakdown_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#16324f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d7dee8")),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f9fc")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([breakdown_table, Spacer(1, 14), Paragraph("OCR field validation", styles["Heading2"])])
    checks = [
        [check.replace("_", " ").title(), "Pass" if info["passed"] else "Review", info["message"]]
        for check, info in record["ocr"]["checks"].items()
    ]
    check_table = Table(
        [["Check", "Outcome", "Details"]] + checks,
        colWidths=[1.5 * inch, 0.9 * inch, 4.2 * inch],
    )
    check_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#16324f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d7dee8")),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f9fc")]),
    ]))
    story.extend([
        check_table,
        Spacer(1, 14),
        Paragraph(
            "Academic prototype: automated indicators assist human reviewers and do not guarantee authenticity. "
            "Forensic, OCR, and face-comparison methods can produce false positives and false negatives.",
            styles["Italic"],
        ),
    ])
    document.build(story)
    return response.getvalue()
