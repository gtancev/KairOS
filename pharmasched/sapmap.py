"""Mapping of the tool's master-data tables to SAP S/4HANA (PP-PI, MM, QM, PM).

Used three ways:
  * documentation (Interfaces tab, Mapping sheet in the workbook, docs/sap-mapping.md),
  * import: SAP field names (table fields such as MATNR or API properties such as Material)
    are accepted as column headers and translated to the tool's columns,
  * the future S/4HANA connector implements the same tables from the listed objects/APIs.

Field references are the usual S/4HANA tables/fields; API property names must be verified
against the API version of the target system before go-live.
"""
from __future__ import annotations

import re
from datetime import datetime

# table -> spec. "columns": column -> (SAP source, explanation); "aliases": header -> column;
# "key": identifying columns (for change reports and merge imports)
TABLES: dict = {
    "materials": {
        "title": "Materials", "key": ["material"],
        "sap_object": "Product master (MARA/MARC/MAKT) + master recipe", "api": "API_PRODUCT_SRV, master recipe",
        "columns": {
            "material": ("MARA-MATNR", "material number"),
            "product_id": ("MARA-PRDHA", "product hierarchy / brand"),
            "format": ("classification (AUSP)", "VIAL, LYO or PFS"),
            "container": ("classification (AUSP)", "container size, e.g. VIAL-2ML"),
            "batch_units": ("PLKO-BMSCH / MARC-BSTFE", "batch size (recipe base quantity or fixed lot size)"),
            "inspection_h": ("PLPO-VGW0x", "standard value of the inspection phase"),
            "assembly_h": ("PLPO-VGW0x", "standard value of the assembly phase"),
            "packaging_h": ("PLPO-VGW0x", "standard value of the packaging phase"),
            "lyo_cycle_h": ("PLPO-VGW0x", "standard value of the lyophilisation phase"),
            "description": ("MAKT-MAKTX", "material description"),
        },
        "aliases": {"MATNR": "material", "Material": "material", "Product": "material", "MAKTX": "description",
                    "ProductDescription": "description", "PRDHA": "product_id", "ProductHierarchy": "product_id",
                    "BSTFE": "batch_units", "BMSCH": "batch_units"},
    },
    "production_versions": {
        "title": "Production versions", "key": ["material", "prod_version"],
        "sap_object": "Production version (MKAL)", "api": "production version API / MKAL extract",
        "columns": {
            "material": ("MKAL-MATNR", "material number"),
            "prod_version": ("MKAL-VERID", "production version"),
            "line_id": ("MKAL-MDV01 / recipe resource", "filling line (mapped via its work centre)"),
            "valid_from": ("MKAL-ADATU", "valid from"),
            "valid_to": ("MKAL-BDATU", "valid to"),
        },
        "aliases": {"MATNR": "material", "Material": "material", "VERID": "prod_version",
                    "ProductionVersion": "prod_version", "MDV01": "line_id", "ProductionLine": "line_id",
                    "ADATU": "valid_from", "ValidityStartDate": "valid_from", "BDATU": "valid_to",
                    "ValidityEndDate": "valid_to"},
    },
    "bom": {
        "title": "Bill of materials", "key": ["material", "component"],
        "sap_object": "BOM (MAST/STKO/STPO) + material-to-phase assignment (PLMZ)", "api": "API_BILL_OF_MATERIAL_SRV",
        "columns": {
            "material": ("MAST-MATNR", "header material"),
            "component": ("STPO-IDNRK", "component"),
            "qty": ("STPO-MENGE", "quantity per batch (scaled to the base quantity STKO-BMENG)"),
            "step": ("PLMZ (phase assignment)", "THAW, DISPENSING, FILLING, ASSEMBLY, PACKAGING"),
        },
        "aliases": {"MATNR": "material", "Material": "material", "IDNRK": "component",
                    "BillOfMaterialComponent": "component", "MENGE": "qty", "BillOfMaterialItemQuantity": "qty"},
    },
    "components": {
        "title": "Components", "key": ["component"],
        "sap_object": "Product master (MARA/MAKT)", "api": "API_PRODUCT_SRV",
        "columns": {
            "component": ("MARA-MATNR", "material number"),
            "description": ("MAKT-MAKTX", "description"),
            "kind": ("MARA-MTART", "material type (raw / packaging material)"),
            "uom": ("MARA-MEINS", "base unit of measure"),
        },
        "aliases": {"MATNR": "component", "Material": "component", "Product": "component", "MAKTX": "description",
                    "ProductDescription": "description", "MTART": "kind", "ProductType": "kind",
                    "MEINS": "uom", "BaseUnit": "uom"},
    },
    "lots": {
        "title": "Component lots", "key": ["component", "lot"],
        "sap_object": "Batch stock (MCHB) + inspection lots (QALS) + open receipts (EKET)",
        "api": "API_MATERIAL_STOCK_SRV, inspection lot API",
        "columns": {
            "component": ("MCHB-MATNR", "material number"),
            "lot": ("MCHB-CHARG", "batch"),
            "qty": ("MCHB-CLABS / CINSM / CSPEM", "quantity of the stock type"),
            "release_date": ("QALS usage decision / EKET-EINDT", "release date (past) or expected release"),
            "status": ("stock type", "UNRESTRICTED, QUALITY, PLANNED or BLOCKED"),
        },
        "aliases": {"MATNR": "component", "Material": "component", "CHARG": "lot", "Batch": "lot",
                    "MatlWrhsStkQtyInMatlBaseUnit": "qty", "VDATU": "release_date", "UsageDecisionDate": "release_date"},
    },
    "inventory": {
        "title": "Stock", "key": ["material"],
        "sap_object": "Storage location stock (MARD) + MRP data (MARC)", "api": "API_MATERIAL_STOCK_SRV",
        "columns": {
            "material": ("MARD-MATNR", "material number"),
            "on_hand_units": ("MARD-LABST", "unrestricted stock (released finished goods)"),
            "safety_stock_units": ("MARC-EISBE", "safety stock"),
        },
        "aliases": {"MATNR": "material", "Material": "material", "LABST": "on_hand_units", "EISBE": "safety_stock_units"},
    },
    "demand": {
        "title": "Demand", "key": ["material", "month"],
        "sap_object": "Planned independent requirements (PBIM/PBED) or SAP IBP", "api": "PIR API / IBP export",
        "columns": {
            "material": ("PBIM-MATNR", "material number"),
            "month": ("PBED-PDATU", "period (month)"),
            "demand_units": ("PBED-PLNMG", "planned quantity"),
        },
        "aliases": {"MATNR": "material", "Material": "material", "PDATU": "month", "PLNMG": "demand_units",
                    "PlannedQuantity": "demand_units"},
    },
    "lines": {
        "title": "Filling lines", "key": ["line_id"],
        "sap_object": "Resources / work centres (CRHD/CRTX/KAKO) + recipe standard values", "api": "work centre API",
        "columns": {
            "line_id": ("tool", "line id used in the tool"),
            "work_center": ("CRHD-ARBPL", "SAP resource / work centre"),
            "name": ("CRTX-KTEXT", "description"),
            "line_type": ("tool / classification", "VIAL or SYRINGE"),
            "setup_h": ("PLPO-VGW0x", "set-up standard value"),
            "clean_h": ("PLPO-VGW0x", "cleaning + sterilisation"),
            "ext_clean_h": ("PLPO-VGW0x", "extended cleaning per campaign"),
            "preference_cost": ("tool", "planning preference (local)"),
        },
        "aliases": {"ARBPL": "work_center", "WorkCenter": "work_center", "KTEXT": "name"},
    },
    "units": {
        "title": "Equipment", "key": ["unit_id"],
        "sap_object": "Resources / work centres (CRHD)", "api": "work centre API",
        "columns": {
            "unit_id": ("tool", "unit id used in the tool"),
            "pool": ("CRHD-VERWE / resource category", "THAW, DISP, VESSEL, LYO, VI-..., ASSEMBLY, PACK-..."),
            "work_center": ("CRHD-ARBPL", "SAP resource / work centre"),
        },
        "aliases": {"ARBPL": "work_center", "WorkCenter": "work_center"},
    },
    "downtime": {
        "title": "Downtime", "key": ["resource", "start"],
        "sap_object": "PM maintenance orders (AUFK/AFKO) + factory calendar (SCAL)", "api": "maintenance order API",
        "columns": {
            "resource": ("work centre of the PM order (mapped)", "line, unit or SITE"),
            "start": ("AFKO-GSTRP", "basic start"),
            "end": ("AFKO-GLTRP", "basic finish"),
            "reason": ("AUFK-KTEXT", "order text"),
            "kind": ("AUFK-AUART (mapped)", "SHUTDOWN, MAINTENANCE, REQUALIFICATION, MEDIA_FILL"),
        },
        "aliases": {"GSTRP": "start", "GLTRP": "end", "KTEXT": "reason"},
    },
    "products": {
        "title": "Products", "key": ["product_id"],
        "sap_object": "Product hierarchy + bulk master recipe", "api": "product hierarchy / master recipe",
        "columns": {
            "product_id": ("MARA-PRDHA", "product hierarchy node / brand"),
            "name": ("hierarchy text", "brand"),
            "thaw_h": ("PLPO-VGW0x", "thawing standard value"),
            "compounding_h": ("PLPO-VGW0x", "compounding standard value"),
            "lyo_cycle_h": ("PLPO-VGW0x", "base freeze-drying cycle (5 mL fill)"),
            "substance": ("MAKT of the drug substance", "substance name"),
        },
        "aliases": {},
    },
    "containers": {
        "title": "Containers", "key": ["container"],
        "sap_object": "classification values (container characteristic)", "api": "classification API",
        "columns": {
            "container": ("characteristic value", "container"),
            "kind": ("tool", "VIAL or SYRINGE"),
            "volume_ml": ("characteristic value", "nominal volume"),
            "fill_speed_factor": ("tool", "fill-rate factor (local)"),
        },
        "aliases": {},
    },
}

UOM = {"ST": "pc", "PC": "pc", "KG": "kg", "G": "g", "L": "l", "EA": "pc"}
SAP_UOM = {v: k for k, v in UOM.items() if k in ("ST", "KG", "G", "L")}
DATE_COLUMNS = {"release_date", "start", "end", "valid_from", "valid_to"}
NUMBER_COLUMNS = {"qty", "batch_units", "on_hand_units", "safety_stock_units", "demand_units", "inspection_h",
                  "assembly_h", "packaging_h", "lyo_cycle_h", "thaw_h", "compounding_h", "setup_h", "clean_h",
                  "ext_clean_h", "volume_ml", "fill_speed_factor", "preference_cost"}


def parse_date(v: str) -> str:
    """SAP extracts use YYYYMMDD, DD.MM.YYYY or ISO; return ISO (date or datetime)."""
    v = str(v).strip()
    if not v:
        return v
    if re.fullmatch(r"\d{8}", v):
        return f"{v[:4]}-{v[4:6]}-{v[6:]}"
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:\s+(\d{1,2}):(\d{2})(?::\d{2})?)?", v)
    if m:
        d, mo, y, hh, mm = m.groups()
        base = f"{y}-{int(mo):02d}-{int(d):02d}"
        return f"{base}T{int(hh):02d}:{mm}" if hh else base
    try:
        return datetime.fromisoformat(v.replace(" ", "T")).isoformat(timespec="minutes") if "T" in v or " " in v else v
    except ValueError:
        return v


def parse_month(v: str) -> str:
    v = str(v).strip()
    if re.fullmatch(r"\d{6}", v):
        return f"{v[:4]}-{v[4:]}"
    if re.fullmatch(r"\d{2}\.\d{4}", v):
        return f"{v[3:]}-{v[:2]}"
    iso = parse_date(v)
    return iso[:7] if re.match(r"\d{4}-\d{2}", iso) else v


def parse_number(v) -> str:
    """Accepts 1234.5, 1,234.5 and the German SAP format 1.234,5."""
    s = str(v).strip().replace(" ", "")
    if s == "" or s.lower() == "nan":
        return ""
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        f = float(s)
    except ValueError:
        return str(v)
    return str(int(f)) if f.is_integer() else str(f)


def normalize(table: str, rows: list, target_columns: list) -> tuple:
    """Translate uploaded rows (tool or SAP headers) into the tool's columns.
    Returns (rows, warnings)."""
    spec = TABLES.get(table, {"aliases": {}})
    aliases = {k.upper(): v for k, v in spec.get("aliases", {}).items()}
    warnings, out = [], []
    if not rows:
        return [], ["the file has no data rows"]
    headers = list(rows[0].keys())
    mapping = {}
    for h in headers:
        hs = str(h).strip()
        if hs in target_columns:
            mapping[h] = hs
        elif hs.lower() in target_columns:
            mapping[h] = hs.lower()
        elif hs.upper() in aliases:
            mapping[h] = aliases[hs.upper()]
    # SAP batch stock extract: one row per batch with a quantity per stock type
    stock_types = {"CLABS": "UNRESTRICTED", "CINSM": "QUALITY", "CSPEM": "BLOCKED"}
    split = table == "lots" and any(h.upper() in stock_types for h in headers)
    ignored = [h for h in headers if h not in mapping and not (split and h.upper() in stock_types)]
    if ignored:
        warnings.append("columns ignored: " + ", ".join(map(str, ignored[:12])))
    for r in rows:
        base = {mapping[h]: ("" if r[h] is None else str(r[h]).strip()) for h in mapping}
        variants = []
        if split:
            for h in headers:
                if h.upper() in stock_types and parse_number(r[h]) not in ("", "0"):
                    variants.append({**base, "qty": r[h], "status": stock_types[h.upper()]})
        else:
            variants = [base]
        for v in variants:
            for c in list(v):
                if c in DATE_COLUMNS:
                    v[c] = parse_date(v[c])
                elif c == "month":
                    v[c] = parse_month(v[c])
                elif c in NUMBER_COLUMNS:
                    v[c] = parse_number(v[c])
                elif c == "uom":
                    v[c] = UOM.get(v[c].upper(), v[c])
                elif c == "status":
                    v[c] = v[c].upper()
            out.append({c: v.get(c, "") for c in target_columns})
    missing = [c for c in TABLES.get(table, {}).get("key", []) if c not in set(mapping.values())]
    if missing:
        warnings.append("key column(s) missing: " + ", ".join(missing))
    return out, warnings


def mapping_rows() -> list:
    """Flat list for the Mapping sheet / documentation."""
    out = []
    for t, spec in TABLES.items():
        for col, (src, expl) in spec["columns"].items():
            out.append({"table": t, "column": col, "sap_source": src, "meaning": expl,
                        "sap_object": spec["sap_object"], "api": spec["api"]})
    return out
