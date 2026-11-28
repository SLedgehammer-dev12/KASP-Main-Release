/**
 * KASP Web Platform Bootstrapper (main.js)
 * High-performance, modular ES6 zero-build architecture.
 */

import { uiIcon } from "./utils/uiIcons.js";
import { uiStore, setActiveTab, closeModal } from "./store/uiStore.js";
import { authStore, checkSession } from "./store/authStore.js";
import { projectStore, fetchPresets, recalculateGasTotal, recalculateLiveMetrics } from "./store/projectStore.js";
import { renderHeader } from "./components/header.js";
import { renderDesignSidebar } from "./components/designSidebar.js";
import { renderResultsView } from "./components/resultsView.js";
import { renderChartsView } from "./components/chartsView.js";
import { renderPerformanceTab } from "./components/performanceTab.js";
import { renderShootoutTab } from "./components/shootoutTab.js";
import { renderStationTab } from "./components/stationTab.js";
import { renderLogsTab } from "./components/logsTab.js";
import { renderKijModal } from "./components/kijModal.js";
import { renderEquipmentModal } from "./components/equipmentModal.js";
import { renderProjectModal } from "./components/projectModal.js";
import { renderUserModal } from "./components/userModal.js";
import { renderAuthModal } from "./components/authModal.js";
import { renderHandbookModal } from "./components/handbookModal.js";
import { renderUpdateModal } from "./components/updateModal.js";
import { updateStore, checkWebUpdates } from "./store/updateStore.js";
import { initGasCatalog } from "./components/gasTable.js";
import { t } from "./i18n/locales.js";

function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function getFocusableElements(container) {
  if (!container) return [];
  return Array.from(
    container.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )
  ).filter((el) => el.offsetParent !== null || el === document.activeElement);
}

function trapTabWithin(container, event) {
  const focusables = getFocusableElements(container);
  if (focusables.length === 0) return;
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

async function initApp() {
  const appRoot = document.getElementById("app");
  if (!appRoot) return;

  // Initialize theme & document language
  const initialState = uiStore.getState();
  const initialTheme = initialState.theme || "engineering";
  const initialLang = initialState.lang || "tr";
  document.documentElement.setAttribute("data-theme", initialTheme);
  document.documentElement.setAttribute("lang", initialLang);

  // App Layout Skeleton
  appRoot.innerHTML = `
    <!-- Top Header -->
    <header id="header-mount" class="kasp-header"></header>

    <!-- Navigation Tab Bar -->
    <nav class="kasp-nav-bar">
      <div class="kasp-tabs" id="nav-tabs-mount" role="tablist" aria-label="${escapeHtml(t("nav_tabs_aria", initialLang))}">
        <button class="kasp-tab-btn active" id="tab-btn-design" data-tab="design" role="tab" aria-selected="true" aria-controls="tab-content-design" tabindex="0">
          ${uiIcon("sliders", 14)}
          <span class="tab-label">${escapeHtml(t("tab_design", initialLang))}</span>
        </button>
        <button class="kasp-tab-btn" id="tab-btn-performance" data-tab="performance" role="tab" aria-selected="false" aria-controls="tab-content-performance" tabindex="-1">
          ${uiIcon("check", 14)}
          <span class="tab-label">${escapeHtml(t("tab_performance", initialLang))}</span>
        </button>
        <button class="kasp-tab-btn" id="tab-btn-shootout" data-tab="shootout" role="tab" aria-selected="false" aria-controls="tab-content-shootout" tabindex="-1">
          ${uiIcon("cpu", 14)}
          <span class="tab-label">${escapeHtml(t("tab_shootout", initialLang))}</span>
        </button>
        <button class="kasp-tab-btn" id="nav-btn-station" data-tab="station" role="tab" aria-selected="false" aria-controls="tab-content-station" tabindex="-1">
          ${uiIcon("cube", 14, "text-primary")}
          <span class="tab-label">${escapeHtml(t("tab_station", initialLang))}</span>
          <span class="badge badge-info" style="font-size: 10px; padding: 1px 6px; margin-left: 2px;">3D WebGL</span>
        </button>
        <button class="kasp-tab-btn" id="tab-btn-logs" data-tab="logs" role="tab" aria-selected="false" aria-controls="tab-content-logs" tabindex="-1">
          ${uiIcon("terminal", 14)}
          <span class="tab-label">${escapeHtml(t("tab_logs", initialLang))}</span>
        </button>
      </div>
    </nav>

    <!-- Main Content Workspace -->
    <main class="kasp-main-workspace">
      <!-- 1. Design Tab -->
      <div class="kasp-tab-content active" id="tab-content-design" role="tabpanel" aria-labelledby="tab-btn-design">
        <div class="kasp-design-layout">
          <aside class="kasp-design-sidebar" id="design-sidebar-mount"></aside>
          <section class="kasp-design-main" id="design-main-mount">
            <div id="results-view-mount"></div>
            <div id="charts-view-mount"></div>
          </section>
        </div>
      </div>

      <!-- 2. Performance Tab -->
      <div class="kasp-tab-content" id="tab-content-performance" role="tabpanel" aria-labelledby="tab-btn-performance">
        <div id="performance-tab-mount" style="flex: 1; height: 100%; overflow: hidden; display: flex;"></div>
      </div>

      <!-- 3. Shootout Tab -->
      <div class="kasp-tab-content" id="tab-content-shootout" role="tabpanel" aria-labelledby="tab-btn-shootout">
        <div id="shootout-tab-mount" style="flex: 1; height: 100%; overflow: hidden; display: flex;"></div>
      </div>

      <!-- 4. Station P&ID Tab -->
      <div class="kasp-tab-content" id="tab-content-station" role="tabpanel" aria-labelledby="nav-btn-station">
        <div id="station-tab-mount" style="flex: 1; height: 100%; overflow: hidden; display: flex;"></div>
      </div>

      <!-- 5. System Logs Tab -->
      <div class="kasp-tab-content" id="tab-content-logs" role="tabpanel" aria-labelledby="tab-btn-logs">
        <div id="logs-tab-mount" style="flex: 1; height: 100%; overflow: hidden; display: flex;"></div>
      </div>
    </main>

    <!-- Bottom Status Bar -->
    <footer class="kasp-status-bar" id="status-bar-mount">
      <div class="kasp-status-group">
        <div class="kasp-status-indicator">
          <span class="status-dot"></span>
          <span id="status-engine-label">${escapeHtml(t("status_engine", initialLang))}</span>
        </div>
        <div class="kasp-status-indicator">
          <span class="status-dot"></span>
          <span id="status-standards-label">${escapeHtml(t("status_standards", initialLang))}</span>
        </div>
      </div>
      <div class="kasp-status-group">
        <span id="status-theme-label"></span>
        <span>•</span>
        <span id="status-user-label">${escapeHtml(t("status_guest", initialLang))}</span>
        <span>•</span>
        <span id="status-web-version" style="cursor:pointer;" title="${escapeHtml(t("update_manager_title", initialLang))}">v4.2.0-web</span>
      </div>
    </footer>

    <!-- Modals Mount Container -->
    <div id="modals-mount"></div>

    <!-- Toast Notifications Mount Container -->
    <div class="toast-container" id="toasts-mount" role="status" aria-live="polite"></div>
  `;

  // Mount Header
  renderHeader(document.getElementById("header-mount"));

  // Tab switching logic + ArrowLeft/ArrowRight/Home/End keyboard navigation
  const tabBtns = Array.from(document.querySelectorAll(".kasp-tab-btn"));
  const tabListEl = document.getElementById("nav-tabs-mount");

  tabBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetTab = btn.getAttribute("data-tab");
      setActiveTab(targetTab);
    });
  });

  tabListEl?.addEventListener("keydown", (e) => {
    const idx = tabBtns.indexOf(document.activeElement);
    if (idx === -1) return;
    let nextIdx = -1;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % tabBtns.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + tabBtns.length) % tabBtns.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = tabBtns.length - 1;
    if (nextIdx >= 0) {
      e.preventDefault();
      const targetBtn = tabBtns[nextIdx];
      targetBtn.focus();
      setActiveTab(targetBtn.getAttribute("data-tab"));
    }
  });

  let lastModalOpener = null;
  let lastRenderedModal = null;

  uiStore.subscribe((ui) => {
    const lang = ui.lang || "tr";
    if (document.documentElement.getAttribute("lang") !== lang) {
      document.documentElement.setAttribute("lang", lang);
    }

    // Update tab bar buttons & localized labels
    const tabKeyMap = {
      design: "tab_design",
      performance: "tab_performance",
      shootout: "tab_shootout",
      station: "tab_station",
      logs: "tab_logs",
    };
    tabListEl?.setAttribute("aria-label", t("nav_tabs_aria", lang));
    tabBtns.forEach((btn) => {
      const tabId = btn.getAttribute("data-tab");
      const isSelected = tabId === ui.activeTab;
      btn.setAttribute("aria-selected", String(isSelected));
      btn.setAttribute("tabindex", isSelected ? "0" : "-1");
      btn.classList.toggle("active", isSelected);
      const lbl = btn.querySelector(".tab-label");
      if (lbl && tabKeyMap[tabId]) {
        const txt = t(tabKeyMap[tabId], lang);
        if (lbl.textContent !== txt) lbl.textContent = txt;
      }
    });

    // Update tab contents
    document.querySelectorAll(".kasp-tab-content").forEach((content) => {
      content.classList.toggle("active", content.id === `tab-content-${ui.activeTab}`);
    });

    // Notify WebGL 3D renderer on tab switch
    if (ui.activeTab === "station") {
      setTimeout(() => {
        window.dispatchEvent(new Event("resize"));
      }, 60);
    }

    // Update status labels
    const engineLabel = document.getElementById("status-engine-label");
    if (engineLabel) engineLabel.textContent = t("status_engine", lang);
    const stdLabel = document.getElementById("status-standards-label");
    if (stdLabel) stdLabel.textContent = t("status_standards", lang);

    const themeLabel = document.getElementById("status-theme-label");
    if (themeLabel) {
      const themeName =
        ui.theme === "engineering"
          ? t("theme_engineering", lang)
          : ui.theme === "dark"
            ? t("theme_dark", lang)
            : t("theme_light", lang);
      themeLabel.textContent = `${t("theme_label", lang)}: ${themeName}`;
    }

    const auth = authStore.getState();
    const userLabel = document.getElementById("status-user-label");
    if (userLabel) {
      userLabel.textContent = auth.isAuthenticated ? `${auth.user?.username} (${auth.role})` : t("status_guest", lang);
    }

    // Render Modals with focus capture & restoration
    const modalsMount = document.getElementById("modals-mount");
    if (modalsMount) {
      if (!ui.activeModal) {
        if (lastRenderedModal) {
          modalsMount.innerHTML = "";
          lastRenderedModal = null;
          if (lastModalOpener && typeof lastModalOpener.focus === "function") {
            lastModalOpener.focus({ preventScroll: true });
          }
          lastModalOpener = null;
        }
      } else if (ui.activeModal !== lastRenderedModal) {
        if (!lastRenderedModal) {
          lastModalOpener = document.activeElement;
        }
        lastRenderedModal = ui.activeModal;
        if (ui.activeModal === "kij") {
          renderKijModal(modalsMount);
        } else if (ui.activeModal === "equipment") {
          renderEquipmentModal(modalsMount);
        } else if (ui.activeModal === "projects") {
          renderProjectModal(modalsMount);
        } else if (ui.activeModal === "handbook") {
          renderHandbookModal(modalsMount);
        } else if (ui.activeModal === "users") {
          renderUserModal(modalsMount);
        } else if (ui.activeModal === "updates") {
          renderUpdateModal(modalsMount);
        } else if (ui.activeModal === "login" || ui.activeModal === "changePassword") {
          renderAuthModal(modalsMount);
        }
      }
    }

    // Render Toasts
    const toastsMount = document.getElementById("toasts-mount");
    if (toastsMount) {
      toastsMount.innerHTML = ui.toasts
        .map(
          (toastItem) => `
        <div class="toast toast-${toastItem.type || "success"}">
          ${uiIcon(toastItem.type === "danger" ? "alertTriangle" : "check", 16, toastItem.type === "danger" ? "text-danger" : "text-success")}
          <span>${escapeHtml(toastItem.message)}</span>
        </div>
      `
        )
        .join("");
    }
  });

  // Hesaplama durumu: sonuç alanında meşgul göstergesi
  projectStore.subscribe((st) => {
    const main = document.getElementById("design-main-mount");
    if (!main) return;
    main.classList.toggle("is-busy", !!st.isCalculating);
    main.setAttribute("aria-busy", st.isCalculating ? "true" : "false");
  });

  function toggleShortcutsHelp(forceOpen = null) {
    const existing = document.getElementById("shortcuts-help-overlay");
    if (existing) {
      if (forceOpen === true) return;
      const opener = existing._opener;
      existing.remove();
      if (opener && typeof opener.focus === "function") {
        opener.focus({ preventScroll: true });
      }
      return;
    }
    if (forceOpen === false) return;
    const lang = uiStore.getState().lang || "tr";
    const overlay = document.createElement("div");
    overlay.id = "shortcuts-help-overlay";
    overlay._opener = document.activeElement;
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-label", t("btn_shortcuts_help", lang));
    overlay.style.cssText =
      "position:fixed;inset:0;z-index:10000;background:rgba(11,17,27,0.72);backdrop-filter:blur(4px);display:flex;align-items:center;justify-content:center;padding:16px;";
    overlay.innerHTML = `
      <div class="card" style="max-width:460px;width:100%;padding:18px 20px;box-shadow:var(--shadow-modal);">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
          <h3 style="margin:0;font-size:15px;font-weight:700;display:flex;align-items:center;gap:8px;">
            ${uiIcon("keyboard", 16, "text-primary")}
            <span>KASP ${escapeHtml(t("btn_shortcuts_help", lang))}</span>
          </h3>
          <button type="button" id="btn-close-shortcuts-help" class="btn btn-sm" aria-label="${escapeHtml(t("btn_cancel", lang))}">✕</button>
        </div>
        <div style="display:grid;grid-template-columns:auto 1fr;gap:8px 14px;font-size:12px;align-items:center;">
          <kbd>Ctrl/Cmd + Enter</kbd><span>Aktif tasarım / istasyon hesabını başlat</span>
          <kbd>Ctrl/Cmd + S</kbd><span>Projeyi veritabanına kaydet</span>
          <kbd>?</kbd><span>Bu kısayol rehberini aç / kapat</span>
          <kbd>1 – 8 / R</kbd><span>3D kamera önayarları / ISO sıfırla</span>
          <kbd>F / Esc</kbd><span>3D tam ekranı aç / kapat</span>
          <kbd>+ / − / 0</kbd><span>2D P&amp;ID yakınlaştır / uzaklaştır / sıfırla</span>
        </div>
      </div>
    `;
    overlay.addEventListener("click", (ev) => {
      if (ev.target === overlay || ev.target.id === "btn-close-shortcuts-help") toggleShortcutsHelp(false);
    });
    document.body.appendChild(overlay);
    overlay.querySelector("#btn-close-shortcuts-help")?.focus({ preventScroll: true });
  }
  window.addEventListener("kasp:open-shortcuts-help", () => toggleShortcutsHelp());

  // Modal & workflow keyboard shortcuts: ESC closes modal, Tab traps focus, Ctrl/Cmd+Enter runs calculation, Ctrl/Cmd+S saves project
  document.addEventListener("keydown", (e) => {
    const shortcutsEl = document.getElementById("shortcuts-help-overlay");
    if (e.key === "Tab") {
      if (shortcutsEl) {
        trapTabWithin(shortcutsEl, e);
        return;
      }
      const activeDlg = document.querySelector("#modals-mount .modal-dialog");
      if (activeDlg) {
        trapTabWithin(activeDlg, e);
        return;
      }
    }

    if (e.key === "Escape") {
      if (shortcutsEl) {
        toggleShortcutsHelp(false);
        return;
      }
      if (uiStore.getState().activeModal) {
        closeModal();
        return;
      }
    }
    const tag = e.target && e.target.tagName ? e.target.tagName.toLowerCase() : "";
    const isTyping = tag === "input" || tag === "textarea" || tag === "select" || e.target?.isContentEditable;
    if (e.key === "?" && !isTyping && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      toggleShortcutsHelp();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && !uiStore.getState().activeModal) {
      if (e.key === "Enter") {
        const activeTab = uiStore.getState().activeTab || "design";
        const targetBtn =
          activeTab === "station"
            ? document.getElementById("btn-size-station-pipes")
            : document.getElementById("btn-run-calculation");
        if (targetBtn && !targetBtn.disabled) {
          e.preventDefault();
          targetBtn.click();
        }
      } else if (e.key.toLowerCase() === "s") {
        const saveBtn = document.getElementById("btn-save-project");
        if (saveBtn) {
          e.preventDefault();
          saveBtn.click();
        }
      }
    }
  });

  window.addEventListener("beforeunload", (e) => {
    if (projectStore.getState().hasUnsavedChanges) {
      e.preventDefault();
      e.returnValue = "";
    }
  });

  new MutationObserver(() => {
    const mm = document.getElementById("modals-mount");
    const dlg = mm && mm.querySelector(".modal-dialog");
    if (dlg && !dlg.hasAttribute("role")) {
      dlg.setAttribute("role", "dialog");
      dlg.setAttribute("aria-modal", "true");
      const first = dlg.querySelector("input:not([type=file]), select, textarea, button");
      if (first) first.focus({ preventScroll: true });
    }
  }).observe(document.getElementById("modals-mount"), { childList: true });

  authStore.subscribe((auth) => {
    const lang = uiStore.getState().lang || "tr";
    const userLabel = document.getElementById("status-user-label");
    if (userLabel) {
      userLabel.textContent = auth.isAuthenticated ? `${auth.user?.username} (${auth.role})` : t("status_guest", lang);
    }
  });

  // Mount components
  renderDesignSidebar(document.getElementById("design-sidebar-mount"));
  renderResultsView(document.getElementById("results-view-mount"));
  renderChartsView(document.getElementById("charts-view-mount"));
  renderPerformanceTab(document.getElementById("performance-tab-mount"));
  renderShootoutTab(document.getElementById("shootout-tab-mount"));
  renderStationTab(document.getElementById("station-tab-mount"));
  renderLogsTab(document.getElementById("logs-tab-mount"));

  // Initial data loading
  await Promise.all([initGasCatalog(), fetchPresets(), checkSession()]);

  // Automatic non-blocking startup update check for Web Edition
  checkWebUpdates({ force: false, silent: true });

  document.getElementById("status-web-version")?.addEventListener("click", () => {
    uiStore.setState({ activeModal: "updates" });
  });
  updateStore.subscribe((upd) => {
    const verEl = document.getElementById("status-web-version");
    if (verEl && upd.currentVersion) {
      verEl.textContent = `v${upd.currentVersion}`;
    }
  });

  recalculateGasTotal();
  recalculateLiveMetrics();

  // Trigger initial status labels with saved theme/lang
  uiStore.setState({});

  // URL Hash Navigation (e.g. #station, #3d, #performance)
  const hash = window.location.hash.toLowerCase();
  if (hash.includes("station") || hash.includes("3d")) {
    setActiveTab("station");
  } else if (hash.includes("performance")) {
    setActiveTab("performance");
  } else if (hash.includes("shootout")) {
    setActiveTab("shootout");
  }
}

// Bootstrap when DOM is ready
if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initApp);
} else {
  initApp();
}
