import hashlib
import logging
import re
from datetime import date, datetime
from pathlib import Path

from PIL import Image

from modules.samples import SAMPLE_OCR_TEXT


AUTO_DETECT_DOCUMENT_TYPE = "Auto-Detect Document Type"
DOCUMENT_TYPES = (
    AUTO_DETECT_DOCUMENT_TYPE,
    "Aadhaar Card (UIDAI)",
    "PAN Card",
    "Passport",
    "Driving License",
    "Voter ID (EPIC)",
    "Ration Card",
    "Employee / Corporate ID Card",
    "Student / University ID Card",
    "Bank Passbook / Statement ID",
    "Visa / Residence Permit",
    "General / Other Identity Document",
)

PAN_PATTERN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
AADHAAR_PATTERN = re.compile(r"^[0-9]{12}$")
PASSPORT_PATTERN = re.compile(r"^[A-Z][0-9]{7}$")
VOTER_PATTERN = re.compile(r"^[A-Z]{3}[0-9]{7}$")
DRIVING_LICENSE_PATTERN = re.compile(r"^[A-Z]{2}[0-9]{2}[0-9]{4}[0-9]{7}$")
ALPHANUMERIC_ID_PATTERN = re.compile(r"^[A-Z0-9]{5,24}$")

SAMPLE_FIELDS = {
    "Aadhaar Card (UIDAI)": ("UIDAI", "Aadhaar Number: 9876 5432 1096"),
    "PAN Card": ("INCOME TAX DEPARTMENT", "PAN: DEMPS1234F"),
    "Passport": ("REPUBLIC OF INDIA PASSPORT", "Passport No: N1234567"),
    "Driving License": ("DRIVING LICENCE", "Driving Licence No: MH12 2019 1234567"),
    "Voter ID (EPIC)": ("ELECTION COMMISSION OF INDIA EPIC", "EPIC No: ABC1234567"),
    "Ration Card": ("PUBLIC DISTRIBUTION SYSTEM", "Ration Card No: RC2026001234"),
    "Employee / Corporate ID Card": ("EMPLOYEE CORPORATE ID", "Employee ID: EMP2026001234"),
    "Student / University ID Card": ("STUDENT UNIVERSITY ID", "Student ID: STU2026001234"),
    "Bank Passbook / Statement ID": ("BANK PASSBOOK", "Account ID: BANK20260012"),
    "Visa / Residence Permit": ("VISA RESIDENCE PERMIT", "Permit No: INDV20260012"),
    "General / Other Identity Document": ("IDENTITY DOCUMENT", "ID Number: GEN2026001234"),
}
SAMPLE_DOB = "14/08/1992"
SAMPLE_VALIDITY = "31/12/2030"


def simulate_ocr(document_type):
    """Return clearly-labelled, fictional OCR text for a requested document type."""
    selected_type = document_type
    if selected_type == AUTO_DETECT_DOCUMENT_TYPE:
        selected_type = "PAN Card"
    heading, number_line = SAMPLE_FIELDS.get(
        selected_type, SAMPLE_FIELDS["General / Other Identity Document"]
    )
    lines = [
        "DEMO OCR FALLBACK — FICTIONAL SAMPLE DATA",
        heading,
        "Name: ALEX SAMPLE",
        f"Date of Birth: {SAMPLE_DOB}",
    ]
    if selected_type == "Passport":
        lines.append(number_line)
        lines.append(f"Date of Expiry: {SAMPLE_VALIDITY}")
    elif selected_type == "Driving License":
        lines.append(number_line)
        lines.append(f"Valid Until: {SAMPLE_VALIDITY}")
    elif selected_type == "Visa / Residence Permit":
        lines.append(number_line)
        lines.append(f"Valid Until: {SAMPLE_VALIDITY}")
    else:
        lines.append(number_line)
        lines.append(f"Date of Issue: 01/01/2024")
    lines.append("FOR DEMONSTRATION ONLY")
    return "\n".join(lines)


def extract_text(image_path, document_type=AUTO_DETECT_DOCUMENT_TYPE):
    try:
        import pytesseract

        with Image.open(image_path) as image:
            return pytesseract.image_to_string(image), "Tesseract OCR"
    except (ImportError, OSError, RuntimeError) as error:
        logging.warning("Tesseract OCR unavailable; using demo fallback: %s", error)
        digest = hashlib.sha256(Path(image_path).read_bytes()).hexdigest()
        if document_type == AUTO_DETECT_DOCUMENT_TYPE:
            for sample_name, text in SAMPLE_OCR_TEXT.items():
                sample_path = Path(__file__).resolve().parents[1] / "sample_docs" / sample_name
                if sample_path.exists() and hashlib.sha256(sample_path.read_bytes()).hexdigest() == digest:
                    return text, "Simulated sample OCR"
        return simulate_ocr(document_type), "Simulated OCR — fictional sample fields"


def parse_fields(text):
    fields = {
        "name": "",
        "surname": "",
        "dob": "",
        "id_number": "",
        "expiry_date": "",
        "issue_date": "",
    }
    patterns = {
        "name": r"(?im)^\s*name\s*[:\-]\s*(.+?)\s*$",
        "surname": r"(?im)^\s*surname\s*[:\-]\s*(.+?)\s*$",
        "dob": r"(?im)^\s*(?:date of birth|dob)\s*[:\-]\s*(.+?)\s*$",
        "id_number": (
            r"(?im)^\s*(?:id number|id no\.?|pan(?: number)?|aadhaar(?: number)?|"
            r"passport no\.?|driving licence no\.?|driving license no\.?|license no\.?|"
            r"licence no\.?|epic no\.?|voter id|ration card no\.?|employee id|student id|"
            r"account id|permit no\.?)\s*[:\-]\s*([A-Z0-9 /-]+)"
        ),
        "expiry_date": (
            r"(?im)^\s*(?:expiry date|date of expiry|expires?|valid until|validity|"
            r"valid through|date of validity)\s*[:\-]\s*(.+?)\s*$"
        ),
        "issue_date": r"(?im)^\s*(?:date of issue|issue date)\s*[:\-]\s*(.+?)\s*$",
    }
    for field, pattern in patterns.items():
        match = re.search(pattern, text)
        if match:
            value = re.sub(r"\s+", " ", match.group(1)).strip()
            fields[field] = value.upper() if field == "id_number" else value
    if not fields["id_number"]:
        candidates = (
            r"\b[A-Z]{5}\d{4}[A-Z]\b",
            r"\b[A-Z]{3}\d{7}\b",
            r"\b[A-Z]\d{7}\b",
            r"\b[A-Z]{2}[\s-]?\d{2}[\s-]?\d{4}[\s-]?\d{7}\b",
            r"\b\d{4}(?:[\s-]?\d{4}){2}\b",
        )
        for pattern in candidates:
            match = re.search(pattern, text.upper())
            if match:
                fields["id_number"] = match.group(0)
                break
    return fields


def check_date(value):
    if not value:
        return None
    normalized = re.sub(r"\s+", " ", value.strip())
    for fmt in (
        "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y",
        "%m/%d/%Y", "%m-%d-%Y", "%d.%m.%Y",
    ):
        try:
            return datetime.strptime(normalized, fmt).date()
        except ValueError:
            continue
    return None


def verhoeff_valid(number):
    """Check a numeric string with the Verhoeff checksum algorithm."""
    if not number or not number.isdigit():
        return False
    multiplication = (
        (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
        (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
        (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
        (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
        (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
        (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
        (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
        (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
        (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
        (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
    )
    permutation = (
        (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
        (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
        (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
        (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
        (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
        (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
        (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
        (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
    )
    checksum = 0
    for index, digit in enumerate(reversed(number)):
        checksum = multiplication[checksum][permutation[index % 8][int(digit)]]
    return checksum == 0


def _pan_semantic_check(pan_number, name, surname):
    category_names = {
        "P": "Individual",
        "C": "Company",
        "H": "Hindu Undivided Family",
        "F": "Firm",
        "A": "Association of Persons",
        "T": "Trust",
        "B": "Body of Individuals",
        "L": "Local Authority",
        "J": "Artificial Juridical Person",
        "G": "Government",
    }
    if not PAN_PATTERN.fullmatch(pan_number):
        return {
            "passed": False,
            "status": "warning",
            "message": "PAN semantic checks require a complete 10-character PAN.",
        }
    category = pan_number[3]
    if category not in category_names:
        return {
            "passed": False,
            "status": "suspicious",
            "message": f"PAN category character '{category}' is not a recognized category code.",
        }
    if category == "P":
        name_parts = (surname or name).strip().upper().split()
        expected_initial = name_parts[-1][0] if name_parts else ""
        compared_field = "surname"
    else:
        name_parts = name.strip().upper().split()
        expected_initial = name_parts[0][0] if name_parts else ""
        compared_field = "name"
    if not expected_initial:
        return {
            "passed": False,
            "status": "warning",
            "category": category_names[category],
            "message": "PAN category is valid, but no name was extracted for the fifth-character comparison.",
        }
    if pan_number[4] != expected_initial:
        return {
            "passed": False,
            "status": "suspicious",
            "category": category_names[category],
            "message": (
                f"PAN category is {category_names[category]}, but its fifth character does not match "
                f"the first letter of the extracted {compared_field}."
            ),
        }
    return {
        "passed": True,
        "status": "pass",
        "category": category_names[category],
        "message": f"PAN category and fifth-character {compared_field} initial are consistent.",
    }


def _date_logic_check(fields):
    raw_dates = {
        "date of birth": fields.get("dob", ""),
        "issue date": fields.get("issue_date", ""),
        "expiry date": fields.get("expiry_date", ""),
    }
    parsed = {name: check_date(value) for name, value in raw_dates.items()}
    invalid = [name for name, value in raw_dates.items() if value and parsed[name] is None]
    problems = []
    today = date.today()
    dob = parsed["date of birth"]
    issue = parsed["issue date"]
    expiry = parsed["expiry date"]
    if dob and dob > today:
        problems.append("Date of birth is in the future")
    if dob and issue and issue < dob:
        problems.append("Issue date is before date of birth")
    if expiry and expiry < today:
        problems.append("Expiry date has already passed")
    if problems:
        return {
            "passed": False,
            "status": "suspicious",
            "message": "; ".join(problems) + ".",
            "problems": problems,
            "unreadable_dates": invalid,
        }
    if invalid:
        return {
            "passed": False,
            "status": "warning",
            "message": "Could not parse: " + ", ".join(invalid) + ".",
            "problems": [],
            "unreadable_dates": invalid,
        }
    return {
        "passed": True,
        "status": "pass",
        "message": "No future DOB, pre-birth issue date, or expired validity date detected.",
        "problems": [],
        "unreadable_dates": [],
    }


def detect_document_type(text, id_number=""):
    upper_text = text.upper()
    compact_id = re.sub(r"[\s-]", "", id_number).upper()
    if "PASSPORT" in upper_text or "P<IND" in upper_text or re.search(r"\bP<[A-Z]{3}", upper_text):
        return "Passport"
    if "DRIVING LICENCE" in upper_text or "DRIVING LICENSE" in upper_text or DRIVING_LICENSE_PATTERN.fullmatch(compact_id):
        return "Driving License"
    if "ELECTION COMMISSION" in upper_text or "EPIC" in upper_text or VOTER_PATTERN.fullmatch(compact_id):
        return "Voter ID (EPIC)"
    if "UIDAI" in upper_text or "AADHAAR" in upper_text or AADHAAR_PATTERN.fullmatch(compact_id):
        return "Aadhaar Card (UIDAI)"
    if "INCOME TAX" in upper_text or "PERMANENT ACCOUNT NUMBER" in upper_text or PAN_PATTERN.fullmatch(compact_id):
        return "PAN Card"
    if "RATION CARD" in upper_text or "PUBLIC DISTRIBUTION" in upper_text:
        return "Ration Card"
    if "STUDENT" in upper_text or "UNIVERSITY" in upper_text:
        return "Student / University ID Card"
    if "EMPLOYEE" in upper_text or "CORPORATE" in upper_text:
        return "Employee / Corporate ID Card"
    if "PASSBOOK" in upper_text or "BANK STATEMENT" in upper_text:
        return "Bank Passbook / Statement ID"
    if "VISA" in upper_text or "RESIDENCE PERMIT" in upper_text:
        return "Visa / Residence Permit"
    return "General / Other Identity Document"


def _id_pattern_for(document_type):
    return {
        "Aadhaar Card (UIDAI)": AADHAAR_PATTERN,
        "Aadhaar Card": AADHAAR_PATTERN,
        "PAN Card": PAN_PATTERN,
        "Passport": PASSPORT_PATTERN,
        "Driving License": DRIVING_LICENSE_PATTERN,
        "Voter ID (EPIC)": VOTER_PATTERN,
        "Ration Card": ALPHANUMERIC_ID_PATTERN,
        "Employee / Corporate ID Card": ALPHANUMERIC_ID_PATTERN,
        "Student / University ID Card": ALPHANUMERIC_ID_PATTERN,
        "Bank Passbook / Statement ID": ALPHANUMERIC_ID_PATTERN,
        "Visa / Residence Permit": ALPHANUMERIC_ID_PATTERN,
        "General / Other Identity Document": ALPHANUMERIC_ID_PATTERN,
    }.get(document_type, ALPHANUMERIC_ID_PATTERN)


def validate(fields, document_type, text=""):
    if document_type == AUTO_DETECT_DOCUMENT_TYPE:
        document_type = detect_document_type(text, fields.get("id_number", ""))
    compact_id = re.sub(r"[\s-]", "", fields.get("id_number", "")).upper()
    id_valid = bool(compact_id and _id_pattern_for(document_type).fullmatch(compact_id))
    name = fields.get("name", "").strip()
    surname = fields.get("surname", "").strip()
    dob = check_date(fields.get("dob", ""))
    issue_date = check_date(fields.get("issue_date", ""))
    expiry = check_date(fields.get("expiry_date", ""))
    checks = {
        "id_format": {
            "passed": id_valid,
            "message": "Number matches expected format" if id_valid else "Missing or does not match expected format",
        },
        "name": {
            "passed": bool(name),
            "message": "Name detected" if name else "Name not detected by OCR",
        },
        "date_of_birth": {
            "passed": bool(dob),
            "message": "Valid date detected" if dob else "Date not detected or unreadable",
        },
    }
    if document_type == "PAN Card":
        checks["pan_semantic"] = _pan_semantic_check(compact_id, name, surname)
    else:
        checks["pan_semantic"] = {
            "passed": True,
            "status": "pass",
            "message": "Not applicable to this document type.",
        }
    if document_type in {"Aadhaar Card", "Aadhaar Card (UIDAI)"}:
        checksum_valid = bool(AADHAAR_PATTERN.fullmatch(compact_id) and verhoeff_valid(compact_id))
        checks["aadhaar_checksum"] = {
            "passed": checksum_valid,
            "status": "pass" if checksum_valid else "suspicious" if AADHAAR_PATTERN.fullmatch(compact_id) else "warning",
            "message": (
                "Aadhaar checksum is structurally valid."
                if checksum_valid
                else "Aadhaar Verhoeff checksum does not match."
                if AADHAAR_PATTERN.fullmatch(compact_id)
                else "Checksum requires a complete 12-digit Aadhaar number."
            ),
        }
    else:
        checks["aadhaar_checksum"] = {
            "passed": True,
            "status": "pass",
            "message": "Not applicable to this document type.",
        }
    checks["date_logic"] = _date_logic_check(fields)
    date_required_types = {
        "Ration Card",
        "Employee / Corporate ID Card",
        "Student / University ID Card",
        "Bank Passbook / Statement ID",
        "Visa / Residence Permit",
        "General / Other Identity Document",
    }
    if document_type in date_required_types:
        date_present = bool(dob or issue_date or (expiry and expiry >= date.today()))
        checks["date_or_validity"] = {
            "passed": date_present,
            "message": (
                "A valid date or current validity was detected"
                if date_present else "A readable date or current validity is required"
            ),
        }
    if document_type in {"Passport", "Driving License", "Visa / Residence Permit"}:
        expiry_valid = bool(expiry and expiry >= date.today())
        checks["expiry"] = {
            "passed": expiry_valid,
            "message": (
                "Expiry date is current" if expiry_valid
                else "Expiry date is expired" if expiry
                else "Expiry date not detected or unreadable"
            ),
        }
    else:
        checks["expiry"] = {"passed": True, "message": "Not applicable for this document type"}
    return checks


def analyze_document(image_path, document_type):
    text, engine = extract_text(image_path, document_type)
    fields = parse_fields(text)
    detected_type = (
        detect_document_type(text, fields.get("id_number", ""))
        if document_type == AUTO_DETECT_DOCUMENT_TYPE else document_type
    )
    return {
        "text": text,
        "engine": engine,
        "fields": fields,
        "requested_document_type": document_type,
        "detected_document_type": detected_type,
        "checks": validate(fields, detected_type, text),
    }
