import logging
import logging.handlers

from app import logger as app_logger


def _restore_root(handlers, level):
    root = logging.getLogger()
    for handler in list(root.handlers):
        if handler not in handlers:
            root.removeHandler(handler)
            handler.close()
    root.setLevel(level)


def test_unwritable_log_file_falls_back_to_console_and_buffer(monkeypatch, tmp_path):
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    monkeypatch.setattr(app_logger, "LOG_DIR", tmp_path / "logs")

    def refuse(*_args, **_kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(app_logger.logging.handlers, "RotatingFileHandler", refuse)
    try:
        app_logger.setup_logging()
        added = [h for h in root.handlers if h not in before]
        assert not any(isinstance(h, logging.FileHandler) for h in added)
        assert any(isinstance(h, app_logger._BufferHandler) for h in added)
        messages = [entry["msg"] for entry in app_logger.get_buffer("WARNING")]
        assert any("niet schrijfbaar" in message for message in messages)
    finally:
        _restore_root(before, level)


def test_writable_log_file_keeps_rotating_handler(monkeypatch, tmp_path):
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    monkeypatch.setattr(app_logger, "LOG_DIR", tmp_path / "logs")
    try:
        app_logger.setup_logging()
        added = [h for h in root.handlers if h not in before]
        assert any(isinstance(h, logging.handlers.RotatingFileHandler) for h in added)
        assert (tmp_path / "logs" / "spoortrack.log").exists()
    finally:
        _restore_root(before, level)
