"""Two aligned clip rails over one immutable timeline and output clock."""

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from xenon.features.editing.domain.models import MAX_DURATION_MS
from xenon.features.editing.domain.multitrack import EditTimeline, LaneKind
from xenon.features.editing.presentation.clip_timeline import ClipTimeline, PlacementMode
from xenon.gui.components.workspace_page import workspace_label
from xenon.gui.theme.tokens import Spacing


@dataclass(frozen=True)
class LaneTrack:
    """Read-only lane projection; drag validation uses the complete snapshot."""

    timeline: EditTimeline
    kind: LaneKind

    @property
    def clips(self):
        return self.timeline.lane(self.kind).clips

    @property
    def duration_ms(self):
        return self.timeline.lane(self.kind).duration_ms

    def clip_at(self, position_ms):
        return self.timeline.lane(self.kind).clip_at(position_ms)

    @property
    def snap_anchors(self):
        return tuple(edge for lane in self.timeline.lanes if lane.kind is not self.kind
                     for clip in lane.clips for edge in (clip.start_ms, clip.end_ms))

    def source_duration_for(self, clip):
        return self.timeline.source(clip.source_id).media.duration_ms

    def trim(self, clip_id, source_range):
        return self.timeline.trim(clip_id, source_range)

    def move(self, clip_id, start_ms):
        return self.timeline.move(clip_id, start_ms)

    def reorder(self, clip_id, destination):
        return self.timeline.reorder(clip_id, destination)


class LaneTimeline(QWidget):
    seek_requested = Signal(object)
    clip_selected = Signal(object, object)
    move_requested = Signal(object, object)
    trim_requested = Signal(object, object)
    lane_activated = Signal(object)
    interaction_started = Signal()
    split_requested = Signal()
    delete_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timeline = None
        self._projections = {}
        self.rails = {}
        self._rows = {}
        self._labels = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        for kind in LaneKind:
            row = QWidget()
            fields = QHBoxLayout(row)
            fields.setContentsMargins(0, 0, 0, 0)
            fields.setSpacing(Spacing.XS)
            label = workspace_label(kind.value.capitalize(), "secondary")
            label.setWordWrap(False)
            label.setFixedWidth(64)
            if kind is LaneKind.AUDIO:
                label.setToolTip("All retained source audio streams move together.")
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            fields.addWidget(label)
            rail = ClipTimeline()
            rail.setAccessibleName(f"{kind.value.capitalize()} clip timeline")
            rail.seek_requested.connect(self.seek_requested.emit)
            rail.clip_selected.connect(lambda clip_id, lane=kind: self.clip_selected.emit(lane, clip_id))
            rail.move_requested.connect(self.move_requested.emit)
            rail.trim_requested.connect(self.trim_requested.emit)
            rail.activated.connect(lambda lane=kind: self.lane_activated.emit(lane))
            rail.interaction_started.connect(self.interaction_started.emit)
            rail.split_requested.connect(self.split_requested.emit)
            rail.delete_requested.connect(self.delete_requested.emit)
            fields.addWidget(rail, 1)
            layout.addWidget(row)
            self.rails[kind], self._rows[kind], self._labels[kind] = rail, row, label

    def set_timeline(self, timeline, selected_id, position_ms, mode, *, active_kind=LaneKind.VIDEO):
        if timeline is not self._timeline:
            self._timeline = timeline
            self._projections = ({lane.kind: LaneTrack(timeline, lane.kind) for lane in timeline.lanes}
                                 if timeline is not None else {})
        if timeline is None:
            for kind, rail in self.rails.items():
                rail.set_track(None, None, 0, mode)
                self._rows[kind].hide()
            return
        span = timeline.duration_ms
        if mode is PlacementMode.FREE:
            longest = max((clip.duration_ms for lane in timeline.lanes for clip in lane.clips), default=1000)
            span = max(max(source.media.duration_ms for source in timeline.sources), span + longest)
        span = min(MAX_DURATION_MS, max(1, span))
        selected_ids = timeline.selection(selected_id) if selected_id is not None else ()
        first = True
        for kind, rail in self.rails.items():
            projection = self._projections.get(kind)
            self._rows[kind].setVisible(projection is not None)
            if projection is None:
                rail.set_track(None, None, 0, mode)
                continue
            rail.set_ruler_visible(first)
            label = self._labels[kind]
            active = kind is active_kind
            role = "primary" if active else "secondary"
            name = f"{kind.value.capitalize()} track" + (" (active)" if active else "")
            if label.accessibleName() != name:
                label.setAccessibleName(name)
                label.setProperty("textRole", role)
                font = label.font()
                font.setBold(active)
                label.setFont(font)
                label.style().unpolish(label)
                label.style().polish(label)
            if self._labels[kind].contentsMargins().top() != rail.RAIL_TOP:
                self._labels[kind].setContentsMargins(0, rail.RAIL_TOP, 0, 11)
            first = False
            rail.set_track(projection, selected_id, position_ms, mode, span_ms=span,
                           duration_ms=timeline.duration_ms, selected_ids=selected_ids)
