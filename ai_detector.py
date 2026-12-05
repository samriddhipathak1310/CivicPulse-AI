
from pathlib import Path
from ultralytics import YOLO

BASE_DIR = Path(__file__).resolve().parent
ROAD_MODEL_PATH = BASE_DIR / "models" / "road_damage_best.pt"

_model = None


def get_model():
    global _model

    if _model is None:
        if not ROAD_MODEL_PATH.exists():
            raise FileNotFoundError(
                f"Road damage model not found: {ROAD_MODEL_PATH}"
            )

        _model = YOLO(str(ROAD_MODEL_PATH))

    return _model


def analyze_image(image_path):
    """
    Detect road damage using a pretrained road-damage YOLO model.
    """

    model = get_model()

    results = model.predict(
        source=str(image_path),
        conf=0.25,
        imgsz=640,
        verbose=False
    )

    detections = []

    for result in results:
        for box in result.boxes:

            class_id = int(box.cls[0])
            confidence = float(box.conf[0])
            label = str(model.names[class_id])

            detections.append({
                "object": label,
                "confidence": round(confidence * 100, 2),
                "category": (
                    "Pothole"
                    if "pothole" in label.lower()
                    else "Road Damage"
                )
            })

    return detections


def predict_category(detections):
    """
    Return a suggested category from actual model detections.
    """

    if not detections:
        return "Unable to identify", 0

    best = max(
        detections,
        key=lambda item: item["confidence"]
    )

    return best["category"], best["confidence"]

