"""Bounded real-process checks for cancel, timeout, and superseded OCR jobs."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
import time

import pytest
from PySide6.QtCore import QProcess
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import ui_components


WORKER = """import json, sys, time
from pathlib import Path
time.sleep(float(sys.argv[2]))
Path(sys.argv[1]).write_text(json.dumps({'text': sys.argv[3], 'engine': 'Test engine',
    'source_evidence': {'version': 1, 'image_size': [40, 30], 'words': []}}), encoding='utf-8')
"""


def wait_until(predicate, timeout_ms=15000):
    deadline = time.monotonic() + timeout_ms / 1000
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(10)
    assert predicate(), "The worker did not reach the expected state before the test deadline"


@pytest.fixture
def worker_controller(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    plans = []

    class PlannedProcess(QProcess):
        def start(self, program, arguments):
            delay, text = plans.pop(0)
            super().start(program, ["-B", "-S", "-c", WORKER, arguments[-1], str(delay), text])

    monkeypatch.setattr(ui_components, "QProcess", PlannedProcess)
    # Every test's input/result images stay under the new application's folder.
    monkeypatch.setattr(ui_components.tempfile, "tempdir", str(tmp_path))
    controller = ui_components.OCRController(timeout_ms=12000)
    completed, failed, busy = [], [], []
    controller.completed.connect(lambda *values: completed.append(values))
    controller.failed.connect(failed.append)
    controller.busyChanged.connect(busy.append)
    image = QImage(40, 30, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    yield controller, plans, image, completed, failed, busy
    controller.shutdown()
    app.processEvents()


def test_cancel_stops_worker_and_never_publishes_its_result(worker_controller):
    controller, plans, image, completed, failed, busy = worker_controller
    plans.append((5, "Canceled load"))
    controller.start(image)
    wait_until(lambda: controller.process.state() == QProcess.ProcessState.Running)
    controller.cancel()
    wait_until(lambda: not controller.jobs)
    assert controller.process is None
    assert completed == []
    assert len(failed) == 1 and "canceled" in failed[0].lower()
    assert busy == [True, False]


def test_timeout_stops_worker_without_blocking_the_event_loop(worker_controller):
    controller, plans, image, completed, failed, busy = worker_controller
    controller.timeout_ms = 75
    plans.append((5, "Timed out load"))
    started = time.monotonic()
    controller.start(image)
    wait_until(lambda: bool(failed))
    wait_until(lambda: not controller.jobs)
    assert time.monotonic() - started < 3
    assert completed == []
    assert len(failed) == 1 and "longer" in failed[0]
    assert busy == [True, False]


def test_replacing_scan_ignores_old_result_and_keeps_new_job(worker_controller):
    controller, plans, image, completed, failed, busy = worker_controller
    plans.extend([(5, "Old load"), (0.05, "Current load")])
    controller.start(image)
    wait_until(lambda: controller.process.state() == QProcess.ProcessState.Running)
    old_sequence = controller.sequence
    old_output = Path(controller.jobs[old_sequence][3])
    # The old worker may already have written a result when a newer load starts.
    old_output.write_text('{"text":"Old load","engine":"Test engine"}', encoding="utf-8")
    controller.start(image, preserve=True)
    wait_until(lambda: bool(completed))
    wait_until(lambda: not controller.jobs)
    assert completed == [("Current load", "Test engine", True, None,
                          {"version": 1, "image_size": [40, 30], "words": []})]
    assert failed == []
    assert busy == [True, False, True, False]


DAEMON_WORKER = """import json, sys, time
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    if req.get('cmd') == 'quit':
        break
    delay = 0.02
    time.sleep(delay)
    Path = __import__('pathlib').Path
    Path(req['output']).write_text(json.dumps({'text': f"Load {req['id']}", 'engine': 'Daemon engine'}), encoding='utf-8')
    sys.stdout.write(json.dumps({'id': req['id'], 'code': 0}) + '\\n')
    sys.stdout.flush()
"""


def test_persistent_daemon_reuses_worker_and_recovers_after_cancel(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    starts = []

    class PlannedDaemon(QProcess):
        def start(self, program, arguments):
            starts.append(arguments)
            super().start(program, ["-B", "-S", "-u", "-c", DAEMON_WORKER])

    monkeypatch.setattr(ui_components, "QProcess", PlannedDaemon)
    monkeypatch.setattr(ui_components.tempfile, "tempdir", str(tmp_path))
    controller = ui_components.OCRController(timeout_ms=12000, persistent=True)
    completed, failed = [], []
    controller.completed.connect(lambda *values: completed.append(values))
    controller.failed.connect(failed.append)
    image = QImage(40, 30, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    try:
        controller.warm_up()
        wait_until(lambda: controller.daemon is not None and controller.daemon.state() == QProcess.ProcessState.Running)
        controller.start(image)
        wait_until(lambda: len(completed) == 1)
        controller.start(image, preserve=True)
        wait_until(lambda: len(completed) == 2)
        assert len(starts) == 1
        assert completed[0][0] == "Load 1"
        assert completed[1][0] == "Load 2"
        assert completed[1][2] is True
        controller._idle.start(50)
        wait_until(lambda: controller.daemon is None)
        controller.start(image)
        wait_until(lambda: len(completed) == 3)
        assert len(starts) == 2 and not failed
        controller.cancel(announce=False)
    finally:
        controller.shutdown()
        app.processEvents()
