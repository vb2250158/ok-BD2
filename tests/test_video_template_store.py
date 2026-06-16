import os

from ok.gui.video_template.ocr_processor import build_operation_frame_specs
from ok.gui.video_template.store import (
    ANNOTATION_STATUS_CONFIRMED,
    FRAME_STATUS_CONFIRMED,
    FRAME_STATUS_OCR_DONE,
    PACKAGE_STATUS_EXPORTED,
    PACKAGE_STATUS_OCR,
    VideoTemplateStore,
)


def test_build_operation_frame_specs_captures_click_and_drag_targets():
    events = [
        {"id": "event_0001", "type": "click", "time": 1.0, "x": 0.2, "y": 0.3},
        {
            "id": "event_0002",
            "type": "drag",
            "time": 2.0,
            "end_time": 3.0,
            "from_x": 0.1,
            "from_y": 0.1,
            "to_x": 0.8,
            "to_y": 0.7,
            "path": [
                {"time": 2.0, "x": 0.1, "y": 0.1},
                {"time": 2.3, "x": 0.3, "y": 0.4},
                {"time": 2.6, "x": 0.5, "y": 0.6},
                {"time": 3.0, "x": 0.8, "y": 0.7},
            ],
        },
    ]

    specs = build_operation_frame_specs(events, duration=5)

    stages = [spec["source_stage"] for spec in specs]
    assert stages == [
        "click_before",
        "click_after",
        "drag_before",
        "drag_mid",
        "drag_release_before",
        "drag_after",
        "drag_path_1",
        "drag_path_2",
    ]
    drag_release = specs[4]
    assert drag_release["operation_points"][1]["role"] == "drag_target"
    assert drag_release["operation_points"][1]["x"] == 0.8
    assert specs[6]["operation_points"][2]["role"] == "drag_path"
    assert specs[7]["time"] == 2.6


def test_package_status_and_export_only_confirmed_material(tmp_path):
    store = VideoTemplateStore(root=tmp_path)
    package = store.create_package()
    os.makedirs(package.keyframes_folder, exist_ok=True)
    image_path = os.path.join(package.keyframes_folder, "confirmed.png")
    with open(image_path, "wb") as file:
        file.write(b"fake image")

    package.save_ocr_frames([
        {
            "id": "confirmed",
            "status": FRAME_STATUS_OCR_DONE,
            "image_file": "keyframes/confirmed.png",
        },
        {
            "id": "draft",
            "status": FRAME_STATUS_OCR_DONE,
            "image_file": "keyframes/draft.png",
        },
    ])
    assert package.summary()["status"] == PACKAGE_STATUS_OCR

    frames = package.load_ocr_frames()
    frames[0]["status"] = FRAME_STATUS_CONFIRMED
    package.save_ocr_frames(frames)

    package.save_annotations([
        {
            "frame_id": "confirmed",
            "status": ANNOTATION_STATUS_CONFIRMED,
            "template_name": "确认模板",
            "boxes": [],
        }
    ])

    manifest = package.export_confirmed()

    assert len(manifest["frames"]) == 1
    assert manifest["frames"][0]["id"] == "confirmed"
    assert package.summary()["status"] == PACKAGE_STATUS_EXPORTED
    assert os.path.exists(os.path.join(package.exports_folder, "confirmed.png"))
