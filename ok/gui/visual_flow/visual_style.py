import re


def parse_style_string(style):
    parsed = {}
    for chunk in str(style or "").split(";"):
        if ":" not in chunk:
            continue
        key, value = chunk.split(":", 1)
        key = key.strip()
        value = value.strip()
        if key and value:
            parsed[key] = value
    return parsed


def merge_visual_style(target, source):
    if isinstance(source, str):
        if ":" not in source:
            target["lineStyle"] = source
            return
        target.update(parse_style_string(source))
        return
    if not isinstance(source, dict):
        return
    visual = source.get("visual")
    if isinstance(visual, dict):
        merge_visual_style(target, visual)
    nested_style = source.get("style")
    if nested_style is not None:
        merge_visual_style(target, nested_style)
    for key, value in source.items():
        if key not in {"visual", "style"}:
            target[key] = value


def split_class_value(value):
    if isinstance(value, str):
        return [item.strip() for item in value.replace(",", " ").split() if item.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    if value in (None, ""):
        return []
    return [str(value).strip()]


def first_style_value(source, keys):
    if not isinstance(source, dict):
        return None
    for key in keys:
        value = source.get(key)
        if value not in (None, ""):
            return value
    return None


def bool_style_value(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "y", "on", "enabled", "fast", "slow"}:
        return True
    if normalized in {"0", "false", "no", "n", "off", "disabled", "none", ""}:
        return False
    return bool(value)


def markdown_enabled(style, text, keys):
    style = style or {}
    for key in keys:
        value = style.get(key)
        if value is not None and value != "":
            return bool_style_value(value, False)
    stripped = str(text or "").strip()
    return len(stripped) >= 2 and stripped[0] == "`" and stripped[-1] == "`"


def markdown_label_enabled(style, text):
    style = style or {}
    for key in ("markdown", "markdownLabel", "labelMarkdown", "htmlLabel"):
        value = style.get(key)
        if value is not None and value != "":
            return bool_style_value(value, False)
    stripped = str(text or "").strip()
    if re.search(r"(\*\*[^*]+\*\*|__[^_]+__|(?<!\*)\*[^*]+\*(?!\*)|(?<!_)_[^_]+_(?!_)|`[^`]+`)", stripped):
        return True
    return len(stripped) >= 2 and stripped[0] == "`" and stripped[-1] == "`"


def assignment_values_from_source(keys, assignments, target_fields):
    if isinstance(assignments, dict):
        values = []
        for key in keys:
            if key in assignments:
                values.append(assignments.get(key))
        for class_name, targets in assignments.items():
            if class_name in keys:
                continue
            if any(target in keys for target in split_class_value(targets)):
                values.append(class_name)
        return values
    if isinstance(assignments, list):
        values = []
        for item in assignments:
            if isinstance(item, dict):
                class_value = (
                    item.get("class")
                    or item.get("className")
                    or item.get("class_name")
                    or item.get("classes")
                )
                target_value = None
                for field in target_fields:
                    target_value = item.get(field)
                    if target_value:
                        break
                if any(target in keys for target in split_class_value(target_value)):
                    values.append(class_value)
            elif isinstance(item, str):
                parts = item.replace(",", " ").split()
                if len(parts) >= 2 and any(target in keys for target in parts[:-1]):
                    values.append(parts[-1])
        return values
    return []


class EdgeVisualStyleCompiler:
    EDGE_STYLE_KEYS = (
        "style",
        "lineStyle",
        "head",
        "tail",
        "arrowHead",
        "arrowTail",
        "markerEnd",
        "markerStart",
        "arrow",
        "arrowType",
        "bidirectional",
        "twoWay",
        "both",
        "labelColor",
        "labelTextColor",
        "textColor",
        "labelBackground",
        "labelBgColor",
        "backgroundColor",
        "labelBorderColor",
        "borderColor",
        "labelPosition",
        "labelAt",
        "labelRatio",
        "labelPercent",
        "labelAtPercent",
        "labelPositionRatio",
        "labelPositionPercent",
        "labelDistance",
        "labelOffset",
        "labelOffsetX",
        "labelOffsetY",
        "labelSide",
        "labelPlacement",
        "labelAlign",
        "labelLane",
        "labelDistanceFromLine",
        "labelLineGap",
        "labelGap",
        "width",
        "edgeWidth",
        "lineWidth",
        "strokeWidth",
        "stroke-width",
        "borderWidth",
        "border-width",
        "strokeDasharray",
        "stroke-dasharray",
        "dashArray",
        "markdown",
        "markdownLabel",
        "labelMarkdown",
        "htmlLabel",
        "tooltip",
        "toolTip",
        "title",
        "fullLabel",
        "full_label",
        "curve",
        "edgeCurve",
        "lineCurve",
        "interpolation",
        "animate",
        "animated",
        "animation",
        "animationSpeed",
        "animation-speed",
        "edgeAnimation",
        "edgeAnimationSpeed",
    )

    @classmethod
    def merge_style_source(cls, target, source):
        if isinstance(source, str):
            cls.merge_style_source(target, parse_style_string(source))
            return
        if not isinstance(source, dict):
            return
        visual = source.get("visual")
        if isinstance(visual, dict):
            cls.merge_style_source(target, visual)
        css_style = source.get("style")
        if isinstance(css_style, str) and ":" in css_style:
            cls.merge_style_source(target, css_style)
        elif isinstance(css_style, str) and css_style:
            target["style"] = css_style
        for key in cls.EDGE_STYLE_KEYS:
            if key in source:
                if key == "style" and isinstance(source.get(key), str) and ":" in source.get(key):
                    continue
                target[key] = source.get(key)
                if key == "lineStyle":
                    target["style"] = source.get(key)
        for key in ("color", "lineColor", "stroke"):
            if key in source:
                target[key] = source.get(key)
                target["color"] = source.get(key)
        for key in ("minlen", "minLength", "rankSpan", "length"):
            if key in source:
                target[key] = source.get(key)
                target["minlen"] = source.get(key)

    @staticmethod
    def normalize_marker(value):
        normalized = str(value or "").strip().lower().replace("_", "-")
        aliases = {
            "arrow": "arrow",
            "normal": "arrow",
            "default": "arrow",
            "triangle": "arrow",
            ">": "arrow",
            "none": "none",
            "line": "none",
            "open": "none",
            "no-arrow": "none",
            "circle": "circle",
            "o": "circle",
            "dot": "circle",
            "cross": "cross",
            "x": "cross",
            "reject": "cross",
            "both": "both",
            "bidirectional": "both",
            "<->": "both",
        }
        return aliases.get(normalized, "")

    @classmethod
    def edge_animation_enabled(cls, style_data):
        for key in ("animate", "animated", "edgeAnimation"):
            if key in style_data:
                return bool_style_value(style_data.get(key), False)
        value = cls.edge_animation_value(style_data)
        return value not in {"", "none", "off", "false", "0"}

    @classmethod
    def edge_animation_value(cls, style_data):
        for key in ("animation", "animationSpeed", "animation-speed", "edgeAnimationSpeed"):
            value = style_data.get(key)
            if value not in (None, ""):
                return str(value).strip().lower()
        for key in ("animate", "animated", "edgeAnimation"):
            value = style_data.get(key)
            if isinstance(value, str) and value.strip().lower() in {"fast", "slow"}:
                return value.strip().lower()
        return "slow" if cls.edge_animation_enabled_from_flag(style_data) else ""

    @classmethod
    def edge_animation_speed(cls, style_data):
        value = cls.edge_animation_value(style_data)
        if value == "fast":
            return "fast"
        if value == "slow":
            return "slow"
        return "slow" if cls.edge_animation_enabled_from_flag(style_data) else ""

    @staticmethod
    def edge_animation_enabled_from_flag(style_data):
        for key in ("animate", "animated", "edgeAnimation"):
            if key in style_data and bool_style_value(style_data.get(key), False):
                return True
        return False


class NodeVisualStyleCompiler:
    NODE_STYLE_KEYS = (
        "fill",
        "background",
        "backgroundColor",
        "bgColor",
        "stroke",
        "borderColor",
        "lineColor",
        "textColor",
        "fontColor",
        "color",
        "detailColor",
        "secondaryColor",
        "subTextColor",
        "accent",
        "accentColor",
        "stripColor",
        "strokeWidth",
        "stroke-width",
        "borderWidth",
        "border-width",
        "lineStyle",
        "line-style",
        "strokeStyle",
        "stroke-style",
        "strokeDasharray",
        "stroke-dasharray",
        "dashArray",
        "badge",
        "badges",
        "tag",
        "tags",
        "badgeColor",
        "badgeBackground",
        "badgeBorderColor",
    )

    @classmethod
    def merge_style_source(cls, target, source):
        if isinstance(source, str):
            target.update(parse_style_string(source))
            return
        if not isinstance(source, dict):
            return
        visual = source.get("visual")
        if isinstance(visual, dict):
            cls.merge_style_source(target, visual)
        nested_style = source.get("style")
        if nested_style is not None:
            cls.merge_style_source(target, nested_style)
        for key in cls.NODE_STYLE_KEYS:
            if key in source:
                target[key] = source.get(key)
