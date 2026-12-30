# Synthetic test library

KoalaSift is developed and tested only with this synthetic, reproducible library.
It contains no private photos and no personal data: every picture is composed from fixed
seeds; the only photographic material are a few public-domain NASA pictures (five
astronaut portraits for the faces, twelve landscape/wildlife photos as backgrounds) that
are downloaded at generation time with pinned URLs and SHA-256 checks (see
[Face sources](#face-sources-and-licences) and [Background photos](#background-photos)).
No binary image is stored in the repository.

## Generate

Run the generator inside the KoalaSift image (Pillow, pillow-heif, numpy, OpenCV and FFmpeg
are there; nothing has to be installed on the host). Without `ffmpeg` on the path the videos
are skipped (with a note on stderr):

```sh
mkdir -p data/synth
docker run --rm --user "$(id -u):$(id -g)" --entrypoint python \
    -v "$PWD/tests:/tests:ro" -v "$PWD/data/synth:/out" \
    koalasift:local /tests/fixtures/generate.py /out/root --meta /out --cache /out/cache
```

Options:

| option | meaning |
|---|---|
| `<out_dir>` | output folder, must be empty or missing (the generator never overwrites) |
| `--layout nextcloud` (default) | everything below `<out_dir>/testuser/files/` (Nextcloud user layout) |
| `--layout folder` | everything directly below `<out_dir>` (plain folder mode) |
| `--names de` (default) / `--names en` | language of folder and file names and of the texts painted into pictures. `de` is what the e2e tests use (byte-identical output); `en` is for the public README screenshots: `Fotos/Handy` → `Photos/Phone`, `Fotos/Kaputt` → `Photos/Broken`, `Sicherung/Handy Kopie` → `Backup/Phone copy`, `Bilder` → `Pictures`, `Regression/Ersatz`/`Heil` → `Replacements`/`Healthy`, `Unsicher Test/Kopie` → `Unsure test/Copy`, `WhatsApp Test` → `WhatsApp test`, `Foto …`/`Spruch …`/`Hintergrund …` → `Photo …`/`Quote …`/`Background …` etc. Paths in `manifest.json`/`regression.json` follow the names (the `note` texts in `regression.json` stay German, the tests select by them); `manifest.json` has the folder mapping in `dirs` |
| `--meta DIR` | where `regression.json` and `manifest.json` are written (default `<out_dir>`) |
| `--cache DIR` | download cache for the face sources (default `<out_dir>/../fixture-cache`) |

The output is the same for every run (fixed seeds; byte-identical as long as Pillow and
libjpeg do not change). Videos are encoded with libx264 (one thread, bit-exact flags), so they are byte-identical, too.
It takes about 1.5 minutes and about 130 MB (plus about 16 MB of downloads in the cache).

The e2e tests expect the library at `data/synth/root` (mounted as the test instance's
library) and the regression list at `data/synth/regression.json` (`KS_REGRESSION`). The files
must belong to the library owner of the test instance
(e.g. `sudo chown -R 33:0 data/synth/root` for a Nextcloud data folder).

## Check

`check_library.py` analyses a generated library with KoalaSift's own code (scan
analysis, integrity verdict, replacement similarity, face detection/recognition and
grouping, CLIP classification and the suggestion rules) and compares the result with
`manifest.json`. It needs the models (`buffalo_l/`, `clip/`) as KoalaSift keeps them in
`data/models`:

```sh
docker run --rm --user "$(id -u):$(id -g)" --entrypoint python \
    -v "$PWD/tests:/tests:ro" -v "$PWD/data/synth:/out" \
    -v "$PWD/data/models:/models:ro" koalasift:local \
    /tests/fixtures/check_library.py /out/root --meta /out
```

`--no-faces` / `--no-clip` skip the model based parts. Exit code 0 = all checks passed.
Run it after every change of the generator or of the detection code.

## Contents

Paths below `testuser/files/` (layout `nextcloud`):

| folder | files | content |
|---|---:|---|
| `Bilder/Screenshots` | 30 | phone (1080×2340) and desktop (1920×1080) screenshots, PNG and some JPEG, names `Screenshot_YYYYMMDD-HHMMSS.png` / `Screenshot YYYY-MM-DD HHMMSS.png` |
| `Fotos/Handy` | 40 + 1 | phone photos with EXIF (make/model, date, GPS), 4:3, 16:9 and portrait; one HEIC; three burst series (1 s apart, slightly moved); a live photo (`.jpg` + short `.MOV`); selfies and group pictures; one really broken original (bit rot, decode error) |
| `Fotos/Kaputt` | 6 | broken variants of healthy copies in `Sicherung/Handy Kopie`: truncated (2), mid-grey area, repeated last row (stripes), zero padded (2) |
| `Fotos/Event` | 60 | camera photos of one evening (3:2, a few portrait), 1–4 persons each; 4 broken: end marker missing, bit rot (corrupt data), truncated, header destroyed (undecodable) |
| `Sicherung/Handy Kopie` | 40 | byte copies of `Fotos/Handy` (exact duplicates) |
| `Sicherung/OneDrive Event` | 150 | 60 smaller re-encoded copies of `Fotos/Event` (similar duplicates, same names), 22 byte copies of the healthy originals named `DSC_xxxx (1).JPG` (incl. the 4 broken ones: their replacements; three of them are only matchable by bytes because KoalaSift sees too little intact image), 68 more pictures of the evening |
| `Sicherung/Dropbox` | 87 | 13 camera uploads `Foto YYYY-MM-DD HH.MM.SS.jpg` incl. 4 very dark night photos; 62 WhatsApp images `IMG-YYYYMMDD-WA####.jpg` (no EXIF, 1600 px, quality 70: people, landscapes, quote pictures, text posts); 6 `FB_IMG_<13 digits>.jpg`; a WebP; single-colour graphics (PNG/JPEG) and a simple logo graphic; `VID-20220514-WA0001.mp4`: a smaller (224×168), more compressed copy of `Fotos/Videos/VID_20220514_101530.mp4` without metadata (similar video duplicate, date from the name, WhatsApp hint) |
| `Regression/Kaputt` | 4 | broken WhatsApp copies with a replacement (2), one without a real replacement (only a look-alike), and the healthy look-alike itself |
| `Regression/Ersatz` | 3 | the two camera originals (replacements) and a series shot that must not be chosen |
| `Regression/Heil` | 15 | healthy pictures a naive grey-area rule would flag: quote pictures (4), meme, text post screenshots (3), whiteboards (2), handwritten notes, a document, a bottle photo, a very dark photo, a JPEG with a vendor trailer after the end marker (Samsung "SEFT" style) |
| `Unsicher Test/Original`, `/Kopie` | 1 + 1 | a broken original whose only candidate (same name and time) is a different picture ("unsure" replacement), same recipe as `tests/e2e_v46.py` |
| `Fotos/Videos` | 6 | tiny H.264 MP4 clips (10 fps, 320×240, painted pans over the background photos): three normal clips with `creation_time` (6, 5 and 4 s; the 4 s one has a 90° rotation tag, i.e. 240×320 when shown), a very short 2 s clip, `Screen Recording YYYY-MM-DD at HH.MM.SS.mp4` (240×520, phone format, scrolling screenshots), and a clip cut off after 40 % (broken: decoding errors at the end) |
| `Sicherung/Videos` | 1 | byte copy of `Fotos/Videos/VID_20220812_174205.mp4` (exact video duplicate) |
| `WhatsApp Test` | 4 | WhatsApp cluster fixtures: quote picture as `WhatsApp Image … .jpeg`, cropped text post as `IMG-…-WA0001.jpg`, a quote picture detectable only by the folder name, a screenshot |
| `Reisen/Portugal` | 15 | Organize fixtures (only `tests/e2e_organize.py` selects `Reisen`): a trip with phone EXIF and GPS, 8 photos in Lisbon from 2023-05-12 10:00 and 7 in Porto from 2023-05-15 11:00, two of each with persons (two events with place names) |
| `Reisen/Portugal/Kamera` | 1 | another picture with the same file name as Lisbon #3 (name conflict in the folder structure) |
| `Reisen/WhatsApp` | 4 | undated WhatsApp-like copies without EXIF: `IMG-<date>-WA0001.jpg` (Lisbon #2), `IMG-<date>-WA0002.jpg` (Porto #3), `Urlaubsbild.jpg` (Lisbon #5, no date in the name) and `IMG-20230513-WA0003.jpg`, a night picture that belongs to no event (suggested additions) |
| `Personenvideos` | 2 videos | faces on videos (only `tests/e2e_faces_cv.py` selects it): a person on the poster frame, and a clip where the person appears only after 40 % (later frames are searched) |

In total 460 pictures, 10 videos and the video part of one live photo. Five synthetic "persons" (see below) appear in about
200 pictures with about 450 faces.

### regression.json

Same schema as before: a list of

```json
{"path": "testuser/files/Regression/Kaputt/IMG-20170412-WA0003.jpg",
 "expect": "certain_with | certain_without | ok",
 "replacement": "<file name of the expected replacement> | null",
 "note": "WhatsApp abgeschnitten",
 "kind": "broken | meme | document | photo | dark"}
```

`note` values used by the tests: `Spruchbild`, `Meme`, `Textpost`, `Whiteboard`,
`Notizzettel`, `Dokument`, `Flasche`, `Dunkles Foto`, `Serienbild, darf nicht als Ersatz
gewählt werden`, … `kind` is new and lets tests select cases without depending on
the wording of the notes.

### manifest.json

`{"layout", "prefix", "files": {<path>: {...}}}` with, per file: `expect`
(`ok` | `certain` | `companion`), `kinds` (allowed integrity verdicts for broken files),
`kind` (what the picture is), `dupe_of`, `similar_to`, `replacement` /
`replacement_in`, `not_replacement`, `faces` (`[{person, box}]`, box normalised),
`category` (expected suggestion category), `wa_sub` (expected WhatsApp group).

## Face sources and licences

The faces are official NASA astronaut portraits. Works of NASA (an agency of the US
federal government) are in the **public domain** in the United States
(17 U.S.C. § 105; NASA media usage guidelines). They are used here only as test material
for face detection and grouping; NASA does not endorse KoalaSift, and the NASA logo or
insignia visible on suits are not used for any other purpose. The files are downloaded
at generation time from the pinned URLs and verified with SHA-256; nothing is
redistributed in this repository.

| person id | portrait | source (pinned URL) | SHA-256 | licence |
|---|---|---|---|---|
| p1 | Eileen Collins, NASA portrait (scikit-image test image "astronaut") | https://raw.githubusercontent.com/scikit-image/scikit-image/v0.24.0/skimage/data/astronaut.png | `88431cd9…cb5` | public domain (NASA; listed as such in scikit-image's data README) |
| p2 | Chris Hadfield, NASA JSC portrait 2011 | https://upload.wikimedia.org/wikipedia/commons/0/0c/Chris_Hadfield_2011.jpg ([file page](https://commons.wikimedia.org/wiki/File:Chris_Hadfield_2011.jpg)) | `4da103b6…cb5` | public domain (NASA) |
| p3 | Ellen Ochoa, NASA portrait | https://upload.wikimedia.org/wikipedia/commons/e/e8/Ellen_Ochoa.jpg ([file page](https://commons.wikimedia.org/wiki/File:Ellen_Ochoa.jpg)) | `fad48e8e…928` | public domain (NASA) |
| p4 | Mae Jemison, NASA portrait | https://upload.wikimedia.org/wikipedia/commons/5/55/Mae_Carol_Jemison.jpg ([file page](https://commons.wikimedia.org/wiki/File:Mae_Carol_Jemison.jpg)) | `7f9c8203…776` | public domain (NASA) |
| p5 | Sally Ride, NASA portrait 1984 | https://upload.wikimedia.org/wikipedia/commons/0/0c/Sally_Ride_%281984%29.jpg ([file page](https://commons.wikimedia.org/wiki/File:Sally_Ride_(1984).jpg)) | `ea25b741…cef` | public domain (NASA) |

The full hashes are in `generate.py` (`FACES`). If a download fails or a hash does not
match, the generator stops. Wikimedia requires a descriptive User-Agent; the generator
sends one. Copy the files into the `--cache` folder by hand to generate offline.

### Background photos

Painted landscapes were taken for screenshots or clip art by CLIP, which made the
suggestion tests meaningless. All "photos" are therefore random crops (flipped,
colour-shifted, with sensor noise) of twelve public-domain photos from the NASA Image and
Video Library (Kennedy Space Center "Creative Photography" series: beaches, sky, fog,
wildlife; no people). The 1920 px derivatives are downloaded from
`https://images-assets.nasa.gov/image/<id>/<id>~large.jpg` and checked against the
SHA-256 in `generate.py` (`PHOTOS`). Licence: public domain, NASA media usage guidelines
(<https://www.nasa.gov/nasa-brand-center/images-and-media/>); the NASA logo visible on
the Vehicle Assembly Building in some pictures is not used to suggest any endorsement.

| name | NASA id | content |
|---|---|---|
| pines | KSC-20160325-PH-JBS02_0001 | pine branches against the sky (portrait) |
| dusk | KSC-20190302-PH_JBS01_0011 | dusk over the coast (night pool) |
| sunrise | KSC-20200715-PH-JBS01_0016 | sunrise behind dune grass |
| clouds | KSC-20200725-PH-JBS01_0003 | clouds over the Vehicle Assembly Building |
| storm | KSC-20200728-PH-JBS02_0002 | storm front over the Vehicle Assembly Building |
| lighthouse | KSC-20201013-PH-JBS02_0006 | Cape Canaveral lighthouse at sunrise (portrait) |
| seaside | KSC-20201028-PH-JBS02_0011 | sunrise at the beach |
| egret | KSC-20210108-PH-JBS01_0032 | egret in a meadow |
| coyote | KSC-20210204-PH-FMX01_0019 | coyote on a road side |
| fog | KSC-20210315-PH-JBS01_0013 | fog over the water |
| crane | KSC-20210324-PH-JBS02_0012 | sandhill crane on a parking lot (portrait) |
| nightsky | KSC-20240130-PH-GEB02_0001 | night sky at the beach (night pool) |

Everything else (rooms, walls, texts, screenshots, documents, the bottle) is generated
by `generate.py`; the texts on quote pictures and posts were written for this purpose.
GPS positions are random points on the open Atlantic. Camera make/model are fictitious
(`KoalaSift Synth Phone 7`, `KoalaSift Synth Camera X2`).

Fonts: Pillow's built-in default font (`ImageFont.load_default(size)`, Aileron Regular
as bundled with Pillow), no font file is needed.
