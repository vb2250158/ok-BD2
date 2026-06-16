from dataclasses import dataclass


@dataclass(frozen=True)
class FlowLayoutConfig:
    node_width: int
    node_height: int
    rank_gap: int = 110
    node_gap: int = 34
    margin_x: int = 40
    margin_y: int = 40
    direction: str = "TD"
    ordering_sweeps: int = 4
    coordinate_sweeps: int = 8


class LayeredFlowLayout:
    """Dagre/Mermaid-style layered layout for directed flow-chart graphs."""

    def __init__(self, config: FlowLayoutConfig, flow_data=None):
        self.config = config
        self.flow_data = flow_data if isinstance(flow_data, dict) else {}

    def layout(self, nodes) -> dict[str, tuple[float, float]]:
        valid_nodes = [node for node in nodes if node.uid]
        ordered_uids = [node.uid for node in valid_nodes]
        if not ordered_uids:
            return {}
        uid_order = {uid: index for index, uid in enumerate(ordered_uids)}
        outgoing = {
            uid: [
                target_uid
                for target_uid in node.outgoing_uids()
                if target_uid in uid_order
            ]
            for uid, node in zip(ordered_uids, valid_nodes)
        }
        edge_minlens = {
            (node.uid, target_uid): self.safe_edge_minlen(node, target_uid)
            for node in valid_nodes
            for target_uid in node.outgoing_uids()
            if target_uid in uid_order
        }
        incoming = {uid: [] for uid in ordered_uids}
        for source_uid, target_uids in outgoing.items():
            for target_uid in target_uids:
                incoming[target_uid].append(source_uid)

        rank_overrides = {
            node.uid: rank
            for node in valid_nodes
            for rank in [self.safe_node_rank(node)]
            if rank is not None
        }
        rank_overrides.update(self.flow_rank_overrides(ordered_uids))
        order_overrides = {
            node.uid: order
            for node in valid_nodes
            for order in [self.safe_node_order(node)]
            if order is not None
        }
        order_overrides.update(self.flow_order_overrides(ordered_uids))

        ranks = self.assign_ranks(ordered_uids, outgoing, incoming, edge_minlens, rank_overrides)
        same_rank_overrides = self.same_rank_overrides(ordered_uids, ranks)
        if same_rank_overrides:
            rank_overrides.update(same_rank_overrides)
            ranks = self.assign_ranks(ordered_uids, outgoing, incoming, edge_minlens, rank_overrides)
        layers = self.ordered_layers(ordered_uids, incoming, outgoing, ranks, uid_order, order_overrides)
        return self.positions_for_layers(layers, incoming, outgoing)

    def flow_rank_overrides(self, ordered_uids):
        overrides = {}
        for source in self.flow_layout_sources():
            for key in ("nodeRanks", "node_ranks", "ranks"):
                value = source.get(key) if isinstance(source, dict) else None
                overrides.update(self.number_mapping_overrides(value, ordered_uids, integer=True))
            for key in ("rankGroups", "rank_groups", "sameRank", "same_rank"):
                value = source.get(key) if isinstance(source, dict) else None
                overrides.update(self.rank_group_overrides(value, ordered_uids))
        return overrides

    def flow_order_overrides(self, ordered_uids):
        overrides = {}
        for source in self.flow_layout_sources():
            for key in ("nodeOrders", "node_orders", "orders", "lanes", "columns"):
                value = source.get(key) if isinstance(source, dict) else None
                overrides.update(self.number_mapping_overrides(value, ordered_uids, integer=False))
        return overrides

    def same_rank_overrides(self, ordered_uids, ranks):
        overrides = {}
        for source in self.flow_layout_sources():
            for key in ("sameRank", "same_rank"):
                value = source.get(key) if isinstance(source, dict) else None
                for group in self.same_rank_groups(value, ordered_uids):
                    target_rank = max((ranks.get(uid, 0) for uid in group), default=None)
                    if target_rank is None:
                        continue
                    for uid in group:
                        overrides[uid] = target_rank
        return overrides

    def flow_layout_sources(self):
        sources = []
        data = self.flow_data
        if isinstance(data, dict):
            sources.append(data)
            layout = data.get("layout")
            if isinstance(layout, dict):
                sources.append(layout)
            visual = data.get("visual")
            if isinstance(visual, dict):
                sources.append(visual)
            metadata = data.get("metadata")
            if isinstance(metadata, dict):
                sources.append(metadata)
                metadata_layout = metadata.get("layout")
                if isinstance(metadata_layout, dict):
                    sources.append(metadata_layout)
        return sources

    @classmethod
    def number_mapping_overrides(cls, value, ordered_uids, integer=False):
        overrides = {}
        valid_uids = set(ordered_uids)
        if isinstance(value, dict):
            for uid, number in value.items():
                if str(uid) not in valid_uids:
                    continue
                parsed = cls.parse_number(number, integer=integer)
                if parsed is not None:
                    overrides[str(uid)] = parsed
        if isinstance(value, list):
            for item in value:
                if not isinstance(item, dict):
                    continue
                nodes = cls.split_uid_list(item.get("nodes") or item.get("uids") or item.get("ids") or item.get("targets") or item.get("node"))
                number = (
                    item.get("rank")
                    if integer
                    else item.get("order", item.get("lane", item.get("column")))
                )
                parsed = cls.parse_number(number, integer=integer)
                if parsed is None:
                    continue
                for uid in nodes:
                    if uid in valid_uids:
                        overrides[uid] = parsed
        return overrides

    @classmethod
    def rank_group_overrides(cls, value, ordered_uids):
        overrides = {}
        valid_uids = set(ordered_uids)
        if isinstance(value, dict):
            for rank, nodes in value.items():
                parsed = cls.parse_number(rank, integer=True)
                if parsed is None:
                    continue
                for uid in cls.split_uid_list(nodes):
                    if uid in valid_uids:
                        overrides[uid] = parsed
        if isinstance(value, list):
            for item in value:
                if not isinstance(item, dict):
                    continue
                parsed = cls.parse_number(item.get("rank"), integer=True)
                if parsed is None:
                    continue
                nodes = cls.split_uid_list(item.get("nodes") or item.get("uids") or item.get("ids") or item.get("targets") or item.get("node"))
                for uid in nodes:
                    if uid in valid_uids:
                        overrides[uid] = parsed
        return overrides

    @classmethod
    def same_rank_groups(cls, value, ordered_uids):
        valid_uids = set(ordered_uids)
        groups = []
        if isinstance(value, dict):
            candidates = value.values()
        elif isinstance(value, list):
            candidates = value
        else:
            candidates = []
        for item in candidates:
            if isinstance(item, dict):
                raw_nodes = item.get("nodes") or item.get("uids") or item.get("ids") or item.get("targets") or item.get("node")
            else:
                raw_nodes = item
            nodes = [uid for uid in cls.split_uid_list(raw_nodes) if uid in valid_uids]
            if len(nodes) >= 2:
                groups.append(nodes)
        return groups

    @staticmethod
    def split_uid_list(value):
        if isinstance(value, str):
            return [item.strip() for item in value.replace(",", " ").split() if item.strip()]
        if isinstance(value, (list, tuple, set)):
            return [str(item).strip() for item in value if str(item).strip()]
        if value in (None, ""):
            return []
        return [str(value).strip()]

    @staticmethod
    def parse_number(value, integer=False):
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
        return int(parsed) if integer else parsed

    @staticmethod
    def safe_edge_minlen(node, target_uid):
        if not hasattr(node, "edge_minlen"):
            return 1
        try:
            return max(1, int(node.edge_minlen(target_uid) or 1))
        except (TypeError, ValueError):
            return 1

    @classmethod
    def safe_node_rank(cls, node):
        return cls.safe_node_layout_number(
            node,
            ("layoutRank", "layout_rank", "rank"),
            integer=True,
        )

    @classmethod
    def safe_node_order(cls, node):
        return cls.safe_node_layout_number(
            node,
            ("layoutOrder", "layout_order", "order", "lane", "column"),
            integer=False,
        )

    @classmethod
    def safe_node_layout_number(cls, node, keys, integer=False):
        for source in cls.node_layout_sources(node):
            for key in keys:
                if not isinstance(source, dict) or key not in source:
                    continue
                try:
                    value = float(source.get(key))
                except (TypeError, ValueError):
                    continue
                return int(value) if integer else value
        return None

    @staticmethod
    def node_layout_sources(node):
        raw_node = getattr(getattr(node, "node", None), "data", None)
        if raw_node is None:
            raw_node = getattr(node, "data", None)
        if raw_node is None and hasattr(node, "to_dict"):
            raw_node = node.to_dict()
        if not isinstance(raw_node, dict):
            return []
        visual = raw_node.get("visual") if isinstance(raw_node.get("visual"), dict) else {}
        layout = raw_node.get("layout") if isinstance(raw_node.get("layout"), dict) else {}
        return [visual, layout, raw_node]

    def assign_ranks(self, ordered_uids, outgoing, incoming, edge_minlens=None, rank_overrides=None):
        edge_minlens = edge_minlens or {}
        rank_overrides = rank_overrides or {}
        starts = [uid for uid in ordered_uids if not incoming.get(uid)]
        if not starts:
            starts = ordered_uids[:1]

        ranks = {}
        visited = set()
        visiting = set()

        def visit(uid):
            visiting.add(uid)
            for target_uid in outgoing.get(uid, []):
                if target_uid in visiting:
                    continue
                target_rank = ranks.get(uid, 0) + edge_minlens.get((uid, target_uid), 1)
                if target_rank > ranks.get(target_uid, -1):
                    ranks[target_uid] = target_rank
                if target_uid not in visited:
                    visit(target_uid)
            visiting.remove(uid)
            visited.add(uid)

        for uid in starts:
            ranks.setdefault(uid, 0)
            if uid not in visited:
                visit(uid)

        for uid in ordered_uids:
            if uid not in ranks:
                ranks[uid] = max(ranks.values(), default=-1) + 1
            if uid not in visited:
                visit(uid)

        if rank_overrides:
            ranks.update({uid: rank for uid, rank in rank_overrides.items() if uid in ranks})
            for _ in range(len(ordered_uids)):
                changed = False
                for source_uid, target_uids in outgoing.items():
                    for target_uid in target_uids:
                        minlen = edge_minlens.get((source_uid, target_uid), 1)
                        required_rank = ranks.get(source_uid, 0) + minlen
                        if target_uid in rank_overrides:
                            continue
                        if required_rank > ranks.get(target_uid, 0):
                            ranks[target_uid] = required_rank
                            changed = True
                if not changed:
                    break
        return ranks

    def ordered_layers(self, ordered_uids, incoming, outgoing, ranks, uid_order, order_overrides=None):
        order_overrides = order_overrides or {}
        layers_by_rank = {}
        for uid in ordered_uids:
            layers_by_rank.setdefault(ranks.get(uid, 0), []).append(uid)

        min_rank = min(layers_by_rank, default=0)
        max_rank = max(layers_by_rank, default=0)
        ordered_layers = [
            list(layers_by_rank.get(rank, []))
            for rank in range(min_rank, max_rank + 1)
        ]
        for layer in ordered_layers:
            layer.sort(key=lambda uid: self.layer_order_key(uid, uid_order, order_overrides))

        for _ in range(self.config.ordering_sweeps):
            index_by_uid = self.index_by_uid(ordered_layers)
            for rank in range(1, len(ordered_layers)):
                ordered_layers[rank].sort(key=lambda uid: (
                    self.order_or_neighbor_median(uid, incoming, index_by_uid, order_overrides),
                    uid_order[uid],
                ))
            index_by_uid = self.index_by_uid(ordered_layers)
            for rank in range(len(ordered_layers) - 2, -1, -1):
                ordered_layers[rank].sort(key=lambda uid: (
                    self.order_or_neighbor_median(uid, outgoing, index_by_uid, order_overrides),
                    uid_order[uid],
                ))
        return ordered_layers

    @staticmethod
    def layer_order_key(uid, uid_order, order_overrides):
        if uid in order_overrides:
            return order_overrides[uid], uid_order[uid]
        return uid_order[uid], uid_order[uid]

    @classmethod
    def order_or_neighbor_median(cls, uid, neighbors_by_uid, index_by_uid, order_overrides):
        if uid in order_overrides:
            return order_overrides[uid]
        return cls.neighbor_median(uid, neighbors_by_uid, index_by_uid)

    @staticmethod
    def index_by_uid(layers):
        return {
            uid: index
            for layer in layers
            for index, uid in enumerate(layer)
        }

    @staticmethod
    def neighbor_median(uid, neighbors_by_uid, index_by_uid):
        neighbor_indexes = sorted(
            index_by_uid[neighbor_uid]
            for neighbor_uid in neighbors_by_uid.get(uid, [])
            if neighbor_uid in index_by_uid
        )
        if not neighbor_indexes:
            return 10_000
        middle = len(neighbor_indexes) // 2
        if len(neighbor_indexes) % 2:
            return neighbor_indexes[middle]
        return (neighbor_indexes[middle - 1] + neighbor_indexes[middle]) / 2

    def positions_for_layers(self, layers, incoming, outgoing):
        direction = self.normalized_direction()
        vertical = direction in {"TD", "BT"}
        rank_step = (self.config.node_height if vertical else self.config.node_width) + self.config.rank_gap
        cross_positions = self.initial_cross_positions(layers)
        cross_positions = self.relax_cross_positions(layers, incoming, outgoing, cross_positions)
        min_cross = min(cross_positions.values(), default=0)
        cross_margin = self.config.margin_x if vertical else self.config.margin_y
        cross_shift = cross_margin - min_cross
        max_rank = len(layers) - 1
        return {
            uid: self.position_for_rank_and_cross(
                rank,
                max_rank,
                cross_positions[uid] + cross_shift,
                rank_step,
                direction,
            )
            for rank, layer in enumerate(layers)
            for uid in layer
        }

    def position_for_rank_and_cross(self, rank, max_rank, cross, rank_step, direction):
        if direction == "BT":
            return float(cross), float(self.config.margin_y + (max_rank - rank) * rank_step)
        if direction == "LR":
            return float(self.config.margin_x + rank * rank_step), float(cross)
        if direction == "RL":
            return float(self.config.margin_x + (max_rank - rank) * rank_step), float(cross)
        return float(cross), float(self.config.margin_y + rank * rank_step)

    def initial_cross_positions(self, layers):
        positions = {}
        column_step = self.cross_node_size() + self.config.node_gap
        max_layer_width = max((self.layer_width(layer) for layer in layers), default=self.cross_node_size())
        for layer in layers:
            layer_width = self.layer_width(layer)
            start_x = (max_layer_width - layer_width) / 2
            for column, uid in enumerate(layer):
                positions[uid] = start_x + column * column_step
        return positions

    def relax_cross_positions(self, layers, incoming, outgoing, cross_positions):
        positions = dict(cross_positions)
        for _ in range(self.config.coordinate_sweeps):
            for rank in range(1, len(layers)):
                desired = self.desired_positions(layers[rank], incoming, positions)
                positions.update(self.resolve_layer_positions(layers[rank], desired, positions))
            for rank in range(len(layers) - 2, -1, -1):
                desired = self.desired_positions(layers[rank], outgoing, positions)
                positions.update(self.resolve_layer_positions(layers[rank], desired, positions))
        return positions

    @staticmethod
    def desired_positions(layer, neighbors_by_uid, x_positions):
        desired = {}
        for uid in layer:
            neighbor_positions = [
                x_positions[neighbor_uid]
                for neighbor_uid in neighbors_by_uid.get(uid, [])
                if neighbor_uid in x_positions
            ]
            if neighbor_positions:
                desired[uid] = sum(neighbor_positions) / len(neighbor_positions)
        return desired

    def resolve_layer_positions(self, layer, desired, fallback):
        if not layer:
            return {}
        spacing = self.cross_node_size() + self.config.node_gap
        raw = [desired.get(uid, fallback.get(uid, index * spacing)) for index, uid in enumerate(layer)]
        for index in range(1, len(raw)):
            raw[index] = max(raw[index], raw[index - 1] + spacing)
        for index in range(len(raw) - 2, -1, -1):
            raw[index] = min(raw[index], raw[index + 1] - spacing)

        desired_values = [desired[uid] for uid in layer if uid in desired]
        if desired_values:
            desired_center = sum(desired_values) / len(desired_values)
            actual_center = (raw[0] + raw[-1]) / 2
            raw = [value + desired_center - actual_center for value in raw]
        return {uid: raw[index] for index, uid in enumerate(layer)}

    def layer_width(self, layer):
        if not layer:
            return 0
        return len(layer) * self.cross_node_size() + (len(layer) - 1) * self.config.node_gap

    def cross_node_size(self):
        return self.config.node_width if self.normalized_direction() in {"TD", "BT"} else self.config.node_height

    def normalized_direction(self):
        direction = str(self.config.direction or "TD").strip().upper()
        direction = direction.replace("-", "").replace("_", "").replace(" ", "")
        aliases = {
            "TB": "TD",
            "TD": "TD",
            "TOPBOTTOM": "TD",
            "TOPTOBOTTOM": "TD",
            "TOPDOWN": "TD",
            "BT": "BT",
            "BOTTOMTOP": "BT",
            "BOTTOMTOTOP": "BT",
            "LR": "LR",
            "LEFTRIGHT": "LR",
            "LEFTTORIGHT": "LR",
            "RL": "RL",
            "RIGHTLEFT": "RL",
            "RIGHTTOLEFT": "RL",
        }
        return aliases.get(direction, "TD")
