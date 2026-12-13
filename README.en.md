# massing-render

[![test](https://github.com/t1009/massing-render/actions/workflows/test.yml/badge.svg)](https://github.com/t1009/massing-render/actions/workflows/test.yml)
日本語: [README.md](README.md)

A Python CLI that turns a building's condition file (YAML) into completion-image perspectives by running Blender headless,
plus the tooling an architect needs around it: checking zoning numbers, indexing a project's documents,
reading dimensions from vector drawing PDFs, and reading hand-drawn review marks back from returned images.

Built from scratch on the author's own time, starting from problems they ran into at work,
from a specification they wrote themselves ([docs/spec.md](docs/spec.md)).
All example properties are fictional.

> Work in progress. Stages 1–4a of 6 are done. Next: overlaying the condition file on the drawings.
> Docs, docstrings and test names are in Japanese, the author's working language. This page is an English summary.

| Eye level (roadside store) | Aerial (roadside store) |
| --- | --- |
| ![eye level](docs/images/roadside_store_eye_front.jpg) | ![aerial](docs/images/roadside_store_aerial_se.jpg) |
| **White model (office)** | **Named perspective (office)** |
| ![white model](docs/images/white_office_eye_corner.jpg) | ![named](docs/images/white_office_eye_corner_named.jpg) |
| **Review marks returned by a client** | **`checkback`: marks numbered and mapped to parts** |
| ![annotated](docs/images/white_office_annotated.jpg) | ![numbered](docs/images/white_office_checkback_numbered.jpg) |

`pdf` on a sample elevation (a portrait page with `/Rotate 90`, as CAD exports often are). Blue lines are read from the PDF's
vector coordinates, not from pixels; grey ones are flagged as frames around labels such as "RFL", so they are not mistaken for roof levels.

![pdf zoom](docs/images/white_office_A-21_zoom.jpg)

## Commands

| Command | What it does |
| --- | --- |
| `check` | Validates the YAML (typed, with path and line in errors) and checks site area against the registry, building coverage, floor-area ratio and height limits. Every value carries its source document; values without a source, or marked provisional, are listed for review |
| `render` | Builds the scene outside Blender (geometry, cameras, sun position, entourage) into a `scene.json`, then lets Blender only place things and render. Also renders a per-part ID image and a "named perspective" with part labels |
| `checkback` | Takes a perspective the client drew on (rescaled, JPEG, with margins or a screenshot), aligns it to the original (stretch, or SIFT + partial affine), extracts each mark, and looks up which part is under or inside it from the ID image |
| `compare` | Puts the previous and current versions side by side |
| `intake` | Indexes a folder of project documents (drawings, registry, minutes, photos) into `documents.yaml`, renders pages, lists values to cross-check between documents, and writes a template condition file |
| `pdf` | Zooms into a region of a drawing PDF and lists horizontal, vertical and slanted lines and dimension texts in paper mm and in metres at the drawing's scale. Handles rotated pages, sideways drawings, two scales on one page, frames around labels, dashed lines split into pieces, and hatching (grouped into one row instead of flooding the slanted-line table) |
| `doctor` | Checks Python, packages, Blender, the output folder, network and the asset cache |

## How it was built with Claude Code

The code was written together with Claude Code. The author wrote the spec ([docs/spec.md](docs/spec.md)) and the working
rules ([AGENTS.md](AGENTS.md)), decided the overall design, the libraries and how to split the stages, and reviewed the
results (images, tables, tests) at the end of every stage before moving on. Claude Code wrote the tests, code and
decision records within those rules, and stopped to report after each stage.

The rules that mattered most:

- **Stage by stage.** Propose the overall design first and get it approved. After each stage: tests pass, commit, report, stop.
- **Tests first, with independent answers.** Areas and ratios are checked against hand-calculated tables, never against the code's own output.
- **Reproduce the accident before preventing it.** For example, re-rendering into the same folder must never leave a stale image under a new name or delete the last good render; each case has a test written first.
- **A bug gets a failing test first,** named with its bug ID, and an entry in the [bug ledger](AGENTS.md#バグ台帳) (23 so far).
  BUG-004 is a good example: the PDF reader and the sample-drawing generator made the same kind of wrong assumption about rotated pages,
  the two errors cancelled out, and the numbers were right while the zoomed image showed the wrong place. It was caught by looking at the image.
- **Review before publishing.** A separate agent that had not written the code read it before release. Its 13 findings (BUG-007 to BUG-016, plus output paths, speed and error wording) were each fixed test-first. The hatching and thick-line code added afterwards went through a second review of the same kind (BUG-017 to BUG-023).
- **Write down decisions.** [ADRs](docs/adr/) for design decisions, and [docs/thresholds.md](docs/thresholds.md) for every magic number,
  saying whether it was measured or just chosen.
- **Only say "it works" for what was actually run.** Blender code is verified on a machine with Blender; CI runs the rest.

## Where to look

| What | Where |
| --- | --- |
| Values with sources; mechanically listing unsourced and provisional values | [config/sourced.py](src/massing_render/config/sourced.py), [check/rules.py](src/massing_render/check/rules.py) |
| Geometry kept outside Blender and tested against hand calculations | [geometry/](src/massing_render/geometry/), [tests/test_geometry_measure.py](tests/test_geometry_measure.py) |
| Render-folder accidents reproduced one by one | [render/outputs.py](src/massing_render/render/outputs.py), [tests/test_outputs.py](tests/test_outputs.py) |
| Reading review marks robustly (blur, JPEG, margins, wrong version, cropped image) | [checkback/](src/massing_render/checkback/) ([align.py](src/massing_render/checkback/align.py), [notes.py](src/massing_render/checkback/notes.py)), [tests/test_checkback.py](tests/test_checkback.py) |
| Reading drawing PDFs by vector coordinates; rotated pages, scales, frames, dashed and slanted lines | [pdf/doc.py](src/massing_render/pdf/doc.py), [pdf/read.py](src/massing_render/pdf/read.py), [pdf/lines.py](src/massing_render/pdf/lines.py), [pdf/frames.py](src/massing_render/pdf/frames.py), [tests/test_pdf.py](tests/test_pdf.py) |
| One test through the whole flow: documents → intake → check → render → pdf, checking the document folder is never written to | [tests/test_flow.py](tests/test_flow.py) |

## Quick start

```sh
python -m venv .venv
.venv/Scripts/activate          # Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"

massing-render check examples/roadside_store/site.yaml
massing-render render examples/roadside_store/site.yaml --preview   # needs Blender (tested with 5.3.1)
massing-render pdf examples/white_office/documents/drawings/A-21.pdf --box 60,50,300,200
```

Outputs go to a work folder (`MASSING_RENDER_WORKDIR`, default `~/massing-render-work`), never inside the repository
or the document folder.

## Tests

```sh
pytest              # without Blender; runs on GitHub Actions (Ubuntu and Windows, Python 3.12 and 3.13)
pytest -m blender   # with Blender; run on the author's PC
mypy                # type check of src (also on CI)
```

## Libraries and assets

pydantic, PyYAML, shapely, NumPy, OpenCV, Pillow, pdfplumber, pypdfium2; reportlab for the sample PDFs (dev only).
Textures and sky from [Poly Haven](https://polyhaven.com/) (CC0), downloaded on first render; see [README.md](README.md) for credits.

License: MIT.
