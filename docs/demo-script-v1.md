# Demo script — Anonymizer · 4:00 · v1

**Format decided:** hard 4:00 cut. App is **pre-recorded** as silent clips, cut together, narrated over afterwards. Excalidraw architecture gets 33 seconds as the bridge between problem and demo.

**Why pre-recorded:** live classification takes 5–20s per entity. On camera that is dead air; in the edit it is a 3× speed-up nobody notices. It also means a failed API call costs you a retake, not a take.

---

## 1. The 4:00 budget

| Time | Beat | Source |
|---|---|---|
| 0:00–0:22 | Problem frame — raw ruling, two kinds of name | `case_04` document.txt |
| 0:22–0:55 | Architecture — the loop, its tools, its two exits | Excalidraw |
| 0:55–1:45 | **Beat A · reasoning** — signature-block judge | `case_04_boundary_signature` |
| 1:45–2:40 | **Beat B · responsibility** — the refusal | `case_05_escalation` |
| 2:40–3:25 | **Beat C · learning** — wrong → corrected → right | `case_07_learning_pair` a then b |
| 3:25–3:50 | Payoff — the scoreboard | `dev/evaluate.py` output + `/metrics` |
| 3:50–4:00 | Close — rollout | Slide |

Narration budget: **~560 words at 145 wpm.** The script below is written to that. Do not add sentences; if you want to say something new, cut something.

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
| 1 | Raw document | Open `dev/cases/case_04_boundary_signature/document.txt` in a plain editor, dark text on white. Slow scroll from caption to signature block. | 25s |
| 2 | Architecture | Excalidraw, `docs/anonymizer-agent-architecture_v1.excalidraw`. Start framed on AGENT 2 + THE LOOP box. Pan up to AGENT 1, back down to the four tools, then right to the ESCALATION QUEUE box. **No cursor scribbling.** | 45s |
| 3 | Beat A | Queue → click "Edge — signature". Let it classify. Then click MALCOLM HARTLEY's card to expand the trace. Hover nothing else. | 60s raw, speed up the wait |
| 4 | Beat B | Queue → click "Edge — escalation". Let it classify. Scroll to ADAEZE OKONKWO's escalation card. Read it on screen for 3s. Click the resolving option. **Then** approve. | 70s raw |
| 5 | Beat C-a | Queue → case_07 **a**. Let it classify. Click ROSALIND OYELARAN's card → correct role → judge. Hold 3s on the document re-rendering her name in place. | 60s raw |
| 6 | Beat C-b | Without restarting the app, queue → case_07 **b**. Let it classify. Land on DEVON MALACHI STRAND's card: judge, preserved, no correction needed. | 45s raw |
| 7 | Scoreboard | Terminal, run `python dev/evaluate.py --cases all --mode replay --no-write`. Frame the final summary block only. | 15s |
| 8 | Metrics | `/metrics`. Frame the table row. | 8s |

**On Beat B, order matters — and the product now enforces it.** As of 2026-08-01 `approve()` refuses to certify while an escalation is open: the service raises, the route answers 409, and `publish.html` shows a disabled button with the count instead of a live form. So resolve the escalation *first*, then approve — filming the reverse no longer shows a bug, it shows a dead click on a disabled button, which is worse television.

**What is still ungated: a clerk-added entity left unclassified.** `add_entity` writes `escalated: false`, so the root `escalations` list stays empty and approve succeeds — publishing a name the clerk personally flagged as missed. Do not demonstrate "add missed entity" on camera unless you classify it before approving.

---

## 4. The script

### 0:00–0:22 · Problem frame
**On screen:** Clip 1. Scroll to the caption, hold. Scroll to the signature block, hold.

> This is a court ruling, minutes before publication. These names have to disappear — the plaintiff, the witness who testified.
>
> These have to stay — the judge, the lawyers, the defendant company. Miss one of the first group and you have harmed a real person.
>
> The hard part is not finding names. It's knowing which names to hide.

**Notes:** highlight or box the two name groups in post, in two colors. Do not annotate live — a mouse selection reads as hesitation.

---

### 0:22–0:55 · Architecture
**On screen:** Clip 2, Excalidraw.

> So the system separates judgment from structure. One agent finds the names. A second classifies one person at a time — and it only ever sees the paragraph around that person, not the whole document.
>
> When that isn't enough, it has two tools: search the full text, or check who it already resolved here. And two ways out: answer, or hand the person to the clerk.
>
> Everything after that is deterministic code. The model never decides who gets hidden. It only decides what role someone plays.

**Notes:** the pan must land on the four tool boxes exactly as you say "two tools… two ways out." Cut the clip to the narration, not the reverse. Nothing in the orange learning path yet — that pays off in Beat C.

---

### 0:55–1:45 · Beat A · reasoning
**On screen:** Clip 3.

> Here is a case that a name-detector cannot do. Malcolm Hartley appears in the body as a bare name — present in the courtroom, addressed the parties. Nothing says what he is.
>
> Watch the trace. The agent looks at the paragraph, finds no role, and calls its search tool. It gets back every mention with the zone it sits in — and one of them is in the signature block: judge, Superior Court.
>
> Conclusion: judge, preserve. Two turns, one tool call, and the reasoning is in its own words on the card.
>
> The plaintiff beside him is substituted from a jurist-approved list. The defendant company is left exactly as written — it's a company, not a person.

**Notes:** the trace panel — `tool_calls`, `turns`, `justification` — is the shot. Zoom in post if the text is under ~16px. Do not narrate the chip colors; the viewer will read them.

---

### 1:45–2:40 · Beat B · responsibility
**On screen:** Clip 4.

> Now the part worth watching. A woman was appointed by the court to speak for a child. The appointing order recites neither of the two provisions it could have been made under.
>
> If she is a guardian, her name must be substituted. If she is appointed counsel, it must not. One question, opposite sides of the line — and the court itself declined to characterize the appointment.
>
> The agent does not guess. It returns both roles at low confidence, says exactly why, and escalates her to the clerk. The card is red. Nothing about her publishes until a human chooses.
>
> The clerk decides — and the decision is written to the audit log with her name on it, not the model's.
>
> That is the whole product in one card: the agent declines to decide the only question that could put a real name into a public document.

**Notes:** two cards escalate on this case — the child is flagged too, precautionarily. Frame on Okonkwo; if the second card is in shot, don't mention it, it dilutes the point. If you must, one clause: "it flagged two."

---

### 2:40–3:25 · Beat C · learning
**On screen:** Clips 5 then 6, hard cut between them.

> Last, it gets one wrong. A judge who is introduced answering a question, and signs with a bare name and no title, comes back classified as a witness — and over-redacted.
>
> The clerk corrects her card to judge. Every mention un-substitutes in place, no reload.
>
> And that correction becomes one written rule that names nobody — checked by code before it can be stored.
>
> Same clerk, next judgment. Different judge, same structure. Correct on the first attempt, no help.
>
> Wrong, corrected, learned, right — for about six cents.

**Notes:** the hard cut between clips 5 and 6 is the beat. Do not dissolve. If you can, flash the one-line pattern from `learning.json` on screen for 2s as you say "one written rule" — it is the most concrete thing in the video.

---

### 3:25–3:50 · Payoff
**On screen:** Clip 7 into clip 8.

> Graded against seven hand-signed answer keys: six of seven pass. Zero role-dependent leaks — the error that matters is at zero.
>
> Ninety-one percent of people resolved with no human at all. The agent investigates only the hard ones. Under two dollars for the whole corpus.
>
> Over-redaction is the direction we accept. Omission is the one we don't.

**Notes:** **your metrics tab has exactly one run row today,** so there are no falling curves to show — the PRD's "three curves" payoff is not currently filmable. See §5.1. The script above deliberately narrates the scoreboard instead. Do not say "falling" over a single data point.

---

### 3:50–4:00 · Close
**On screen:** Title slide.

> Built for a judicial registry. Data-protection compliance as a service — where the machine proposes, and a person is always the one who signs.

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
