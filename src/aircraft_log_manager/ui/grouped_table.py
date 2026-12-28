"""The log list's table view, which draws the headings of grouped logs across the whole row."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableView

from aircraft_log_manager.ui.log_table import LogFilterProxy, heading_color

_MARGIN = 6


class _Delegate(QStyledItemDelegate):
    """Every cell of a heading's row draws its own slice of the heading, so the heading spans the row
    however the columns are moved, hidden or scrolled."""

    def __init__(self, table: GroupedTable) -> None:
        super().__init__(table)
        self.table = table

    def sizeHint(self, option, index) -> QSize:
        size = super().sizeHint(option, index)
        return QSize(0, size.height()) if self.table.group_at(index) else size  # don't widen the column

    def paint(self, painter, option, index) -> None:
        group = self.table.group_at(index)
        if group is None:
            super().paint(painter, option, index)
        else:
            self._paint_heading(painter, option, group)
        if not self.table.showGrid():
            hint = QStyle.StyleHint.SH_Table_GridLineColor
            painter.save()
            painter.setPen(QColor.fromRgba(self.table.style().styleHint(hint, option, self.table) & 0xFFFFFFFF))
            painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
            if group is None:
                painter.drawLine(option.rect.topRight(), option.rect.bottomRight())
            painter.restore()

    def _paint_heading(self, painter, option, group) -> None:
        proxy, style = self.table.proxy, self.table.style()
        arrow, box, text = self.table.heading_rects(option.rect)
        painter.save()
        painter.setClipRect(option.rect)
        painter.fillRect(option.rect, heading_color())

        part = QStyleOptionViewItem(option)
        part.state = QStyle.StateFlag.State_Enabled
        # The heading's row is disabled so it can't be selected, but it shouldn't look greyed out.
        part.palette = QPalette(self.table.palette())
        part.palette.setCurrentColorGroup(QPalette.ColorGroup.Active)
        part.rect = arrow
        element = QStyle.PrimitiveElement
        style.drawPrimitive(
            element.PE_IndicatorArrowRight if proxy.is_collapsed(group) else element.PE_IndicatorArrowDown,
            part, painter, self.table,
        )
        part.rect = box
        state = proxy.check_state(group)
        part.state |= {
            Qt.CheckState.Checked: QStyle.StateFlag.State_On,
            Qt.CheckState.Unchecked: QStyle.StateFlag.State_Off,
            Qt.CheckState.PartiallyChecked: QStyle.StateFlag.State_NoChange,
        }[state]
        style.drawPrimitive(element.PE_IndicatorItemViewItemCheck, part, painter, self.table)

        font = self.table.font()
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(self.table.palette().color(QPalette.ColorRole.Text))
        label = painter.fontMetrics().elidedText(proxy.heading_text(group), Qt.TextElideMode.ElideRight, text.width())
        painter.drawText(text, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
        painter.restore()


class GroupedTable(QTableView):
    """Click a heading to collapse or expand its logs, or its checkbox to tick them."""

    heading_clicked = Signal(object, bool)  # LogGroup, whether its checkbox was clicked

    def __init__(self, proxy: LogFilterProxy, parent=None) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self.setModel(proxy)
        self.setItemDelegate(_Delegate(self))
        # Headings stay in place when the list scrolls sideways, so they have to be drawn again.
        self.horizontalScrollBar().valueChanged.connect(lambda: self.viewport().update())

    def group_at(self, index):
        return self.proxy.group_at(index) if index.isValid() else None

    def heading_rects(self, row: QRect) -> tuple[QRect, QRect, QRect]:
        """Where the arrow, checkbox and text go for a heading in a row at the height of *row*."""
        style = self.style()
        w = style.pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth, None, self)
        h = style.pixelMetric(QStyle.PixelMetric.PM_IndicatorHeight, None, self)
        y = row.center().y()
        arrow = QRect(_MARGIN, y - 4, 9, 9)
        box = QRect(arrow.right() + _MARGIN, y - h // 2, w, h)
        left = box.right() + _MARGIN + 2
        return arrow, box, QRect(left, row.y(), max(0, self.viewport().width() - left - _MARGIN), row.height())

    def _heading_event(self, event) -> bool:
        """Act on a mouse press if it is on a heading. The selected logs stay selected."""
        index = self.indexAt(event.position().toPoint())
        group = self.group_at(index)
        if group is None:
            return False
        if event.button() == Qt.MouseButton.LeftButton:
            box = self.heading_rects(self.visualRect(index))[1].adjusted(-3, -4, 3, 4)
            self.heading_clicked.emit(group, box.contains(event.position().toPoint()))
        event.accept()
        return True

    def mousePressEvent(self, event) -> None:
        if not self._heading_event(event):
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if not self._heading_event(event):
            super().mouseDoubleClickEvent(event)

    def viewportEvent(self, event) -> bool:
        if event.type() == QEvent.Type.Resize:
            self.viewport().update()  # long headings are cut off at the new width
        return super().viewportEvent(event)
