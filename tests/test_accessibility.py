"""Colours people must be able to see: defects D-02 and D-08 of docs/defect-log.md.

The contrast is computed with the formula of WCAG 2.1 from the colours in public/styles.css,
so a later change of a colour can not quietly make the focus or the fields invisible again.
Lines and frames need 3:1 against what is around them, normal text 4.5:1."""

import re
from pathlib import Path

CSS = (Path(__file__).resolve().parent.parent / "public" / "styles.css").read_text(encoding="utf-8")
WHITE = "#ffffff"


def variable(name: str) -> str:
    match = re.search(rf"--{name}:\s*([^;]+);", CSS)
    assert match, f"--{name} is not defined in styles.css"
    return match.group(1).strip()


def rgba(colour: str | tuple) -> tuple:
    """#rrggbb or rgba(r, g, b, a) as (r, g, b, alpha) with r, g, b from 0 to 255."""
    if isinstance(colour, tuple):
        return colour
    if colour.startswith("#"):
        return (*(int(colour[i:i + 2], 16) for i in (1, 3, 5)), 1.0)
    numbers = [float(number) for number in re.findall(r"[\d.]+", colour)]
    return (*numbers[:3], numbers[3] if len(numbers) > 3 else 1.0)


def over(top: str, bottom: str) -> tuple:
    """A see-through colour painted over another one."""
    r, g, b, alpha = rgba(top)
    below = rgba(bottom)
    return (*(mine * alpha + theirs * (1 - alpha) for mine, theirs in zip((r, g, b), below[:3])), 1.0)


def luminance(colour) -> float:
    def channel(value: float) -> float:
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    r, g, b, _ = rgba(colour)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(first, second) -> float:
    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


TOP_BAR = (variable("purple"), variable("blue"))             # the two ends of the top bar gradient


def test_the_contrast_formula():
    assert round(contrast("#000000", WHITE), 1) == 21.0
    assert round(contrast("#d2c6fb", WHITE), 2) == 1.59          # the old field border, as measured in the audit


def test_d02_keyboard_focus_is_visible_on_white_and_on_the_top_bar():
    assert contrast(variable("focus"), WHITE) >= 3               # was 2.14:1
    for end in TOP_BAR:
        assert contrast(variable("focus-on-dark"), end) >= 3     # was about 1:1


def test_d08_field_borders_and_menu_buttons_can_be_seen():
    assert contrast(variable("field-border"), WHITE) >= 3        # was 1.59:1
    for end in TOP_BAR:                                          # white text of the menu buttons, was 3.93:1
        assert contrast(WHITE, over(variable("nav-backing"), end)) >= 4.5


def test_d08_fields_use_16px_on_phones():
    """A smaller text makes an iPhone zoom into the page when a field is tapped."""
    phone = CSS[CSS.index("@media (max-width: 760px)"):]
    assert re.search(r"input, select, textarea \{[^}]*font-size: 16px", phone)
