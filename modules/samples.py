from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


SAMPLE_OCR_TEXT = {
    "valid_id.png": (
        "DEMO IDENTITY CARD\nName: ALEX SAMPLE\nDate of Birth: 14/08/1992\n"
        "PAN: DEMPS1234F\nExpiry Date: 31/12/2030\nFOR DEMONSTRATION ONLY"
    ),
    "tampered_id.png": (
        "DEMO IDENTITY CARD\nName: JAMIE EXAMPLE\nDate of Birth: 02/04/1987\n"
        "PAN: FAKEA1234Z\nExpiry Date: 31/12/2030\nFOR DEMONSTRATION ONLY"
    ),
}


def ensure_sample_documents(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        font = ImageFont.truetype("arial.ttf", 22)
        small_font = ImageFont.truetype("arial.ttf", 15)
    except OSError:
        font = ImageFont.load_default()
        small_font = font
    cards = [
        ("valid_id.png", "ALEX SAMPLE", "14/08/1992", "PAN: DEMPS1234F", "#e7f2ef", False),
        ("tampered_id.png", "JAMIE EXAMPLE", "02/04/1987", "PAN: FAKEA1234Z", "#f6e8e5", True),
    ]
    for filename, name, dob, number, tint, altered in cards:
        target = directory / filename
        if target.exists():
            continue
        image = Image.new("RGB", (900, 520), "#ffffff")
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((24, 24, 876, 496), radius=24, fill=tint, outline="#1c4560", width=4)
        draw.rectangle((30, 30, 870, 100), fill="#16324f")
        draw.text((54, 51), "DEMO IDENTITY CARD", fill="#ffffff", font=font)
        draw.text((55, 142), "Name: " + name, fill="#192b3a", font=font)
        draw.text((55, 205), "Date of Birth: " + dob, fill="#192b3a", font=font)
        draw.text((55, 268), number, fill="#192b3a", font=font)
        draw.text((55, 331), "Expiry Date: 31/12/2030", fill="#192b3a", font=font)
        draw.rounded_rectangle((690, 140, 815, 300), radius=12, fill="#c6d7dc")
        draw.ellipse((730, 165, 775, 210), fill="#8ca7ad")
        draw.rounded_rectangle((715, 220, 790, 282), radius=25, fill="#8ca7ad")
        draw.text((55, 430), "FOR DEMONSTRATION ONLY — NOT A REAL IDENTITY DOCUMENT", fill="#9c3434", font=small_font)
        if altered:
            draw.rectangle((420, 257, 675, 305), fill="#fee2a8")
            draw.text((426, 268), number, fill="#192b3a", font=font)
            draw.line((412, 244, 690, 313), fill="#d64c37", width=4)
        image.save(target, format="PNG")
