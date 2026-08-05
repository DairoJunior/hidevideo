"""Role-based HTML filtering for the main app page (index.html).

This is the ONE place that decides which parts of ``index.html`` a given user
is allowed to receive. It follows the same security model as ``labels.py``:

- Filtering happens on the BACKEND before the response is serialized, so
  sensitive text (real model/technology names, methods, business rules) never
  reaches a non-admin client — not even via "View Source" or the raw network.
- Content is classified EXPLICITLY by the page author using HTML-comment
  markers (below). Nothing is guessed heuristically, so nothing leaks by
  omission.

Markers authored in ``index.html``:

  Block form (multi-line regions)::

      <!--ADMIN-ONLY:START-->
        ...full technical content (real names, methods, business rules)...
      <!--ADMIN-ONLY:END-->
      <!--USER-ONLY:START-->
        ...generic user-facing content (no names/tech/business rules)...
      <!--USER-ONLY:END-->

  Inline form (a single tooltip string, tag, subtitle on one line)::

      <!--A-->real technical text<!--/A--><!--U-->generic text<!--/U-->

For an admin we keep the ADMIN-ONLY / inline-A content and drop USER-ONLY /
inline-U. For everyone else (regular users and unauthenticated) we do the
opposite. In both cases the marker comments themselves are stripped so the
served HTML is clean.
"""

from __future__ import annotations

import re
from typing import Optional

from backend.auth.models import User

# --- marker literals ------------------------------------------------------
# Block markers (regions that may span multiple lines).
_ADMIN_BLOCK = re.compile(
    r"<!--ADMIN-ONLY:START-->.*?<!--ADMIN-ONLY:END-->", re.DOTALL
)
_USER_BLOCK = re.compile(
    r"<!--USER-ONLY:START-->.*?<!--USER-ONLY:END-->", re.DOTALL
)

# Inline markers (short spans, typically on one line).
_ADMIN_INLINE = re.compile(r"<!--A-->.*?<!--/A-->", re.DOTALL)
_USER_INLINE = re.compile(r"<!--U-->.*?<!--/U-->", re.DOTALL)

# Surviving marker comments to strip after selection.
_STRIP_MARKERS = re.compile(
    r"<!--(?:ADMIN-ONLY:START|ADMIN-ONLY:END|USER-ONLY:START|USER-ONLY:END|A|/A|U|/U)-->"
)


def render_index_html(html: str, user: Optional[User]) -> str:
    """Return ``html`` with role-inappropriate marked regions removed.

    Admins keep the ADMIN-ONLY / inline-A content; everyone else keeps the
    USER-ONLY / inline-U content. Marker comments are always stripped.
    """
    is_admin = bool(user is not None and user.is_admin)

    if is_admin:
        # Drop the generic user variants, keep the technical ones.
        html = _USER_BLOCK.sub("", html)
        html = _USER_INLINE.sub("", html)
    else:
        # Drop everything sensitive, keep the generic variants.
        html = _ADMIN_BLOCK.sub("", html)
        html = _ADMIN_INLINE.sub("", html)

    # Remove the surviving marker comments so the output is clean.
    return _STRIP_MARKERS.sub("", html)
