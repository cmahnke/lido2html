# LIDO XML to HTML Converter for Vector Databases

> **Note:** This README and the accompanying script were generated with the
> assistance of an AI language model (Claude by Anthropic).
> Please review and test thoroughly before using in production.

## Overview

`lido2html.py` converts [LIDO XML](http://www.lido-schema.org/) museum
collection records into semantically structured HTML files optimised for
ingestion into vector databases (e.g. ChromaDB, Pinecone, Weaviate, Qdrant).

Each output HTML file contains:

- Clean prose text for dense, content-focused embeddings
- `<meta>` tags with key fields for payload/filter use
- `data-*` attributes for structured downstream extraction
- `itemscope` / `itemprop` Schema.org annotations
- Inline parse warnings via `<details>` when LIDO fields are missing
- Image references with full and preview URLs

## Requirements

- Python 3.10+
- No third-party dependencies — standard library only

## Installation

```bash
git clone https://github.com/cmahnke/lido2html.git
cd lido2html

# No pip install required
python lido2html.py --help
```

## Usage

### Mode A — single file input

```bash
# One HTML file per record (default)
python lido2html.py records.xml -o html_output/

# All records merged into one HTML file
python lido2html.py records.xml -o all.html

# All records merged into one HTML file (alternative)
python lido2html.py records.xml -o html_output/ --single-file

# Read from stdin
cat records.xml | python lido2html.py - -o html_output/
```

### Mode B — directory → directory

Scans recursively for `*lido.xml` files and mirrors the sub-directory
structure in the output.

```bash
# Default pattern (*lido.xml), 4 parallel workers
python lido2html.py /data/lido/ -o /data/html/

# Custom glob pattern
python lido2html.py /data/lido/ -o /data/html/ --pattern "*.xml"

# One output HTML per input XML (multi-record files merged per file)
python lido2html.py /data/lido/ -o /data/html/ --single-file

# Single-threaded with verbose logging
python lido2html.py /data/lido/ -o /data/html/ --workers 1 --verbose
```

Directory structure is mirrored:

```
input/                           output/
├── coins/                       ├── coins/
│   └── roman_lido.xml    →     │   └── record_xyz.html
├── herbarium/                   ├── herbarium/
│   └── plants_lido.xml   →     │   └── record_abc.html
└── zoology/                     └── zoology/
    └── specimens_lido.xml →         └── record_def.html
```

### Mode C — directory → single HTML file

When the input is a directory and the output path ends with `.html`,
all records from all files are merged into one self-contained HTML file.
If the output exceeds the chunk size limit it is automatically split into
numbered files (e.g. `out1.html`, `out2.html`, …).

```bash
python lido2html.py /data/lido/ -o all_records.html

# Custom pattern, more workers
python lido2html.py /data/lido/ -o museum.html --pattern "*.xml" --workers 8

# Smaller chunk size
python lido2html.py /data/lido/ -o museum.html --chunk-size 64
```

Records are grouped by source file and appear in stable alphabetical order.

### All options

| Flag | Default | Description |
|---|---|---|
| `input` | *(required)* | File, directory, or `-` for stdin |
| `-o`, `--output` | `html_output` | Output path (file or directory) |
| `--pattern` | `*lido.xml` | Glob pattern for directory scan |
| `--single-file` | `False` | Merge all records per input file into one HTML |
| `--chunk-size` | `256` | Maximum output file size in MB before splitting |
| `--workers` | `4` | Parallel threads for directory mode |
| `-v`, `--verbose` | `False` | Enable DEBUG logging (shows parse warnings) |

### Mode selection summary

| Input | `-o` value | Result |
|---|---|---|
| `file.xml` | `out_dir/` | one `.html` per record |
| `file.xml` | `out.html` | one combined `.html` |
| `file.xml` + `--single-file` | `out_dir/` | one combined `.html` in dir |
| `dir/` | `out_dir/` | mirrored directory structure |
| `dir/` + `--single-file` | `out_dir/` | one `.html` per input XML |
| `dir/` | `out.html` | all records in one file (chunked if needed) |

## Supported Input Formats

| Format | Example |
|---|---|
| Single `<lido:lido>` XML file | `record.xml` |
| Multiple records separated by `---` | `batch.txt` |
| OAI-PMH wrapped collections | `oai_response.xml` |
| Directory of `*lido.xml` files | `/data/lido/` |

GML coordinates are handled in both namespace styles:

- **Style A** (prefixed): `<gml:Point><gml:pos>…</gml:pos></gml:Point>`
- **Style B** (default namespace): `<Point xmlns="…"><pos>…</pos></Point>`


## Data source

The data can be fetched either from the OAI interface or from a
[Docker Image](https://gitlab.gwdg.de/forumwissengoe/sammlungsportal-oai/container_registry/3115).

## Known limitations

- LIDO v1.0 profile (v1.1 not tested)
- Multi-language fields: English term preferred, falls back to first term found
- GML: `gml:Point` only — polygons and line strings not supported
- Images are referenced by URL, not downloaded
- `lido:titleSet` entries with identical sort orders are returned in
  document order
- `recordInfoSet` type disambiguation relies on the URI suffix
  `lido00470` / `lido00471`; records using other URI patterns will
  fall back to a generic created/modified assignment
