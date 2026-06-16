import json
from types import SimpleNamespace

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from ok import og
from ok.gui.visual_flow.template_preview import (
    clear_template_preview_cache,
    primary_template_name,
    template_names_for_node,
    template_preview_pixmap,
)


def app():
    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


def test_template_names_for_template_action_and_condition():
    assert template_names_for_node({
        "type": "action",
        "params": {
            "action": "click_template",
            "template": "Start",
        },
    }) == ["Start"]

    assert template_names_for_node({
        "type": "condition",
        "params": {
            "condition": "templates_visible",
            "templates": ["Start", "Confirm"],
        },
    }) == ["Start", "Confirm"]

    assert primary_template_name({
        "type": "action",
        "params": {
            "action": "drag_template_to_template",
            "source_template": "Wheat",
            "target_template": "Field",
        },
    }) == "Wheat"


def test_template_names_include_ocr_scope_template():
    assert template_names_for_node({
        "type": "condition",
        "params": {
            "condition": "ocr_visible",
            "match": "领取",
            "box_template": "TaskPanel",
        },
    }) == ["TaskPanel"]

    assert primary_template_name({
        "type": "action",
        "params": {
            "action": "click_ocr",
            "match": "确定",
            "scope_template": "ConfirmPopup",
        },
    }) == "ConfirmPopup"


def test_template_names_include_ocr_named_box_preview():
    assert template_names_for_node({
        "type": "condition",
        "params": {
            "condition": "ocr_visible",
            "match": "跳转",
            "box": "左侧任务详情_任务卡范围",
        },
    }) == ["左侧任务详情_任务卡范围"]

    assert primary_template_name({
        "type": "action",
        "params": {
            "action": "click_ocr",
            "match": "跳转",
            "box": "左侧任务详情_跳转",
        },
    }) == "左侧任务详情_跳转"


def test_template_names_ignore_non_template_screenshot_name():
    assert template_names_for_node({
        "type": "screenshot",
        "params": {
            "name": "debug_capture",
        },
    }) == []


def test_template_names_ignore_visual_templates_metadata_for_primary_preview():
    assert template_names_for_node({
        "type": "action",
        "params": {
            "action": "drag_template_to_template",
            "source_template": "Wheat",
            "target_template": "Field",
        },
        "visual": {
            "templates": ["Wheat", "Field", "Done"],
        },
    }) == ["Wheat", "Field"]


def test_template_preview_pixmap_crops_current_coco_annotation(tmp_path):
    app()
    image_path = tmp_path / "screen.png"
    image = QImage(40, 24, QImage.Format_RGB32)
    image.fill(QColor("#445566"))
    assert image.save(str(image_path))

    coco_path = tmp_path / "coco_annotations.json"
    coco_path.write_text(json.dumps({
        "images": [
            {"id": 1, "file_name": image_path.name, "width": 40, "height": 24},
        ],
        "annotations": [
            {"id": 1, "image_id": 1, "category_id": 7, "bbox": [10, 5, 20, 10]},
        ],
        "categories": [
            {"id": 7, "name": "Start", "supercategory": ""},
        ],
    }, ensure_ascii=False), encoding="utf-8")

    clear_template_preview_cache()
    og.config = {"template_matching": {"coco_feature_json": str(coco_path)}}
    og.executor = SimpleNamespace(feature_set=None)

    pixmap = template_preview_pixmap("Start", 16)

    assert pixmap is not None
    assert not pixmap.isNull()
    assert pixmap.width() <= 16
    assert pixmap.height() <= 16
