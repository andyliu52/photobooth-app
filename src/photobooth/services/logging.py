"""
Control logging for the app
"""

import logging
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Literal

from .. import LOG_PATH
from ..appconfig import appconfig
from .base import BaseService
from .sse import sse_service
from .sse.sse_ import SseEventLogRecord

## formatter ## # add %(name)s temporary to find other modules names to mute below
fmt = "%(asctime)s [%(levelname)8s] %(message)s (%(filename)s:%(lineno)s)"


class EventstreamLogHandler(logging.Handler):
    """
    Logging handler to emit events to eventstream;
    to be displayed in console.log on browser frontend
    """

    def __init__(self):
        logging.Handler.__init__(self)

    def emit(self, record: logging.LogRecord):
        sse_logrecord = SseEventLogRecord(
            time=datetime.fromtimestamp(record.created).strftime("%d.%b.%y %H:%M:%S"),
            level=record.levelname,
            message=record.getMessage(),
            name=record.name,
            funcName=record.funcName,
            lineno=str(record.lineno),
        )

        sse_service.dispatch_event(sse_logrecord)


class ConsoleColorFormatter(logging.Formatter):
    grey = "\x1b[90m"  # bright black / grey
    white = "\x1b[37m"  # standard white
    yellow = "\x1b[33m"  # yellow
    red = "\x1b[31m"  # red
    bold_red = "\x1b[1;31m"  # bold red
    reset = "\x1b[0m"  # reset to default

    FORMATS = {
        logging.DEBUG: grey + fmt + reset,
        logging.INFO: white + fmt + reset,
        logging.WARNING: yellow + fmt + reset,
        logging.ERROR: red + fmt + reset,
        logging.CRITICAL: bold_red + fmt + reset,
    }

    def format(self, record):
        log_fmt = self.FORMATS.get(record.levelno)
        formatter = logging.Formatter(log_fmt)
        return formatter.format(record)


class RecentLogsFileHandler(logging.FileHandler):
    """
    Logging handler that keeps only the recent logs, also if the app runs for weeks without a restart.

    A new file is started every hour or when the current file is full. That is also when old files are deleted.
    Files are never renamed, because Windows refuses that while another program reads the log.
    """

    FILE_PATTERN = "photobooth_*.log"
    MAX_AGE_S = 24 * 3600
    MAX_FILE_AGE_S = 3600
    MAX_FILE_BYTES = 5 * 1024**2
    MAX_TOTAL_BYTES = 50 * 1024**2

    def __init__(self, log_dir: Path):
        self._log_dir = log_dir
        self._file_started = time.time()
        super().__init__(filename=self._new_filename(), mode="a", encoding="utf-8", delay=True)

        # Includes the logs of other programs like rclone. This is safe only now, while they are not running yet.
        self.remove_old_logs("*.log")

    def emit(self, record: logging.LogRecord):
        try:
            if self._is_file_finished():
                self._start_new_file()
        except Exception:
            self.handleError(record)

        super().emit(record)

    def _new_filename(self) -> Path:
        return self._log_dir / f"photobooth_{datetime.now().astimezone().strftime('%Y%m%d_%H%M%S')}.log"

    def _is_file_finished(self) -> bool:
        if time.time() - self._file_started >= self.MAX_FILE_AGE_S:
            return True

        return self.stream is not None and os.fstat(self.stream.fileno()).st_size >= self.MAX_FILE_BYTES

    def _start_new_file(self):
        if self.stream:
            self.stream.close()
            self.stream = None  # emit opens the new file, same as with delay=True

        self.baseFilename = os.path.abspath(self._new_filename())
        self._file_started = time.time()

        self.remove_old_logs(self.FILE_PATTERN)

    def remove_old_logs(self, pattern: str):
        """delete logs that are too old, then the oldest logs of the app until the rest is within the size limit"""

        for path, stat in self._finished_logs(pattern):
            if stat.st_mtime < time.time() - self.MAX_AGE_S:
                self._remove(path)

        # the file that is started now can also grow to the maximum
        total_bytes = self.MAX_FILE_BYTES
        for path, stat in sorted(self._finished_logs(self.FILE_PATTERN), key=lambda log: log[1].st_mtime, reverse=True):
            total_bytes += stat.st_size
            if total_bytes > self.MAX_TOTAL_BYTES:
                self._remove(path)

    def _finished_logs(self, pattern: str) -> list[tuple[Path, os.stat_result]]:
        logs = []
        for path in self._log_dir.glob(pattern):
            try:
                if path.is_file() and os.path.abspath(path) != self.baseFilename:
                    logs.append((path, path.stat()))
            except OSError:
                pass  # deleted in the meantime

        return logs

    @staticmethod
    def _remove(path: Path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass  # Windows does not delete files that are open in another program. The next cleanup tries again.


class LoggingService(BaseService):
    """_summary_"""

    logging_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "DEBUG"

    def __init__(self):
        super().__init__()

        log_formatter = logging.Formatter(fmt=fmt)

        ## basic configuration
        # latest basicConfig adds a streamHandler output to console if not automatically called
        # earlier by some .warn .info or other
        # force=False because otherwise the pytest console logger stream handler gets deleted
        logging.basicConfig(level=logging.DEBUG, format=fmt, force=False)

        self.logging_level = appconfig.common.logging_level

        ## logger
        # default logger (root = None or "")
        # root logger also to be the template for all other loggers,
        # that are created in the app at a later time during run
        root_logger = logging.getLogger(name=None)

        # set level based on users config
        root_logger.setLevel(self.logging_level)

        ## handler
        # colorize console output.
        stream_handler = None
        for handler in root_logger.handlers:
            if isinstance(handler, logging.StreamHandler):
                stream_handler = handler
                stream_handler.setFormatter(ConsoleColorFormatter())
                break

        self.file_handler = RecentLogsFileHandler(Path(LOG_PATH))
        self.file_handler.setFormatter(log_formatter)

        # create rotatingFileHandler
        self.eventstream_handler = EventstreamLogHandler()
        self.eventstream_handler.setFormatter(log_formatter)

        ## wire logger and handler ##
        root_logger.addHandler(self.file_handler)
        root_logger.addHandler(self.eventstream_handler)

        ## mute other loggers
        self.other_loggers()

        ## add the exepthooks
        sys.excepthook = self._handle_sys_exception
        threading.excepthook = self._handle_threading_exception
        # no solution to handle exceptions in sep processes yet...

    def start(self):
        super().start()
        super().started()

    def stop(self):
        super().stop()
        super().stopped()

    def other_loggers(self):
        """mute some logger by rasing their log level"""

        for name in [
            "picamera2",
            "picamera2.picamera2",
            "PIL",
            "multipart",
            "requests",
            "urllib3",
            "urllib3_future",
            "pynng",
            "python_multipart.multipart",
            "statemachine",
        ]:
            # mute some other logger, by raising their debug level to INFO
            lgr = logging.getLogger(name=name)
            lgr.setLevel(logging.INFO)
            lgr.propagate = True

        for name in [
            "pywifi",
            "v4l2py",
            "linuxpy",
            "httpcore2",
            "httpx2",
        ]:
            # mute some other logger, by raising their debug level to INFO
            lgr = logging.getLogger(name=name)
            lgr.setLevel(logging.WARNING)
            lgr.propagate = True

        os.environ["OPENCV_LOG_LEVEL"] = "ERROR"

    def uvicorn(self):
        """_summary_"""

        for name in [
            "uvicorn.error",  # websockets.protocol appear as name uvicorn.error: https://github.com/encode/uvicorn/issues/562
            "uvicorn.access",
            "uvicorn",
        ]:
            lgr = logging.getLogger(name=name)
            lgr.setLevel(logging.WARNING)
            lgr.propagate = False
            lgr.handlers = [
                logging.root.handlers[0],  # this is the streamhandler if not in pytest.
                self.file_handler,
                self.eventstream_handler,
            ]

    @staticmethod
    def _handle_sys_exception(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return

        logging.getLogger(name="__main__").exception(
            f"Uncaught exception: {exc_type} {exc_value}",
            exc_info=(exc_type, exc_value, exc_traceback),
        )

    @staticmethod
    def _handle_threading_exception(args: threading.ExceptHookArgs):
        # report the failure
        logging.getLogger(name="__main__").exception(
            f"Uncaught exception in thread {args.thread}: {args.exc_type} {args.exc_value}",
            exc_info=(args.exc_type, BaseException(args.exc_value), args.exc_traceback),
        )
