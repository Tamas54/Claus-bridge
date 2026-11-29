"""Pótlás: az eredeti `core/__init__.py` az egész keretrendszert tölti be. Itt csak az kell, amit az átvett kód hív."""


def open_browser(url: str) -> bool:
    """A Bridge szerveren fut: böngészőt nem nyit. Az OAuth-linket a hívó adja át a Kommandantnak (kabin/Telegram)."""
    raise RuntimeError("szerveren nincs böngésző: az engedélyező linket a csatornak/adattar illesztő küldi el")
