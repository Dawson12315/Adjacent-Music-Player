"""The themes a client may wear, named once for the server to check against.

The palettes themselves live in the clients (CSS variables on the web, a
token object on the phone); the server only keeps the listener's choice so
every device they sign in on wears the same one. Adjacent is the default and
the look the app ships with. There is no free colour: the list is the whole
menu.

Green is a calendar colour only. No year-round theme is green and none may
be added; three calendar themes wear it (Spring and Easter the brand's own
soft green, St Patrick's its holiday green), and the clients' tests hold
every other palette clear of it.
"""

DEFAULT_THEME = "adjacent"

# Year-round colours, then the ones that follow the calendar. A client asks
# for the second ten and the last six only of a server at API version 20 or
# later (routes/health.py); an older one refuses them.
THEME_IDS = (
    "adjacent",
    "ultraviolet",
    "rosewood",
    "ember",
    "graphite",
    "garnet",
    "orchid",
    "glacier",
    "mocha",
    "midnight",
    "spring",
    "easter",
    "summer",
    "musicday",
    "autumn",
    "diwali",
    "halloween",
    "winter",
    "festive",
    "newyear",
    "duckday",
    "lunar",
    "valentine",
    "stpatrick",
)


def is_theme(value) -> bool:
    return isinstance(value, str) and value in THEME_IDS
