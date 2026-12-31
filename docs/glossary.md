# Glossary / Glossar

KoalaSift uses these terms in the user interface, the documentation and the code comments.
Use exactly these words; do not introduce synonyms. Left: English, right: German.

KoalaSift verwendet diese Begriffe in Oberfläche, Doku und Kommentaren. Bitte genau diese
Wörter verwenden, keine Synonyme. Links Englisch, rechts Deutsch.

## Areas and steps / Bereiche und Schritte

| English | Deutsch | Meaning |
|---|---|---|
| Overview | Übersicht | Start page with the workflow and numbers |
| Folders | Ordner | Folder tree, selection, sources |
| Source | Quelle | A picture folder or drive KoalaSift works on |
| Scan folders (list) | Ordner einlesen | Fast listing of the folder tree (no image analysis) |
| Scan | Scan | Analysis of the images in the selected folders |
| Broken images | Kaputte Bilder | Images with damaged data |
| Duplicates | Dubletten | Exact and similar copies |
| People | Personen | Face groups |
| Face model | Gesichtsmodell | OpenCV (YuNet + SFace, default) or InsightFace (buffalo_l) |
| Suggestions | Vorschläge | Images the AI proposes to remove (memes, screenshots, …) |
| Review mode | Durchklicken | Going through images one by one with the keyboard |
| Review basket | Sammelkorb | Collected decisions before they are applied |
| To remove | Wird entfernt | Basket column: will be moved to the cleanup folder |
| Keep (basket column) | Bleibt | Basket column: stays where it is |
| Clean up (source mode) | Aufräumen | Removed pictures move into the source's cleanup folder |
| Preserve archive (source mode) | Archiv bewahren | Nothing in the source is moved, removed or deleted; only replacing a broken picture is allowed |
| Include / Skip | Übernehmen / Nicht übernehmen | Decision for pictures of an archive source (for the curated library) |
| Curated library | Auswahl-Bibliothek | Destination folder with verified copies of the pictures worth keeping from the archive sources, in a new folder structure |
| Main person | Hauptperson | Person whose folder gets pictures that show several people |
| Restore missing | Fehlende wiederherstellen | Copy library pictures again that were deleted there (list first) |
| Preview (library) | Vorschau | Dry run of a sync: number, size, free space, example structure |
| Same content (videos) | Inhaltsgleich | Video with the same frame fingerprint but a different file (re-encoded, scaled, rotated) |
| Keep / Kept | Behalten | Mark that protects an image from ever being suggested for removal |
| Reviewed | Gesichtet | Already decided in review mode |
| Cleanup | Aufräumen | Step 1 / page with the cleanup folder contents |
| Cleanup folder | Aufräum-Ordner | `_KoalaSift-Cleanup` in each source |
| Delete permanently | Endgültig löschen | Emptying the cleanup folder |
| Videos | Videos | Page with all videos: filters, playback, review basket |
| Organize | Einsortieren | Step 2 (events, albums, folder structure) |
| Event | Ereignis | Pictures taken close together (time gap, GPS jump), with place, scene and persons |
| Album | Album | Virtual list of pictures (by content); nothing is moved |
| Folder structure | Ordnerstruktur | Moving the pictures of each event into folders from a template |
| Suggested additions | Vorgeschlagene Bilder | Undated pictures that probably belong to an event (with confidence) |
| Without date / undated | Ohne Datum | Picture without a capture date in its metadata |
| Template | Vorlage | Folder pattern such as `{year}/{date} {event}` |
| Base folder | Basisordner | Folder of the target source below which the structure is created |
| Coming soon | Demnächst | Planned parts (e.g. album export) |
| More | Weitere | Navigation section after the two steps (videos) |
| Log | Protokoll | Action log |
| Settings | Einstellungen | |

## Actions and states / Aktionen und Zustände

| English | Deutsch | Meaning |
|---|---|---|
| Remove (move to cleanup) | Aussortieren | Move to the cleanup folder (never deleted directly) |
| Replace | Ersetzen | Replace a broken image with an intact copy |
| Restore | Zurückholen / Wiederherstellen | Move back from the cleanup folder |
| Undo | Rückgängig | |
| Dry run | Probelauf | Actions are only simulated |
| Role | Rolle | Original / Backup / Excluded for folders |
| Original | Original | Folder with the main copies |
| Backup | Sicherung | Folder with copies of other folders |
| Excluded | Ausgeschlossen | Not scanned |
| Read-only | Schreibgeschützt | Source without write permission |
| Offline | Offline / nicht erreichbar | Source not mounted |
| Series | Serie | Burst / similar shots taken in a row |
| Best image | Bestes Bild | Suggested image to keep in a group |
| Suspect | Verdächtig | Probably broken, not certain |
| Live Photo | Live Photo | Image plus short video (.MOV); the video belongs to the image and is not a separate video |
| Poster frame | Vorschaubild (Video) | Still frame of a video used for thumbnails, duplicates, faces and classification |
| Screen recording | Bildschirmaufnahme | Video recorded from a phone or computer screen |
| Very short video | Sehr kurzes Video | Video shorter than 3 seconds |

## File system / Dateisystem

- The cleanup folder on disk is named `_KoalaSift-Cleanup` in every language. Older
  installations used `_Aufräumen`; KoalaSift still recognises that name.
- Der Aufräum-Ordner heißt in jeder Sprache `_KoalaSift-Cleanup`. Ältere Installationen
  nutzten `_Aufräumen`; dieser Name wird weiter erkannt.
