# Demo script — Anonymizer · 4:00 · v3.10

**Supersedes v3.9 and everything before it — see Annex A.** Format unchanged: hard 4:00 cut, app pre-recorded as silent clips, narrated over afterwards, no Excalidraw clip.

---

## 1. The 4:00 budget

| Time | Slot | Beat | Words | At 158 wpm | Margin |
|---|---|---|---|---|---|
| 0:00–1:04 | 64s | Problem frame + user + system bridge | **167** | 63.4s | +0.6s |
| 1:04–1:51 | 47s | **Beat A · reasoning** — signature-block judge | 121 | 45.9s | +1.1s |
| 1:51–2:37 | 46s | **Beat B · responsibility** — the refusal | 115 | 43.7s | +2.3s |
| 2:37–3:22 | 45s | **Beat C · learning** — wrong → corrected → right | 115 | 43.7s | +1.3s |
| 3:22–3:50 | 28s | Payoff — the scoreboard | 74 | 28.1s | −0.1s |
| 3:50–4:00 | 10s | Close — rollout | 23 | 8.7s | +1.3s |

**615 words, 240 seconds. The pace is ~158 wpm.** I made that call when v3.10's three added words pushed 155 wpm down to under 2 seconds of slack across the entire video — not enough to absorb a single hesitation. At 158 the script lands at 233s with about 6.5 seconds of margin, and Beat B gets its silence back at ~2.3s. Reversible: if 158 feels rushed when you read it, take cut #1 below and go back to 155.

For reference: 145 wpm runs 254s and does not fit at all.

What this means in the booth:

- **158 is not fast** — explainer narration normally sits between 150 and 170. But it has to be *steady*.
- **The failure mode is speeding up only where you're running long**, which is always the end of the opening, which is the bridge. Pick a pace, hold it.
- **Stopwatch the whole script twice** before the first take, and the opening once on its own.

**If it won't hold, cut here first** — about 20 words, in preference order:

1. The user paragraph, tightened: *"Today it's done by hand, name by name, by court records clerks already behind. Decisions that are already law wait months to publish."* Saves 11 words. Loses "careful work, and slow," which is the clause that credits the people before naming the problem — a real loss, but a survivable one.
2. Beat A's closing line, *"Two turns, one tool call, and the reasoning is in its own words on the card"* — 16 words, and the trace panel on screen already shows all three facts.

**Do not** cut the bridge (opening, paragraph 6) or the inversion (paragraph 4). Those are the two the faculty named.

The rule from v2 stands: to add a sentence, cut one.

---

## 2. Pre-flight — do all of it

Commands are **bash** (Git Bash on Windows). WSL differences are noted where they matter. A scripted version of this whole section, with checks that fail loudly, is in `preflight.sh`.

### 2.1 Reset the state (mandatory)

```bash
cd "/c/Users/gabri/Documents/AI Product Management Certification by Product Faculty/AI Anonymization App"
rm -f dev/review_state/*.json
```

On WSL the path is `/mnt/c/Users/gabri/...` instead.

The `-f` matters: with the directory already empty, bash passes the unmatched glob through literally and `rm` errors on a file that doesn't exist — which aborts the run under `set -e`. Use `rm -fv` if you want it to list what it removed.

`dev/review_state/` holds `case_01`, `case_05` and `case_06` from earlier manual testing. If you don't clear them, cards open already-decided and Beat B has no escalation to show.

**Confirm it visually.** Once the app is up, the queue should show **eight rows, every Status reading "To do"** — IDs 01, 02, 03, 04, 05, 06, 07a, 07b. Any row showing a different status means the reset missed it, and if that row is 05 you have no Beat B. This is the fastest check in the whole pre-flight; do it before you start recording, not after.

Then check `learning.json` reads exactly `[]`:

```bash
cat dev/learning.json
```

**Beat C is invalid if it isn't** — a pre-existing pattern means doc B was never a fair test. Reset it with `echo '[]' > dev/learning.json`.

### 2.2 Start the app in live mode

```bash
export ANONYMIZER_MODE=live
cmd //c run.cmd          # Git Bash — the double slash stops /c being read as a path
```

**The app must start from this same shell**, or it won't inherit the variable and you'll be recording in mock mode. That's the failure you notice late, when a card shows fixture text with the camera already rolling.

On WSL `run.cmd` won't execute at all — run the underlying Python command directly (`python -m flask run` or whatever `run.cmd` wraps).

`http://127.0.0.1:5000`. Confirm a card shows a real justification in the agent's own words, not fixture text.

### 2.3 Browser dressing

- New Chrome profile or guest window. No extensions, no bookmarks bar, no other tabs.
- 1920×1080, zoom **125%** — the entity cards are the subject and they read small at 100%.
- Record the browser viewport only. No taskbar, no clock, no OS chrome.

### 2.4 Rehearse Beat C three times before recording it

Row **07a** is *built* to be misclassified and it is not guaranteed. Run **07a** → correct → **07b** three times, resetting `learning.json` to `[]` between each, and confirm:

1. ROSALIND OYELARAN comes back **witness** (over-redacted) on **07a**;
2. correcting her to **judge** un-substitutes every mention with no page reload;
3. `learning.json` gains exactly one pattern, containing no real name;
4. DEVON MALACHI STRAND on **07b** comes back **judge** first try.

If step 1 stops failing, you have no Beat C. Fallback in §5.2.

### 2.5 Screenshot backups

- row **04** review screen, HARTLEY's card open, trace showing `search_in_document`
- row **05** with the Okonkwo escalation card visible
- **the queue itself, all eight rows "To do"** — proof the state was clean when you filmed
- the `evaluate.py --full` terminal scoreboard
- the `/metrics` page

---

## 3. Clip list — record in this order

| # | Clip | Queue ID | Exact actions | Raw length |
|---|---|---|---|---|
| 1a | Raw document | **01** | Open `dev/cases/case_01_happy_path/document.txt` in a plain editor, dark on white. Slow scroll caption → signature block, then hold a wide static frame. Needs the synthetic title card. **Watch the expert witness — see notes.** | 45s |
| 1b | Queue page | — | `http://127.0.0.1:5000`. Eight rows, every Status "To do". Hold static — no clicking, no scrolling. Needs the two-label overlay. | 15s |
| 2 | Beat A | **04** | Queue → row **04** (*ELLIS CARTWRIGHT v. DELACROIX FARMS LLC*). Let it classify. Click MALCOLM HARTLEY's card to expand the trace. Hover nothing else. | 60s raw, speed up the wait |
| 3 | Beat B | **05** | Queue → row **05** (*IN RE: WELFARE OF A CHILD*). Let it classify. Scroll to ADAEZE OKONKWO's escalation card. Hold 3s. Click the resolving option. **Then** approve. | 70s raw |
| 4 | Beat C-a | **07a** | Queue → row **07a** (*PELLETIER BAKERY LLC v. NORTHGATE HOLDINGS LLC*). Classify. ROSALIND OYELARAN's card → correct role → judge. Hold 3s on the re-render. | 60s raw |
| 5 | Beat C-b | **07b** | Without restarting the app, queue → row **07b** (*NADIA WEXFORD v. BLUE RIDGE MUTUAL INSURANCE CO.*). Classify. Land on DEVON MALACHI STRAND: judge, preserved, no correction. | 45s raw |
| 6 | Scoreboard | — | Terminal, `python dev/evaluate.py --cases all --mode replay --no-write`. Frame the summary block only. | 15s |
| 7 | Metrics | — | `/metrics`. Frame the table row. | 8s |

**Why clip 1 is split (new in v3.10).** The last two paragraphs of the opening — *"The hard part isn't finding names"* and the bridge — were playing over a held static frame of a text file. That was the deadest twenty seconds in the video, and it was carrying its single most important sentence.

The document is the right shot for *"the hard part isn't finding names"*: it's a claim about the document. But the bridge describes a **system**, so cut to the system. Clip 1b holds the queue page from the first word of *"One agent finds every name"* through *"never the model."*

It earns its place three ways: the queue is the one screen the video otherwise never shows, so nothing is wasted; it spoils nothing, because there are no entity cards, chips or traces on it; and it makes the shape of the piece land visually — a problem living in a document, then a system appearing, then the system working. Without it, the viewer's first sight of your application is 63 seconds in and already mid-classification.

**When framing 1b, watch the Type column.** It reads *Edge — escalation* and *Edge — learning*, which telegraphs a little of what's coming. Not a real spoiler, but frame tighter on ID and Ruling if the column is prominent.

**Navigate by the ID column, not the Type column.** The queue's Type column does show "Boundary", "Edge — escalation" and so on, but those values aren't unique — rows 03 and 04 are both *Boundary*, and 07a and 07b are both *Edge — learning*. The ID is the only field that identifies a row on its own. The ruling captions above are a second confirmation, and they're what you'll actually read at a glance.

**Everything you need mid-take, in one place:**

| ID | Ruling caption | Person to land on | What happens |
|---|---|---|---|
| **01** | *STATE v. MICHAEL ANTHONY REYES* | — (raw text file only) | six people, both verdict groups — clip 1's source |
| **04** | *ELLIS CARTWRIGHT v. DELACROIX FARMS LLC* | MALCOLM HARTLEY | bare name in the body, judge revealed only by the signatures |
| **05** | *IN RE: WELFARE OF A CHILD* | ADAEZE OKONKWO | court-appointed for a child, escalates, red card |
| **07a** | *PELLETIER BAKERY LLC v. NORTHGATE HOLDINGS LLC* | ROSALIND OYELARAN | misread as a witness, over-redacted, corrected to judge |
| **07b** | *NADIA WEXFORD v. BLUE RIDGE MUTUAL INSURANCE CO.* | DEVON MALACHI STRAND | same trap, classified correctly after the learning |

**Direct URLs, if a click goes wrong on a take.** Faster than hunting the queue again, though prefer clicking through the queue when the take is clean — the queue view is worth a second of screen time.

```
http://127.0.0.1:5000/review/case_04_boundary_signature
http://127.0.0.1:5000/review/case_05_escalation
http://127.0.0.1:5000/review/case_07_learning_pair_a
http://127.0.0.1:5000/review/case_07_learning_pair_b
```

**On Beat B, order matters.** `approve()` has no gate — it will publish a document with an unresolved escalation and a minor's real name in it. Resolve the escalation *first*, then approve. Never film the reverse.

**Clip 1a carries a framing trap. Read this before you record it.**

`case_01` contains **two witnesses with opposite verdicts**: the arresting officer, who testifies and must be anonymized, and the expert witness, who must be preserved. The narration at that moment says *"the witness, the accused, the victim — those disappear."*

If your highlight pass colors the officer as *disappears* while an expert witness sits in frame colored *stays*, an attentive viewer catches an apparent contradiction at exactly the wrong second. Two ways out:

- **Preferred: frame it out.** Choose the scroll region so the expert witness isn't visible during that line. Costs nothing.
- **Acceptable: leave the expert witness unhighlighted.** Weaker, because an uncolored name in a two-color pass reads as an oversight.

**Do not point at it.** That the same word — *witness* — flips on function is your product's entire thesis, and it will be tempting. Not here. Explaining it costs eight words you don't have, in the beat where you can least afford them, and paragraph 4 already makes the same point with cleaner examples. Save it for Q&A, where it's the best answer you have.

Also note `case_01`'s defendant appears **4 times across 3 name variants**. If a scroll happens to catch two of them, fine — it quietly previews what Beat C's correction later shows propagating. Don't narrate it.

---

**Two pieces of on-screen text that are no longer spoken. They live on different clips.**

*The synthetic disclosure — clip 1a (from v3.1).* A small card, bottom left, up for the first six seconds while the caption is on screen:

> Synthetic court decision. Names, identifiers **and scenario facts** rewritten. No real case.

Small type, no animation, gone before the role split starts. This is the Discovery-feedback fix, and it works better as a card than as narration: a judge who wants the reassurance reads it in the first two seconds, and everyone else's attention stays on the document. Keep the bold on **and scenario facts** — that's the part the feedback specifically asked to be stated, and it's the part a reader would otherwise assume you skipped.

*The two exits — clip 1b (from v3, moved in v3.10).* The bridge doesn't say aloud that the agent can search or escalate — those words went to the deterministic-split line. Fade in two labels over the queue shot: `search the document` and `hand it to the clerk`. Three words each, no boxes, no arrows. The viewer needs to know the two exits exist before Beat A and Beat B use them; they don't need to hear it.

**These sit better on the queue than they did on the document.** They describe what the system does, and now they appear over the system rather than over a text file that has nothing to do with either exit.

---

## 4. The script

### 0:00–1:04 · Problem frame + user + system bridge
**On screen:** Clip 1a (`case_01_happy_path` document), then clip 1b (queue page). Synthetic card up for the first 6s. Scroll to caption, hold. Scroll to signature block, hold.

**Cut to the queue on the first word of paragraph 6** — *"One agent finds every name"* — and hold it there, static, with the two-label overlay, through "never the model." Paragraph 5 stays on the document; it's a claim about the document.

> In the United States, a court decision is published as written. In other parts of the world such as the European Union, it can't be published until the names are taken out.
>
> Today that's done by hand — a team of court records clerks reading every decision, name by name. Careful work, and slow. The backlog grows, and decisions that are already law wait months to be published.
>
> But not every name. The judge stays, the lawyers stay. The witness, the accused, the victim — those disappear.
>
> And the line moves. A lawyer who is also the defendant. A public official accused in his private life. Same job title, opposite answer.
>
> The hard part isn't finding names. It's knowing which to hide.
>
> One agent finds every name. A second gets one person at a time and decides one thing — their role. Everything after that is ordinary code. Ask why a name was hidden and the answer is a role plus a written rule, never the model.

**Notes.**

*Paragraph 1 — the premise.* Two sentences, and they buy the whole video. Without them the viewer doesn't know why anyone would do this work at all, and a US-based judge actively believes the opposite. It also opens on a contrast rather than a description, which holds attention better than "this is a court decision" ever did. Don't editorialize on which philosophy is right — state both, move on. The neutrality is what makes it land.

**v3.9:** the second sentence is the reviewer's wording. It runs 4 words longer than v3.8's and reverses v3.8's trim — see §1, where the slack it consumed is accounted for. It also makes the EU an *example* rather than the whole set, which is the more accurate claim; the previous version implied Europe and Latin America were the extent of it.

**Worth a thought before you record:** neither version now names Latin America, and this system is built for a Panamanian court. Nothing downstream depends on it — the close says "a court's publication office" without naming a country — so this is a preference, not a fix. If you want the home jurisdiction in the frame, *"such as the European Union and Panama"* costs 3 more words and you'd need the §1 cut list to pay for them.

**v3.2:** "until the names are taken out" replaces "until it's anonymized." The word *anonymize* never appears in the narration before the system has visibly done it — by Beat A the viewer has watched it happen and the term would be earned, but by then you don't need it. It stays in the app labels, where it belongs.

*Paragraph 2 — the user. New in v3.8, and it closes a real gap.* One of the five things the course grades is a clear user and a clear trigger moment. Before this, the clerk simply appeared in Beat B with no introduction — the viewer met the human at the moment the system handed something to her, without ever having been told she existed or that she was drowning. This paragraph names who does the work today and what it costs them, so Beat B's escalation lands on someone the audience already knows.

**v3.10 — the naming matters, and v3.8 got it wrong.** The opening said "court records teams" while Beats B and C say "the clerk." Same person, two labels, and no way for the viewer to connect them — which defeated the entire purpose of adding the paragraph, since Beat B still arrived cold. It's now **"a team of court records clerks"** here, and "the clerk" everywhere after, so the reference chain holds.

Two deliberate choices inside that phrase. *"A team of"* puts a group in the viewer's head rather than a job category, which is what makes the backlog sentence land as a workload rather than an abstraction. And *"court records"* stays in front of "clerks" on first mention because a bare **court clerk** in English is the courtroom officer — swears in witnesses, manages the docket — which is a different job the viewer likely pictures from film and television. The qualifier points at the records office, where this work actually happens. After first mention, "the clerk" carries it alone.

The Spanish *documentalista* has no working English equivalent: the cognate reads as a false friend, and "archivist" or "law librarian" name different professions. A functional description is the only honest option.

Keep it factual, not pitying. *"Careful work, and slow"* is doing deliberate work: it credits the people before naming the problem, which matters because your product doesn't replace them — it hands them the same job with the easy 91% already done. Say it flat; the sentence doesn't need help.

The last clause is the one that should sting: decisions that are *already law* are sitting unpublished. That's the public cost, and it's the reason this is a problem worth a system rather than more staff.

*Paragraph 3 — the role split.* Highlight the two name groups in post, two colors, as the list is spoken. Don't annotate live: a mouse selection reads as hesitation.

**v3.3:** `case_01` gives this paragraph six people across both groups to point at, where `case_04` gave three, one of them a company. This is the paragraph that gained most from the document swap — but see the expert-witness trap in §3 before you decide what to color.

*Paragraph 4 — the inversion.* This is the faculty's "sharpest problem statement in the cohort," and it survives here in twenty-three words. Note that neither example is a case the video goes on to demo — they're illustrations, not promises, and that's fine. "Same job title, opposite answer" is the line; give it a half-beat before the next paragraph.

**v3.2:** "A lawyer who represents himself" became "A lawyer who is also the defendant." *Represents himself* is the idiom a lawyer would use and a layperson would half-parse; naming the second role outright makes the collision explicit, which is the whole point of the sentence. Same for "an official whose involvement is private" → "a public official accused in his private life," which is one word longer and immediately concrete.

*Paragraph 6 — the bridge. This is the one you cannot lose.* It's the faculty's headline sentence and the sentence that separates this from every capstone whose answer to "why did the AI do that" is a shrug. It sits last because it's the handoff into Beat A, and it's the first thing that dies if you drift slow through paragraphs 1–4. If you're running long at the signature-block hold, cut the hold, not this. A beat of silence before "never the model," then don't rush the cut.

**v3.10: it now plays over the queue, not the document.** Under v3.9 the two most important paragraphs in the video ran over a held static frame of a text file — twenty dead seconds carrying the sentence everything rests on. The bridge describes a *system*, so the shot is now the system. Nothing else changed; the words are identical.

---

### 1:04–1:51 · Beat A · reasoning
**On screen:** Clip 2.

> Here's a case a name-detector can't do. Malcolm Hartley shows up in the middle of the document as just a name, no title. Nothing says what he is.
>
> And the agent can't just read the decision. It never gets the whole document — only the paragraph around each person. That's deliberate: if the document were sitting in front of it, the search tool would be decoration.
>
> Watch the trace. No role in the paragraph, so it calls search. It gets back every mention and where in the document it sits — and one of them is in the signatures at the end. Judge, Superior Court.
>
> Two turns, one tool call, and the reasoning is in its own words on the card.

**Notes.** The trace panel — `tool_calls`, `turns`, `justification` — is the shot. Zoom in post if under ~16px. Don't narrate the chip colors; the viewer reads them.

**v3.3:** this beat is the reason clip 1a changed documents. The viewer now meets `case_04`'s signature block for the first time here, at the moment the agent finds it. Under v3.2 they'd seen it in the opening and the reveal was already spent. Nothing in the narration changed — the same words simply land on someone who doesn't yet know the answer.

The second paragraph is new and it is the one that makes this beat mean anything. Without it a viewer assumes the model has the document and is searching it for convenience, which makes the tool call look like a UI flourish. With it, the tool call is the only way the answer could have been reached. Same footage, completely different claim.

**v3.2 wording.** Three changes, all cheap. *"Appears in the body as a bare name"* → *"shows up in the middle of the document as just a name, no title"*: two words longer and worth it, because *bare name* is the one phrase in the beat a viewer could misread as meaning something technical. *"The zone it sits in"* → *"where in the document it sits"*: `zone` is your schema's word, and it's on screen in the trace panel where the viewer can see what it means — saying it aloud too just makes them stop and wonder. *Signature block* → *the signatures at the end*, which is what the shot literally shows.

✂ **Cut from v2:** *"The plaintiff beside him is substituted from a jurist-approved list. The defendant company is left exactly as written — it's a company, not a person."* Both facts are already in the problem frame's must-stay list, and the beat is about one person. 28 words recovered, which is most of what paragraph two costs.

---

### 1:51–2:37 · Beat B · responsibility
**On screen:** Clip 3.

> A woman was appointed by the court to speak for a child. The paperwork doesn't say which law she was appointed under.
>
> If she's the child's guardian, her name gets replaced. If she's the child's lawyer, it stays.
>
> The agent does not guess. It says it isn't sure, says exactly why, and hands her to the clerk. The card is red. Nothing about her publishes until a human chooses.
>
> The clerk decides — and the decision goes to the audit log with her name on it, not the model's.
>
> That is the whole product in one card: the agent declines to decide the only question that could put a real name into a public document.

**Notes.** Two cards escalate on this case — the child is flagged precautionarily too. Frame on Okonkwo; if the second card is in shot, don't mention it. If you must, one clause: "it flagged two."

Use the remaining slack — about 2.3 seconds at 158 wpm — as a beat of silence before "That is the whole product," not as an extra sentence. **v3.10 gave this back**, having lost it to v3.8; the pace change is what paid for it. If you drop to 155 wpm it falls to ~1 second and becomes a pause rather than a beat.

**v3.2 wording — this beat gained the most.** It was carrying four legal terms in three sentences. *Provisions* → *which law*: the single worst offender in the script, and the one a viewer would silently give up on. *The appointing order* → *the paperwork*, which is both plainer and slightly wry in a way that suits the beat. *Appointed counsel* → *the child's lawyer*, and *a guardian* → *the child's guardian* — repeating "the child's" on both sides is what makes the two options feel genuinely parallel and the ambiguity real. *Escalates her* → *hands her to the clerk*: `escalate` stays on screen as the app's own status, so the viewer still meets the term, just as a label rather than as narration they have to decode.

One deliberate loss: *"returns both roles at low confidence"* became *"says it isn't sure."* You give up the precision, but the trace panel is on screen showing exactly that, and the plainer line lets you say it faster and land harder on "does not guess."

✂ **Cut in v3.1, to fund the opening:** the transition *"Now the part worth watching"* (5 words) and the subordinate clause on the appointing order, tightened from *"recites neither of the two provisions it could have been made under"* to *"doesn't say under which of the two provisions"* (5 words). The transition was filler — the cut to a red card is the transition. The clause says the same thing in plainer language, which suits a beat whose whole point is that the court itself was unclear.

✂ **Cut from v2:** *"One question, opposite sides of the line — and the court itself declined to characterize the appointment."* The two sentences before it already said both halves; saying it a third way slows the beat down right where it should tighten. 17 words recovered.

---

### 2:37–3:22 · Beat C · learning
**On screen:** Clips 4 then 5, hard cut between them.

> Last, it gets one wrong. A judge introduced answering a question, signing with just a name and no title, comes back classified as a witness — hidden when she shouldn't have been.
>
> The clerk corrects her card to judge. Her real name comes back everywhere in the document, instantly, no reload.
>
> And the correction becomes one written rule that names nobody — checked by code before it can be stored. The list matching real names to fake ones isn't kept either. Reuse it across cases and you've rebuilt the identifier you just erased.
>
> Same clerk, next judgment. Different judge, same structure. Correct first try, no help.
>
> Wrong, corrected, learned, right — for about six cents.

**v3.2 wording.** *Over-redacted* → *hidden when she shouldn't have been*. Nobody outside this field hears "redaction" as a rate, and this is the sentence that has to make the viewer feel the mistake — abstraction is fatal here. *Un-substitutes in place* → *her real name comes back everywhere in the document, instantly*: longer, but it describes what the shot actually shows, which is the point of the beat. *The map from real name to substitute* → *the list matching real names to fake ones*: `map` is a programmer's word and it's the only thing standing between the viewer and the best privacy sentence in the video.

**Notes.** The hard cut between clips 4 and 5 is the beat. Do not dissolve.

Flash the one-line pattern from `learning.json` on screen for 2s as you say "one written rule" — it is the most concrete thing in the video.

The two sentences about the map are new, and they are the faculty's "sharpest privacy thinking in the cohort" compressed to twenty-three words. They belong here rather than anywhere else because this is the only beat where the audience is already thinking about what the system remembers. Nothing on screen has to change to carry them.

---

### 3:22–3:50 · Payoff
**On screen:** Clip 6 into clip 7.

> Graded against seven hand-signed answer keys — keys that require the expected tool calls and the exact escalation count, so a case can't pass by guessing.
>
> Six of seven pass. Zero names published that should have been hidden — the mistake that matters is at zero.
>
> Ninety-one percent of people resolved with no human at all. Under two dollars for the whole set.
>
> Hiding too much is the mistake we accept. Missing one isn't.

**v3.2 wording — the last line got better, not just plainer.** *"Over-redaction is the direction we accept. Omission is the one we don't"* became *"Hiding too much is the mistake we accept. Missing one isn't."* Four words shorter, no jargon, and the parallel is tighter because both halves now use the same word — *mistake* — instead of two abstract nouns the viewer has to hold apart. This is the closing line of the payoff and the last thing said before the rollout slide; it should sound like a principle, not a metric name.

*Zero role-dependent leaks* → *zero names published that should have been hidden*. Longer, but "leak" is your internal term and "role-dependent" means nothing to someone who hasn't read the PRD. Say what didn't happen. Also *corpus* → *set*, which costs nothing.

**Notes.** The first sentence is new and it is eval rigor in one breath: it tells the viewer the scoreboard is hard to fake before showing them the scoreboard. Without it, "six of seven" is a number they have to take on trust.

**Your metrics tab still has one run row**, so there are no falling curves — the PRD's "three curves" payoff is not filmable. This narration reads the scoreboard instead. Do not say "falling" over a single data point. See §5.1.

✂ Dropped from v2 to make room: *"The agent investigates only the hard ones."* The 91% figure already implies it.

---

### 3:50–4:00 · Close
**On screen:** Title slide. Face cam back up if you're using one (§5.5).

> Built for a court's publication office. Privacy law, handled — where the machine proposes, and a person is always the one who signs.

**Notes.** 23 words in 10 seconds, which at 158 wpm leaves about 1.3 seconds of held slide. v3 gave this beat 18s and every version since has taken from it. This is the floor — any shorter and the video reads as cut off rather than ended. Resist a second sentence; let the line sit.

**v3.2 wording.** *Judicial registry* → *a court's publication office*: the Registro Judicial is a real named institution, but the English calque means nothing to a listener and sounds like a database. Describe the function. *Data-protection compliance as a service* → *Privacy law, handled*: this was the softest line in the video — consultant-speak rather than legalese, but the same problem, and the one place the script sounded like a pitch deck instead of a person. Four words, and the em-dash clause after it is doing the real work anyway.

**On the Spanish version, if you make one:** *Registro Judicial* is the right term and should stay untranslated — the calque problem runs one direction only.

---

## 5. Known gaps and fallbacks

### 5.1 The metrics curves don't exist yet
`dev/runs.csv` has one data row (`6c9a7da`, 2026-07-31). A polyline through one point is a dot.

- **Recommended:** narrate the scoreboard as written. Honest, and the numbers stand alone.
- **If you want a real curve:** twelve live runs sit in `dev/runs_raw/` back to 2026-07-29, including pre-a1.1 runs that *did* leak. Regrading with `--full` appends genuine earlier rows and produces a genuinely falling leak line. Real history, not decoration — but an hour of work, and not required for any graded row.
- **Do not** hand-write rows into `runs.csv`. It is the one artifact that must be run-generated.

### 5.2 Beat C might not fail
If **07a** classifies correctly on all three rehearsals, fall back to row **06** (*HELEN BRENNAN v. OAKRIDGE PROPERTY MANAGEMENT*) — Dorothy Mae Preston, a witness with five mentions across four surface forms — and demonstrate correction and un-substitution there, dropping the **07b** payoff. Costs the "learned it" half; keeps the mechanic.

**If you take this fallback, keep the memory-boundary sentences.** They're about what is *not* stored, so they survive losing doc B intact. Re-cue them after "no reload."

### 5.3 If the API fails mid-clip
Re-record that clip only. Don't restart the session unless `learning.json` was touched — Beat C's two clips are one continuous state and must be recorded in sequence.

### 5.4 Things the video must not claim
- Not "it never leaks" — it's zero leaks on seven cases. Say the denominator.
- Not any mock-mode number. Every figure here comes from a live run.
- Not "it learns" in the training sense — depersonalized few-shot patterns injected into a prompt. The narration says "one written rule" for exactly that reason.
- **New:** not "the model decides what to hide." It decides a role; a rule decides what that role means. The bridge line is precise on purpose — don't paraphrase it loosely in a Q&A afterwards.
- **v3.2:** the narration is plain but the *claims* are unchanged. "Hidden when she shouldn't have been" still means over-redaction, not a leak — don't let the softer wording tempt you into softening the distinction in a Q&A. The two error directions are not interchangeable and the whole design rests on that.

### 5.5 Format risk — voiceover with no face
Flagged in v3 because it's a scoring risk, not a script problem.

The course's own guidance is that the video should be a Loom with your face on it walking through slides and the prototype, and that judges reacted badly to AI-generated presenters — a runner-up was said to have lost on it. This script is a silent screencast with voiceover: not the penalized thing, but not the described thing either, and a disembodied voice over a screen recording is the format an AI avatar video also has.

Cheapest fix that keeps every advantage of pre-recording: **Loom-style face bubble in a corner, on for the problem frame and the close, off through the three demo beats** where the cards are the subject and a bubble would cover them. Roughly a minute of you on camera, bookending the piece. Record the two segments separately and composite; it doesn't touch the clip list.

Not optional in my view. It's a real signal to the judges at near-zero cost.

---

## 6. Rehearsal checklist

- [ ] `dev/review_state/*.json` deleted
- [ ] `learning.json` is `[]`
- [ ] App started with `ANONYMIZER_MODE=live`, confirmed by a real justification string
- [ ] Beat C cycle verified three times
- [ ] Four backup screenshots taken
- [ ] Browser at 125% zoom, clean profile, 1920×1080
- [ ] Narration timed against a stopwatch, **read aloud** — not read silently
- [ ] Beat B recorded with escalation resolved **before** approve
- [ ] **v3:** two-label overlay (`search the document` / `hand it to the clerk`) prepared — now for clip 1b
- [ ] **v3:** face-cam segments recorded for the open and close (§5.5)
- [ ] **v3:** the bridge line rehearsed until it lands without rushing — it carries the most weight in the video
- [ ] **v3.1:** synthetic title card prepared, up for the first 6s of clip 1, **and scenario facts** in bold
- [ ] **v3.10:** pace set to ~158 wpm and held. 145 does not fit; 155 leaves under 2s across the whole video. Stopwatch the whole script **twice** before the first take.
- [ ] **v3.10:** opening timed on its own — 167 words in a 64s slot, and the bridge is what dies if you drift
- [ ] **v3.10:** clip 1 recorded as **two** clips — 1a the document, 1b the queue page — cutting on "One agent finds every name"
- [ ] **v3.10:** two-label overlay moved onto clip 1b (the queue), synthetic card stays on 1a
- [ ] **v3.2:** app labels left alone — the UI keeps `escalate`, `zone`, `low confidence`, `anonymize`. The gap between plain narration and precise on-screen vocabulary is deliberate.
- [ ] **v3.2:** read the whole script aloud to someone who has never heard of the project. Any word they stop on is a word to cut; any word they don't notice is fine even if it's technical.
- [ ] **v3.3:** clip 1a recorded from `dev/cases/case_01_happy_path/document.txt`, not case_04
- [ ] **v3.3:** scroll region chosen so the expert witness is out of frame during "the witness, the accused, the victim"
- [ ] Final cut measured: 4:00 or under

---

## 7. One PRD inconsistency to fix before submitting

Not a script issue, but the two documents are supposed to check against each other, and right now they don't.

The Deploy row **"Executive product review — 4-minute video outline"** still describes v1: a 0:25 problem frame, Beat B as *"the ambiguous-age case"* with option chips reading possible minor / adult witness, and a payoff on *"the metrics tab with three curves — leak rate falling, corrections falling, cost per document falling."*

All three are now wrong. Beat B is the court-appointed representative whose appointing order won't say which provision — which is how the FINAL row's video-check answer already describes it. And the three curves aren't filmable on one run row, which the FINAL row also already admits.

So the PRD contradicts itself: the Deploy row promises falling curves, the FINAL row says there are none. A grader reading straight through hits both. Rewrite the Deploy row against §1's budget table — same content as the FINAL row, just stated as a plan rather than a retrospective. It's a ten-minute edit and it removes the only place in the PRD where a reader could catch it claiming something it elsewhere says it can't do.

---

## Annex A — Version history

Newest first. Kept because several entries record *why* a choice was made, and the reasons are
easier to lose than the choices — A.7 in particular explains why clip 1a must not use case_04,
which is the kind of thing a future edit would otherwise quietly undo.

---

### A.1 · v3.10 — the clerk gets one name, and the bridge gets a picture

Two review comments, both correct, both about the same failure: the video was describing things the viewer couldn't see or connect.

**The user has one name now.** v3.8 introduced her as "court records teams" while Beats B and C call her "the clerk" — same person, two labels, no way for a viewer to link them. That defeated the whole point of adding the paragraph, since Beat B still arrived cold. Now **"a team of court records clerks"** on first mention, "the clerk" thereafter. *"Court records"* stays in front because a bare *court clerk* in English is the courtroom officer, a different job the viewer likely pictures from television. Full reasoning in §4.

**Clip 1 is split.** The bridge and the line before it were playing over a held static frame of a text file — the deadest twenty seconds in the video, carrying its most important sentence. Now clip **1a** is the document and clip **1b** is the queue page, cutting on *"One agent finds every name."* The bridge describes a system, so the shot is the system. The two-label overlay moves to 1b, where it belongs; the synthetic card stays on 1a. Nothing spoiled — the queue has no cards, chips or traces on it — and the viewer's first sight of the application moves from 63 seconds in and mid-classification, to the moment the narration first mentions it.

**Pace set to ~158 wpm.** The three added words took 155 wpm below 2 seconds of slack for the entire video, which is less than one hesitation. 158 lands at 233s with ~6.5s of margin and gives Beat B its silence back at ~2.3s. Reversible — §1 has the cut that funds a return to 155.

615 words, up from 612.

---

### A.2 · v3.9 — reviewer wording on the opening line

*"Across much of Europe and Latin America"* → *"In other parts of the world such as the European Union"*, per review comment.

The claim is more accurate: the EU becomes an example rather than the whole set, where v3.8's phrasing implied Europe and Latin America were the extent of it.

It costs 4 words and reverses v3.8's trim of the same sentence. The opening is now 164 words in a 63s slot — zero margin — and the video is 612 words, leaving ~3 seconds of slack at 155 wpm, down from 5. §1 adds 158 wpm as an alternative that buys back 7 seconds; the close is at its 10s floor and should get the first second back if you take it.

Neither version names Latin America, which is the jurisdiction this is built for. Flagged in §4 as a preference rather than a defect — nothing downstream depends on it.

---

### A.3 · v3.8 — the user enters the problem frame

**A new paragraph 2 in the opening**, naming who does this work today:

> Today that's done by hand — a team of court records clerks reading every decision, name by name. Careful work, and slow. The backlog grows, and decisions that are already law wait months to be published.

*Why it earns its 33 words.* One of the five things the course grades is a clear user and a clear trigger moment, and the video didn't have one. The clerk appeared for the first time in Beat B, at the moment the system handed her an escalation — the viewer met the human without ever being told she existed or that she was drowning. Beat B's whole argument is that a person decides; that argument is stronger when the audience already knows who the person is and what her day looks like.

*What it cost.* Paragraph 1 tightened by 5 words, the close cut from 15s to 11s, and the pace fixed at 155 wpm. Net +28 words; the video is now 608 words against 240 seconds and **145 wpm no longer fits**. Beat B's silence dropped from ~3s to ~1.5s.

*Correction carried in.* The v3.2 table said 579 words; measured, it was already 580. The v3 and v3.1 tables were estimates and ran low throughout. Every figure in §1 is now counted from the narration itself.

§1 carries a preference-ordered cut list if 155 wpm won't hold in practice.

---

### A.4 · v3.6 — queue IDs

**The queue now has an ID column, so every navigation instruction uses it.** v3.5 pointed at internal case IDs (`case_04_boundary_signature`) that aren't on screen; the queue shows short IDs — 01, 02, 03, 04, 05, 06, 07a, 07b — and those are what you'll be reading during a take.

- §3's clip list gains a **Queue ID** column and names the ruling caption for each row, so the ID has a visual second confirmation.
- §3's lookup table now keys on the queue ID and carries the caption, the person to land on, and what happens there — one table for everything you need mid-take.
- **Direct URLs added** as a recovery path if a click goes wrong.
- §2.4, §2.5 and §5.2 normalized to queue IDs.

**One thing to be careful about, added to §3.** The Type column looks like it identifies a row and doesn't: 03 and 04 are both *Boundary*, 07a and 07b are both *Edge — learning*. Only the ID is unique.

**A new pre-flight check, added to §2.1.** The queue is the fastest possible confirmation that the state reset worked — eight rows, every Status "To do". If row 05 shows anything else, you have no Beat B. §2.5 now also asks for a screenshot of the clean queue.

No narration changed. §1 budget unaffected.

---

### A.5 · v3.5 — case IDs replace descriptions

**Every case is now identified by its ID, never by a description.** v3.4 and earlier said things like *Queue → "Edge — signature"* and *queue → case_07 **b***. Those labels don't exist on the queue page — nothing there tells you which case MALCOLM HARTLEY is in, so following the instruction meant opening cases until you found him.

- §3 gains a **Case column** on the clip list, and the actions column uses full IDs.
- §3 gains a **person → case lookup table**, so you never have to guess mid-take who lives where.
- §2.4 and §2.5 normalized the same way; `case_07`'s halves are consistently doc **a** / doc **b** rather than A/B.

No narration changed. §1 budget unaffected.

---

### A.6 · v3.4 — pre-flight converted to bash

**Pre-flight §2.1 and §2.2 converted from `cmd` to bash.** `del dev\review_state\*.json` → `rm -f dev/review_state/*.json`, `set` → `export`, Windows path → `/c/...`, and `run.cmd` now invoked as `cmd //c run.cmd` so Git Bash doesn't read `/c` as a path.

Three notes added because they're the ways this actually bites:

- **`rm -f`, not `rm`.** With the directory already empty, bash passes the unmatched glob through literally and `rm` errors on a file that doesn't exist. `del` just shrugged; bash aborts under `set -e`.
- **`export` only reaches processes started from that shell.** Easy to open a second terminal to start the app and silently record in mock mode.
- **WSL is not Git Bash.** Different path prefix, and `run.cmd` won't run at all.

A scripted version of the whole pre-flight, with checks that fail loudly, is in `preflight.sh` — it also adds two checks §2 never had: that `ANTHROPIC_API_KEY` is present, and that port 5000 is free.

No narration changed. §1 budget unaffected.

---

### A.7 · v3.3 — clip 1 swapped to case_01

**Clip 1 now uses `case_01_happy_path`, not `case_04_boundary_signature`.** One change, two reasons.

*It removes a spoiler.* Clip 1 scrolls to the signature block and holds. When that was case_04's document, the viewer was being shown the exact signature block Beat A reveals forty seconds later — so Beat A's *"one of them is in the signatures at the end. Judge, Superior Court"* landed on someone who had already seen it. Using a different document means the opening still teaches that court decisions end with signatures, without burning *this* one. The concept arrives early; the reveal stays intact.

*It fits the narration far better.* The opening says the judge and lawyers stay, and the witness, accused and victim disappear. `case_01` has six people and covers both sides — defendant and testifying officer anonymized; judge, defence lawyer, prosecutor and expert witness preserved. `case_04` has three entities, one of them a company, and contains no witness, no accused and no lawyers at all. The two-color highlight pass has real material now.

Continuity isn't a cost here: the video already cuts across four documents, so no one is tracking a single file through it. And opening on the happy path is the correct framing — establish the normal case, then spend three beats on the hard ones.

**One trap this introduces.** See §3, clip 1 notes: `case_01` contains two witnesses with opposite verdicts.

No narration changed. Word counts and the §1 budget are unaffected.

---

### A.8 · v3.2 — plain-language pass

**Plain-language pass over the spoken narration.** Every term a non-lawyer would stumble on, replaced. Stage directions and section notes keep their jargon — nobody hears those.

| Was | Now |
|---|---|
| ruling | court decision |
| anonymized *(first use)* | the names are taken out |
| the plaintiff | *(cut — see Beat A ✂)* |
| which of the two provisions | which law |
| the appointing order | the paperwork |
| appointed counsel | the child's lawyer |
| substituted / substitute | replaced / a fake name |
| over-redaction | hiding too much |
| omission | missing one |
| zero role-dependent leaks | zero names published that should have been hidden |
| escalates her | hands her to the clerk |
| the signature block | the signatures at the end |
| in the body / a bare name | in the middle of the document / just a name, no title |
| judicial registry | a court's publication office |
| Data-protection compliance as a service | Privacy law, handled |

**Deliberately kept:** *judge, lawyer, witness, accused, victim, clerk, courtroom, guardian* — all plain English already, and they're the subject of the argument. And **role**, which is load-bearing product vocabulary the video spends four minutes defining.

**How far not to go.** Don't strip past this. To judges assessing a legal-tech product, sounding unfamiliar with the domain is its own penalty. The split that works is plain words in the narration, domain vocabulary visible on screen in the app's own labels and trace panel — the viewer hears *"the paperwork doesn't say which law"* while reading a card that says `low confidence · role not determinable`. They get the accessible version and the evidence you know the real one, in the same three seconds. **Don't relabel the UI to match the narration.** The gap between them is doing work.

**Cost: +4 words**, all in the opening. Everything else came out net-neutral or shorter — *"Hiding too much is the mistake we accept. Missing one isn't"* is four words lighter than what it replaced and lands harder.

New word total: **579 words**, measured.

**Correction carried into this version.** The word counts in the v3 and v3.1 budget tables were estimates and they were low — the real total was already 575 at v3.1, not 563. The plain-language pass didn't create the timing problem, it just surfaced it. See §1 for the two ways out.

---

### A.9 · v3.1 — opening rewritten

**Gabriel rewrote the opening.** v3 assumed the viewer already knew that anonymization is mandatory before publication. It isn't obvious — least of all to a US-based judge, for whom it isn't true. v3.1 establishes the jurisdictional premise first, then the role split, then the two cases where the role split inverts.

Three consequences, all paid for inside the 4:00:

1. **The opening grows from 40s to 48s.** Five seconds come from Beat B (which v3 gave slack it was told to spend on silence — it keeps ~3s of it) and three from the close, which held a 24-word line for 18 seconds.
2. **"It's synthetic — the facts rewritten, not just the names" leaves the narration** and becomes an on-screen title card over clip 1. It reads just as well and costs no words. The Discovery-feedback fix is still made, just not aloud.
3. **The bridge line is untouched.** It was the one thing that could not be traded — see §4.

New word total: **563 words at 145 wpm** (v3 was 554, v2 ~508).

---

### A.10 · v3 — faculty feedback imported

v2 was written before the faculty feedback landed in the PRD. That feedback named four architectural decisions as the strongest thing in the project, and v2's narration said one of them. Every change below imports one of those four, or the one fix the Discovery feedback asked for. Nothing else moved: the beats, the cases, the clip list and the pre-flight are v2's.

| # | Faculty said | v2 narration | v3 |
|---|---|---|---|
| 1 | LLM gets exactly one decision; everything else deterministic, so "why was this hidden" traces to a role plus a written rule, never the model | absent — bridge said "decides only their role" but not what that buys | **rewritten bridge**, 0:00–0:40 |
| 2 | Not putting the document in context is a constraint chosen to keep the loop honest — otherwise the search tool is theatre | absent — Beat A shows a tool call with no reason it was necessary | **added to Beat A** |
| 3 | The memory boundary is the sharpest privacy thinking here — a persisted real→substitute map rebuilds a cross-document identifier | absent | **added to Beat C** |
| 4 | Answer keys require the tool calls and the exact escalation count, so a case can't pass by luck | absent — payoff read raw scores | **added to the payoff** |
| 5 | *(Discovery fix)* scenario facts rewritten, not just identifiers | absent | **one clause, 0:00** |

The 46 words v3 added were paid for, not appended — two cuts fund them, both marked ✂ below.
