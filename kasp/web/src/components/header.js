/**
 * KASP Header Component
 * Selective DOM updates (preserves input focus) + grouped Export dropdown + WCAG AA labels.
 */

import { uiIcon } from "../utils/uiIcons.js";
import { uiStore, setTheme, setLanguage, openModal, showToast } from "../store/uiStore.js";
import { authStore, logoutUser } from "../store/authStore.js";
import {
  projectStore,
  updateInput,
  hydrateProjectSnapshot,
  markProjectSaved,
} from "../store/projectStore.js";
import { t } from "../i18n/locales.js";
import { api } from "../api/client.js";
import { updateStore } from "../store/updateStore.js";

export function renderHeader(container) {
  let isBuilt = false;
  let exportMenuOpen = false;
  let lastLang = null;

  function setExportMenuOpen(next) {
    exportMenuOpen = !!next;
    const dd = container.querySelector("#header-export-dropdown");
    const trigger = container.querySelector("#btn-export-menu");
    if (dd) dd.classList.toggle("is-open", exportMenuOpen);
    if (trigger) trigger.setAttribute("aria-expanded", exportMenuOpen ? "true" : "false");
  }

  function build() {
    const ui = uiStore.getState();
    const lang = ui.lang || "tr";
    lastLang = lang;

    container.innerHTML = `
      <div class="kasp-header-left">
        <div class="kasp-brand">
          ${uiIcon("activity", 19, "text-primary")}
          <span id="header-app-title">${t("app_title", lang)}</span>
          <span id="header-version-badge" class="kasp-brand-badge">v4.2.0-web</span>
        </div>
        <input
          type="text"
          id="project-title-input"
          class="kasp-project-title-input"
          value=""
          aria-label="${t("btn_new_project", lang)}"
        />
        <span
          id="unsaved-indicator"
          class="badge badge-warning"
          style="display: none; white-space: nowrap;"
        ></span>
      </div>

      <div class="kasp-header-actions">
        <button type="button" id="btn-save-project" class="btn btn-sm">
          ${uiIcon("database", 14)}
          <span id="lbl-save-project"></span>
        </button>

        <label class="btn btn-sm" id="lbl-import-kasp-wrap" style="cursor: pointer; margin: 0;">
          ${uiIcon("upload", 14)}
          <span id="lbl-import-kasp" class="btn-label-collapsible"></span>
          <input type="file" id="file-import-kasp" accept=".kasp,.json" style="display: none;" />
        </label>

        <div class="kasp-dropdown" id="header-export-dropdown">
          <button
            type="button"
            id="btn-export-menu"
            class="btn btn-sm"
            aria-haspopup="menu"
            aria-expanded="false"
            aria-controls="header-export-menu"
          >
            ${uiIcon("download", 14)}
            <span id="lbl-export-menu"></span>
            ${uiIcon("chevronDown", 12)}
          </button>
          <div class="kasp-dropdown-menu" id="header-export-menu" role="menu">
            <button type="button" id="btn-export-kasp" class="kasp-dropdown-item" role="menuitem">
              ${uiIcon("download", 14)}
              <span id="lbl-export-kasp"></span>
            </button>
            <button type="button" id="btn-export-json" class="kasp-dropdown-item" role="menuitem">
              ${uiIcon("fileText", 14)}
              <span id="lbl-export-json"></span>
            </button>
            <button type="button" id="btn-pdf-export" class="kasp-dropdown-item" role="menuitem">
              ${uiIcon("fileText", 14)}
              <span id="lbl-pdf-export"></span>
            </button>
            <button type="button" id="btn-module-excel" class="kasp-dropdown-item" role="menuitem">
              ${uiIcon("grid", 14)}
              <span id="lbl-module-excel"></span>
            </button>
          </div>
        </div>

        <div class="kasp-header-divider" aria-hidden="true"></div>

        <button type="button" id="btn-handbook" class="btn btn-sm btn-icon">
          ${uiIcon("book", 14)}
        </button>

        <button type="button" id="btn-equipment-catalog" class="btn btn-sm btn-icon">
          ${uiIcon("sliders", 14)}
        </button>

        <button type="button" id="btn-project-history" class="btn btn-sm btn-icon">
          ${uiIcon("layers", 14)}
        </button>

        <button type="button" id="btn-user-mgmt" class="btn btn-sm btn-icon" style="display: none;">
          ${uiIcon("users", 14)}
        </button>

        <div class="kasp-header-divider" aria-hidden="true"></div>

        <select id="theme-selector" class="form-select" style="width: auto; height: 28px; font-size: 11px; padding: 0 8px;">
          <option value="engineering"></option>
          <option value="dark"></option>
          <option value="light"></option>
        </select>

        <button type="button" id="btn-toggle-lang" class="btn btn-sm" style="padding: 0 7px; font-size: 11px; font-weight: 700;"></button>

        <button type="button" id="btn-shortcuts-help" class="btn btn-sm" style="padding: 0 8px; font-size: 11px; font-weight: 700;">?</button>

        <button type="button" id="btn-update-manager" class="btn btn-sm" style="gap: 5px;">
          ${uiIcon("download", 13)}
          <span id="lbl-update-manager" class="btn-label-collapsible"></span>
        </button>

        <div class="kasp-header-divider" aria-hidden="true"></div>

        <button type="button" id="btn-login" class="btn btn-sm btn-primary">
          ${uiIcon("lock", 14)}
          <span id="lbl-login"></span>
        </button>
        <button type="button" id="btn-logout" class="btn btn-sm" style="display: none;">
          ${uiIcon("user", 14)}
          <span id="lbl-logout-user"></span>
          ${uiIcon("x", 12)}
        </button>
      </div>
    `;

    // Bind events once
    container.querySelector("#project-title-input")?.addEventListener("change", (e) => {
      updateInput("project_name", e.target.value);
    });

    container.querySelector("#theme-selector")?.addEventListener("change", (e) => {
      setTheme(e.target.value);
    });

    container.querySelector("#btn-toggle-lang")?.addEventListener("click", () => {
      const cur = uiStore.getState().lang || "tr";
      setLanguage(cur === "tr" ? "en" : "tr");
    });

    container.querySelector("#btn-export-menu")?.addEventListener("click", (e) => {
      e.stopPropagation();
      setExportMenuOpen(!exportMenuOpen);
    });

    document.addEventListener("click", (e) => {
      if (exportMenuOpen && !container.querySelector("#header-export-dropdown")?.contains(e.target)) {
        setExportMenuOpen(false);
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && exportMenuOpen) {
        setExportMenuOpen(false);
        container.querySelector("#btn-export-menu")?.focus();
      }
    });

    container.querySelector("#btn-login")?.addEventListener("click", () => openModal("login"));
    container.querySelector("#btn-logout")?.addEventListener("click", () => logoutUser());
    container.querySelector("#btn-equipment-catalog")?.addEventListener("click", () => openModal("equipment"));
    container.querySelector("#btn-handbook")?.addEventListener("click", () => openModal("handbook"));
    container.querySelector("#btn-project-history")?.addEventListener("click", () => openModal("projects"));
    container.querySelector("#btn-user-mgmt")?.addEventListener("click", () => openModal("users"));
    container.querySelector("#btn-update-manager")?.addEventListener("click", () => openModal("updates"));
    container.querySelector("#btn-shortcuts-help")?.addEventListener("click", () => {
      window.dispatchEvent(new CustomEvent("kasp:open-shortcuts-help"));
    });

    container.querySelector("#btn-save-project")?.addEventListener("click", async () => {
      const { inputs, results, selectedUnits, charts, warnings, modules, stationData } = projectStore.getState();
      try {
        await api.post("/api/v1/projects", {
          project_name: inputs.project_name,
          calculation_type: "Design",
          inputs,
          results,
          selected_units: selectedUnits,
          charts,
          warnings,
          modules,
          station_data: stationData,
          notes: "Web arayüzünden kaydedildi.",
        });
        markProjectSaved();
        showToast("Proje başarıyla geçmişe kaydedildi.", "success");
      } catch (err) {
        showToast("Kayıt hatası: " + err.message, "danger");
      }
    });

    container.querySelector("#btn-export-kasp")?.addEventListener("click", async () => {
      setExportMenuOpen(false);
      const { inputs, results, selectedUnits, charts, warnings, modules, stationData } = projectStore.getState();
      const filename = `${(inputs.project_name || "kasp_project").replace(/\s+/g, "_")}.kasp`;
      try {
        await api.downloadFile(
          "/api/v1/projects/export-kasp",
          {
            project_name: inputs.project_name,
            inputs,
            results,
            selected_units: selectedUnits,
            charts,
            warnings,
            modules,
            station_data: stationData,
          },
          filename
        );
        markProjectSaved();
        showToast(".kasp proje dosyası başarıyla indirildi.", "success");
      } catch (err) {
        showToast("Proje indirme hatası: " + err.message, "danger");
      }
    });

    container.querySelector("#btn-export-json")?.addEventListener("click", async () => {
      setExportMenuOpen(false);
      const { inputs, results, selectedUnits, modules, stationData } = projectStore.getState();
      if (!results) {
        showToast("Lütfen önce bir tasarım hesaplaması yapın.", "warning");
        return;
      }
      const safeName = (inputs.project_name || "kasp_project").replace(/\s+/g, "_");
      try {
        await api.downloadFile(
          "/api/v1/projects/export-results-json",
          { project_name: inputs.project_name, inputs, results, selected_units: selectedUnits, modules, station_data: stationData },
          `${safeName}_Sonuclar.json`
        );
        showToast("Sonuç JSON dosyası başarıyla indirildi.", "success");
      } catch (err) {
        showToast("JSON indirme hatası: " + err.message, "danger");
      }
    });

    container.querySelector("#btn-pdf-export")?.addEventListener("click", async () => {
      setExportMenuOpen(false);
      const { inputs, results, selectedUnits, modules, stationData } = projectStore.getState();
      if (!results) {
        showToast("Lütfen önce bir tasarım hesaplaması yapın.", "warning");
        return;
      }
      const safeName = (inputs.project_name || "kasp_tasarim_raporu").replace(/\s+/g, "_");
      try {
        showToast("PDF raporu hazırlanıyor...", "info");
        await api.downloadFile(
          "/api/v1/reports/pdf",
          { inputs, results, selected_units: selectedUnits, modules, station_data: stationData },
          `${safeName}.pdf`
        );
        showToast("PDF raporu başarıyla indirildi.", "success");
      } catch (err) {
        showToast("PDF raporu oluşturulamadı: " + err.message, "danger");
      }
    });

    container.querySelector("#btn-module-excel")?.addEventListener("click", async () => {
      setExportMenuOpen(false);
      const { inputs, results, selectedUnits, warnings, modules, stationData } = projectStore.getState();
      if (!results && !stationData && !Object.keys(modules || {}).length) {
        showToast("Lütfen önce bir tasarım veya modül hesaplaması yapın.", "warning");
        return;
      }
      const safeName = (inputs.project_name || "kasp_project").replace(/\s+/g, "_");
      try {
        showToast("Excel raporu hazırlanıyor...", "info");
        await api.downloadFile(
          "/api/v1/reports/modules-excel",
          {
            inputs,
            results,
            selected_units: selectedUnits,
            warnings,
            modules,
            station_data: stationData,
          },
          `${safeName}_Modul_Raporu.xlsx`
        );
        showToast("Excel raporu başarıyla indirildi.", "success");
      } catch (err) {
        showToast("Excel raporu indirilemedi: " + err.message, "danger");
      }
    });

    container.querySelector("#file-import-kasp")?.addEventListener("change", async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      const formData = new FormData();
      formData.append("file", file);
      try {
        const res = await api.post("/api/v1/projects/import-kasp", formData);
        if (res && res.inputs) {
          hydrateProjectSnapshot(res);
          showToast("Proje başarıyla yüklendi.", "success");
        }
      } catch (err) {
        showToast("Yükleme hatası: " + err.message, "danger");
      } finally {
        e.target.value = "";
      }
    });

    isBuilt = true;
  }

  function update() {
    if (!isBuilt) build();

    const ui = uiStore.getState();
    const auth = authStore.getState();
    const proj = projectStore.getState();
    const upd = updateStore.getState();
    const lang = ui.lang || "tr";
    const activeDl = (upd.downloads || []).find((d) => d.status === "downloading");

    const verBadge = container.querySelector("#header-version-badge");
    if (verBadge && upd.currentVersion) {
      verBadge.textContent = `v${upd.currentVersion}`;
    }

    const titleInput = container.querySelector("#project-title-input");
    if (titleInput && document.activeElement !== titleInput) {
      const nextTitle = proj.inputs.project_name || t("btn_new_project", lang);
      if (titleInput.value !== nextTitle) titleInput.value = nextTitle;
    }

    const unsavedEl = container.querySelector("#unsaved-indicator");
    if (unsavedEl) {
      unsavedEl.style.display = proj.hasUnsavedChanges ? "inline-flex" : "none";
      unsavedEl.textContent = `● ${t("unsaved_changes", lang)}`;
      unsavedEl.title = t("unsaved_changes", lang);
    }

    const saveBtn = container.querySelector("#btn-save-project");
    if (saveBtn) {
      saveBtn.className = `btn btn-sm ${proj.hasUnsavedChanges ? "btn-warning" : ""}`;
    }

    // Update theme select value
    const themeSel = container.querySelector("#theme-selector");
    if (themeSel && themeSel.value !== ui.theme) {
      themeSel.value = ui.theme;
    }

    // Update user-mgmt visibility & auth toggle
    const userMgmtBtn = container.querySelector("#btn-user-mgmt");
    if (userMgmtBtn) {
      userMgmtBtn.style.display = auth.role === "admin" ? "inline-flex" : "none";
    }

    const loginBtn = container.querySelector("#btn-login");
    const logoutBtn = container.querySelector("#btn-logout");
    const logoutUserSpan = container.querySelector("#lbl-logout-user");
    if (loginBtn && logoutBtn) {
      loginBtn.style.display = auth.isAuthenticated ? "none" : "inline-flex";
      logoutBtn.style.display = auth.isAuthenticated ? "inline-flex" : "none";
      if (auth.isAuthenticated && logoutUserSpan) {
        logoutUserSpan.textContent = auth.user?.username || "";
        logoutBtn.title = `${t("btn_logout", lang)} (${auth.user?.username || ""})`;
      }
    }

    // Update download / update status button
    const updBtn = container.querySelector("#btn-update-manager");
    const updLbl = container.querySelector("#lbl-update-manager");
    if (updBtn && updLbl) {
      updBtn.classList.toggle("btn-warning", !!upd.updateAvailable);
      updLbl.textContent = activeDl
        ? `${activeDl.percent || 0}%`
        : upd.updateAvailable
          ? t("btn_updates_new", lang)
          : t("btn_updates", lang);
    }

    // Refresh labels when language changes or on first render
    const setText = (sel, txt) => {
      const el = container.querySelector(sel);
      if (el && el.textContent !== txt) el.textContent = txt;
    };
    const setAttrs = (sel, label) => {
      const el = container.querySelector(sel);
      if (el) {
        el.title = label;
        el.setAttribute("aria-label", label);
      }
    };

    if (lastLang !== lang || !container.dataset.labelsReady) {
      lastLang = lang;
      container.dataset.labelsReady = "1";
      setText("#header-app-title", t("app_title", lang));
      setText("#lbl-save-project", t("btn_save", lang));
      setText("#lbl-import-kasp", t("btn_import_kasp", lang));
      setText("#lbl-export-menu", t("btn_export_menu", lang));
      setText("#lbl-export-kasp", t("btn_export_kasp", lang));
      setText("#lbl-export-json", t("btn_export_json", lang));
      setText("#lbl-pdf-export", t("btn_pdf_report", lang));
      setText("#lbl-module-excel", t("btn_module_excel", lang));
      setText("#lbl-login", t("btn_login", lang));
      setText("#btn-toggle-lang", lang.toUpperCase());

      setAttrs("#project-title-input", t("btn_new_project", lang));
      setAttrs("#btn-save-project", `${t("btn_save", lang)} (Ctrl/Cmd+S)`);
      setAttrs("#lbl-import-kasp-wrap", t("btn_import_kasp", lang));
      setAttrs("#btn-export-menu", t("btn_export_menu", lang));
      setAttrs("#btn-handbook", t("btn_handbook", lang));
      setAttrs("#btn-equipment-catalog", t("btn_equipment_catalog", lang));
      setAttrs("#btn-project-history", t("btn_project_history", lang));
      setAttrs("#btn-user-mgmt", t("btn_user_management", lang));
      setAttrs("#theme-selector", t("theme_label", lang));
      setAttrs("#btn-toggle-lang", `Language: ${lang.toUpperCase()}`);
      setAttrs("#btn-shortcuts-help", `${t("btn_shortcuts_help", lang)} (?)`);
      setAttrs("#btn-update-manager", t("update_manager_title", lang));

      if (themeSel) {
        const optEng = themeSel.querySelector('option[value="engineering"]');
        const optDark = themeSel.querySelector('option[value="dark"]');
        const optLight = themeSel.querySelector('option[value="light"]');
        if (optEng) optEng.textContent = t("theme_engineering", lang);
        if (optDark) optDark.textContent = t("theme_dark", lang);
        if (optLight) optLight.textContent = t("theme_light", lang);
      }
    }
  }

  uiStore.subscribe(update);
  authStore.subscribe(update);
  projectStore.subscribe(update);
  updateStore.subscribe(update);
  update();
}
