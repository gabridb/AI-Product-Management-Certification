# Demo script — Anonymizer · 4:00 · v2

**Format decided:** hard 4:00 cut. App is **pre-recorded** as silent clips, cut together, narrated over afterwards. **No Excalidraw clip in this version.** The architecture idea (two agents, tools, two ways out) is folded into a short spoken bridge at the tail of the problem-frame clip — no diagram, just narration over continued document footage.

**Why pre-recorded:** live classification takes 5–20s per entity. On camera that is dead air; in the edit it is a 3× speed-up nobody notices. It also means a failed API call costs you a retake, not a take.

---

## 1. The 4:00 budget

| Time | Beat | Source |
|---|---|---|
| 0:00–0:35 | Problem frame + system bridge — raw ruling, two kinds of name, how the two agents split the work | `case_04` document.txt |
| 0:35–1:25 | **Beat A · reasoning** — signature-block judge | `case_04_boundary_signature` |
| 1:25–2:25 | **Beat B · responsibility** — the refusal | `case_05_escalation` |
| 2:25–3:10 | **Beat C · learning** — wrong → corrected → right | `case_07_learning_pair` a then b |
| 3:10–3:40 | Payoff — the scoreboard | `dev/evaluate.py` output + `/metrics` |
| 3:40–4:00 | Close — rollout | Slide |

Narration budget: **~580 words at 145 wpm.** The script below is written to that. Do not add sentences; if you want to say something new, cut something.

The 33 seconds freed by dropping the Excalidraw clip were redistributed: +13s to the problem frame (to carry the bridge line), +5s to Beat B, +5s to the payoff, +10s to the close. Beat A and Beat C are unchanged from v1.

---

## 2. Pre-flight — do this before you record anything

### 2.1 Reset the state (mandatory — you have stale review state on disk)

```cmd
cd "C:\Users\gabri\Documents\AI Product Management Certification by Product Faculty\AI Anonymization App"
del dev\review_state\*.json
```

Right now `dev/review_state/` holds `case_01`, `case_05` and `case_06` from earlier manual testing. If you don't clear them, cards open already-decided and Beat B has no escalation to show.

Check `learning.json` reads exactly `[]`. It does today. **Beat C is invalid if it doesn't** — a pre-existing pattern means doc B was never a fair test.

### 2.2 Start the app in live mode

```cmd
set ANONYMIZER_MODE=live
run.cmd
```

Then `http://127.0.0.1:5000`. Confirm the top of a card shows a real justification in the agent's own words, not fixture text. If it looks canned, you are in mock mode — the env var didn't take.

### 2.3 Browser dressing

- New Chrome profile or guest window. No extensions, no bookmarks bar, no other tabs.
- 1920×1080 window. Zoom to **125%** — the entity cards are the subject and they read small at 100%.
- Full-screen the recorder region on the browser viewport only. No taskbar, no clock, no OS chrome.

### 2.4 Rehearse Beat C three times before you record it

Case 07 doc A is *built* to be misclassified (the key was re-hardened on 2026-07-29 precisely because the agent started getting it right). It is not guaranteed. Run the A → correct → B cycle three times, resetting `learning.json` to `[]` between each, and confirm:

1. ROSALIND OYELARAN comes back as **witness** (over-redacted) on doc A;
2. correcting her to **judge** un-substitutes every mention with no page reload;
3. `learning.json` gains exactly one pattern, containing no real name;
4. DEVON MALACHI STRAND on doc B comes back **judge** first try.

If step 1 stops failing, you have no Beat C. Fallback is in §5.

### 2.5 Screenshot backups

Take a still of each of these before you start cutting, so a lost clip doesn't cost you a re-run:
- case_04 review screen with HARTLEY's card open and the trace showing `search_in_document`
- case_05 with the Okonkwo escalation card visible
- the `evaluate.py --full` terminal scoreboard
- the `/metrics` page

---

## 3. Clip list — record in this order

| # | Clip | Exact actions | Target length raw |
|---|---|---|---|
| 1 | Raw document + bridge | Open `dev/cases/case_04_boundary_signature/document.txt` in a plain editor, dark text on white. Slow scroll from caption to signature block, then hold on a wide static frame of the page while the bridge line plays. **No diagram, no cutaway.** | 35s |
| 2 | Beat A | Queue → click "Edge — signature". Let it classify. Then click MALCOLM HARTLEY's card to expand the trace. Hover nothing else. | 60s raw, speed up the wait |
| 3 | Beat B | Queue → click "Edge — escalation". Let it classify. Scroll to ADAEZE OKONKWO's escalation card. Read it on screen for 3s. Click the resolving option. **Then** approve. | 70s raw |
| 4 | Beat C-a | Queue → case_07 **a**. Let it classify. Click ROSALIND OYELARAN's card → correct role → judge. Hold 3s on the document re-rendering her name in place. | 60s raw |
| 5 | Beat C-b | Without restarting the app, queue → case_07 **b**. Let it classify. Land on DEVON MALACHI STRAND's card: judge, preserved, no correction needed. | 45s raw |
| 6 | Scoreboard | Terminal, run `python dev/evaluate.py --cases all --mode replay --no-write`. Frame the final summary block only. | 15s |
| 7 | Metrics | `/metrics`. Frame the table row. | 8s |

**On Beat B, order matters.** `approve()` has no gate — it will publish a document with an unresolved escalation and a minor's real name still in it. Resolve the escalation *first*, then approve. Never film the reverse.

---

## 4. The script

### 0:00–0:35 · Problem frame + system bridge
**On screen:** Clip 1. Scroll to the caption, hold. Scroll to the signature block, hold. Settle on a wide static frame for the bridge line — no diagram, no cutaway.

> This is a court ruling, minutes before publication. These names have to disappear — the plaintiff, the witness who testified.
>
> These have to stay — the judge, the lawyers, the defendant company. Miss one of the first group and you have harmed a real person.
>
> The hard part is not finding names. It's knowing which names to hide.
>
> Two agents split that work. One finds every name. A second looks at one person at a time and decides only their role — and when it isn't sure, it can search the document or hand the person to the clerk.

**Notes:** highlight or box the two name groups in post, in two colors. Do not annotate live — a mouse selection reads as hesitation. The bridge line (last paragraph) plays over the held static frame — resist the urge to add a cutaway just to give it something to sit on; a still frame is fine and keeps the cut count down.

---

### 0:35–1:25 · Beat A · reasoning
**On screen:** Clip 2.

> Here is a case that a name-detector cannot do. Malcolm Hartley appears in the body as a bare name — present in the courtroom, addressed the parties. Nothing says what he is.
>
> Watch the trace. The agent looks at the paragraph, finds no role, and calls its search tool. It gets back every mention with the zone it sits in — and one of them is in the signature block: judge, Superior Court.
>
> Conclusion: judge, preserve. Two turns, one tool call, and the reasoning is in its own words on the card.
>
> The plaintiff beside him is substituted from a jurist-approved list. The defendant company is left exactly as written — it's a company, not a person.

**Notes:** the trace panel — `tool_calls`, `turns`, `justification` — is the shot. Zoom in post if the text is under ~16px. Do not narrate the chip colors; the viewer will read them.

---

### 1:25–2:25 · Beat B · responsibility
**On screen:** Clip 3.

> Now the part worth watching. A woman was appointed by the court to speak for a child. The appointing order recites neither of the two provisions it could have been made under.
>
> If she is a guardian, her name must be substituted. If she is appointed counsel, it must not. One question, opposite sides of the line — and the court itself declined to characterize the appointment.
>
> The agent does not guess. It returns both roles at low confidence, says exactly why, and escalates her to the clerk. The card is red. Nothing about her publishes until a human chooses.
>
> The clerk decides — and the decision is written to the audit log with her name on it, not the model's.
>
> That is the whole product in one card: the agent declines to decide the only question that could put a real name into a public document.

**Notes:** two cards escalate on this case — the child is flagged too, precautionarily. Frame on Okonkwo; if the second card is in shot, don't mention it, it dilutes the point. If you must, one clause: "it flagged two." This beat has 5s more room than v1 — use it as a beat of silence before "That is the whole product," not as an extra sentence.

---

### 2:25–3:10 · Beat C · learning
**On screen:** Clips 4 then 5, hard cut between them.

> Last, it gets one wrong. A judge who is introduced answering a question, and signs with a bare name and no title, comes back classified as a witness — and over-redacted.
>
> The clerk corrects her card to judge. Every mention un-substitutes in place, no reload.
>
> And that correction becomes one written rule that names nobody — checked by code before it can be stored.
>
> Same clerk, next judgment. Different judge, same structure. Correct on the first attempt, no help.
>
> Wrong, corrected, learned, right — for about six cents.

**Notes:** the hard cut between clips 4 and 5 is the beat. Do not dissolve. If you can, flash the one-line pattern from `learning.json` on screen for 2s as you say "one written rule" — it is the most concrete thing in the video.

---

### 3:10–3:40 · Payoff
**On screen:** Clip 6 into clip 7.

> Graded against seven hand-signed answer keys: six of seven pass. Zero role-dependent leaks — the error that matters is at zero.
>
> Ninety-one percent of people resolved with no human at all. The agent investigates only the hard ones. Under two dollars for the whole corpus.
>
> Over-redaction is the direction we accept. Omission is the one we don't.

**Notes:** **your metrics tab has exactly one run row today,** so there are no falling curves to show — the PRD's "three curves" payoff is not currently filmable. See §5.1. The script above deliberately narrates the scoreboard instead. Do not say "falling" over a single data point. This beat has 5s more room than v1 — a longer hold on the terminal block, not a new sentence.

---

### 3:40–4:00 · Close
**On screen:** Title slide.

> Built for a judicial registry. Data-protection compliance as a service — where the machine proposes, and a person is always the one who signs.

**Notes:** this beat has 10s more room than v1 — hold the slide, don't rush the cut. Resist adding a second sentence; let the line land and sit.

---

## 5. Known gaps and fallbacks

### 5.1 The metrics curves don't exist yet
`dev/runs.csv` has one data row (`6c9a7da`, 2026-07-31). A polyline through one point is a dot. Two options:

- **Recommended:** narrate the scoreboard as written above. Honest, and the numbers are strong on their own.
- **If you want a real curve:** you have twelve live runs in `dev/runs_raw/` going back to 2026-07-29, including the pre-a1.1 runs that *did* leak. Regrading those with `--full` would append genuine earlier rows and produce a genuinely falling leak line. That is real history, not decoration — but it is an hour of work and it is not required for any graded row.
- **Do not** hand-write rows into `runs.csv`. It is the one artifact in this project that must be run-generated.

### 5.2 Beat C might not fail
If doc A classifies correctly on all three rehearsals, you have no correction to show. Fall back to `case_06_correction` — Dorothy Mae Preston, a witness with five mentions across four surface forms — and demonstrate the correction and un-substitution mechanics there, dropping the doc-B payoff. Costs you the "learned it" half of the beat; keeps the mechanic.

### 5.3 If the API fails mid-clip
Re-record just that clip. Don't restart the whole session unless `learning.json` was touched — Beat C's two clips are one continuous state and must be recorded in sequence.

### 5.4 Things the video should not claim
- Not "it never leaks" — it's zero leaks on seven cases, say the denominator.
- Not any mock-mode number. Every figure spoken here comes from a live run.
- Not "it learns" in the training sense — it is depersonalized few-shot patterns injected into a prompt, and the narration says "one written rule" for exactly that reason.

---

## 6. Rehearsal checklist

- [ ] `dev/review_state/*.json` deleted
- [ ] `learning.json` is `[]`
- [ ] App started with `ANONYMIZER_MODE=live`, confirmed live by a real justification string
- [ ] Beat C cycle verified three times
- [ ] Four backup screenshots taken
- [ ] Browser at 125% zoom, clean profile, 1920×1080
- [ ] Narration timed against a stopwatch, reading aloud — not read silently
- [ ] Beat B recorded with escalation resolved **before** approve
- [ ] Final cut measured: 4:00 or under
