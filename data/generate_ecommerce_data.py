#!/usr/bin/env python3
"""
Deterministic E-Commerce Supply Chain Dataset Generator (Zero External Dependencies)

Generates:
  1. data/generated/suppliers.csv      (15 suppliers)
  2. data/generated/products.csv       (25 products linked to suppliers & core components)
  3. data/generated/warehouses.csv     (6 regional fulfillment hubs)
  4. data/generated/inventory.csv      (SKU x Warehouse stock levels)
  5. data/generated/reviews.csv        (300 realistic customer reviews with noisy aliases)
  6. data/generated/supplier_pdfs/*.pdf (10 valid 1-page Supplier QA / Incident PDFs)

Designed so multi-hop supply chain root causes span:
  Supplier QA PDF -> Component / Factory Lot -> Product SKU -> Customer Reviews -> Warehouse Stock
"""

from __future__ import annotations

import csv
import datetime as dt
import os
import random
from pathlib import Path

SEED = 42
OUT_DIR = Path(__file__).resolve().parent / "generated"
PDF_DIR = OUT_DIR / "supplier_pdfs"


# ---------------------------------------------------------------------------
# Minimal, valid, text-selectable PDF writer (zero pip dependencies)
# ---------------------------------------------------------------------------
def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_simple_pdf(filepath: Path, title: str, lines: list[str]) -> None:
    """Writes a valid single-page PDF 1.4 document readable by Gemini / PDF parsers."""
    content_ops = [
        "BT",
        "/F1 14 Tf",
        "50 760 Td",
        f"({_pdf_escape(title)}) Tj",
        "/F1 10 Tf",
        "0 -24 Td",
    ]
    for line in lines:
        content_ops.append(f"({_pdf_escape(line)}) Tj")
        content_ops.append("0 -15 Td")
    content_ops.append("ET")
    stream_bytes = "\n".join(content_ops).encode("latin-1", errors="replace")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n"
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\n"
            b"endobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        ),
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    filepath.write_bytes(bytes(pdf))


# ---------------------------------------------------------------------------
# Reference Entities (Ground Truth World)
# ---------------------------------------------------------------------------
SUPPLIERS = [
    ("SUP_VOLTCORE", "VoltCore Components", "Shenzhen, CN", "Tier-1", "UNDER_REVIEW", "Battery & Power"),
    ("SUP_NORDICSHELL", "NordicShell Plastics", "Gothenburg, SE", "Tier-1", "ACTIVE", "Enclosures & Hinges"),
    ("SUP_AEROSEAL", "AeroSeal Motors", "Osaka, JP", "Tier-1", "UNDER_REVIEW", "Motors & Fans"),
    ("SUP_LUMINA", "LuminaDisplay Tech", "Suwon, KR", "Tier-1", "ACTIVE", "OLED & Touch Panels"),
    ("SUP_THERMOGUARD", "ThermoGuard Heating", "Stuttgart, DE", "Tier-2", "UNDER_REVIEW", "Heating Elements"),
    ("SUP_PUREFLOW", "PureFlow Filtration", "Taipei, TW", "Tier-1", "ACTIVE", "HEPA & Water Filters"),
    ("SUP_APEXCHIP", "ApexChip Micro", "Hsinchu, TW", "Tier-1", "ACTIVE", "IoT Controllers"),
    ("SUP_COBRAWIRE", "CobraWire Harness", "Ho Chi Minh, VN", "Tier-2", "UNDER_REVIEW", "Power Adapters & Cables"),
    ("SUP_SILVAGLASS", "SilvaGlass Optics", "Jena, DE", "Tier-2", "ACTIVE", "Tempered Glass & Lenses"),
    ("SUP_KINETICGEAR", "KineticGear Drive", "Penang, MY", "Tier-2", "ACTIVE", "Gearboxes & Actuators"),
    ("SUP_ACOUSTIX", "Acoustix Audio Labs", "Austin, US", "Tier-1", "ACTIVE", "Drivers & Microphones"),
    ("SUP_ECOPACK", "EcoPack Logistics", "Jakarta, ID", "Tier-3", "ACTIVE", "Protective Packaging"),
    ("SUP_TITANLOCK", "TitanLock Hardware", "Monterrey, MX", "Tier-2", "ACTIVE", "Latches & Clamps"),
    ("SUP_CRYOFLUX", "CryoFlux Cooling", "Nagoya, JP", "Tier-1", "ACTIVE", "Thermal Paste & Sinks"),
    ("SUP_SOLARCELL", "SolarCell MicroPower", "Bengaluru, IN", "Tier-2", "ACTIVE", "Charging ICs"),
]

# (sku_id, canonical_name, aliases, category, supplier_id, component_id, component_name, unit_price_usd)
PRODUCTS = [
    ("SKU_SMARTVAC_X2", "SmartVac X2", ["SV-X2", "SmartVac", "X2 vac"], "Home Robotics", "SUP_VOLTCORE", "COMP_LIION_V3", "Li-Ion Pack v3", 349.0),
    ("SKU_POWERBANK_PRO", "PowerBank Pro 20K", ["PB Pro", "PowerBank 20K", "PB-20K"], "Mobile Power", "SUP_VOLTCORE", "COMP_LIION_V3", "Li-Ion Pack v3", 79.0),
    ("SKU_MINI_DRONE", "SkyMini Drone S1", ["SkyMini", "S1 drone"], "Consumer Tech", "SUP_VOLTCORE", "COMP_LIION_V2", "Li-Ion Pack v2", 299.0),
    ("SKU_AIRPURE_PRO", "AirPure Pro HEPA", ["AirPure", "AP-Pro"], "Air Quality", "SUP_AEROSEAL", "COMP_BRUSHLESS_M9", "Brushless Fan Motor M9", 249.0),
    ("SKU_DESKFAN_Q", "QuietBreeze Desk Fan", ["QuietBreeze", "QB Fan"], "Air Quality", "SUP_AEROSEAL", "COMP_BRUSHLESS_M9", "Brushless Fan Motor M9", 69.0),
    ("SKU_BREWMASTER", "BrewMaster Mini Espresso", ["BrewMaster", "BM Mini"], "Kitchen", "SUP_THERMOGUARD", "COMP_COIL_H7", "ThermoCoil H7", 189.0),
    ("SKU_SMARTKETTLE", "TempSense Smart Kettle", ["TempSense", "TS Kettle"], "Kitchen", "SUP_THERMOGUARD", "COMP_COIL_H7", "ThermoCoil H7", 99.0),
    ("SKU_FOLDTAB_11", "FoldTab 11 Tablet", ["FoldTab", "FT-11"], "Computing", "SUP_NORDICSHELL", "COMP_HINGE_P4", "PolyCarbon Hinge P4", 499.0),
    ("SKU_CLAMLAMP", "FlexArm Desk Lamp", ["FlexArm", "FA Lamp"], "Lighting", "SUP_NORDICSHELL", "COMP_HINGE_P4", "PolyCarbon Hinge P4", 59.0),
    ("SKU_FASTCHARGE_100", "HyperCharge 100W GaN", ["HyperCharge", "HC-100W"], "Mobile Power", "SUP_COBRAWIRE", "COMP_USB_CORD_C8", "Braided USB-C Harness C8", 65.0),
    ("SKU_DOCKPRO", "UniDock Pro Hub", ["UniDock", "UD-Pro"], "Computing", "SUP_COBRAWIRE", "COMP_USB_CORD_C8", "Braided USB-C Harness C8", 129.0),
    ("SKU_OLEDMON_27", "CrystalView 27 OLED", ["CrystalView", "CV-27"], "Computing", "SUP_LUMINA", "COMP_OLED_27B", "OLED Panel 27B", 649.0),
    ("SKU_SMARTWATCH_5", "PulseWatch 5", ["PulseWatch", "PW5"], "Wearables", "SUP_LUMINA", "COMP_OLED_14W", "MicroOLED 1.4in", 229.0),
    ("SKU_WATERPURE", "AquaClear Pitcher Pro", ["AquaClear", "AC Pitcher"], "Kitchen", "SUP_PUREFLOW", "COMP_CARBON_F2", "Carbon Filter Cartridge F2", 49.0),
    ("SKU_HUMIDIFY_S", "MistCalm Humidifier", ["MistCalm", "MC Humidifier"], "Air Quality", "SUP_PUREFLOW", "COMP_WICK_W1", "Antimicrobial Wick W1", 89.0),
    ("SKU_SMARTLOCK_V2", "HomeGuard Lock v2", ["HomeGuard", "HG Lock"], "Smart Home", "SUP_APEXCHIP", "COMP_MCU_BLE5", "BLE5 Secure MCU", 159.0),
    ("SKU_THERMOSTAT_AI", "EcoClimate Dial", ["EcoClimate", "EC Dial"], "Smart Home", "SUP_APEXCHIP", "COMP_MCU_WIFI6", "WiFi6 Sensor MCU", 139.0),
    ("SKU_CAM_OUTDOOR", "SentinelCam 4K", ["SentinelCam", "SC-4K"], "Smart Home", "SUP_SILVAGLASS", "COMP_LENS_4K", "Sapphire Coated Lens", 179.0),
    ("SKU_BLENDER_PRO", "VortexBlend 1200", ["VortexBlend", "VB-1200"], "Kitchen", "SUP_KINETICGEAR", "COMP_GEAR_G5", "Steel Drive Gear G5", 149.0),
    ("SKU_EARBUDS_ANC", "SonicPods ANC", ["SonicPods", "SP-ANC"], "Audio", "SUP_ACOUSTIX", "COMP_DRV_11MM", "11mm Titanium Driver", 129.0),
    ("SKU_SOUNDBAR_M", "CinemaBar Mini", ["CinemaBar", "CB Mini"], "Audio", "SUP_ACOUSTIX", "COMP_DRV_40MM", "40mm Neodymium Driver", 219.0),
    ("SKU_TRAVELCASE", "ArmorCase Carry-On", ["ArmorCase", "AC CarryOn"], "Travel", "SUP_TITANLOCK", "COMP_LATCH_T3", "TSA Alloy Latch T3", 199.0),
    ("SKU_MINIPC_X", "CubeBox Mini PC", ["CubeBox", "CB-Mini"], "Computing", "SUP_CRYOFLUX", "COMP_HEATSINK_V4", "Vapor Chamber Sink V4", 549.0),
    ("SKU_SOLAR_PACK", "SunTrail 30W Solar", ["SunTrail", "ST-30W"], "Outdoor", "SUP_SOLARCELL", "COMP_MPPT_IC2", "MPPT Charge IC2", 119.0),
    ("SKU_SHIPBOX_KIT", "ProMove Fragile Kit", ["ProMove", "PM Kit"], "Accessories", "SUP_ECOPACK", "COMP_FOAM_E1", "Recycled Pulp Insert E1", 29.0),
]

WAREHOUSES = [
    ("WH_JKT", "Jakarta Hub", "APAC", "Indonesia"),
    ("WH_SGP", "Singapore Hub", "APAC", "Singapore"),
    ("WH_BER", "Berlin Hub", "EMEA", "Germany"),
    ("WH_RTM", "Rotterdam Hub", "EMEA", "Netherlands"),
    ("WH_DAL", "Dallas Hub", "AMER", "United States"),
    ("WH_TYO", "Tokyo Hub", "APAC", "Japan"),
]

# 10 Realistic Supplier QA / Factory Incident PDFs (with explicit root-cause links!)
SUPPLIER_PDFS = [
    {
        "filename": "QA_2026_001_VoltCore_LotB42.pdf",
        "title": "SUPPLIER QUALITY INCIDENT REPORT - QA-2026-001",
        "lines": [
            "Report ID: QA-2026-001 | Date: 2026-10-14 | Severity: CRITICAL",
            "Supplier: VoltCore Components (Supplier ID: SUP_VOLTCORE)",
            "Affected Component: Li-Ion Pack v3 (Component ID: COMP_LIION_V3)",
            "Factory Lot Number: LOT-B42 (Manufactured Sep 2026, Shenzhen Plant 2)",
            "Affected Product SKUs: SmartVac X2 (SKU_SMARTVAC_X2), PowerBank Pro 20K (SKU_POWERBANK_PRO)",
            "Defect Category: Thermal Overheating / Battery Swelling",
            "Root Cause Summary: Defective separator membrane in LOT-B42 caused internal",
            "resistance spikes above 68C during rapid charging cycles.",
            "Immediate Action: Freeze outbound shipments of LOT-B42 units in APAC and EMEA hubs.",
            "Corrective Action Owner: VoltCore QA Team - Replacement Lot B50 ETA Nov 2026.",
        ],
    },
    {
        "filename": "QA_2026_002_AeroSeal_LotM91.pdf",
        "title": "SUPPLIER QUALITY INCIDENT REPORT - QA-2026-002",
        "lines": [
            "Report ID: QA-2026-002 | Date: 2026-10-22 | Severity: HIGH",
            "Supplier: AeroSeal Motors (Supplier ID: SUP_AEROSEAL)",
            "Affected Component: Brushless Fan Motor M9 (Component ID: COMP_BRUSHLESS_M9)",
            "Factory Lot Number: LOT-M91 (Manufactured Aug 2026, Osaka Line 4)",
            "Affected Product SKUs: AirPure Pro HEPA (SKU_AIRPURE_PRO), QuietBreeze Desk Fan (SKU_DESKFAN_Q)",
            "Defect Category: Bearing Seizure & High-Pitched Motor Grinding",
            "Root Cause Summary: Under-lubricated ceramic shaft bearings in LOT-M91 failed",
            "after 180 continuous operating hours, producing loud rattling and motor stall.",
            "Immediate Action: Inspect inventory batches received after 2026-09-01.",
            "Corrective Action Owner: AeroSeal Engineering - Revised grease spec applied.",
        ],
    },
    {
        "filename": "QA_2026_003_ThermoGuard_LotH19.pdf",
        "title": "SUPPLIER QUALITY INCIDENT REPORT - QA-2026-003",
        "lines": [
            "Report ID: QA-2026-003 | Date: 2026-11-03 | Severity: HIGH",
            "Supplier: ThermoGuard Heating (Supplier ID: SUP_THERMOGUARD)",
            "Affected Component: ThermoCoil H7 (Component ID: COMP_COIL_H7)",
            "Factory Lot Number: LOT-H19 (Manufactured Sep 2026, Stuttgart Facility)",
            "Affected Product SKUs: BrewMaster Mini Espresso (SKU_BREWMASTER), TempSense Smart Kettle (SKU_SMARTKETTLE)",
            "Defect Category: Premature Thermal Fuse Blowout / Fails to Heat",
            "Root Cause Summary: Calibration drift on thermal cutoff sensors in LOT-H19 tripped",
            "the safety fuse permanently at 82C instead of 115C.",
            "Immediate Action: Issue firmware/hardware triage guide to customer support.",
            "Corrective Action Owner: ThermoGuard QA - Recalibrated sensor batch H24.",
        ],
    },
    {
        "filename": "QA_2026_004_CobraWire_LotC88.pdf",
        "title": "SUPPLIER QUALITY INCIDENT REPORT - QA-2026-004",
        "lines": [
            "Report ID: QA-2026-004 | Date: 2026-11-09 | Severity: CRITICAL",
            "Supplier: CobraWire Harness (Supplier ID: SUP_COBRAWIRE)",
            "Affected Component: Braided USB-C Harness C8 (Component ID: COMP_USB_CORD_C8)",
            "Factory Lot Number: LOT-C88 (Manufactured Oct 2026, Ho Chi Minh Plant)",
            "Affected Product SKUs: HyperCharge 100W GaN (SKU_FASTCHARGE_100), UniDock Pro Hub (SKU_DOCKPRO)",
            "Defect Category: Connector Sparking & Melted USB-C Insulation",
            "Root Cause Summary: Cold solder joints on VBUS pin in LOT-C88 caused arcing",
            "under 100W Power Delivery load.",
            "Immediate Action: Quarantine LOT-C88 across Dallas and Rotterdam warehouses.",
            "Corrective Action Owner: CobraWire Compliance - Automated X-ray inspection enabled.",
        ],
    },
    {
        "filename": "QA_2026_005_NordicShell_LotP07.pdf",
        "title": "SUPPLIER QUALITY INCIDENT REPORT - QA-2026-005",
        "lines": [
            "Report ID: QA-2026-005 | Date: 2026-10-29 | Severity: MEDIUM",
            "Supplier: NordicShell Plastics (Supplier ID: SUP_NORDICSHELL)",
            "Affected Component: PolyCarbon Hinge P4 (Component ID: COMP_HINGE_P4)",
            "Factory Lot Number: LOT-P07 (Manufactured Aug 2026, Gothenburg Molding)",
            "Affected Product SKUs: FoldTab 11 Tablet (SKU_FOLDTAB_11), FlexArm Desk Lamp (SKU_CLAMLAMP)",
            "Defect Category: Hinge Stress Fracture / Snapped Arm",
            "Root Cause Summary: Excess recycled resin ratio (35% vs 15% spec) made LOT-P07",
            "hinges brittle under repeated folding torque.",
            "Immediate Action: Flag returned FoldTab 11 units for free hinge replacement.",
            "Corrective Action Owner: NordicShell Materials Lab.",
        ],
    },
    {
        "filename": "QA_2026_006_Lumina_AuditPass.pdf",
        "title": "SUPPLIER ROUTINE AUDIT REPORT - QA-2026-006",
        "lines": [
            "Report ID: QA-2026-006 | Date: 2026-10-18 | Severity: LOW",
            "Supplier: LuminaDisplay Tech (Supplier ID: SUP_LUMINA)",
            "Affected Component: OLED Panel 27B (Component ID: COMP_OLED_27B)",
            "Factory Lot Number: LOT-L30 (Manufactured Sep 2026, Suwon Fab)",
            "Affected Product SKUs: CrystalView 27 OLED (SKU_OLEDMON_27)",
            "Defect Category: Minor Dead-Pixel Rate Within SLA (0.04%)",
            "Root Cause Summary: Routine quarterly audit passed all burn-in and color tests.",
            "Immediate Action: None required. Approved for Q4 peak volume.",
            "Corrective Action Owner: LuminaDisplay Quality Assurance.",
        ],
    },
    {
        "filename": "QA_2026_007_PureFlow_AuditPass.pdf",
        "title": "SUPPLIER ROUTINE AUDIT REPORT - QA-2026-007",
        "lines": [
            "Report ID: QA-2026-007 | Date: 2026-11-01 | Severity: LOW",
            "Supplier: PureFlow Filtration (Supplier ID: SUP_PUREFLOW)",
            "Affected Component: Carbon Filter Cartridge F2 (Component ID: COMP_CARBON_F2)",
            "Factory Lot Number: LOT-F12 (Manufactured Oct 2026, Taipei Plant)",
            "Affected Product SKUs: AquaClear Pitcher Pro (SKU_WATERPURE)",
            "Defect Category: Packaging Seal Cosmetic Wrinkle Only",
            "Root Cause Summary: Minor outer foil wrinkle during heat-sealing; filtration media",
            "passed 100% flow-rate and NSF lab tests.",
            "Immediate Action: Monitor outer carton aesthetics only.",
            "Corrective Action Owner: PureFlow Packaging Ops.",
        ],
    },
    {
        "filename": "QA_2026_008_KineticGear_LotG15.pdf",
        "title": "SUPPLIER QUALITY ADVISORY - QA-2026-008",
        "lines": [
            "Report ID: QA-2026-008 | Date: 2026-11-12 | Severity: MEDIUM",
            "Supplier: KineticGear Drive (Supplier ID: SUP_KINETICGEAR)",
            "Affected Component: Steel Drive Gear G5 (Component ID: COMP_GEAR_G5)",
            "Factory Lot Number: LOT-G15 (Manufactured Sep 2026, Penang CNC)",
            "Affected Product SKUs: VortexBlend 1200 (SKU_BLENDER_PRO)",
            "Defect Category: Stripped Drive Coupler Under Ice-Crush Load",
            "Root Cause Summary: Heat-treatment dwell time was 8 minutes short on LOT-G15,",
            "reducing tooth hardness on high-torque blending cycles.",
            "Immediate Action: Replace spare coupler kits in customer service centers.",
            "Corrective Action Owner: KineticGear Metallurgy Team.",
        ],
    },
    {
        "filename": "QA_2026_009_ApexChip_FirmwareNote.pdf",
        "title": "SUPPLIER ENGINEERING ADVISORY - QA-2026-009",
        "lines": [
            "Report ID: QA-2026-009 | Date: 2026-11-15 | Severity: LOW",
            "Supplier: ApexChip Micro (Supplier ID: SUP_APEXCHIP)",
            "Affected Component: BLE5 Secure MCU (Component ID: COMP_MCU_BLE5)",
            "Factory Lot Number: LOT-A09 (Manufactured Oct 2026, Hsinchu)",
            "Affected Product SKUs: HomeGuard Lock v2 (SKU_SMARTLOCK_V2)",
            "Defect Category: Intermittent Bluetooth Pairing Timeout on iOS 19",
            "Root Cause Summary: Resolved via OTA firmware patch v2.1.4; zero hardware defects.",
            "Immediate Action: Prompt users to update HomeGuard app.",
            "Corrective Action Owner: ApexChip Firmware Team.",
        ],
    },
    {
        "filename": "QA_2026_010_EcoPack_TransitCheck.pdf",
        "title": "SUPPLIER PACKAGING AUDIT - QA-2026-010",
        "lines": [
            "Report ID: QA-2026-010 | Date: 2026-11-18 | Severity: LOW",
            "Supplier: EcoPack Logistics (Supplier ID: SUP_ECOPACK)",
            "Affected Component: Recycled Pulp Insert E1 (Component ID: COMP_FOAM_E1)",
            "Factory Lot Number: LOT-E04 (Manufactured Oct 2026, Jakarta)",
            "Affected Product SKUs: ProMove Fragile Kit (SKU_SHIPBOX_KIT)",
            "Defect Category: Moisture Softening During Monsoon Transit",
            "Root Cause Summary: Humidity barrier coating recommended for coastal APAC shipments.",
            "Immediate Action: Add desiccant pouch for Jakarta and Singapore outbound pallets.",
            "Corrective Action Owner: EcoPack Sustainability Engineering.",
        ],
    },
]

# Defect review templates mapped to affected SKUs (so messy text links to real PDF root causes!)
DEFECT_REVIEW_TEMPLATES = {
    "SKU_SMARTVAC_X2": [
        "My {alias} battery got scorching hot after 20 minutes on the dock and started swelling. Huge fire hazard!",
        "Returned the {alias} immediately—base felt burning hot while charging and smelled like melted battery.",
        "Loved suction at first, but after 3 weeks the {alias} battery overheated and shut off mid-clean.",
    ],
    "SKU_POWERBANK_PRO": [
        "Warning: my {alias} puffed up and got dangerously hot when fast charging my laptop. Returning now.",
        "The {alias} overheats like crazy on 65W charge—casing actually bulged slightly on one side!",
        "Battery thermal issue on {alias}. Too hot to hold after 30 minutes plugged in.",
    ],
    "SKU_AIRPURE_PRO": [
        "After a month the {alias} started making a horrible loud grinding rattle and the fan motor seized up.",
        "Motor bearing noise on {alias} is unbearable at night—sounds like metal scraping inside.",
        "Stopped spinning completely after loud high-pitched squealing from the {alias} fan.",
    ],
    "SKU_DESKFAN_Q": [
        "Not quiet at all! My {alias} developed a loud rattling vibration and stalled out after 2 weeks.",
        "Fan motor in {alias} seized with a screeching sound. Definitely a bad bearing.",
    ],
    "SKU_BREWMASTER": [
        "Dead on day 10—{alias} powers on with lights blinking but refuses to heat water at all.",
        "Thermal fuse seems blown on my {alias}. Water stays ice cold even after 15 minutes.",
    ],
    "SKU_SMARTKETTLE": [
        "My {alias} shuts off lukewarm and then permanently stopped heating water. Useless!",
        "{alias} stopped boiling completely after one week, panel turns on but heating coil stays cold.",
    ],
    "SKU_FASTCHARGE_100": [
        "Saw tiny sparks at the USB-C plug on my {alias} and the braided cable insulation started melting!",
        "Scary experience: {alias} cable port arced and smelled burnt when charging my MacBook at 100W.",
    ],
    "SKU_DOCKPRO": [
        "The attached USB-C cable on {alias} got burning hot and sparked slightly when plugged into PD power.",
        "Melted connector tip on {alias} after a week of 100W pass-through charging. Immediate return.",
    ],
    "SKU_FOLDTAB_11": [
        "The folding hinge on my {alias} snapped right down the middle after normal opening!",
        "Plastic hinge feels super brittle—cracked near the corner on my {alias} within 2 weeks.",
    ],
    "SKU_CLAMLAMP": [
        "The swivel joint on {alias} fractured cleanly while adjusting the lamp angle.",
        "Brittle plastic hinge snapped on {alias} right out of the box.",
    ],
    "SKU_BLENDER_PRO": [
        "Tried crushing ice with {alias} and the drive gear stripped completely—motor spins but blades don't.",
        "Coupler teeth shredded on my {alias} during my third smoothie.",
    ],
}

POSITIVE_TEMPLATES = [
    "Really solid build quality on the {alias}. Works smoothly every day, zero complaints.",
    "Fast shipping and the {alias} exceeded my expectations for the price.",
    "Using {alias} daily for two months now—super reliable and quiet.",
    "Great design and easy setup. Would happily buy another {alias}.",
    "Five stars for the {alias}. Performs exactly as advertised.",
]


def generate_all() -> None:
    rng = random.Random(SEED)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    PDF_DIR.mkdir(parents=True, exist_ok=True)

    # 1. suppliers.csv
    with (OUT_DIR / "suppliers.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["supplier_id", "supplier_name", "location", "tier", "audit_status", "specialty"])
        w.writerows(SUPPLIERS)

    # 2. products.csv
    with (OUT_DIR / "products.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "sku_id", "product_name", "category", "supplier_id",
            "component_id", "component_name", "unit_price_usd",
        ])
        for sku_id, name, _aliases, cat, sup_id, comp_id, comp_name, price in PRODUCTS:
            w.writerow([sku_id, name, cat, sup_id, comp_id, comp_name, price])

    # 3. warehouses.csv
    with (OUT_DIR / "warehouses.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["warehouse_id", "warehouse_name", "region", "country"])
        w.writerows(WAREHOUSES)

    # 4. inventory.csv (Deterministic realistic stock levels for exact 3-hop ground truth!)
    inventory_rows = []
    # Explicit deterministic stock for the high-impact recall SKUs so ground truth is crystal clear
    fixed_stock = {
        ("SKU_SMARTVAC_X2", "WH_JKT"): (420, True, "LOT-B42"),
        ("SKU_SMARTVAC_X2", "WH_SGP"): (280, True, "LOT-B42"),
        ("SKU_SMARTVAC_X2", "WH_BER"): (310, True, "LOT-B42"),
        ("SKU_SMARTVAC_X2", "WH_DAL"): (190, False, "LOT-B50"),
        ("SKU_POWERBANK_PRO", "WH_JKT"): (850, True, "LOT-B42"),
        ("SKU_POWERBANK_PRO", "WH_BER"): (640, True, "LOT-B42"),
        ("SKU_POWERBANK_PRO", "WH_RTM"): (510, True, "LOT-B42"),
        ("SKU_FASTCHARGE_100", "WH_DAL"): (720, True, "LOT-C88"),
        ("SKU_FASTCHARGE_100", "WH_RTM"): (490, True, "LOT-C88"),
        ("SKU_DOCKPRO", "WH_DAL"): (340, True, "LOT-C88"),
        ("SKU_DOCKPRO", "WH_RTM"): (260, True, "LOT-C88"),
        ("SKU_AIRPURE_PRO", "WH_TYO"): (380, True, "LOT-M91"),
        ("SKU_AIRPURE_PRO", "WH_SGP"): (290, True, "LOT-M91"),
        ("SKU_DESKFAN_Q", "WH_TYO"): (450, True, "LOT-M91"),
        ("SKU_BREWMASTER", "WH_BER"): (210, True, "LOT-H19"),
        ("SKU_SMARTKETTLE", "WH_BER"): (330, True, "LOT-H19"),
        ("SKU_SMARTKETTLE", "WH_RTM"): (275, True, "LOT-H19"),
        ("SKU_FOLDTAB_11", "WH_BER"): (160, True, "LOT-P07"),
        ("SKU_CLAMLAMP", "WH_RTM"): (240, True, "LOT-P07"),
    }

    for sku_id, *_ in PRODUCTS:
        for wh_id, *_ in WAREHOUSES:
            if (sku_id, wh_id) in fixed_stock:
                qty, at_risk, lot_no = fixed_stock[(sku_id, wh_id)]
            else:
                if rng.random() < 0.55:
                    qty = rng.randint(60, 400)
                    at_risk = False
                    lot_no = f"LOT-STD-{rng.randint(10, 99)}"
                else:
                    continue
            inventory_rows.append([sku_id, wh_id, qty, str(at_risk).lower(), lot_no, "2026-11-25"])

    with (OUT_DIR / "inventory.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["sku_id", "warehouse_id", "units_on_hand", "at_risk_flag", "lot_number", "snapshot_date"])
        w.writerows(inventory_rows)

    # 5. reviews.csv (300 realistic customer reviews; ~40% defect-bearing, ~60% positive)
    start_date = dt.date(2026, 10, 1)
    reviews = []
    sku_lookup = {p[0]: p for p in PRODUCTS}
    defect_skus = list(DEFECT_REVIEW_TEMPLATES.keys())

    for i in range(1, 301):
        rev_id = f"REV_{i:04d}"
        rev_date = (start_date + dt.timedelta(days=rng.randint(0, 55))).isoformat()
        is_defect = i <= 120  # 120 realistic defect reviews + 180 normal reviews = 300 total
        if is_defect:
            sku_id = defect_skus[(i - 1) % len(defect_skus)]
            prod = sku_lookup[sku_id]
            alias = rng.choice(prod[2])  # Deliberately use messy nickname/alias!
            template = rng.choice(DEFECT_REVIEW_TEMPLATES[sku_id])
            rating = rng.choice([1, 1, 2])
            channel = rng.choice(["Return_Note", "Web_Review", "Support_Ticket"])
            text = template.format(alias=alias)
        else:
            prod = rng.choice(PRODUCTS)
            sku_id = prod[0]
            alias = rng.choice([prod[1]] + prod[2])
            template = rng.choice(POSITIVE_TEMPLATES)
            rating = rng.choice([4, 5, 5])
            channel = rng.choice(["Web_Review", "App_Review"])
            text = template.format(alias=alias)

        reviews.append([rev_id, rev_date, sku_id, rating, channel, text])

    rng.shuffle(reviews)
    with (OUT_DIR / "reviews.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["review_id", "review_date", "sku_id", "rating", "channel", "review_text"])
        w.writerows(reviews)

    # 6. Generate 10 valid 1-page Supplier QA PDFs
    for pdf_spec in SUPPLIER_PDFS:
        write_simple_pdf(PDF_DIR / pdf_spec["filename"], pdf_spec["title"], pdf_spec["lines"])

    print(f"Generated dataset cleanly in: {OUT_DIR}")
    print(f"  suppliers.csv:   {len(SUPPLIERS)} rows")
    print(f"  products.csv:    {len(PRODUCTS)} rows")
    print(f"  warehouses.csv:  {len(WAREHOUSES)} rows")
    print(f"  inventory.csv:   {len(inventory_rows)} rows")
    print(f"  reviews.csv:     {len(reviews)} rows")
    print(f"  supplier_pdfs/:  {len(SUPPLIER_PDFS)} valid PDF files")


if __name__ == "__main__":
    generate_all()
