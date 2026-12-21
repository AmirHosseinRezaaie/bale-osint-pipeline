"""Minimal Bale Bot API client (Telegram-compatible HTTP surface)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import requests

from .config import Settings


class BotAPIError(RuntimeError):
    """A Bot API call failed; the message never contains the bot token."""

    def __init__(self, message: str, *, method: str | None = None, status: int | None = None):
        super().__init__(message)
        self.method = method
        self.status = status


class BaleBotAPI:
    def __init__(
        self,
        settings: Settings,
        *,
        session: requests.Session | None = None,
    ):
        self.base_url = settings.api_url()
        self.timeout = settings.request_timeout
        self.session = session or requests.Session()
        self.last_send_method: str | None = None

    def __repr__(self) -> str:  # never expose the token
        return "BaleBotAPI(<redacted>)"

    def _post(self, method: str, data: dict[str, Any] | None = None,
              files: dict[str, Any] | None = None) -> Any:
        url = f"{self.base_url}/{method}"
        try:
            response = self.session.post(url, data=data or {}, files=files, timeout=self.timeout)
        except requests.RequestException as exc:
            raise BotAPIError(f"{method} transport error: {type(exc).__name__}",
                              method=method) from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise BotAPIError(f"{method} returned non-JSON content", method=method,
                              status=response.status_code) from exc
        if not isinstance(payload, dict) or not payload.get("ok", False):
            description = ""
            if isinstance(payload, dict):
                description = str(payload.get("description") or "").strip()
            raise BotAPIError(description or f"{method} failed",
                              method=method, status=response.status_code)
        return payload.get("result")

    def get_me(self) -> dict[str, Any]:
        return self._post("getMe") or {}

    def get_updates(self, offset: int | None = None, timeout: float | None = None) -> list[dict[str, Any]]:
        data: dict[str, Any] = {"timeout": int(timeout if timeout is not None else 30)}
        if offset is not None:
            data["offset"] = int(offset)
        result = self._post("getUpdates", data=data)
        return result if isinstance(result, list) else []

    def send_message(self, chat_id: int | str, text: str,
                     reply_markup: dict[str, Any] | None = None,
                     parse_mode: str | None = None,
                     protect_content: bool = False) -> Any:
        data: dict[str, Any] = {"chat_id": chat_id, "text": text}
        if reply_markup:
            data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
        if parse_mode:
            data["parse_mode"] = parse_mode
        if protect_content:
            data["protect_content"] = "true"
        return self._post("sendMessage", data=data)

    def answer_callback_query(self, callback_query_id: str, text: str | None = None) -> Any:
        data: dict[str, Any] = {"callback_query_id": callback_query_id}
        if text:
            data["text"] = text
        return self._post("answerCallbackQuery", data=data)

    def send_gif(
        self,
        chat_id: int | str,
        gif: Path,
        *,
        webm: Path | None = None,
        caption: str | None = None,
    ) -> Any:
        """Send an animated GIF with graceful method fallbacks.

        Bale clones the Telegram Bot API shape but not every method is enabled on
        every deployment, so we try sendAnimation, then sendVideo (WEBM), then
        sendDocument. The first success wins.
        """
        attempts = [("sendAnimation", gif, "animation", "image/gif")]
        if webm is not None:
            attempts.append(("sendVideo", webm, "video", "video/webm"))
        attempts.append(("sendVideo", gif, "video", "image/gif"))
        attempts.append(("sendDocument", gif, "document", "image/gif"))

        last_error: BotAPIError | None = None
        self.last_send_method = None
        for method, path, field, mime in attempts:
            data: dict[str, Any] = {"chat_id": chat_id}
            if caption:
                data["caption"] = caption
            try:
                with path.open("rb") as handle:
                    result = self._post(
                        method, data=data,
                        files={field: (path.name, handle, mime)},
                    )
                    self.last_send_method = method
                    return result
            except BotAPIError as exc:
                last_error = exc
        raise last_error or BotAPIError("sendGif failed")

    def send_sticker(self, chat_id: int | str, file_id: str) -> Any:
        """Send a sticker that already exists on Bale by its file_id."""
        data: dict[str, Any] = {"chat_id": chat_id, "sticker": file_id}
        self.last_send_method = "sendSticker"
        return self._post("sendSticker", data=data)

    def send_animation(self, chat_id: int | str, file_id: str) -> Any:
        """Send an existing GIF/animation by file_id (admin media preview)."""
        data: dict[str, Any] = {"chat_id": chat_id, "animation": file_id}
        return self._post("sendAnimation", data=data)

    def send_document(self, chat_id: int | str, path: Path, *, caption: str | None = None) -> Any:
        """Upload a generated local report file to the requesting chat."""
        data: dict[str, Any] = {"chat_id": chat_id}
        if caption:
            data["caption"] = caption
        with path.open("rb") as handle:
            return self._post("sendDocument", data=data,
                              files={"document": (path.name, handle, "application/octet-stream")})

    def delete_message(self, chat_id: int | str, message_id: int) -> None:
        """Best-effort removal of an old menu message (the API may refuse old ids)."""
        try:
            self._post("deleteMessage", data={"chat_id": chat_id, "message_id": message_id})
        except BotAPIError:
            pass
