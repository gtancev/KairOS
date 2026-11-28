# SAP S/4HANA mapping

Generated from `pharmasched/sapmap.py`, the same definition the import uses. Each master-data table of the tool,
the S/4HANA object it comes from, and the field per column. API names must be verified against the API version
of the target system before go-live.

Today the tables are exchanged as files (Interfaces tab: templates, upload with preview, import log). Uploads may
use the tool's column names or the SAP field names listed here (e.g. an `MCHB` extract with `MATNR`, `CHARG`,
`CLABS`/`CINSM`/`CSPEM`); German number and date formats are understood. A future S/4HANA connector fills the
same tables from the listed objects / APIs.

## Materials (`materials`)

- **S/4HANA:** Product master (MARA/MARC/MAKT) + master recipe
- **API:** API_PRODUCT_SRV, master recipe
- **Key:** material

| Column | SAP source | Meaning |
|---|---|---|
| `material` | `MARA-MATNR` | material number |
| `product_id` | `MARA-PRDHA` | product hierarchy / brand |
| `format` | `classification (AUSP)` | VIAL, LYO or PFS |
| `container` | `classification (AUSP)` | container size, e.g. VIAL-2ML |
| `batch_units` | `PLKO-BMSCH / MARC-BSTFE` | batch size (recipe base quantity or fixed lot size) |
| `inspection_h` | `PLPO-VGW0x` | standard value of the inspection phase |
| `assembly_h` | `PLPO-VGW0x` | standard value of the assembly phase |
| `packaging_h` | `PLPO-VGW0x` | standard value of the packaging phase |
| `lyo_cycle_h` | `PLPO-VGW0x` | standard value of the lyophilisation phase |
| `description` | `MAKT-MAKTX` | material description |

Accepted SAP headers: `MATNR` → `material`, `Material` → `material`, `Product` → `material`, `MAKTX` → `description`, `ProductDescription` → `description`, `PRDHA` → `product_id`, `ProductHierarchy` → `product_id`, `BSTFE` → `batch_units`, `BMSCH` → `batch_units`

## Production versions (`production_versions`)

- **S/4HANA:** Production version (MKAL)
- **API:** production version API / MKAL extract
- **Key:** material, prod_version

| Column | SAP source | Meaning |
|---|---|---|
| `material` | `MKAL-MATNR` | material number |
| `prod_version` | `MKAL-VERID` | production version |
| `line_id` | `MKAL-MDV01 / recipe resource` | filling line (mapped via its work centre) |
| `valid_from` | `MKAL-ADATU` | valid from |
| `valid_to` | `MKAL-BDATU` | valid to |

Accepted SAP headers: `MATNR` → `material`, `Material` → `material`, `VERID` → `prod_version`, `ProductionVersion` → `prod_version`, `MDV01` → `line_id`, `ProductionLine` → `line_id`, `ADATU` → `valid_from`, `ValidityStartDate` → `valid_from`, `BDATU` → `valid_to`, `ValidityEndDate` → `valid_to`

## Bill of materials (`bom`)

- **S/4HANA:** BOM (MAST/STKO/STPO) + material-to-phase assignment (PLMZ)
- **API:** API_BILL_OF_MATERIAL_SRV
- **Key:** material, component

| Column | SAP source | Meaning |
|---|---|---|
| `material` | `MAST-MATNR` | header material |
| `component` | `STPO-IDNRK` | component |
| `qty` | `STPO-MENGE` | quantity per batch (scaled to the base quantity STKO-BMENG) |
| `step` | `PLMZ (phase assignment)` | THAW, DISPENSING, FILLING, ASSEMBLY, PACKAGING |

Accepted SAP headers: `MATNR` → `material`, `Material` → `material`, `IDNRK` → `component`, `BillOfMaterialComponent` → `component`, `MENGE` → `qty`, `BillOfMaterialItemQuantity` → `qty`

## Components (`components`)

- **S/4HANA:** Product master (MARA/MAKT)
- **API:** API_PRODUCT_SRV
- **Key:** component

| Column | SAP source | Meaning |
|---|---|---|
| `component` | `MARA-MATNR` | material number |
| `description` | `MAKT-MAKTX` | description |
| `kind` | `MARA-MTART` | material type (raw / packaging material) |
| `uom` | `MARA-MEINS` | base unit of measure |

Accepted SAP headers: `MATNR` → `component`, `Material` → `component`, `Product` → `component`, `MAKTX` → `description`, `ProductDescription` → `description`, `MTART` → `kind`, `ProductType` → `kind`, `MEINS` → `uom`, `BaseUnit` → `uom`

## Component lots (`lots`)

- **S/4HANA:** Batch stock (MCHB) + inspection lots (QALS) + open receipts (EKET)
- **API:** API_MATERIAL_STOCK_SRV, inspection lot API
- **Key:** component, lot

| Column | SAP source | Meaning |
|---|---|---|
| `component` | `MCHB-MATNR` | material number |
| `lot` | `MCHB-CHARG` | batch |
| `qty` | `MCHB-CLABS / CINSM / CSPEM` | quantity of the stock type |
| `release_date` | `QALS usage decision / EKET-EINDT` | release date (past) or expected release |
| `status` | `stock type` | UNRESTRICTED, QUALITY, PLANNED or BLOCKED |

Accepted SAP headers: `MATNR` → `component`, `Material` → `component`, `CHARG` → `lot`, `Batch` → `lot`, `MatlWrhsStkQtyInMatlBaseUnit` → `qty`, `VDATU` → `release_date`, `UsageDecisionDate` → `release_date`

## Stock (`inventory`)

- **S/4HANA:** Storage location stock (MARD) + MRP data (MARC)
- **API:** API_MATERIAL_STOCK_SRV
- **Key:** material

| Column | SAP source | Meaning |
|---|---|---|
| `material` | `MARD-MATNR` | material number |
| `on_hand_units` | `MARD-LABST` | unrestricted stock (released finished goods) |
| `safety_stock_units` | `MARC-EISBE` | safety stock |

Accepted SAP headers: `MATNR` → `material`, `Material` → `material`, `LABST` → `on_hand_units`, `EISBE` → `safety_stock_units`

## Demand (`demand`)

- **S/4HANA:** Planned independent requirements (PBIM/PBED) or SAP IBP
- **API:** PIR API / IBP export
- **Key:** material, month

| Column | SAP source | Meaning |
|---|---|---|
| `material` | `PBIM-MATNR` | material number |
| `month` | `PBED-PDATU` | period (month) |
| `demand_units` | `PBED-PLNMG` | planned quantity |

Accepted SAP headers: `MATNR` → `material`, `Material` → `material`, `PDATU` → `month`, `PLNMG` → `demand_units`, `PlannedQuantity` → `demand_units`

## Filling lines (`lines`)

- **S/4HANA:** Resources / work centres (CRHD/CRTX/KAKO) + recipe standard values
- **API:** work centre API
- **Key:** line_id

| Column | SAP source | Meaning |
|---|---|---|
| `line_id` | `tool` | line id used in the tool |
| `work_center` | `CRHD-ARBPL` | SAP resource / work centre |
| `name` | `CRTX-KTEXT` | description |
| `line_type` | `tool / classification` | VIAL or SYRINGE |
| `setup_h` | `PLPO-VGW0x` | set-up standard value |
| `clean_h` | `PLPO-VGW0x` | cleaning + sterilisation |
| `ext_clean_h` | `PLPO-VGW0x` | extended cleaning per campaign |
| `preference_cost` | `tool` | planning preference (local) |

Accepted SAP headers: `ARBPL` → `work_center`, `WorkCenter` → `work_center`, `KTEXT` → `name`

## Equipment (`units`)

- **S/4HANA:** Resources / work centres (CRHD)
- **API:** work centre API
- **Key:** unit_id

| Column | SAP source | Meaning |
|---|---|---|
| `unit_id` | `tool` | unit id used in the tool |
| `pool` | `CRHD-VERWE / resource category` | THAW, DISP, VESSEL, LYO, VI-..., ASSEMBLY, PACK-... |
| `work_center` | `CRHD-ARBPL` | SAP resource / work centre |

Accepted SAP headers: `ARBPL` → `work_center`, `WorkCenter` → `work_center`

## Downtime (`downtime`)

- **S/4HANA:** PM maintenance orders (AUFK/AFKO) + factory calendar (SCAL)
- **API:** maintenance order API
- **Key:** resource, start

| Column | SAP source | Meaning |
|---|---|---|
| `resource` | `work centre of the PM order (mapped)` | line, unit or SITE |
| `start` | `AFKO-GSTRP` | basic start |
| `end` | `AFKO-GLTRP` | basic finish |
| `reason` | `AUFK-KTEXT` | order text |
| `kind` | `AUFK-AUART (mapped)` | SHUTDOWN, MAINTENANCE, REQUALIFICATION, MEDIA_FILL |

Accepted SAP headers: `GSTRP` → `start`, `GLTRP` → `end`, `KTEXT` → `reason`

## Products (`products`)

- **S/4HANA:** Product hierarchy + bulk master recipe
- **API:** product hierarchy / master recipe
- **Key:** product_id

| Column | SAP source | Meaning |
|---|---|---|
| `product_id` | `MARA-PRDHA` | product hierarchy node / brand |
| `name` | `hierarchy text` | brand |
| `thaw_h` | `PLPO-VGW0x` | thawing standard value |
| `compounding_h` | `PLPO-VGW0x` | compounding standard value |
| `lyo_cycle_h` | `PLPO-VGW0x` | base freeze-drying cycle (5 mL fill) |
| `substance` | `MAKT of the drug substance` | substance name |

## Containers (`containers`)

- **S/4HANA:** classification values (container characteristic)
- **API:** classification API
- **Key:** container

| Column | SAP source | Meaning |
|---|---|---|
| `container` | `characteristic value` | container |
| `kind` | `tool` | VIAL or SYRINGE |
| `volume_ml` | `characteristic value` | nominal volume |
| `fill_speed_factor` | `tool` | fill-rate factor (local) |

## Process orders to SAP (outbox)

Published schedules fill the outbox with one entry per new (`CREATE`), changed (`CHANGE`) or rejected (`CANCEL`)
process order, in the structure of the S/4HANA process order API (A2X):

| Field | Content |
|---|---|
| `ManufacturingOrder` | process order number (internal number range, `order_number_start`) |
| `ManufacturingOrderType` | `order_type` (default PI01) |
| `Material`, `ProductionPlant`, `ProductionVersion` | material, `plant`, production version of the chosen line |
| `MfgOrderPlannedTotalQty`, `ProductionUnit` | batch size, ST |
| `MfgOrderPlannedStart/EndDate/Time` | first step start, last step end |
| `to_ProcessOrderOperation[]` | operations 0010 thaw … 0080 packaging with `WorkCenter` and planned start/end |

Download as JSON (API structure) or CSV (one row per operation), enter or upload in SAP, then mark as exported.
The connector will send the same payloads and set the status itself.
