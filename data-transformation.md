# Data transformation

## Output HTML Structure

Each generated `<article>` contains the following sections:

| Section | `data-section` | Contents |
|---|---|---|
| Parse warnings | *(details element)* | Collapsible list of missing or unexpected fields |
| Title | *(h1)* | `itemprop="name"` |
| Published IDs | `published-ids` | All `objectPublishedID` values as links |
| Category | `category` | `lido:category` term with URI |
| Classification | `classification` | Object type and all classifications as tagged spans with URIs |
| Repository | `repository` | Institution link, city, inventory number |
| Measurements | `measurements` | Dimensions and weight as prose |
| Inscriptions | `inscriptions` | All inscriptions with type attribute |
| Description | `description` | All free-text descriptions with optional source note |
| Events | `events` | One prose sentence per event |
| Rights | `rights` | Rights holder and license with link |
| Related Works | `related-works` | All related works and collection descriptions |
| Images | `images` | Full and preview URLs, perspective, dimensions, image rights |

## What is parsed from LIDO

### Identifiers
- `lidoRecID`
- All `objectPublishedID` values
- `workID` with type attribute

### Classification
- `lido:category` term + URI
- `objectWorkType` term + URI
- All `classification` entries with type, term and URI
  (taxonomy, typus, sex, Sonstiges, …)

### Identification
- All `titleSet` entries with sort order (lowest = primary title)
- All `inscriptions` with any `lido:type` value (inscription, imprint, …)
- Repository name, URI and URL
- Repository location with GML coordinates
- City with GeoNames URI
- All `objectDescriptionSet` entries with type and source note
- All measurements with type (EN + DE), unit and value

### Events
- Event type term (English preferred) + URI
- Display date, earliest and latest dates (with estimated flag)
- Place: display label, preferred and alternate names, URI,
  GML coordinates, political entity attribute
- All actors: display label, name, role + role URI, actor ID, actor type
- All materials and techniques: term + URI (including `addedSearchTerm`
  entries such as broader hierarchical terms)
- All `eventDescriptionSet` entries

### Related works
- Display text and web resource URL
- Object ID with source attribute
- Both `title` and `description` objectNote types
- Relation type (including collection and institution entries)

### Administrative metadata
- Record source name + URL
- Record type
- License term + URI
- Rights holder name + URI
- Dates from original source system (`lido00471`): created, modified,
  record info link
- Dates from harvest/aggregator (`lido00470`): harvested, harvest link

### Resources / images
- Resource ID with source attribute
- Sort order (images rendered in document order)
- Full and preview URLs
- Resource type (e.g. "digital image")
- Perspective term + URI
- Date taken
- Dimensions (width × height)
- License term + URI
- Rights holder (rendered in figcaption)

## Metadata fields in `<meta>` tags

These fields are available as vector DB payload filter keys:

| Meta name | Source |
|---|---|
| `lido:id` | `lidoRecID` |
| `lido:workID` | `workID` |
| `lido:objectType` | `objectWorkType/term` |
| `lido:objectTypeURI` | `objectWorkType/conceptID` |
| `lido:repository` | `legalBodyName/appellationValue` |
| `lido:repositoryURI` | `legalBodyID` |
| `lido:city` | `partOfPlace/appellationValue` |
| `lido:cityURI` | `partOfPlace/placeID` |
| `lido:geo` | `gml:pos` (repository location) |
| `lido:material` | `termMaterialsTech/term` (per event, all terms) |
| `lido:materialURI` | `termMaterialsTech/conceptID` (per event) |
| `lido:technique` | `termMaterialsTech/term` (technique type) |
| `lido:eventGeo` | `gml:pos` (event place) |
| `lido:placeURI` | `placeID` (event place) |
| `lido:created` | `recordMetadataDate` created (`lido00471`) |
| `lido:modified` | `recordMetadataDate` modified (`lido00471`) |
| `lido:harvested` | `recordMetadataDate` created (`lido00470`) |
| `lido:license` | `rightsType/term` |
| `lido:licenseURI` | `rightsType/conceptID` |

## Chunked output

When using single-file output modes (`-o file.html` or `--single-file`)
the script automatically splits the output if it exceeds the chunk size:

```
museum.html          ← fits within limit, no suffix added
museum1.html         ← first chunk when splitting is needed
museum2.html         ← second chunk
museum3.html         ← …
```

- Each chunk is a fully self-contained HTML document
- Split points are always on record boundaries — no record is cut in half
- A record larger than the limit on its own is written alone with a warning
- The default limit is 256 MB; use `--chunk-size` to override
- The size estimate accounts for both article content and per-record
  `<meta>` tags to avoid exceeding the limit

## Parse warnings

The parser validates the LIDO structure as it reads and collects warnings
for missing or unexpected fields. Warnings are:

- Logged at WARNING level as a count (always visible)
- Logged at DEBUG level with full detail (visible with `--verbose`)
- Rendered inside a collapsible `<details>` element at the top of each
  `<article>` so they are visible when browsing the HTML but do not
  disrupt the embedded text

Fields that trigger a warning:

- Missing `lidoRecID`
- No `objectPublishedID`
- Missing `lido:category`
- Missing `lido:descriptiveMetadata`
- Missing `lido:objectWorkType`
- Missing `lido:repositorySet`
- Missing `lido:workID`
- `lido:eventSet` with no `lido:event` child
- `lido:event` with no `lido:eventType`
- `lido:eventActor` with no `actorInRole` and no `displayActorInRole`
- Missing `lido:administrativeMetadata`
- No `lido:eventSet` found at all

## Programmatic use

```python
from lido2html import (
    convert_lido_to_html,             # text → HTML files
    convert_directory_to_single_file, # dir → one HTML file
    convert_directory_to_files,       # dir → dir
    split_lido_records,               # text → list of XML strings
    parse_lido_element,               # XML string → ET.Element
    parse_records_from_text,          # text → list[LidoRecord]
    LidoParser,                       # ET.Element → LidoRecord
    HtmlRenderer,                     # LidoRecord → HTML string
    build_combined_html,              # list[LidoRecord] → HTML string
)
from pathlib import Path

# --- Simple file conversion ---
raw = Path("records.xml").read_text(encoding="utf-8")
written = convert_lido_to_html(raw, output_dir="html_output")

# --- Directory → single file (chunked automatically if needed) ---
stats = convert_directory_to_single_file(
    input_dir=Path("/data/lido"),
    output_file=Path("/data/all_records.html"),
    pattern="*lido.xml",
    workers=8,
    chunk_size_mb=128,
)
print(stats)
# {'files_found': 42, 'files_ok': 42, 'files_error': 0,
#  'records_ok': 387, 'records_error': 0,
#  'output_files': ['/data/all_records1.html', '/data/all_records2.html'],
#  'total_records': 387}

# --- Inspect parse warnings ---
records, errors = parse_records_from_text(raw)
for rec in records:
    if rec.parse_warnings:
        print(f"{rec.rec_id}: {rec.parse_warnings}")

# --- Feed directly into ChromaDB ---
import chromadb

client = chromadb.Client()
col    = client.get_or_create_collection("museum_objects")

renderer = HtmlRenderer()
docs, metas, ids = [], [], []

for rec in records:
    docs.append(renderer.render_article(rec))
    metas.append({
        "record_id":   rec.rec_id,
        "title":       rec.title,
        "object_type": rec.object_type,
        "repository":  rec.repository_name,
        "city":        rec.city,
        "license_uri": rec.license_uri,
        "created":     rec.created,
    })
    ids.append(rec.rec_id)

col.add(documents=docs, metadatas=metas, ids=ids)
print(f"Indexed {len(ids)} records")
```
