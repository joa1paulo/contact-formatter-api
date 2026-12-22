(() => {
  "use strict";

  const SEP_LABELS = { ",": "vírgula", ";": "ponto e vírgula", "\t": "tabulação" };

  const state = {
    savedTags: [],
    r2UnavailableMessage: "",
    selectedTag: null,
    phones: {
      preview: null,
      blob: null,
      objectUrl: null,
      previewPromise: Promise.resolve(),
    },
    currency: {
      preview: null,
      blob: null,
      objectUrl: null,
      previewPromise: Promise.resolve(),
    },
  };

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
    ));
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  async function apiFetch(url, options = {}) {
    const resp = await fetch(url, options);
    if (resp.status === 401) {
      window.location.href = "/login";
      throw new Error("Sua sessão expirou. Faça login novamente.");
    }
    return resp;
  }

  async function readErrorMessage(resp, fallback) {
    const body = await resp.json().catch(() => ({}));
    return body.message || body.detail || fallback;
  }

  function setFeedback(el, message, kind = "") {
    if (!message) {
      el.textContent = "";
      el.className = "feedback hidden";
      return;
    }
    el.textContent = message;
    el.className = `feedback${kind ? " feedback-" + kind : ""}`;
  }

  function buildPreviewTable(preview, highlightIdx) {
    if (preview.empty) {
      return "<p class='muted' style='padding:12px'>Esta planilha está vazia.</p>";
    }
    const header = preview.columns
      .map((col, idx) => `<th class="${idx === highlightIdx ? "col-highlight" : ""}">${escapeHtml(col)}</th>`)
      .join("");
    const body = preview.rows
      .map((row) => "<tr>" + preview.columns
        .map((_, idx) => `<td class="${idx === highlightIdx ? "col-highlight" : ""}">${escapeHtml(row[idx] ?? "")}</td>`)
        .join("") + "</tr>")
      .join("");
    return `<table><thead><tr>${header}</tr></thead><tbody>${body}</tbody></table>`;
  }

  function describeSpreadsheet(preview) {
    const count = preview.total_rows != null
      ? `${preview.approximate ? "cerca de " : ""}${preview.total_rows.toLocaleString("pt-BR")} linhas`
      : "várias linhas";
    const source = preview.file_format === "xlsx"
      ? `planilha Excel (aba "${preview.sheet_name}")`
      : `CSV separado por ${SEP_LABELS[preview.delimiter] || preview.delimiter}`;
    const headerNote = preview.has_header ? "" : " A 1ª linha já contém dados (sem cabeçalho).";
    return `Encontramos ${count} em ${source}.${headerNote}`;
  }

  // ---- Tabs ----
  const tabButtons = document.querySelectorAll(".tab");
  const tabPanels = {
    phones: document.getElementById("panel-phones"),
    currency: document.getElementById("panel-currency"),
    tags: document.getElementById("panel-tags"),
  };

  function switchTab(name) {
    tabButtons.forEach((btn) => {
      const active = btn.dataset.tab === name;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    Object.entries(tabPanels).forEach(([key, panel]) => {
      panel.classList.toggle("is-active", key === name);
    });
  }

  tabButtons.forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));

  // ---- Dropzone helper ----
  function wireDropzone({ zoneId, inputId, emptyId, fileId, nameId, sizeId, clearId, onFile }) {
    const zone = document.getElementById(zoneId);
    const input = document.getElementById(inputId);
    const emptyEl = document.getElementById(emptyId);
    const fileEl = document.getElementById(fileId);
    const nameEl = document.getElementById(nameId);
    const sizeEl = document.getElementById(sizeId);
    const clearBtn = document.getElementById(clearId);

    function showSelected(file) {
      if (!file) {
        emptyEl.classList.remove("hidden");
        fileEl.classList.add("hidden");
        nameEl.textContent = "";
        sizeEl.textContent = "";
      } else {
        emptyEl.classList.add("hidden");
        fileEl.classList.remove("hidden");
        nameEl.textContent = file.name;
        sizeEl.textContent = formatBytes(file.size);
      }
      onFile(file || null);
    }

    zone.addEventListener("click", (e) => {
      if (e.target === clearBtn) return;
      input.click();
    });
    zone.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        input.click();
      }
    });
    zone.addEventListener("dragover", (e) => {
      e.preventDefault();
      zone.classList.add("is-dragover");
    });
    zone.addEventListener("dragleave", () => zone.classList.remove("is-dragover"));
    zone.addEventListener("drop", (e) => {
      e.preventDefault();
      zone.classList.remove("is-dragover");
      const file = e.dataTransfer?.files?.[0];
      if (!file) return;
      const dt = new DataTransfer();
      dt.items.add(file);
      input.files = dt.files;
      showSelected(file);
    });
    input.addEventListener("change", () => showSelected(input.files?.[0] || null));
    clearBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      input.value = "";
      showSelected(null);
    });
  }

  async function requestPreview(file) {
    const fd = new FormData();
    fd.append("file", file);
    const resp = await apiFetch("/api/preview", { method: "POST", body: fd });
    if (!resp.ok) {
      throw new Error(await readErrorMessage(resp, "Não foi possível ler esta planilha."));
    }
    return resp.json();
  }

  // ---- Tab 1: Phones ----
  const phonesPreviewWrap = document.getElementById("phones-preview-wrap");
  const phonesPreviewError = document.getElementById("phones-preview-error");
  const phonesSummaryText = document.getElementById("phones-summary-text");
  const selectPhoneColumn = document.getElementById("select-phone-column");
  const phonesPreviewTable = document.getElementById("phones-preview-table");
  const phonesResult = document.getElementById("phones-result");
  const phonesError = document.getElementById("phones-error");
  const statusSavePhones = document.getElementById("status-save-phones");

  function clearPhonesResult() {
    state.phones.blob = null;
    if (state.phones.objectUrl) {
      URL.revokeObjectURL(state.phones.objectUrl);
      state.phones.objectUrl = null;
    }
    phonesResult.classList.add("hidden");
    setFeedback(statusSavePhones, "");
  }

  function renderPhonesPreviewTable() {
    const preview = state.phones.preview;
    if (!preview || preview.empty) return;
    const selectedIdx = Number(selectPhoneColumn.value);
    const colName = preview.columns[selectedIdx] || `Coluna ${selectedIdx + 1}`;
    const namePart = preview.name_column != null && preview.name_column !== selectedIdx
      ? ` e os nomes da coluna "${preview.columns[preview.name_column]}"`
      : "";
    phonesSummaryText.textContent =
      `${describeSpreadsheet(preview)} Vamos ler os telefones da coluna "${colName}"${namePart}.`;
    phonesPreviewTable.innerHTML = buildPreviewTable(preview, selectedIdx);
  }

  selectPhoneColumn.addEventListener("change", () => {
    clearPhonesResult();
    renderPhonesPreviewTable();
  });

  wireDropzone({
    zoneId: "drop-phones",
    inputId: "input-phones",
    emptyId: "drop-phones-empty",
    fileId: "drop-phones-file",
    nameId: "phones-file-name",
    sizeId: "phones-file-size",
    clearId: "btn-clear-phones",
    onFile(file) {
      clearPhonesResult();
      setFeedback(phonesPreviewError, "");
      setFeedback(phonesError, "");
      state.phones.preview = null;
      if (!file) {
        phonesPreviewWrap.classList.add("hidden");
        return;
      }
      state.phones.previewPromise = (async () => {
        try {
          const preview = await requestPreview(file);
          state.phones.preview = preview;
          selectPhoneColumn.replaceChildren();
          if (!preview.empty) {
            preview.columns.forEach((col, idx) => {
              const opt = document.createElement("option");
              opt.value = String(idx);
              opt.textContent = col;
              opt.selected = idx === preview.phone_column;
              selectPhoneColumn.appendChild(opt);
            });
            renderPhonesPreviewTable();
          } else {
            phonesSummaryText.textContent = "Esta planilha está vazia.";
            phonesPreviewTable.innerHTML = "";
          }
          phonesPreviewWrap.classList.remove("hidden");
        } catch (err) {
          phonesPreviewWrap.classList.add("hidden");
          setFeedback(phonesPreviewError, err.message, "error");
        }
      })();
    },
  });

  // Cross-reference controls
  const crossTagPanel = document.getElementById("cross-tag-panel");
  const crossFilePanel = document.getElementById("cross-file-panel");
  const selectCrossTag = document.getElementById("select-cross-tag");
  const crossTagHint = document.getElementById("cross-tag-hint");
  const contactedPreviewWrap = document.getElementById("contacted-preview-wrap");
  const contactedPreviewError = document.getElementById("contacted-preview-error");
  const contactedSummaryText = document.getElementById("contacted-summary-text");
  const contactedPreviewTable = document.getElementById("contacted-preview-table");

  function getCrossMode() {
    return document.querySelector('input[name="cross_mode"]:checked')?.value || "none";
  }

  function updateCrossModeUI() {
    const mode = getCrossMode();
    crossTagPanel.classList.toggle("hidden", mode !== "tag");
    crossFilePanel.classList.toggle("hidden", mode !== "file");
    clearPhonesResult();
  }

  document.querySelectorAll('input[name="cross_mode"]').forEach((radio) => {
    radio.addEventListener("change", updateCrossModeUI);
  });

  wireDropzone({
    zoneId: "drop-contacted",
    inputId: "input-contacted",
    emptyId: "drop-contacted-empty",
    fileId: "drop-contacted-file",
    nameId: "contacted-file-name",
    sizeId: "contacted-file-size",
    clearId: "btn-clear-contacted",
    async onFile(file) {
      clearPhonesResult();
      setFeedback(contactedPreviewError, "");
      if (!file) {
        contactedPreviewWrap.classList.add("hidden");
        return;
      }
      try {
        const preview = await requestPreview(file);
        contactedSummaryText.textContent = describeSpreadsheet(preview);
        contactedPreviewTable.innerHTML = buildPreviewTable(preview, preview.phone_column);
        contactedPreviewWrap.classList.remove("hidden");
      } catch (err) {
        contactedPreviewWrap.classList.add("hidden");
        setFeedback(contactedPreviewError, err.message, "error");
      }
    },
  });

  function renderPhonesResult(stats) {
    const p = stats.primary;
    const hasContacted = Boolean(stats.contacted);
    const items = [
      ["total", "Linhas lidas", "var(--muted)", false],
      ["new", "Prontos para disparo", "var(--ok)", true],
      ...(hasContacted ? [["already_contacted_removed", "Já contatados removidos", "var(--info)", true]] : []),
      ["landlines", "Fixos separados", "var(--warn)", true],
      ["invalid", "Inválidos", "var(--danger)", true],
      ["duplicates", "Repetidos removidos", "var(--dup)", true],
      ...(hasContacted ? [["merged", "Total combinado (união)", "#0ea5e9", false]] : []),
    ];

    document.getElementById("phones-metrics").innerHTML = items
      .map(([key, label, color]) => (
        `<div class="metric-card" style="--card-accent:${color}">` +
        `<b>${(p[key] ?? 0).toLocaleString("pt-BR")}</b><span>${label}</span></div>`
      ))
      .join("");

    const total = p.total || 1;
    const barItems = items.filter((item) => item[3]);
    document.getElementById("phones-bar").innerHTML = barItems
      .map(([key, label, color]) => (
        `<div title="${label}: ${p[key]}" style="width:${(p[key] / total) * 100}%;background:${color}"></div>`
      ))
      .join("");
    document.getElementById("phones-legend").innerHTML = barItems
      .map(([key, label, color]) => (
        `<span><i style="background:${color}"></i>${label}: ${((p[key] / total) * 100).toFixed(1)}%</span>`
      ))
      .join("");

    const subtitle = document.getElementById("phones-result-subtitle");
    subtitle.textContent = hasContacted
      ? (stats.contacted.source_tag
        ? `Cruzamento concluído com a lista salva "${stats.contacted.source_tag}".`
        : "Cruzamento concluído com a planilha de já contatados.")
      : "Telefones limpos, padronizados e sem repetição.";

    const contactedBox = document.getElementById("contacted-summary-box");
    if (hasContacted) {
      const c = stats.contacted;
      document.getElementById("contacted-stats-title").textContent = c.source_tag
        ? `Referência usada: lista salva "${c.source_tag}"`
        : "Referência usada: planilha de já contatados";
      document.getElementById("table-contacted-stats").innerHTML =
        "<thead><tr><th>Lidos</th><th>Válidos</th><th>Fixos</th><th>Inválidos</th><th>Repetidos</th></tr></thead>" +
        `<tbody><tr><td>${c.total.toLocaleString("pt-BR")}</td><td>${c.valid.toLocaleString("pt-BR")}</td>` +
        `<td>${c.landlines.toLocaleString("pt-BR")}</td><td>${c.invalid.toLocaleString("pt-BR")}</td>` +
        `<td>${c.duplicates.toLocaleString("pt-BR")}</td></tr></tbody>`;
      contactedBox.classList.remove("hidden");
    } else {
      contactedBox.classList.add("hidden");
    }
  }

  document.getElementById("form-phones").addEventListener("submit", async (e) => {
    e.preventDefault();
    setFeedback(phonesError, "");
    clearPhonesResult();

    const primaryInput = document.getElementById("input-phones");
    const primaryFile = primaryInput.files?.[0];
    if (!primaryFile) {
      setFeedback(phonesError, "Escolha uma planilha de contatos antes de continuar.", "error");
      return;
    }

    const mode = getCrossMode();
    const contactedFile = document.getElementById("input-contacted").files?.[0];
    const contactedTag = selectCrossTag.value;

    if (mode === "tag" && !contactedTag) {
      setFeedback(phonesError, "Selecione uma lista salva ou escolha outra opção no passo 2.", "error");
      return;
    }
    if (mode === "file" && !contactedFile) {
      setFeedback(phonesError, "Envie a planilha de já contatados ou escolha outra opção no passo 2.", "error");
      return;
    }

    const submitBtn = document.getElementById("btn-process-phones");
    submitBtn.disabled = true;
    submitBtn.textContent = "Limpando lista...";

    try {
      await state.phones.previewPromise;
      const fd = new FormData();
      fd.append("primary_file", primaryFile);
      fd.append("export_format", document.getElementById("select-export-format").value);
      fd.append("currency_column", "-1");
      if (selectPhoneColumn.value !== "") {
        fd.append("phone_column", selectPhoneColumn.value);
      }
      if (mode === "tag") {
        fd.append("contacted_tag", contactedTag);
      } else if (mode === "file" && contactedFile) {
        fd.append("contacted_file", contactedFile);
      }

      const resp = await apiFetch("/api/process", { method: "POST", body: fd });
      if (!resp.ok) {
        throw new Error(await readErrorMessage(resp, "Não foi possível processar a planilha."));
      }

      const stats = JSON.parse(resp.headers.get("X-Statistics") || "{}");
      const blob = await resp.blob();
      state.phones.blob = blob;
      state.phones.objectUrl = URL.createObjectURL(blob);

      const link = document.getElementById("link-download-phones");
      link.href = state.phones.objectUrl;
      link.download = "contatos_formatados.zip";

      renderPhonesResult(stats);
      phonesResult.classList.remove("hidden");
      phonesResult.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      setFeedback(phonesError, err.message, "error");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Limpar e gerar lista";
    }
  });

  // ---- Tab 2: Currency ----
  const currencyPreviewWrap = document.getElementById("currency-preview-wrap");
  const currencyPreviewError = document.getElementById("currency-preview-error");
  const currencySummaryText = document.getElementById("currency-summary-text");
  const currencyColumnChips = document.getElementById("currency-column-chips");
  const currencyPreviewTable = document.getElementById("currency-preview-table");
  const currencyResult = document.getElementById("currency-result");
  const currencyError = document.getElementById("currency-error");
  const statusSaveCurrency = document.getElementById("status-save-currency");

  function clearCurrencyResult() {
    state.currency.blob = null;
    if (state.currency.objectUrl) {
      URL.revokeObjectURL(state.currency.objectUrl);
      state.currency.objectUrl = null;
    }
    currencyResult.classList.add("hidden");
    setFeedback(statusSaveCurrency, "");
  }

  function getSelectedCurrencyColumn() {
    const checked = currencyColumnChips.querySelector('input[name="currency_column_choice"]:checked');
    return checked ? Number(checked.value) : -1;
  }

  function renderCurrencyPreviewTable() {
    const preview = state.currency.preview;
    if (!preview || preview.empty) return;
    const idx = getSelectedCurrencyColumn();
    const colLabel = idx >= 0 ? (preview.columns[idx] || `Coluna ${idx + 1}`) : "";
    currencySummaryText.textContent = idx >= 0
      ? `${describeSpreadsheet(preview)} Vamos formatar a coluna "${colLabel}" como valores em reais.`
      : `${describeSpreadsheet(preview)} Escolha abaixo qual coluna contém os valores em reais.`;
    currencyPreviewTable.innerHTML = buildPreviewTable(preview, idx);
  }

  wireDropzone({
    zoneId: "drop-currency",
    inputId: "input-currency",
    emptyId: "drop-currency-empty",
    fileId: "drop-currency-file",
    nameId: "currency-file-name",
    sizeId: "currency-file-size",
    clearId: "btn-clear-currency",
    onFile(file) {
      clearCurrencyResult();
      setFeedback(currencyPreviewError, "");
      setFeedback(currencyError, "");
      state.currency.preview = null;
      if (!file) {
        currencyPreviewWrap.classList.add("hidden");
        return;
      }
      state.currency.previewPromise = (async () => {
        try {
          const preview = await requestPreview(file);
          state.currency.preview = preview;
          currencyColumnChips.replaceChildren();
          if (!preview.empty) {
            const defaultIdx = preview.currency_column != null ? preview.currency_column : 0;
            preview.columns.forEach((col, idx) => {
              const label = document.createElement("label");
              label.className = "chip";
              const radio = document.createElement("input");
              radio.type = "radio";
              radio.name = "currency_column_choice";
              radio.value = String(idx);
              radio.checked = idx === defaultIdx;
              radio.addEventListener("change", () => {
                clearCurrencyResult();
                renderCurrencyPreviewTable();
              });
              const span = document.createElement("span");
              span.textContent = col;
              label.append(radio, span);
              currencyColumnChips.appendChild(label);
            });
            renderCurrencyPreviewTable();
          }
          currencyPreviewWrap.classList.remove("hidden");
        } catch (err) {
          currencyPreviewWrap.classList.add("hidden");
          setFeedback(currencyPreviewError, err.message, "error");
        }
      })();
    },
  });

  document.getElementById("form-currency").addEventListener("submit", async (e) => {
    e.preventDefault();
    setFeedback(currencyError, "");
    clearCurrencyResult();

    const file = document.getElementById("input-currency").files?.[0];
    if (!file) {
      setFeedback(currencyError, "Escolha uma planilha antes de formatar valores.", "error");
      return;
    }

    const submitBtn = document.getElementById("btn-process-currency");
    submitBtn.disabled = true;
    submitBtn.textContent = "Formatando valores...";

    try {
      await state.currency.previewPromise;
      const colIdx = getSelectedCurrencyColumn();
      if (colIdx < 0) {
        throw new Error("Selecione qual coluna contém os valores em reais.");
      }

      const fd = new FormData();
      fd.append("primary_file", file);
      fd.append("export_format", "csv");
      fd.append("currency_column", String(colIdx));

      const resp = await apiFetch("/api/process", { method: "POST", body: fd });
      if (!resp.ok) {
        throw new Error(await readErrorMessage(resp, "Não foi possível formatar os valores."));
      }

      const stats = JSON.parse(resp.headers.get("X-Statistics") || "{}");
      const blob = await resp.blob();
      state.currency.blob = blob;
      state.currency.objectUrl = URL.createObjectURL(blob);

      const link = document.getElementById("link-download-currency");
      link.href = state.currency.objectUrl;
      link.download = "valores_formatados.csv";

      const cards = [
        ["total", "Linhas lidas", "var(--muted)"],
        ["formatted", "Valores ajustados", "var(--accent)"],
        ["invalid", "Mantidos sem alteração", "var(--warn)"],
      ];
      document.getElementById("currency-metrics").innerHTML = cards
        .map(([key, label, color]) => (
          `<div class="metric-card" style="--card-accent:${color}">` +
          `<b>${(stats[key] ?? 0).toLocaleString("pt-BR")}</b><span>${label}</span></div>`
        ))
        .join("");

      currencyResult.classList.remove("hidden");
      currencyResult.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      setFeedback(currencyError, err.message, "error");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Formatar valores";
    }
  });

  // ---- Save to Cloud (shared helper) ----
  async function saveResultToTag({ blob, fileType, hasHeader, inputEl, buttonEl, statusEl }) {
    if (!blob || !blob.size) {
      setFeedback(statusEl, "Processe uma planilha antes de salvar na nuvem.", "error");
      return;
    }
    const tag = inputEl.value.trim();
    if (!tag) {
      setFeedback(statusEl, "Digite um nome para esta lista antes de salvar.", "error");
      inputEl.focus();
      return;
    }

    buttonEl.disabled = true;
    buttonEl.textContent = "Salvando...";
    setFeedback(statusEl, "Salvando lista na nuvem...");

    try {
      const fd = new FormData();
      fd.append("tag", tag);
      fd.append("file_type", fileType);
      fd.append("has_header", String(Boolean(hasHeader)));
      fd.append("file", blob, fileType === "csv" ? "resultado.csv" : "resultado.zip");

      const resp = await apiFetch("/api/r2/save", { method: "POST", body: fd });
      if (!resp.ok) {
        throw new Error(await readErrorMessage(resp, "Não foi possível salvar a lista na nuvem."));
      }
      const saved = await resp.json();
      await loadSavedTags();

      statusEl.className = "feedback feedback-ok";
      statusEl.replaceChildren(
        document.createTextNode(`Lista salva em "${saved.tag}".`),
      );
      const openBtn = document.createElement("button");
      openBtn.type = "button";
      openBtn.className = "feedback-link";
      openBtn.textContent = "Abrir em Listas salvas";
      openBtn.addEventListener("click", () => {
        switchTab("tags");
        openTagPreview(saved.tag);
      });
      statusEl.appendChild(openBtn);
    } catch (err) {
      setFeedback(statusEl, err.message, "error");
    } finally {
      buttonEl.disabled = false;
      buttonEl.textContent = "Salvar na nuvem";
    }
  }

  document.getElementById("btn-save-phones").addEventListener("click", () => saveResultToTag({
    blob: state.phones.blob,
    fileType: "zip",
    hasHeader: true,
    inputEl: document.getElementById("input-save-tag-phones"),
    buttonEl: document.getElementById("btn-save-phones"),
    statusEl: statusSavePhones,
  }));

  document.getElementById("btn-save-currency").addEventListener("click", () => saveResultToTag({
    blob: state.currency.blob,
    fileType: "csv",
    hasHeader: Boolean(state.currency.preview?.has_header),
    inputEl: document.getElementById("input-save-tag-currency"),
    buttonEl: document.getElementById("btn-save-currency"),
    statusEl: statusSaveCurrency,
  }));

  // ---- Tab 3: Saved Tags ----
  const savedTagsCount = document.getElementById("saved-tags-count");
  const tagsStatus = document.getElementById("tags-status");
  const tagsEmpty = document.getElementById("tags-empty");
  const tagsBrowser = document.getElementById("tags-browser");
  const tagsList = document.getElementById("tags-list");
  const filterTagsInput = document.getElementById("input-filter-tags");
  const tagDetailPlaceholder = document.getElementById("tags-detail-placeholder");
  const tagDetailContent = document.getElementById("tags-detail-content");
  const tagDetailTitle = document.getElementById("tag-detail-title");
  const tagDetailMeta = document.getElementById("tag-detail-meta");
  const tagDetailTable = document.getElementById("tag-detail-table");
  const linkDownloadTag = document.getElementById("link-download-tag");
  const datalistTags = document.getElementById("datalist-tags");

  function renderTagsLists() {
    const query = filterTagsInput.value.trim().toLowerCase();
    const filtered = state.savedTags.filter((tag) => tag.toLowerCase().includes(query));

    tagsList.replaceChildren();
    filtered.forEach((tag) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `tag-item${tag === state.selectedTag ? " is-selected" : ""}`;
      btn.textContent = tag;
      btn.addEventListener("click", () => openTagPreview(tag));
      tagsList.appendChild(btn);
    });

    // Sync cross-reference select & autocomplete datalist
    const previousCross = selectCrossTag.value;
    selectCrossTag.replaceChildren();
    datalistTags.replaceChildren();

    if (!state.savedTags.length) {
      const emptyOpt = document.createElement("option");
      emptyOpt.value = "";
      emptyOpt.textContent = state.r2UnavailableMessage
        ? "Armazenamento em nuvem indisponível"
        : "Nenhuma lista salva ainda";
      selectCrossTag.appendChild(emptyOpt);
      crossTagHint.textContent = state.r2UnavailableMessage
        || "Salve uma lista processada primeiro para poder cruzá-la diretamente aqui.";
    } else {
      state.savedTags.forEach((tag) => {
        const opt = document.createElement("option");
        opt.value = tag;
        opt.textContent = tag;
        selectCrossTag.appendChild(opt);

        const sug = document.createElement("option");
        sug.value = tag;
        datalistTags.appendChild(sug);
      });
      if (state.savedTags.includes(previousCross)) {
        selectCrossTag.value = previousCross;
      }
      crossTagHint.textContent = "Todos os telefones já salvos nesta tag serão removidos da nova lista.";
    }
  }

  async function loadSavedTags() {
    setFeedback(tagsStatus, "Atualizando listas salvas...");
    state.r2UnavailableMessage = "";
    try {
      const resp = await apiFetch("/api/r2/tags");
      if (!resp.ok) {
        const msg = await readErrorMessage(resp, "Não foi possível carregar as listas salvas.");
        state.savedTags = [];
        state.r2UnavailableMessage = msg;
        savedTagsCount.textContent = "0";
        tagsEmpty.classList.add("hidden");
        tagsBrowser.classList.add("hidden");
        setFeedback(tagsStatus, msg, "error");
        renderTagsLists();
        return;
      }
      const data = await resp.json();
      state.savedTags = data.tags || [];
      savedTagsCount.textContent = String(state.savedTags.length);
      setFeedback(tagsStatus, "");

      if (!state.savedTags.length) {
        tagsEmpty.classList.remove("hidden");
        tagsBrowser.classList.add("hidden");
      } else {
        tagsEmpty.classList.add("hidden");
        tagsBrowser.classList.remove("hidden");
      }
      renderTagsLists();
    } catch (err) {
      setFeedback(tagsStatus, err.message, "error");
    }
  }

  async function openTagPreview(slug) {
    state.selectedTag = slug;
    renderTagsLists();
    tagDetailPlaceholder.classList.add("hidden");
    tagDetailContent.classList.remove("hidden");
    tagDetailTitle.textContent = slug;
    tagDetailMeta.textContent = "Carregando contatos da lista...";
    tagDetailTable.innerHTML = "";

    try {
      const resp = await apiFetch(`/api/r2/tags/${encodeURIComponent(slug)}/preview`);
      if (!resp.ok) {
        throw new Error(await readErrorMessage(resp, "Não foi possível abrir esta lista."));
      }
      const data = await resp.json();
      tagDetailMeta.textContent = `Mostrando até ${data.rows.length} contatos já consolidados sem repetição.`;

      const header = data.columns.map((col) => `<th>${escapeHtml(col)}</th>`).join("");
      const body = data.rows
        .map((row) => "<tr>" + row.map((val) => `<td>${escapeHtml(val ?? "")}</td>`).join("") + "</tr>")
        .join("");
      tagDetailTable.innerHTML = `<table><thead><tr>${header}</tr></thead><tbody>${body}</tbody></table>`;
      linkDownloadTag.href = `/api/r2/tags/${encodeURIComponent(slug)}/download`;
    } catch (err) {
      tagDetailMeta.textContent = err.message;
    }
  }

  document.getElementById("btn-use-tag-as-contacted").addEventListener("click", () => {
    if (!state.selectedTag) return;
    switchTab("phones");
    const tagRadio = document.querySelector('input[name="cross_mode"][value="tag"]');
    if (tagRadio) {
      tagRadio.checked = true;
      updateCrossModeUI();
      selectCrossTag.value = state.selectedTag;
    }
  });

  filterTagsInput.addEventListener("input", renderTagsLists);
  document.getElementById("btn-refresh-tags").addEventListener("click", loadSavedTags);
  document.getElementById("btn-refresh-cross-tags").addEventListener("click", loadSavedTags);

  loadSavedTags();
})();
