import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, PngImagePlugin

from modules.forensics import _metadata_analysis, analyze_image
from modules.ocr_validator import parse_fields, validate
from modules.reporting import calculate_risk_assessment


class ForensicsTests(unittest.TestCase):
    def test_analysis_returns_scores_flags_and_heatmap(self):
        source = Path(__file__).resolve().parents[1] / "sample_docs" / "valid_id.png"
        with tempfile.TemporaryDirectory() as temporary_directory:
            heatmap = Path(temporary_directory) / "ela.png"
            result = analyze_image(source, heatmap)
            self.assertTrue(heatmap.is_file())
        expected_checks = {
            "ela_tampering",
            "noise_consistency",
            "copy_move",
            "screen_recapture",
            "metadata",
            "face_background",
        }
        self.assertEqual(set(result["checks"]), expected_checks)
        self.assertEqual(set(result["scores"]), expected_checks)
        self.assertTrue(all(0 <= score <= 100 for score in result["scores"].values()))
        self.assertTrue(all(isinstance(flag, str) for flag in result["risk_flags"]))

    def test_orb_flags_a_copied_patch_and_saves_visualization(self):
        rng = np.random.default_rng(42)
        image = np.full((640, 900, 3), 235, dtype=np.uint8)
        for _ in range(90):
            point = tuple(map(int, rng.integers([20, 20], [880, 620])))
            color = tuple(map(int, rng.integers(10, 220, size=3)))
            cv2.circle(image, point, int(rng.integers(2, 9)), color, -1)
        cv2.putText(
            image,
            "TEST DOCUMENT 1234",
            (40, 80),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.3,
            (10, 30, 50),
            3,
        )
        image[390:550, 560:740] = image[180:340, 100:280]
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "clone.png"
            cv2.imwrite(str(source), image)
            result = analyze_image(source, root / "ela.png", root / "clone-matches.png")
            self.assertTrue((root / "clone-matches.png").is_file())
        self.assertEqual(result["checks"]["copy_move"]["status"], "suspicious")

    def test_metadata_software_signature_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            image_path = Path(temporary_directory) / "edited.png"
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text("Software", "Adobe Photoshop")
            Image.new("RGB", (100, 100), "white").save(image_path, pnginfo=metadata)
            check = _metadata_analysis(image_path)
        self.assertEqual(check["status"], "suspicious")
        self.assertEqual(check["software_signatures"], ["photoshop"])

    def test_weighted_assessment_contains_every_forgery_signal(self):
        text = (
            "Name: ALEX SAMPLE\nDate of Birth: 14/08/1992\n"
            "PAN: DEMPS1234F\nDate of Issue: 01/01/2024"
        )
        ocr = {
            "fields": parse_fields(text),
            "checks": validate(parse_fields(text), "PAN Card", text),
        }
        record = {
            "forensics": {"checks": {}},
            "ocr": ocr,
            "face": {"status": "No reference face supplied", "similarity": None},
            "duplicate": {"is_duplicate": False},
        }
        assessment = calculate_risk_assessment(record)
        keys = {item["key"] for item in assessment["breakdown"]}
        self.assertEqual(
            keys,
            {
                "ela_tampering",
                "noise_consistency",
                "copy_move",
                "screen_recapture",
                "metadata",
                "face_background",
                "checksum_date_logic",
                "face_match",
                "duplicate_record",
            },
        )
        self.assertGreaterEqual(assessment["score"], 0)
        self.assertLessEqual(assessment["score"], 100)
        self.assertEqual(sum(item["weight"] for item in assessment["breakdown"]), 100)

    def test_weighted_assessment_assigns_risk_tiers(self):
        baseline = {
            "forensics": {"checks": {
                name: {"status": "pass", "message": "Passed", "score": 0}
                for name in (
                    "ela_tampering",
                    "noise_consistency",
                    "copy_move",
                    "screen_recapture",
                    "metadata",
                    "face_background",
                )
            }},
            "ocr": {"checks": {
                name: {"status": "pass", "passed": True, "message": "Passed"}
                for name in ("pan_semantic", "aadhaar_checksum", "date_logic")
            }},
            "face": {"status": "Possible match", "similarity": 90},
            "duplicate": {"is_duplicate": False},
        }
        self.assertEqual(calculate_risk_assessment(baseline)["tier"], "Low Risk")
        suspicious = {
            **baseline,
            "forensics": {"checks": {
                name: {"status": "suspicious", "message": "Flagged", "score": 80}
                for name in (
                    "ela_tampering",
                    "noise_consistency",
                    "copy_move",
                    "screen_recapture",
                    "metadata",
                    "face_background",
                )
            }},
            "duplicate": {"is_duplicate": True},
        }
        self.assertEqual(
            calculate_risk_assessment(suspicious)["tier"],
            "High Risk – Forgery Indicators Detected",
        )


if __name__ == "__main__":
    unittest.main()
