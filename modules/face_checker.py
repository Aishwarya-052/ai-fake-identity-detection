import logging
from pathlib import Path

import cv2
import numpy as np


def detect_face(image_path):
    image = cv2.imread(str(image_path))
    if image is None:
        return None
    if not hasattr(cv2, "CascadeClassifier"):
        logging.warning("Haar cascade detection is unavailable in this OpenCV build")
        return None
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    detector = cv2.CascadeClassifier(str(cascade_path))
    if detector.empty():
        logging.error("OpenCV Haar cascade could not be loaded")
        return None
    faces = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(30, 30))
    if len(faces) == 0:
        return None
    x, y, width, height = max(faces, key=lambda face: face[2] * face[3])
    return cv2.resize(image[y:y + height, x:x + width], (128, 128))


def histogram(face):
    hsv = cv2.cvtColor(face, cv2.COLOR_BGR2HSV)
    result = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
    cv2.normalize(result, result, alpha=0, beta=1, norm_type=cv2.NORM_MINMAX)
    return result


def compare_faces(document_path, reference_path=None):
    if not hasattr(cv2, "CascadeClassifier"):
        return {"detected": False, "status": "Face detection unavailable in this OpenCV build", "similarity": None}
    document_face = detect_face(document_path)
    if document_face is None:
        return {"detected": False, "status": "No face detected", "similarity": None}
    if not reference_path:
        return {"detected": True, "status": "Face detected — no reference supplied", "similarity": None}
    reference_face = detect_face(reference_path)
    if reference_face is None:
        return {"detected": True, "status": "Reference face not detected", "similarity": None}
    distance = cv2.compareHist(histogram(document_face), histogram(reference_face), cv2.HISTCMP_BHATTACHARYYA)
    similarity = round(max(0.0, min(100.0, (1.0 - distance) * 100)), 1)
    status = "Possible match" if similarity >= 72 else "Low similarity"
    return {"detected": True, "status": status, "similarity": similarity}
