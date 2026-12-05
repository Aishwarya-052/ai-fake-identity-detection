import hashlib
import logging
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageEnhance, ExifTags


EDITING_SOFTWARE = ("photoshop", "gimp", "canva", "picsart", "snapseed", "lightroom")


def _check(status, score, message, **details):
    return {
        "status": status,
        "score": round(float(np.clip(score, 0, 100)), 1),
        "risk_flag": status == "suspicious",
        "message": message,
        **details,
    }


def _ela_analysis(image, heatmap_path):
    recompressed_path = heatmap_path.with_name(heatmap_path.stem + "_recompressed.jpg")
    try:
        image.save(recompressed_path, format="JPEG", quality=90)
        with Image.open(recompressed_path) as compressed:
            difference = ImageChops.difference(image, compressed.convert("RGB"))
            extrema = difference.getextrema()
            maximum = max(channel[1] for channel in extrema) or 1
            ela_image = ImageEnhance.Brightness(difference).enhance(255 / maximum)
            ela_gray = np.asarray(ela_image.convert("L"), dtype=np.uint8)
    finally:
        recompressed_path.unlink(missing_ok=True)

    p95 = float(np.percentile(ela_gray, 95))
    threshold = max(45.0, float(np.percentile(ela_gray, 99)))
    hotspot_mask = np.where(ela_gray >= threshold, 255, 0).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(hotspot_mask, 8)
    min_area = max(18, int(ela_gray.size * 0.00015))
    regions = [
        {
            "x": int(stats[index, cv2.CC_STAT_LEFT]),
            "y": int(stats[index, cv2.CC_STAT_TOP]),
            "width": int(stats[index, cv2.CC_STAT_WIDTH]),
            "height": int(stats[index, cv2.CC_STAT_HEIGHT]),
            "area": int(stats[index, cv2.CC_STAT_AREA]),
        }
        for index in range(1, count)
        if stats[index, cv2.CC_STAT_AREA] >= min_area
    ]
    regions.sort(key=lambda region: region["area"], reverse=True)
    hotspot_ratio = float(np.count_nonzero(hotspot_mask)) / ela_gray.size
    largest_region_ratio = (regions[0]["area"] / ela_gray.size) if regions else 0
    if hotspot_ratio >= 0.025 or largest_region_ratio >= 0.015:
        status = "suspicious"
        message = "Concentrated high-error regions found; inspect highlighted areas for localized edits."
        score = min(100, 55 + hotspot_ratio * 900 + largest_region_ratio * 700)
    elif hotspot_ratio >= 0.008 or p95 >= 55:
        status = "warning"
        message = "Some ELA variation is present; compression and image content can also cause this."
        score = min(65, 20 + hotspot_ratio * 900 + p95 * 0.2)
    else:
        status = "pass"
        message = "No unusually concentrated ELA hotspots detected by this heuristic."
        score = min(25, p95 * 0.4)

    heatmap = cv2.cvtColor(ela_gray, cv2.COLOR_GRAY2BGR)
    for region in regions[:20]:
        cv2.rectangle(
            heatmap,
            (region["x"], region["y"]),
            (region["x"] + region["width"], region["y"] + region["height"]),
            (0, 0, 255),
            2,
        )
    heatmap_path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(heatmap_path), heatmap):
        raise OSError("Could not save the ELA heatmap")
    return {
        "image": ela_image,
        "p95": p95,
        "hotspot_ratio": hotspot_ratio,
        "regions": regions[:20],
        "check": _check(
            status,
            score,
            message,
            hotspot_count=len(regions),
            hotspot_ratio=round(hotspot_ratio, 5),
            regions=regions[:20],
            threshold=round(threshold, 1),
        ),
    }


def _noise_analysis(gray):
    if min(gray.shape) < 12:
        return _check("warning", 15, "Image is too small for block noise comparison."), []
    median = cv2.medianBlur(gray, 3)
    residual = cv2.absdiff(gray, median).astype(np.float32)
    laplacian = cv2.Laplacian(gray, cv2.CV_32F)
    height, width = gray.shape
    rows = np.array_split(np.arange(height), 4)
    columns = np.array_split(np.arange(width), 4)
    variances = []
    laplacian_variances = []
    for row_slice in rows:
        for column_slice in columns:
            block = residual[np.ix_(row_slice, column_slice)]
            variances.append(float(np.var(block)))
            laplacian_block = laplacian[np.ix_(row_slice, column_slice)]
            laplacian_variances.append(float(np.var(laplacian_block)))
    variance_array = np.asarray(variances, dtype=np.float64)
    median_variance = float(np.median(variance_array))
    maximum_variance = float(np.max(variance_array))
    mean_variance = float(np.mean(variance_array))
    coefficient = float(np.std(variance_array) / (mean_variance + 1e-6))
    ratio = maximum_variance / (median_variance + 1e-6)
    if coefficient >= 1.8 and ratio >= 4.5 and maximum_variance >= 36:
        status, message = "suspicious", "Local noise levels vary sharply across image blocks; a splice is possible."
        score = min(100, 55 + coefficient * 9 + ratio * 2)
    elif coefficient >= 1.0 and ratio >= 2.8 and maximum_variance >= 16:
        status, message = "warning", "Noise differs between some blocks; capture and texture can also cause variation."
        score = min(65, 25 + coefficient * 9 + ratio * 2)
    else:
        status, message = "pass", "Noise levels are reasonably consistent across the sampled blocks."
        score = min(25, coefficient * 12)
    return (
        _check(
            status,
            score,
            message,
            grid="4x4",
            local_variances=[round(value, 2) for value in variances],
            laplacian_variances=[round(value, 2) for value in laplacian_variances],
            coefficient_of_variation=round(coefficient, 3),
            max_to_median_ratio=round(ratio, 3),
        ),
        variances,
    )


def _clone_analysis(image_bgr, clone_path=None):
    empty = _check("pass", 0, "No convincing non-adjacent clone matches detected.", match_count=0)
    if not hasattr(cv2, "ORB_create"):
        return _check("warning", 15, "ORB feature matching is unavailable in this OpenCV build.", match_count=0), None
    try:
        gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
        detector = cv2.ORB_create(nfeatures=3000, scaleFactor=1.2, nlevels=8)
        keypoints, descriptors = detector.detectAndCompute(gray, None)
        if descriptors is None or len(keypoints) < 12:
            return empty, None
        matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
        neighbours = matcher.knnMatch(descriptors, descriptors, k=min(6, len(descriptors)))
    except (cv2.error, AttributeError) as error:
        logging.warning("Clone feature analysis unavailable: %s", error)
        return _check("warning", 15, "Clone feature matching could not run on this image.", match_count=0), None

    height, width = gray.shape
    minimum_separation = max(28, int(min(gray.shape) * 0.12))
    candidates = []
    seen = set()
    for query_matches in neighbours:
        match = next(
            (candidate for candidate in query_matches if candidate.queryIdx != candidate.trainIdx),
            None,
        )
        if match is None:
            continue
        pair = tuple(sorted((match.queryIdx, match.trainIdx)))
        if pair in seen or match.queryIdx == match.trainIdx or match.distance > 36:
            continue
        seen.add(pair)
        first = keypoints[match.queryIdx].pt
        second = keypoints[match.trainIdx].pt
        dx, dy = second[0] - first[0], second[1] - first[1]
        if np.hypot(dx, dy) < minimum_separation:
            continue
        if dx < 0 or (dx == 0 and dy < 0):
            dx, dy = -dx, -dy
            first, second = second, first
        candidates.append((match, first, second, dx, dy))

    if not candidates:
        return empty, None
    bin_size = 5
    bins = {}
    for candidate in candidates:
        key = (round(candidate[3] / bin_size), round(candidate[4] / bin_size))
        bins.setdefault(key, []).append(candidate)
    radius = max(24, int(min(gray.shape) * 0.06))
    clusters = []
    for group in bins.values():
        for center in [candidate[1] for candidate in group]:
            cluster = [
                candidate for candidate in group
                if np.hypot(candidate[1][0] - center[0], candidate[1][1] - center[1]) <= radius
            ]
            if len(cluster) < max(6, len(clusters)):
                continue
            source_points = np.asarray([candidate[1] for candidate in cluster])
            target_points = np.asarray([candidate[2] for candidate in cluster])
            source_extent = np.ptp(source_points, axis=0)
            target_extent = np.ptp(target_points, axis=0)
            localized = (
                source_extent[0] >= width * 0.015
                and source_extent[1] >= height * 0.035
                and target_extent[0] >= width * 0.015
                and target_extent[1] >= height * 0.035
            )
            if localized:
                clusters = cluster
                break
        if clusters:
            break
    count = len(clusters)
    if count >= 6:
        status = "suspicious"
        message = "Repeated ORB features align at a common non-adjacent offset; inspect possible clone/cover regions."
        score = min(100, 55 + count * 2)
    elif count >= 3:
        status = "warning"
        message = "A few similar non-adjacent features were found, but evidence is inconclusive."
        score = 20 + count * 5
    else:
        return empty, None

    annotated_name = None
    if clone_path is not None:
        annotated = image_bgr.copy()
        for _match, first, second, _dx, _dy in clusters[:20]:
            start = tuple(int(round(value)) for value in first)
            end = tuple(int(round(value)) for value in second)
            cv2.circle(annotated, start, 5, (0, 0, 255), 2)
            cv2.circle(annotated, end, 5, (0, 165, 255), 2)
            cv2.line(annotated, start, end, (0, 0, 255), 1)
        clone_path.parent.mkdir(parents=True, exist_ok=True)
        if not cv2.imwrite(str(clone_path), annotated):
            raise OSError("Could not save the clone-match visualization")
        annotated_name = clone_path.name
    return _check(status, score, message, match_count=count, annotated_image=annotated_name), annotated_name


def _recapture_analysis(gray, color):
    original_height, original_width = gray.shape
    scale = min(1.0, 768 / max(original_height, original_width))
    if scale < 1:
        analysis_gray = cv2.resize(
            gray,
            (max(1, int(original_width * scale)), max(1, int(original_height * scale))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        analysis_gray = gray
    height, width = analysis_gray.shape
    centered = analysis_gray.astype(np.float32) - cv2.GaussianBlur(
        analysis_gray, (0, 0), 2.0
    ).astype(np.float32)
    spectrum = np.fft.fftshift(np.fft.fft2(centered))
    magnitude = np.log1p(np.abs(spectrum))
    y, x = np.ogrid[:height, :width]
    center_y, center_x = height // 2, width // 2
    radius = np.sqrt(((y - center_y) / max(height, 1)) ** 2 + ((x - center_x) / max(width, 1)) ** 2)
    high_frequency = magnitude[(radius >= 0.18) & (radius <= 0.48)]
    if high_frequency.size:
        median = float(np.median(high_frequency))
        mad = float(np.median(np.abs(high_frequency - median))) + 1e-6
        peak_level = float(np.percentile(high_frequency, 99.9))
        periodicity_score = float(np.clip((peak_level - median) / mad * 2.3, 0, 100))
    else:
        periodicity_score = 0.0
    hsv = cv2.cvtColor(color, cv2.COLOR_BGR2HSV)
    glare_mask = (gray >= 250) & (hsv[:, :, 1] <= 22)
    glare_ratio = float(np.count_nonzero(glare_mask)) / glare_mask.size
    if periodicity_score >= 78 or glare_ratio >= 0.25:
        status, message = "suspicious", "Strong periodic screen/print or clipped-highlight signal; review capture conditions."
        score = min(100, 55 + (periodicity_score - 70) * 0.5 + glare_ratio * 70)
    elif periodicity_score >= 42 or glare_ratio >= 0.08:
        status, message = "warning", "Some recapture or highlight indicators are present; not specific to presentation attacks."
        score = min(65, 20 + periodicity_score * 0.35 + glare_ratio * 50)
    else:
        status, message = "pass", "No strong periodic recapture or specular-highlight signal detected."
        score = min(25, periodicity_score * 0.2 + glare_ratio * 20)
    return _check(
        status,
        score,
        message,
        fft_periodicity_score=round(periodicity_score, 2),
        glare_ratio=round(glare_ratio, 5),
        fft_analysis_dimensions=[width, height],
    )


def _metadata_analysis(image_path):
    try:
        with Image.open(image_path) as image:
            info_values = [str(value) for value in image.info.values() if isinstance(value, (str, bytes))]
            exif = image.getexif()
            tags = {ExifTags.TAGS.get(key, str(key)): value for key, value in exif.items()}
            if "Software" in tags:
                info_values.append(str(tags["Software"]))
            if "Software" in image.info:
                info_values.append(str(image.info["Software"]))
            metadata_present = bool(exif or image.info)
    except (OSError, ValueError) as error:
        logging.warning("Image metadata could not be read: %s", error)
        return _check("warning", 20, "Metadata could not be read from the uploaded file.", software_signatures=[])

    metadata_text = " ".join(info_values).casefold()
    signatures = sorted({signature for signature in EDITING_SOFTWARE if signature in metadata_text})
    if signatures:
        return _check(
            "suspicious",
            75,
            "Editing software signature found in image metadata; editing history requires review.",
            software_signatures=signatures,
            metadata_present=metadata_present,
        )
    if not metadata_present:
        return _check(
            "warning",
            18,
            "No usable EXIF or image metadata found; absence is common and cannot establish tampering.",
            software_signatures=[],
            metadata_present=False,
        )
    return _check(
        "pass",
        0,
        "No listed editing-software signature found; metadata can be removed or altered.",
        software_signatures=[],
        metadata_present=True,
    )


def _face_background_analysis(rgb):
    height, width, _ = rgb.shape
    if height < 20 or width < 20:
        return _check("warning", 15, "Image is too small for a portrait/background lighting comparison.")
    x1, x2 = int(width * 0.66), int(width * 0.94)
    y1, y2 = int(height * 0.22), int(height * 0.78)
    portrait = rgb[y1:y2, x1:x2].astype(np.float32)
    background = np.concatenate(
        [
            rgb[: max(1, int(height * 0.12)), :, :].reshape(-1, 3),
            rgb[int(height * 0.88):, :, :].reshape(-1, 3),
            rgb[:, : max(1, int(width * 0.08)), :].reshape(-1, 3),
        ],
        axis=0,
    ).astype(np.float32)
    portrait_mean = portrait.mean(axis=(0, 1))
    background_mean = background.mean(axis=0)
    brightness_delta = abs(float(np.mean(portrait_mean) - np.mean(background_mean)))
    color_delta = float(np.linalg.norm(portrait_mean - background_mean))
    if brightness_delta >= 95 or color_delta >= 145:
        status, message = "suspicious", "Portrait-area lighting/color differs sharply from the document background; inspect for compositing."
        score = min(100, 55 + brightness_delta * 0.2 + color_delta * 0.1)
    elif brightness_delta >= 55 or color_delta >= 85:
        status, message = "warning", "Portrait/background lighting differs; natural photos and card layouts can cause this."
        score = min(65, 20 + brightness_delta * 0.25 + color_delta * 0.12)
    else:
        status, message = "pass", "No extreme portrait/background lighting or color discontinuity detected."
        score = min(25, brightness_delta * 0.12 + color_delta * 0.05)
    return _check(
        status,
        score,
        message,
        portrait_region={"x": x1, "y": y1, "width": x2 - x1, "height": y2 - y1},
        brightness_delta=round(brightness_delta, 2),
        color_delta=round(color_delta, 2),
        method="fixed central-right portrait-area heuristic; not face segmentation",
    )


def analyze_image(image_path, heatmap_path, clone_path=None):
    image_path = Path(image_path)
    heatmap_path = Path(heatmap_path)
    with Image.open(image_path) as source:
        image = source.convert("RGB")
        ela = _ela_analysis(image, heatmap_path)
        rgb = np.asarray(image)

    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    contrast_score = float(gray.std())
    noise_check, noise_variances = _noise_analysis(gray)
    clone_check, clone_visualization = _clone_analysis(bgr, clone_path)
    recapture_check = _recapture_analysis(gray, bgr)
    metadata_check = _metadata_analysis(image_path)
    face_background_check = _face_background_analysis(rgb)
    checks = {
        "ela_tampering": ela["check"],
        "noise_consistency": noise_check,
        "copy_move": clone_check,
        "screen_recapture": recapture_check,
        "metadata": metadata_check,
        "face_background": face_background_check,
    }
    image_hash = hashlib.sha256(image_path.read_bytes()).hexdigest()

    if blur_score < 35:
        logging.info("Low sharpness score on uploaded document")
    return {
        "ela_score": min(100.0, round(ela["p95"] * 2.0, 1)),
        "ela_mean": round(float(np.asarray(ela["image"].convert("L")).mean()), 2),
        "ela_95th_percentile": round(ela["p95"], 2),
        "ela_hotspot_ratio": round(ela["hotspot_ratio"], 5),
        "hotspot_regions": ela["regions"],
        "noise_variances": [round(value, 2) for value in noise_variances],
        "clone_visualization": clone_visualization,
        "blur_score": round(blur_score, 2),
        "contrast_score": round(contrast_score, 2),
        "image_hash": image_hash,
        "checks": checks,
        "scores": {name: check["score"] for name, check in checks.items()},
        "risk_flags": [name for name, check in checks.items() if check["risk_flag"]],
    }
