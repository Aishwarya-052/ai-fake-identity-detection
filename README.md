# ClearID — Identity Document Screening Prototype

ClearID is a local Flask prototype for preliminary identity-document screening. It brings image-forensics signals, OCR extraction, document-specific rules, optional face comparison, duplicate detection, and downloadable PDF reporting into one review workflow.

> **Academic prototype:** automated indicators assist human reviewers and do not guarantee authenticity. They can produce false positives and false negatives and must not be used as sole proof of identity.

## Features

- **Multi-document OCR:** Aadhaar, PAN, passport, driving licence, EPIC voter ID, ration card, employee/corporate ID, student/university ID, bank passbook/statement ID, visa/residence permit, and general identity documents. Includes OCR-keyword and ID-pattern auto-detection.
- **Image forensics:** ELA heatmap and hotspot localization, block-wise noise consistency, ORB copy-move matching and annotated visualization, FFT periodicity and glare indicators for recapture, EXIF/software metadata inspection, and portrait/background lighting comparison.
- **Rule and checksum validation:** Document-number formats, PAN category and name-initial consistency, Aadhaar Verhoeff checksum, and DOB/issue/expiry date logic.
- **Face comparison:** Optional comparison against an authorized reference photo using detected faces and histogram similarity.
- **Duplicate detection:** Checks prior screening records for matching ID numbers and image hashes.
- **Risk reporting:** Weighted 0–100 screening score and risk tier, with a detailed results breakdown and a ReportLab PDF report.
- **Screening history:** Search and filter prior local screening records.

## Tech stack

- Python 3.12+
- Flask, HTML5, CSS3
- Pillow, NumPy, OpenCV (`opencv-python-headless`), pytesseract
- SQLite fallback; optional MySQL with `mysql-connector-python`
- ReportLab PDF generation

## Setup

1. Install Python 3.12 or newer.
2. From the project root, install packages:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Start the local development server:

   ```powershell
   python app.py
   ```

4. Open [http://127.0.0.1:5000](http://127.0.0.1:5000).

Tesseract is optional. If its executable is unavailable, ClearID labels its OCR output as simulated fictional sample data for the selected document type. Simulated values are not extracted from the uploaded image.

The app tries MySQL using `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, and `MYSQL_DATABASE`. If MySQL is unavailable, it automatically uses `instance/screening.db`. Create the MySQL database with `schema.sql` if you want to use MySQL, or set `USE_MYSQL=0` to explicitly use SQLite.

Two fictional, demonstration-only images are generated in `sample_docs/` and are available from the upload page.

## Deploy on Render

Connect this GitHub repository in Render and create a Blueprint from `render.yaml`. The blueprint installs `requirements.txt` and starts the service with `gunicorn app:app`; the Flask development server also binds to `0.0.0.0` and uses Render's `PORT` when run directly.

The blueprint defaults to SQLite as requested. Render's local filesystem is ephemeral by default, so use a managed MySQL database (configure the `MYSQL_*` variables and enable `USE_MYSQL`) or an appropriately persistent disk if screening records and uploaded files must survive redeploys.

## Development checks

Run the unit tests and syntax check with:

```powershell
python -m unittest discover -s tests -v
python -m compileall -q app.py modules tests
```

Use synthetic documents only during development. Uploaded images and screening data are stored locally; restrict access to this prototype and remove local records and files when no longer needed.
