const state = {
  events: [],
  revisions: [],
  reminders: [],
  stats: null,
  presets: [],
  searchQuery: "",
  activeFilter: "all",
  currentProposal: null,
  batchProposals: [],
  activeBatchIndex: 0,
  appliedProposalIds: new Set(),
  lastAnalyzePayload: null,
  lastShortcutsTrigger: null,
  lastEditEventId: null,
  lastRemotePreview: null,
  lastRemoteReconcile: null,
  lastRemotePushId: null,
};

const FIELD_LABELS = {
  start_at: "Ngày & giờ bắt đầu",
  end_at: "Giờ kết thúc",
  location: "Địa điểm",
  status: "Trạng thái",
  notes: "Ghi chú",
  summary: "Tiêu đề",
  relative_reminder_minutes: "Nhắc việc tương đối (riêng biệt)",
  timezone: "Múi giờ",
  conflict: "Xung đột hội thoại",
  confirmation: "Xác nhận chốt",
};

const OUTCOME_META = {
  PROPOSE_UPDATE: { label: "Đề xuất cập nhật", cls: "pill-change" },
  PROPOSE_CANCEL: { label: "Đề xuất hủy lịch", cls: "pill-cancel" },
  NO_CHANGE: { label: "Không đổi", cls: "pill-keep" },
  NEEDS_CLARIFICATION: { label: "Cần hỏi lại", cls: "pill-ask" },
};

const THEME_STORAGE_KEY = "slotmend_theme";

function applyTheme(theme, persist = false) {
  const normalized = theme === "dark" ? "dark" : "light";
  document.documentElement.dataset.theme = normalized;
  const btn = $("btn-theme-toggle");
  if (btn) {
    const isDark = normalized === "dark";
    btn.setAttribute("aria-pressed", isDark ? "true" : "false");
    btn.textContent = isDark ? "Giao diện: Tối" : "Giao diện: Sáng";
  }
  if (persist) {
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, normalized);
    } catch {
      // Ignore storage restrictions in private contexts
    }
  }
}

function initTheme() {
  let saved = "light";
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (stored === "dark" || stored === "light") {
      saved = stored;
    }
  } catch {
    saved = "light";
  }
  applyTheme(saved, false);
}

function toggleTheme() {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  applyTheme(next, true);
  showToast(
    next === "dark"
      ? "Đã bật giao diện Tối (WCAG 2.1 AA · lưu cục bộ trên trình duyệt)."
      : "Đã chuyển về giao diện Sáng (lưu cục bộ trên trình duyệt)."
  );
}

const $ = (id) => document.getElementById(id);

function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatVnDateTime(iso) {
  if (!iso) return "";
  const days = ["Chủ Nhật", "Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy"];
  // Preserve the event's own wall-clock date/time from ISO-8601 (timezone-independent across OS locales)
  const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
  if (m) {
    const yyyy = Number(m[1]);
    const mm = Number(m[2]);
    const dd = Number(m[3]);
    const utcDate = new Date(Date.UTC(yyyy, mm - 1, dd));
    const wd = days[utcDate.getUTCDay()];
    return `${wd}, ${m[3]}/${m[2]}/${m[1]} ${m[4]}:${m[5]}`;
  }
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const wd = days[dt.getDay()];
  const dd = String(dt.getDate()).padStart(2, "0");
  const mm = String(dt.getMonth() + 1).padStart(2, "0");
  const yyyy = dt.getFullYear();
  const hh = String(dt.getHours()).padStart(2, "0");
  const mi = String(dt.getMinutes()).padStart(2, "0");
  return `${wd}, ${dd}/${mm}/${yyyy} ${hh}:${mi}`;
}

function formatSnapshotValue(field, val) {
  if (val === null || val === undefined || val === "") return "(Trống)";
  if (field === "start_at" || field === "end_at") return formatVnDateTime(String(val));
  if (field === "relative_reminder_minutes") return `Trước ${val} phút`;
  return String(val);
}

function showToast(msg) {
  const el = $("status-toast");
  el.textContent = msg;
  el.classList.remove("hidden");
}

function foldVietnamese(text) {
  return String(text ?? "")
    .replaceAll("đ", "d")
    .replaceAll("Đ", "D")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

function showImportReport(res) {
  const el = $("import-report");
  const parts = [
    `Nhập mới: ${res.imported_count}`,
    `Cập nhật: ${res.updated_count}`,
    `Giữ nguyên: ${res.unchanged_count}`,
  ];
  if (res.unsupported_count > 0) {
    parts.push(`Chưa hỗ trợ (chỉ đọc): ${res.unsupported_count}`);
  }
  if (res.malformed_count > 0) {
    parts.push(`Lỗi định dạng: ${res.malformed_count}`);
  }
  if (res.import_conflicts && res.import_conflicts.length > 0) {
    parts.push(`Xung đột sẵn có: ${res.import_conflicts.length}`);
  }
  let html = `<strong>Kết quả nhập lịch:</strong> ${escapeHtml(parts.join(" · "))}`;
  if (res.issues && res.issues.length > 0) {
    html += "<ul>";
    for (const iss of res.issues) {
      html += `<li>[${escapeHtml(iss.kind)}] ${escapeHtml(iss.summary || iss.uid || "Tệp")}: ${escapeHtml(iss.message)}</li>`;
    }
    html += "</ul>";
  }
  if (res.import_conflicts && res.import_conflicts.length > 0) {
    html += `<div class="event-meta"><strong>Cảnh báo xung đột sau khi nhập (không tự dời lịch):</strong><ul>`;
    for (const c of res.import_conflicts) {
      html += `<li>${escapeHtml(c.message)}</li>`;
    }
    html += "</ul></div>";
  }
  el.innerHTML = html;
  el.classList.remove("hidden");
}

async function apiJson(url, options = {}) {
  const resp = await fetch(url, options);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `Lỗi HTTP ${resp.status}`);
  }
  return data;
}

async function refreshHealth() {
  const health = await apiJson("/api/health");
  const badge = $("engine-badge");
  const parts = ["Quy tắc (mặc định)"];
  if (health.ollama_available) parts.push("Ollama sẵn sàng");
  if (health.ocr_available) parts.push("OCR ảnh cục bộ sẵn sàng");
  badge.textContent = parts.join(" · ");
}

async function refreshEventsAndRevisions() {
  const [events, revisions, reminders, stats] = await Promise.all([
    apiJson("/api/events"),
    apiJson("/api/revisions"),
    apiJson("/api/reminders/upcoming?within_minutes=14400").catch(() => []),
    apiJson("/api/calendar/stats").catch(() => null),
  ]);
  state.events = events;
  state.revisions = revisions;
  state.reminders = Array.isArray(reminders) ? reminders : [];
  state.stats = stats;
  renderEvents();
  renderRevisions();
  renderReminders();
  renderStats();
}

function renderStats() {
  const countEl = $("stats-conflict-count");
  const bodyEl = $("stats-body");
  if (!countEl || !bodyEl) return;
  const s = state.stats;
  if (!s || s.total_events === 0) {
    countEl.textContent = "0";
    bodyEl.innerHTML = `<p class="event-meta">Chưa có dữ liệu lịch để thống kê.</p>`;
    return;
  }
  countEl.textContent = String(s.conflict_count || 0);
  const conflictHtml =
    s.conflict_pairs && s.conflict_pairs.length > 0
      ? `<div class="alert alert-danger"><strong>Phát hiện ${s.conflict_pairs.length} cặp lịch trùng giờ:</strong><ul>` +
        s.conflict_pairs.map((c) => `<li>${escapeHtml(c.message)}</li>`).join("") +
        `</ul></div>`
      : `<p class="event-meta">Không phát hiện cặp sự kiện trùng giờ nào.</p>`;
  const tzWarn =
    s.floating_timezone_events > 0
      ? `<p class="event-meta">Lưu ý: có ${s.floating_timezone_events} sự kiện thiếu múi giờ gốc (floating).</p>`
      : "";
  bodyEl.innerHTML = `
    <div class="stats-grid">
      <div class="stat-card"><div class="stat-value">${s.active_events}/${s.total_events}</div><div class="stat-label">Hiệu lực / Tổng</div></div>
      <div class="stat-card"><div class="stat-value">${s.total_scheduled_hours}h</div><div class="stat-label">Tổng giờ hẹn</div></div>
      <div class="stat-card"><div class="stat-value">${s.events_with_reminders}</div><div class="stat-label">Có nhắc việc</div></div>
      <div class="stat-card"><div class="stat-value">${escapeHtml(s.busiest_weekday || "—")}</div><div class="stat-label">Ngày bận nhất</div></div>
    </div>
    ${tzWarn}
    ${conflictHtml}
  `;
}

function renderReminders() {
  const countEl = $("reminder-count");
  const listEl = $("reminder-list");
  if (!countEl || !listEl) return;
  countEl.textContent = String(state.reminders.length);
  if (!state.reminders.length) {
    listEl.innerHTML = `<li class="event-meta">Chưa có nhắc việc nào trong 10 ngày tới.</li>`;
    return;
  }
  listEl.innerHTML = state.reminders
    .slice(0, 12)
    .map((r) => {
      const kindTag =
        r.kind === "RELATIVE"
          ? `<span class="tag tag-reminder">Nhắc tương đối (-${r.offset_minutes}p)</span>`
          : `<span class="tag tag-fixed-reminder">Nhắc cố định (-${r.offset_minutes}p)</span>`;
      const firedTag = r.already_fired
        ? `<span class="tag tag-fixed-reminder">Đã báo</span>`
        : "";
      const snoozeTag = r.snoozed_until
        ? `<span class="tag tag-reminder">Đã hoãn</span>`
        : "";
      return `
        <li class="reminder-item">
          <div><strong>${escapeHtml(r.summary)}</strong></div>
          <div class="event-meta">Nhắc lúc: ${escapeHtml(formatVnDateTime(r.fire_at))} · Cuộc hẹn: ${escapeHtml(formatVnDateTime(r.event_start_at))}</div>
          ${r.location ? `<div class="event-meta">Địa điểm: ${escapeHtml(r.location)}</div>` : ""}
          <div class="btn-row">
            ${kindTag}${snoozeTag}${firedTag}
            <button type="button" class="btn btn-secondary btn-small btn-rem-snooze" data-key="${escapeHtml(r.reminder_key)}" aria-label="Tạm hoãn nhắc việc ${escapeHtml(r.summary)} thêm 15 phút">Hoãn 15p</button>
            <button type="button" class="btn btn-secondary btn-small btn-rem-dismiss" data-key="${escapeHtml(r.reminder_key)}" aria-label="Đánh dấu xong nhắc việc ${escapeHtml(r.summary)}">Đã xong</button>
          </div>
        </li>
      `;
    })
    .join("");

  for (const btn of listEl.querySelectorAll(".btn-rem-snooze")) {
    btn.addEventListener("click", async () => {
      try {
        const res = await apiJson("/api/reminders/snooze", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reminder_key: btn.dataset.key, snooze_minutes: 15 }),
        });
        showToast(res.message);
        await refreshEventsAndRevisions();
      } catch (err) {
        showToast(`Lỗi tạm hoãn nhắc việc: ${err.message}`);
      }
    });
  }
  for (const btn of listEl.querySelectorAll(".btn-rem-dismiss")) {
    btn.addEventListener("click", async () => {
      try {
        const res = await apiJson("/api/reminders/dismiss", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reminder_key: btn.dataset.key }),
        });
        showToast(res.message);
        await refreshEventsAndRevisions();
      } catch (err) {
        showToast(`Lỗi bỏ qua nhắc việc: ${err.message}`);
      }
    });
  }
}

function renderEvents() {
  const list = $("event-list");
  const statusEl = $("event-count-status");
  if (!state.events.length) {
    statusEl.textContent = "";
    list.innerHTML = `<li class="empty-state">Chưa có lịch. Hãy nhập tệp .ics cục bộ hoặc bấm "Nạp dữ liệu mẫu".</li>`;
    return;
  }
  const q = foldVietnamese(state.searchQuery.trim());
  const visible = state.events.filter((ev) => {
    if (state.activeFilter === "active" && ev.status === "CANCELLED") return false;
    if (state.activeFilter === "cancelled" && ev.status !== "CANCELLED") return false;
    if (state.activeFilter === "recurring" && !ev.is_recurring) return false;
    if (state.activeFilter === "reminder") {
      const hasRem =
        (ev.relative_reminder_minutes !== null && ev.relative_reminder_minutes !== undefined) ||
        (ev.fixed_reminders && ev.fixed_reminders.length > 0);
      if (!hasRem) return false;
    }
    if (q) {
      const hay = foldVietnamese(`${ev.summary || ""} ${ev.location || ""} ${ev.notes || ""}`);
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  statusEl.textContent =
    q || state.activeFilter !== "all"
      ? `Hiển thị ${visible.length}/${state.events.length} cuộc hẹn khớp bộ lọc`
      : `Tổng cộng ${state.events.length} cuộc hẹn`;

  if (!visible.length) {
    list.innerHTML = `<li class="empty-state">Không có cuộc hẹn nào khớp từ khóa "${escapeHtml(state.searchQuery)}".</li>`;
    return;
  }

  list.innerHTML = visible
    .map((ev) => {
      const tags = [];
      if (ev.is_recurring) {
        tags.push(`<span class="tag tag-recurring">Lặp lại · Chỉ đọc</span>`);
      }
      if (ev.recurrence_id) {
        tags.push(`<span class="tag tag-reminder">Ngoại lệ 1 buổi (RECURRENCE-ID)</span>`);
      }
      if (ev.status === "CANCELLED") {
        tags.push(`<span class="tag tag-cancelled">Đã hủy</span>`);
      }
      if (ev.relative_reminder_minutes !== null && ev.relative_reminder_minutes !== undefined) {
        tags.push(`<span class="tag tag-reminder">Nhắc tương đối: -${ev.relative_reminder_minutes}p</span>`);
      }
      if (ev.fixed_reminders && ev.fixed_reminders.length > 0) {
        tags.push(`<span class="tag tag-fixed-reminder">${ev.fixed_reminders.length} nhắc cố định (giữ nguyên)</span>`);
      }
      const editBtn = ev.is_recurring
        ? ""
        : `<div class="event-actions"><button type="button" class="btn btn-secondary btn-small btn-edit-ev" data-id="${escapeHtml(ev.id)}" aria-label="Sửa cuộc hẹn ${escapeHtml(ev.summary)}">Sửa</button><button type="button" class="btn btn-secondary btn-small btn-itip-ev" data-id="${escapeHtml(ev.id)}" aria-label="Xuất tệp cập nhật iTIP RFC 5546 cho ${escapeHtml(ev.summary)}">iTIP</button></div>`;
      return `
        <li class="event-item ${ev.status === "CANCELLED" ? "is-cancelled" : ""}" data-uid="${escapeHtml(ev.uid)}">
          <div class="event-top">
            <div>
              <div class="event-title">${escapeHtml(ev.summary)}</div>
              <div class="event-meta">${escapeHtml(formatVnDateTime(ev.start_at))}</div>
              ${ev.location ? `<div class="event-meta">Địa điểm: ${escapeHtml(ev.location)}</div>` : ""}
              ${ev.notes ? `<div class="event-meta">Ghi chú: ${escapeHtml(ev.notes)}</div>` : ""}
            </div>
            ${editBtn}
          </div>
          ${tags.length ? `<div class="btn-row">${tags.join("")}</div>` : ""}
        </li>
      `;
    })
    .join("");

  for (const btn of list.querySelectorAll(".btn-edit-ev")) {
    btn.addEventListener("click", () => openEditModal(btn.dataset.id));
  }
  for (const btn of list.querySelectorAll(".btn-itip-ev")) {
    btn.addEventListener("click", () => exportItipForEvent(btn.dataset.id));
  }
}

async function exportItipForEvent(eventId) {
  try {
    const res = await apiJson("/api/calendar/export-itip", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event_id: eventId, method: "AUTO" }),
    });
    const blob = new Blob([res.ics_content], { type: "text/calendar;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = res.filename || "slotmend-itip.ics";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    showToast(res.warning);
  } catch (err) {
    showToast(`Lỗi xuất iTIP: ${err.message}`);
  }
}

function renderRevisions() {
  const active = state.revisions.filter((r) => !r.undone && r.action !== "UNDO");
  $("revision-count").textContent = String(active.length);
  const undoBtn = $("btn-undo");
  if (undoBtn) {
    const hasUndo = active.length > 0;
    undoBtn.disabled = !hasUndo;
    undoBtn.setAttribute("aria-disabled", hasUndo ? "false" : "true");
    undoBtn.textContent = hasUndo
      ? `Hoàn tác (${active.length}) (Alt+Z)`
      : "Hoàn tác (Alt+Z)";
  }
  const list = $("revision-list");
  if (!state.revisions.length) {
    list.innerHTML = `<li class="event-meta">Chưa có bản ghi sửa đổi.</li>`;
    return;
  }
  list.innerHTML = state.revisions
    .slice(0, 8)
    .map((r) => {
      const fields = (r.changed_fields || []).map((f) => FIELD_LABELS[f] || f).join(", ");
      const statusLabel = r.undone ? " (đã hoàn tác)" : "";
      return `<li class="event-meta">• [${escapeHtml(r.action)}] ${escapeHtml(fields)}${escapeHtml(statusLabel)}</li>`;
    })
    .join("");
}

function openEditModal(eventId) {
  const ev = state.events.find((e) => e.id === eventId);
  if (!ev) return;
  state.lastEditEventId = ev.id;
  $("edit-event-id").value = ev.id;
  $("edit-event-version").value = String(ev.version);
  $("edit-summary").value = ev.summary;
  $("edit-location").value = ev.location || "";
  $("edit-notes").value = ev.notes || "";
  $("edit-dialog").showModal();
  $("edit-notes").focus();
}

function syncApplyButtonState() {
  const applyBtn = $("btn-apply");
  if (!applyBtn) return;
  const cbs = Array.from(document.querySelectorAll(".approve-field-cb"));
  if (!cbs.length) {
    applyBtn.disabled = false;
    applyBtn.setAttribute("aria-disabled", "false");
    applyBtn.textContent = "Duyệt & Lưu vào bản lịch (Alt+A)";
    return;
  }
  const checkedCount = cbs.filter((cb) => cb.checked).length;
  applyBtn.disabled = checkedCount === 0;
  applyBtn.setAttribute("aria-disabled", checkedCount === 0 ? "true" : "false");
  applyBtn.textContent =
    checkedCount === 0
      ? "Chọn ít nhất 1 trường để lưu"
      : `Duyệt & Lưu (${checkedCount} thay đổi) (Alt+A)`;
}

function renderProposal(proposal) {
  state.currentProposal = proposal;
  const sec = $("proposal-section");
  sec.classList.remove("hidden");
  $("merge-panel").classList.add("hidden");

  const meta = OUTCOME_META[proposal.outcome] || { label: proposal.outcome, cls: "pill-ask" };
  const badge = $("proposal-outcome-badge");
  badge.textContent = meta.label;
  badge.className = `pill ${meta.cls}`;

  $("proposal-title").textContent = proposal.target_summary
    ? `Cuộc hẹn: ${proposal.target_summary}`
    : "Chưa xác định được cuộc hẹn đích";
  const modeLabel = proposal.engine_mode === "itip" ? "iTIP (RFC 5546)" : proposal.engine_mode;
  $("proposal-mode-tag").textContent = `Nguồn: ${modeLabel}`;

  // Warnings
  const warnBox = $("proposal-warnings");
  if (proposal.warnings && proposal.warnings.length) {
    warnBox.innerHTML = proposal.warnings.map((w) => `<div>${escapeHtml(w)}</div>`).join("");
    warnBox.classList.remove("hidden");
  } else {
    warnBox.classList.add("hidden");
  }

  // Conflicts & alternative free-slot suggestions
  const confBox = $("proposal-conflicts");
  const freeBox = $("proposal-free-slots");
  if (proposal.conflicts && proposal.conflicts.length) {
    confBox.innerHTML =
      "<strong>Cảnh báo xung đột lịch (không tự dời cuộc hẹn khác):</strong><ul>" +
      proposal.conflicts.map((c) => `<li>${escapeHtml(c.message)}</li>`).join("") +
      "</ul>";
    confBox.classList.remove("hidden");
  } else {
    confBox.classList.add("hidden");
  }

  if (proposal.alternative_slots && proposal.alternative_slots.length) {
    const chips = proposal.alternative_slots
      .map(
        (s) =>
          `<span class="free-slot-chip" title="${escapeHtml(s.reason || "")}">${escapeHtml(s.display_label)}</span>`
      )
      .join("");
    const replyHtml = proposal.suggested_reply_vi
      ? `<div id="conflict-reply-preview" class="reply-draft-box">${escapeHtml(proposal.suggested_reply_vi)}</div>
         <div class="btn-row" style="margin-top:8px;">
           <button id="btn-copy-conflict-reply" type="button" class="btn btn-secondary btn-small">Chép tin nhắn gợi ý</button>
         </div>`
      : "";
    freeBox.innerHTML =
      `<strong>Khung giờ trống gần nhất (không trùng lịch khác):</strong>` +
      `<div class="free-slots-list">${chips}</div>` +
      replyHtml;
    freeBox.classList.remove("hidden");
    const copyBtn = $("btn-copy-conflict-reply");
    if (copyBtn && proposal.suggested_reply_vi) {
      copyBtn.addEventListener("click", async () => {
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(proposal.suggested_reply_vi);
          }
          showToast("Đã chép tin nhắn gợi ý khung giờ trống vào khay nhớ tạm.");
        } catch {
          showToast("Đã chọn mẫu tin nhắn gợi ý khung giờ trống.");
        }
      });
    }
  } else {
    freeBox.classList.add("hidden");
    freeBox.innerHTML = "";
  }

  // Clarification
  const clarBox = $("proposal-clarification");
  if (proposal.clarification_question) {
    clarBox.textContent = proposal.clarification_question;
    clarBox.classList.remove("hidden");
  } else {
    clarBox.classList.add("hidden");
  }

  // Candidate picker when ambiguous, OR opt-in single-occurrence detach when recurring
  const candWrap = $("candidate-picker");
  const candList = $("candidate-list");
  if (
    proposal.outcome === "NEEDS_CLARIFICATION" &&
    proposal.clarification_reasons.includes("AMBIGUOUS_EVENT") &&
    proposal.candidates.length > 0
  ) {
    candWrap.classList.remove("hidden");
    candList.innerHTML = proposal.candidates
      .map(
        (c) =>
          `<button type="button" class="btn btn-secondary btn-pick-candidate" data-id="${escapeHtml(c.event_id)}">` +
          `${escapeHtml(c.summary)} — ${escapeHtml(formatVnDateTime(c.start_at))}` +
          (c.location ? ` (${escapeHtml(c.location)})` : "") +
          `</button>`
      )
      .join("");
    for (const btn of candList.querySelectorAll(".btn-pick-candidate")) {
      btn.addEventListener("click", () => {
        if (state.lastAnalyzePayload) {
          runAnalyze({ ...state.lastAnalyzePayload, target_event_id: btn.dataset.id });
        }
      });
    }
  } else if (
    proposal.outcome === "NEEDS_CLARIFICATION" &&
    proposal.clarification_reasons.includes("RECURRING_UNSUPPORTED") &&
    proposal.target_event_id
  ) {
    candWrap.classList.remove("hidden");
    candList.innerHTML = `<button type="button" id="btn-detach-recurring" class="btn btn-secondary">Tách ngoại lệ 1 buổi (RECURRENCE-ID · giữ nguyên chuỗi lặp gốc)</button>`;
    $("btn-detach-recurring").addEventListener("click", () => {
      if (state.lastAnalyzePayload) {
        runAnalyze({
          ...state.lastAnalyzePayload,
          target_event_id: proposal.target_event_id,
          detach_recurring_occurrence: true,
        });
      }
    });
  } else {
    candWrap.classList.add("hidden");
  }

  // Field changes (Đổi / Giữ / Cần hỏi) with explicit time-changed vs time-kept distinction
  const list = $("field-changes-list");
  if (!proposal.field_changes || !proposal.field_changes.length) {
    list.innerHTML = "";
  } else {
    list.innerHTML = proposal.field_changes
      .map((fc) => {
        const isTime = fc.field === "start_at" || fc.field === "end_at";
        const kindLabel =
          fc.kind === "CHANGE"
            ? isTime
              ? "ĐỔI GIỜ/NGÀY"
              : "ĐỔI"
            : fc.kind === "KEEP"
              ? isTime
                ? "GIỮ GIỜ"
                : "GIỮ"
              : "CẦN HỎI";
        const kindCls =
          fc.kind === "CHANGE" ? "pill-change" : fc.kind === "KEEP" ? "pill-keep" : "pill-ask";
        const fieldTitle = FIELD_LABELS[fc.field] || fc.field;
        const checkbox =
          fc.kind === "CHANGE"
            ? `<label><input type="checkbox" class="approve-field-cb" value="${escapeHtml(fc.field)}" checked /> Duyệt</label>`
            : "";

        let valHtml = "";
        if (fc.kind === "CHANGE") {
          valHtml = `<span class="val-before">${escapeHtml(fc.display_before || fc.before || "")}</span> <span aria-hidden="true">→</span> <span class="val-after-change">${escapeHtml(fc.display_after || fc.after || "")}</span>`;
        } else if (fc.kind === "KEEP") {
          valHtml = `<span class="val-kept">Giữ nguyên: ${escapeHtml(fc.display_after || fc.display_before || "")}</span>`;
        } else {
          valHtml = `<span>${escapeHtml(fc.display_after || fc.reason || "")}</span>`;
        }

        const evHtml = (fc.evidence || [])
          .map(
            (e) =>
              `<blockquote class="evidence-quote">Căn cứ chat: "${escapeHtml(e.quote)}"</blockquote>`
          )
          .join("");

        return `
          <div class="change-row kind-${escapeHtml(fc.kind)}" data-field="${escapeHtml(fc.field)}" data-kind="${escapeHtml(fc.kind)}">
            <div class="change-head">
              <div><span class="pill ${kindCls}">${kindLabel}</span> <strong>${escapeHtml(fieldTitle)}</strong></div>
              ${checkbox}
            </div>
            <div class="change-values">${valHtml}</div>
            ${fc.reason ? `<div class="event-meta">${escapeHtml(fc.reason)}</div>` : ""}
            ${evHtml}
          </div>
        `;
      })
      .join("");
  }

  for (const cb of list.querySelectorAll(".approve-field-cb")) {
    cb.addEventListener("change", syncApplyButtonState);
  }

  const canApply =
    proposal.outcome === "PROPOSE_UPDATE" || proposal.outcome === "PROPOSE_CANCEL";
  $("proposal-actions").classList.toggle("hidden", !canApply);
  syncApplyButtonState();
  $("proposal-title").focus();
}

function renderMergePreview(result) {
  const panel = $("merge-panel");
  $("merge-message").textContent = result.message;
  const mp = result.merge_preview;
  const fields = Array.from(
    new Set([...(mp.externally_modified_fields || []), ...(mp.proposed_fields || [])])
  );
  const rows = fields
    .map(
      (f) => `
      <tr>
        <td>${escapeHtml(FIELD_LABELS[f] || f)}</td>
        <td>${escapeHtml(formatSnapshotValue(f, mp.base_snapshot[f]))}</td>
        <td>${escapeHtml(formatSnapshotValue(f, mp.current_snapshot[f]))}</td>
        <td><strong>${escapeHtml(formatSnapshotValue(f, mp.merged_snapshot[f]))}</strong></td>
      </tr>`
    )
    .join("");
  $("merge-table-wrap").innerHTML = `
    <table class="merge-table">
      <thead>
        <tr><th>Trường</th><th>Bản lúc phân tích</th><th>Bản hiện tại</th><th>Bản gộp đề xuất</th></tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
  panel.classList.remove("hidden");
  $("btn-confirm-merge").focus();
}

function buildProposalSummaryText(proposal) {
  if (!proposal) return "";
  const title = proposal.target_summary || "Cuộc hẹn";
  if (proposal.outcome === "PROPOSE_CANCEL") {
    return `Xác nhận hủy lịch: ${title}`;
  }
  const changed = (proposal.field_changes || []).filter((fc) => fc.kind === "CHANGE");
  if (!changed.length) {
    return `Giữ nguyên lịch: ${title}`;
  }
  const parts = changed.map((fc) => {
    const label = FIELD_LABELS[fc.field] || fc.field;
    const val = String(fc.display_after || fc.after || "");
    return `${label}: ${val}`;
  });
  return `Cập nhật lịch "${title}" — ${parts.join("; ")}`;
}

async function copyProposalSummary() {
  if (!state.currentProposal) return;
  const text = buildProposalSummaryText(state.currentProposal);
  if (!text) return;
  window.__slotmendLastCopiedSummary = text;
  let copied = false;
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      await navigator.clipboard.writeText(text);
      copied = true;
    }
  } catch {
    copied = false;
  }
  if (!copied) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy");
      copied = true;
    } catch {
      copied = false;
    }
    ta.remove();
  }
  showToast(`Đã sao chép tóm tắt cục bộ (không tự gửi tin): ${text}`);
}

function renderBatchProposalTabs(message = "", focusActive = false) {
  const wrap = $("batch-proposal-wrap");
  const tabsEl = $("batch-proposal-tabs");
  const sumEl = $("batch-proposal-summary");
  if (!wrap || !tabsEl || !sumEl) return;
  if (!state.batchProposals || state.batchProposals.length <= 1) {
    wrap.classList.add("hidden");
    tabsEl.innerHTML = "";
    sumEl.textContent = "";
    return;
  }
  sumEl.textContent =
    message || `Phát hiện ${state.batchProposals.length} cuộc hẹn trong cùng đoạn chat — hãy duyệt từng mục:`;
  tabsEl.innerHTML = state.batchProposals
    .map((p, idx) => {
      const active = idx === state.activeBatchIndex;
      const done = state.appliedProposalIds.has(p.proposal_id);
      const label = p.target_summary ? `${idx + 1}. ${p.target_summary}` : `Đề xuất ${idx + 1}`;
      const prefix = done ? "✓ " : "";
      return `<button type="button" role="tab" tabindex="${active ? "0" : "-1"}" class="btn btn-secondary btn-small batch-tab-btn ${active ? "is-active" : ""} ${done ? "is-applied" : ""}" data-batch-idx="${idx}" aria-selected="${active ? "true" : "false"}">${escapeHtml(prefix + label)}</button>`;
    })
    .join("");
  const tabBtns = Array.from(tabsEl.querySelectorAll(".batch-tab-btn"));
  for (const btn of tabBtns) {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.batchIdx || "0");
      state.activeBatchIndex = idx;
      renderBatchProposalTabs(sumEl.textContent, false);
      renderProposal(state.batchProposals[idx]);
    });
    btn.addEventListener("keydown", (ev) => {
      const total = state.batchProposals.length;
      if (total <= 1) return;
      let nextIdx = null;
      if (ev.key === "ArrowRight") {
        nextIdx = (state.activeBatchIndex + 1) % total;
      } else if (ev.key === "ArrowLeft") {
        nextIdx = (state.activeBatchIndex - 1 + total) % total;
      } else if (ev.key === "Home") {
        nextIdx = 0;
      } else if (ev.key === "End") {
        nextIdx = total - 1;
      }
      if (nextIdx !== null) {
        ev.preventDefault();
        state.activeBatchIndex = nextIdx;
        renderProposal(state.batchProposals[nextIdx]);
        renderBatchProposalTabs(sumEl.textContent, true);
      }
    });
  }
  wrap.classList.remove("hidden");
  if (focusActive) {
    const activeBtn = tabsEl.querySelector(`.batch-tab-btn[data-batch-idx="${state.activeBatchIndex}"]`);
    if (activeBtn) activeBtn.focus();
  }
}

async function runAnalyze(payload) {
  state.lastAnalyzePayload = payload;
  try {
    if (!payload.target_event_id && !payload.detach_recurring_occurrence) {
      const batch = await apiJson("/api/proposals/analyze-batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (batch.is_multi_event && Array.isArray(batch.proposals) && batch.proposals.length > 1) {
        state.batchProposals = batch.proposals;
        state.activeBatchIndex = 0;
        renderBatchProposalTabs(batch.message);
        renderProposal(batch.proposals[0]);
        showToast(batch.message || `Đã tách ${batch.proposals.length} cuộc hẹn để bạn duyệt từng mục.`);
        return;
      }
      state.batchProposals = [];
      state.activeBatchIndex = 0;
      renderBatchProposalTabs();
      if (Array.isArray(batch.proposals) && batch.proposals.length === 1) {
        renderProposal(batch.proposals[0]);
        showToast("Đã phân tích hội thoại xong.");
        return;
      }
    }
    state.batchProposals = [];
    state.activeBatchIndex = 0;
    renderBatchProposalTabs();
    const proposal = await apiJson("/api/proposals/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    renderProposal(proposal);
    showToast("Đã phân tích hội thoại xong.");
  } catch (err) {
    showToast(`Lỗi phân tích: ${err.message}`);
  }
}

async function applyCurrentProposal(confirmMerge = false) {
  if (!state.currentProposal) return;
  const checked = Array.from(document.querySelectorAll(".approve-field-cb:checked")).map(
    (cb) => cb.value
  );
  try {
    const res = await apiJson("/api/proposals/apply", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        proposal_id: state.currentProposal.proposal_id,
        approved_fields: checked.length ? checked : null,
        confirm_merge: confirmMerge,
      }),
    });
    if (res.status === "MERGE_REQUIRED" && res.merge_preview) {
      renderMergePreview(res);
      showToast(res.message);
      return;
    }
    $("merge-panel").classList.add("hidden");
    showToast(res.message);
    await refreshEventsAndRevisions();
    if (res.status === "APPLIED" || res.status === "ALREADY_APPLIED") {
      state.appliedProposalIds.add(state.currentProposal.proposal_id);
      if (state.batchProposals.length > 1) {
        renderBatchProposalTabs();
      }
    }
  } catch (err) {
    showToast(`Lỗi lưu đề xuất: ${err.message}`);
  }
}

async function loadPresets() {
  state.presets = await apiJson("/api/demo/presets");
  const sel = $("demo-preset-select");
  for (const p of state.presets) {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = p.title;
    sel.appendChild(opt);
  }
}

function wireEvents() {
  // Allow keyboard Enter/Space on the custom file upload label
  $("ics-upload-label").addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      $("ics-file-input").click();
    }
  });

  $("itip-upload-label").addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      $("itip-file-input").click();
    }
  });

  $("itip-file-input").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("default_timezone", $("tz-input").value.trim() || "Asia/Ho_Chi_Minh");
    try {
      const prop = await apiJson("/api/calendar/inspect-itip-file", { method: "POST", body: fd });
      state.batchProposals = [];
      state.activeBatchIndex = 0;
      renderBatchProposalTabs();
      renderProposal(prop);
      showToast("Đã kiểm tra gói iTIP (RFC 5546) — hãy xem thay đổi trước khi duyệt.");
    } catch (err) {
      showToast(`Lỗi kiểm tra tệp iTIP: ${err.message}`);
    } finally {
      e.target.value = "";
    }
  });

  $("ics-file-input").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await apiJson("/api/calendar/import", { method: "POST", body: fd });
      showImportReport(res);
      await refreshEventsAndRevisions();
    } catch (err) {
      showToast(`Lỗi nhập tệp: ${err.message}`);
    } finally {
      e.target.value = "";
    }
  });

  $("ocr-upload-label").addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      $("ocr-file-input").click();
    }
  });

  async function handleOcrImageFiles(fileList) {
    const files = Array.from(fileList || []).filter((f) => f && f.type.startsWith("image/"));
    if (!files.length) return;
    const isBatch = files.length > 1;
    showToast(
      isBatch
        ? `Đang đọc và ghép ${files.length} ảnh chụp hội thoại cục bộ...`
        : "Đang đọc ảnh chụp hội thoại cục bộ..."
    );
    const fd = new FormData();
    if (isBatch) {
      files.forEach((f) => fd.append("files", f));
    } else {
      fd.append("file", files[0]);
    }
    try {
      const endpoint = isBatch ? "/api/ocr/extract-batch" : "/api/ocr/extract-chat";
      const res = await apiJson(endpoint, { method: "POST", body: fd });
      if (!res.ok) {
        showToast(res.error || "Không thể đọc ảnh chụp.");
        return;
      }
      $("chat-textarea").value = res.chat_text;
      $("chat-textarea").focus();
      showToast(
        (res.warnings && res.warnings[0]) ||
          "Đã trích xuất hội thoại từ ảnh. Vui lòng kiểm tra trước khi phân tích."
      );
    } catch (err) {
      showToast(`Lỗi OCR ảnh: ${err.message}`);
    }
  }

  $("ocr-file-input").addEventListener("change", async (e) => {
    await handleOcrImageFiles(e.target.files);
    e.target.value = "";
  });

  $("chat-textarea").addEventListener("dragover", (e) => {
    e.preventDefault();
  });
  $("chat-textarea").addEventListener("drop", async (e) => {
    const imgs = Array.from(e.dataTransfer?.files || []).filter((f) => f.type.startsWith("image/"));
    if (imgs.length) {
      e.preventDefault();
      await handleOcrImageFiles(imgs);
    }
  });
  $("chat-textarea").addEventListener("paste", async (e) => {
    const cd = e.clipboardData;
    if (!cd) return;
    const fromFiles = Array.from(cd.files || []).filter((f) => f && f.type.startsWith("image/"));
    const fromItems = Array.from(cd.items || [])
      .filter((it) => it && it.kind === "file" && it.type.startsWith("image/"))
      .map((it) => it.getAsFile())
      .filter(Boolean);
    const imgs = fromFiles.length ? fromFiles : fromItems;
    if (imgs.length) {
      e.preventDefault();
      await handleOcrImageFiles(imgs);
    }
  });

  $("btn-load-demo").addEventListener("click", async () => {
    try {
      const res = await apiJson("/api/calendar/load-demo", { method: "POST" });
      showImportReport(res);
      await refreshEventsAndRevisions();
      if (state.presets.length) {
        const first = state.presets[0];
        $("demo-preset-select").value = first.id;
        $("chat-textarea").value = first.chat_text;
        $("ref-date-input").value = first.reference_date;
        $("tz-input").value = first.timezone;
      }
      showToast("Đã nạp bộ lịch & hội thoại minh họa.");
    } catch (err) {
      showToast(`Lỗi nạp mẫu: ${err.message}`);
    }
  });

  $("demo-preset-select").addEventListener("change", (e) => {
    const preset = state.presets.find((p) => p.id === e.target.value);
    if (!preset) return;
    $("chat-textarea").value = preset.chat_text;
    $("ref-date-input").value = preset.reference_date;
    $("tz-input").value = preset.timezone;
  });

  $("analyze-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const chatText = $("chat-textarea").value.trim();
    if (!chatText) return;
    runAnalyze({
      chat_text: chatText,
      reference_date: $("ref-date-input").value || null,
      timezone: $("tz-input").value.trim() || null,
      engine_mode: $("engine-select").value,
    });
  });

  $("chat-textarea").addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      $("analyze-form").requestSubmit();
    }
  });

  // Event search filter & facet chips
  $("event-search-input").addEventListener("input", (e) => {
    state.searchQuery = e.target.value || "";
    renderEvents();
  });

  for (const chip of document.querySelectorAll(".filter-chip")) {
    chip.addEventListener("click", () => {
      state.activeFilter = chip.dataset.filter || "all";
      for (const other of document.querySelectorAll(".filter-chip")) {
        const active = other === chip;
        other.classList.toggle("is-active", active);
        other.setAttribute("aria-pressed", active ? "true" : "false");
      }
      renderEvents();
    });
  }

  // Keyboard shortcuts help dialog with deterministic focus restoration
  function openShortcutsDialog(triggerEl) {
    state.lastShortcutsTrigger = triggerEl || document.activeElement;
    $("shortcuts-dialog").showModal();
    $("btn-close-shortcuts").focus();
  }
  $("btn-shortcuts-help").addEventListener("click", () => {
    openShortcutsDialog($("btn-shortcuts-help"));
  });
  $("btn-close-shortcuts").addEventListener("click", () => $("shortcuts-dialog").close());
  $("shortcuts-dialog").addEventListener("close", () => {
    const active = document.activeElement;
    const shouldRestore =
      !active ||
      active === document.body ||
      active === document.documentElement ||
      $("shortcuts-dialog").contains(active);
    if (
      shouldRestore &&
      state.lastShortcutsTrigger &&
      typeof state.lastShortcutsTrigger.focus === "function"
    ) {
      state.lastShortcutsTrigger.focus();
    }
    state.lastShortcutsTrigger = null;
  });

  // Global daily-use keyboard shortcuts (Alt+A apply, Alt+Z undo, Alt+D theme, / search, ? help, Esc close)
  $("btn-theme-toggle")?.addEventListener("click", () => {
    toggleTheme();
  });

  document.addEventListener("keydown", (e) => {
    const tag = (document.activeElement?.tagName || "").toLowerCase();
    const inTextField = tag === "input" || tag === "textarea" || tag === "select";

    if (e.altKey && e.key.toLowerCase() === "a") {
      if (!$("proposal-actions").classList.contains("hidden") && !$("btn-apply").disabled) {
        e.preventDefault();
        applyCurrentProposal(false);
      }
    } else if (e.altKey && e.key.toLowerCase() === "c") {
      if (state.currentProposal && !$("proposal-actions").classList.contains("hidden")) {
        e.preventDefault();
        copyProposalSummary();
      }
    } else if (e.altKey && e.key.toLowerCase() === "z") {
      if (!$("btn-undo").disabled) {
        e.preventDefault();
        $("btn-undo").click();
      }
    } else if (e.altKey && e.key.toLowerCase() === "d") {
      e.preventDefault();
      toggleTheme();
    } else if (!inTextField && e.key === "/") {
      e.preventDefault();
      $("event-search-input").focus();
    } else if (!inTextField && e.key === "?") {
      e.preventDefault();
      openShortcutsDialog(document.activeElement);
    } else if (e.key === "Escape") {
      if (!$("merge-panel").classList.contains("hidden")) {
        $("merge-panel").classList.add("hidden");
        $("btn-apply").focus();
      }
    }
  });

  $("btn-clear-chat").addEventListener("click", () => {
    $("chat-textarea").value = "";
    $("proposal-section").classList.add("hidden");
    state.currentProposal = null;
    $("chat-textarea").focus();
  });

  $("btn-apply").addEventListener("click", () => applyCurrentProposal(false));
  $("btn-copy-proposal-summary")?.addEventListener("click", () => {
    copyProposalSummary();
  });
  $("btn-confirm-merge").addEventListener("click", () => applyCurrentProposal(true));
  $("btn-cancel-merge").addEventListener("click", () => {
    $("merge-panel").classList.add("hidden");
    $("btn-apply").focus();
  });

  $("btn-undo").addEventListener("click", async () => {
    try {
      const res = await apiJson("/api/revisions/undo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      showToast(res.message);
      await refreshEventsAndRevisions();
    } catch (err) {
      showToast(`Lỗi hoàn tác: ${err.message}`);
    }
  });

  $("btn-export-ics").addEventListener("click", async () => {
    try {
      const fmt = $("export-format-select")?.value || "ics";
      const res = await apiJson(`/api/calendar/export-copy?fmt=${encodeURIComponent(fmt)}`);
      const blob = new Blob([res.content], { type: res.media_type });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res.filename;
      a.click();
      URL.revokeObjectURL(url);
      showToast(res.warning);
    } catch (err) {
      showToast(`Lỗi xuất lịch: ${err.message}`);
    }
  });

  $("btn-wipe").addEventListener("click", async () => {
    if (!window.confirm("Xóa toàn bộ bản lịch làm việc và lịch sử hoàn tác cục bộ?")) return;
    try {
      const res = await apiJson("/api/calendar/wipe", { method: "DELETE" });
      $("proposal-section").classList.add("hidden");
      $("import-report").classList.add("hidden");
      state.currentProposal = null;
      showToast(res.message);
      await refreshEventsAndRevisions();
    } catch (err) {
      showToast(`Lỗi xóa dữ liệu: ${err.message}`);
    }
  });

  $("edit-event-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = $("edit-event-id").value;
    const version = Number($("edit-event-version").value);
    try {
      await apiJson(`/api/events/${encodeURIComponent(id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_version: version,
          summary: $("edit-summary").value.trim(),
          location: $("edit-location").value.trim(),
          notes: $("edit-notes").value.trim(),
        }),
      });
      $("edit-dialog").close();
      showToast("Đã cập nhật trực tiếp cuộc hẹn.");
      await refreshEventsAndRevisions();
    } catch (err) {
      showToast(`Lỗi cập nhật: ${err.message}`);
    }
  });

  $("btn-close-edit").addEventListener("click", () => $("edit-dialog").close());
  $("edit-dialog").addEventListener("close", () => {
    if (state.lastEditEventId) {
      const btn = document.querySelector(`.btn-edit-ev[data-id="${CSS.escape(state.lastEditEventId)}"]`);
      if (btn && typeof btn.focus === "function") {
        btn.focus();
      }
    }
  });

  // Reminders panel actions
  $("btn-refresh-reminders").addEventListener("click", async () => {
    await refreshEventsAndRevisions();
    showToast(`Đã làm mới danh sách nhắc việc (${state.reminders.length} mục sắp tới).`);
  });

  $("btn-check-reminders").addEventListener("click", async () => {
    try {
      const res = await apiJson("/api/reminders/check-due", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          lookback_minutes: 10,
          dispatch_system_notification: $("reminder-toast-optin").checked,
        }),
      });
      if (res.due_reminders.length > 0) {
        showToast(
          `Có ${res.due_reminders.length} nhắc việc đến hạn (đã chống báo trùng ${res.suppressed_duplicate_count} mục).`
        );
      } else {
        showToast("Hiện chưa có nhắc việc nào đến hạn.");
      }
      await refreshEventsAndRevisions();
    } catch (err) {
      showToast(`Lỗi kiểm tra nhắc việc: ${err.message}`);
    }
  });

  // Encrypted local backup (.smbak) export & restore
  $("backup-upload-label").addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      $("backup-file-input").click();
    }
  });

  $("btn-backup-export").addEventListener("click", async () => {
    const passphrase = $("backup-passphrase").value;
    if (!passphrase || passphrase.length < 8) {
      $("backup-status").textContent = "Mật khẩu sao lưu cần tối thiểu 8 ký tự.";
      showToast("Mật khẩu sao lưu cần tối thiểu 8 ký tự.");
      $("backup-passphrase").focus();
      return;
    }
    try {
      const resp = await fetch("/api/backup/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ passphrase }),
      });
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.detail || `Lỗi HTTP ${resp.status}`);
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "slotmend-backup.smbak";
      a.click();
      URL.revokeObjectURL(url);
      const evCount = resp.headers.get("X-SlotMend-Events-Count") || String(state.events.length);
      const msg = `Đã tạo bản sao lưu mã hóa AES-256-GCM (${evCount} cuộc hẹn, ${blob.size} byte).`;
      $("backup-status").textContent = msg;
      showToast(msg);
    } catch (err) {
      $("backup-status").textContent = `Lỗi sao lưu: ${err.message}`;
      showToast(`Lỗi sao lưu: ${err.message}`);
    }
  });

  $("backup-file-input").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const passphrase = $("backup-passphrase").value;
    if (!passphrase) {
      $("backup-status").textContent = "Hãy nhập mật khẩu sao lưu trước khi chọn tệp .smbak.";
      showToast("Hãy nhập mật khẩu sao lưu trước khi khôi phục.");
      e.target.value = "";
      $("backup-passphrase").focus();
      return;
    }
    const fd = new FormData();
    fd.append("file", file);
    fd.append("passphrase", passphrase);
    try {
      const res = await apiJson("/api/backup/restore", { method: "POST", body: fd });
      $("backup-status").textContent = res.message;
      showToast(res.message);
      await refreshEventsAndRevisions();
    } catch (err) {
      $("backup-status").textContent = `Khôi phục thất bại (dữ liệu hiện tại được giữ nguyên): ${err.message}`;
      showToast(`Khôi phục thất bại: ${err.message}`);
    } finally {
      e.target.value = "";
    }
  });

  // Unified 3-provider external calendar bridge (CalDAV / Google / Outlook Graph)
  function syncRemoteProviderFields() {
    const prov = $("remote-provider-select").value;
    const isCaldav = prov === "caldav";
    $("caldav-basic-creds").classList.toggle("hidden", !isCaldav);
    $("remote-token-wrap").classList.toggle("hidden", isCaldav);
    if (prov === "google_calendar") {
      $("caldav-url-input").placeholder = "https://www.googleapis.com/calendar/v3/calendars/primary/events";
    } else if (prov === "microsoft_graph") {
      $("caldav-url-input").placeholder = "https://graph.microsoft.com/v1.0/me/events";
    } else {
      $("caldav-url-input").placeholder = "http://127.0.0.1:5232/user/calendar/";
    }
  }

  function getSelectedRemotePushFields() {
    return Array.from(document.querySelectorAll(".remote-push-field-cb:checked")).map(
      (cb) => cb.value
    );
  }

  function syncRemotePushButton() {
    const pushBtn = $("btn-caldav-push-last");
    const selectedFields = getSelectedRemotePushFields();
    const canPush =
      Boolean(state.lastRemotePreview?.can_push) &&
      $("caldav-allow-write").checked &&
      selectedFields.length > 0;
    pushBtn.disabled = !canPush;
    pushBtn.setAttribute("aria-disabled", canPush ? "false" : "true");

    const rbBtn = $("btn-remote-rollback-last");
    if (rbBtn) {
      const canRb = Boolean(state.lastRemotePushId);
      rbBtn.disabled = !canRb;
      rbBtn.setAttribute("aria-disabled", canRb ? "false" : "true");
    }
    const recMergeBtn = $("btn-remote-reconcile-merge");
    if (recMergeBtn) {
      const rec = state.lastRemoteReconcile;
      const canMerge =
        Boolean(rec) &&
        (rec.status === "SAFE_MERGE_AVAILABLE" || rec.status === "FAST_FORWARD_PUSH") &&
        $("caldav-allow-write").checked;
      recMergeBtn.disabled = !canMerge;
      recMergeBtn.setAttribute("aria-disabled", canMerge ? "false" : "true");
    }
    const allowWrite = $("caldav-allow-write").checked;
    for (const abtn of document.querySelectorAll(
      ".btn-remote-audit-rollback, .btn-remote-audit-rollback-batch"
    )) {
      abtn.disabled = !allowWrite;
      abtn.setAttribute("aria-disabled", allowWrite ? "false" : "true");
    }
  }

  $("remote-provider-select").addEventListener("change", syncRemoteProviderFields);
  $("caldav-allow-write").addEventListener("change", syncRemotePushButton);
  syncRemoteProviderFields();

  $("caldav-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const url = $("caldav-url-input").value.trim();
    if (!url) return;
    const provider = $("remote-provider-select").value;
    try {
      const res = await apiJson("/api/integrations/pull", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          provider,
          endpoint_url: url,
          username: provider === "caldav" ? $("caldav-user-input").value.trim() || null : null,
          password: provider === "caldav" ? $("caldav-pass-input").value || null : null,
          bearer_token: provider !== "caldav" ? $("remote-bearer-input").value.trim() || null : null,
          default_timezone: $("tz-input").value.trim() || "Asia/Ho_Chi_Minh",
        }),
      });
      $("remote-diff-panel").classList.add("hidden");
      state.lastRemotePreview = null;
      syncRemotePushButton();
      showImportReport(res.import_result);
      showToast(res.message);
      await refreshEventsAndRevisions();
    } catch (err) {
      showToast(`Lỗi tải lịch ngoài (${provider}): ${err.message}`);
    }
  });

  $("btn-remote-preview-push").addEventListener("click", async () => {
    const activeRev = state.revisions.find((r) => !r.undone && r.action !== "UNDO");
    if (!activeRev) {
      showToast("Chưa có cuộc hẹn nào vừa được duyệt sửa để xem trước thay đổi đẩy.");
      return;
    }
    try {
      const preview = await apiJson("/api/integrations/push/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ event_id: activeRev.event_id }),
      });
      state.lastRemotePreview = preview;
      $("caldav-allow-write").checked = false;
      $("remote-diff-summary").textContent = `${preview.message} (Nguồn: ${preview.provider} · ETag: ${preview.etag || "không có"})`;
      if (preview.changed_fields && preview.changed_fields.length > 0) {
        const rows = preview.changed_fields
          .map(
            (d) => `
            <tr>
              <td><label><input type="checkbox" class="remote-push-field-cb" value="${escapeHtml(d.field)}" checked /> ${escapeHtml(FIELD_LABELS[d.field] || d.field)}</label></td>
              <td>${escapeHtml(formatSnapshotValue(d.field, d.remote_before))}</td>
              <td><strong>${escapeHtml(formatSnapshotValue(d.field, d.local_after))}</strong></td>
            </tr>`
          )
          .join("");
        $("remote-diff-table-wrap").innerHTML = `
          <table class="merge-table">
            <thead>
              <tr><th>Duyệt trường</th><th>Trên lịch gốc</th><th>Bản đã duyệt sắp đẩy</th></tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>
        `;
        for (const cb of $("remote-diff-table-wrap").querySelectorAll(".remote-push-field-cb")) {
          cb.addEventListener("change", syncRemotePushButton);
        }
      } else {
        $("remote-diff-table-wrap").innerHTML = `<p class="event-meta">Không có trường nào thay đổi.</p>`;
      }
      $("remote-diff-panel").classList.remove("hidden");
      syncRemotePushButton();
      showToast(preview.message);
    } catch (err) {
      showToast(`Lỗi xem diff lịch ngoài: ${err.message}`);
    }
  });

  $("btn-remote-dryrun").addEventListener("click", async () => {
    if (!state.lastRemotePreview) {
      showToast("Hãy xem trước diff thay đổi trước khi chạy thử.");
      return;
    }
    try {
      const res = await apiJson("/api/integrations/push", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          event_id: state.lastRemotePreview.event_id,
          allow_write: false,
          confirm_push: false,
          dry_run: true,
          approved_fields: getSelectedRemotePushFields(),
        }),
      });
      showToast(res.message);
    } catch (err) {
      showToast(`Lỗi chạy thử Dry-Run: ${err.message}`);
    }
  });

  $("btn-caldav-push-last").addEventListener("click", async () => {
    if (!state.lastRemotePreview || !state.lastRemotePreview.can_push) {
      showToast("Hãy xem trước diff thay đổi trước khi đẩy.");
      return;
    }
    const provider = state.lastRemotePreview.provider;
    try {
      const res = await apiJson("/api/integrations/push", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          event_id: state.lastRemotePreview.event_id,
          allow_write: $("caldav-allow-write").checked,
          confirm_push: true,
          dry_run: false,
          approved_fields: getSelectedRemotePushFields(),
          username: provider === "caldav" ? $("caldav-user-input").value.trim() || null : null,
          password: provider === "caldav" ? $("caldav-pass-input").value || null : null,
          bearer_token: provider !== "caldav" ? $("remote-bearer-input").value.trim() || null : null,
        }),
      });
      showToast(res.message);
      if (res.status === "APPLIED") {
        state.lastRemotePushId = res.push_id || null;
        $("remote-diff-panel").classList.add("hidden");
        state.lastRemotePreview = null;
        $("caldav-allow-write").checked = false;
        syncRemotePushButton();
      }
    } catch (err) {
      showToast(`Lỗi đẩy lịch ngoài (${provider}): ${err.message}`);
    }
  });

  $("btn-remote-rollback-last").addEventListener("click", async () => {
    if (!state.lastRemotePushId) {
      showToast("Chưa có lần đẩy lịch ngoài nào để hoàn tác.");
      return;
    }
    const provider = $("remote-provider-select").value;
    try {
      const res = await apiJson("/api/integrations/push/rollback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          push_id: state.lastRemotePushId,
          allow_write: true,
          confirm_rollback: true,
          username: provider === "caldav" ? $("caldav-user-input").value.trim() || null : null,
          password: provider === "caldav" ? $("caldav-pass-input").value || null : null,
          bearer_token: provider !== "caldav" ? $("remote-bearer-input").value.trim() || null : null,
        }),
      });
      showToast(res.message);
      if (res.status === "APPLIED") {
        state.lastRemotePushId = null;
        syncRemotePushButton();
        await refreshEventsAndRevisions();
      }
    } catch (err) {
      showToast(`Lỗi hoàn tác lịch ngoài: ${err.message}`);
    }
  });

  function renderRemoteReconcile(res) {
    state.lastRemoteReconcile = res;
    $("remote-reconcile-summary").textContent = `[${res.status}] ${res.message}`;
    const fields = Array.from(
      new Set([
        ...(res.remote_changed_fields || []),
        ...(res.local_changed_fields || []),
        ...(res.conflicting_fields || []),
      ])
    );
    if (fields.length > 0) {
      const rows = fields
        .map((f) => {
          const isConf = (res.conflicting_fields || []).includes(f);
          const tag = isConf ? " (XUNG ĐỘT)" : "";
          return `
            <tr>
              <td><strong>${escapeHtml((FIELD_LABELS[f] || f) + tag)}</strong></td>
              <td>${escapeHtml(formatSnapshotValue(f, (res.base_snapshot || {})[f]))}</td>
              <td>${escapeHtml(formatSnapshotValue(f, (res.live_remote_snapshot || {})[f]))}</td>
              <td>${escapeHtml(formatSnapshotValue(f, (res.local_snapshot || {})[f]))}</td>
              <td><strong>${escapeHtml(formatSnapshotValue(f, (res.merged_snapshot || {})[f]))}</strong></td>
            </tr>`;
        })
        .join("");
      $("remote-reconcile-table-wrap").innerHTML = `
        <table class="merge-table">
          <thead>
            <tr><th>Trường</th><th>Đồng bộ trước</th><th>Lịch ngoài</th><th>Cục bộ</th><th>Bản gộp</th></tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      `;
    } else {
      $("remote-reconcile-table-wrap").innerHTML = `<p class="event-meta">Không có sai khác 3 chiều nào.</p>`;
    }
    $("remote-reconcile-panel").classList.remove("hidden");
    syncRemotePushButton();
  }

  function getRemoteTargetEventId() {
    if (state.lastRemotePreview && state.lastRemotePreview.event_id) {
      return state.lastRemotePreview.event_id;
    }
    const activeRev = state.revisions.find((r) => !r.undone && r.action !== "UNDO");
    return activeRev ? activeRev.event_id : null;
  }

  $("btn-remote-reconcile-preview").addEventListener("click", async () => {
    const evId = getRemoteTargetEventId();
    if (!evId) {
      showToast("Chưa có cuộc hẹn vừa sửa nào để kiểm tra trôi dạt 3 chiều.");
      return;
    }
    const provider = $("remote-provider-select").value;
    try {
      const res = await apiJson("/api/integrations/push/reconcile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          event_id: evId,
          resolution: "preview",
          username: provider === "caldav" ? $("caldav-user-input").value.trim() || null : null,
          password: provider === "caldav" ? $("caldav-pass-input").value || null : null,
          bearer_token: provider !== "caldav" ? $("remote-bearer-input").value.trim() || null : null,
        }),
      });
      renderRemoteReconcile(res);
      showToast(res.message);
    } catch (err) {
      showToast(`Lỗi kiểm tra trôi dạt 3 chiều: ${err.message}`);
    }
  });

  $("btn-remote-reconcile-dryrun").addEventListener("click", async () => {
    const rec = state.lastRemoteReconcile;
    if (!rec) return;
    const provider = rec.provider || $("remote-provider-select").value;
    try {
      const res = await apiJson("/api/integrations/push/reconcile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          event_id: rec.event_id,
          resolution: "merge_and_push",
          expected_live_etag: rec.live_remote_etag || null,
          dry_run: true,
          username: provider === "caldav" ? $("caldav-user-input").value.trim() || null : null,
          password: provider === "caldav" ? $("caldav-pass-input").value || null : null,
          bearer_token: provider !== "caldav" ? $("remote-bearer-input").value.trim() || null : null,
        }),
      });
      showToast(res.message);
    } catch (err) {
      showToast(`Lỗi chạy thử gộp 3 chiều: ${err.message}`);
    }
  });

  $("btn-remote-reconcile-merge").addEventListener("click", async () => {
    const rec = state.lastRemoteReconcile;
    if (!rec) return;
    const provider = rec.provider || $("remote-provider-select").value;
    try {
      const res = await apiJson("/api/integrations/push/reconcile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          event_id: rec.event_id,
          resolution: "merge_and_push",
          expected_live_etag: rec.live_remote_etag || null,
          allow_write: $("caldav-allow-write").checked,
          confirm_merge: true,
          dry_run: false,
          username: provider === "caldav" ? $("caldav-user-input").value.trim() || null : null,
          password: provider === "caldav" ? $("caldav-pass-input").value || null : null,
          bearer_token: provider !== "caldav" ? $("remote-bearer-input").value.trim() || null : null,
        }),
      });
      showToast(res.message);
      if (res.status === "MERGED_AND_PUSHED") {
        state.lastRemotePushId = res.push_id || null;
        state.lastRemoteReconcile = null;
        $("remote-reconcile-panel").classList.add("hidden");
        $("caldav-allow-write").checked = false;
        syncRemotePushButton();
        await refreshEventsAndRevisions();
      } else if (res.status === "CONFLICT_STOPPED") {
        renderRemoteReconcile(res);
      }
    } catch (err) {
      showToast(`Lỗi gộp 3 chiều & đẩy: ${err.message}`);
    }
  });

  $("btn-remote-reconcile-accept").addEventListener("click", async () => {
    const rec = state.lastRemoteReconcile;
    if (!rec) return;
    const provider = rec.provider || $("remote-provider-select").value;
    try {
      const res = await apiJson("/api/integrations/push/reconcile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          event_id: rec.event_id,
          resolution: "accept_remote",
          username: provider === "caldav" ? $("caldav-user-input").value.trim() || null : null,
          password: provider === "caldav" ? $("caldav-pass-input").value || null : null,
          bearer_token: provider !== "caldav" ? $("remote-bearer-input").value.trim() || null : null,
        }),
      });
      showToast(res.message);
      if (res.proposal) {
        state.batchProposals = [];
        state.activeBatchIndex = 0;
        renderBatchProposalTabs();
        renderProposal(res.proposal);
      }
    } catch (err) {
      showToast(`Lỗi kéo bản lịch ngoài: ${err.message}`);
    }
  });

  $("btn-remote-queue-reconcile-preview")?.addEventListener("click", async () => {
    const provider = $("remote-provider-select").value;
    try {
      const qRec = await apiJson("/api/integrations/queue/reconcile-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          provider,
          username: provider === "caldav" ? $("caldav-user-input").value.trim() || null : null,
          password: provider === "caldav" ? $("caldav-pass-input").value || null : null,
          bearer_token: provider !== "caldav" ? $("remote-bearer-input").value.trim() || null : null,
        }),
      });
      $("remote-queue-summary").textContent =
        `Quét 3 chiều (${provider}, 0 ghi): đẩy thẳng ${qRec.fast_forward_count} · gộp an toàn ${qRec.safe_merge_count} · xung đột ${qRec.conflict_count} · đã xóa ngoài ${qRec.remote_deleted_count}.`;
      const labels = {
        FAST_FORWARD_PUSH: "Đẩy thẳng",
        SAFE_MERGE_AVAILABLE: "Gộp 3 chiều an toàn",
        CONFLICT_STOPPED: "Xung đột dừng",
        REMOTE_DELETED: "Đã xóa trên lịch ngoài",
        UP_TO_DATE: "Khớp",
      };
      $("remote-queue-list").innerHTML = qRec.items.length
        ? qRec.items
            .map(
              (it) => `<div class="change-row">
                <div><strong>${escapeHtml(it.event_id)}</strong> · <span class="badge">${escapeHtml(labels[it.status] || it.status)}</span></div>
                <div class="event-meta">Lịch ngoài đổi: ${escapeHtml((it.remote_changed_fields || []).join(", ") || "—")} · Cục bộ đổi: ${escapeHtml((it.local_changed_fields || []).join(", ") || "—")}</div>
              </div>`
            )
            .join("")
        : `<div class="event-meta">Tất cả sự kiện liên kết đã đồng bộ.</div>`;
      $("remote-queue-panel").classList.remove("hidden");
    } catch (err) {
      showToast(`Lỗi quét trôi dạt hàng đợi: ${err.message}`);
    }
  });

  $("btn-remote-queue-preview").addEventListener("click", async () => {
    const provider = $("remote-provider-select").value;
    try {
      const qRes = await apiJson("/api/integrations/queue/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider }),
      });
      state.lastRemoteQueue = qRes;
      $("remote-queue-summary").textContent =
        `Nguồn ${provider}: ${qRes.pending_count}/${qRes.total_linked} sự kiện liên kết có thay đổi cục bộ chờ duyệt.`;
      if (!qRes.items.length) {
        $("remote-queue-list").innerHTML = `<div class="event-meta">Không có thay đổi nào đang chờ đẩy.</div>`;
      } else {
        $("remote-queue-list").innerHTML = qRes.items
          .map(
            (it) =>
              `<div class="event-meta">• ${escapeHtml(it.event_id)} (${it.changed_fields.length} trường đổi: ${it.changed_fields.map((f) => escapeHtml(f.field)).join(", ")})</div>`
          )
          .join("");
      }
      $("remote-queue-panel").classList.remove("hidden");
      showToast(`Hàng đợi ${provider}: ${qRes.pending_count} sự kiện có thay đổi chờ duyệt.`);
    } catch (err) {
      showToast(`Lỗi xem hàng đợi đồng bộ: ${err.message}`);
    }
  });

  $("btn-remote-queue-dryrun").addEventListener("click", async () => {
    const q = state.lastRemoteQueue;
    if (!q || !q.items || !q.items.length) {
      showToast("Hàng đợi chưa có sự kiện nào thay đổi để chạy thử.");
      return;
    }
    try {
      const res = await apiJson("/api/integrations/queue/push", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          dry_run: true,
          items: q.items.map((it) => ({
            event_id: it.event_id,
            approved_fields: it.changed_fields.map((f) => f.field),
          })),
        }),
      });
      showToast(
        `Dry-Run cả đợt: ${res.dry_run_count} sự kiện hợp lệ sẵn sàng đẩy (chưa gửi ghi thực nào).`
      );
    } catch (err) {
      showToast(`Lỗi Dry-Run cả đợt: ${err.message}`);
    }
  });

  async function refreshRemoteAuditPanel() {
    const provider = $("remote-provider-select").value;
    const recs = await apiJson(
      `/api/integrations/push/audit?provider=${encodeURIComponent(provider)}&limit=15`
    );
    $("remote-audit-summary").textContent =
      `Nhật ký ${provider}: ${recs.length} lần đẩy gần nhất (chỉ hoàn tác khi bật quyền ghi).`;
    const listEl = $("remote-audit-list");
    if (!recs.length) {
      listEl.innerHTML = `<div class="event-meta">Chưa có lần đẩy nào lên ${escapeHtml(provider)}.</div>`;
    } else {
      const allowWrite = $("caldav-allow-write").checked;
      const activeBatches = new Map();
      for (const r of recs) {
        if (!r.rolled_back && r.batch_id) {
          activeBatches.set(r.batch_id, (activeBatches.get(r.batch_id) || 0) + 1);
        }
      }
      let batchBarHtml = "";
      if (activeBatches.size > 0) {
        const batchBtns = Array.from(activeBatches.entries())
          .map(
            ([bid, cnt]) =>
              `<button type="button" class="btn btn-secondary btn-small btn-remote-audit-rollback-batch" data-batch-id="${escapeHtml(bid)}" ${allowWrite ? "" : 'disabled aria-disabled="true"'} aria-label="Hoàn tác cả đợt ${escapeHtml(bid.slice(0, 8))} gồm ${cnt} mục theo khóa If-Match">Hoàn tác cả đợt ${escapeHtml(bid.slice(0, 8))} (${cnt} mục · If-Match)</button>`
          )
          .join("");
        batchBarHtml = `<div class="btn-row">${batchBtns}</div>`;
      }
      listEl.innerHTML =
        batchBarHtml +
        recs
          .map((r) => {
            const stTag = r.rolled_back
              ? `<span class="badge">Đã hoàn tác</span>`
              : `<span class="badge">${escapeHtml(r.status)}</span>`;
            const batchMeta = r.batch_id ? ` · đợt ${escapeHtml(r.batch_id.slice(0, 8))}` : "";
            const rbBtn = r.rolled_back
              ? ""
              : `<button type="button" class="btn btn-secondary btn-small btn-remote-audit-rollback" data-push-id="${escapeHtml(r.push_id)}" ${allowWrite ? "" : 'disabled aria-disabled="true"'} aria-label="Hoàn tác lần đẩy ${escapeHtml(r.push_id.slice(0, 8))} theo khóa If-Match">Hoàn tác lần này (If-Match)</button>`;
            return `<div class="change-row">
            <div><strong>${escapeHtml(r.push_id.slice(0, 8))}</strong> ${stTag}${batchMeta}</div>
            <div class="event-meta">ETag: ${escapeHtml(r.before_etag || "—")} → ${escapeHtml(r.after_etag || "—")}</div>
            ${rbBtn}
          </div>`;
          })
          .join("");

      for (const bbtn of listEl.querySelectorAll(".btn-remote-audit-rollback-batch")) {
        bbtn.addEventListener("click", async () => {
          try {
            const res = await apiJson("/api/integrations/queue/rollback", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                batch_id: bbtn.dataset.batchId,
                allow_write: $("caldav-allow-write").checked,
                confirm_rollback: true,
                username: provider === "caldav" ? $("caldav-user-input").value.trim() || null : null,
                password: provider === "caldav" ? $("caldav-pass-input").value || null : null,
                bearer_token: provider !== "caldav" ? $("remote-bearer-input").value.trim() || null : null,
              }),
            });
            showToast(
              `Hoàn tác đợt ${res.batch_id.slice(0, 8)}: thành công ${res.rolled_back_count} · xung đột 412 dừng ${res.conflict_count} · từ chối ${res.rejected_count}.`
            );
            $("caldav-allow-write").checked = false;
            syncRemotePushButton();
            await refreshRemoteAuditPanel();
            await refreshEventsAndRevisions();
          } catch (err) {
            showToast(`Lỗi hoàn tác cả đợt lịch ngoài: ${err.message}`);
          }
        });
      }

      for (const btn of listEl.querySelectorAll(".btn-remote-audit-rollback")) {
        btn.addEventListener("click", async () => {
          try {
            const res = await apiJson("/api/integrations/push/rollback", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                push_id: btn.dataset.pushId,
                allow_write: $("caldav-allow-write").checked,
                confirm_rollback: true,
                username: provider === "caldav" ? $("caldav-user-input").value.trim() || null : null,
                password: provider === "caldav" ? $("caldav-pass-input").value || null : null,
                bearer_token: provider !== "caldav" ? $("remote-bearer-input").value.trim() || null : null,
              }),
            });
            showToast(res.message);
            await refreshRemoteAuditPanel();
            await refreshEventsAndRevisions();
          } catch (err) {
            showToast(`Lỗi hoàn tác lịch ngoài: ${err.message}`);
          }
        });
      }
    }
    $("remote-audit-panel").classList.remove("hidden");
  }

  $("btn-remote-audit-history")?.addEventListener("click", async () => {
    try {
      await refreshRemoteAuditPanel();
    } catch (err) {
      showToast(`Lỗi tải lịch sử đẩy lịch ngoài: ${err.message}`);
    }
  });
}

async function init() {
  initTheme();
  wireEvents();
  await Promise.all([refreshHealth(), loadPresets(), refreshEventsAndRevisions()]);
}

init();
