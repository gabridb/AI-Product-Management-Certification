/* site/app.js — renderer + interaction logic for the static demo.
   No framework, no build step, no network calls: everything it reads comes
   from site/data.js, embedded at load time. Markup/class names are copied
   from templates/partials/*.html so this renders identically to the real
   review screen (see site/style.css's header comment). */

(function () {
  "use strict";

  // Mutable per-case state, seeded from DEMO_CASES and never touching the
  // read-only data module itself, so re-entering a case resets nothing that
  // was already decided in this session.
  const state = {};
  for (const id in DEMO_CASES) {
    const c = DEMO_CASES[id];
    state[id] = {
      status: "to_do", // to_do | approved
      entities: c.entities.map((e) => ({
        canonical: e.canonical,
        bucket: e.bucket,
        role: e.role || null,
        confidence: e.confidence || null,
        substitute: e.substitute || null,
        corrected: false,
      })),
    };
  }
  let learningApplied = false; // case_07a's correction was made in this session

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  // ---- Entity text matching -------------------------------------------------
  // Finds every case-sensitive occurrence of an entity's canonical name and its
  // recorded variants, longest string first so a shorter variant (e.g. bare
  // "OKONKWO") never claims characters already inside a longer match (e.g.
  // "ADAEZE OKONKWO"). This is the client-side analogue of core/replace.py's
  // job — matching, not judgment.
  function findSpans(text, canonical, variants) {
    const needles = [canonical, ...(variants || [])].sort((a, b) => b.length - a.length);
    const claimed = []; // [start, end)
    const spans = [];
    for (const needle of needles) {
      let from = 0;
      while (true) {
        const at = text.indexOf(needle, from);
        if (at === -1) break;
        const end = at + needle.length;
        from = end;
        const overlaps = claimed.some(([s, e]) => at < e && end > s);
        if (!overlaps) {
          claimed.push([at, end]);
          spans.push({ start: at, end, matched: needle });
        }
      }
    }
    return spans;
  }

  function renderDocument(caseData, caseState) {
    const text = caseData.document;
    let allSpans = [];
    caseData.entities.forEach((entity, idx) => {
      const es = caseState.entities[idx];
      const spans = findSpans(text, entity.canonical, entity.variants);
      spans.forEach((sp) => allSpans.push({ ...sp, entityIdx: idx, es, entity }));
    });
    allSpans.sort((a, b) => a.start - b.start);

    let out = "";
    let cursor = 0;
    let firstSpanId = null;
    allSpans.forEach((sp, i) => {
      out += escapeHtml(text.slice(cursor, sp.start));
      const anchorId = `entity-${sp.entityIdx}-${i}`;
      if (!firstSpanId) firstSpanId = null;
      let cls = "chip ";
      let shown = sp.matched;
      if (sp.es.bucket === "anonymized") {
        cls += "chip--anonymized";
        shown = sp.es.substitute || sp.matched;
      } else if (sp.es.bucket === "escalated") {
        const color = "red"; // every escalation in this demo is low_confidence
        cls += `chip--escalated chip--${color}`;
      } else {
        cls += "chip--kept";
      }
      out += `<span class="${cls}" id="${anchorId}">${escapeHtml(shown)}</span>`;
      cursor = sp.end;
    });
    out += escapeHtml(text.slice(cursor));
    return out;
  }

  // ---- Sidebar cards ----------------------------------------------------
  function usesLabel(n) {
    return `${n} use${n === 1 ? "" : "s"}`;
  }

  function countUses(caseData, idx) {
    const entity = caseData.entities[idx];
    return findSpans(caseData.document, entity.canonical, entity.variants).length;
  }

  function cardAnonymized(caseData, idx) {
    const entity = caseData.entities[idx];
    const es = state[caseData.id].entities[idx];
    const badge = es.confidence === "high"
      ? '<span class="badge badge--high">High</span>'
      : '<span class="badge badge--low">Low</span>';
    const uses = countUses(caseData, idx);
    const roleLabel = (es.role || "").replace(/_/g, " ");
    let correctBtn = "";
    if (entity.correctable && !es.corrected) {
      correctBtn = `
        <div class="actions">
          <button class="btn btn-secondary" onclick="AnonDemo.correctRole('${caseData.id}', ${idx})">Correct role → judge</button>
          <a href="#entity-${idx}-0" class="btn btn-tertiary">Jump to →</a>
        </div>`;
    } else {
      correctBtn = `<div class="actions"><a href="#entity-${idx}-0" class="btn btn-tertiary">Jump to →</a></div>`;
    }
    return `
      <div class="entity-row" id="card-${idx}">
        <div class="mapping">
          <span>${escapeHtml(entity.canonical)}</span>
          <span>→</span>
          <span class="chip chip--anonymized">${escapeHtml(es.substitute)}</span>
          ${badge}
        </div>
        <div class="meta">${usesLabel(uses)} · ${escapeHtml(roleLabel)}</div>
        ${correctBtn}
      </div>`;
  }

  function cardKept(caseData, idx) {
    const entity = caseData.entities[idx];
    const es = state[caseData.id].entities[idx];
    const uses = countUses(caseData, idx);
    const roleLabel = (es.role || "").replace(/_/g, " ");
    let learnedNote = "";
    if (entity.learnedFrom) {
      learnedNote = `<div class="desc">Classified correctly on the first attempt — the pattern learned from ${escapeHtml(entity.learnedFrom)}, no help needed here.</div>`;
    }
    return `
      <div class="entity-row" id="card-${idx}">
        <div class="mapping">
          <span style="font-weight:600">${escapeHtml(entity.canonical)}</span>
          <span class="chip chip--kept">kept visible</span>
        </div>
        <div class="meta">${usesLabel(uses)} · ${escapeHtml(roleLabel)}</div>
        ${learnedNote}
        <div class="actions"><a href="#entity-${idx}-0" class="btn btn-tertiary">Jump to →</a></div>
      </div>`;
  }

  function cardEscalated(caseData, idx) {
    const entity = caseData.entities[idx];
    const uses = countUses(caseData, idx);
    const roles = entity.detectedRoles || [];
    const options = PRECEDENCE.map(
      (r) => `<option value="${r}" ${roles.includes(r) ? "selected" : ""}>${r.replace(/_/g, " ")}</option>`
    ).join("");
    return `
      <div class="entity-row entity-row--red" id="card-${idx}">
        <div class="mapping">
          <span style="font-weight:600">${escapeHtml(entity.canonical)}</span>
          <span class="chip chip--escalated chip--red">${entity.escalation.category.replace(/_/g, " ")}</span>
        </div>
        <div class="desc">${escapeHtml(entity.escalation.reason)}</div>
        <div class="meta">${usesLabel(uses)} · ${roles.map((r) => r.replace(/_/g, " ")).join(", ")}</div>
        <div class="actions">
          <select id="role-select-${caseData.id}-${idx}">${options}</select>
          <button class="btn btn-secondary" onclick="AnonDemo.resolveEscalation('${caseData.id}', ${idx})">Resolve</button>
          <a href="#entity-${idx}-0" class="btn btn-tertiary">Jump to →</a>
        </div>
      </div>`;
  }

  function cardFor(caseData, idx) {
    const es = state[caseData.id].entities[idx];
    if (es.bucket === "anonymized") return cardAnonymized(caseData, idx);
    if (es.bucket === "kept") return cardKept(caseData, idx);
    return cardEscalated(caseData, idx);
  }

  // ---- Review screen ------------------------------------------------------
  function tracePanel(caseData) {
    const entity = caseData.entities.find((e) => e.trace);
    if (!entity) return "";
    const t = entity.trace;
    return `
      <div class="trace-panel">
        <div class="eyebrow">Agent reasoning — ${escapeHtml(entity.canonical)}</div>
        <div class="trace-note" style="margin:8px 0 12px;border:none;padding:0;color:#d7dbd2">
          Recorded from the live run. The shipped review screen doesn't surface this
          trace today — shown here so the reasoning is visible, not implied.
        </div>
        <div>${escapeHtml(t.firstPass)}</div>
        <div style="margin-top:10px" class="tool-call">${escapeHtml(t.toolCall)}</div>
        <div>${escapeHtml(t.toolResult)}</div>
        <div class="trace-note">Conclusion: ${escapeHtml(t.conclusion)}</div>
      </div>`;
  }

  function patternCallout(caseData) {
    const entity = caseData.entities.find((e) => e.correction);
    if (!entity) return "";
    const es = state[caseData.id].entities[caseData.entities.indexOf(entity)];
    if (!es.corrected) return "";
    return `
      <div class="pattern-callout">
        <div class="eyebrow">Learned pattern — written by the correction, not by hand</div>
        <div style="margin-top:6px">“${escapeHtml(entity.correction.pattern)}”</div>
        <div class="trace-note" style="border:none;padding:0;margin-top:8px;color:var(--body)">
          No name in it — checked by code before it can be stored. This is what document B
          reads next.
        </div>
      </div>`;
  }

  function publishSection(caseData) {
    const cs = state[caseData.id];
    const stillEscalated = cs.entities.some((e) => e.bucket === "escalated");
    if (cs.status === "approved") {
      return `
        <div class="sidebar-section">
          <div class="btn btn-primary" style="width:100%;pointer-events:none;opacity:0.7">Approved</div>
          <p class="disclaimer">
            Sign-off logged as clerk clerk.demo<br>
            <a href="javascript:void(0)" onclick="AnonDemo.downloadAudit('${caseData.id}')" class="btn btn-tertiary" style="margin-top:8px">Download audit log</a>
          </p>
        </div>`;
    }
    if (stillEscalated) {
      return `
        <div class="sidebar-section">
          <div class="btn btn-primary" style="width:100%;pointer-events:none;opacity:0.5" title="Resolve every escalation before approving">Approve and send to Registry</div>
          <p class="disclaimer">Escalations still pending — resolve them before approving.</p>
        </div>`;
    }
    // Only case_05 has a scripted approve action in this demo.
    if (caseData.entities.some((e) => e.escalation)) {
      return `
        <div class="sidebar-section">
          <button class="btn btn-primary" style="width:100%" onclick="AnonDemo.approve('${caseData.id}')">Approve and send to Registry</button>
          <p class="disclaimer">AI can make mistakes. Review important information.</p>
        </div>`;
    }
    return "";
  }

  function renderReview(caseId) {
    const caseData = DEMO_CASES[caseId];
    if (!caseData) return renderNotFound();
    const cs = state[caseId];
    const cards = caseData.entities.map((_, idx) => cardFor(caseData, idx)).join("");
    const anonymizedCount = cs.entities.filter((e) => e.bucket === "anonymized").length;
    const keptCount = cs.entities.filter((e) => e.bucket === "kept").length;
    const escalatedCount = cs.entities.filter((e) => e.bucket === "escalated").length;

    const pairNote = caseData.pairWith
      ? `<p style="margin:8px 0 0;font-size:13px;color:var(--mute)">Part of a learning pair — <a href="#/review/${caseData.pairWith}">${caseData.pairWith === "case_07b" ? "see document B →" : "← back to document A"}</a></p>`
      : "";

    document.getElementById("app").innerHTML = `
      <span class="beat-tag">${escapeHtml(caseData.beatLabel)}</span>
      <div style="display:flex;align-items:flex-end;justify-content:space-between;gap:16px;flex-wrap:wrap;margin-bottom:24px">
        <div>
          <span class="pill pill--done" style="margin-bottom:12px">${escapeHtml(caseData.typeLabel)}</span>
          <h1 style="margin:0;font-size:32px;font-weight:600;letter-spacing:-0.96px;line-height:1.2">Case No. ${escapeHtml(caseData.caseNumber)}</h1>
          <p style="margin:8px 0 0;font-size:16px;color:var(--body)">${escapeHtml(caseData.court)}</p>
          ${pairNote}
        </div>
        <span class="pill ${cs.status === "approved" ? "pill--done" : "pill--todo"}">${cs.status === "approved" ? "Done" : "To do"}</span>
      </div>

      <main class="review-grid">
        <div id="document-pane" class="doc-pane">${renderDocument(caseData, cs)}</div>
        <aside id="sidebar">
          <div class="sidebar-section">
            <div class="eyebrow">AI decisions — review</div>
            <div style="display:flex;gap:14px;font-size:12px;color:var(--body);font-weight:600;flex-wrap:wrap">
              <span><span class="chip chip--anonymized">&nbsp;&nbsp;</span> Anonymized</span>
              <span><span class="chip chip--kept">&nbsp;&nbsp;</span> Kept visible</span>
            </div>
            <div style="display:flex;gap:10px;flex-wrap:wrap;font-size:13px">
              <span style="font-weight:600;display:flex;align-items:center;gap:6px">Anonymized <span class="badge badge--high">${anonymizedCount}</span></span>
              <span style="font-weight:600;display:flex;align-items:center;gap:6px">Kept visible <span class="pill pill--todo">${keptCount}</span></span>
              ${escalatedCount ? `<span style="font-weight:600;display:flex;align-items:center;gap:6px">Escalations <span class="pill pill--progress">${escalatedCount}</span></span>` : ""}
            </div>
            ${cards}
          </div>
          ${tracePanel(caseData)}
          ${patternCallout(caseData)}
          ${publishSection(caseData)}
        </aside>
      </main>
      <p class="disclaimer">AI can make mistakes. Review important information.</p>
    `;
    setNavActive();
  }

  function renderNotFound() {
    document.getElementById("app").innerHTML = `<p>Case not found. <a href="#/">Back to queue</a></p>`;
  }

  // ---- Interactions ---------------------------------------------------------
  function resolveEscalation(caseId, idx) {
    const select = document.getElementById(`role-select-${caseId}-${idx}`);
    const role = select.value;
    const cs = state[caseId];
    const es = cs.entities[idx];
    const entity = DEMO_CASES[caseId].entities[idx];
    es.role = role;
    if (role === (entity.resolveTo || (entity.detectedRoles || [])[0])) {
      // Resolving to the role the agent already detected teaches nothing new.
      es.substitute = entity.resolvedSubstitute || null;
    } else {
      // A different role than detected — still resolved, just no recorded
      // substitute for this off-script path in the demo's real source data.
      es.substitute = entity.resolvedSubstitute || "Substituted name";
    }
    es.bucket = aboveBoundary(role) ? "anonymized" : "kept";
    renderReview(caseId);
  }

  function approve(caseId) {
    state[caseId].status = "approved";
    renderReview(caseId);
  }

  function correctRole(caseId, idx) {
    const cs = state[caseId];
    const es = cs.entities[idx];
    const entity = DEMO_CASES[caseId].entities[idx];
    es.role = entity.correction.toRole;
    es.bucket = aboveBoundary(entity.correction.toRole) ? "anonymized" : "kept";
    es.corrected = true;
    learningApplied = true;
    renderReview(caseId);
  }

  function downloadAudit(caseId) {
    const caseData = DEMO_CASES[caseId];
    const cs = state[caseId];
    const record = {
      case_id: caseId,
      case_number: caseData.caseNumber,
      approved_by: "clerk.demo",
      entities: caseData.entities.map((e, i) => ({
        entity: e.canonical,
        role: cs.entities[i].role,
        verdict: cs.entities[i].bucket === "anonymized" ? "must-anonymize" : "must-not-touch",
        substitute: cs.entities[i].substitute || null,
      })),
      note: "Demo audit log — a static reconstruction of the real download the review screen produces, for illustration only.",
    };
    const blob = new Blob([JSON.stringify(record, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${caseId}_audit_log.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  // ---- Queue screen -----------------------------------------------------
  function renderQueue() {
    const rows = DEMO_QUEUE_ORDER.map((id) => {
      const c = DEMO_CASES[id];
      const cs = state[id];
      const entityCount = c.entities.length;
      const statusPill = cs.status === "approved"
        ? '<span class="pill pill--done">Done</span>'
        : '<span class="pill pill--todo">To do</span>';
      const btnLabel = cs.status === "approved" ? "View" : "Start review";
      return `
        <div style="display:grid;grid-template-columns:2.4fr 1.1fr 1fr 1.1fr;gap:16px;padding:16px 24px;border-top:1px solid var(--canvas-soft);font-size:14px;align-items:center">
          <div>
            <div style="font-weight:600">${escapeHtml(c.queueTitle)}</div>
            <div style="font-size:13px;color:var(--mute);margin-top:2px">Case ${escapeHtml(c.caseNumber)} · ${escapeHtml(c.beatLabel)}</div>
          </div>
          <span style="color:var(--body)">${escapeHtml(c.typeLabel)}</span>
          <span><span style="font:600 12px 'Inter';background:var(--canvas-soft);border-radius:6px;padding:2px 8px">${entityCount}</span></span>
          <span style="display:flex;align-items:center;justify-content:space-between;gap:8px">
            ${statusPill}
            <a href="#/review/${id}" class="btn btn-secondary">${btnLabel}</a>
          </span>
        </div>`;
    }).join("");

    document.getElementById("app").innerHTML = `
      <div style="margin-bottom:24px">
        <h1 style="margin:0;font-size:32px;font-weight:600;letter-spacing:-0.96px">Queue</h1>
        <p style="margin:8px 0 0;font-size:16px;color:var(--body)">
          A curated 4-row slice of the real 7-case evaluation corpus — the three
          beats worth watching. <a href="#/metrics">See the full scoreboard →</a>
        </p>
      </div>
      <div class="card" style="overflow:hidden">
        <div style="display:grid;grid-template-columns:2.4fr 1.1fr 1fr 1.1fr;gap:16px;padding:14px 24px;font-size:12px;font-weight:600;letter-spacing:0.05em;color:var(--mute);text-transform:uppercase">
          <span>Ruling</span><span>Type</span><span>Entities</span><span>Status</span>
        </div>
        ${rows}
      </div>
      <p class="disclaimer">AI can make mistakes. Review important information.</p>
    `;
    setNavActive();
  }

  // ---- Metrics screen -----------------------------------------------------
  function renderMetrics() {
    document.getElementById("app").innerHTML = `
      <div style="margin-bottom:8px">
        <h1 style="margin:0;font-size:32px;font-weight:600;letter-spacing:-0.96px">Scoreboard</h1>
        <p style="margin:8px 0 0;font-size:16px;color:var(--body)">
          The real numbers from the accepted evaluation run —
          <code>anthropic/claude-sonnet-4.6</code>, N=3, graded against 7 hand-signed
          answer keys.
        </p>
      </div>
      <div class="scoreboard-grid">
        <div class="scoreboard-tile">
          <div class="value">6 / 7</div>
          <div class="label">cases PASS</div>
          <div class="note">Case 7 fails exactly as designed — a bare corpus run has no clerk to trigger the learning cycle. Beat C, on this site, shows what changes once one does.</div>
        </div>
        <div class="scoreboard-tile">
          <div class="value">0%</div>
          <div class="label">role-dependent leak rate</div>
          <div class="note">The number held at zero: a real name reaching a published document, on the entities where that's the whole question.</div>
        </div>
        <div class="scoreboard-tile">
          <div class="value">91%</div>
          <div class="label">resolved with no human (20 / 22)</div>
          <div class="note">The agent investigates only the hard 20%; the rest resolve on the first pass.</div>
        </div>
        <div class="scoreboard-tile">
          <div class="value">$1.79</div>
          <div class="label">total cost, full 7-case corpus</div>
          <div class="note">136 model calls. Over-redaction — hiding a name that didn't need to hide — is the direction this system accepts; omission is the one it doesn't.</div>
        </div>
      </div>
      <p class="disclaimer" style="margin-top:24px">
        Full run history lives in <code>dev/runs.csv</code> in the source repo, linked below.
      </p>
    `;
    setNavActive();
  }

  // ---- Routing --------------------------------------------------------------
  function setNavActive() {
    document.querySelectorAll(".nav-bar nav a").forEach((a) => a.classList.remove("active"));
    const hash = location.hash || "#/";
    let key = "queue";
    if (hash.startsWith("#/metrics")) key = "metrics";
    const el = document.querySelector(`.nav-bar nav a[data-nav="${key}"]`);
    if (el) el.classList.add("active");
  }

  // gtag's automatic page_view is switched off in index.html (send_page_view:
  // false) because this is a single hash-routed page — every real navigation
  // happens here, not as a browser page load, so this is the only place a
  // page_view can fire from.
  function trackPageView(hash) {
    if (typeof gtag !== "function") return;
    gtag("event", "page_view", {
      page_path: hash,
      page_title: document.title,
      page_location: location.href,
    });
  }

  function route() {
    const hash = location.hash || "#/";
    const reviewMatch = hash.match(/^#\/review\/(.+)$/);
    if (reviewMatch) {
      renderReview(reviewMatch[1]);
    } else if (hash.startsWith("#/metrics")) {
      renderMetrics();
    } else {
      renderQueue();
    }
    window.scrollTo(0, 0);
    trackPageView(hash);
  }

  window.addEventListener("hashchange", route);
  window.addEventListener("DOMContentLoaded", route);

  window.AnonDemo = { resolveEscalation, approve, correctRole, downloadAudit };
})();
