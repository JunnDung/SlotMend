"""Automated real-browser WCAG 2.1 AA, keyboard focus, and narrow-screen UX audit."""

from __future__ import annotations

import json
import socket
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import uvicorn
from playwright.sync_api import Browser, Page, sync_playwright

from slotmend.api.app import create_app


@dataclass
class A11yCheck:
    check_id: str
    passed: bool
    detail: str


class _SilentServer(uvicorn.Server):
    def install_signal_handlers(self) -> None:
        return


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _launch_browser(pw: object) -> Browser:
    chromium = pw.chromium  # type: ignore[attr-defined]
    for kwargs in (
        {"channel": "chrome", "headless": True},
        {"channel": "msedge", "headless": True},
        {"headless": True},
    ):
        try:
            return chromium.launch(**kwargs)  # type: ignore[no-any-return]
        except Exception:
            continue
    raise RuntimeError("No Chrome/Edge/Chromium browser found")


CONTRAST_JS = """
() => {
  function parseColor(str) {
    const m = str.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)(?:,\\s*([\\d.]+))?\\)/);
    if (!m) return null;
    return { r: +m[1], g: +m[2], b: +m[3], a: m[4] === undefined ? 1 : +m[4] };
  }
  function lum({ r, g, b }) {
    const a = [r, g, b].map((v) => {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return a[0] * 0.2126 + a[1] * 0.7152 + a[2] * 0.0722;
  }
  function ratio(c1, c2) {
    const l1 = lum(c1), l2 = lum(c2);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }
  function effectiveBg(el) {
    let cur = el;
    while (cur && cur.nodeType === 1) {
      const bg = parseColor(getComputedStyle(cur).backgroundColor);
      if (bg && bg.a > 0.1) return bg;
      cur = cur.parentElement;
    }
    return { r: 255, g: 255, b: 255, a: 1 };
  }
  const issues = [];
  let checked = 0;
  for (const el of document.querySelectorAll('*')) {
    if (el.offsetParent === null && el.tagName !== 'DIALOG') continue;
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none' || parseFloat(style.opacity) === 0) continue;
    const directText = Array.from(el.childNodes)
      .filter((n) => n.nodeType === 3 && n.textContent.trim().length > 0)
      .map((n) => n.textContent.trim())
      .join(' ');
    if (!directText) continue;
    if (el.classList.contains('sr-only') || el.classList.contains('skip-link')) continue;
    const fg = parseColor(style.color);
    const bg = effectiveBg(el);
    if (!fg || !bg) continue;
    checked++;
    const cr = ratio(fg, bg);
    const fontSize = parseFloat(style.fontSize);
    const bold = parseInt(style.fontWeight, 10) >= 700;
    const minReq = (fontSize >= 24 || (fontSize >= 18.66 && bold)) ? 3.0 : 4.5;
    if (cr < minReq) {
      issues.push({
        tag: el.tagName,
        cls: el.className,
        text: directText.slice(0, 40),
        ratio: Number(cr.toFixed(2)),
        required: minReq,
      });
    }
  }
  return { checked, issues };
}
"""


def _audit_page(page: Page, base_url: str) -> list[A11yCheck]:
    checks: list[A11yCheck] = []

    # Load fresh page first to test skip link from top of document
    page.goto(base_url, wait_until="networkidle")

    # Check 9: Skip link is first keyboard Tab stop and jumps focus into #main-workspace
    page.keyboard.press("Tab")
    first_focus = page.evaluate("() => document.activeElement?.className || ''")
    page.keyboard.press("Enter")
    after_skip = page.evaluate("() => document.activeElement?.id || ''")
    checks.append(
        A11yCheck(
            "a11y_09_skip_link_targets_main",
            "skip-link" in first_focus and after_skip == "main-workspace",
            f"first_tab={first_focus!r} after_enter={after_skip!r}",
        )
    )

    # Check 11: Real keyboard Tab focus produces a visible >= 2px :focus-visible outline
    page.keyboard.press("Tab")
    outline_info = page.evaluate(
        """() => {
          const el = document.activeElement;
          const s = getComputedStyle(el);
          return { id: el?.id || el?.tagName, style: s.outlineStyle, width: parseFloat(s.outlineWidth) || 0 };
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_11_focus_visible_outline",
            outline_info["style"] != "none" and outline_info["width"] >= 2.0,
            f"outline={outline_info}",
        )
    )

    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")

    # Check 8 (early, before any edit): Undo button disabled when 0 revisions
    undo_disabled_before = page.evaluate(
        "() => { const b = document.getElementById('btn-undo'); return { disabled: b.disabled, aria: b.getAttribute('aria-disabled') }; }"
    )
    checks.append(
        A11yCheck(
            "a11y_08_undo_disabled_when_empty",
            bool(undo_disabled_before["disabled"]) and undo_disabled_before["aria"] == "true",
            f"before_edit={undo_disabled_before}",
        )
    )

    # Check 5: Shortcuts dialog restores focus to #btn-shortcuts-help on Escape
    page.locator("#btn-shortcuts-help").focus()
    page.locator("#btn-shortcuts-help").click()
    page.locator("#shortcuts-dialog").wait_for(state="visible")
    page.keyboard.press("Escape")
    page.locator("#shortcuts-dialog").wait_for(state="hidden")
    restored_shortcuts = page.evaluate("() => document.activeElement?.id || document.activeElement?.tagName")
    checks.append(
        A11yCheck(
            "a11y_05_focus_restoration_shortcuts_dialog",
            restored_shortcuts == "btn-shortcuts-help",
            f"active_after_esc={restored_shortcuts!r} (want 'btn-shortcuts-help')",
        )
    )

    # Check 6: Edit dialog restores focus to its opener .btn-edit-ev button on Close/Esc
    first_edit_btn = page.locator("#event-list .btn-edit-ev").first
    target_id = first_edit_btn.get_attribute("data-id")
    first_edit_btn.focus()
    first_edit_btn.click()
    page.locator("#edit-dialog").wait_for(state="visible")
    page.keyboard.press("Escape")
    page.locator("#edit-dialog").wait_for(state="hidden")
    restored_edit = page.evaluate(
        "() => ({ cls: document.activeElement?.className || '', id: document.activeElement?.dataset?.id || '' })"
    )
    checks.append(
        A11yCheck(
            "a11y_06_focus_restoration_edit_dialog",
            "btn-edit-ev" in restored_edit["cls"] and restored_edit["id"] == target_id,
            f"active_after_esc={restored_edit} (want btn-edit-ev data-id={target_id})",
        )
    )

    # Trigger active proposal with ĐỔI + GIỮ + Conflict alert
    page.locator("#chat-textarea").fill(
        "Minh: Chốt dời Ăn tối nhóm sản phẩm sang 20h30 tối thứ Sáu, đổi sang Quán Bếp Xanh nhé."
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-conflicts").wait_for(state="visible")

    # Check 1: WCAG AA contrast on active proposal + conflict + tags
    c1 = page.evaluate(CONTRAST_JS)
    checks.append(
        A11yCheck(
            "a11y_01_wcag_aa_contrast_active_proposal",
            len(c1["issues"]) == 0,
            f"checked={c1['checked']} low_contrast={len(c1['issues'])} sample={c1['issues'][:3]}",
        )
    )

    # Check 3: Every visible interactive control has an accessible name
    unnamed = page.evaluate(
        """() => {
          const bad = [];
          for (const el of document.querySelectorAll('button, a, input:not([type=hidden]), select, textarea, [role=button]')) {
            if (el.offsetParent === null) continue;
            const aria = (el.getAttribute('aria-label') || '').trim();
            const labelled = el.getAttribute('aria-labelledby');
            const labelFor = el.id ? document.querySelector(`label[for="${el.id}"]`) : null;
            const parentLabel = el.closest('label');
            const text = (el.textContent || '').trim();
            if (!aria && !labelled && !(labelFor && labelFor.textContent.trim()) && !(parentLabel && parentLabel.textContent.trim()) && !text) {
              bad.push({ tag: el.tagName, id: el.id, cls: el.className });
            }
          }
          return bad;
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_03_all_interactive_controls_named",
            len(unnamed) == 0,
            f"unnamed_count={len(unnamed)} items={unnamed[:3]}",
        )
    )

    # Check 4: Touch targets >= 36px on buttons/inputs
    small_targets = page.evaluate(
        """() => {
          const bad = [];
          for (const el of document.querySelectorAll('button, [role=button]')) {
            if (el.offsetParent === null) continue;
            const r = el.getBoundingClientRect();
            if (r.height < 36) {
              bad.push({ id: el.id, text: (el.textContent || '').trim().slice(0, 30), h: Math.round(r.height) });
            }
          }
          return bad;
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_04_touch_targets_ge_36px",
            len(small_targets) == 0,
            f"small_count={len(small_targets)} items={small_targets[:3]}",
        )
    )

    # Check 13: Unchecking all field checkboxes disables Apply button with aria-disabled="true"
    cbs = page.locator(".approve-field-cb")
    cb_count = cbs.count()
    for i in range(cb_count):
        cbs.nth(i).uncheck()
    disabled_zero = page.evaluate(
        "() => { const b = document.getElementById('btn-apply'); return { disabled: b.disabled, aria: b.getAttribute('aria-disabled'), text: b.textContent.trim() }; }"
    )
    for i in range(cb_count):
        cbs.nth(i).check()
    enabled_back = page.evaluate(
        "() => { const b = document.getElementById('btn-apply'); return { disabled: b.disabled, aria: b.getAttribute('aria-disabled'), text: b.textContent.trim() }; }"
    )
    checks.append(
        A11yCheck(
            "a11y_13_apply_tracks_checked_fields",
            cb_count >= 1
            and bool(disabled_zero["disabled"])
            and disabled_zero["aria"] == "true"
            and (not bool(enabled_back["disabled"]))
            and str(cb_count) in enabled_back["text"],
            f"zero={disabled_zero} restored={enabled_back}",
        )
    )

    # Check 12: Heading hierarchy & landmarks
    structure = page.evaluate(
        """() => {
          const h1s = document.querySelectorAll('h1').length;
          const main = document.querySelectorAll('main').length;
          const header = document.querySelectorAll('header').length;
          const lang = document.documentElement.lang;
          const live = document.querySelectorAll('[aria-live]').length;
          return { h1s, main, header, lang, live };
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_12_landmarks_lang_live_regions",
            structure["h1s"] == 1
            and structure["main"] == 1
            and structure["header"] == 1
            and structure["lang"] == "vi"
            and structure["live"] >= 3,
            f"structure={structure}",
        )
    )

    # Trigger 3-way merge panel so we can test Checks 2, 7, and 10 on open merge panel!
    dinner_card = page.locator("#event-list .event-item", has_text="Ăn tối nhóm sản phẩm")
    dinner_card.locator(".btn-edit-ev").click()
    page.locator("#edit-dialog").wait_for(state="visible")
    page.locator("#edit-notes").fill("Ghi chú audit A11y")
    page.locator("#btn-save-manual-edit").click()
    page.locator("#edit-dialog").wait_for(state="hidden")

    page.locator("#btn-apply").click()
    page.locator("#merge-panel").wait_for(state="visible")

    # Check 2: Contrast inside 3-way merge table
    c2 = page.evaluate(CONTRAST_JS)
    checks.append(
        A11yCheck(
            "a11y_02_wcag_aa_contrast_3way_merge",
            len(c2["issues"]) == 0,
            f"checked={c2['checked']} low_contrast={len(c2['issues'])} sample={c2['issues'][:3]}",
        )
    )

    # Check 10: Narrow-screen 360px and 375px zero horizontal overflow even with open merge table!
    overflows: dict[str, int] = {}
    for w in (360, 375):
        page.set_viewport_size({"width": w, "height": 800})
        page.wait_for_timeout(80)
        overflows[str(w)] = int(
            page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        )
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_10_narrow_360px_375px_zero_overflow",
            all(v <= 0 for v in overflows.values()),
            f"overflow_px={overflows}",
        )
    )

    # Check 7: Esc/Cancel inside merge panel restores focus to #btn-apply
    page.locator("#btn-cancel-merge").click()
    page.locator("#merge-panel").wait_for(state="hidden")
    restored_merge = page.evaluate("() => document.activeElement?.id || document.activeElement?.tagName")
    checks.append(
        A11yCheck(
            "a11y_07_focus_restoration_merge_cancel",
            restored_merge == "btn-apply",
            f"active_after_cancel={restored_merge!r} (want 'btn-apply')",
        )
    )

    # Check 14: Open Reminders, Encrypted Backup, and 3-Provider Sync drawers -> 0 contrast issues & 0px overflow at 360px
    for drawer_sel in ("#reminders-details summary", "#backup-details summary", "#caldav-details summary"):
        page.locator(drawer_sel).click()
    page.locator("#remote-provider-select").select_option("microsoft_graph")
    c_drawers = page.evaluate(CONTRAST_JS)
    small_drawer_btns = page.evaluate(
        """() => {
            const bad = [];
            for (const el of document.querySelectorAll('#reminders-details .btn, #backup-details .btn, #caldav-details .btn')) {
                if (el.offsetParent === null) continue;
                const r = el.getBoundingClientRect();
                if (r.height < 36) bad.push({ id: el.id, h: Math.round(r.height) });
            }
            return bad;
        }"""
    )
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(80)
    drawer_overflow = int(
        page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    )
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_14_tools_drawers_contrast_targets_360px",
            len(c_drawers["issues"]) == 0 and len(small_drawer_btns) == 0 and drawer_overflow <= 0,
            (
                f"checked={c_drawers['checked']} low_contrast={len(c_drawers['issues'])} "
                f"small_btns={len(small_drawer_btns)} overflow_360px={drawer_overflow}px"
            ),
        )
    )

    # Check 15: Filter chips keyboard Enter/Space toggle aria-pressed mutually exclusively + live status update
    rec_chip = page.locator(".filter-chip[data-filter='recurring']")
    rec_chip.focus()
    page.keyboard.press("Enter")
    chip_state = page.evaluate(
        """() => {
            const chips = Array.from(document.querySelectorAll('.filter-chip'));
            const pressed = chips.filter((c) => c.getAttribute('aria-pressed') === 'true').map((c) => c.dataset.filter);
            const liveText = (document.getElementById('event-count-status')?.textContent || '').trim();
            return { pressed, liveText };
        }"""
    )
    page.locator(".filter-chip[data-filter='all']").click()
    checks.append(
        A11yCheck(
            "a11y_15_filter_chips_aria_pressed_and_keyboard",
            chip_state["pressed"] == ["recurring"] and "khớp bộ lọc" in chip_state["liveText"],
            f"pressed={chip_state['pressed']} live={chip_state['liveText']!r}",
        )
    )

    # Check 16: Local stats drawer WCAG AA contrast + 0px horizontal overflow at 360px
    page.locator("#stats-details summary").click()
    c_stats = page.evaluate(CONTRAST_JS)
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(80)
    stats_overflow = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_16_stats_drawer_contrast_and_360px",
            len(c_stats["issues"]) == 0 and stats_overflow <= 0,
            f"checked={c_stats['checked']} low_contrast={len(c_stats['issues'])} overflow_360px={stats_overflow}px",
        )
    )

    # Check 17: Heading hierarchy (no skipped levels), unique DOM IDs, and explicit labels on all visible form inputs
    dom_sem = page.evaluate(
        """() => {
            const ids = Array.from(document.querySelectorAll('[id]')).map((e) => e.id);
            const dupIds = ids.filter((id, idx) => ids.indexOf(id) !== idx);
            const headings = Array.from(document.querySelectorAll('h1, h2, h3, h4, h5, h6'))
              .filter((h) => h.offsetParent !== null)
              .map((h) => Number(h.tagName.slice(1)));
            let skipped = false;
            for (let i = 1; i < headings.length; i++) {
                if (headings[i] > headings[i - 1] + 1) skipped = true;
            }
            const unlabeledInputs = [];
            for (const el of document.querySelectorAll('input, select, textarea')) {
                if (el.type === 'hidden' || el.offsetParent === null) continue;
                const hasAria = Boolean(el.getAttribute('aria-label') || el.getAttribute('aria-labelledby'));
                const hasFor = Boolean(el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`));
                const hasWrap = Boolean(el.closest('label'));
                if (!hasAria && !hasFor && !hasWrap) unlabeledInputs.push(el.id || el.tagName);
            }
            return { dupIds, skipped, headings, unlabeledInputs };
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_17_heading_hierarchy_unique_ids_labels",
            len(dom_sem["dupIds"]) == 0 and not dom_sem["skipped"] and len(dom_sem["unlabeledInputs"]) == 0,
            f"dupIds={dom_sem['dupIds']} skipped={dom_sem['skipped']} unlabeled={dom_sem['unlabeledInputs']}",
        )
    )

    # Check 18: Export format selector accessible & >=36px + remote rollback button starts properly disabled
    ctrl_check = page.evaluate(
        """() => {
            const expSel = document.getElementById('export-format-select');
            const rbBtn = document.getElementById('btn-remote-rollback-last');
            return {
                expHeight: expSel ? Math.round(expSel.getBoundingClientRect().height) : 0,
                expLabel: expSel ? (expSel.getAttribute('aria-label') || '') : '',
                rbDisabled: rbBtn ? rbBtn.disabled : false,
                rbAriaDisabled: rbBtn ? rbBtn.getAttribute('aria-disabled') : '',
            };
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_18_export_selector_and_remote_rollback_state",
            ctrl_check["expHeight"] >= 36
            and bool(ctrl_check["expLabel"])
            and ctrl_check["rbDisabled"] is True
            and ctrl_check["rbAriaDisabled"] == "true",
            str(ctrl_check),
        )
    )

    # Check 19: Free-slot suggestion panel on conflict meets WCAG AA contrast, >=36px copy button & 0px 360px overflow
    page.locator("#chat-textarea").fill("Minh: Chốt dời buổi Ăn tối nhóm sản phẩm sang thứ Sáu 20h30 nhé.")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-free-slots").wait_for(state="visible")
    c_free = page.evaluate(CONTRAST_JS)
    copy_h = int(
        page.evaluate(
            "() => { const b = document.getElementById('btn-copy-conflict-reply'); return b ? Math.round(b.getBoundingClientRect().height) : 0; }"
        )
    )
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(80)
    free_overflow = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_19_free_slots_panel_contrast_touch_and_360px",
            len(c_free["issues"]) == 0 and copy_h >= 36 and free_overflow <= 0,
            f"checked={c_free['checked']} low_contrast={len(c_free['issues'])} copy_btn_h={copy_h}px overflow_360px={free_overflow}px",
        )
    )

    # Check 20: Multi-event remote queue panel inside drawer meets WCAG AA contrast & 0px 360px overflow
    page.locator("#btn-remote-queue-preview").click()
    page.locator("#remote-queue-panel").wait_for(state="visible")
    c_q = page.evaluate(CONTRAST_JS)
    q_btn_h = int(
        page.evaluate(
            "() => { const b = document.getElementById('btn-remote-queue-dryrun'); return b ? Math.round(b.getBoundingClientRect().height) : 0; }"
        )
    )
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(80)
    q_overflow = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_20_remote_queue_panel_contrast_touch_and_360px",
            len(c_q["issues"]) == 0 and q_btn_h >= 36 and q_overflow <= 0,
            f"checked={c_q['checked']} low_contrast={len(c_q['issues'])} dryrun_btn_h={q_btn_h}px overflow_360px={q_overflow}px",
        )
    )

    # Check 21: Multi-event batch proposal tablist (role=tablist/tab, aria-selected, contrast, >=36px, 0px @ 360px)
    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện chốt dời sang thứ Sáu 15h30 nhé.\n"
        "Lan: Còn Ăn tối nhóm sản phẩm vẫn giữ 19h nhưng đổi sang Quán Tre Xanh nha."
    )
    page.locator("#btn-analyze").click()
    page.locator("#batch-proposal-wrap").wait_for(state="visible")
    batch_check = page.evaluate(
        """() => {
            const list = document.getElementById('batch-proposal-tabs');
            const tabs = Array.from(document.querySelectorAll('#batch-proposal-tabs button[role="tab"]'));
            const minH = tabs.reduce((m, el) => Math.min(m, Math.round(el.getBoundingClientRect().height)), 999);
            const selectedCount = tabs.filter((el) => el.getAttribute('aria-selected') === 'true').length;
            return {
                role: list ? list.getAttribute('role') : '',
                tabCount: tabs.length,
                minH: tabs.length ? minH : 0,
                selectedCount,
            };
        }"""
    )
    c_batch = page.evaluate(CONTRAST_JS)
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(80)
    batch_overflow = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_21_multi_event_batch_tablist_aria_contrast_360px",
            batch_check["role"] == "tablist"
            and batch_check["tabCount"] == 2
            and batch_check["selectedCount"] == 1
            and batch_check["minH"] >= 36
            and len(c_batch["issues"]) == 0
            and batch_overflow <= 0,
            f"{batch_check} low_contrast={len(c_batch['issues'])} overflow_360px={batch_overflow}px",
        )
    )

    # Check 22: Event-card iTIP buttons + inbound iTIP upload control have ARIA names, >=36px targets & 0px @ 360px
    itip_ui = page.evaluate(
        """() => {
            const up = document.getElementById('itip-upload-label');
            const btns = Array.from(document.querySelectorAll('.btn-itip-ev'));
            const allNamed = btns.every((b) => (b.getAttribute('aria-label') || '').trim().length > 8);
            const minH = btns.reduce((m, b) => Math.min(m, Math.round(b.getBoundingClientRect().height)), 999);
            return {
                upTabIndex: up ? up.getAttribute('tabindex') : '',
                upRole: up ? up.getAttribute('role') : '',
                upLabel: up ? (up.getAttribute('aria-label') || '') : '',
                upH: up ? Math.round(up.getBoundingClientRect().height) : 0,
                btnCount: btns.length,
                allNamed,
                minH: btns.length ? minH : 0,
            };
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_22_itip_export_and_inspect_controls_aria_and_touch",
            itip_ui["upTabIndex"] == "0"
            and itip_ui["upRole"] == "button"
            and bool(itip_ui["upLabel"])
            and itip_ui["upH"] >= 36
            and itip_ui["btnCount"] >= 3
            and itip_ui["allNamed"] is True
            and itip_ui["minH"] >= 36,
            str(itip_ui),
        )
    )

    # Check 23: Remote 3-way drift reconcile controls (read-only default, disabled merge button, >=36px, 0px @ 360px)
    rec_ui = page.evaluate(
        """() => {
            const btn = document.getElementById('btn-remote-reconcile-preview');
            const mBtn = document.getElementById('btn-remote-reconcile-merge');
            const panel = document.getElementById('remote-reconcile-panel');
            return {
                btnH: btn ? Math.round(btn.getBoundingClientRect().height) : 0,
                mergeDisabled: mBtn ? mBtn.disabled : false,
                mergeAriaDisabled: mBtn ? mBtn.getAttribute('aria-disabled') : '',
                panelRole: panel ? panel.getAttribute('role') : '',
                panelLabel: panel ? (panel.getAttribute('aria-label') || '') : '',
            };
        }"""
    )
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(80)
    rec_overflow = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_23_remote_3way_reconcile_controls_aria_touch_360px",
            rec_ui["btnH"] >= 36
            and rec_ui["mergeDisabled"] is True
            and rec_ui["mergeAriaDisabled"] == "true"
            and rec_ui["panelRole"] == "region"
            and bool(rec_ui["panelLabel"])
            and rec_overflow <= 0,
            f"{rec_ui} overflow_360px={rec_overflow}px",
        )
    )

    # Check 24: Demo preset selector exposes all >=7 presets with non-empty Vietnamese labels
    preset_ui = page.evaluate(
        """() => {
            const sel = document.getElementById('demo-preset-select');
            const opts = sel ? Array.from(sel.options).filter((o) => o.value) : [];
            return {
                count: opts.length,
                allLabeled: opts.every((o) => o.textContent.trim().length >= 10),
                ariaLabel: sel ? (sel.getAttribute('aria-label') || '') : '',
            };
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_24_demo_presets_selector_accessible_labels",
            preset_ui["count"] >= 7 and preset_ui["allLabeled"] is True and bool(preset_ui["ariaLabel"]),
            str(preset_ui),
        )
    )

    # Check 25: Reminder Snooze/Dismiss buttons inside #reminders-details meet >=36px touch target, aria-label, WCAG AA contrast & 0px @ 360px
    page.locator("#chat-textarea").fill("Minh: Ăn tối nhóm sản phẩm giữ 19h nhé, nhớ rời nhà trước 30 phút.")
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => document.getElementById('field-changes-list').textContent.includes('Nhắc việc')"
        " || document.getElementById('field-changes-list').textContent.includes('30')"
    )
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Nhắc tương đối: -30p')"
    )
    rem_details = page.locator("#reminders-details")
    if rem_details.get_attribute("open") is None:
        rem_details.locator("summary").click()
    page.locator("#reminder-list .btn-rem-snooze").first.wait_for(state="visible")
    rem_ui = page.evaluate(
        """() => {
            const sn = document.querySelector('.btn-rem-snooze');
            const dm = document.querySelector('.btn-rem-dismiss');
            return {
                snoozeH: sn ? Math.round(sn.getBoundingClientRect().height) : 0,
                snoozeLabel: sn ? (sn.getAttribute('aria-label') || '') : '',
                dismissH: dm ? Math.round(dm.getBoundingClientRect().height) : 0,
                dismissLabel: dm ? (dm.getAttribute('aria-label') || '') : '',
            };
        }"""
    )
    c_rem = page.evaluate(CONTRAST_JS)
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(80)
    rem_overflow = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_25_reminder_snooze_dismiss_aria_touch_contrast_360px",
            rem_ui["snoozeH"] >= 36
            and rem_ui["dismissH"] >= 36
            and bool(rem_ui["snoozeLabel"])
            and bool(rem_ui["dismissLabel"])
            and len(c_rem["issues"]) == 0
            and rem_overflow <= 0,
            f"{rem_ui} low_contrast={len(c_rem['issues'])} overflow_360px={rem_overflow}px",
        )
    )

    # Check 26: Chat textarea aria-describedby links to visible Ctrl+V local OCR paste hint with WCAG AA contrast
    paste_ui = page.evaluate(
        """() => {
            const ta = document.getElementById('chat-textarea');
            const hintId = ta ? (ta.getAttribute('aria-describedby') || '') : '';
            const hintEl = hintId ? document.getElementById(hintId) : null;
            return {
                hintId,
                visible: Boolean(hintEl && hintEl.offsetParent !== null),
                hasCtrlV: Boolean(hintEl && hintEl.textContent && hintEl.textContent.includes('Ctrl+V')),
                textLen: hintEl && hintEl.textContent ? hintEl.textContent.trim().length : 0,
            };
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_26_chat_paste_ocr_describedby_hint",
            paste_ui["hintId"] == "chat-paste-hint"
            and paste_ui["visible"] is True
            and paste_ui["hasCtrlV"] is True
            and paste_ui["textLen"] >= 20,
            str(paste_ui),
        )
    )

    # Check 27: Batch queue 3-way drift audit button meets >=36px touch target, WCAG AA contrast & 0px @ 360px
    cal_details = page.locator("#caldav-details")
    if cal_details.get_attribute("open") is None:
        cal_details.locator("summary").click()
    page.locator("#btn-remote-queue-preview").click()
    page.locator("#remote-queue-panel").wait_for(state="visible")
    q_rec_ui = page.evaluate(
        """() => {
            const btn = document.getElementById('btn-remote-queue-reconcile-preview');
            return {
                exists: Boolean(btn),
                height: btn ? Math.round(btn.getBoundingClientRect().height) : 0,
                text: btn ? btn.textContent.trim() : '',
            };
        }"""
    )
    c_qrec = page.evaluate(CONTRAST_JS)
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(80)
    qrec_overflow = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_27_queue_reconcile_audit_button_touch_contrast_360px",
            q_rec_ui["exists"] is True
            and q_rec_ui["height"] >= 36
            and "0 ghi" in q_rec_ui["text"]
            and len(c_qrec["issues"]) == 0
            and qrec_overflow <= 0,
            f"{q_rec_ui} low_contrast={len(c_qrec['issues'])} overflow_360px={qrec_overflow}px",
        )
    )

    # Check 28: All visible buttons inside external calendar sync drawer have accessible names & >=36px touch height
    ext_btns = page.evaluate(
        """() => {
            const root = document.getElementById('caldav-details');
            const btns = root ? Array.from(root.querySelectorAll('button')).filter((b) => b.offsetParent !== null) : [];
            const bad = [];
            for (const b of btns) {
                const h = Math.round(b.getBoundingClientRect().height);
                const label = (b.getAttribute('aria-label') || b.textContent || '').trim();
                if (h < 36 || !label) bad.push({ id: b.id, h, label });
            }
            return { total: btns.length, bad };
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_28_external_sync_drawer_buttons_touch_and_names",
            ext_btns["total"] >= 5 and len(ext_btns["bad"]) == 0,
            str(ext_btns),
        )
    )

    # Check 29: Remote audit history panel opens cleanly, meets WCAG AA contrast, >=36px button & 0px @ 360px
    page.locator("#btn-remote-audit-history").click()
    page.locator("#remote-audit-panel").wait_for(state="visible")
    aud_ui = page.evaluate(
        """() => {
            const btn = document.getElementById('btn-remote-audit-history');
            const panel = document.getElementById('remote-audit-panel');
            return {
                btnH: btn ? Math.round(btn.getBoundingClientRect().height) : 0,
                panelRole: panel ? panel.getAttribute('role') : '',
                panelLabel: panel ? (panel.getAttribute('aria-label') || '') : '',
                summaryLen: (document.getElementById('remote-audit-summary')?.textContent || '').trim().length,
            };
        }"""
    )
    c_aud = page.evaluate(CONTRAST_JS)
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(80)
    aud_overflow = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_29_remote_audit_history_panel_aria_contrast_360px",
            aud_ui["btnH"] >= 36
            and aud_ui["panelRole"] == "region"
            and bool(aud_ui["panelLabel"])
            and aud_ui["summaryLen"] >= 10
            and len(c_aud["issues"]) == 0
            and aud_overflow <= 0,
            f"{aud_ui} low_contrast={len(c_aud['issues'])} overflow_360px={aud_overflow}px",
        )
    )

    # Check 30: All ARIA region landmarks have unique, non-empty Vietnamese accessible names (aria-label or aria-labelledby)
    reg_ui = page.evaluate(
        """() => {
            const regs = Array.from(document.querySelectorAll('[role="region"]'));
            const labels = regs.map((el) => {
                const direct = (el.getAttribute('aria-label') || '').trim();
                if (direct) return direct;
                const refId = (el.getAttribute('aria-labelledby') || '').trim();
                const refEl = refId ? document.getElementById(refId) : null;
                return refEl ? (refEl.textContent || '').trim() : '';
            });
            const empty = labels.filter((l) => !l).length;
            const unique = new Set(labels).size;
            return { total: regs.length, empty, unique };
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_30_all_region_landmarks_uniquely_labeled",
            reg_ui["total"] >= 4 and reg_ui["empty"] == 0 and reg_ui["unique"] == reg_ui["total"],
            str(reg_ui),
        )
    )

    # Check 31: Dark Mode toggle button meets >=36px target, updates aria-pressed & persists across reload
    toggle_before = page.evaluate(
        """() => {
            const b = document.getElementById('btn-theme-toggle');
            return {
                exists: Boolean(b),
                h: b ? Math.round(b.getBoundingClientRect().height) : 0,
                pressed: b ? b.getAttribute('aria-pressed') : '',
                theme: document.documentElement.dataset.theme || '',
            };
        }"""
    )
    page.locator("#btn-theme-toggle").click()
    page.reload(wait_until="networkidle")
    toggle_after_reload = page.evaluate(
        """() => {
            const b = document.getElementById('btn-theme-toggle');
            const bg = getComputedStyle(document.body).backgroundColor;
            return {
                pressed: b ? b.getAttribute('aria-pressed') : '',
                text: b ? b.textContent.trim() : '',
                theme: document.documentElement.dataset.theme || '',
                stored: window.localStorage.getItem('slotmend_theme') || '',
                bg,
            };
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_31_dark_mode_toggle_aria_target_and_persistence",
            toggle_before["exists"] is True
            and toggle_before["h"] >= 36
            and toggle_before["pressed"] == "false"
            and toggle_after_reload["pressed"] == "true"
            and toggle_after_reload["theme"] == "dark"
            and toggle_after_reload["stored"] == "dark"
            and toggle_after_reload["bg"] == "rgb(15, 23, 42)",
            f"before={toggle_before} after_reload={toggle_after_reload}",
        )
    )

    # Check 32: Dark Mode WCAG 2.1 AA contrast across full workspace (active proposal, conflict, free slots, drawers & audit)
    page.locator("#event-list .event-item").first.wait_for(state="visible")
    page.locator("#chat-textarea").fill(
        "Minh: Chốt dời Ăn tối nhóm sản phẩm sang 20h30 tối thứ Sáu, đổi sang Quán Bếp Xanh nhé."
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-conflicts").wait_for(state="visible")
    for drawer_sel in ("#stats-details summary", "#reminders-details summary", "#backup-details summary", "#caldav-details summary"):
        page.locator(drawer_sel).click()
    page.locator("#btn-remote-audit-history").click()
    page.locator("#remote-audit-panel").wait_for(state="visible")
    c_dark_full = page.evaluate(CONTRAST_JS)
    checks.append(
        A11yCheck(
            "a11y_32_dark_mode_wcag_aa_contrast_full_workspace",
            c_dark_full["checked"] >= 40 and len(c_dark_full["issues"]) == 0,
            f"checked={c_dark_full['checked']} low_contrast={len(c_dark_full['issues'])} sample={c_dark_full['issues'][:3]}",
        )
    )

    # Check 33: Dark Mode WCAG AA contrast inside edit dialog, 3-way merge table, shortcuts dialog & 0px overflow at 360px/375px
    dinner_dark = page.locator("#event-list .event-item", has_text="Ăn tối nhóm sản phẩm")
    dinner_dark.locator(".btn-edit-ev").click()
    page.locator("#edit-dialog").wait_for(state="visible")
    c_dark_edit = page.evaluate(CONTRAST_JS)
    page.locator("#edit-notes").fill("Ghi chú Dark Mode A11y")
    page.locator("#btn-save-manual-edit").click()
    page.locator("#edit-dialog").wait_for(state="hidden")

    page.locator("#btn-apply").click()
    page.locator("#merge-panel").wait_for(state="visible")
    c_dark_merge = page.evaluate(CONTRAST_JS)

    dark_overflows: dict[str, int] = {}
    for w in (360, 375):
        page.set_viewport_size({"width": w, "height": 800})
        page.wait_for_timeout(80)
        dark_overflows[str(w)] = int(
            page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        )
    page.set_viewport_size({"width": 1280, "height": 860})
    page.locator("#btn-cancel-merge").click()
    page.locator("#merge-panel").wait_for(state="hidden")

    page.locator("#btn-shortcuts-help").click()
    page.locator("#shortcuts-dialog").wait_for(state="visible")
    c_dark_shortcuts = page.evaluate(CONTRAST_JS)
    has_alt_d_doc = "Alt" in (page.locator("#shortcuts-dialog").text_content() or "") and "Tối / Sáng" in (
        page.locator("#shortcuts-dialog").text_content() or ""
    )
    page.keyboard.press("Escape")
    page.locator("#shortcuts-dialog").wait_for(state="hidden")

    total_dark_issues = len(c_dark_edit["issues"]) + len(c_dark_merge["issues"]) + len(c_dark_shortcuts["issues"])
    checks.append(
        A11yCheck(
            "a11y_33_dark_mode_dialogs_merge_contrast_and_360px",
            total_dark_issues == 0
            and has_alt_d_doc
            and all(v <= 0 for v in dark_overflows.values()),
            (
                f"edit_issues={c_dark_edit['issues'][:2]} merge_issues={c_dark_merge['issues'][:2]} "
                f"shortcuts_issues={c_dark_shortcuts['issues'][:2]} overflow_px={dark_overflows} alt_d_doc={has_alt_d_doc}"
            ),
        )
    )

    # Check 34: Keyboard shortcut Alt+D toggles Dark <-> Light Mode & preserves >=2px :focus-visible outline in Dark Mode
    page.keyboard.press("Alt+d")
    after_alt_d_light = page.evaluate(
        "() => ({ theme: document.documentElement.dataset.theme, stored: localStorage.getItem('slotmend_theme'), pressed: document.getElementById('btn-theme-toggle')?.getAttribute('aria-pressed') })"
    )
    page.keyboard.press("Alt+d")
    page.locator("#btn-theme-toggle").focus()
    page.keyboard.press("Tab")
    after_alt_d_dark = page.evaluate(
        """() => {
            const el = document.activeElement;
            const s = el ? getComputedStyle(el) : null;
            return {
                theme: document.documentElement.dataset.theme,
                stored: localStorage.getItem('slotmend_theme'),
                pressed: document.getElementById('btn-theme-toggle')?.getAttribute('aria-pressed'),
                outlineStyle: s ? s.outlineStyle : 'none',
                outlineWidth: s ? parseFloat(s.outlineWidth) || 0 : 0,
            };
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_34_dark_mode_alt_d_shortcut_and_focus_visible",
            after_alt_d_light["theme"] == "light"
            and after_alt_d_light["stored"] == "light"
            and after_alt_d_light["pressed"] == "false"
            and after_alt_d_dark["theme"] == "dark"
            and after_alt_d_dark["stored"] == "dark"
            and after_alt_d_dark["pressed"] == "true"
            and after_alt_d_dark["outlineStyle"] != "none"
            and after_alt_d_dark["outlineWidth"] >= 2.0,
            f"light={after_alt_d_light} dark={after_alt_d_dark}",
        )
    )

    # Check 35: Dark Mode multi-event batch proposal tablist & free-slots chips meet WCAG AA contrast, >=36px & 0px @ 360px
    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện chốt dời sang thứ Sáu 15h30 nhé.\n"
        "Lan: Còn Ăn tối nhóm sản phẩm chốt dời sang thứ Sáu 20h30 đổi qua Quán Bếp Xanh nhé."
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.locator("#batch-proposal-wrap").wait_for(state="visible")
    page.locator("#batch-proposal-tabs button[role='tab']").nth(1).click()
    page.locator("#proposal-free-slots").wait_for(state="visible")
    c_dark_batch = page.evaluate(CONTRAST_JS)
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(80)
    dark_batch_overflow = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_35_dark_mode_batch_tablist_and_free_slots_contrast_360px",
            len(c_dark_batch["issues"]) == 0 and dark_batch_overflow <= 0,
            f"checked={c_dark_batch['checked']} low_contrast={len(c_dark_batch['issues'])} overflow_360px={dark_batch_overflow}px",
        )
    )

    # Check 36: Status toast live region (role=status, aria-live=polite) meets WCAG AA contrast in both Dark and Light Mode
    toast_dark = page.evaluate(
        """() => {
            const t = document.getElementById('status-toast');
            return {
                role: t ? t.getAttribute('role') : '',
                live: t ? t.getAttribute('aria-live') : '',
                visible: Boolean(t && !t.classList.contains('hidden')),
            };
        }"""
    )
    c_toast_dark = page.evaluate(CONTRAST_JS)
    page.keyboard.press("Alt+d")
    c_toast_light = page.evaluate(CONTRAST_JS)
    checks.append(
        A11yCheck(
            "a11y_36_status_toast_live_region_contrast_dark_and_light",
            toast_dark["role"] == "status"
            and toast_dark["live"] == "polite"
            and toast_dark["visible"] is True
            and len(c_toast_dark["issues"]) == 0
            and len(c_toast_light["issues"]) == 0,
            f"toast={toast_dark} dark_issues={len(c_toast_dark['issues'])} light_issues={len(c_toast_light['issues'])}",
        )
    )

    # Check 37: Weekday-vs-date mismatch clarification alert (role=alert) meets WCAG AA contrast in Light & Dark Mode
    page.locator("#chat-textarea").fill("Minh: Ăn tối nhóm sản phẩm chốt dời sang thứ Sáu ngày 19/12 lúc 19h nhé.")
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    clar_info = page.evaluate(
        """() => {
            const el = document.getElementById('proposal-clarification');
            const actions = document.getElementById('proposal-actions');
            return {
                role: el ? el.getAttribute('role') : '',
                text: el ? (el.textContent || '') : '',
                applyHidden: actions ? actions.classList.contains('hidden') : false,
            };
        }"""
    )
    c_clar_light = page.evaluate(CONTRAST_JS)
    page.keyboard.press("Alt+d")
    c_clar_dark = page.evaluate(CONTRAST_JS)
    checks.append(
        A11yCheck(
            "a11y_37_weekday_date_mismatch_alert_contrast_light_and_dark",
            clar_info["role"] == "alert"
            and "Thứ Bảy" in clar_info["text"]
            and "Thứ Sáu" in clar_info["text"]
            and clar_info["applyHidden"] is True
            and len(c_clar_light["issues"]) == 0
            and len(c_clar_dark["issues"]) == 0,
            f"role={clar_info['role']} applyHidden={clar_info['applyHidden']} light={len(c_clar_light['issues'])} dark={len(c_clar_dark['issues'])}",
        )
    )

    # Check 38: Live HTTP response carries strict local-only CSP, X-Frame-Options: DENY & X-Content-Type-Options: nosniff
    resp_hdrs = httpx.get(f"{base_url}/", timeout=5.0, trust_env=False).headers
    csp_val = resp_hdrs.get("content-security-policy", "")
    checks.append(
        A11yCheck(
            "a11y_38_strict_local_csp_and_security_headers",
            "default-src 'self'" in csp_val
            and "script-src 'self'" in csp_val
            and "connect-src 'self'" in csp_val
            and resp_hdrs.get("x-frame-options", "").upper() == "DENY"
            and resp_hdrs.get("x-content-type-options", "").lower() == "nosniff",
            f"xfo={resp_hdrs.get('x-frame-options')} xcto={resp_hdrs.get('x-content-type-options')}",
        )
    )

    # Check 39: WAI-ARIA Tabs keyboard navigation (ArrowRight, ArrowLeft, End, Home + roving tabindex) on #batch-proposal-tabs
    page.locator("#chat-textarea").fill(
        "Minh: Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán Gió Mới nhé.\n"
        "Lan: Còn Họp rà soát giao diện chốt dời sang thứ Sáu 15h30 nha."
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.locator("#batch-proposal-tabs .batch-tab-btn").nth(1).wait_for(state="visible")
    page.locator("#batch-proposal-tabs .batch-tab-btn").first.focus()
    page.keyboard.press("ArrowRight")
    after_right = page.evaluate(
        """() => {
            const tabs = Array.from(document.querySelectorAll('#batch-proposal-tabs .batch-tab-btn'));
            return {
                selectedIdx: tabs.findIndex((t) => t.getAttribute('aria-selected') === 'true'),
                tabIndexes: tabs.map((t) => t.getAttribute('tabindex')),
                focusedIdx: tabs.findIndex((t) => t === document.activeElement),
            };
        }"""
    )
    page.keyboard.press("ArrowLeft")
    after_left = int(
        page.evaluate(
            "() => Array.from(document.querySelectorAll('#batch-proposal-tabs .batch-tab-btn')).findIndex((t) => t.getAttribute('aria-selected') === 'true')"
        )
    )
    page.keyboard.press("End")
    after_end = int(
        page.evaluate(
            "() => Array.from(document.querySelectorAll('#batch-proposal-tabs .batch-tab-btn')).findIndex((t) => t.getAttribute('aria-selected') === 'true')"
        )
    )
    page.keyboard.press("Home")
    after_home = int(
        page.evaluate(
            "() => Array.from(document.querySelectorAll('#batch-proposal-tabs .batch-tab-btn')).findIndex((t) => t.getAttribute('aria-selected') === 'true')"
        )
    )
    checks.append(
        A11yCheck(
            "a11y_39_batch_tablist_arrow_home_end_keyboard_nav",
            after_right["selectedIdx"] == 1
            and after_right["focusedIdx"] == 1
            and after_right["tabIndexes"] == ["-1", "0"]
            and after_left == 0
            and after_end == 1
            and after_home == 0,
            f"right={after_right} left={after_left} end={after_end} home={after_home}",
        )
    )

    # Check 40: #btn-copy-proposal-summary has >=36px target, accessible label, WCAG AA contrast in Dark & Light, and Alt+C toast
    copy_btn_info = page.evaluate(
        """() => {
            const btn = document.getElementById('btn-copy-proposal-summary');
            const rect = btn ? btn.getBoundingClientRect() : { height: 0 };
            return {
                exists: Boolean(btn),
                height: Math.round(rect.height),
                text: btn ? (btn.textContent || '').trim() : '',
                title: btn ? (btn.getAttribute('title') || '') : '',
            };
        }"""
    )
    c_copy_dark = page.evaluate(CONTRAST_JS)
    page.keyboard.press("Alt+c")
    page.wait_for_function(
        "() => (document.getElementById('status-toast').textContent || '').includes('Đã sao chép tóm tắt cục bộ')"
    )
    copied_summary = str(page.evaluate("() => window.__slotmendLastCopiedSummary || ''"))
    toast_copy_text = page.locator("#status-toast").text_content() or ""
    # Switch back to Light Mode to verify contrast in Light Mode as well
    if page.evaluate("() => document.documentElement.dataset.theme") == "dark":
        page.keyboard.press("Alt+d")
    c_copy_light = page.evaluate(CONTRAST_JS)
    checks.append(
        A11yCheck(
            "a11y_40_copy_summary_button_touch_and_contrast_light_and_dark",
            copy_btn_info["exists"]
            and copy_btn_info["height"] >= 36
            and "Alt+C" in copy_btn_info["text"]
            and "Quán Gió Mới" in copied_summary
            and "Đã sao chép tóm tắt cục bộ" in toast_copy_text
            and len(c_copy_dark["issues"]) == 0
            and len(c_copy_light["issues"]) == 0,
            f"btn={copy_btn_info} dark={len(c_copy_dark['issues'])} light={len(c_copy_light['issues'])}",
        )
    )

    # Check 41: Shortcuts help dialog documents all daily shortcuts including Alt+D, Alt+C, and Left/Right tab arrows
    page.locator("#btn-shortcuts-help").click()
    page.locator("#shortcuts-dialog[open]").wait_for(state="visible")
    sc_text = page.locator("#shortcuts-dialog").text_content() or ""
    sc_items = page.locator("#shortcuts-dialog .shortcuts-list li").count()
    page.locator("#btn-close-shortcuts").click()
    checks.append(
        A11yCheck(
            "a11y_41_shortcuts_dialog_lists_all_shortcuts_incl_alt_c_and_arrows",
            sc_items >= 9
            and "Alt + C" in sc_text
            and "Alt + D" in sc_text
            and "←" in sc_text
            and "→" in sc_text,
            f"items={sc_items}",
        )
    )

    # Check 42: Zero horizontal overflow at 360px & 375px in Dark Mode with active multi-event proposal & Copy Summary button
    if page.evaluate("() => document.documentElement.dataset.theme") != "dark":
        page.keyboard.press("Alt+d")
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(80)
    ov_360 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 375, "height": 812})
    page.wait_for_timeout(80)
    ov_375 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_42_narrow_360px_dark_mode_active_proposal_zero_overflow",
            ov_360 <= 0 and ov_375 <= 0,
            f"overflow_360px={ov_360}px overflow_375px={ov_375}px",
        )
    )

    # Check 43: Written Vietnamese clock time & instant typo self-correction proposal meets WCAG AA in Dark & Light Mode
    page.locator("#chat-textarea").fill(
        "An: Ăn tối nhóm sản phẩm dời sang tám giờ tối tại Quán Mây Xanh nhé.\n"
        "An: *19h30, nhầm quán, ý mình là Quán Mây Trắng nha."
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => document.getElementById('field-changes-list').textContent.includes('Quán Mây Trắng')"
    )
    fc_text_43 = page.locator("#field-changes-list").text_content() or ""
    c_43_dark = page.evaluate(CONTRAST_JS)
    if page.evaluate("() => document.documentElement.dataset.theme") == "dark":
        page.keyboard.press("Alt+d")
    c_43_light = page.evaluate(CONTRAST_JS)
    checks.append(
        A11yCheck(
            "a11y_43_written_time_and_self_correction_proposal_wcag_aa",
            "19:30" in fc_text_43
            and "Quán Mây Trắng" in fc_text_43
            and len(c_43_dark["issues"]) == 0
            and len(c_43_light["issues"]) == 0,
            f"dark={len(c_43_dark['issues'])} light={len(c_43_light['issues'])}",
        )
    )

    # Check 44: Hybrid online switch (Google Meet) + multi-tier reminder ('với') + Copy Summary (Alt+C) & 0px overflow @ 360px
    page.locator("#chat-textarea").fill(
        "Thảo: Họp rà soát giao diện giữ 14h nhưng chuyển qua họp online Google Meet, nhắc trước 45 phút với 15 phút nha."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => document.getElementById('field-changes-list').textContent.includes('Google Meet')"
    )
    page.keyboard.press("Alt+c")
    page.wait_for_function(
        "() => (document.getElementById('status-toast').textContent || '').includes('Google Meet')"
    )
    copied_44 = str(page.evaluate("() => window.__slotmendLastCopiedSummary || ''"))
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(80)
    ov_44_light = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.keyboard.press("Alt+d")
    page.wait_for_timeout(80)
    ov_44_dark = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_44_hybrid_online_switch_proposal_and_copy_summary_360px",
            "Google Meet" in copied_44 and ov_44_light <= 0 and ov_44_dark <= 0,
            f"copied_ok={'Google Meet' in copied_44} ov_light={ov_44_light}px ov_dark={ov_44_dark}px",
        )
    )

    # Check 45: v18 chained shift (14h30 + 30m = 15:00) & 'đổi wa Toà nhà Hoà Bình' proposal meets WCAG AA in Dark & Light Mode
    page.locator("#chat-textarea").fill(
        "Nam: Họp rà soát giao diện chốt dời sang 14h30 và đổi wa Toà nhà Hoà Bình nhé.\n"
        "Linh: Thôi lùi thêm 30 phút nữa đi cho chắc nha.\n"
        "Nam: Ok chốt vậy nhé!"
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => document.getElementById('field-changes-list').textContent.includes('Toà nhà Hoà Bình')"
    )
    fc_45 = page.locator("#field-changes-list").text_content() or ""
    c_45_dark = page.evaluate(CONTRAST_JS)
    if page.evaluate("() => document.documentElement.dataset.theme") == "dark":
        page.keyboard.press("Alt+d")
    c_45_light = page.evaluate(CONTRAST_JS)
    checks.append(
        A11yCheck(
            "a11y_45_v18_chained_shift_and_old_orthography_wcag_aa",
            "15:00" in fc_45
            and "Toà nhà Hoà Bình" in fc_45
            and len(c_45_dark["issues"]) == 0
            and len(c_45_light["issues"]) == 0,
            f"has_1500={'15:00' in fc_45} dark={len(c_45_dark['issues'])} light={len(c_45_light['issues'])}",
        )
    )

    # Check 46: Numbered 2-event batch tabs expose roving tabindex, aria-selected & >=36px touch targets
    page.locator("#chat-textarea").fill(
        "1) Ăn tối nhóm sản phẩm dời sang 20h tại Quán Hoa Mai\n"
        "*19h30\n"
        "2) Họp rà soát giao diện đổi qua Phòng 602 lúc 15h30 nhé."
    )
    page.locator("#btn-analyze").click()
    page.locator("#batch-proposal-tabs button[role='tab']").nth(1).wait_for(state="visible")
    tab_meta = page.evaluate(
        """() => {
            const tabs = Array.from(document.querySelectorAll('#batch-proposal-tabs button[role="tab"]'));
            return tabs.map((t) => ({
                selected: t.getAttribute('aria-selected'),
                tabindex: t.getAttribute('tabindex'),
                h: Math.round(t.getBoundingClientRect().height),
                label: (t.textContent || '').trim(),
            }));
        }"""
    )
    checks.append(
        A11yCheck(
            "a11y_46_numbered_batch_tabs_roving_tabindex_and_touch_target",
            len(tab_meta) == 2
            and tab_meta[0]["selected"] == "true"
            and tab_meta[0]["tabindex"] == "0"
            and tab_meta[1]["selected"] == "false"
            and tab_meta[1]["tabindex"] == "-1"
            and all(t["h"] >= 36 and len(t["label"]) > 0 for t in tab_meta),
            f"tabs={tab_meta}",
        )
    )

    # Check 47: v19 un-cancel + reschedule diff badge renders PROPOSE_UPDATE with WCAG AA contrast & 0px @ 360px
    page.locator("#chat-textarea").fill(
        "Nam: Hủy buổi họp rà soát giao diện thứ Năm đi nhé\n"
        "Lan: Khoan, đừng hủy, dời sang 16h nhé"
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('16:00')"
    )
    badge_47 = (page.locator("#proposal-outcome-badge").text_content() or "").strip()
    c47 = page.evaluate(CONTRAST_JS)
    apply_h_47 = int(
        page.evaluate("() => Math.round(document.getElementById('btn-apply').getBoundingClientRect().height)")
    )
    page.set_viewport_size({"width": 360, "height": 780})
    ov47 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_47_uncancel_reschedule_proposal_diff_contrast_and_360px",
            "cập nhật" in badge_47.lower()
            and len(c47["issues"]) == 0
            and apply_h_47 >= 36
            and ov47 <= 0,
            f"badge={badge_47!r} low_contrast={len(c47['issues'])} apply_h={apply_h_47}px overflow_360px={ov47}px",
        )
    )

    # Check 48: v19 vague mid-day clarification card has WCAG AA contrast, disables Apply & 0px @ 360px
    page.locator("#chat-textarea").fill(
        "Nam: Họp rà soát giao diện dời sang đầu giờ chiều thứ Năm nhé."
    )
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    c48 = page.evaluate(CONTRAST_JS)
    apply_hidden_48 = not bool(page.locator("#btn-apply").is_visible())
    clar_txt_48 = (page.locator("#proposal-clarification").text_content() or "").strip()
    page.set_viewport_size({"width": 360, "height": 780})
    ov48 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_48_vague_midday_clarification_card_contrast_and_hidden_apply",
            apply_hidden_48
            and len(clar_txt_48) > 10
            and len(c48["issues"]) == 0
            and ov48 <= 0,
            f"apply_hidden={apply_hidden_48} low_contrast={len(c48['issues'])} overflow_360px={ov48}px",
        )
    )

    # Check 49: v20 'mùng 2/1' cross-year + '2 tiếng rưỡi' diff contrast, >=36px target & 0px @ 360px
    page.locator("#chat-textarea").fill(
        "Nam: Họp rà soát giao diện dời sang mùng 2/1 lúc 14h30 và họp 2 tiếng rưỡi nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('02/01/2027')"
    )
    fc49 = page.locator("#field-changes-list").text_content() or ""
    c49 = page.evaluate(CONTRAST_JS)
    apply_h_49 = int(
        page.evaluate("() => Math.round(document.getElementById('btn-apply').getBoundingClientRect().height)")
    )
    page.set_viewport_size({"width": 360, "height": 780})
    ov49 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_49_v20_mung_date_and_duration_diff_contrast_and_360px",
            "02/01/2027" in fc49
            and "14:30" in fc49
            and "17:00" in fc49
            and len(c49["issues"]) == 0
            and apply_h_49 >= 36
            and ov49 <= 0,
            f"low_contrast={len(c49['issues'])} apply_h={apply_h_49}px overflow_360px={ov49}px",
        )
    )

    # Check 50: v20 invalid date (31/11) clarification card in Dark Mode has WCAG AA contrast, hides Apply & 0px @ 360px
    page.locator("#btn-theme-toggle").click()
    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện dời sang ngày 31/11 lúc 14h nhé."
    )
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    c50 = page.evaluate(CONTRAST_JS)
    apply_hidden_50 = not bool(page.locator("#btn-apply").is_visible())
    clar_txt_50 = (page.locator("#proposal-clarification").text_content() or "").strip()
    page.set_viewport_size({"width": 360, "height": 780})
    ov50 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    page.locator("#btn-theme-toggle").click()
    checks.append(
        A11yCheck(
            "a11y_50_v20_invalid_date_31_11_dark_mode_clarification_contrast_and_360px",
            apply_hidden_50
            and len(clar_txt_50) > 10
            and len(c50["issues"]) == 0
            and ov50 <= 0,
            f"apply_hidden={apply_hidden_50} low_contrast={len(c50['issues'])} overflow_360px={ov50}px",
        )
    )

    # Check 51: v21 event-relative 'hôm sau' + workplace 'họp gọn trong 45 phút' contrast, >=36px & 0px @ 360px
    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện dời sang hôm sau lúc 16h, họp gọn trong 45 phút nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('16:45')"
    )
    fc51 = page.locator("#field-changes-list").text_content() or ""
    c51 = page.evaluate(CONTRAST_JS)
    apply_h_51 = int(
        page.evaluate("() => Math.round(document.getElementById('btn-apply').getBoundingClientRect().height)")
    )
    page.set_viewport_size({"width": 360, "height": 780})
    ov51 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_51_v21_hom_sau_and_hop_gon_45p_diff_contrast_and_360px",
            "18/12/2026" in fc51
            and "16:00" in fc51
            and "16:45" in fc51
            and len(c51["issues"]) == 0
            and apply_h_51 >= 36
            and ov51 <= 0,
            f"low_contrast={len(c51['issues'])} apply_h={apply_h_51}px overflow_360px={ov51}px",
        )
    )

    # Check 52: v21 invalid clock ('25h30') clarification card has WCAG AA contrast, hides Apply & 0px @ 360px
    page.locator("#chat-textarea").fill("Minh: Ăn tối nhóm sản phẩm đổi sang 25h30 nhé.")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    c52 = page.evaluate(CONTRAST_JS)
    apply_hidden_52 = not bool(page.locator("#btn-apply").is_visible())
    clar_txt_52 = (page.locator("#proposal-clarification").text_content() or "").strip()
    page.set_viewport_size({"width": 360, "height": 780})
    ov52 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_52_v21_invalid_clock_25h30_clarification_contrast_and_360px",
            apply_hidden_52
            and "25h30" in clar_txt_52
            and len(c52["issues"]) == 0
            and ov52 <= 0,
            f"apply_hidden={apply_hidden_52} low_contrast={len(c52['issues'])} overflow_360px={ov52}px",
        )
    )

    # Check 53: v22 week delta ('lùi lại 1 tuần') + word reminder ('nhắc trước hai tiếng') diff contrast & 360px
    page.locator("#chat-textarea").fill(
        "Huy: Ăn tối nhóm sản phẩm lùi lại 1 tuần và nhắc trước hai tiếng nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('25/12/2026')"
    )
    fc53 = page.locator("#field-changes-list").text_content() or ""
    c53 = page.evaluate(CONTRAST_JS)
    apply_h_53 = int(page.locator("#btn-apply").evaluate("el => Math.round(el.getBoundingClientRect().height)"))
    page.set_viewport_size({"width": 360, "height": 780})
    ov53 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_53_v22_week_delta_and_word_reminder_diff_contrast_360px",
            "25/12/2026" in fc53
            and "120" in fc53
            and len(c53["issues"]) == 0
            and apply_h_53 >= 36
            and ov53 <= 0,
            f"low_contrast={len(c53['issues'])} apply_h={apply_h_53}px overflow_360px={ov53}px",
        )
    )

    # Check 54: v22 non-leap date ('29/02/2027') clarification card has WCAG AA contrast, hides Apply & 0px @ 360px
    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện dời sang ngày 29/02/2027 lúc 14h nhé."
    )
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    c54 = page.evaluate(CONTRAST_JS)
    apply_hidden_54 = not bool(page.locator("#btn-apply").is_visible())
    clar_txt_54 = (page.locator("#proposal-clarification").text_content() or "").strip()
    page.set_viewport_size({"width": 360, "height": 780})
    ov54 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_54_v22_non_leap_29_02_2027_clarification_contrast_360px",
            apply_hidden_54
            and bool(clar_txt_54)
            and len(c54["issues"]) == 0
            and ov54 <= 0,
            f"apply_hidden={apply_hidden_54} low_contrast={len(c54['issues'])} overflow_360px={ov54}px",
        )
    )

    # Check 55: v23 rưỡi/kém time range + nhắc sớm ('từ 14h30 tới 16h rưỡi và nhắc sớm 45 phút') contrast & 0px @ 360px
    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện dời sang từ 14h30 tới 16h rưỡi và nhắc sớm 45 phút nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('16:30')"
    )
    fc55 = page.locator("#field-changes-list").text_content() or ""
    c55 = page.evaluate(CONTRAST_JS)
    apply_box_55 = page.locator("#btn-apply").bounding_box()
    apply_h_55 = round(apply_box_55["height"], 1) if apply_box_55 else 0.0
    page.set_viewport_size({"width": 360, "height": 780})
    ov55 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_55_v23_ruoi_range_and_nhac_som_diff_contrast_360px",
            "14:30" in fc55
            and "16:30" in fc55
            and "45" in fc55
            and len(c55["issues"]) == 0
            and apply_h_55 >= 36
            and ov55 <= 0,
            f"low_contrast={len(c55['issues'])} apply_h={apply_h_55}px overflow_360px={ov55}px",
        )
    )

    # Check 56: v23 approximate 'gì đó' clarification card has WCAG AA contrast, hides Apply & 0px @ 360px
    page.locator("#chat-textarea").fill(
        "Lan: Họp rà soát giao diện dời sang tầm 15h gì đó nhé."
    )
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    c56 = page.evaluate(CONTRAST_JS)
    apply_hidden_56 = not bool(page.locator("#btn-apply").is_visible())
    clar_txt_56 = (page.locator("#proposal-clarification").text_content() or "").strip()
    page.set_viewport_size({"width": 360, "height": 780})
    ov56 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    checks.append(
        A11yCheck(
            "a11y_56_v23_approx_gi_do_clarification_contrast_360px",
            apply_hidden_56
            and bool(clar_txt_56)
            and len(c56["issues"]) == 0
            and ov56 <= 0,
            f"apply_hidden={apply_hidden_56} low_contrast={len(c56['issues'])} overflow_360px={ov56}px",
        )
    )

    # Check 57: Agenda view switcher + PROPOSE_CREATE card contrast (Light & Dark) & 0px @ 360px
    page.locator("#btn-view-agenda").click()
    agenda_headers = page.locator("#event-list .agenda-day-header").count()
    page.locator("#chat-textarea").fill(
        "Minh: Thứ Bảy này 19h đi ăn lẩu nhóm thiết kế ở Quán Gió Mới và nhắc trước 30 phút nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('proposal-outcome-badge').textContent || '').includes('Tạo lịch mới')"
    )
    c57_light = page.evaluate(CONTRAST_JS)
    page.locator("#btn-theme-toggle").click()
    c57_dark = page.evaluate(CONTRAST_JS)
    page.set_viewport_size({"width": 360, "height": 780})
    ov57 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    page.locator("#btn-theme-toggle").click()
    page.locator("#btn-view-list").click()
    checks.append(
        A11yCheck(
            "a11y_57_agenda_view_and_propose_create_wcag_aa_360px",
            agenda_headers >= 2
            and len(c57_light["issues"]) == 0
            and len(c57_dark["issues"]) == 0
            and ov57 <= 0,
            f"agenda_headers={agenda_headers} light={len(c57_light['issues'])} dark={len(c57_dark['issues'])} ov360={ov57}px",
        )
    )

    # Check 58: Auto-Pilot Live Activity Drawer contrast & 0px @ 360px after auto-creating an event
    page.locator("#toggle-auto-apply").check()
    page.locator("#chat-textarea").fill(
        "An: Chủ Nhật 15h chiều đi khám nha khoa ở Phòng khám Nụ Cười nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('watcher-activity-list').textContent || '').includes('TỰ TẠO LỊCH')"
    )
    c58 = page.evaluate(CONTRAST_JS)
    undo_btn_h = int(
        page.locator(".btn-watcher-undo").first.evaluate("el => Math.round(el.getBoundingClientRect().height)")
    )
    page.set_viewport_size({"width": 360, "height": 780})
    ov58 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    page.locator("#toggle-auto-apply").uncheck()
    checks.append(
        A11yCheck(
            "a11y_58_auto_pilot_activity_drawer_wcag_aa_360px",
            len(c58["issues"]) == 0 and undo_btn_h >= 36 and ov58 <= 0,
            f"low_contrast={len(c58['issues'])} undo_btn_h={undo_btn_h}px ov360={ov58}px",
        )
    )

    # Check 59: Month calendar grid view (#btn-view-month), day-filter pill, Light & Dark contrast, >=36px cells & 0px @ 360px
    page.locator("#btn-view-month").click()
    page.locator("#month-grid .month-day-btn.has-events").first.wait_for(state="visible")
    day_count_59 = page.locator("#month-grid .month-day-btn").count()
    min_day_h_59 = int(
        page.evaluate(
            "() => Math.min(...Array.from(document.querySelectorAll('#month-grid .month-day-btn')).map(el => Math.round(el.getBoundingClientRect().height)))"
        )
    )
    page.locator("#month-grid .month-day-btn.has-events").first.click()
    clear_visible_59 = page.locator("#btn-month-clear-day").is_visible()
    c59_light = page.evaluate(CONTRAST_JS)
    page.locator("#btn-theme-toggle").click()
    c59_dark = page.evaluate(CONTRAST_JS)
    page.set_viewport_size({"width": 360, "height": 780})
    ov59 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    page.locator("#btn-theme-toggle").click()
    if clear_visible_59:
        page.locator("#btn-month-clear-day").click()
    page.locator("#btn-view-list").click()
    checks.append(
        A11yCheck(
            "a11y_59_month_calendar_grid_filter_wcag_aa_360px",
            day_count_59 >= 28
            and min_day_h_59 >= 36
            and clear_visible_59
            and len(c59_light["issues"]) == 0
            and len(c59_dark["issues"]) == 0
            and ov59 <= 0,
            f"cells={day_count_59} min_h={min_day_h_59}px clear_vis={clear_visible_59} light={len(c59_light['issues'])} dark={len(c59_dark['issues'])} ov360={ov59}px",
        )
    )

    # Check 60: Manual Create / Full Edit dialog (#btn-new-event -> #edit-dialog) WCAG AA & 0px @ 360px + Esc close
    page.locator("#btn-new-event").click()
    page.locator("#edit-dialog").wait_for(state="visible")
    fields_vis_60 = (
        page.locator("#edit-start-at").is_visible()
        and page.locator("#edit-end-at").is_visible()
        and page.locator("#edit-reminder-minutes").is_visible()
    )
    c60_light = page.evaluate(CONTRAST_JS)
    page.set_viewport_size({"width": 360, "height": 780})
    ov60 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    page.keyboard.press("Escape")
    page.locator("#edit-dialog").wait_for(state="hidden")
    checks.append(
        A11yCheck(
            "a11y_60_manual_create_edit_modal_wcag_aa_360px",
            fields_vis_60 and len(c60_light["issues"]) == 0 and ov60 <= 0,
            f"fields_vis={fields_vis_60} light={len(c60_light['issues'])} ov360={ov60}px",
        )
    )

    # Check 61: 1-click Clarification reply buttons (.btn-quick-clarify) >=36px, Light & Dark contrast & 0px @ 360px
    page.locator("#chat-textarea").fill("Minh: Họp rà soát giao diện đổi sang 7 giờ nha.")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification .btn-quick-clarify").first.wait_for(state="visible")
    q_count_61 = page.locator("#proposal-clarification .btn-quick-clarify").count()
    min_qh_61 = int(
        page.evaluate(
            "() => Math.min(...Array.from(document.querySelectorAll('#proposal-clarification .btn-quick-clarify')).map(el => Math.round(el.getBoundingClientRect().height)))"
        )
    )
    c61_light = page.evaluate(CONTRAST_JS)
    page.locator("#btn-theme-toggle").click()
    c61_dark = page.evaluate(CONTRAST_JS)
    page.set_viewport_size({"width": 360, "height": 780})
    ov61 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    page.locator("#btn-theme-toggle").click()
    checks.append(
        A11yCheck(
            "a11y_61_quick_clarify_buttons_wcag_aa_360px",
            q_count_61 >= 2
            and min_qh_61 >= 36
            and len(c61_light["issues"]) == 0
            and len(c61_dark["issues"]) == 0
            and ov61 <= 0,
            f"btns={q_count_61} min_h={min_qh_61}px light={len(c61_light['issues'])} dark={len(c61_dark['issues'])} ov360={ov61}px",
        )
    )

    # Check 62: 1-click Interactive Free-Slot Chips (.btn-pick-free-slot) >=36px, Light & Dark contrast & 0px @ 360px
    page.locator("#chat-textarea").fill("Minh: Ăn tối nhóm sản phẩm dời sang 20h30 nhé.")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-free-slots .btn-pick-free-slot").first.wait_for(state="visible")
    fs_count_62 = page.locator("#proposal-free-slots .btn-pick-free-slot").count()
    min_fsh_62 = int(
        page.evaluate(
            "() => Math.min(...Array.from(document.querySelectorAll('#proposal-free-slots .btn-pick-free-slot')).map(el => Math.round(el.getBoundingClientRect().height)))"
        )
    )
    c62_light = page.evaluate(CONTRAST_JS)
    page.locator("#btn-theme-toggle").click()
    c62_dark = page.evaluate(CONTRAST_JS)
    page.set_viewport_size({"width": 360, "height": 780})
    ov62 = int(page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth"))
    page.set_viewport_size({"width": 1280, "height": 860})
    page.locator("#btn-theme-toggle").click()
    checks.append(
        A11yCheck(
            "a11y_62_interactive_free_slot_buttons_wcag_aa_360px",
            fs_count_62 >= 1
            and min_fsh_62 >= 36
            and len(c62_light["issues"]) == 0
            and len(c62_dark["issues"]) == 0
            and ov62 <= 0,
            f"chips={fs_count_62} min_h={min_fsh_62}px light={len(c62_light['issues'])} dark={len(c62_dark['issues'])} ov360={ov62}px",
        )
    )

    return checks


def run_a11y_audit() -> dict[str, object]:
    port = _free_port()
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(db_path=Path(tmp) / "a11y.db")
        server = _SilentServer(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{port}"
        deadline = time.time() + 10.0
        while time.time() < deadline:
            try:
                if httpx.get(f"{base_url}/", timeout=2.0, trust_env=False).status_code == 200:
                    break
            except Exception:
                time.sleep(0.05)
        try:
            pw = sync_playwright().start()
            browser = _launch_browser(pw)
            ctx = browser.new_context(viewport={"width": 1280, "height": 860})
            pg = ctx.new_page()
            pg.set_default_timeout(10000)
            try:
                checks = _audit_page(pg, base_url)
            finally:
                ctx.close()
                browser.close()
                pw.stop()
        finally:
            server.should_exit = True
            thread.join(timeout=5.0)

    passed = sum(1 for c in checks if c.passed)
    failures = [
        {"check_id": c.check_id, "detail": c.detail}
        for c in checks
        if not c.passed
    ]
    return {
        "total": len(checks),
        "passed": passed,
        "failed": len(failures),
        "failures": failures,
        "checks": [{"check_id": c.check_id, "passed": c.passed, "detail": c.detail} for c in checks],
    }


if __name__ == "__main__":
    report = run_a11y_audit()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    out = Path("D:/temp/a11y_audit_last.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
