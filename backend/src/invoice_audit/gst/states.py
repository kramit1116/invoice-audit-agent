"""GST state and union territory codes (the first two digits of a GSTIN)."""

import re

STATES: dict[str, str] = {
    "01": "Jammu and Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman and Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
}

_ALIASES = {
    "orissa": "21",
    "pondicherry": "34",
    "new delhi": "07",
    "nct of delhi": "07",
    "jammu & kashmir": "01",
    "uttaranchal": "05",
}


def parse_state(text: str) -> str | None:
    """Read a state code from text such as '29', 'Karnataka (29)' or '29-Karnataka'."""
    cleaned = " ".join(text.lower().split())
    by_name = next(
        (code for code, name in STATES.items() if re.search(rf"\b{name.lower()}\b", cleaned)),
        None,
    ) or next((code for alias, code in _ALIASES.items() if alias in cleaned), None)
    if by_name:
        return by_name
    number = re.search(r"(?<!\d)(\d{1,2})(?!\d)", cleaned)
    if number:
        code = number.group(1).zfill(2)
        return code if code in STATES else None
    return None
