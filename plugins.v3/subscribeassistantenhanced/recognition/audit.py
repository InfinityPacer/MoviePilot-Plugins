"""识别增强审计摘要工具。"""
import hashlib
import re

from ..shared.log import truncate_log_value


_URL_RE = re.compile(r"(?:https?|ftp)://\S+|magnet:\?\S+", re.IGNORECASE)
_AUTH_SCHEME_RE = re.compile(
    r"(?i)\b(?:authorization|auth)\s*(?::|=)?\s*(?:bearer|basic|digest|token)\s+[^\s&;,|]+"
)
_SECRET_RE = re.compile(
    r"(?i)\b(token|passkey|apikey|api_key|authorization|auth|password|passwd|pwd|sid|session|cookie)"
    r"\s*[:=]\s*[^&\s]+"
)
_COOKIE_HEADER_RE = re.compile(
    r"(?i)\bcookie\s*(?::|=)\s*[^\r\n|]*[^\s\r\n|]|\bcookie\s+(?=[\w.-]+\s*=)[^\r\n|]*[^\s\r\n|]"
)
# 仅匹配边界起始的绝对路径，避免误伤标题里「类型:剧情/爱情/历史」等斜杠分隔文本。
_LOCAL_PATH_RE = re.compile(
    r"(?<![^\s\"'(\[{=：:])"
    r"(?:"
    r"/[A-Za-z0-9._-]+(?:/[^\s|；;，,\"')\]}]+)+"
    r"|(?:/[^\s|；;，,\"')\]}]+)+/[^\s|；;，,\"')\]}]+\.[A-Za-z0-9]{1,8}"
    r"|(?:/[^\s|；;，,\"')\]}]+){3,}"
    r")"
)


def candidate_fingerprint(torrent_info) -> str:
    """生成稳定候选指纹；输入可含敏感 URL，但输出只暴露不可逆短摘要。"""
    raw = "\n".join([
        str(getattr(torrent_info, "enclosure", "") or ""),
        str(getattr(torrent_info, "page_url", "") or ""),
        str(getattr(torrent_info, "site_name", "") or getattr(torrent_info, "site", "") or ""),
        str(getattr(torrent_info, "title", "") or ""),
    ])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def redact_sensitive_text(value) -> str:
    """脱敏审计文本中的链接和常见凭据字段，避免日志暴露站点令牌。"""
    text = str(value or "")
    text = _URL_RE.sub("[redacted-url]", text)
    text = _AUTH_SCHEME_RE.sub("[redacted-secret]", text)
    text = _COOKIE_HEADER_RE.sub("[redacted-secret]", text)
    text = _SECRET_RE.sub("[redacted-secret]", text)
    return _LOCAL_PATH_RE.sub("[redacted-path]", text)


def sanitize_candidate_summary(
    torrent_info,
    max_length: int = 260,
    *,
    include_description: bool = True,
) -> str:
    """候选审计摘要：优先保留站点、短指纹与完整脱敏标题，剩余空间再附副标题。"""
    site = getattr(torrent_info, "site_name", None) or getattr(torrent_info, "site", None) or "-"
    fp = candidate_fingerprint(torrent_info)
    prefix = f"{site} #{fp}"
    title_raw = redact_sensitive_text(getattr(torrent_info, "title", "") or "").strip()
    desc_raw = (
        redact_sensitive_text(getattr(torrent_info, "description", "") or "").strip()
        if include_description
        else ""
    )
    if not title_raw and not desc_raw:
        return truncate_log_value(prefix, max_length)

    title_budget = max(0, max_length - len(prefix) - 1)
    if title_raw and title_budget > 0:
        title = truncate_log_value(title_raw, title_budget)
        base = f"{prefix} {title}"
    else:
        base = prefix

    if desc_raw:
        desc_budget = max_length - len(base) - 1
        if desc_budget >= 12:
            desc = truncate_log_value(desc_raw, min(desc_budget, 120))
            base = f"{base} {desc}"

    return truncate_log_value(base, max_length)
