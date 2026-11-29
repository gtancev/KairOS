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
from datetime import datetime, timedelta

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
    "equipment_matrix": {
        "title": "Equipment matrix", "key": ["material", "unit"],
        "sap_object": "Manufacturing instructions: allowed compounding and storage vessels per material",
        "api": "maintained in the tool or imported from Excel (not a standard SAP table)",
        "columns": {
            "material": ("MATNR", "material number"),
            "unit": ("CRHD-ARBPL / unit id", "allowed unit (e.g. compounding vessel V2, storage vessel R3)"),
        },
        "aliases": {"MATNR": "material", "Material": "material", "Vessel": "unit", "Unit": "unit", "Equipment": "unit"},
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
            "expiry_date": ("MCH1-VFDAT", "shelf life expiration date (SLED)"),
        },
        "aliases": {"MATNR": "component", "Material": "component", "CHARG": "lot", "Batch": "lot",
                    "VFDAT": "expiry_date", "ShelfLifeExpirationDate": "expiry_date",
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
            "name": ("CRTX-KTEXT", "readable name shown in the screens (optional)"),
        },
        "aliases": {"ARBPL": "work_center", "WorkCenter": "work_center", "KTEXT": "name", "Description": "name"},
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
    "process_orders": {
        "title": "Process orders", "key": ["order_no"],
        "sap_object": "Process orders (AFKO/AFPO/AUFK, status JEST), converted from planned orders",
        "api": "API_PROCESS_ORDER_2_SRV (A_ProcessOrder_2)",
        "columns": {
            "order_no": ("AUFK-AUFNR", "process order number"),
            "material": ("AFPO-MATNR", "material number"),
            "qty": ("AFKO-GAMNG", "order quantity"),
            "uom": ("AFKO-GMEIN", "unit of measure"),
            "prod_version": ("AFPO-VERID", "production version (line)"),
            "due_date": ("AFKO-GLTRP", "basic finish date: packed by the end of this day"),
            "status": ("JEST system status", "CRTD, REL, PCNF, CNF or TECO"),
            "planned_order": ("AFPO-PLNUM", "planned order it was converted from"),
        },
        "aliases": {"AUFNR": "order_no", "ManufacturingOrder": "order_no", "MATNR": "material", "Material": "material",
                    "GAMNG": "qty", "TotalQuantity": "qty", "GMEIN": "uom", "ProductionUnit": "uom",
                    "VERID": "prod_version", "ProductionVersion": "prod_version", "GLTRP": "due_date",
                    "MfgOrderPlannedEndDate": "due_date", "PLNUM": "planned_order", "PlannedOrder": "planned_order"},
    },
    "planned_orders": {
        "title": "Planned orders (look-ahead)", "key": ["planned_order"],
        "sap_object": "Planned orders (PLAF), firmed by the supply planning system", "api": "API_PLANNED_ORDERS (A_PlannedOrder)",
        "columns": {
            "planned_order": ("PLAF-PLNUM", "planned order number"),
            "material": ("PLAF-MATNR", "material number"),
            "qty": ("PLAF-GSMNG", "total quantity"),
            "uom": ("PLAF-MEINS", "unit of measure"),
            "start_date": ("PLAF-PSTTR", "order start date"),
            "due_date": ("PLAF-PEDTR", "order finish date"),
            "firmed": ("PLAF-AUFFX", "firming indicator (X)"),
        },
        "aliases": {"PLNUM": "planned_order", "PlannedOrder": "planned_order", "MATNR": "material", "Material": "material",
                    "GSMNG": "qty", "TotalQuantity": "qty", "MEINS": "uom", "BaseUnit": "uom", "PSTTR": "start_date",
                    "PlndOrderPlannedStartDate": "start_date", "PEDTR": "due_date", "PlndOrderPlannedEndDate": "due_date",
                    "AUFFX": "firmed", "PlannedOrderIsFirm": "firmed"},
    },
    "confirmations": {
        "title": "Confirmations", "key": ["order_no", "operation"],
        "sap_object": "Process order confirmations (AFRU)", "api": "API_PROC_ORDER_CONFIRMATION_2_SRV (ProcOrdConf2)",
        "columns": {
            "order_no": ("AFRU-AUFNR", "process order number"),
            "operation": ("AFRU-VORNR", "operation (0010 thaw … 0080 packaging)"),
            "work_center": ("AFRU-ARBID → CRHD-ARBPL", "work centre / resource"),
            "actual_start": ("AFRU-ISDD + ISDZ", "actual start (execution start date and time)"),
            "actual_end": ("AFRU-IEDD + IEDZ", "actual end (empty while running)"),
            "final": ("AFRU-AUERU", "final confirmation (X)"),
        },
        "aliases": {"AUFNR": "order_no", "OrderID": "order_no", "ManufacturingOrder": "order_no", "VORNR": "operation",
                    "OrderOperation": "operation", "ManufacturingOrderOperation": "operation", "ARBPL": "work_center",
                    "WorkCenter": "work_center", "AUERU": "final", "FinalConfirmationType": "final"},
    },
    "order_operations": {
        "title": "Order operations", "key": ["order_no", "operation"],
        "sap_object": "Process order operations (AFVC, copied from the master recipe)",
        "api": "API_PROCESS_ORDER_2_SRV (A_ProcessOrderOperation_2)",
        "columns": {
            "order_no": ("AFKO-AUFNR", "process order number"),
            "operation": ("AFVC-VORNR", "operation (0010 thaw … 0080 packaging)"),
            "work_center": ("AFVC-ARBID → CRHD-ARBPL", "work centre / resource; a unit's work centre fixes the unit"),
        },
        "aliases": {"AUFNR": "order_no", "ManufacturingOrder": "order_no", "VORNR": "operation",
                    "ManufacturingOrderOperation": "operation", "ARBPL": "work_center", "WorkCenter": "work_center"},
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
DATE_COLUMNS = {"release_date", "start", "end", "valid_from", "valid_to", "due_date", "start_date", "expiry_date", "actual_start", "actual_end"}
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


def number_format(values: list, hint: str | None = None) -> str:
    """Decimal separator of a file: ',' (German SAP format 1.234,5) or '.' (1,234.5).
    Decided from unambiguous values; otherwise from the hint (a ';'-separated file is German)."""
    de = sum(1 for v in values if re.fullmatch(r"-?[\d.]*\d,\d+", str(v).strip()))
    en = sum(1 for v in values if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", str(v).strip()))
    if de or en:
        return "," if de >= en else "."
    return "," if hint == ";" else "."


def parse_number(v, decimal: str | None = None) -> str:
    """Accepts 1234.5, 1,234.5 and the German SAP format 1.234,5. With decimal="," a value like
    10.000 is ten thousand (German thousands separator), with decimal="." it is ten."""
    s = str(v).strip().replace(" ", "")
    if s == "" or s.lower() == "nan":
        return ""
    if decimal == ",":
        s = s.replace(".", "").replace(",", ".")
    elif decimal == ".":
        s = s.replace(",", "")
    elif "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        f = float(s)
    except ValueError:
        return str(v)
    return str(int(f)) if f.is_integer() else str(f)


# ---------------------------------------------------------------------------------------------
# Column headings of SAP transaction list exports (ALV "Export -> Spreadsheet").
# ALV shows the field label of the data element (short, medium or long text, depending on the
# column width and the user's layout) in the logon language. The variants below are the usual
# English and German standard labels; they are taken from the SAP data dictionary as commonly
# delivered, not read from your system: unknown headings can be assigned in the import preview
# and saved as a profile.
LABELS: dict = {
    "lots": {  # MB52 (warehouse stocks, with batch display), MMBE-like lists, SE16N on MCHB
        "component": ["Material", "Material Number", "Materialnummer", "Matnr"],
        "lot": ["Batch", "Charge", "Batch Number", "Chargennummer"],
        "expiry_date": ["SLED/BBD", "Shelf Life Exp. Date", "Shelf life expiration date", "Expiration date",
                        "Exp. date", "Verfallsdatum", "Mindesthaltbarkeitsdatum", "MHD", "Verfallsdat."],
    },
    "inventory": {  # MB52 for finished goods, MD04-like lists
        "material": ["Material", "Material Number", "Materialnummer"],
        "on_hand_units": ["Unrestricted", "Unrestricted-Use Stock", "Unrestricted Stock", "Unrestr.-use stock",
                          "Frei verwendbar", "Frei verwendbarer Bestand", "Frei verw.", "Frei verw. Bestand"],
        "safety_stock_units": ["Safety Stock", "Safety stock", "Sicherheitsbestand", "Sich.-Bestand"],
    },
    "materials": {  # material lists (MM60, SE16N on MARA/MAKT), product master exports
        "material": ["Material", "Material Number", "Materialnummer"],
        "description": ["Material Description", "Material description", "Description", "Materialkurztext",
                        "Materialbezeichnung", "Kurztext", "Bezeichnung"],
        "product_id": ["Product hierarchy", "Prod.hierarchy", "Produkthierarchie", "Prod.hierarchie"],
        "batch_units": ["Fixed lot size", "Fixed Lot Size", "Feste Losgröße", "Base Quantity", "Basismenge"],
    },
    "components": {
        "component": ["Material", "Material Number", "Materialnummer"],
        "description": ["Material Description", "Material description", "Description", "Materialkurztext", "Materialbezeichnung"],
        "kind": ["Material Type", "Material type", "MTyp", "Materialart", "MArt"],
        "uom": ["Base Unit of Measure", "Base unit of measure", "BUn", "Base Unit", "Basismengeneinheit", "BME", "ME"],
    },
    "equipment_matrix": {  # own Excel list from the manufacturing instructions
        "material": ["Material", "Material Number", "Material number", "Materialnummer"],
        "unit": ["Unit", "Vessel", "Equipment", "Behälter", "Anlage", "Work center", "Arbeitsplatz"],
    },
    "production_versions": {  # C223 (production versions), SE16N on MKAL
        "material": ["Material", "Material Number", "Materialnummer"],
        "prod_version": ["Production Version", "Production version", "Prod. Version", "Version", "Ver.",
                         "Fertigungsversion", "FVers", "Fert.version"],
        "line_id": ["Production line", "Production Line", "Prod. line", "Fertigungslinie", "Linie"],
        "valid_from": ["Valid from", "Valid From", "Gültig ab", "Gült. ab"],
        "valid_to": ["Valid to", "Valid To", "Gültig bis", "Gült. bis"],
    },
    "bom": {  # CS12 / CS13 / CS11 (BOM explosion lists), CS03 item export
        "material": ["Material", "Header material", "BOM header", "Material Number", "Materialnummer", "Baugruppe",
                     "Kopfmaterial"],
        "component": ["Component", "Component number", "Component Number", "Komponente", "Komponentennummer"],
        "qty": ["Component quantity", "Component Quantity", "Comp. Qty", "Comp. qty (CUn)", "Quantity",
                "Komponentenmenge", "Menge", "Komp.menge"],
    },
    "demand": {  # MD63 / MD73 (planned independent requirements)
        "material": ["Material", "Material Number", "Materialnummer"],
        "month": ["Requirements date", "Req. date", "Reqmts date", "Reqmts dt.", "Date", "Period", "Bedarfsdatum", "Datum",
                  "Periode"],
        "demand_units": ["Planned quantity", "Planned Quantity", "Plnd qty", "Planned qty", "Quantity",
                         "Planmenge", "Plan-Menge", "Menge"],
    },
    "process_orders": {  # COOIS (order information system, order headers), COR3 lists
        "order_no": ["Order", "Process order", "Order Number", "Auftrag", "Prozessauftrag", "Auftragsnummer"],
        "material": ["Material", "Material Number", "Materialnummer"],
        "qty": ["Order quantity", "Order Quantity", "Target quantity", "Total quantity", "Auftragsmenge", "Sollmenge",
                "Gesamtmenge"],
        "uom": ["Unit of measure", "Unit", "Base Unit of Measure", "Mengeneinheit", "ME", "BME"],
        "prod_version": ["Production Version", "Production version", "Prod. Version", "Version", "Fertigungsversion",
                         "FVers"],
        "due_date": ["Basic finish date", "Basic fin. date", "Basic fin.", "Basic finish", "Eckende", "Eckendtermin"],
        "status": ["System Status", "System status", "Status", "Systemstatus"],
        "planned_order": ["Planned order", "Planned Order", "Planauftrag"],
    },
    "planned_orders": {  # MD16 / COOIS (planned orders)
        "planned_order": ["Planned order", "Planned Order", "Planauftrag"],
        "material": ["Material", "Material Number", "Materialnummer"],
        "qty": ["Order quantity", "Total quantity", "Planned order quantity", "Quantity", "Gesamtmenge",
                "Planauftragsmenge", "Menge"],
        "uom": ["Unit of measure", "Unit", "Base Unit of Measure", "Mengeneinheit", "ME", "BME"],
        "start_date": ["Order start", "Order start date", "Start date", "Basic start date", "Eckstart", "Starttermin"],
        "due_date": ["Order finish", "Order finish date", "Finish date", "Basic finish date", "Eckende", "Endtermin"],
        "firmed": ["Firming", "Firmed", "Firming indicator", "Fixiert", "Fixierungskennzeichen", "Fix."],
    },
    "confirmations": {  # COOIS (confirmations), CORT
        "order_no": ["Order", "Process order", "Auftrag", "Prozessauftrag"],
        "operation": ["Operation", "Operation/Activity", "Activity", "Vorgang", "Phase"],
        "work_center": ["Work center", "Work Center", "Resource", "Arbeitsplatz", "Ressource"],
        "actual_start": ["Actual start", "Act. start", "Actual start date", "Actual execution start", "Ist-Start",
                         "Iststarttermin", "Ist-Starttermin Durchf."],
        "actual_end": ["Actual finish", "Act. finish", "Actual finish date", "Actual execution finish", "Ist-Ende",
                       "Istendtermin", "Ist-Endtermin Durchf."],
        "final": ["Final confirmation", "Final Confirmation", "Final conf.", "Endrückmeldung", "Endrückm."],
    },
    "order_operations": {  # COOIS (operations), CO03
        "order_no": ["Order", "Process order", "Auftrag", "Prozessauftrag"],
        "operation": ["Operation", "Operation/Activity", "Activity", "Vorgang", "Phase"],
        "work_center": ["Work center", "Work Center", "Resource", "Arbeitsplatz", "Ressource"],
    },
    "downtime": {  # IW38 / IW39 (maintenance order list)
        "resource": ["Main work center", "Main WorkCtr", "Work center", "Work Center", "Arbeitsplatz",
                     "Verantw. Arbeitsplatz", "Haupt-Arbeitsplatz"],
        "start": ["Basic start date", "Bas. start date", "Basic start", "Eckstart", "Eckstarttermin"],
        "end": ["Basic finish date", "Basic fin. date", "Basic fin.", "Basic finish", "Eckende", "Eckendtermin"],
        "reason": ["Description", "Short text", "Kurztext", "Bezeichnung"],
    },
}
# stock type columns of batch stock lists (MB52 and alike): technical, English and German labels
STOCK_TYPE_HEADERS = {
    "UNRESTRICTED": ["CLABS", "LABST", "Unrestricted", "Unrestricted-Use Stock", "Unrestricted Stock",
                     "Unrestr.-use stock", "Frei verwendbar", "Frei verwendbarer Bestand", "Frei verw.",
                     "Frei verw. Bestand"],
    "QUALITY": ["CINSM", "INSME", "In Quality Insp.", "In quality insp.", "Quality Inspection", "Stock in Quality Insp.",
                "Qualitätsprüfung", "In Qualitätsprüfung", "Qualitätsprüfbestand", "Qual.prüfung"],
    "BLOCKED": ["CSPEM", "SPEME", "Blocked", "Blocked Stock", "Blocked stock", "Gesperrt", "Gesperrter Bestand",
                "Sperrbestand"],
}
# English labels checked against public data-dictionary mirrors (search snippets of se80.co.uk,
# sapdatasheet.org, leanx.eu, November 2026), not against a live system: data element -> labels found.
# Everything else in LABELS is from knowledge. German texts are not checked.
VERIFIED = {
    "MATNR": ("Material", "short, medium, long and heading"),
    "CHARG_D": ("Batch", "short, medium, long and heading"),
    "LABST": ("Unrestricted", "medium and long (short text not shown)"),
    "SPEME": ("Blocked", "short, medium and long"),
    "INSME": ("Stock in Quality Inspection", "description only (labels not found)"),
    "VERID": ("Version / Prod. Version / Production Version", "short / medium / long"),
    "IDNRK": ("Component", "short and medium"),
    "PLNMG": ("Planned quantity", "label in table PBED"),
    "EDATV": ("Reqmts date / Reqmts dt.", "medium / heading (requirements date)"),
    "CO_GLTRP": ("Basic fin. / Basic fin. date / Basic finish date", "short / medium / long and heading"),
    "CO_GSTRP": ("Basic start date", "description and heading (short and medium not found)"),
}
TRANSACTIONS = [  # recognised list exports: (code, what, table, columns that must be present)
    ("MB52", "warehouse stocks with batches", "lots", {"component", "lot"}),
    ("MB52", "warehouse stocks", "inventory", {"material", "on_hand_units"}),
    ("C223", "production versions", "production_versions", {"material", "prod_version"}),
    ("CS12/CS13", "BOM explosion", "bom", {"material", "component", "qty"}),
    ("MD63", "planned independent requirements", "demand", {"material", "month", "demand_units"}),
    ("IW38", "maintenance orders", "downtime", {"resource", "start", "end"}),
    ("COOIS", "process orders", "process_orders", {"order_no", "material", "due_date"}),
    ("MD16", "planned orders", "planned_orders", {"planned_order", "material", "due_date"}),
    ("COOIS", "confirmations", "confirmations", {"order_no", "operation", "actual_start"}),
    ("COOIS", "operations", "order_operations", {"order_no", "operation", "work_center"}),
]
AGGREGATE = {"lots": "qty", "inventory": "on_hand_units", "demand": "demand_units"}  # several rows per key: sum
TOTAL_MARKERS = ("*", "total", "summe", "gesamt", "subtotal", "zwischensumme")


ORDER_STATUS_RANK = ("DLFL", "TECO", "CNF", "PCNF", "REL", "CRTD")  # most advanced first


def order_status(text: str) -> str:
    """SAP system status line ("REL  PCNF PRC MACM") -> the one status the scheduler needs."""
    codes = set(str(text).upper().replace(",", " ").split())
    for c in ORDER_STATUS_RANK:
        if c in codes:
            return "DLT" if c == "DLFL" else c
    return str(text).strip().upper() or "CRTD"


def hnorm(h) -> str:
    """Heading key: case, dots, spaces, dashes and brackets do not matter."""
    return re.sub(r"[^0-9a-zäöüß]", "", str(h).lower())


def _header_lookup(table: str, target_columns: list) -> dict:
    spec = TABLES.get(table, {})
    look = {}
    for col, labels in LABELS.get(table, {}).items():
        for lab in labels:
            look.setdefault(hnorm(lab), col)
    for a, col in spec.get("aliases", {}).items():
        look[hnorm(a)] = col
    for col in target_columns:
        look[hnorm(col)] = col
    return look


def header_score(table: str, cells: list, target_columns: list) -> int:
    """How many cells of a row look like headings of this table (used to find the header row)."""
    look = _header_lookup(table, target_columns)
    stock = {hnorm(x) for v in STOCK_TYPE_HEADERS.values() for x in v}
    return sum(1 for c in cells if hnorm(c) and (hnorm(c) in look or (table == "lots" and hnorm(c) in stock)))


def normalize(table: str, rows: list, target_columns: list, column_map: dict | None = None,
              delimiter: str | None = None) -> tuple:
    """Translate uploaded rows (tool names, SAP field names, API names or transaction list headings)
    into the tool's columns. column_map {heading: column or ""} overrides the automatic assignment.
    Returns (rows, warnings, info) with info = {"headers": [{header, column}], "recognized": text|None}."""
    warnings, out = [], []
    if not rows:
        return [], ["the file has no data rows"], {"headers": [], "recognized": None}
    look = _header_lookup(table, target_columns)
    headers = list(rows[0].keys())
    stock_of = {}  # heading -> stock type (lots)
    if table == "lots":
        for st, labels in STOCK_TYPE_HEADERS.items():
            for lab in labels:
                stock_of.setdefault(hnorm(lab), st)
    mapping = {}
    for h in headers:
        if column_map and h in column_map:
            if column_map[h]:
                mapping[h] = column_map[h]
            continue
        k = hnorm(h)
        if table == "lots" and k in stock_of:
            continue
        if k in look and look[k] not in mapping.values():
            mapping[h] = look[k]
    split = [h for h in headers if table == "lots" and hnorm(h) in stock_of and not (column_map and h in column_map)]
    info_headers = [{"header": h, "column": mapping.get(h) or (f"stock: {stock_of[hnorm(h)]}" if h in split else None)}
                    for h in headers]
    ignored = [h for h in headers if h not in mapping and h not in split]
    if ignored:
        warnings.append("columns ignored: " + ", ".join(map(str, ignored[:12])) + (" …" if len(ignored) > 12 else ""))
    key = TABLES.get(table, {}).get("key", [])
    missing = [c for c in key if c not in set(mapping.values())]
    if missing:  # without a complete key nothing can be compared: ask for the assignment
        warnings.append("key column(s) missing: " + ", ".join(missing) + " (assign them below)")
        return [], warnings, {"headers": info_headers, "recognized": None}
    today = datetime.now().date()
    num_heads = [h for h in headers if mapping.get(h) in NUMBER_COLUMNS] + split
    dec = number_format([r[h] for r in rows for h in num_heads], delimiter)
    skipped = 0
    for r in rows:
        first = str(next(iter(r.values()), "") or "").strip().lower()
        if first.startswith(TOTAL_MARKERS):
            skipped += 1
            continue
        base = {mapping[h]: ("" if r[h] is None else str(r[h]).strip()) for h in mapping}
        variants = []
        if split:
            for h in split:
                if parse_number(r[h], dec) not in ("", "0"):
                    variants.append({**base, "qty": r[h], "status": stock_of[hnorm(h)]})
        else:
            variants = [base]
        for v in variants:
            for c in list(v):
                if c in DATE_COLUMNS:
                    v[c] = parse_date(v[c])
                elif c == "month":
                    v[c] = parse_month(v[c])
                elif c in NUMBER_COLUMNS:
                    v[c] = parse_number(v[c], dec)
                elif c == "uom":
                    v[c] = UOM.get(v[c].upper(), v[c])
                elif c == "status":
                    v[c] = order_status(v[c]) if table == "process_orders" else v[c].upper()
                elif c == "operation" and str(v[c]).strip().isdigit():
                    v[c] = str(v[c]).strip().zfill(4)  # SAP operation numbers have four digits
            if any(not v.get(c) for c in key if c in mapping.values() or (c == "status")):
                skipped += 1  # subtotal / total lines have no key
                continue
            if table == "lots" and "release_date" in target_columns and not v.get("release_date"):
                v["release_date"] = (today + timedelta(days=14) if v.get("status") == "QUALITY" else today).isoformat()
            out.append({c: v[c] for c in target_columns if c in v})  # only what the file delivers
    if skipped:
        warnings.append(f"{skipped} total / empty line(s) skipped")
    # several lines for the same key (storage locations, batches, days of a month): sum the quantity
    agg = AGGREGATE.get(table)
    if agg and key and agg in target_columns:
        acc, order = {}, []
        for r in out:
            kk = tuple(r.get(c, "") for c in key) + ((r.get("status", ""),) if table == "lots" else ())
            if kk in acc:
                acc[kk][agg] = parse_number(float(acc[kk].get(agg) or 0) + float(r.get(agg) or 0), ".")
            else:
                acc[kk] = dict(r)
                order.append(kk)
        if len(order) < len(out):
            warnings.append(f"{len(out) - len(order)} line(s) added up into the same {'/'.join(key)}")
        out = [acc[k] for k in order]
        if table == "lots":  # the same batch in two stock types: second one gets a suffix
            seen, fixed = set(), []
            for r in out:
                kk = (r["component"], r["lot"])
                if kk in seen:
                    r = {**r, "lot": f"{r['lot']}-{r.get('status', 'X')[:1]}"}
                seen.add(kk)
                fixed.append(r)
            out = fixed
    found = set(mapping.values()) | ({"qty", "status"} if split else set())
    recognized = next((f"{code} ({what})" for code, what, t, need in TRANSACTIONS if t == table and need <= found), None)
    return out, warnings, {"headers": info_headers, "recognized": recognized}


def mapping_rows() -> list:
    """Flat list for the Mapping sheet / documentation."""
    out = []
    for t, spec in TABLES.items():
        for col, (src, expl) in spec["columns"].items():
            out.append({"table": t, "column": col, "sap_source": src, "meaning": expl,
                        "sap_object": spec["sap_object"], "api": spec["api"]})
    return out


def mapping_markdown() -> str:
    """docs/sap-mapping.md, generated from the definitions above (python -m kairos.sapmap)."""
    out = ["# SAP S/4HANA mapping", "",
           "Generated from `kairos/sapmap.py`, the same definitions the import uses. Each master-data table of the",
           "tool, the S/4HANA object it comes from, and the field per column. API names must be verified against the API",
           "version of the target system before go-live.", "",
           "Uploads may use the tool's column names, SAP field names (`MATNR`, `CHARG`, `CLABS`/`CINSM`/`CSPEM`, …), OData",
           "property names, or the column headings of transaction list exports (ALV \"Export → Spreadsheet\") in English or",
           "German. Headings are matched regardless of case, dots and spaces; title lines, total lines and columns without a",
           "heading are skipped; several lines for the same key (storage locations, batches, days of a month) are added up;",
           "the number format (1.234,5 or 1,234.5) is decided per file. Headings that are not recognised can be assigned in",
           "the import preview and saved as a profile.", ""]
    out += ["## Recognised transaction list exports", "", "| Transaction | List | Table |", "|---|---|---|"]
    out += [f"| {code} | {what} | `{t}` |" for code, what, t, _ in TRANSACTIONS]
    out += ["", "Stock-type columns (batch stock lists): " + "; ".join(
        f"**{st}** ← " + ", ".join(f"`{x}`" for x in labels) for st, labels in STOCK_TYPE_HEADERS.items()), ""]
    out += ["## Checked labels", "",
            "English labels confirmed against public data-dictionary mirrors (not a live system; German not checked).",
            "Customers can change labels (SE11 text enhancements), so your own export headers remain the final test.", "",
            "| Data element | Label | Which texts |", "|---|---|---|"]
    out += [f"| `{d}` | {lab} | {which} |" for d, (lab, which) in VERIFIED.items()]
    out.append("")
    for t, spec in TABLES.items():
        out += [f"## {spec['title']} (`{t}`)", "", f"- **S/4HANA:** {spec['sap_object']}", f"- **API:** {spec['api']}",
                f"- **Key:** {', '.join(spec['key'])}", "", "| Column | SAP source | Meaning | Accepted list headings |",
                "|---|---|---|---|"]
        labels = LABELS.get(t, {})
        for c, (src, expl) in spec["columns"].items():
            out.append(f"| `{c}` | `{src}` | {expl} | {', '.join(labels.get(c, []))} |")
        if spec.get("aliases"):
            out += ["", "Accepted SAP field / API names: " + ", ".join(f"`{a}` → `{c}`" for a, c in spec["aliases"].items())]
        out.append("")
    out += ["## Process orders to SAP (outbox)", "",
            "Published schedules queue one entry per new (`CREATE`), changed (`CHANGE`) or rejected (`CANCEL`) process",
            "order in the structure of the S/4HANA process order API (A2X): header (`ManufacturingOrder`,",
            "`ManufacturingOrderType`, `Material`, `ProductionPlant`, `ProductionVersion`, `MfgOrderPlannedTotalQty`,",
            "planned start/end) and `to_ProcessOrderOperation` (operations 0010 thaw … 0080 packaging with `WorkCenter` and",
            "planned start/end). Download as JSON or CSV, or send with the S/4HANA connector (`server/s4_config.json`).", ""]
    return "\n".join(out)


if __name__ == "__main__":
    from pathlib import Path

    Path(__file__).resolve().parent.parent.joinpath("docs", "sap-mapping.md").write_text(mapping_markdown())
    print("docs/sap-mapping.md written")
