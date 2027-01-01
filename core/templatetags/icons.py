"""One drawing of every icon the pages use: ``{% icon "send" %}``.

Each is a 24-unit line drawing that takes the colour of the text beside it. An icon is never
the only name of a control: the words stand beside it, or in the control's own label, so the
drawing itself is hidden from a screen reader. Static scripts draw the same set through
``static/js/icons.js``.
"""

from __future__ import annotations

from django import template
from django.utils.html import format_html
from django.utils.safestring import SafeString, mark_safe
from django.utils.translation import get_language

register = template.Library()

#: name -> the drawing inside a 24 by 24 box.
ICONS: dict[str, str] = {
    "alert": '<circle cx="12" cy="12" r="9.5"/><path d="M12 7.5v5M12 16.2h.01"/>',
    "arrow-forward": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "attach": (
        '<path d="m21.4 11-9.2 9.2a6 6 0 0 1-8.5-8.5l8.6-8.5a4 4 0 1 1 5.7 5.6l-8.6 8.6a2 2 0 '
        '0 1-2.8-2.9l8.5-8.4"/>'
    ),
    "bars": '<path d="M4 20v-5M9 20V9M14 20v-8M19 20V5"/>',
    "book": (
        '<path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/>'
        '<path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/>'
    ),
    "briefcase": (
        '<rect width="20" height="14" x="2" y="7" rx="2"/>'
        '<path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>'
    ),
    "calendar": (
        '<rect width="18" height="18" x="3" y="4" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>'
    ),
    "chart": '<path d="M18 20V10M12 20V4M6 20v-6"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "chevron-back": '<path d="m15 18-6-6 6-6"/>',
    "chevron-down": '<path d="m6 9 6 6 6-6"/>',
    "chevron-forward": '<path d="m9 18 6-6-6-6"/>',
    "chevron-up": '<path d="m18 15-6-6-6 6"/>',
    "clock": '<circle cx="12" cy="12" r="9.5"/><path d="M12 6.5V12l3.5 2"/>',
    "close": '<path d="M18 6 6 18M6 6l12 12"/>',
    "copy": (
        '<rect width="14" height="14" x="8" y="8" rx="2"/>'
        '<path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>'
    ),
    "database": (
        '<ellipse cx="12" cy="5" rx="9" ry="3"/>'
        '<path d="M3 5v14a9 3 0 0 0 18 0V5M3 12a9 3 0 0 0 18 0"/>'
    ),
    "download": (
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5M12 15V3"/>'
    ),
    "edit": '<path d="M12 20h9M16.4 3.6a2.1 2.1 0 0 1 3 3L7.4 18.6l-4 1.1 1.1-4z"/>',
    "expand": '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>',
    "external": (
        '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
    ),
    "eye": (
        '<path d="M2.06 12.35a1 1 0 0 1 0-.7 10.75 10.75 0 0 1 19.88 0 1 1 0 0 1 0 .7 10.75 '
        '10.75 0 0 1-19.88 0"/>'
        '<circle cx="12" cy="12" r="3"/>'
    ),
    "file": (
        '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/>'
        '<path d="M14 2v4a2 2 0 0 0 2 2h4M16 13H8M16 17H8"/>'
    ),
    "filter": '<path d="M3 5h18M7 12h10M10 19h4"/>',
    "flag": '<path d="M4 22V4M4 15s1-1 4-1 5 2 8 2 4-1 4-1V4s-1 1-4 1-5-2-8-2-4 1-4 1"/>',
    "globe": (
        '<circle cx="12" cy="12" r="9.5"/>'
        '<path d="M12 2.5a14 14 0 0 0 0 19 14 14 0 0 0 0-19M2.5 12h19"/>'
    ),
    "graduation": (
        '<path d="M21.42 10.92a1 1 0 0 0-.02-1.84L12.83 5.18a2 2 0 0 0-1.66 0L2.6 9.08a1 1 0 0 '
        '0 0 1.83l8.57 3.91a2 2 0 0 0 1.66 0z"/>'
        '<path d="M22 10v6M6 12.5V16a6 3 0 0 0 12 0v-3.5"/>'
    ),
    "grid": (
        '<rect width="18" height="18" x="3" y="3" rx="2"/>'
        '<path d="M3 9h18M3 15h18M9 3v18M15 3v18"/>'
    ),
    "grip": (
        '<path d="M9 5h.01M9 12h.01M9 19h.01M15 5h.01M15 12h.01M15 19h.01" stroke-width="2.4"/>'
    ),
    "history": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3.5 2"/>',
    "home": '<path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M9 22V12h6v10"/>',
    "info": '<circle cx="12" cy="12" r="9.5"/><path d="M12 16.5v-5M12 7.8h.01"/>',
    "key": '<circle cx="8" cy="15" r="5"/><path d="m11.5 11.5 8-8M17 6l3 3"/>',
    "layers": (
        '<path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 '
        '1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/>'
        '<path d="m22 12-8.58 3.91a2 2 0 0 1-1.66 0L2 12M22 17l-8.58 3.91a2 2 0 0 1-1.66 0L2 '
        '17"/>'
    ),
    "link": (
        '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 '
        '3a5 5 0 0 0 7 7l1.7-1.7"/>'
    ),
    "list": '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
    "lock": (
        '<rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>'
    ),
    "menu": '<path d="M4 12h16M4 6h16M4 18h16"/>',
    "message": '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    "minus": '<path d="M5 12h14"/>',
    "moon": '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
    "more": '<path d="M12 12h.01M19 12h.01M5 12h.01" stroke-width="2.6"/>',
    "panel": '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M9 3v18"/>',
    "panel-end": '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M15 3v18"/>',
    "pin": (
        '<path d="M12 17v5M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 '
        "1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 "
        '1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>'
    ),
    "play": '<path d="m7 4 13 8-13 8z"/>',
    "plus": '<path d="M5 12h14M12 5v14"/>',
    "print": (
        '<path d="M6 9V2h12v7M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 '
        '1-2 2h-2"/>'
        '<path d="M6 14h12v8H6z"/>'
    ),
    "redo": '<path d="M21 7v6h-6"/><path d="M3 17a9 9 0 0 1 9-9 9 9 0 0 1 6 2.3l3 2.7"/>',
    "refresh": (
        '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8M21 3v5h-5M21 12a9 9 0 0 '
        '1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16M8 16H3v5"/>'
    ),
    "room": (
        '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/>'
    ),
    "search": '<circle cx="11" cy="11" r="7.5"/><path d="m21 21-4.5-4.5"/>',
    "send": '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
    "shield": (
        '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 '
        "1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 "
        '1z"/>'
    ),
    "sign-out": '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
    "sliders": '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
    "sort": '<path d="m8 9 4-4 4 4M16 15l-4 4-4-4"/>',
    "split": '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M12 3v18M3 12h18"/>',
    "stop": '<rect width="13" height="13" x="5.5" y="5.5" rx="1.5"/>',
    "swap": '<path d="M8 3 4 7l4 4M4 7h16M16 21l4-4-4-4M20 17H4"/>',
    "trash": (
        '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 '
        '0 1 2 2v2"/>'
    ),
    "undo": '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13"/>',
    "upload": (
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m17 8-5-5-5 5M12 3v12"/>'
    ),
    "user": '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    "users": (
        '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/>'
        '<path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>'
    ),
    "warning": (
        '<path d="m21.7 18-8-14a2 2 0 0 0-3.4 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3"/>'
        '<path d="M12 9v4M12 17h.01"/>'
    ),
}

#: These point somewhere, so they turn with the reading direction.
DIRECTIONAL = frozenset(
    {
        "arrow-forward",
        "chevron-back",
        "chevron-forward",
        "external",
        "list",
        "panel",
        "panel-end",
        "play",
        "redo",
        "send",
        "sign-out",
        "swap",
        "undo",
    }
)


@register.simple_tag
def icon(name: str, size: int = 16, extra: str = "") -> SafeString:
    """The drawing ``name``, ``size`` pixels square."""
    turns = " ic-dir" if name in DIRECTIONAL else ""
    more = f" {extra}" if extra else ""
    return format_html(
        '<svg class="ic{}{}" width="{}" height="{}" viewBox="0 0 24 24" aria-hidden="true">{}</svg>',
        turns,
        more,
        size,
        size,
        # The drawings above, never a visitor's words.
        mark_safe(ICONS[name]),  # noqa: S308  # nosec B308 B703
    )


@register.simple_block_tag(end_name="endinfo")
def info(content: SafeString, element_id: str) -> SafeString:
    """``{% info "thisId" %}What it means.{% endinfo %}``: a sign beside a name, and behind it, in
    the page's language, what the name means (static/js/ux-controls.js shows it)."""
    label = "توضيح" if (get_language() or "").startswith("ar") else "Explanation"
    return format_html(
        '<button type="button" class="ux-info" aria-label="{0}" aria-describedby="{1}">{2}</button>'
        '<span id="{1}" hidden>{3}</span><noscript>{3}</noscript>',
        label,
        element_id,
        icon("info", 16),
        content,
    )
