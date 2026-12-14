"""Fictional companies and the goods they sell.

Every company here is invented (suppliers are named after Indian rivers so that they read as a set).
Their PANs start with ZZZ, so the GSTINs are well formed but plainly generated.
"""

from dataclasses import dataclass

from invoice_audit.gst.gstin import check_character


@dataclass(frozen=True, slots=True)
class Party:
    name: str
    gstin: str
    address: tuple[str, ...]

    @property
    def state(self) -> str:
        return self.gstin[:2]


@dataclass(frozen=True, slots=True)
class Item:
    description: str
    hsn: str
    unit: str
    low: int  # rupees
    high: int
    quantities: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Seller:
    party: Party
    number_style: str
    items: tuple[Item, ...]


def make_gstin(state: str, kind: str, initial: str, serial: int, last: str) -> str:
    body = f"{state}ZZZ{kind}{initial}{serial:04d}{last}1Z"
    return body + check_character(body)


COMPANY = "Tungabhadra Panelcraft Private Limited"
BRANCHES = (
    Party(COMPANY, make_gstin("29", "C", "T", 4107, "K"),
          ("Plot 118, Sector 4 Industrial Layout", "Bengaluru, Karnataka 560058")),
    Party(COMPANY, make_gstin("27", "C", "T", 4107, "K"),
          ("Gat No. 52, Old Highway Road", "Pune, Maharashtra 410501")),
)  # fmt: skip

_MANY = (50, 100, 200, 250, 500)
_SOME = (10, 12, 20, 24, 25, 40)
_FEW = (1, 2, 3, 4, 5, 6)


def _seller(
    name: str,
    state: str,
    kind: str,
    serial: int,
    address: tuple[str, ...],
    style: str,
    *items: Item,
) -> Seller:
    gstin = make_gstin(state, kind, name[0].upper(), serial, "ABCDEFGHJK"[serial % 10])
    return Seller(Party(name, gstin, address), style, items)


SELLERS = (
    _seller("Sahyadri Conductor Mills LLP", "27", "F", 2213,
            ("Unit 7, Waghbil Estate", "Thane, Maharashtra 400615"), "SCM/{fy}/{n:04d}",
            Item("Copper flexible cable 4 sq mm, red, 100 m coil", "85444999", "Coil", 3800, 5200, _SOME),
            Item("Copper flexible cable 2.5 sq mm, black, 100 m coil", "85444999", "Coil", 2400, 3300, _SOME),
            Item("Control cable 12 core 1.5 sq mm", "85444930", "Mtr", 180, 260, _MANY),
            Item("Tinned copper wire 18 SWG", "74081990", "Kg", 820, 960, _SOME)),
    _seller("Palar Fastener Company", "33", "F", 1184,
            ("14, Second Cross, Ambattur", "Chennai, Tamil Nadu 600058"), "PFC-{n}",
            Item("Hex bolt M10 x 40, zinc plated", "73181500", "Nos", 8, 14, _MANY),
            Item("Hex nut M10, zinc plated", "73181600", "Nos", 2, 5, _MANY),
            Item("Spring washer M10", "73182100", "Nos", 1, 3, _MANY),
            Item("Earthing stud with lug, M8", "73269099", "Nos", 22, 38, _MANY)),
    _seller("Netravati Polypack", "29", "P", 7342,
            ("Survey 41, Baikampady", "Mangaluru, Karnataka 575011"), "NP{yy}{n:05d}",
            Item("Corrugated box 600 x 400 x 300 mm, 5 ply", "48191010", "Nos", 42, 68, _MANY),
            Item("BOPP packing tape 48 mm x 65 m", "39191000", "Roll", 34, 52, _MANY),
            Item("LDPE bag 24 x 36 inch", "39232100", "Kg", 150, 190, _SOME)),
    _seller("Godavari Breaker & Relay Co.", "36", "F", 5590,
            ("3-5-121, Balanagar Main Road", "Hyderabad, Telangana 500037"), "GBR/{fy}/{n}",
            Item("MCB 32 A, 3 pole, C curve", "85362030", "Nos", 780, 1150, _SOME),
            Item("MCCB 250 A, 4 pole, 36 kA", "85362020", "Nos", 9800, 13400, _FEW),
            Item("Overload relay 12-18 A", "85364900", "Nos", 1150, 1600, _SOME),
            Item("Terminal block 6 sq mm, grey", "85369090", "Nos", 28, 46, _MANY)),
    _seller("Bhima Bearings Depot", "27", "P", 3021,
            ("Shop 9, Bhosari Link Road", "Pune, Maharashtra 411026"), "BBD-{yy}-{n:04d}",
            Item("Deep groove ball bearing 6205 ZZ", "84821011", "Nos", 160, 240, _SOME),
            Item("Deep groove ball bearing 6308 2RS", "84821012", "Nos", 420, 610, _SOME),
            Item("Pillow block bearing UCP 206", "84828000", "Nos", 380, 520, _FEW)),
    _seller("Narmada Climate Systems", "24", "F", 6675,
            ("Shed C-12, Makarpura", "Vadodara, Gujarat 390010"), "NCS/{n:04d}/{fy}",
            Item("Split air conditioner 1.5 ton, 3 star", "84151010", "Nos", 31000, 38500, _FEW),
            Item("Panel cooling fan 120 mm, 230 V", "84145990", "Nos", 480, 690, _SOME)),
    _seller("Tapti Battery House", "24", "P", 8812,
            ("Near Textile Market, Ring Road", "Surat, Gujarat 395002"), "TBH{n:06d}",
            Item("Sealed lead acid battery 12 V 26 Ah", "85072000", "Nos", 2900, 3900, _SOME),
            Item("Battery charger 12 V 10 A", "85044030", "Nos", 2100, 3000, _FEW)),
    _seller("Vaigai Paper & Print Supplies", "33", "F", 4438,
            ("88, Town Hall Road", "Madurai, Tamil Nadu 625001"), "VPP/{n}/{fy}",
            Item("A4 copier paper 75 GSM, 500 sheets", "48025690", "Ream", 210, 265, _SOME),
            Item("Wiring diagram paper A3 90 GSM, 500 sheets", "48025790", "Ream", 480, 590, _SOME)),
    _seller("Indravati Coatings", "22", "F", 1956,
            ("Plot 30, Urla Growth Centre", "Raipur, Chhattisgarh 493221"), "IC-{fy}-{n:03d}",
            Item("Synthetic enamel RAL 7035, 20 litre", "32081090", "Drum", 3400, 4300, _FEW),
            Item("Epoxy primer, grey, 20 litre", "32089090", "Drum", 4600, 5900, _FEW),
            Item("Alkaline degreaser, 35 kg", "34029099", "Can", 2300, 3100, _FEW)),
    _seller("Mahanadi Insulators Private Limited", "21", "C", 7709,
            ("Block B, Mancheswar", "Bhubaneswar, Odisha 751010"), "MIPL{yy}-{n:04d}",
            Item("SMC busbar support SM 51", "85469090", "Nos", 24, 39, _MANY),
            Item("Epoxy standoff insulator 11 kV", "85462090", "Nos", 310, 460, _SOME),
            Item("Cable gland PG 21, nylon", "85472000", "Nos", 11, 19, _MANY)),
    _seller("Periyar Instruments", "32", "F", 2864,
            ("Door 7/212, Kalamassery", "Kochi, Kerala 683104"), "PI/{fy}/{n:04d}",
            Item("Temperature controller, PID, 96 x 96 mm", "90321090", "Nos", 2600, 3700, _SOME),
            Item("Selector switch 4 pole, 25 A", "85365090", "Nos", 340, 480, _SOME)),
    _seller("Kabini Enclosures", "29", "F", 5027,
            ("No. 66, Bommasandra Phase 2", "Bengaluru, Karnataka 560099"), "KE/{fy}/{n:04d}",
            Item("Wall mounting enclosure 600 x 400 x 200 mm", "85381010", "Nos", 2400, 3300, _SOME),
            Item("Floor standing panel shell 2000 x 800 x 600 mm", "85381010", "Nos", 18500, 24500, _FEW),
            Item("Gland plate 600 x 200 mm", "85389000", "Nos", 210, 320, _SOME),
            Item("Panel lock with key", "83014090", "Nos", 85, 140, _SOME)),
    _seller("Manjira Tools Corner", "36", "P", 9340,
            ("Shop 4, Ranigunj", "Secunderabad, Telangana 500003"), "MTC-{n:05d}",
            Item("Crimping tool 6-50 sq mm", "82055990", "Nos", 1450, 2100, _FEW),
            Item("Cordless drill 18 V with two batteries", "84672100", "Nos", 6900, 8800, _FEW),
            Item("Neoprene adhesive 1 litre", "35069190", "Tin", 260, 350, _SOME)),
    _seller("Chambal Building Materials", "08", "F", 6148,
            ("NH 27, Rawatbhata Crossing", "Kota, Rajasthan 324009"), "CBM/{n:05d}",
            Item("Portland cement OPC 53 grade, 50 kg bag", "25232930", "Bag", 340, 420, _MANY),
            Item("PVC conduit 25 mm x 3 m", "39172390", "Nos", 58, 84, _MANY)),
)  # fmt: skip
