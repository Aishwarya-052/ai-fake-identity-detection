import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from modules.ocr_validator import (
    AUTO_DETECT_DOCUMENT_TYPE,
    DOCUMENT_TYPES,
    analyze_document,
    detect_document_type,
    parse_fields,
    simulate_ocr,
    validate,
)


class OCRValidatorTests(unittest.TestCase):
    def test_extracts_labeled_fields_and_accepts_pan_format(self):
        fields = parse_fields(
            "Name: ALEX SAMPLE\nDate of Birth: 14/08/1992\nPAN: DEMPS1234F\nExpiry Date: 31/12/2030"
        )
        self.assertEqual(fields["name"], "ALEX SAMPLE")
        self.assertEqual(fields["dob"], "14/08/1992")
        self.assertEqual(fields["id_number"], "DEMPS1234F")
        self.assertTrue(validate(fields, "PAN Card")["id_format"]["passed"])
        self.assertTrue(validate(fields, "PAN Card")["pan_semantic"]["passed"])

    def test_rejects_malformed_id_and_expired_passport(self):
        fields = {
            "name": "JAMIE EXAMPLE",
            "dob": "02/04/1987",
            "id_number": "BAD123",
            "expiry_date": "01/01/2000",
        }
        checks = validate(fields, "Passport")
        self.assertFalse(checks["id_format"]["passed"])
        self.assertFalse(checks["expiry"]["passed"])

    def test_aadhaar_format_ignores_spaces(self):
        fields = {"name": "", "dob": "", "id_number": "1234 5678 9012", "expiry_date": ""}
        self.assertTrue(validate(fields, "Aadhaar Card")["id_format"]["passed"])

    def test_detects_common_document_types_from_ocr_markers(self):
        examples = {
            "UIDAI Aadhaar Number: 9876 5432 1096": "Aadhaar Card (UIDAI)",
            "INCOME TAX DEPARTMENT PAN: DEMPS1234F": "PAN Card",
            "REPUBLIC OF INDIA PASSPORT": "Passport",
            "DRIVING LICENCE": "Driving License",
            "ELECTION COMMISSION EPIC ABC1234567": "Voter ID (EPIC)",
            "PUBLIC DISTRIBUTION RATION CARD": "Ration Card",
            "STUDENT UNIVERSITY ID": "Student / University ID Card",
            "EMPLOYEE CORPORATE ID": "Employee / Corporate ID Card",
            "BANK PASSBOOK": "Bank Passbook / Statement ID",
            "VISA RESIDENCE PERMIT": "Visa / Residence Permit",
        }
        for text, expected in examples.items():
            with self.subTest(expected=expected):
                self.assertEqual(detect_document_type(text), expected)

    def test_simulated_ocr_fields_pass_their_document_rules(self):
        for document_type in DOCUMENT_TYPES[1:]:
            with self.subTest(document_type=document_type):
                fields = parse_fields(simulate_ocr(document_type))
                checks = validate(fields, document_type)
                self.assertTrue(checks["name"]["passed"])
                self.assertTrue(checks["id_format"]["passed"], fields)
                self.assertTrue(checks.get("date_or_validity", {"passed": True})["passed"])
                self.assertTrue(checks["expiry"]["passed"])

    def test_auto_detect_runs_detected_document_format_rule(self):
        text = "INCOME TAX DEPARTMENT\nName: ALEX SAMPLE\nPAN: DEMPS1234F\nDate of Birth: 14/08/1992"
        fields = parse_fields(text)
        detected = detect_document_type(text, fields["id_number"])
        self.assertEqual(detected, "PAN Card")
        self.assertTrue(validate(fields, detected, text)["id_format"]["passed"])
        self.assertTrue(validate(fields, detected, text)["pan_semantic"]["passed"])

    def test_driving_license_rule_accepts_flexible_separators(self):
        fields = {
            "name": "ALEX SAMPLE",
            "dob": "14/08/1992",
            "id_number": "MH-12-2019-1234567",
            "expiry_date": "31/12/2030",
            "issue_date": "",
        }
        checks = validate(fields, "Driving License")
        self.assertTrue(checks["id_format"]["passed"])
        self.assertTrue(checks["expiry"]["passed"])

    def test_aadhaar_verhoeff_checksum_and_date_logic(self):
        valid = {"name": "ALEX SAMPLE", "dob": "14/08/1992", "id_number": "987654321096"}
        invalid = {**valid, "id_number": "987654321095"}
        self.assertTrue(validate(valid, "Aadhaar Card (UIDAI)")["aadhaar_checksum"]["passed"])
        self.assertEqual(
            validate(invalid, "Aadhaar Card (UIDAI)")["aadhaar_checksum"]["status"],
            "suspicious",
        )
        inconsistent_dates = {
            **valid,
            "dob": "14/08/2030",
            "issue_date": "01/01/2029",
            "expiry_date": "01/01/2020",
        }
        date_check = validate(inconsistent_dates, "Passport")["date_logic"]
        self.assertEqual(date_check["status"], "suspicious")
        self.assertEqual(len(date_check["problems"]), 3)

    def test_selected_type_gets_simulated_ocr_when_tesseract_fails(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "document.png"
            Image.new("RGB", (20, 20), "white").save(image_path)
            with patch("pytesseract.image_to_string", side_effect=RuntimeError("not installed")):
                result = analyze_document(image_path, "Voter ID (EPIC)")
        self.assertEqual(result["engine"], "Simulated OCR — fictional sample fields")
        self.assertEqual(result["fields"]["id_number"], "ABC1234567")
        self.assertTrue(result["checks"]["id_format"]["passed"])
        self.assertEqual(result["detected_document_type"], "Voter ID (EPIC)")


if __name__ == "__main__":
    unittest.main()
