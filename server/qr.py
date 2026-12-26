"""QR codes for the site's own join links (family chats and call rooms), drawn as SVG."""

import io
import re
from urllib.parse import parse_qs, urlsplit

import qrcode
import qrcode.image.svg

_PATH = re.compile(r"^/(f|r)/[A-Za-z0-9_-]{1,64}$")
_QUERY_OK = {"as": {"elder", "grandchild", "child"}, "m": None}


def _allowed(link: str, host: str) -> bool:
    try:
        u = urlsplit(link)
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not host or u.netloc != host or u.fragment:
        return False
    if not _PATH.match(u.path):
        return False
    for key, values in parse_qs(u.query, keep_blank_values=True).items():
        if key not in _QUERY_OK or len(values) != 1:
            return False
        ok = _QUERY_OK[key]
        if ok is not None and values[0] not in ok:
            return False
        if ok is None and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", values[0]):
            return False
    return len(link) <= 300


def qr_svg(link: str, host: str) -> str | None:
    """SVG text for `link`, or None when it is not one of this site's join links."""
    if not _allowed(link, host):
        return None
    qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(link)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathFillImage)
    out = io.BytesIO()
    img.save(out)
    return out.getvalue().decode("utf-8")
