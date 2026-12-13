"""Request/response logging middleware (moved out of main.py).

Logs every request and response body to the "http" logger, or to the participant's own http.log when
per-participant logs are on (see utils/participant_logs.py). Also sets the current participant for
the request, so traces written while handling it follow the same participant.
"""

from __future__ import annotations

import json
import logging
import time

from fastapi import FastAPI, Request
from fastapi.responses import Response as RawResponse

from utils.participant_logs import HEADER, current_participant, http_logger_for, parse_participant

logger = logging.getLogger("main")


def install_request_logging(app: FastAPI) -> None:
    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        pid = parse_participant(request.headers.get(HEADER))
        token = current_participant.set(pid)
        log = http_logger_for(pid)
        try:
            method = request.method
            path = request.url.path

            # Read and log request body (Starlette caches the bytes so downstream handlers can still read it)
            body_bytes = await request.body()
            try:
                req_body_str = json.dumps(json.loads(body_bytes), ensure_ascii=False, indent=2) if body_bytes else "{}"
            except Exception:
                req_body_str = body_bytes.decode("utf-8", errors="replace")

            logger.info("REQUEST  %s %s started", method, path)
            log.info(">>> %s %s\n%s", method, path, req_body_str)

            start = time.time()
            try:
                response = await call_next(request)
                duration = time.time() - start

                # Buffer response body so we can log it, then re-wrap to send to client
                resp_chunks = []
                async for chunk in response.body_iterator:
                    resp_chunks.append(chunk)
                resp_bytes = b"".join(resp_chunks)
                try:
                    resp_body_str = json.dumps(json.loads(resp_bytes), ensure_ascii=False, indent=2)
                except Exception:
                    resp_body_str = resp_bytes.decode("utf-8", errors="replace")

                logger.info("REQUEST  %s %s completed (%.1fs) %s", method, path, duration, response.status_code)
                log.info("<<< %s %s [%s] (%.1fs)\n%s", method, path, response.status_code, duration, resp_body_str)

                return RawResponse(
                    content=resp_bytes,
                    status_code=response.status_code,
                    headers=dict(response.headers),
                    media_type=response.media_type,
                )
            except Exception as e:
                duration = time.time() - start
                logger.error("REQUEST  %s %s failed (%.1fs): %s", method, path, duration, e)
                log.error("!!! %s %s failed (%.1fs): %s", method, path, duration, e)
                raise
        finally:
            current_participant.reset(token)
