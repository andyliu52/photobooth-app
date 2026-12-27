import logging
import logging.config
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from ... import LOG_PATH
from ...services.logging import RecentLogsFileHandler

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/debug", tags=["admin", "logs"])


@router.get("/log/latest")
async def get_log_latest():
    """provide the logs of the last 24 hours to download, oldest first"""

    try:
        # a log can be deleted by the regular cleanup while it is read here
        list_of_paths = sorted(Path(LOG_PATH).glob(RecentLogsFileHandler.FILE_PATTERN), key=lambda p: p.stat().st_mtime)
        logs = [path.read_text(encoding="utf-8", errors="replace") for path in list_of_paths]
    except Exception as exc:
        raise HTTPException(status_code=500, detail="error getting log") from exc

    if not logs:
        raise HTTPException(status_code=404, detail="no log files found")

    logger.info(f"getting latest logs from {len(logs)} files")

    return Response(content="".join(logs), media_type="text/plain")
