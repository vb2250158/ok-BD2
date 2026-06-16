import json
from types import SimpleNamespace

import cv2
import numpy as np
from PySide6.QtWidgets import QApplication

from ok import og
from ok.feature.FeatureSet import FeatureSet
from ok.feature.VisualRuleTemplate import template_names_with_visual_rules, visual_rule_name_for_template
from ok.gui.tasks.BehaviorTreeTab import BehaviorTreeTab
from ok.gui.tasks.VideoTemplateTab import PreviewMatchWorker
from ok.gui.visual_flow.flow_chart_tab import FlowChartTab
from ok.task.behavior_tree import default_behavior_tree_registry


def app():
    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


class DummyTaskManager:
    def __init__(self, tmp_path):
        self.behavior_tree_loader = SimpleNamespace(
            tree_folder=str(tmp_path / "trees"),
            errors={},
            registry=default_behavior_tree_registry,
            tasks_by_path={},
        )
        self.flow_chart_loader = SimpleNamespace(
            flow_folder=str(tmp_path / "flows"),
            errors={},
            tasks_by_path={},
        )

    def refresh_behavior_tree_tasks(self, emit=True):
        return []

    def refresh_flow_chart_tasks(self, emit=True):
        return []


def test_visual_rule_name_uses_last_underscore():
    assert visual_rule_name_for_template("任务图标_A") == "任务图标"
    assert visual_rule_name_for_template("1_2_3_4") == "1_2_3"
    assert visual_rule_name_for_template("NoSuffix") is None
    assert template_names_with_visual_rules(["任务图标_A", "任务图标_B", "OnlyOne_A"]) == [
        "OnlyOne_A",
        "任务图标",
        "任务图标_A",
        "任务图标_B",
    ]


def test_feature_set_finds_visual_rule_template_from_sample_group(tmp_path):
    image = np.zeros((80, 120, 3), dtype=np.uint8)
    _draw_rule_sample(image, 10, (255, 80, 80))
    _draw_rule_sample(image, 65, (80, 120, 255))
    image_path = tmp_path / "screen.png"
    cv2.imwrite(str(image_path), image)

    coco_path = tmp_path / "coco_annotations.json"
    coco_path.write_text(json.dumps({
        "images": [{"id": 1, "file_name": image_path.name, "width": 120, "height": 80}],
        "annotations": [
            {"id": 1, "image_id": 1, "category_id": 1, "bbox": [10, 20, 36, 36]},
            {"id": 2, "image_id": 1, "category_id": 2, "bbox": [65, 20, 36, 36]},
        ],
        "categories": [
            {"id": 1, "name": "TaskIcon_A", "supercategory": ""},
            {"id": 2, "name": "TaskIcon_B", "supercategory": ""},
        ],
    }, ensure_ascii=False), encoding="utf-8")

    frame = np.zeros((80, 120, 3), dtype=np.uint8)
    _draw_rule_sample(frame, 38, (80, 255, 120))
    feature_set = FeatureSet(False, str(coco_path), 1, 1, default_threshold=0.75)

    boxes = feature_set.find_feature(frame, "TaskIcon", threshold=0.65, limit=1)

    assert "TaskIcon" in feature_set.template_names()
    assert boxes
    assert boxes[0].name == "TaskIcon"
    assert boxes[0].confidence >= 0.65


def test_feature_set_rebuilds_visual_rules_when_coco_source_changes(tmp_path):
    image_path = tmp_path / "screen.png"
    image = np.zeros((80, 120, 3), dtype=np.uint8)
    _draw_rule_sample(image, 5, (255, 80, 80))
    _draw_rule_sample(image, 65, (80, 120, 255))
    cv2.imwrite(str(image_path), image)
    coco_path = tmp_path / "coco_annotations.json"

    _write_rule_coco(coco_path, image_path.name, "TaskIcon_B")
    feature_set = FeatureSet(False, str(coco_path), 1, 1)

    assert "TaskIcon" in feature_set.template_names()

    _write_rule_coco(coco_path, image_path.name, "OtherIcon_B")

    assert "TaskIcon" not in feature_set.template_names()
    assert "OtherIcon" not in feature_set.template_names()


def test_behavior_tree_and_flow_chart_dropdowns_use_feature_set_template_names(tmp_path):
    app()
    feature_set = SimpleNamespace(
        feature_dict={"Start": object()},
        template_names=lambda: ["Start", "TaskIcon"],
    )
    og.executor = SimpleNamespace(feature_set=feature_set, current_task=None)
    og.task_manager = DummyTaskManager(tmp_path)
    og.config = {"template_matching": {"coco_feature_json": str(tmp_path / "missing.json")}}

    behavior_tab = BehaviorTreeTab()
    behavior_tab.reload_templates()
    flow_tab = FlowChartTab()

    assert "TaskIcon" in behavior_tab.property_scroll.template_choices()
    assert "TaskIcon" in flow_tab.template_choices()


def test_preview_match_worker_uses_feature_set_template_names_for_all_templates():
    class FakeFeatureSet:
        def __init__(self):
            self.seen_names = None

        def template_names(self):
            return ["Start", "TaskIcon"]

        def find_feature(self, frame, names, limit=0, target_height=0):
            self.seen_names = names
            return []

    feature_set = FakeFeatureSet()
    worker = PreviewMatchWorker(1, feature_set, np.zeros((12, 12, 3), dtype=np.uint8))

    worker.run()

    assert feature_set.seen_names == ["Start", "TaskIcon"]


def _draw_rule_sample(image, x, inner_color):
    center = (x + 18, 38)
    cv2.circle(image, center, 16, (40, 180, 90), thickness=-1)
    cv2.circle(image, center, 16, (230, 240, 220), thickness=3)
    cv2.rectangle(image, (x + 12, 32), (x + 24, 44), inner_color, thickness=-1)


def _write_rule_coco(coco_path, image_name, second_category_name):
    coco_path.write_text(json.dumps({
        "images": [{"id": 1, "file_name": image_name, "width": 120, "height": 80}],
        "annotations": [
            {"id": 1, "image_id": 1, "category_id": 1, "bbox": [5, 20, 36, 36]},
            {"id": 2, "image_id": 1, "category_id": 2, "bbox": [65, 20, 36, 36]},
        ],
        "categories": [
            {"id": 1, "name": "TaskIcon_A", "supercategory": ""},
            {"id": 2, "name": second_category_name, "supercategory": ""},
        ],
    }, ensure_ascii=False), encoding="utf-8")
