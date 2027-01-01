# Third-party notices

KoalaSift (AGPL-3.0-or-later, see [LICENSE](LICENSE)) uses the third-party components listed
below. They keep their own licenses; their copyright notices and license texts are included in
the respective packages (in the image under `/usr/local/lib/python3.12/site-packages/*/` and
`/usr/share/doc/`). All of them are compatible with distribution under the AGPL-3.0-or-later.

This list was generated for KoalaSift 0.8.2 from the installed packages (`pip-licenses`,
`license-checker`). Versions are the ones in the official image at release time.

## AI models (not included, optional download)

The models are **not** part of the repository or the image. KoalaSift downloads them only when
the user starts the corresponding feature, into `/data/models`.

| Feature | Model | Source | License |
|---|---|---|---|
| Suggestions | CLIP ViT-B/32 (OpenAI), quantized ONNX export | [Xenova/clip-vit-base-patch32](https://huggingface.co/Xenova/clip-vit-base-patch32) | MIT |
| People (default) | YuNet face detection (`face_detection_yunet_2023mar.onnx`) and SFace face recognition (`face_recognition_sface_2021dec.onnx`) | [OpenCV Zoo](https://github.com/opencv/opencv_zoo) (pinned commits, sha256 checked) | YuNet: MIT (Copyright (c) 2020 Shiqi Yu); SFace: Apache-2.0 |
| People (alternative) | InsightFace *buffalo_l* (`det_10g.onnx`, `w600k_r50.onnx`) | [InsightFace release v0.7](https://github.com/deepinsight/insightface/releases/tag/v0.7) | **Non-commercial research use only** (InsightFace model license); the InsightFace code is MIT |

The InsightFace models may not be used commercially without a license from InsightFace.
KoalaSift uses the OpenCV models by default and shows this notice before the first InsightFace
download. KoalaSift works fully without them.

## Data (not included, optional download)

| Feature | Data | Source | License |
|---|---|---|---|
| Place names of events | GeoNames *cities15000* (cities with more than 15,000 inhabitants), converted to `/data/models/geonames/cities15000.npz` | [download.geonames.org/export/dump](https://download.geonames.org/export/dump/) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), © GeoNames ([geonames.org](https://www.geonames.org/)) |

The city list is downloaded only when the user presses the button on the **Events** page.

## System components in the image

| Component | License |
|---|---|
| Debian 12 "bookworm" base system (`python:3.12-slim-bookworm`) | various free licenses, see `/usr/share/doc/*/copyright` |
| Python 3.12 | PSF-2.0 |
| ExifTool (`libimage-exiftool-perl`) | Artistic-1.0-Perl OR GPL-1.0-or-later |
| OpenSSH client (`openssh-client`) | BSD-style |
| FFmpeg (`ffmpeg`, Debian package; video metadata, frames and previews) | LGPL-2.1-or-later / GPL-2.0-or-later (Debian build) |
| Tesseract OCR (`tesseract-ocr`, Leptonica; keyword check for sensitive pictures) | Apache-2.0 (Tesseract), BSD-2-Clause (Leptonica) |
| Tesseract language data (`tesseract-ocr-deu`, `tesseract-ocr-eng`) | Apache-2.0 |

## Python packages (incl. dependencies)

| Package | Version | License | Project |
|---|---|---|---|
| annotated-doc | 0.0.7 | MIT | https://github.com/fastapi/annotated-doc |
| annotated-types | 0.9.0 | MIT | https://github.com/annotated-types/annotated-types |
| anyio | 4.17.0 | MIT | https://anyio.readthedocs.io/en/stable/versionhistory.html |
| argon2-cffi | 25.1.0 | MIT | https://github.com/hynek/argon2-cffi/blob/main/CHANGELOG.md |
| argon2-cffi-bindings | 26.2.0 | MIT | https://github.com/hynek/argon2-cffi-bindings/blob/main/CHANGELOG.md |
| cffi | 2.1.1 | MIT-0 | https://cffi.readthedocs.io/en/latest/whatsnew.html |
| click | 8.5.1 | BSD-3-Clause | https://github.com/pallets/click/ |
| fastapi | 0.170.6 | MIT | https://github.com/fastapi/fastapi |
| filelock | 4.7.0 | MIT | https://github.com/tox-dev/filelock |
| flatbuffers | 26.12.11 | Apache-2.0 | https://google.github.io/flatbuffers/ |
| fsspec | 2026.9.0 | BSD-3-Clause | https://github.com/fsspec/filesystem_spec |
| h11 | 0.16.0 | MIT | https://github.com/python-hyper/h11 |
| hf-xet | 1.8.2 | Apache-2.0 | https://github.com/huggingface/xet-core |
| httpcore2 | 2.18.4 | BSD-3-Clause | https://github.com/pydantic/httpx2 |
| httpx2 | 2.18.4 | BSD-3-Clause AND MIT | https://github.com/pydantic/httpx2 |
| huggingface_hub | 2.9.0 | Apache-2.0 | https://github.com/huggingface/huggingface_hub |
| idna | 3.22 | BSD-3-Clause | https://github.com/kjd/idna |
| itsdangerous | 2.2.0 | BSD-3-Clause | https://github.com/pallets/itsdangerous/ |
| numpy | 2.6.0 | BSD-3-Clause AND 0BSD AND MIT AND CC0-1.0 | https://numpy.org |
| onnxruntime | 1.32.0 | MIT | https://onnxruntime.ai |
| opencv-python-headless | 4.14.0.94 | Apache-2.0 | https://github.com/opencv/opencv-python |
| opentelemetry-api | 1.46.2 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python/tree/main/opentelemetry-api |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging |
| pillow | 12.3.0 | MIT-CMU | https://python-pillow.github.io |
| pillow_heif | 1.8.1 | BSD-3-Clause; binary wheel bundles libheif, libde265 (LGPL-3.0) and x265 (GPL-2.0-or-later) | https://github.com/bigcat88/pillow_heif |
| protobuf | 7.37.1 | BSD-3-Clause | https://developers.google.com/protocol-buffers/ |
| pycparser | 3.12 | BSD-3-Clause | https://github.com/eliben/pycparser |
| pydantic | 2.14.4 | MIT | https://github.com/pydantic/pydantic |
| pydantic_core | 2.50.5 | MIT | https://github.com/pydantic |
| PyYAML | 6.0.5 | MIT | https://pyyaml.org/ |
| starlette | 1.11.2 | BSD-3-Clause | https://github.com/Kludex/starlette |
| tokenizers | 0.23.3 | Apache-2.0 | https://github.com/huggingface/tokenizers |
| tqdm | 4.70.2 | MPL-2.0 AND MIT | https://tqdm.github.io |
| truststore | 0.10.5 | MIT | https://github.com/sethmlarson/truststore |
| typing-inspection | 0.4.5 | MIT | https://github.com/pydantic/typing-inspection |
| typing_extensions | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions |
| uvicorn | 0.58.0 | BSD-3-Clause | https://uvicorn.dev/ |

## Web interface (JavaScript)

Bundled into the web interface delivered to the browser:

| Package | Version | License | Project |
|---|---|---|---|
| @fontsource/inter | 5.3.2 | OFL-1.1 | https://github.com/fontsource/font-files |
| devalue | 6.0.4 | MIT | https://github.com/sveltejs/devalue |
| esm-env | 1.2.2 | MIT | https://github.com/benmccann/esm-env |
| leaflet | 1.9.4 | BSD-2-Clause | https://github.com/Leaflet/Leaflet |
| leaflet.markercluster | 1.5.3 | MIT | https://github.com/Leaflet/Leaflet.markercluster |
| svelte | 5.63.0 | MIT | https://github.com/sveltejs/svelte |

Leaflet is loaded only on the map page. Map tiles are not part of KoalaSift: with the default
provider they come from OpenStreetMap (map data © OpenStreetMap contributors, ODbL), loaded through
the KoalaSift server only after the map has been switched on.

The Inter font (`@fontsource/inter`) is licensed under the SIL Open Font License 1.1. The icons in
the interface are inline SVG paths in the style of Google's Material Icons (Apache-2.0).

Build tools (used only to build the web interface, not shipped):

| Package | Version | License | Project |
|---|---|---|---|
| @esbuild/linux-x64 | 0.25.12 | MIT | https://github.com/evanw/esbuild |
| @jridgewell/gen-mapping | 0.3.13 | MIT | https://github.com/jridgewell/sourcemaps |
| @jridgewell/remapping | 2.3.5 | MIT | https://github.com/jridgewell/sourcemaps |
| @jridgewell/resolve-uri | 3.1.3 | MIT | https://github.com/jridgewell/resolve-uri |
| @jridgewell/sourcemap-codec | 1.6.0 | MIT | https://github.com/jridgewell/sourcemaps |
| @jridgewell/trace-mapping | 0.3.31 | MIT | https://github.com/jridgewell/sourcemaps |
| @rollup/rollup-linux-x64-gnu | 4.71.1 | MIT | https://github.com/rollup/rollup |
| @rollup/rollup-linux-x64-musl | 4.71.1 | MIT | https://github.com/rollup/rollup |
| @sveltejs/acorn-typescript | 1.0.13 | MIT | https://github.com/sveltejs/acorn-typescript |
| @sveltejs/vite-plugin-svelte-inspector | 4.0.1 | MIT | https://github.com/sveltejs/vite-plugin-svelte |
| @sveltejs/vite-plugin-svelte | 5.1.1 | MIT | https://github.com/sveltejs/vite-plugin-svelte |
| @types/estree | 1.0.11 | MIT | https://github.com/DefinitelyTyped/DefinitelyTyped |
| acorn | 8.19.2 | MIT | https://github.com/acornjs/acorn |
| aria-query | 5.3.1 | Apache-2.0 | https://github.com/A11yance/aria-query |
| axobject-query | 4.1.0 | Apache-2.0 | https://github.com/A11yance/axobject-query |
| debug | 4.4.3 | MIT | https://github.com/debug-js/debug |
| deepmerge | 4.3.1 | MIT | https://github.com/TehShrike/deepmerge |
| esbuild | 0.25.12 | MIT | https://github.com/evanw/esbuild |
| esrap | 2.4.2 | MIT | https://github.com/sveltejs/esrap |
| fdir | 6.5.0 | MIT | https://github.com/thecodrr/fdir |
| is-reference | 3.0.3 | MIT | https://github.com/Rich-Harris/is-reference |
| kleur | 4.1.5 | MIT | https://github.com/lukeed/kleur |
| locate-character | 3.0.0 | MIT | https://gitlab.com/Rich-Harris/locate-character |
| magic-string | 0.30.21 | MIT | https://github.com/Rich-Harris/magic-string |
| ms | 2.1.3 | MIT | https://github.com/vercel/ms |
| nanoid | 3.3.20 | MIT | https://github.com/ai/nanoid |
| picocolors | 1.1.1 | ISC | https://github.com/alexeyraspopov/picocolors |
| picomatch | 4.0.7 | MIT | https://github.com/micromatch/picomatch |
| postcss | 8.5.35 | MIT | https://github.com/postcss/postcss |
| rollup | 4.71.1 | MIT | https://github.com/rollup/rollup |
| source-map-js | 1.3.0 | BSD-3-Clause | https://github.com/7rulnik/source-map-js |
| tinyglobby | 0.2.17 | MIT | https://github.com/SuperchupuDev/tinyglobby |
| vite | 6.4.6 | MIT | https://github.com/vitejs/vite |
| vitefu | 1.1.4 | MIT | https://github.com/svitejs/vitefu |
| zimmerframe | 1.1.5 | MIT | https://github.com/sveltejs/zimmerframe |
