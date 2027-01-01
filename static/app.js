(() => {
  "use strict";

  const CONVERTIBLE_EXTS = [".txt", ".docx", ".html", ".htm", ".pdf", ".xlsx", ".csv"];
  const MD_EXTS = [".md", ".markdown", ".mdown", ".mkd"];

  const state = {
    isDesktop: false,
    workspaceDir: "",
    workspaceName: "文档库",
    tree: null,
    docs: [],
    recentDocs: [],
    favorites: [],
    ui: {
      theme: "light",
      width_mode: "wide",
      font_size: "md",
      sidebar_open: true,
      outline_open: true,
    },
    navFilter: "all",
    sidebarQuery: "",
    collapsedFolders: new Set(),

    currentDoc: null, // { path, name, rel_path, folder, mtime_str, content, html, headings, blocks, stats, is_favorite }
    mode: "read", // read | split | source
    dirty: false,
    wysiwygDirty: false,
    wysiwygHistory: [],
    wysiwygHistoryIdx: -1,
    editHistory: [],
    historyIdx: -1,
    edFindPos: 0,
    linkTargetMode: "editor",
    imageTargetMode: "editor",
    shortcuts: {},
    defaultShortcuts: {},
    recordingShortcutKey: null,
    outlineTab: "outline", // outline | blocks
    blocksFilter: "",

    findMatches: [],
    findIndex: -1,

    convertQueue: [], // { kind: "path"|"file", name, path?, file? }
    convertOutputDir: "",
  };

  // DOM helpers
  const $ = (id) => document.getElementById(id);

  function showToast(msg, isError = false) {
    const container = $("toast-container");
    const el = document.createElement("div");
    el.className = "toast" + (isError ? " error" : "");
    el.textContent = msg;
    container.appendChild(el);
    setTimeout(() => {
      el.remove();
    }, 2800);
  }

  async function apiGet(url) {
    const res = await fetch(url, { cache: "no-store" });
    const data = await res.json();
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `请求失败 (${res.status})`);
    }
    return data;
  }

  async function apiPost(url, payload) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload || {}),
    });
    const data = await res.json();
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `请求失败 (${res.status})`);
    }
    return data;
  }

  function hasPyWebViewApi() {
    return Boolean(window.pywebview && window.pywebview.api);
  }

  // Modal Helpers
  function openModal(id) {
    $(id).classList.remove("hidden");
  }

  function closeModal(id) {
    $(id).classList.add("hidden");
  }

  function showInputModal({ title, label, initialValue = "", confirmText = "确定" }) {
    return new Promise((resolve) => {
      $("input-modal-title").textContent = title;
      $("input-modal-label").textContent = label;
      const input = $("input-modal-field");
      const err = $("input-modal-error");
      input.value = initialValue;
      err.classList.add("hidden");
      err.textContent = "";
      $("input-modal-confirm").textContent = confirmText;

      openModal("input-modal");
      setTimeout(() => {
        input.focus();
        input.select();
      }, 30);

      const cleanup = () => {
        $("input-modal-confirm").onclick = null;
        input.onkeydown = null;
        closeModal("input-modal");
      };

      const submit = () => {
        const val = input.value.trim();
        if (!val) {
          err.textContent = "输入内容不能为空";
          err.classList.remove("hidden");
          return;
        }
        cleanup();
        resolve(val);
      };

      $("input-modal-confirm").onclick = submit;
      input.onkeydown = (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          submit();
        } else if (e.key === "Escape") {
          cleanup();
          resolve(null);
        }
      };

      document.querySelectorAll('[data-close-modal="input-modal"]').forEach((btn) => {
        btn.onclick = () => {
          cleanup();
          resolve(null);
        };
      });
    });
  }

  function showConfirmModal({ title, message, okText = "确定" }) {
    return new Promise((resolve) => {
      $("confirm-modal-title").textContent = title;
      $("confirm-modal-msg").textContent = message;
      $("confirm-modal-ok").textContent = okText;
      openModal("confirm-modal");

      const cleanup = () => {
        $("confirm-modal-ok").onclick = null;
        closeModal("confirm-modal");
      };

      $("confirm-modal-ok").onclick = () => {
        cleanup();
        resolve(true);
      };

      document.querySelectorAll('[data-close-modal="confirm-modal"]').forEach((btn) => {
        btn.onclick = () => {
          cleanup();
          resolve(false);
        };
      });
    });
  }

  // Apply UI preferences
  function applyUiPrefs() {
    const ui = state.ui;
    document.documentElement.setAttribute("data-theme", ui.theme === "dark" ? "dark" : "light");

    const reader = $("reader-content");
    reader.classList.remove("width-wide", "width-standard", "font-sm", "font-md", "font-lg");
    reader.classList.add(ui.width_mode === "standard" ? "width-standard" : "width-wide");
    reader.classList.add(`font-${ui.font_size || "md"}`);

    $("sidebar").classList.toggle("collapsed", !ui.sidebar_open);
    $("resizer-left").classList.toggle("collapsed", !ui.sidebar_open);
    $("resizer-left").style.display = ui.sidebar_open ? "" : "none";

    $("outline-pane").classList.toggle("collapsed", !ui.outline_open);
    $("resizer-mid").style.display = ui.outline_open ? "" : "none";
    $("btn-restore-outline").classList.toggle("hidden", ui.outline_open);

    document.querySelectorAll(".seg-opt").forEach((btn) => {
      const pref = btn.getAttribute("data-pref");
      const val = btn.getAttribute("data-val");
      btn.classList.toggle("active", ui[pref] === val);
    });
  }

  async function updateUiPref(patch) {
    Object.assign(state.ui, patch);
    applyUiPrefs();
    try {
      await apiPost("/api/ui", { ui: patch });
    } catch {
      // Non-fatal
    }
  }

  // State sync from backend
  function ingestServerState(payload) {
    state.isDesktop = Boolean(payload.is_desktop);
    state.workspaceDir = payload.workspace_dir || "";
    state.workspaceName = payload.workspace_name || "文档库";
    state.tree = payload.tree || null;
    state.docs = payload.docs || [];
    state.recentDocs = payload.recent_docs || [];
    state.favorites = payload.favorites || [];
    if (payload.ui) {
      Object.assign(state.ui, payload.ui);
    }
    if (payload.shortcuts) {
      state.shortcuts = { ...payload.shortcuts };
    }
    if (payload.default_shortcuts) {
      state.defaultShortcuts = { ...payload.default_shortcuts };
    }
    renderShortcutHints();
    if (!state.convertOutputDir) {
      state.convertOutputDir = state.workspaceDir;
    }
    $("workspace-label").textContent = state.workspaceName;
    $("workspace-label").title = state.workspaceDir;
    $("convert-output-dir").textContent = state.convertOutputDir || state.workspaceDir;
    $("convert-output-dir").title = state.convertOutputDir || state.workspaceDir;
    $("btn-change-output-dir").classList.toggle("hidden", !state.isDesktop);

    $("count-all").textContent = String(state.docs.length);
    $("count-recent").textContent = String(state.recentDocs.length);
    $("count-fav").textContent = String(state.favorites.length);

    applyUiPrefs();
    renderDocList();
  }

  // Sidebar document rendering
  function createDocItemEl(doc, indentPx = 10) {
    const item = document.createElement("div");
    item.className = "doc-item";
    if (state.currentDoc && state.currentDoc.path === doc.path) {
      item.classList.add("active");
    }
    item.style.paddingLeft = `${indentPx}px`;
    item.setAttribute("role", "treeitem");
    item.title = doc.rel_path || doc.path;

    item.innerHTML = `
      <svg class="icon-sm doc-item-icon" viewBox="0 0 16 16" fill="none">
        <path d="M3.5 2.5H9.5L12.5 5.5V13.5H3.5V2.5Z" stroke="currentColor" stroke-width="1.25" stroke-linejoin="round"/>
        <path d="M9.5 2.5V5.5H12.5" stroke="currentColor" stroke-width="1.25"/>
      </svg>
      <span class="doc-item-name"></span>
      <span class="doc-item-actions">
        <button class="doc-mini-btn star-action" title="收藏/取消收藏" type="button">${doc.is_favorite ? "★" : "☆"}</button>
        <button class="doc-mini-btn rename-action" title="重命名" type="button">✎</button>
        <button class="doc-mini-btn danger delete-action" title="删除" type="button">✕</button>
      </span>
    `;
    item.querySelector(".doc-item-name").textContent = doc.stem || doc.name;

    item.addEventListener("click", (e) => {
      if (e.target.closest(".doc-item-actions")) return;
      openDoc(doc.path);
    });

    item.querySelector(".star-action").addEventListener("click", async (e) => {
      e.stopPropagation();
      await toggleFavorite(doc.path);
    });
    item.querySelector(".rename-action").addEventListener("click", async (e) => {
      e.stopPropagation();
      await handleRenameDoc(doc);
    });
    item.querySelector(".delete-action").addEventListener("click", async (e) => {
      e.stopPropagation();
      await handleDeleteDoc(doc);
    });

    return item;
  }

  function renderTreeNode(node, container, depth = 0) {
    if (!node || !node.children) return;
    for (const child of node.children) {
      if (child.type === "folder") {
        const isCollapsed = state.collapsedFolders.has(child.path);
        const row = document.createElement("div");
        row.className = "tree-folder-row" + (isCollapsed ? "" : " expanded");
        row.style.paddingLeft = `${8 + depth * 14}px`;
        row.innerHTML = `
          <svg class="folder-arrow" viewBox="0 0 12 12" fill="none">
            <path d="M4.2 2.5L8 6L4.2 9.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
          </svg>
          <span class="tree-folder-name"></span>
        `;
        row.querySelector(".tree-folder-name").textContent = child.name;
        row.addEventListener("click", () => {
          if (state.collapsedFolders.has(child.path)) {
            state.collapsedFolders.delete(child.path);
          } else {
            state.collapsedFolders.add(child.path);
          }
          renderDocList();
        });
        container.appendChild(row);

        if (!isCollapsed) {
          renderTreeNode(child, container, depth + 1);
        }
      } else if (child.type === "file") {
        container.appendChild(createDocItemEl(child, 10 + depth * 14));
      }
    }
  }

  function renderDocList() {
    const container = $("doc-list-container");
    container.innerHTML = "";
    const query = state.sidebarQuery.trim().toLowerCase();

    if (query || state.navFilter !== "all") {
      let list = [];
      if (state.navFilter === "recent") {
        const byPath = new Map(state.docs.map((d) => [d.path, d]));
        list = state.recentDocs.map((r) => byPath.get(r.path) || {
          path: r.path,
          name: r.name,
          stem: r.name.replace(/\.md$/i, ""),
          rel_path: r.path,
          is_favorite: state.favorites.includes(r.path),
        });
      } else if (state.navFilter === "favorites") {
        list = state.docs.filter((d) => d.is_favorite);
      } else {
        list = state.docs;
      }

      if (query) {
        list = list.filter(
          (d) =>
            (d.name || "").toLowerCase().includes(query) ||
            (d.rel_path || "").toLowerCase().includes(query)
        );
      }

      if (list.length === 0) {
        const empty = document.createElement("div");
        empty.className = "outline-empty";
        empty.textContent = "没有匹配的文档";
        container.appendChild(empty);
        return;
      }

      for (const doc of list) {
        container.appendChild(createDocItemEl(doc, 10));
      }
      return;
    }

    if (!state.tree || !state.tree.children || state.tree.children.length === 0) {
      const empty = document.createElement("div");
      empty.className = "outline-empty";
      empty.textContent = "当前文件夹暂无 Markdown 文档";
      container.appendChild(empty);
      return;
    }
    renderTreeNode(state.tree, container, 0);
  }

  // Open & Render Document
  async function openDoc(path, highlightKeyword = null) {
    if (state.dirty && state.currentDoc && state.currentDoc.path !== path) {
      const ok = await showConfirmModal({
        title: "放弃未保存的修改？",
        message: `文档「${state.currentDoc.name}」有未保存的编辑内容，确定放弃修改并切换文档吗？`,
        okText: "放弃并切换",
      });
      if (!ok) return;
    }

    try {
      const doc = await apiGet(`/api/doc?path=${encodeURIComponent(path)}`);
      state.currentDoc = doc;
      state.dirty = false;
      state.wysiwygDirty = false;
      updateDocumentView(doc);

      // Refresh recent count silently
      const st = await apiGet("/api/state");
      ingestServerState(st);

      if (highlightKeyword) {
        openFindBar(highlightKeyword);
      }
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function updateDocumentView(doc) {
    $("empty-state").classList.add("hidden");
    $("reader-content").classList.remove("hidden");

    $("doc-breadcrumb").textContent = doc.rel_path || doc.name;
    $("doc-breadcrumb").title = doc.path;

    const starBtn = $("btn-favorite-doc");
    starBtn.textContent = doc.is_favorite ? "★" : "☆";
    starBtn.classList.toggle("starred", Boolean(doc.is_favorite));

    $("unsaved-dot").classList.toggle("hidden", !state.dirty);

    const stats = doc.stats || {};
    $("doc-submeta").textContent =
      `最近修改：${doc.mtime_str || "-"}  ·  ${stats.words || 0} 词  ·  预计阅读 ${stats.reading_minutes || 1} 分钟`;

    $("outline-doc-title").textContent = doc.stem || doc.name;

    if ($("md-editor").value !== doc.content) {
      $("md-editor").value = doc.content || "";
    }
    state.editHistory = [doc.content || ""];
    state.historyIdx = 0;
    updateEditorStatusBar();

    applyRenderedPayload(doc);
    $("reader-scroll").scrollTop = 0;
  }

  function getTableStorageKey(tableIdx) {
    const docKey = state.currentDoc ? state.currentDoc.path : "__preview__";
    return `feixun_tbl::${docKey}::${tableIdx}`;
  }

  function loadTableLayout(tableIdx) {
    try {
      const raw = localStorage.getItem(getTableStorageKey(tableIdx));
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function saveTableLayout(tableIdx, layout) {
    try {
      localStorage.setItem(getTableStorageKey(tableIdx), JSON.stringify(layout));
    } catch {
      // Ignore storage quota errors
    }
  }

  function clearTableLayout(tableIdx) {
    try {
      localStorage.removeItem(getTableStorageKey(tableIdx));
    } catch {
      // Ignore
    }
  }

  function snapshotTableLayout(table) {
    const colEls = table.querySelectorAll("colgroup > col");
    const colWidths = Array.from(colEls).map((c) => parseFloat(c.style.width) || 0);
    const rows = Array.from(table.querySelectorAll("tr"));
    const rowHeights = rows.map((tr) => (tr.style.height ? parseFloat(tr.style.height) : 0));
    return { colWidths, rowHeights };
  }

  function ensureTableColgroup(table) {
    let colgroup = table.querySelector("colgroup");
    if (colgroup) return colgroup;

    const firstRow = table.querySelector("tr");
    if (!firstRow) return null;
    const cells = Array.from(firstRow.children);
    const widths = cells.map((c) => Math.max(48, Math.round(c.getBoundingClientRect().width)));
    const totalW = widths.reduce((a, b) => a + b, 0);

    colgroup = document.createElement("colgroup");
    for (const w of widths) {
      const col = document.createElement("col");
      col.style.width = `${w}px`;
      colgroup.appendChild(col);
    }
    table.insertBefore(colgroup, table.firstChild);
    table.style.tableLayout = "fixed";
    table.style.width = `${totalW}px`;
    return colgroup;
  }

  function applySavedTableLayout(table, saved) {
    if (!saved) return;
    if (Array.isArray(saved.colWidths) && saved.colWidths.some((w) => w > 0)) {
      const colgroup = ensureTableColgroup(table);
      if (colgroup) {
        const cols = colgroup.querySelectorAll("col");
        let total = 0;
        cols.forEach((col, i) => {
          const w = saved.colWidths[i];
          if (w && w >= 48) {
            col.style.width = `${w}px`;
            total += w;
          } else {
            total += parseFloat(col.style.width) || 100;
          }
        });
        table.style.tableLayout = "fixed";
        table.style.width = `${total}px`;
      }
    }
    if (Array.isArray(saved.rowHeights)) {
      const rows = Array.from(table.querySelectorAll("tr"));
      rows.forEach((tr, rIdx) => {
        const h = saved.rowHeights[rIdx];
        if (h && h >= 28) {
          tr.style.height = `${h}px`;
          Array.from(tr.children).forEach((cell) => {
            cell.style.height = `${h}px`;
          });
        }
      });
    }
  }

  function enhanceTables(reader) {
    const wraps = Array.from(reader.querySelectorAll(".table-wrap"));
    wraps.forEach((wrap, tableIdx) => {
      const table = wrap.querySelector("table");
      if (!table) return;

      // Remove old mini-bar if re-enhancing
      const oldBar = wrap.querySelector(".table-mini-bar");
      if (oldBar) oldBar.remove();

      const miniBar = document.createElement("div");
      miniBar.className = "table-mini-bar";
      miniBar.setAttribute("contenteditable", "false");
      miniBar.innerHTML = `
        <span class="table-mini-hint">拖拽单元格右边线调列宽 · 底边线调行高</span>
        <button type="button" class="table-mini-btn copy-tbl-btn">复制表格</button>
        <button type="button" class="table-mini-btn reset-tbl-btn">重置列宽行高</button>
      `;
      wrap.insertBefore(miniBar, table);

      miniBar.querySelector(".copy-tbl-btn").addEventListener("click", async () => {
        const lines = Array.from(table.querySelectorAll("tr")).map((tr) =>
          Array.from(tr.children)
            .map((cell) => cell.innerText.replace(/\s+/g, " ").trim())
            .join("\t")
        );
        try {
          await navigator.clipboard.writeText(lines.join("\n"));
          showToast("已复制表格内容");
        } catch {
          showToast("复制失败", true);
        }
      });

      miniBar.querySelector(".reset-tbl-btn").addEventListener("click", () => {
        clearTableLayout(tableIdx);
        const cg = table.querySelector("colgroup");
        if (cg) cg.remove();
        table.style.tableLayout = "";
        table.style.width = "";
        table.querySelectorAll("tr").forEach((tr) => {
          tr.style.height = "";
          Array.from(tr.children).forEach((cell) => {
            cell.style.height = "";
          });
        });
        showToast("已恢复表格自动列宽与行高");
      });

      // Restore saved layout if present
      applySavedTableLayout(table, loadTableLayout(tableIdx));

      // Inject horizontal (column) and vertical (row) drag handles on every cell
      const rows = Array.from(table.querySelectorAll("tr"));
      rows.forEach((tr) => {
        const cells = Array.from(tr.children);
        cells.forEach((cell, colIdx) => {
          cell.querySelectorAll(".col-resize-handle, .row-resize-handle").forEach((h) => h.remove());

          const colHandle = document.createElement("div");
          colHandle.className = "col-resize-handle";
          colHandle.setAttribute("contenteditable", "false");
          colHandle.title = "左右拖拽调整列宽";
          colHandle.addEventListener("mousedown", (e) => {
            e.preventDefault();
            e.stopPropagation();
            const colgroup = ensureTableColgroup(table);
            if (!colgroup) return;
            const cols = colgroup.querySelectorAll("col");
            const targetCol = cols[colIdx];
            if (!targetCol) return;

            const startX = e.clientX;
            const startColW = parseFloat(targetCol.style.width) || cell.getBoundingClientRect().width;
            const startTableW = parseFloat(table.style.width) || table.getBoundingClientRect().width;

            colHandle.classList.add("active");
            document.body.style.cursor = "col-resize";

            const onMove = (mv) => {
              const dx = mv.clientX - startX;
              const newW = Math.max(48, Math.round(startColW + dx));
              targetCol.style.width = `${newW}px`;
              table.style.width = `${Math.round(startTableW + (newW - startColW))}px`;
            };

            const onUp = () => {
              colHandle.classList.remove("active");
              document.body.style.cursor = "";
              window.removeEventListener("mousemove", onMove);
              window.removeEventListener("mouseup", onUp);
              saveTableLayout(tableIdx, snapshotTableLayout(table));
            };

            window.addEventListener("mousemove", onMove);
            window.addEventListener("mouseup", onUp);
          });

          const rowHandle = document.createElement("div");
          rowHandle.className = "row-resize-handle";
          rowHandle.setAttribute("contenteditable", "false");
          rowHandle.title = "上下拖拽调整行高";
          rowHandle.addEventListener("mousedown", (e) => {
            e.preventDefault();
            e.stopPropagation();
            const startY = e.clientY;
            const startH = Math.round(tr.getBoundingClientRect().height);

            rowHandle.classList.add("active");
            document.body.style.cursor = "row-resize";

            const onMove = (mv) => {
              const dy = mv.clientY - startY;
              const newH = Math.max(28, Math.round(startH + dy));
              tr.style.height = `${newH}px`;
              Array.from(tr.children).forEach((c) => {
                c.style.height = `${newH}px`;
              });
            };

            const onUp = () => {
              rowHandle.classList.remove("active");
              document.body.style.cursor = "";
              window.removeEventListener("mousemove", onMove);
              window.removeEventListener("mouseup", onUp);
              saveTableLayout(tableIdx, snapshotTableLayout(table));
            };

            window.addEventListener("mousemove", onMove);
            window.addEventListener("mouseup", onUp);
          });

          cell.appendChild(colHandle);
          cell.appendChild(rowHandle);
        });
      });
    });
  }

  function bindReaderInteractions(reader) {
    // Bind code copy buttons (non-editable)
    reader.querySelectorAll(".code-header").forEach((el) => el.setAttribute("contenteditable", "false"));
    reader.querySelectorAll(".code-copy-btn").forEach((btn) => {
      btn.setAttribute("contenteditable", "false");
      btn.addEventListener("click", async () => {
        const block = btn.closest(".code-block");
        const codeEl = block ? block.querySelector("code") : null;
        if (!codeEl) return;
        try {
          await navigator.clipboard.writeText(codeEl.innerText);
          btn.textContent = "已复制";
          setTimeout(() => {
            btn.textContent = "复制";
          }, 1400);
        } catch {
          showToast("复制失败，请手动选中复制", true);
        }
      });
    });

    // Bind internal .md links and external links
    reader.querySelectorAll("a[data-md-link]").forEach((a) => {
      a.addEventListener("click", (e) => {
        if (state.mode === "read" && !e.ctrlKey) {
          // Allow editing link text directly unless Ctrl-clicked, or open if not focused
          if (document.activeElement === reader) return;
        }
        e.preventDefault();
        const target = a.getAttribute("data-md-link");
        if (target) openDoc(target);
      });
    });

    if (state.isDesktop && hasPyWebViewApi()) {
      reader.querySelectorAll('a[href^="http"]').forEach((a) => {
        a.addEventListener("click", (e) => {
          if (state.mode === "read" && document.activeElement === reader && !e.ctrlKey) return;
          e.preventDefault();
          window.pywebview.api.open_external_url(a.href);
        });
      });
    }

    // Bind image lightbox
    reader.querySelectorAll("img").forEach((img) => {
      img.addEventListener("click", () => {
        $("lightbox-img").src = img.src;
        openModal("lightbox");
      });
    });

    // Bind interactive task checkboxes in Reading Mode
    reader.querySelectorAll(".task-checkbox").forEach((cb) => {
      cb.setAttribute("contenteditable", "false");
      cb.addEventListener("change", async () => {
        if (cb.checked) cb.setAttribute("checked", "checked");
        else cb.removeAttribute("checked");

        if (!state.currentDoc) return;
        if (state.wysiwygDirty || !cb.hasAttribute("data-task-index")) {
          handleWysiwygInput(true);
          return;
        }
        const idx = parseInt(cb.getAttribute("data-task-index") || "-1", 10);
        if (idx < 0) return;
        try {
          const updated = await apiPost("/api/doc/toggle_task", {
            path: state.currentDoc.path,
            task_index: idx,
            checked: cb.checked,
          });
          state.currentDoc = updated;
          state.dirty = false;
          state.wysiwygDirty = false;
          if ($("md-editor").value !== updated.content) {
            $("md-editor").value = updated.content || "";
          }
          state.editHistory = [updated.content || ""];
          state.historyIdx = 0;
          state.wysiwygHistory = [$("reader-content").innerHTML];
          state.wysiwygHistoryIdx = 0;
          $("doc-submeta").textContent =
            `最近修改：${updated.mtime_str || "-"}  ·  ${updated.stats?.words || 0} 词  ·  预计阅读 ${updated.stats?.reading_minutes || 1} 分钟`;
          showToast(cb.checked ? "已标记完成" : "已取消完成");
        } catch (err) {
          cb.checked = !cb.checked;
          if (cb.checked) cb.setAttribute("checked", "checked");
          else cb.removeAttribute("checked");
          showToast(err.message, true);
        }
      });
    });

    enhanceTables(reader);
  }

  function applyRenderedPayload(payload) {
    const reader = $("reader-content");
    reader.innerHTML = payload.html || "";
    reader.setAttribute("contenteditable", state.mode === "read" && state.currentDoc ? "true" : "false");

    bindReaderInteractions(reader);
    if (state.mode === "read") {
      state.wysiwygHistory = [reader.innerHTML];
      state.wysiwygHistoryIdx = 0;
    }

    renderOutline(payload.headings || []);
    renderBlocks(payload.blocks || []);
    updateScrollSpy();
  }

  // Outline & Paragraph Jump Navigator
  function renderOutline(headings) {
    const list = $("outline-list");
    list.innerHTML = "";
    if (!headings.length) {
      const empty = document.createElement("div");
      empty.className = "outline-empty";
      empty.textContent = "本文档暂无标题目录，可切换到「段落」直接定位内容";
      list.appendChild(empty);
      return;
    }

    for (const h of headings) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `outline-item level-${h.level}`;
      btn.setAttribute("data-target-id", h.id);
      btn.textContent = h.text;
      btn.title = h.text;
      btn.addEventListener("click", () => jumpToElement(h.id));
      list.appendChild(btn);
    }
  }

  const BLOCK_BADGE_MAP = {
    H1: "H1",
    H2: "H2",
    H3: "H3",
    H4: "H4",
    H5: "H5",
    H6: "H6",
    paragraph: "段落",
    table: "表格",
    quote: "引用",
    code: "代码",
    list: "列表",
  };

  function renderBlocks(blocks) {
    const list = $("blocks-list");
    list.innerHTML = "";
    const filter = state.blocksFilter.trim().toLowerCase();
    const filtered = filter
      ? blocks.filter((b) => (b.preview || "").toLowerCase().includes(filter))
      : blocks;

    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.className = "outline-empty";
      empty.textContent = filter ? "无匹配段落内容" : "暂无可定位段落";
      list.appendChild(empty);
      return;
    }

    for (const blk of filtered) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "block-jump-item";
      btn.setAttribute("data-block-target", blk.id);

      const badge = document.createElement("span");
      const isHeading = blk.type.startsWith("H");
      badge.className =
        "block-badge" + (isHeading ? " is-heading" : blk.type === "table" ? " is-table" : "");
      badge.textContent = BLOCK_BADGE_MAP[blk.type] || "段落";

      const txt = document.createElement("span");
      txt.className = "block-preview-text";
      txt.textContent = blk.preview;

      btn.appendChild(badge);
      btn.appendChild(txt);
      btn.addEventListener("click", () => jumpToElement(blk.id));
      list.appendChild(btn);
    }
  }

  function jumpToElement(elId) {
    if (state.mode === "source") {
      setMode("split");
    }
    const target =
      document.getElementById(elId) ||
      $("reader-content").querySelector(`[data-block-id="${CSS.escape(elId)}"]`);
    if (!target) return;

    const scroller = $("reader-scroll");
    const scrollerRect = scroller.getBoundingClientRect();
    const targetRect = target.getBoundingClientRect();
    const offsetTop = targetRect.top - scrollerRect.top + scroller.scrollTop - 20;
    scroller.scrollTo({ top: Math.max(0, offsetTop), behavior: "smooth" });

    target.classList.remove("jump-highlight");
    void target.offsetWidth;
    target.classList.add("jump-highlight");
    setTimeout(() => target.classList.remove("jump-highlight"), 1600);

    // Immediately highlight active item in outline/blocks
    document.querySelectorAll(".outline-item").forEach((el) => {
      el.classList.toggle("active", el.getAttribute("data-target-id") === elId);
    });
    document.querySelectorAll(".block-jump-item").forEach((el) => {
      el.classList.toggle("active", el.getAttribute("data-block-target") === elId);
    });
  }

  function updateScrollSpy() {
    if (!state.currentDoc || state.mode === "source") return;
    const scroller = $("reader-scroll");
    const scrollerTop = scroller.getBoundingClientRect().top + 48;

    const headings = $("reader-content").querySelectorAll("h1[id],h2[id],h3[id],h4[id],h5[id],h6[id]");
    let activeHeadingId = null;
    for (const h of headings) {
      if (h.getBoundingClientRect().top <= scrollerTop) {
        activeHeadingId = h.id;
      } else {
        break;
      }
    }
    if (!activeHeadingId && headings.length > 0) {
      activeHeadingId = headings[0].id;
    }

    document.querySelectorAll(".outline-item").forEach((item) => {
      item.classList.toggle("active", item.getAttribute("data-target-id") === activeHeadingId);
    });
  }

  // Editor & Mode Switching
  async function setMode(mode) {
    if (mode === state.mode) return;
    const prevMode = state.mode;

    if (prevMode === "read" && mode !== "read" && state.currentDoc && state.wysiwygDirty) {
      try {
        const res = await apiPost("/api/html_to_md", {
          html: $("reader-content").innerHTML,
          doc_path: state.currentDoc.path,
        });
        $("md-editor").value = res.markdown || "";
        state.currentDoc.content = res.markdown || "";
        state.editHistory = [$("md-editor").value];
        state.historyIdx = 0;
        state.wysiwygDirty = false;
        updateEditorStatusBar();
      } catch (err) {
        showToast(err.message, true);
      }
    }

    state.mode = mode;
    const body = $("workspace-body");
    body.classList.remove("mode-read", "mode-split", "mode-source");
    body.classList.add(`mode-${mode}`);

    $("wysiwyg-toolbar").classList.toggle("hidden", mode !== "read");
    if (mode !== "read") $("wy-replace-bar").classList.add("hidden");
    $("editor-pane").classList.toggle("hidden", mode === "read");
    $("reader-scroll").classList.toggle("hidden", mode === "source");
    $("btn-save-doc").classList.toggle("hidden", mode === "read" && !state.dirty);

    const reader = $("reader-content");
    reader.setAttribute("contenteditable", mode === "read" && state.currentDoc ? "true" : "false");

    document.querySelectorAll(".mode-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-mode") === mode);
    });

    if (mode === "read" && state.currentDoc && prevMode !== "read") {
      try {
        const rendered = await apiPost("/api/render", {
          content: $("md-editor").value,
          doc_path: state.currentDoc.path,
        });
        applyRenderedPayload(rendered);
      } catch {
        // Ignore
      }
    }
  }

  function updateEditorStatusBar() {
    const ta = $("md-editor");
    if (!ta) return;
    const val = ta.value || "";
    const pos = ta.selectionStart || 0;
    const before = val.slice(0, pos);
    const linesBefore = before.split("\n");
    const lineNum = linesBefore.length;
    const colNum = linesBefore[linesBefore.length - 1].length + 1;
    const totalLines = val ? val.split("\n").length : 1;
    const chars = val.replace(/\s+/g, "").length;
    $("editor-cursor-info").textContent = `第 ${lineNum} 行，第 ${colNum} 列`;
    $("editor-count-info").textContent = `${chars} 字 · ${totalLines} 行`;
  }

  function pushEditHistory(val) {
    if (state.editHistory[state.historyIdx] === val) return;
    state.editHistory = state.editHistory.slice(0, state.historyIdx + 1);
    state.editHistory.push(val);
    if (state.editHistory.length > 100) {
      state.editHistory.shift();
    }
    state.historyIdx = state.editHistory.length - 1;
  }

  function undoEdit() {
    if (state.historyIdx <= 0) return;
    state.historyIdx--;
    const ta = $("md-editor");
    ta.value = state.editHistory[state.historyIdx];
    ta.focus();
    handleEditorInput(false);
  }

  function redoEdit() {
    if (state.historyIdx >= state.editHistory.length - 1) return;
    state.historyIdx++;
    const ta = $("md-editor");
    ta.value = state.editHistory[state.historyIdx];
    ta.focus();
    handleEditorInput(false);
  }

  let renderTimer = null;
  let historyTimer = null;
  function handleEditorInput(recordHistory = true) {
    if (!state.currentDoc) return;
    state.dirty = true;
    $("unsaved-dot").classList.remove("hidden");
    $("btn-save-doc").classList.remove("hidden");

    const text = $("md-editor").value;
    state.currentDoc.content = text;
    updateEditorStatusBar();

    if (recordHistory) {
      if (historyTimer) clearTimeout(historyTimer);
      historyTimer = setTimeout(() => pushEditHistory(text), 220);
    }

    if (renderTimer) clearTimeout(renderTimer);
    renderTimer = setTimeout(async () => {
      try {
        const rendered = await apiPost("/api/render", {
          content: text,
          doc_path: state.currentDoc.path,
        });
        state.currentDoc.html = rendered.html;
        state.currentDoc.headings = rendered.headings;
        state.currentDoc.blocks = rendered.blocks;
        state.currentDoc.stats = rendered.stats;
        applyRenderedPayload(rendered);
      } catch {
        // Ignore transient render failure
      }
    }, 180);
  }

  async function saveCurrentDoc() {
    if (!state.currentDoc) return;
    try {
      let payload;
      if (state.mode === "read" && state.wysiwygDirty) {
        payload = {
          path: state.currentDoc.path,
          html: $("reader-content").innerHTML,
        };
      } else {
        payload = {
          path: state.currentDoc.path,
          content: $("md-editor").value,
        };
      }
      const saved = await apiPost("/api/doc/save", payload);
      state.currentDoc = saved;
      state.dirty = false;
      state.wysiwygDirty = false;
      updateDocumentView(saved);
      showToast("文档已保存");
      if (state.mode === "read") {
        $("btn-save-doc").classList.add("hidden");
      }
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function handleSaveAs() {
    if (!state.currentDoc) {
      showToast("请先打开一个文档", true);
      return;
    }
    const defaultName = state.currentDoc.name || "未命名文档.md";
    const bodyData =
      state.mode === "read" && state.wysiwygDirty
        ? { html: $("reader-content").innerHTML, source_doc_path: state.currentDoc.path }
        : { content: $("md-editor").value, source_doc_path: state.currentDoc.path };

    try {
      let res;
      if (state.isDesktop && hasPyWebViewApi()) {
        const picked = await window.pywebview.api.save_file_dialog(defaultName, state.workspaceDir);
        if (!picked) return;
        res = await apiPost("/api/doc/save_as", { target_path: picked, ...bodyData });
      } else {
        const baseStem = defaultName.replace(/\.md$/i, "");
        const newName = await showInputModal({
          title: "另存为 Markdown 文档",
          label: "请输入新文档文件名（保存至当前文档库）",
          initialValue: `${baseStem}_副本.md`,
          confirmText: "另存为",
        });
        if (!newName) return;
        res = await apiPost("/api/doc/save_as", { filename: newName, folder_rel: "", ...bodyData });
      }
      ingestServerState(res.state);
      state.currentDoc = res.doc;
      state.dirty = false;
      state.wysiwygDirty = false;
      updateDocumentView(res.doc);
      showToast(`已另存为 ${res.doc.name}`);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  // WYSIWYG Direct Editing in Reading Mode
  function syncOutlineFromLiveDom() {
    const reader = $("reader-content");
    if (!reader) return;
    const headings = [];
    const blocks = [];
    let hIdx = 0;
    let bIdx = 0;
    let curH = null;

    Array.from(reader.children).forEach((el) => {
      const tag = el.tagName.toLowerCase();
      if (tag === "h1" || tag === "h2" || tag === "h3" || tag === "h4" || tag === "h5" || tag === "h6") {
        const id = `h-${hIdx++}`;
        el.id = id;
        const txt = el.innerText.replace(/\s+/g, " ").trim();
        if (txt) {
          headings.push({ id, level: parseInt(tag[1], 10), text: txt, line: 0 });
          curH = id;
        }
      }
      const blkId = `blk-${bIdx++}`;
      el.setAttribute("data-block-id", blkId);
      if (!el.id) el.id = blkId;

      let type = "paragraph";
      let preview = el.innerText.replace(/\s+/g, " ").trim();
      if (tag.startsWith("h") && tag.length === 2) type = tag.toUpperCase();
      else if (el.classList.contains("table-wrap") || tag === "table") {
        type = "table";
        preview = "表格: " + preview;
      } else if (el.classList.contains("code-block") || tag === "pre") {
        type = "code";
        preview = "代码: " + preview;
      } else if (tag === "blockquote") type = "quote";
      else if (tag === "ul" || tag === "ol") type = "list";

      if (preview) {
        if (preview.length > 86) preview = preview.slice(0, 85) + "…";
        blocks.push({ id: blkId, type, preview, line: 0, heading_id: curH });
      }
    });

    renderOutline(headings);
    renderBlocks(blocks);
  }

  function pushWyHistory(html) {
    if (state.wysiwygHistory[state.wysiwygHistoryIdx] === html) return;
    state.wysiwygHistory = state.wysiwygHistory.slice(0, state.wysiwygHistoryIdx + 1);
    state.wysiwygHistory.push(html);
    if (state.wysiwygHistory.length > 80) state.wysiwygHistory.shift();
    state.wysiwygHistoryIdx = state.wysiwygHistory.length - 1;
  }

  function undoWy() {
    if (state.wysiwygHistoryIdx <= 0) return;
    state.wysiwygHistoryIdx--;
    const reader = $("reader-content");
    reader.innerHTML = state.wysiwygHistory[state.wysiwygHistoryIdx];
    bindReaderInteractions(reader);
    handleWysiwygInput(false);
  }

  function redoWy() {
    if (state.wysiwygHistoryIdx >= state.wysiwygHistory.length - 1) return;
    state.wysiwygHistoryIdx++;
    const reader = $("reader-content");
    reader.innerHTML = state.wysiwygHistory[state.wysiwygHistoryIdx];
    bindReaderInteractions(reader);
    handleWysiwygInput(false);
  }

  let wyHistoryTimer = null;
  let wyOutlineTimer = null;
  function handleWysiwygInput(recordHistory = true) {
    if (!state.currentDoc || state.mode !== "read") return;
    state.dirty = true;
    state.wysiwygDirty = true;
    $("unsaved-dot").classList.remove("hidden");
    $("btn-save-doc").classList.remove("hidden");

    if (recordHistory) {
      if (wyHistoryTimer) clearTimeout(wyHistoryTimer);
      wyHistoryTimer = setTimeout(() => pushWyHistory($("reader-content").innerHTML), 240);
    }
    if (wyOutlineTimer) clearTimeout(wyOutlineTimer);
    wyOutlineTimer = setTimeout(syncOutlineFromLiveDom, 220);
  }

  function insertHtmlAtReaderSelection(htmlStr) {
    const reader = $("reader-content");
    reader.focus();
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0 || !reader.contains(sel.anchorNode)) {
      reader.insertAdjacentHTML("beforeend", htmlStr);
    } else {
      const range = sel.getRangeAt(0);
      range.deleteContents();
      const frag = range.createContextualFragment(htmlStr);
      const lastNode = frag.lastChild;
      range.insertNode(frag);
      if (lastNode) {
        const newRange = document.createRange();
        newRange.setStartAfter(lastNode);
        newRange.collapse(true);
        sel.removeAllRanges();
        sel.addRange(newRange);
      }
    }
    bindReaderInteractions(reader);
    pushWyHistory(reader.innerHTML);
    handleWysiwygInput(false);
  }

  function wrapReaderSelection(tagName) {
    const reader = $("reader-content");
    reader.focus();
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0 || !reader.contains(sel.anchorNode)) return;
    const text = sel.toString() || "文本";
    const safe = text.replace(/</g, "&lt;").replace(/>/g, "&gt;");
    insertHtmlAtReaderSelection(`<${tagName}>${safe}</${tagName}>`);
  }

  function execWysiwygCommand({ blockTag, cmd, action, tableSize }) {
    const reader = $("reader-content");
    if (!state.currentDoc || state.mode !== "read") return;
    pushWyHistory(reader.innerHTML);
    reader.focus();

    if (blockTag) {
      document.execCommand("formatBlock", false, `<${blockTag}>`);
    } else if (cmd) {
      document.execCommand(cmd, false, null);
    } else if (action === "highlight") {
      wrapReaderSelection("mark");
      return;
    } else if (action === "code") {
      wrapReaderSelection("code");
      return;
    } else if (action === "task") {
      insertHtmlAtReaderSelection(
        `<ul class="task-list"><li class="task-list-item"><input type="checkbox" class="task-checkbox" contenteditable="false"> 待办事项</li></ul>`
      );
      return;
    } else if (action === "quote") {
      insertHtmlAtReaderSelection(`<blockquote><p>引用文本</p></blockquote><p><br></p>`);
      return;
    } else if (action === "callout") {
      insertHtmlAtReaderSelection(
        `<blockquote class="callout callout-tip"><div class="callout-title">提示</div><p>在此输入提示内容</p></blockquote><p><br></p>`
      );
      return;
    } else if (action === "hr") {
      insertHtmlAtReaderSelection(`<hr><p><br></p>`);
      return;
    } else if (action === "codeblock") {
      insertHtmlAtReaderSelection(
        `<div class="code-block"><div class="code-header" contenteditable="false"><span class="code-lang">纯文本</span><button type="button" class="code-copy-btn">复制</button></div><pre class="code-pre"><code># 在此输入代码</code></pre></div><p><br></p>`
      );
      return;
    } else if (tableSize) {
      const [cStr, rStr] = tableSize.split("x");
      const cols = Math.max(2, parseInt(cStr, 10) || 3);
      const rows = Math.max(2, parseInt(rStr, 10) || 3);
      const ths = Array.from({ length: cols }, (_, i) => `<th>列${i + 1}</th>`).join("");
      const tds = Array.from({ length: cols }, () => `<td>内容</td>`).join("");
      const trs = Array.from({ length: rows - 1 }, () => `<tr>${tds}</tr>`).join("");
      insertHtmlAtReaderSelection(
        `<div class="table-wrap"><table><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table></div><p><br></p>`
      );
      return;
    }

    pushWyHistory(reader.innerHTML);
    handleWysiwygInput(false);
  }

  function wyFindNext() {
    const q = $("wy-find-input").value.trim();
    if (!q) return;
    runInDocFind(q);
    if (state.findMatches.length > 0) {
      stepFindMatch(1);
    } else {
      showToast("未找到匹配内容");
    }
  }

  function wyReplaceOne() {
    const q = $("wy-find-input").value;
    const rep = $("wy-replace-input").value;
    if (!q) return;
    if (!state.findMatches.length) {
      runInDocFind(q);
    }
    if (!state.findMatches.length) {
      showToast("未找到可替换的内容");
      return;
    }
    const reader = $("reader-content");
    pushWyHistory(reader.innerHTML);
    const mark = state.findMatches[Math.max(0, state.findIndex)];
    mark.replaceWith(document.createTextNode(rep));
    reader.normalize();
    clearFindHighlights();
    pushWyHistory(reader.innerHTML);
    handleWysiwygInput(false);
    runInDocFind(q);
  }

  function wyReplaceAll() {
    const q = $("wy-find-input").value;
    const rep = $("wy-replace-input").value;
    if (!q) return;
    runInDocFind(q);
    if (!state.findMatches.length) {
      showToast("未找到可替换的内容");
      return;
    }
    const reader = $("reader-content");
    pushWyHistory(reader.innerHTML);
    const count = state.findMatches.length;
    state.findMatches.forEach((m) => m.replaceWith(document.createTextNode(rep)));
    reader.normalize();
    state.findMatches = [];
    state.findIndex = -1;
    pushWyHistory(reader.innerHTML);
    handleWysiwygInput(false);
    showToast(`已替换 ${count} 处`);
  }

  function undoAction() {
    if (state.mode === "read") undoWy();
    else undoEdit();
  }

  function redoAction() {
    if (state.mode === "read") redoWy();
    else redoEdit();
  }

  function insertEditorSyntax({ insertPrefix, wrapMarker, wrapHtml, blockType, tableSize }) {
    const ta = $("md-editor");
    pushEditHistory(ta.value);
    const start = ta.selectionStart;
    const end = ta.selectionEnd;
    const val = ta.value;
    const selected = val.slice(start, end);

    if (insertPrefix) {
      const lineStart = val.lastIndexOf("\n", start - 1) + 1;
      ta.setRangeText(insertPrefix, lineStart, lineStart, "end");
    } else if (wrapMarker) {
      const inner = selected || "文本";
      const replacement = `${wrapMarker}${inner}${wrapMarker}`;
      ta.setRangeText(replacement, start, end, "select");
      if (!selected) {
        ta.setSelectionRange(start + wrapMarker.length, start + wrapMarker.length + inner.length);
      }
    } else if (wrapHtml) {
      const inner = selected || "文本";
      const openTag = `<${wrapHtml}>`;
      const closeTag = `</${wrapHtml}>`;
      ta.setRangeText(`${openTag}${inner}${closeTag}`, start, end, "select");
      if (!selected) {
        ta.setSelectionRange(start + openTag.length, start + openTag.length + inner.length);
      }
    } else if (blockType === "code") {
      ta.setRangeText("\n```python\n# 在此输入代码\n```\n", start, end, "end");
    } else if (blockType === "callout") {
      ta.setRangeText("\n> [!TIP]\n> 在此输入提示内容\n\n", start, end, "end");
    } else if (blockType === "hr") {
      ta.setRangeText("\n\n---\n\n", start, end, "end");
    } else if (blockType === "table" || tableSize) {
      const [colsStr, rowsStr] = (tableSize || "3x3").split("x");
      const cols = Math.max(2, parseInt(colsStr, 10) || 3);
      const rows = Math.max(2, parseInt(rowsStr, 10) || 3);
      const header = "| " + Array.from({ length: cols }, (_, i) => `列${i + 1}`).join(" | ") + " |";
      const sep = "| " + Array.from({ length: cols }, () => "---").join(" | ") + " |";
      const rowLine = "| " + Array.from({ length: cols }, () => "内容").join(" | ") + " |";
      const body = Array.from({ length: rows - 1 }, () => rowLine).join("\n");
      ta.setRangeText(`\n${header}\n${sep}\n${body}\n`, start, end, "end");
    }

    ta.focus();
    pushEditHistory(ta.value);
    handleEditorInput(false);
  }

  function clearSelectedFormatting() {
    const ta = $("md-editor");
    const start = ta.selectionStart;
    const end = ta.selectionEnd;
    if (start === end) {
      showToast("请先选中需要清除格式的文本");
      return;
    }
    pushEditHistory(ta.value);
    let sel = ta.value.slice(start, end);
    sel = sel
      .replace(/(\*\*|__|~~|\*|_)(.*?)\1/g, "$2")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/<\/?(?:u|mark|s|del|b|i|strong|em)>/gi, "");
    ta.setRangeText(sel, start, end, "select");
    ta.focus();
    pushEditHistory(ta.value);
    handleEditorInput(false);
  }

  function editorFindNext(backward = false) {
    const q = $("ed-find-input").value;
    if (!q) return;
    const ta = $("md-editor");
    const val = ta.value;
    const qLower = q.toLowerCase();
    const valLower = val.toLowerCase();
    let idx = -1;
    if (backward) {
      const from = Math.max(0, ta.selectionStart - 1);
      idx = valLower.lastIndexOf(qLower, from);
      if (idx === -1) idx = valLower.lastIndexOf(qLower);
    } else {
      const from = ta.selectionEnd;
      idx = valLower.indexOf(qLower, from);
      if (idx === -1) idx = valLower.indexOf(qLower);
    }
    if (idx === -1) {
      showToast("未找到匹配内容");
      return;
    }
    ta.focus();
    ta.setSelectionRange(idx, idx + q.length);
    updateEditorStatusBar();
  }

  function editorReplaceOne() {
    const q = $("ed-find-input").value;
    const rep = $("ed-replace-input").value;
    if (!q) return;
    const ta = $("md-editor");
    const selected = ta.value.slice(ta.selectionStart, ta.selectionEnd);
    if (selected.toLowerCase() !== q.toLowerCase()) {
      editorFindNext(false);
      return;
    }
    pushEditHistory(ta.value);
    ta.setRangeText(rep, ta.selectionStart, ta.selectionEnd, "end");
    pushEditHistory(ta.value);
    handleEditorInput(false);
    editorFindNext(false);
  }

  function editorReplaceAll() {
    const q = $("ed-find-input").value;
    const rep = $("ed-replace-input").value;
    if (!q) return;
    const ta = $("md-editor");
    const parts = ta.value.split(q);
    if (parts.length <= 1) {
      showToast("未找到可替换的内容");
      return;
    }
    pushEditHistory(ta.value);
    const count = parts.length - 1;
    ta.value = parts.join(rep);
    pushEditHistory(ta.value);
    handleEditorInput(false);
    showToast(`已替换 ${count} 处`);
  }

  // Document CRUD & Favorite
  async function toggleFavorite(path) {
    try {
      const res = await apiPost("/api/favorite", { path });
      ingestServerState(res.state);
      if (state.currentDoc && state.currentDoc.path === path) {
        state.currentDoc.is_favorite = res.is_favorite;
        const starBtn = $("btn-favorite-doc");
        starBtn.textContent = res.is_favorite ? "★" : "☆";
        starBtn.classList.toggle("starred", Boolean(res.is_favorite));
      }
      showToast(res.is_favorite ? "已添加到收藏" : "已取消收藏");
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function handleNewDoc() {
    const name = await showInputModal({
      title: "新建 Markdown 文档",
      label: "文档名称（自动补充 .md 后缀）",
      initialValue: "新建文档.md",
      confirmText: "创建",
    });
    if (!name) return;
    try {
      const res = await apiPost("/api/doc/create", { filename: name, folder_rel: "" });
      ingestServerState(res.state);
      state.currentDoc = res.doc;
      state.dirty = false;
      state.wysiwygDirty = false;
      updateDocumentView(res.doc);
      showToast(`已创建 ${res.doc.name}`);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function handleRenameDoc(doc) {
    const newName = await showInputModal({
      title: "重命名文档",
      label: "请输入新的文档名称",
      initialValue: doc.name,
      confirmText: "重命名",
    });
    if (!newName || newName === doc.name) return;
    try {
      const res = await apiPost("/api/doc/rename", { path: doc.path, new_name: newName });
      ingestServerState(res.state);
      if (state.currentDoc && state.currentDoc.path === doc.path) {
        state.currentDoc = res.doc;
        updateDocumentView(res.doc);
      }
      showToast(`已重命名为 ${res.doc.name}`);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function handleDeleteDoc(doc) {
    const ok = await showConfirmModal({
      title: "确认删除文档",
      message: `确定要将「${doc.name}」从磁盘中删除吗？此操作不可撤销。`,
      okText: "确认删除",
    });
    if (!ok) return;
    try {
      const res = await apiPost("/api/doc/delete", { path: doc.path });
      ingestServerState(res.state);
      if (state.currentDoc && state.currentDoc.path === doc.path) {
        state.currentDoc = null;
        state.dirty = false;
        if (state.docs.length > 0) {
          await openDoc(state.docs[0].path);
        } else {
          $("reader-content").innerHTML = "";
          $("empty-state").classList.remove("hidden");
          $("doc-breadcrumb").textContent = "文档库";
          $("doc-submeta").textContent = "暂无打开的文档";
          renderOutline([]);
          renderBlocks([]);
        }
      }
      showToast(`已删除 ${doc.name}`);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  // Workspace switching
  async function handleSwitchFolder() {
    let picked = null;
    if (state.isDesktop && hasPyWebViewApi()) {
      picked = await window.pywebview.api.pick_folder();
    } else {
      picked = await showInputModal({
        title: "切换文档库文件夹",
        label: "请输入本地文件夹完整路径",
        initialValue: state.workspaceDir,
        confirmText: "打开文件夹",
      });
    }
    if (!picked) return;
    try {
      const res = await apiPost("/api/workspace", { workspace_dir: picked });
      state.convertOutputDir = res.workspace_dir;
      ingestServerState(res);
      if (state.docs.length > 0) {
        await openDoc(state.docs[0].path);
      } else {
        state.currentDoc = null;
        $("reader-content").innerHTML = "";
        $("empty-state").classList.remove("hidden");
      }
      showToast("已切换文档库");
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function handleOpenSingleMd() {
    if (state.isDesktop && hasPyWebViewApi()) {
      const picked = await window.pywebview.api.pick_md_file();
      if (picked) await openDoc(picked);
      return;
    }
    const input = document.createElement("input");
    input.type = "file";
    input.accept = ".md,.markdown,.mdown,.mkd";
    input.onchange = async () => {
      const file = input.files && input.files[0];
      if (!file) return;
      const text = await file.text();
      try {
        const res = await apiPost("/api/doc/create", {
          filename: file.name,
          folder_rel: "",
          content: text,
        });
        ingestServerState(res.state);
        state.currentDoc = res.doc;
        updateDocumentView(res.doc);
        showToast(`已导入并打开 ${res.doc.name}`);
      } catch (err) {
        showToast(err.message, true);
      }
    };
    input.click();
  }

  // In-Doc Find (Ctrl+F)
  function clearFindHighlights() {
    const reader = $("reader-content");
    const marks = reader.querySelectorAll("mark.doc-find-match");
    marks.forEach((m) => {
      const textNode = document.createTextNode(m.textContent || "");
      m.replaceWith(textNode);
    });
    reader.normalize();
    state.findMatches = [];
    state.findIndex = -1;
    $("find-counter").textContent = "0 / 0";
  }

  function runInDocFind(query) {
    clearFindHighlights();
    const q = (query || "").trim();
    if (!q) return;
    const qLower = q.toLowerCase();
    const reader = $("reader-content");

    const walker = document.createTreeWalker(reader, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (!node.nodeValue || !node.nodeValue.trim()) return NodeFilter.FILTER_REJECT;
        const parent = node.parentElement;
        if (!parent || parent.closest("script, style, mark")) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      },
    });

    const textNodes = [];
    let curr;
    while ((curr = walker.nextNode())) {
      textNodes.push(curr);
    }

    const matches = [];
    for (const node of textNodes) {
      const text = node.nodeValue;
      const lower = text.toLowerCase();
      let idx = lower.indexOf(qLower);
      if (idx === -1) continue;

      const frag = document.createDocumentFragment();
      let lastIdx = 0;
      while (idx !== -1) {
        if (idx > lastIdx) {
          frag.appendChild(document.createTextNode(text.slice(lastIdx, idx)));
        }
        const mark = document.createElement("mark");
        mark.className = "doc-find-match";
        mark.textContent = text.slice(idx, idx + q.length);
        frag.appendChild(mark);
        matches.push(mark);

        lastIdx = idx + q.length;
        idx = lower.indexOf(qLower, lastIdx);
      }
      if (lastIdx < text.length) {
        frag.appendChild(document.createTextNode(text.slice(lastIdx)));
      }
      node.replaceWith(frag);
    }

    state.findMatches = matches;
    if (matches.length > 0) {
      stepFindMatch(0, true);
    } else {
      $("find-counter").textContent = "0 / 0";
    }
  }

  function stepFindMatch(delta, absolute = false) {
    const total = state.findMatches.length;
    if (!total) return;
    if (state.findIndex >= 0 && state.findMatches[state.findIndex]) {
      state.findMatches[state.findIndex].classList.remove("current");
    }
    state.findIndex = absolute
      ? 0
      : (state.findIndex + delta + total) % total;

    const current = state.findMatches[state.findIndex];
    current.classList.add("current");
    current.scrollIntoView({ behavior: "smooth", block: "center" });
    $("find-counter").textContent = `${state.findIndex + 1} / ${total}`;
  }

  function openFindBar(prefill = "") {
    if (state.mode === "source") setMode("split");
    $("find-bar").classList.remove("hidden");
    const input = $("find-input");
    if (prefill) input.value = prefill;
    input.focus();
    input.select();
    if (input.value) runInDocFind(input.value);
  }

  function closeFindBar() {
    $("find-bar").classList.add("hidden");
    clearFindHighlights();
  }

  // Global Search (Ctrl+K)
  let searchTimer = null;
  function openGlobalSearch() {
    openModal("search-modal");
    const input = $("global-search-input");
    setTimeout(() => {
      input.focus();
      input.select();
    }, 30);
  }

  async function runGlobalSearch(q) {
    const container = $("global-search-results");
    if (!q.trim()) {
      container.innerHTML = `<div class="search-hint">输入关键词搜索全库文档</div>`;
      return;
    }
    try {
      const res = await apiGet(`/api/search?q=${encodeURIComponent(q)}`);
      const results = res.results || [];
      container.innerHTML = "";
      if (!results.length) {
        container.innerHTML = `<div class="search-hint">未找到包含「${q.replace(/</g, "&lt;")}」的文档</div>`;
        return;
      }
      for (const r of results) {
        const card = document.createElement("div");
        card.className = "search-result-card";
        const title = document.createElement("div");
        title.className = "sr-title";
        title.textContent = r.name;

        const pathEl = document.createElement("div");
        pathEl.className = "sr-path";
        pathEl.textContent = r.rel_path;

        card.appendChild(title);
        card.appendChild(pathEl);

        for (const m of r.matches.slice(0, 3)) {
          const snip = document.createElement("div");
          snip.className = "sr-snippet";
          snip.textContent = `第 ${m.line} 行：${m.snippet}`;
          card.appendChild(snip);
        }

        card.addEventListener("click", async () => {
          closeModal("search-modal");
          await openDoc(r.path, q.trim());
        });
        container.appendChild(card);
      }
    } catch (err) {
      container.innerHTML = `<div class="search-hint">${err.message}</div>`;
    }
  }

  // Format Conversion Modal & Queue
  function openConvertModal() {
    state.convertOutputDir = state.convertOutputDir || state.workspaceDir;
    $("convert-output-dir").textContent = state.convertOutputDir;
    $("convert-results-wrap").classList.add("hidden");
    $("convert-results-list").innerHTML = "";
    renderConvertQueue();
    openModal("convert-modal");
  }

  function addPathsToQueue(paths) {
    for (const p of paths) {
      const name = p.split(/[\\/]/).pop();
      const ext = "." + (name.split(".").pop() || "").toLowerCase();
      if (!CONVERTIBLE_EXTS.includes(ext)) {
        showToast(`不支持的格式: ${name}`, true);
        continue;
      }
      if (!state.convertQueue.some((item) => item.kind === "path" && item.path === p)) {
        state.convertQueue.push({ kind: "path", name, path: p });
      }
    }
    renderConvertQueue();
  }

  function addFilesToQueue(fileList) {
    for (const file of fileList) {
      const ext = "." + (file.name.split(".").pop() || "").toLowerCase();
      if (!CONVERTIBLE_EXTS.includes(ext)) {
        showToast(`不支持的格式: ${file.name}`, true);
        continue;
      }
      state.convertQueue.push({ kind: "file", name: file.name, file });
    }
    renderConvertQueue();
  }

  function renderConvertQueue() {
    const wrap = $("convert-queue-wrap");
    const list = $("convert-queue-list");
    const count = $("convert-queue-count");
    const btn = $("btn-start-convert");

    count.textContent = String(state.convertQueue.length);
    wrap.classList.toggle("hidden", state.convertQueue.length === 0);
    btn.disabled = state.convertQueue.length === 0;
    list.innerHTML = "";

    state.convertQueue.forEach((item, idx) => {
      const li = document.createElement("li");
      const nameSpan = document.createElement("span");
      nameSpan.textContent = item.name;
      const rmBtn = document.createElement("button");
      rmBtn.type = "button";
      rmBtn.className = "doc-mini-btn danger";
      rmBtn.textContent = "移除";
      rmBtn.onclick = () => {
        state.convertQueue.splice(idx, 1);
        renderConvertQueue();
      };
      li.appendChild(nameSpan);
      li.appendChild(rmBtn);
      list.appendChild(li);
    });
  }

  function fileToBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const res = String(reader.result || "");
        const idx = res.indexOf(",");
        resolve(idx >= 0 ? res.slice(idx + 1) : res);
      };
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(file);
    });
  }

  async function executeConversion() {
    if (!state.convertQueue.length) return;
    const btn = $("btn-start-convert");
    btn.disabled = true;
    btn.textContent = "正在转换...";

    const smartHeadings = $("opt-smart-headings").checked;
    const autoOpen = $("opt-auto-open").checked;
    const outputDir = state.convertOutputDir || state.workspaceDir;

    const pathItems = state.convertQueue.filter((q) => q.kind === "path");
    const fileItems = state.convertQueue.filter((q) => q.kind === "file");

    const allResults = [];
    let latestState = null;

    try {
      if (pathItems.length > 0) {
        const res = await apiPost("/api/convert/paths", {
          paths: pathItems.map((i) => i.path),
          output_dir: outputDir,
          smart_headings: smartHeadings,
        });
        allResults.push(...(res.results || []));
        latestState = res.state;
      }

      if (fileItems.length > 0) {
        const encodedFiles = [];
        for (const item of fileItems) {
          encodedFiles.push({
            name: item.name,
            content_base64: await fileToBase64(item.file),
          });
        }
        const res = await apiPost("/api/convert/upload", {
          files: encodedFiles,
          output_dir: outputDir,
          smart_headings: smartHeadings,
        });
        allResults.push(...(res.results || []));
        latestState = res.state;
      }

      if (latestState) {
        ingestServerState(latestState);
      }

      state.convertQueue = [];
      renderConvertQueue();

      const resWrap = $("convert-results-wrap");
      const resList = $("convert-results-list");
      resWrap.classList.remove("hidden");
      resList.innerHTML = "";

      let firstOkPath = null;
      for (const r of allResults) {
        const li = document.createElement("li");
        const left = document.createElement("span");
        left.textContent = r.ok ? `✓ ${r.filename}` : `✕ ${r.filename}: ${r.error}`;
        left.className = r.ok ? "status-ok" : "status-err";
        li.appendChild(left);

        if (r.ok && r.output_path) {
          if (!firstOkPath) firstOkPath = r.output_path;
          const openBtn = document.createElement("button");
          openBtn.type = "button";
          openBtn.className = "btn-ghost-sm";
          openBtn.textContent = "打开文档";
          openBtn.onclick = async () => {
            closeModal("convert-modal");
            await openDoc(r.output_path);
          };
          li.appendChild(openBtn);
        }
        resList.appendChild(li);
      }

      if (firstOkPath && autoOpen) {
        closeModal("convert-modal");
        await openDoc(firstOkPath);
        showToast(`转换完成，共成功 ${allResults.filter((x) => x.ok).length} 个文件`);
      } else {
        showToast("格式转换任务完成");
      }
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.textContent = "开始转换为 Markdown";
      btn.disabled = state.convertQueue.length === 0;
    }
  }

  // Export HTML
  async function handleExportHtml() {
    if (!state.currentDoc) return;
    try {
      const res = await apiPost("/api/export/html", {
        title: state.currentDoc.stem || state.currentDoc.name,
        content: $("md-editor").value || state.currentDoc.content,
        doc_path: state.currentDoc.path,
      });
      const blob = new Blob([res.html], { type: "text/html;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${state.currentDoc.stem || "文档"}.html`;
      a.click();
      URL.revokeObjectURL(url);
      showToast("已导出独立 HTML");
    } catch (err) {
      showToast(err.message, true);
    }
  }

  const SHORTCUT_LABELS = {
    new_doc: "新建文档",
    open_doc: "打开本地文件",
    save: "保存文档",
    save_as: "另存为",
    undo: "撤销",
    redo: "重做",
    bold: "文字加粗",
    italic: "文字斜体",
    find_in_doc: "当前文档内查找",
    replace: "查找与替换",
    global_search: "全局全文搜索",
    export_html: "导出独立 HTML",
    open_convert: "打开格式转换",
    shortcuts_settings: "快捷键设置",
    toggle_sidebar: "显示/隐藏左侧列表",
  };

  function renderShortcutHints() {
    document.querySelectorAll(".menu-kbd[data-shortcut-key]").forEach((el) => {
      const k = el.getAttribute("data-shortcut-key");
      el.textContent = state.shortcuts[k] || "";
    });
  }

  function renderShortcutsModalList() {
    const list = $("shortcuts-list");
    if (!list) return;
    list.innerHTML = "";
    Object.entries(SHORTCUT_LABELS).forEach(([key, label]) => {
      const row = document.createElement("div");
      row.className = "shortcut-row";

      const nameEl = document.createElement("span");
      nameEl.className = "shortcut-name";
      nameEl.textContent = label;

      const btn = document.createElement("button");
      btn.type = "button";
      const isRec = state.recordingShortcutKey === key;
      btn.className = "shortcut-key-btn" + (isRec ? " recording" : "");
      btn.setAttribute("data-shortcut-edit", key);
      btn.textContent = isRec ? "按下新组合键..." : (state.shortcuts[key] || "未设置");
      btn.addEventListener("click", () => {
        state.recordingShortcutKey = isRec ? null : key;
        renderShortcutsModalList();
      });

      row.appendChild(nameEl);
      row.appendChild(btn);
      list.appendChild(row);
    });
  }

  function openShortcutsModal() {
    state.recordingShortcutKey = null;
    renderShortcutsModalList();
    openModal("shortcuts-modal");
  }

  function eventToShortcutString(e) {
    const rawKey = e.key;
    if (!rawKey || ["Control", "Shift", "Alt", "Meta"].includes(rawKey)) return "";
    const parts = [];
    if (e.ctrlKey || e.metaKey) parts.push("Ctrl");
    if (e.altKey) parts.push("Alt");
    if (e.shiftKey) parts.push("Shift");
    if (parts.length === 0) return "";

    let keyPart = rawKey.length === 1 ? rawKey.toUpperCase() : rawKey;
    if (keyPart === " ") keyPart = "Space";
    parts.push(keyPart);
    return parts.join("+");
  }

  function runAppCommand(cmdName) {
    switch (cmdName) {
      case "new_doc":
        handleNewDoc();
        break;
      case "open_doc":
        handleOpenSingleMd();
        break;
      case "switch_folder":
        handleSwitchFolder();
        break;
      case "save":
        if (state.currentDoc) saveCurrentDoc();
        break;
      case "save_as":
        handleSaveAs();
        break;
      case "rename_doc":
        if (state.currentDoc) {
          const docObj = state.docs.find((d) => d.path === state.currentDoc.path) || state.currentDoc;
          handleRenameDoc(docObj);
        }
        break;
      case "export_html":
        handleExportHtml();
        break;
      case "open_convert":
        openConvertModal();
        break;
      case "undo":
        undoAction();
        break;
      case "redo":
        redoAction();
        break;
      case "bold":
        if (state.mode === "read") execWysiwygCommand({ cmd: "bold" });
        else insertEditorSyntax({ wrapMarker: "**" });
        break;
      case "italic":
        if (state.mode === "read") execWysiwygCommand({ cmd: "italic" });
        else insertEditorSyntax({ wrapMarker: "*" });
        break;
      case "find_in_doc":
        openFindBar();
        break;
      case "replace":
        if (state.mode === "read") {
          $("wy-replace-bar").classList.remove("hidden");
          $("wy-find-input").focus();
        } else {
          $("ed-replace-bar").classList.remove("hidden");
          $("ed-find-input").focus();
        }
        break;
      case "global_search":
        openGlobalSearch();
        break;
      case "shortcuts_settings":
        openShortcutsModal();
        break;
      case "file_associations":
        openAssocModal();
        break;
      case "toggle_sidebar":
        updateUiPref({ sidebar_open: !state.ui.sidebar_open });
        break;
    }
  }

  let assocFormatsCache = [];

  function renderAssocList(data) {
    const list = $("assoc-list");
    if (!list) return;
    list.innerHTML = "";
    assocFormatsCache = data.formats || [];
    $("assoc-conflict-tip").classList.toggle("hidden", !data.has_user_choice_conflict);

    for (const item of assocFormatsCache) {
      const row = document.createElement("label");
      row.className = "assoc-row";

      const left = document.createElement("span");
      left.className = "assoc-row-left";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = Boolean(item.associated);
      cb.setAttribute("data-assoc-ext", item.ext);
      const txt = document.createElement("span");
      txt.textContent = item.label;
      left.appendChild(cb);
      left.appendChild(txt);

      const badge = document.createElement("span");
      if (item.user_choice_conflict) {
        badge.className = "assoc-badge warn";
        badge.textContent = "系统默认已锁定为其他程序";
      } else if (item.associated) {
        badge.className = "assoc-badge ok";
        badge.textContent = "已关联";
      } else {
        badge.className = "assoc-badge muted";
        badge.textContent = "未关联";
      }

      row.appendChild(left);
      row.appendChild(badge);
      list.appendChild(row);
    }
  }

  async function openAssocModal() {
    openModal("assoc-modal");
    const list = $("assoc-list");
    list.innerHTML = `<div class="outline-empty">正在读取系统文件关联状态...</div>`;
    try {
      const data = await apiGet("/api/associations");
      renderAssocList(data);
    } catch (err) {
      list.innerHTML = `<div class="outline-empty">${err.message}</div>`;
    }
  }

  async function saveAssociations() {
    const btn = $("btn-save-assoc");
    btn.disabled = true;
    btn.textContent = "正在保存...";
    try {
      const selected = Array.from(document.querySelectorAll('input[data-assoc-ext]:checked')).map((el) =>
        el.getAttribute("data-assoc-ext")
      );
      const data = await apiPost("/api/associations", { extensions: selected });
      renderAssocList(data);
      if (data.state) {
        ingestServerState(data.state);
      }
      if (data.has_user_choice_conflict) {
        showToast("已写入关联，请在系统「默认应用」中确认设为默认");
      } else {
        showToast("文件格式关联已更新");
        closeModal("assoc-modal");
      }
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "保存关联设置";
    }
  }

  // Resizable Panes
  function initResizer(resizerEl, cssVarName, minW, maxW, targetEl) {
    let dragging = false;
    resizerEl.addEventListener("mousedown", (e) => {
      e.preventDefault();
      dragging = true;
      resizerEl.classList.add("dragging");
      document.body.style.cursor = "col-resize";
    });
    window.addEventListener("mousemove", (e) => {
      if (!dragging) return;
      const rect = targetEl.getBoundingClientRect();
      const newW = Math.min(maxW, Math.max(minW, e.clientX - rect.left));
      document.documentElement.style.setProperty(cssVarName, `${newW}px`);
    });
    window.addEventListener("mouseup", () => {
      if (!dragging) return;
      dragging = false;
      resizerEl.classList.remove("dragging");
      document.body.style.cursor = "";
    });
  }

  // Global Drag & Drop
  function initDragAndDrop() {
    let dragDepth = 0;
    const overlay = $("drop-overlay");

    window.addEventListener("dragenter", (e) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types).includes("Files")) {
        dragDepth++;
        overlay.classList.remove("hidden");
      }
    });

    window.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) overlay.classList.add("hidden");
    });

    window.addEventListener("dragover", (e) => {
      e.preventDefault();
    });

    window.addEventListener("drop", async (e) => {
      e.preventDefault();
      dragDepth = 0;
      overlay.classList.add("hidden");
      const files = Array.from(e.dataTransfer?.files || []);
      if (!files.length) return;

      const mdFiles = files.filter((f) => MD_EXTS.some((ext) => f.name.toLowerCase().endsWith(ext)));
      const convFiles = files.filter((f) => CONVERTIBLE_EXTS.some((ext) => f.name.toLowerCase().endsWith(ext)));

      if (mdFiles.length > 0 && convFiles.length === 0) {
        const f = mdFiles[0];
        const text = await f.text();
        try {
          const res = await apiPost("/api/doc/create", {
            filename: f.name,
            folder_rel: "",
            content: text,
          });
          ingestServerState(res.state);
          state.currentDoc = res.doc;
          updateDocumentView(res.doc);
          showToast(`已导入并打开 ${res.doc.name}`);
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }

      if (convFiles.length > 0) {
        openConvertModal();
        addFilesToQueue(convFiles);
      }
    });

    // Modal dropzone
    const dz = $("convert-dropzone");
    dz.addEventListener("dragover", (e) => {
      e.preventDefault();
      e.stopPropagation();
      dz.classList.add("drag-over");
    });
    dz.addEventListener("dragleave", () => dz.classList.remove("drag-over"));
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      e.stopPropagation();
      dz.classList.remove("drag-over");
      const files = Array.from(e.dataTransfer?.files || []);
      if (files.length) addFilesToQueue(files);
    });
  }

  // Event Wiring
  function bindEvents() {
    // Quick nav
    document.querySelectorAll(".quick-nav-item[data-nav]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".quick-nav-item[data-nav]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.navFilter = btn.getAttribute("data-nav");
        renderDocList();
      });
    });

    $("btn-nav-convert").addEventListener("click", openConvertModal);
    $("btn-open-convert").addEventListener("click", openConvertModal);

    $("sidebar-filter-input").addEventListener("input", (e) => {
      state.sidebarQuery = e.target.value;
      renderDocList();
    });

    $("btn-open-global-search").addEventListener("click", openGlobalSearch);
    $("btn-new-doc").addEventListener("click", handleNewDoc);
    $("btn-switch-folder").addEventListener("click", handleSwitchFolder);
    $("btn-open-single-md").addEventListener("click", handleOpenSingleMd);
    $("btn-refresh-ws").addEventListener("click", async () => {
      const st = await apiGet("/api/state");
      ingestServerState(st);
      showToast("已刷新文档列表");
    });

    // Outline / Blocks pane
    $("btn-toggle-sidebar").addEventListener("click", () => {
      updateUiPref({ sidebar_open: !state.ui.sidebar_open });
    });
    $("btn-collapse-outline").addEventListener("click", () => {
      updateUiPref({ outline_open: false });
    });
    $("btn-restore-outline").addEventListener("click", () => {
      updateUiPref({ outline_open: true });
    });

    $("tab-outline").addEventListener("click", () => {
      state.outlineTab = "outline";
      $("tab-outline").classList.add("active");
      $("tab-blocks").classList.remove("active");
      $("outline-list").classList.remove("hidden");
      $("blocks-list").classList.add("hidden");
      $("blocks-filter-wrap").classList.add("hidden");
    });

    $("tab-blocks").addEventListener("click", () => {
      state.outlineTab = "blocks";
      $("tab-blocks").classList.add("active");
      $("tab-outline").classList.remove("active");
      $("blocks-list").classList.remove("hidden");
      $("outline-list").classList.add("hidden");
      $("blocks-filter-wrap").classList.remove("hidden");
      $("blocks-filter-input").focus();
    });

    $("blocks-filter-input").addEventListener("input", (e) => {
      state.blocksFilter = e.target.value;
      renderBlocks(state.currentDoc ? state.currentDoc.blocks : []);
    });

    $("reader-scroll").addEventListener("scroll", updateScrollSpy);

    // Topbar actions
    $("btn-favorite-doc").addEventListener("click", () => {
      if (state.currentDoc) toggleFavorite(state.currentDoc.path);
    });

    document.querySelectorAll(".mode-btn").forEach((btn) => {
      btn.addEventListener("click", () => setMode(btn.getAttribute("data-mode")));
    });

    $("btn-save-doc").addEventListener("click", saveCurrentDoc);

    // File Menu
    $("btn-file-menu").addEventListener("click", (e) => {
      e.stopPropagation();
      $("settings-popover").classList.add("hidden");
      $("file-menu-popover").classList.toggle("hidden");
    });
    document.addEventListener("click", (e) => {
      if (!e.target.closest("#file-menu-wrap")) {
        $("file-menu-popover").classList.add("hidden");
      }
    });
    document.querySelectorAll(".file-menu-item[data-cmd]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("file-menu-popover").classList.add("hidden");
        runAppCommand(btn.getAttribute("data-cmd"));
      });
    });

    // Reading Mode Direct WYSIWYG Editing
    const readerEl = $("reader-content");
    readerEl.addEventListener("input", () => handleWysiwygInput(true));

    $("wy-undo").addEventListener("click", undoWy);
    $("wy-redo").addEventListener("click", redoWy);

    document.querySelectorAll("#wysiwyg-toolbar .wy-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        execWysiwygCommand({
          blockTag: btn.getAttribute("data-wy-block"),
          cmd: btn.getAttribute("data-wy-cmd"),
          action: btn.getAttribute("data-wy-action"),
        });
      });
    });

    $("wy-table-menu-btn").addEventListener("click", (e) => {
      e.stopPropagation();
      $("wy-table-menu").classList.toggle("hidden");
    });
    document.querySelectorAll(".ed-drop-opt[data-wy-tbl]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("wy-table-menu").classList.add("hidden");
        execWysiwygCommand({ tableSize: btn.getAttribute("data-wy-tbl") });
      });
    });

    $("wy-link").addEventListener("click", () => {
      state.linkTargetMode = "read";
      const sel = window.getSelection()?.toString() || "";
      $("link-text-field").value = sel;
      $("link-url-field").value = "https://";
      openModal("link-modal");
      setTimeout(() => ($("link-text-field").value ? $("link-url-field") : $("link-text-field")).focus(), 30);
    });

    $("wy-image").addEventListener("click", () => {
      if (!state.currentDoc) return;
      state.imageTargetMode = "read";
      $("ed-image-file-input").click();
    });

    $("wy-date").addEventListener("click", () => {
      const now = new Date();
      const pad = (n) => String(n).padStart(2, "0");
      const stamp = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`;
      insertHtmlAtReaderSelection(stamp);
    });

    $("wy-toggle-replace").addEventListener("click", () => {
      const bar = $("wy-replace-bar");
      bar.classList.toggle("hidden");
      if (!bar.classList.contains("hidden")) $("wy-find-input").focus();
    });
    $("wy-replace-close").addEventListener("click", () => {
      $("wy-replace-bar").classList.add("hidden");
      clearFindHighlights();
    });
    $("wy-find-next").addEventListener("click", wyFindNext);
    $("wy-replace-one").addEventListener("click", wyReplaceOne);
    $("wy-replace-all").addEventListener("click", wyReplaceAll);

    // Editor
    const editor = $("md-editor");
    editor.addEventListener("input", () => handleEditorInput(true));
    editor.addEventListener("click", updateEditorStatusBar);
    editor.addEventListener("keyup", updateEditorStatusBar);
    editor.addEventListener("keydown", (e) => {
      if (e.key === "Tab") {
        e.preventDefault();
        pushEditHistory(editor.value);
        const start = editor.selectionStart;
        const end = editor.selectionEnd;
        const val = editor.value;
        if (start !== end || e.shiftKey) {
          const lineStart = val.lastIndexOf("\n", start - 1) + 1;
          const block = val.slice(lineStart, end);
          const updated = e.shiftKey
            ? block.replace(/^ {1,2}/gm, "")
            : block.replace(/^/gm, "  ");
          editor.setRangeText(updated, lineStart, end, "select");
        } else {
          editor.setRangeText("  ", start, end, "end");
        }
        pushEditHistory(editor.value);
        handleEditorInput(false);
      }
    });

    $("ed-undo").addEventListener("click", undoEdit);
    $("ed-redo").addEventListener("click", redoEdit);
    $("ed-clear-fmt").addEventListener("click", clearSelectedFormatting);

    document.querySelectorAll(".ed-tool[data-insert], .ed-tool[data-wrap], .ed-tool[data-wrap-html], .ed-tool[data-block]").forEach((btn) => {
      btn.addEventListener("click", () => {
        insertEditorSyntax({
          insertPrefix: btn.getAttribute("data-insert"),
          wrapMarker: btn.getAttribute("data-wrap"),
          wrapHtml: btn.getAttribute("data-wrap-html"),
          blockType: btn.getAttribute("data-block"),
        });
      });
    });

    // Table quick-insert dropdown
    $("ed-table-menu-btn").addEventListener("click", (e) => {
      e.stopPropagation();
      $("ed-table-menu").classList.toggle("hidden");
    });
    document.querySelectorAll(".ed-drop-opt[data-tbl]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("ed-table-menu").classList.add("hidden");
        insertEditorSyntax({ tableSize: btn.getAttribute("data-tbl") });
      });
    });
    document.addEventListener("click", (e) => {
      if (!e.target.closest(".ed-dropdown-wrap")) {
        $("ed-table-menu").classList.add("hidden");
        $("wy-table-menu").classList.add("hidden");
      }
    });

    // Insert link modal (shared between Reading WYSIWYG and Editor)
    $("ed-insert-link").addEventListener("click", () => {
      state.linkTargetMode = "editor";
      const sel = editor.value.slice(editor.selectionStart, editor.selectionEnd);
      $("link-text-field").value = sel || "";
      $("link-url-field").value = "https://";
      openModal("link-modal");
      setTimeout(() => ($("link-text-field").value ? $("link-url-field") : $("link-text-field")).focus(), 30);
    });
    $("link-modal-confirm").addEventListener("click", () => {
      const label = $("link-text-field").value.trim() || "链接文本";
      const url = $("link-url-field").value.trim() || "https://";
      closeModal("link-modal");
      if (state.linkTargetMode === "read") {
        const safeLabel = label.replace(/</g, "&lt;").replace(/>/g, "&gt;");
        const safeUrl = url.replace(/"/g, "&quot;");
        insertHtmlAtReaderSelection(`<a href="${safeUrl}" target="_blank" rel="noopener noreferrer">${safeLabel}</a>`);
      } else {
        pushEditHistory(editor.value);
        editor.setRangeText(`[${label}](${url})`, editor.selectionStart, editor.selectionEnd, "end");
        editor.focus();
        pushEditHistory(editor.value);
        handleEditorInput(false);
      }
    });

    // Insert local image (shared between Reading WYSIWYG and Editor)
    $("ed-insert-image").addEventListener("click", () => {
      if (!state.currentDoc) return;
      state.imageTargetMode = "editor";
      $("ed-image-file-input").click();
    });
    $("ed-image-file-input").addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      e.target.value = "";
      if (!file || !state.currentDoc) return;
      try {
        const b64 = await fileToBase64(file);
        const res = await apiPost("/api/doc/upload_image", {
          doc_path: state.currentDoc.path,
          filename: file.name,
          content_base64: b64,
        });
        if (state.imageTargetMode === "read") {
          const docDir = state.currentDoc.path.replace(/[\\/][^\\/]+$/, "");
          const absImg = `${docDir}/${res.rel_path}`.replace(/\//g, "\\");
          const imgSrc = `/api/asset?path=${encodeURIComponent(absImg)}`;
          insertHtmlAtReaderSelection(`<p><img src="${imgSrc}" alt="${file.name}" loading="lazy"></p>`);
        } else {
          pushEditHistory(editor.value);
          editor.setRangeText(`\n${res.markdown}\n`, editor.selectionStart, editor.selectionEnd, "end");
          editor.focus();
          pushEditHistory(editor.value);
          handleEditorInput(false);
        }
        showToast("图片已插入并保存到资源目录");
      } catch (err) {
        showToast(err.message, true);
      }
    });

    // Insert current date/time
    $("ed-insert-date").addEventListener("click", () => {
      const now = new Date();
      const pad = (n) => String(n).padStart(2, "0");
      const stamp = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`;
      pushEditHistory(editor.value);
      editor.setRangeText(stamp, editor.selectionStart, editor.selectionEnd, "end");
      editor.focus();
      pushEditHistory(editor.value);
      handleEditorInput(false);
    });

    // Editor Find & Replace bar
    $("ed-toggle-replace").addEventListener("click", () => {
      const bar = $("ed-replace-bar");
      bar.classList.toggle("hidden");
      if (!bar.classList.contains("hidden")) $("ed-find-input").focus();
    });
    $("ed-replace-close").addEventListener("click", () => $("ed-replace-bar").classList.add("hidden"));
    $("ed-find-next").addEventListener("click", () => editorFindNext(false));
    $("ed-find-prev").addEventListener("click", () => editorFindNext(true));
    $("ed-replace-one").addEventListener("click", editorReplaceOne);
    $("ed-replace-all").addEventListener("click", editorReplaceAll);

    // Settings popover
    $("btn-view-settings").addEventListener("click", (e) => {
      e.stopPropagation();
      $("settings-popover").classList.toggle("hidden");
    });

    document.addEventListener("click", (e) => {
      if (!e.target.closest(".settings-dropdown-wrap")) {
        $("settings-popover").classList.add("hidden");
      }
    });

    document.querySelectorAll(".seg-opt").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pref = btn.getAttribute("data-pref");
        const val = btn.getAttribute("data-val");
        updateUiPref({ [pref]: val });
      });
    });

    $("btn-open-shortcuts").addEventListener("click", () => {
      $("settings-popover").classList.add("hidden");
      openShortcutsModal();
    });

    $("btn-open-assoc").addEventListener("click", () => {
      $("settings-popover").classList.add("hidden");
      openAssocModal();
    });

    $("btn-assoc-select-md").addEventListener("click", () => {
      document.querySelectorAll("input[data-assoc-ext]").forEach((cb) => {
        const ext = cb.getAttribute("data-assoc-ext");
        cb.checked = [".md", ".markdown", ".mdown", ".mkd"].includes(ext);
      });
    });

    $("btn-save-assoc").addEventListener("click", saveAssociations);

    $("btn-open-default-apps").addEventListener("click", async () => {
      try {
        await apiPost("/api/open_default_apps", {});
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("btn-reset-shortcuts").addEventListener("click", async () => {
      try {
        const res = await apiPost("/api/shortcuts", { reset: true });
        state.shortcuts = { ...res.shortcuts };
        renderShortcutHints();
        renderShortcutsModalList();
        showToast("已恢复默认快捷键");
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("btn-export-html").addEventListener("click", () => {
      $("settings-popover").classList.add("hidden");
      handleExportHtml();
    });

    $("btn-reveal-file").addEventListener("click", async () => {
      $("settings-popover").classList.add("hidden");
      if (!state.currentDoc) return;
      if (state.isDesktop && hasPyWebViewApi()) {
        await window.pywebview.api.reveal_in_explorer(state.currentDoc.path);
      } else {
        await apiPost("/api/open_external", { path: state.currentDoc.path });
      }
    });

    // Find bar
    $("btn-find-in-doc").addEventListener("click", () => openFindBar());
    $("find-close").addEventListener("click", closeFindBar);
    $("find-input").addEventListener("input", (e) => runInDocFind(e.target.value));
    $("find-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        stepFindMatch(e.shiftKey ? -1 : 1);
      } else if (e.key === "Escape") {
        closeFindBar();
      }
    });
    $("find-next").addEventListener("click", () => stepFindMatch(1));
    $("find-prev").addEventListener("click", () => stepFindMatch(-1));

    // Global Search Modal
    $("global-search-input").addEventListener("input", (e) => {
      if (searchTimer) clearTimeout(searchTimer);
      const q = e.target.value;
      searchTimer = setTimeout(() => runGlobalSearch(q), 160);
    });

    // Convert Modal
    $("btn-pick-convert-files").addEventListener("click", async () => {
      if (state.isDesktop && hasPyWebViewApi()) {
        const paths = await window.pywebview.api.pick_files_to_convert();
        if (paths && paths.length) addPathsToQueue(paths);
      } else {
        $("convert-file-input").click();
      }
    });

    $("convert-file-input").addEventListener("change", (e) => {
      const files = Array.from(e.target.files || []);
      if (files.length) addFilesToQueue(files);
      e.target.value = "";
    });

    $("btn-change-output-dir").addEventListener("click", async () => {
      if (state.isDesktop && hasPyWebViewApi()) {
        const dir = await window.pywebview.api.pick_folder();
        if (dir) {
          state.convertOutputDir = dir;
          $("convert-output-dir").textContent = dir;
          $("convert-output-dir").title = dir;
        }
      }
    });

    $("btn-clear-queue").addEventListener("click", () => {
      state.convertQueue = [];
      renderConvertQueue();
    });

    $("btn-start-convert").addEventListener("click", executeConversion);

    // Close modals generically
    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
      btn.addEventListener("click", () => closeModal(btn.getAttribute("data-close-modal")));
    });

    $("lightbox").addEventListener("click", () => closeModal("lightbox"));

    // Dynamic Keyboard Shortcuts
    window.addEventListener("keydown", async (e) => {
      if (state.recordingShortcutKey) {
        e.preventDefault();
        e.stopPropagation();
        if (e.key === "Escape") {
          state.recordingShortcutKey = null;
          renderShortcutsModalList();
          return;
        }
        const combo = eventToShortcutString(e);
        if (!combo) return;
        const targetKey = state.recordingShortcutKey;
        state.recordingShortcutKey = null;
        try {
          const res = await apiPost("/api/shortcuts", { shortcuts: { [targetKey]: combo } });
          state.shortcuts = { ...res.shortcuts };
          renderShortcutHints();
          renderShortcutsModalList();
          showToast(`已设置快捷键: ${combo}`);
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }

      if (e.key === "Escape") {
        if (!$("find-bar").classList.contains("hidden")) closeFindBar();
        $("ed-replace-bar").classList.add("hidden");
        $("wy-replace-bar").classList.add("hidden");
        $("file-menu-popover").classList.add("hidden");
        closeModal("search-modal");
        closeModal("convert-modal");
        closeModal("link-modal");
        closeModal("shortcuts-modal");
        closeModal("assoc-modal");
        closeModal("lightbox");
        return;
      }

      const combo = eventToShortcutString(e);
      if (!combo) return;

      const activeTag = document.activeElement ? document.activeElement.tagName.toLowerCase() : "";
      const isPlainInput = activeTag === "input";

      // Match configured shortcuts
      for (const [actionKey, boundCombo] of Object.entries(state.shortcuts)) {
        if (boundCombo && boundCombo.toLowerCase() === combo.toLowerCase()) {
          if (isPlainInput && ["undo", "redo", "bold", "italic"].includes(actionKey)) {
            return;
          }
          e.preventDefault();
          runAppCommand(actionKey);
          return;
        }
      }
    });

    initResizer($("resizer-left"), "--sidebar-w", 190, 420, $("sidebar"));
    initResizer($("resizer-mid"), "--outline-w", 180, 380, $("outline-pane"));
    initDragAndDrop();
  }

  // Bootstrap
  async function bootstrap() {
    bindEvents();
    try {
      const st = await apiGet("/api/state");
      ingestServerState(st);

      let initialPath = null;
      if (st.initial_file) {
        initialPath = st.initial_file;
      } else if (st.recent_docs && st.recent_docs.length > 0) {
        const found = st.docs.find((d) => d.path === st.recent_docs[0].path);
        if (found) initialPath = found.path;
      }
      if (!initialPath && st.docs && st.docs.length > 0) {
        initialPath = st.docs[0].path;
      }

      if (initialPath) {
        await openDoc(initialPath);
      } else {
        $("empty-state").classList.remove("hidden");
      }
    } catch (err) {
      showToast(`初始化失败: ${err.message}`, true);
    }
  }

  window.__openCliFile = async (filePath) => {
    try {
      const st = await apiGet("/api/state");
      ingestServerState(st);
      await openDoc(filePath);
    } catch (err) {
      showToast(err.message, true);
    }
  };

  window.addEventListener("DOMContentLoaded", bootstrap);
})();
