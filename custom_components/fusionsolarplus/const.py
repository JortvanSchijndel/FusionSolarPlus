"""Constants for the FusionSolar Plus V3 integration.

Defines the integration domain, config/option keys, supported regional
subdomains, entity mode flags, and Huawei's numeric currency ID mapping.
"""

DOMAIN = "fusionsolarplus"

CONF_INSTALLER = "installer"
# Off by default: the commands use an interface that Huawei does not document.
CONF_WALLBOX_CONTROL = "wallbox_control"
DISCLAIMER_URL = "https://github.com/JortvanSchijndel/FusionSolarPlus/blob/master/installer_disclaimer.md"

SUBDOMAINS: tuple[str, ...] = (
    "region01eu5",
    "region02eu5",
    "region03eu5",
    "region04eu5",
    "region05eu5",
    "uni001eu5",
    "uni002eu5",
    "uni003eu5",
    "uni004eu5",
    "uni005eu5",
    "eu5",
    "intl",
    "intlobt",
    "au1",
    "au7",
    "jp5",
    "la5",
    "sg5",
    "br1",
    "uni01cn",
    "uni02cn",
)

CONF_ENTITY_MODE = "entity_mode"
ENTITY_MODE_SIMPLE = "simple"
ENTITY_MODE_COMPLEX = "complex"


# Maps Huawei's numeric currency ID to the ISO 4217 currency code.
# Note: ID 33 is intentionally absent from Huawei's own list.
CURRENCY_MAP: dict[int, str] = {
    1: "CNY",
    2: "USD",
    3: "JPY",
    4: "EUR",
    5: "GBP",
    6: "INR",
    7: "AUD",
    8: "LYD",
    9: "ZAR",
    10: "EGP",
    11: "ARS",
    12: "TRY",
    13: "MXN",
    14: "BRL",
    15: "EUR",
    16: "CAD",
    17: "KRW",
    18: "MAD",
    19: "CLP",
    20: "PKR",
    21: "SAR",
    22: "THB",
    23: "MYR",
    24: "SGD",
    25: "VND",
    26: "PHP",
    27: "HKD",
    28: "PLN",
    29: "CHF",
    30: "TWD",
    31: "HUF",
    32: "TRY",
    34: "UAH",
    35: "NZD",
    36: "IDR",
    37: "GTQ",
    38: "HNL",
    39: "SVC",
    40: "PAB",
    41: "DOP",
    42: "VEF",
    43: "COP",
    44: "PEN",
    45: "BOB",
    46: "DKK",
    47: "NOK",
    48: "SEK",
    49: "KZT",
    50: "UZS",
}
