# SAP S/4HANA mapping

Generated from `kairos/sapmap.py`, the same definitions the import uses. Each master-data table of the
tool, the S/4HANA object it comes from, and the field per column. API names must be verified against the API
version of the target system before go-live.

Uploads may use the tool's column names, SAP field names (`MATNR`, `CHARG`, `CLABS`/`CINSM`/`CSPEM`, …), OData
property names, or the column headings of transaction list exports (ALV "Export → Spreadsheet") in English or
German. Headings are matched regardless of case, dots and spaces; title lines, total lines and columns without a
heading are skipped; several lines for the same key (storage locations, batches, days of a month) are added up;
the number format (1.234,5 or 1,234.5) is decided per file. Headings that are not recognised can be assigned in
the import preview and saved as a profile.

## Recognised transaction list exports

| Transaction | List | Table |
|---|---|---|
| MB52 | warehouse stocks with batches | `lots` |
| MB52 | warehouse stocks | `inventory` |
| C223 | production versions | `production_versions` |
| CS12/CS13 | BOM explosion | `bom` |
| MD63 | planned independent requirements | `demand` |
| IW38 | maintenance orders | `downtime` |
| COOIS | process orders | `process_orders` |
| MD16 | planned orders | `planned_orders` |
| COOIS | confirmations | `confirmations` |
| COOIS | operations | `order_operations` |

Stock-type columns (batch stock lists): **UNRESTRICTED** ← `CLABS`, `LABST`, `Unrestricted`, `Unrestricted-Use Stock`, `Unrestricted Stock`, `Unrestr.-use stock`, `Frei verwendbar`, `Frei verwendbarer Bestand`, `Frei verw.`, `Frei verw. Bestand`; **QUALITY** ← `CINSM`, `INSME`, `In Quality Insp.`, `In quality insp.`, `Quality Inspection`, `Stock in Quality Insp.`, `Qualitätsprüfung`, `In Qualitätsprüfung`, `Qualitätsprüfbestand`, `Qual.prüfung`; **BLOCKED** ← `CSPEM`, `SPEME`, `Blocked`, `Blocked Stock`, `Blocked stock`, `Gesperrt`, `Gesperrter Bestand`, `Sperrbestand`

## Checked labels

English labels confirmed against public data-dictionary mirrors (not a live system; German not checked).
Customers can change labels (SE11 text enhancements), so your own export headers remain the final test.

| Data element | Label | Which texts |
|---|---|---|
| `MATNR` | Material | short, medium, long and heading |
| `CHARG_D` | Batch | short, medium, long and heading |
| `LABST` | Unrestricted | medium and long (short text not shown) |
| `SPEME` | Blocked | short, medium and long |
| `INSME` | Stock in Quality Inspection | description only (labels not found) |
| `VERID` | Version / Prod. Version / Production Version | short / medium / long |
| `IDNRK` | Component | short and medium |
| `PLNMG` | Planned quantity | label in table PBED |
| `EDATV` | Reqmts date / Reqmts dt. | medium / heading (requirements date) |
| `CO_GLTRP` | Basic fin. / Basic fin. date / Basic finish date | short / medium / long and heading |
| `CO_GSTRP` | Basic start date | description and heading (short and medium not found) |

## Materials (`materials`)

- **S/4HANA:** Product master (MARA/MARC/MAKT) + master recipe
- **API:** API_PRODUCT_SRV, master recipe
- **Key:** material

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `material` | `MARA-MATNR` | material number | Material, Material Number, Materialnummer |
| `product_id` | `MARA-PRDHA` | product hierarchy / brand | Product hierarchy, Prod.hierarchy, Produkthierarchie, Prod.hierarchie |
| `format` | `classification (AUSP)` | VIAL, LYO or PFS |  |
| `container` | `classification (AUSP)` | container size, e.g. VIAL-2ML |  |
| `batch_units` | `PLKO-BMSCH / MARC-BSTFE` | batch size (recipe base quantity or fixed lot size) | Fixed lot size, Fixed Lot Size, Feste Losgröße, Base Quantity, Basismenge |
| `inspection_h` | `PLPO-VGW0x` | standard value of the inspection phase |  |
| `assembly_h` | `PLPO-VGW0x` | standard value of the assembly phase |  |
| `packaging_h` | `PLPO-VGW0x` | standard value of the packaging phase |  |
| `lyo_cycle_h` | `PLPO-VGW0x` | standard value of the lyophilisation phase |  |
| `description` | `MAKT-MAKTX` | material description | Material Description, Material description, Description, Materialkurztext, Materialbezeichnung, Kurztext, Bezeichnung |

Accepted SAP field / API names: `MATNR` → `material`, `Material` → `material`, `Product` → `material`, `MAKTX` → `description`, `ProductDescription` → `description`, `PRDHA` → `product_id`, `ProductHierarchy` → `product_id`, `BSTFE` → `batch_units`, `BMSCH` → `batch_units`

## Production versions (`production_versions`)

- **S/4HANA:** Production version (MKAL)
- **API:** production version API / MKAL extract
- **Key:** material, prod_version

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `material` | `MKAL-MATNR` | material number | Material, Material Number, Materialnummer |
| `prod_version` | `MKAL-VERID` | production version | Production Version, Production version, Prod. Version, Version, Ver., Fertigungsversion, FVers, Fert.version |
| `line_id` | `MKAL-MDV01 / recipe resource` | filling line (mapped via its work centre) | Production line, Production Line, Prod. line, Fertigungslinie, Linie |
| `valid_from` | `MKAL-ADATU` | valid from | Valid from, Valid From, Gültig ab, Gült. ab |
| `valid_to` | `MKAL-BDATU` | valid to | Valid to, Valid To, Gültig bis, Gült. bis |

Accepted SAP field / API names: `MATNR` → `material`, `Material` → `material`, `VERID` → `prod_version`, `ProductionVersion` → `prod_version`, `MDV01` → `line_id`, `ProductionLine` → `line_id`, `ADATU` → `valid_from`, `ValidityStartDate` → `valid_from`, `BDATU` → `valid_to`, `ValidityEndDate` → `valid_to`

## Equipment matrix (`equipment_matrix`)

- **S/4HANA:** Manufacturing instructions: allowed compounding and storage vessels per material
- **API:** maintained in the tool or imported from Excel (not a standard SAP table)
- **Key:** material, unit

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `material` | `MATNR` | material number | Material, Material Number, Material number, Materialnummer |
| `unit` | `CRHD-ARBPL / unit id` | allowed unit (e.g. compounding vessel V2, storage vessel R3) | Unit, Vessel, Equipment, Behälter, Anlage, Work center, Arbeitsplatz |

Accepted SAP field / API names: `MATNR` → `material`, `Material` → `material`, `Vessel` → `unit`, `Unit` → `unit`, `Equipment` → `unit`

## Bill of materials (`bom`)

- **S/4HANA:** BOM (MAST/STKO/STPO) + material-to-phase assignment (PLMZ)
- **API:** API_BILL_OF_MATERIAL_SRV
- **Key:** material, component

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `material` | `MAST-MATNR` | header material | Material, Header material, BOM header, Material Number, Materialnummer, Baugruppe, Kopfmaterial |
| `component` | `STPO-IDNRK` | component | Component, Component number, Component Number, Komponente, Komponentennummer |
| `qty` | `STPO-MENGE` | quantity per batch (scaled to the base quantity STKO-BMENG) | Component quantity, Component Quantity, Comp. Qty, Comp. qty (CUn), Quantity, Komponentenmenge, Menge, Komp.menge |
| `step` | `PLMZ (phase assignment)` | THAW, DISPENSING, FILLING, ASSEMBLY, PACKAGING |  |

Accepted SAP field / API names: `MATNR` → `material`, `Material` → `material`, `IDNRK` → `component`, `BillOfMaterialComponent` → `component`, `MENGE` → `qty`, `BillOfMaterialItemQuantity` → `qty`

## Components (`components`)

- **S/4HANA:** Product master (MARA/MAKT)
- **API:** API_PRODUCT_SRV
- **Key:** component

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `component` | `MARA-MATNR` | material number | Material, Material Number, Materialnummer |
| `description` | `MAKT-MAKTX` | description | Material Description, Material description, Description, Materialkurztext, Materialbezeichnung |
| `kind` | `MARA-MTART` | material type (raw / packaging material) | Material Type, Material type, MTyp, Materialart, MArt |
| `uom` | `MARA-MEINS` | base unit of measure | Base Unit of Measure, Base unit of measure, BUn, Base Unit, Basismengeneinheit, BME, ME |

Accepted SAP field / API names: `MATNR` → `component`, `Material` → `component`, `Product` → `component`, `MAKTX` → `description`, `ProductDescription` → `description`, `MTART` → `kind`, `ProductType` → `kind`, `MEINS` → `uom`, `BaseUnit` → `uom`

## Component lots (`lots`)

- **S/4HANA:** Batch stock (MCHB) + inspection lots (QALS) + open receipts (EKET)
- **API:** API_MATERIAL_STOCK_SRV, inspection lot API
- **Key:** component, lot

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `component` | `MCHB-MATNR` | material number | Material, Material Number, Materialnummer, Matnr |
| `lot` | `MCHB-CHARG` | batch | Batch, Charge, Batch Number, Chargennummer |
| `qty` | `MCHB-CLABS / CINSM / CSPEM` | quantity of the stock type |  |
| `release_date` | `QALS usage decision / EKET-EINDT` | release date (past) or expected release |  |
| `status` | `stock type` | UNRESTRICTED, QUALITY, PLANNED or BLOCKED |  |
| `expiry_date` | `MCH1-VFDAT` | shelf life expiration date (SLED) | SLED/BBD, Shelf Life Exp. Date, Shelf life expiration date, Expiration date, Exp. date, Verfallsdatum, Mindesthaltbarkeitsdatum, MHD, Verfallsdat. |

Accepted SAP field / API names: `MATNR` → `component`, `Material` → `component`, `CHARG` → `lot`, `Batch` → `lot`, `VFDAT` → `expiry_date`, `ShelfLifeExpirationDate` → `expiry_date`, `MatlWrhsStkQtyInMatlBaseUnit` → `qty`, `VDATU` → `release_date`, `UsageDecisionDate` → `release_date`

## Stock (`inventory`)

- **S/4HANA:** Storage location stock (MARD) + MRP data (MARC)
- **API:** API_MATERIAL_STOCK_SRV
- **Key:** material

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `material` | `MARD-MATNR` | material number | Material, Material Number, Materialnummer |
| `on_hand_units` | `MARD-LABST` | unrestricted stock (released finished goods) | Unrestricted, Unrestricted-Use Stock, Unrestricted Stock, Unrestr.-use stock, Frei verwendbar, Frei verwendbarer Bestand, Frei verw., Frei verw. Bestand |
| `safety_stock_units` | `MARC-EISBE` | safety stock | Safety Stock, Safety stock, Sicherheitsbestand, Sich.-Bestand |

Accepted SAP field / API names: `MATNR` → `material`, `Material` → `material`, `LABST` → `on_hand_units`, `EISBE` → `safety_stock_units`

## Demand (`demand`)

- **S/4HANA:** Planned independent requirements (PBIM/PBED) or SAP IBP
- **API:** PIR API / IBP export
- **Key:** material, month

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `material` | `PBIM-MATNR` | material number | Material, Material Number, Materialnummer |
| `month` | `PBED-PDATU` | period (month) | Requirements date, Req. date, Reqmts date, Reqmts dt., Date, Period, Bedarfsdatum, Datum, Periode |
| `demand_units` | `PBED-PLNMG` | planned quantity | Planned quantity, Planned Quantity, Plnd qty, Planned qty, Quantity, Planmenge, Plan-Menge, Menge |

Accepted SAP field / API names: `MATNR` → `material`, `Material` → `material`, `PDATU` → `month`, `PLNMG` → `demand_units`, `PlannedQuantity` → `demand_units`

## Filling lines (`lines`)

- **S/4HANA:** Resources / work centres (CRHD/CRTX/KAKO) + recipe standard values
- **API:** work centre API
- **Key:** line_id

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `line_id` | `tool` | line id used in the tool |  |
| `work_center` | `CRHD-ARBPL` | SAP resource / work centre |  |
| `name` | `CRTX-KTEXT` | description |  |
| `line_type` | `tool / classification` | VIAL or SYRINGE |  |
| `setup_h` | `PLPO-VGW0x` | set-up standard value |  |
| `clean_h` | `PLPO-VGW0x` | cleaning + sterilisation |  |
| `ext_clean_h` | `PLPO-VGW0x` | extended cleaning per campaign |  |
| `preference_cost` | `tool` | planning preference (local) |  |

Accepted SAP field / API names: `ARBPL` → `work_center`, `WorkCenter` → `work_center`, `KTEXT` → `name`

## Equipment (`units`)

- **S/4HANA:** Resources / work centres (CRHD)
- **API:** work centre API
- **Key:** unit_id

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `unit_id` | `tool` | unit id used in the tool |  |
| `pool` | `CRHD-VERWE / resource category` | THAW, DISP, VESSEL, LYO, VI-..., ASSEMBLY, PACK-... |  |
| `work_center` | `CRHD-ARBPL` | SAP resource / work centre |  |

Accepted SAP field / API names: `ARBPL` → `work_center`, `WorkCenter` → `work_center`

## Downtime (`downtime`)

- **S/4HANA:** PM maintenance orders (AUFK/AFKO) + factory calendar (SCAL)
- **API:** maintenance order API
- **Key:** resource, start

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `resource` | `work centre of the PM order (mapped)` | line, unit or SITE | Main work center, Main WorkCtr, Work center, Work Center, Arbeitsplatz, Verantw. Arbeitsplatz, Haupt-Arbeitsplatz |
| `start` | `AFKO-GSTRP` | basic start | Basic start date, Bas. start date, Basic start, Eckstart, Eckstarttermin |
| `end` | `AFKO-GLTRP` | basic finish | Basic finish date, Basic fin. date, Basic fin., Basic finish, Eckende, Eckendtermin |
| `reason` | `AUFK-KTEXT` | order text | Description, Short text, Kurztext, Bezeichnung |
| `kind` | `AUFK-AUART (mapped)` | SHUTDOWN, MAINTENANCE, REQUALIFICATION, MEDIA_FILL |  |

Accepted SAP field / API names: `GSTRP` → `start`, `GLTRP` → `end`, `KTEXT` → `reason`

## Process orders (`process_orders`)

- **S/4HANA:** Process orders (AFKO/AFPO/AUFK, status JEST), converted from planned orders
- **API:** API_PROCESS_ORDER_2_SRV (A_ProcessOrder_2)
- **Key:** order_no

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `order_no` | `AUFK-AUFNR` | process order number | Order, Process order, Order Number, Auftrag, Prozessauftrag, Auftragsnummer |
| `material` | `AFPO-MATNR` | material number | Material, Material Number, Materialnummer |
| `qty` | `AFKO-GAMNG` | order quantity | Order quantity, Order Quantity, Target quantity, Total quantity, Auftragsmenge, Sollmenge, Gesamtmenge |
| `uom` | `AFKO-GMEIN` | unit of measure | Unit of measure, Unit, Base Unit of Measure, Mengeneinheit, ME, BME |
| `prod_version` | `AFPO-VERID` | production version (line) | Production Version, Production version, Prod. Version, Version, Fertigungsversion, FVers |
| `due_date` | `AFKO-GLTRP` | basic finish date: packed by the end of this day | Basic finish date, Basic fin. date, Basic fin., Basic finish, Eckende, Eckendtermin |
| `status` | `JEST system status` | CRTD, REL, PCNF, CNF or TECO | System Status, System status, Status, Systemstatus |
| `planned_order` | `AFPO-PLNUM` | planned order it was converted from | Planned order, Planned Order, Planauftrag |

Accepted SAP field / API names: `AUFNR` → `order_no`, `ManufacturingOrder` → `order_no`, `MATNR` → `material`, `Material` → `material`, `GAMNG` → `qty`, `TotalQuantity` → `qty`, `GMEIN` → `uom`, `ProductionUnit` → `uom`, `VERID` → `prod_version`, `ProductionVersion` → `prod_version`, `GLTRP` → `due_date`, `MfgOrderPlannedEndDate` → `due_date`, `PLNUM` → `planned_order`, `PlannedOrder` → `planned_order`

## Planned orders (look-ahead) (`planned_orders`)

- **S/4HANA:** Planned orders (PLAF), firmed by the supply planning system
- **API:** API_PLANNED_ORDERS (A_PlannedOrder)
- **Key:** planned_order

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `planned_order` | `PLAF-PLNUM` | planned order number | Planned order, Planned Order, Planauftrag |
| `material` | `PLAF-MATNR` | material number | Material, Material Number, Materialnummer |
| `qty` | `PLAF-GSMNG` | total quantity | Order quantity, Total quantity, Planned order quantity, Quantity, Gesamtmenge, Planauftragsmenge, Menge |
| `uom` | `PLAF-MEINS` | unit of measure | Unit of measure, Unit, Base Unit of Measure, Mengeneinheit, ME, BME |
| `start_date` | `PLAF-PSTTR` | order start date | Order start, Order start date, Start date, Basic start date, Eckstart, Starttermin |
| `due_date` | `PLAF-PEDTR` | order finish date | Order finish, Order finish date, Finish date, Basic finish date, Eckende, Endtermin |
| `firmed` | `PLAF-AUFFX` | firming indicator (X) | Firming, Firmed, Firming indicator, Fixiert, Fixierungskennzeichen, Fix. |

Accepted SAP field / API names: `PLNUM` → `planned_order`, `PlannedOrder` → `planned_order`, `MATNR` → `material`, `Material` → `material`, `GSMNG` → `qty`, `TotalQuantity` → `qty`, `MEINS` → `uom`, `BaseUnit` → `uom`, `PSTTR` → `start_date`, `PlndOrderPlannedStartDate` → `start_date`, `PEDTR` → `due_date`, `PlndOrderPlannedEndDate` → `due_date`, `AUFFX` → `firmed`, `PlannedOrderIsFirm` → `firmed`

## Confirmations (`confirmations`)

- **S/4HANA:** Process order confirmations (AFRU)
- **API:** API_PROC_ORDER_CONFIRMATION_2_SRV (ProcOrdConf2)
- **Key:** order_no, operation

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `order_no` | `AFRU-AUFNR` | process order number | Order, Process order, Auftrag, Prozessauftrag |
| `operation` | `AFRU-VORNR` | operation (0010 thaw … 0080 packaging) | Operation, Operation/Activity, Activity, Vorgang, Phase |
| `work_center` | `AFRU-ARBID → CRHD-ARBPL` | work centre / resource | Work center, Work Center, Resource, Arbeitsplatz, Ressource |
| `actual_start` | `AFRU-ISDD + ISDZ` | actual start (execution start date and time) | Actual start, Act. start, Actual start date, Actual execution start, Ist-Start, Iststarttermin, Ist-Starttermin Durchf. |
| `actual_end` | `AFRU-IEDD + IEDZ` | actual end (empty while running) | Actual finish, Act. finish, Actual finish date, Actual execution finish, Ist-Ende, Istendtermin, Ist-Endtermin Durchf. |
| `final` | `AFRU-AUERU` | final confirmation (X) | Final confirmation, Final Confirmation, Final conf., Endrückmeldung, Endrückm. |

Accepted SAP field / API names: `AUFNR` → `order_no`, `OrderID` → `order_no`, `ManufacturingOrder` → `order_no`, `VORNR` → `operation`, `OrderOperation` → `operation`, `ManufacturingOrderOperation` → `operation`, `ARBPL` → `work_center`, `WorkCenter` → `work_center`, `AUERU` → `final`, `FinalConfirmationType` → `final`

## Order operations (`order_operations`)

- **S/4HANA:** Process order operations (AFVC, copied from the master recipe)
- **API:** API_PROCESS_ORDER_2_SRV (A_ProcessOrderOperation_2)
- **Key:** order_no, operation

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `order_no` | `AFKO-AUFNR` | process order number | Order, Process order, Auftrag, Prozessauftrag |
| `operation` | `AFVC-VORNR` | operation (0010 thaw … 0080 packaging) | Operation, Operation/Activity, Activity, Vorgang, Phase |
| `work_center` | `AFVC-ARBID → CRHD-ARBPL` | work centre / resource; a unit's work centre fixes the unit | Work center, Work Center, Resource, Arbeitsplatz, Ressource |

Accepted SAP field / API names: `AUFNR` → `order_no`, `ManufacturingOrder` → `order_no`, `VORNR` → `operation`, `ManufacturingOrderOperation` → `operation`, `ARBPL` → `work_center`, `WorkCenter` → `work_center`

## Products (`products`)

- **S/4HANA:** Product hierarchy + bulk master recipe
- **API:** product hierarchy / master recipe
- **Key:** product_id

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `product_id` | `MARA-PRDHA` | product hierarchy node / brand |  |
| `name` | `hierarchy text` | brand |  |
| `thaw_h` | `PLPO-VGW0x` | thawing standard value |  |
| `compounding_h` | `PLPO-VGW0x` | compounding standard value |  |
| `lyo_cycle_h` | `PLPO-VGW0x` | base freeze-drying cycle (5 mL fill) |  |
| `substance` | `MAKT of the drug substance` | substance name |  |

## Containers (`containers`)

- **S/4HANA:** classification values (container characteristic)
- **API:** classification API
- **Key:** container

| Column | SAP source | Meaning | Accepted list headings |
|---|---|---|---|
| `container` | `characteristic value` | container |  |
| `kind` | `tool` | VIAL or SYRINGE |  |
| `volume_ml` | `characteristic value` | nominal volume |  |
| `fill_speed_factor` | `tool` | fill-rate factor (local) |  |

## Process orders to SAP (outbox)

Published schedules queue one entry per new (`CREATE`), changed (`CHANGE`) or rejected (`CANCEL`) process
order in the structure of the S/4HANA process order API (A2X): header (`ManufacturingOrder`,
`ManufacturingOrderType`, `Material`, `ProductionPlant`, `ProductionVersion`, `MfgOrderPlannedTotalQty`,
planned start/end) and `to_ProcessOrderOperation` (operations 0010 thaw … 0080 packaging with `WorkCenter` and
planned start/end). Download as JSON or CSV, or send with the S/4HANA connector (`server/s4_config.json`).
