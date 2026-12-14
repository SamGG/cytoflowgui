"""Tooltips on several lines: a filter of the whole application wraps a long plain-text tooltip at about
WIDTH characters before Qt shows it (widgets, menu items, items of lists and tables; the plugins' tooltips too).

Line breaks already in the text are kept, words longer than a line (paths, URLs) are not cut, and rich text is
left to Qt, which wraps it itself."""
from __future__ import annotations

import textwrap

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import Qt as QtGui          # Qt.mightBeRichText is in the QtGui flavour of Qt
from PySide6.QtWidgets import QAbstractItemView, QApplication, QMenu, QToolTip, QWidget

WIDTH = 120


def wrap_tooltip(text: str, width: int = WIDTH) -> str:
    """The text with every line longer than `width` wrapped at the spaces; rich text is returned unchanged."""
    if not text or QtGui.mightBeRichText(text):
        return text
    out = []
    for line in text.split("\n"):
        if len(line) <= width:
            out.append(line)
        else:
            out.append(textwrap.fill(line, width, break_long_words=False, break_on_hyphens=False))
    return "\n".join(out)


def tooltip_of(obj: QWidget, pos) -> str:
    """The tooltip Qt would show for this widget at pos (a menu item, an item of a list or table, the widget)."""
    if isinstance(obj, QMenu):
        action = obj.actionAt(pos)
        return action.toolTip() if action is not None and obj.toolTipsVisible() else ""
    view = obj.parent()
    if isinstance(view, QAbstractItemView) and obj is view.viewport():
        index = view.indexAt(pos)
        value = index.data(Qt.ItemDataRole.ToolTipRole) if index.isValid() else None
        return value if isinstance(value, str) else ""
    return obj.toolTip()


class TooltipWrapper(QObject):
    """Installed on the application: shows the wrapped text in place of a long tooltip."""

    def eventFilter(self, obj, event) -> bool:
        if event.type() != QEvent.Type.ToolTip or not isinstance(obj, QWidget):
            return False
        text = tooltip_of(obj, event.pos())
        wrapped = wrap_tooltip(text)
        if not text or wrapped == text:
            return False                     # nothing to change: Qt shows it (or asks the parent)
        QToolTip.showText(event.globalPos(), wrapped, obj)
        return True


def install(app: QApplication) -> TooltipWrapper:
    """Wrap the long tooltips of the whole application (kept on the application, so it lives as long)."""
    wrapper = TooltipWrapper(app)
    app.installEventFilter(wrapper)
    return wrapper
