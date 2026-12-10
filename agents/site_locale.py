"""
Where a site's business is (Plan A Phase 3, D-403): dialling code, currency, time zone, page language and number
format, from the brief's locale. Code reads them here instead of the old hard-coded +92, Rs., Asia/Karachi, en-PK
and lang="en".

A locale nobody filled in (all defaults: the chat has not asked yet) means FORGE's home market, Pakistan, so every
site built before keeps working the same. Anything the brief does say wins.
"""
from agents.state import SiteLocale

HOME = SiteLocale(country_code="92", currency="Rs.", time_zone="Asia/Karachi", language="en")
NUMBER_FORMAT = {"92": "en-PK", "44": "en-GB", "1": "en-US", "91": "en-IN", "971": "en-AE", "966": "en-SA",
                 "61": "en-AU", "353": "en-IE", "49": "de-DE", "33": "fr-FR"}


def effective(locale: SiteLocale | None) -> SiteLocale:
    """The locale code uses: the brief's own values, or the home market when it gives none."""
    if locale is None or locale == SiteLocale():
        return HOME
    return SiteLocale(country_code=locale.country_code, currency=locale.currency,
                      time_zone=locale.time_zone or "UTC", language=locale.language or "en")


def number_format(locale: SiteLocale) -> str:
    """The Intl number format for prices ("en-PK" groups 1,500 like 1,500; "en-GB" the same, a "de-DE" 1.500)."""
    return NUMBER_FORMAT.get(locale.country_code, locale.language or "en")


def price(locale: SiteLocale, amount: float) -> str:
    """A sample price as the site shows it: "Rs. 1,000", "£ 1,000", or "1,000" with no currency."""
    text = f"{amount:,.0f}" if float(amount).is_integer() else f"{amount:,.2f}"
    return f"{locale.currency} {text}".strip()


def map_place(locale: SiteLocale) -> str:
    """A place for a sample map before the owner gives an address: the time zone's city (Asia/Karachi -> Karachi)."""
    city = locale.time_zone.split("/")[-1].replace("_", " ")
    return city if city and city != "UTC" else "City centre"
