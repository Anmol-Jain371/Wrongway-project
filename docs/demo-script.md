# WRONGWAY — 3-minute demo script

**Target length:** 2:52–2:58 (hard ceiling 3:00)
**Resolution:** 1920×1080, 30 fps. Record the browser at 100% zoom, window 1440 px wide.
**Voice:** one narrator, plain sentences, no hype. Sound like an engineer describing work.

---

## Before you hit record

Do these in order. Each one removes a way the recording can fail.

1. `py -m app.seed --reset` — restores the 20 labelled sample reports.
2. Start the server: `py -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
3. Open Chrome (not Firefox — no Web Speech API there) at `http://127.0.0.1:8000`.
4. Chrome → Settings → Privacy → Site settings → Microphone → allow `127.0.0.1`. Then **say one
   sentence into the mic** and check the level meter moves, before recording. A silent mic is the
   single most common way this video dies at 1:10.
5. Close every other tab, mute notifications, hide the bookmarks bar (`Ctrl+Shift+B`).
6. Have the typed transcript ready in a text file, so the "speech failed" fallback is 2 seconds of
   pasting, not a live recovery.
7. Record in one take if you can. A second take is fine; a jump cut mid-sentence is not.

**Language on camera:** English. Kannada/Hindi remain in the language selector and are shown, not
demonstrated — the recognition quality depends on the browser and you should not stake the demo on it.

---

## Shot-by-shot

### 0:00 – 0:14 · Cold open (overview page, no cursor movement)

**On screen:** the home page, hero photo, masthead. Do not scroll yet.

**Say:**
> "A rider on Old Airport Road sees a car coming the wrong way down a one-way stretch. They can't
> type, and they can't stop. So nothing gets recorded — and the road keeps its reputation for
> accidents instead of a record of where they happen. WRONGWAY is a voice-first way to report that
> moment in about forty seconds."

---

### 0:14 – 0:26 · The overview (slow scroll to the figures strip)

**On screen:** scroll once, about 400 px, so the four figures and the hotspot rows come into frame.

**Say:**
> "This is the live state of the reports in the database. Nothing on this page is simulated — every
> number comes from stored rows, and the twenty seeded ones are labelled as sample wherever they
> appear."

---

### 0:26 – 1:08 · The report flow — the core of the product

**On screen:** click **Report an incident**. Language stays English. Press the microphone.

**Say (while the mic is open, then pause to actually speak):**
> "One tap opens the microphone. I'm going to describe what I saw the way a rider would say it."

**Speak into the mic, clearly, at normal pace:**
> "Two bikes came from the wrong side near Marathahalli Bridge, around eight in the evening."

**On screen:** stop the mic. Let the transcript land in the box, then let the extracted fields fill.

**Say:**
> "The transcript is a draft, not the report. A rule-based extractor has read it for a category, the
> vehicles and a place — and it says rule-based, because it is keyword matching, not a language model
> pretending to understand."

**On screen:** correct one field on camera — change the vehicle count or tap the category chip — to prove the fields are editable.

**Say:**
> "Every field is editable. If it misread me, I fix it here, before anything is saved."

---

### 1:08 – 1:22 · Submit and the receipt

**On screen:** confirm the pin (or "use my location"), press Submit. The confirmation card with the
public ID appears.

**Say:**
> "Submitted. It gets a public ID in the form W-W, date, four characters, and a status of
> unverified. It's a claim by a citizen, and it says so — this is not an official incident record."

---

### 1:22 – 1:56 · The dashboard

**On screen:** go to **Traffic intelligence**. Let the map settle. Click one hotspot in the side panel.

**Say:**
> "Every marker here is a stored row. Reports cluster with a small D-B-SCAN over haversine distance —
> a hundred and fifty metre radius, at least two reports to form a cluster. No machine learning, no
> black box: the parameters are in the code and printed on the screen that uses them."

**On screen:** drag the hour slider so the map dims.

**Say:**
> "The hour lens dims everything outside a three-hour window, so an evening pattern doesn't get
> confused with a morning one. Times are stored in UTC and analysed in IST — an earlier version
> analysed in UTC and filed every 9 p.m. report under the afternoon."

---

### 1:56 – 2:16 · Corroboration, not authority

**On screen:** open one report's detail, press **"I saw this too"**. Count increments. Press it again — it refuses.

**Say:**
> "A single report is one person's word. When an independent citizen confirms the same category, on
> the same stretch, within three hours, with different wording and a different device, it becomes
> corroborated. The device identity is signed by the server, so press it twice, open an incognito
> tab, clear storage — it refuses. One vote per device, twelve an hour."

---

### 2:16 – 2:38 · The civic brief

**On screen:** open **Civic brief** for Marathahalli Bridge, scroll to the table of report IDs.

**Say:**
> "One stretch prints as a document: what was reported, the exact score arithmetic, and a table of
> report IDs with timestamps underneath. Every number here can be recomputed from the rows below it.
> The chain head printed with it is a hash over every saved report, so an edit after the fact shows
> up. That's the point — a ward engineer can file this without trusting me."

---

### 2:38 – 2:56 · Close on the limits

**On screen:** back to the overview, cursor still near the top.

**Say:**
> "It runs on one command, with no accounts, no API keys and no paid services, and 127 tests cover the
> rules. What it isn't: verified incidents, a traffic-authority integration, or a forecast that works
> on a road nobody has reported yet. Hotspots describe where citizens reported — they don't observe
> traffic. Correctness over appearance is the whole design brief."

**End card (2 s, no narration):**
> `WRONGWAY` · github.com/Anmol-Jain371/Wrongway-project · Bengaluru

---

## Spoken-word count

The narration above is about **430 words**. At a measured 150–160 words a minute that is 2:40–2:52,
which leaves room for the pauses where the microphone is listening and where the map settles. If you
run long, cut the IST aside in the dashboard section first — it is the one line the deck already
covers.

## If something breaks on camera

- **Mic blocked or silent:** switch to the typed field, paste the same sentence, carry on. Say
  "the browser isn't giving me speech here, so I'll type it — the typed path is first-class, not a
  fallback screen." Do not re-record unless it happens twice.
- **Extractor gets it wrong:** leave it, correct it on camera, and say so. That is the product
  working, and it is more convincing than a lucky take.
- **Map tiles don't load:** the basemap fails over to OSM automatically; wait three seconds before
  talking over it.
- **Never** show a terminal with a real path containing your name, an API key, or the browser's
  autofill dropdown.
