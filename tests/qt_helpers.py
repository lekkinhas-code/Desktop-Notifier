"""Helpers shared by the tests that build Qt widgets."""

from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication


def delete_now(widget):
    """
    Deletes a widget (and its children) right away, at the end of a test.

    deleteLater() alone waits for an event loop, which the tests don't run,
    so old windows would pile up until Python's garbage collector freed
    them at some random later moment. If that happened while Qt was going
    through every widget, e.g. in the next test's app.setStyleSheet(), Qt
    would touch a deleted widget and the test run would crash.
    """
    widget.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
