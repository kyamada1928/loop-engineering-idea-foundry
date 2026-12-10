"""OpenClaw 2026.7 Telegram inline-keyboard render contract.

Mirrors the installed OpenClaw presentation → Telegram reply_markup path:

- normalizeMessagePresentation / normalizeButton (label + value|url)
- buildTelegramPresentationButtons (one chunked row group per buttons block)
- toInlineKeyboardButton (text + callback_data|url, no style)

This is the canonical outbound check idea-foundry applies before
`openclaw message send --presentation`. It does not talk to Telegram and
never reads bot tokens.
"""

BUTTON_DELIVERY = "inline_keyboard_v1"
TELEGRAM_CALLBACK_DATA_MAX_BYTES = 64
TELEGRAM_INTERACTIVE_ROW_SIZE = 3


def _opt_str(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def normalize_presentation_button(raw):
    if not isinstance(raw, dict):
        return None
    label = _opt_str(raw.get("label")) or _opt_str(raw.get("text"))
    value = _opt_str(raw.get("value")) or _opt_str(raw.get("callbackData")) or _opt_str(raw.get("callback_data"))
    url = _opt_str(raw.get("url"))
    if not label or (not value and not url):
        return None
    style = raw.get("style")
    button = {"label": label}
    if value:
        button["value"] = value
    if url:
        button["url"] = url
    if style in {"primary", "secondary", "success", "danger"}:
        button["style"] = style
    return button


def normalize_message_presentation(raw):
    if not isinstance(raw, dict):
        return None
    blocks = []
    for entry in raw.get("blocks") or []:
        if not isinstance(entry, dict):
            continue
        block_type = _opt_str(entry.get("type"))
        if block_type == "buttons":
            buttons = [button for button in (normalize_presentation_button(item) for item in entry.get("buttons") or []) if button]
            if buttons:
                blocks.append({"type": "buttons", "buttons": buttons})
        elif block_type in {"text", "context"}:
            text = _opt_str(entry.get("text"))
            if text:
                blocks.append({"type": block_type, "text": text})
    title = _opt_str(raw.get("title"))
    if not title and not blocks:
        return None
    return {**({"title": title} if title else {}), "blocks": blocks}


def presentation_has_button_blocks(presentation):
    if not isinstance(presentation, dict):
        return False
    for entry in presentation.get("blocks") or []:
        if isinstance(entry, dict) and entry.get("type") == "buttons":
            return True
    return False


def _telegram_inline_button(button):
    text = button.get("label")
    if not text:
        return None
    if button.get("url"):
        return {"text": text, "url": button["url"]}
    value = button.get("value")
    if not value or len(value.encode("utf-8")) > TELEGRAM_CALLBACK_DATA_MAX_BYTES:
        return None
    return {"text": text, "callback_data": value}


def render_telegram_inline_keyboard(presentation):
    """Return Telegram reply_markup for an OpenClaw presentation payload."""
    normalized = normalize_message_presentation(presentation)
    rows = []
    for block in (normalized or {}).get("blocks") or []:
        if block.get("type") != "buttons":
            continue
        converted = [item for item in (_telegram_inline_button(button) for button in block.get("buttons") or []) if item]
        for index in range(0, len(converted), TELEGRAM_INTERACTIVE_ROW_SIZE):
            row = converted[index : index + TELEGRAM_INTERACTIVE_ROW_SIZE]
            if row:
                rows.append(row)
    return {"inline_keyboard": rows}


def require_telegram_inline_keyboard(presentation):
    markup = render_telegram_inline_keyboard(presentation)
    if not markup.get("inline_keyboard"):
        raise ValueError("Telegram presentation did not render inline_keyboard")
    return markup


def callback_data_values(markup):
    values = []
    for row in markup.get("inline_keyboard") or []:
        for button in row:
            if isinstance(button, dict) and button.get("callback_data"):
                values.append(button["callback_data"])
    return values
