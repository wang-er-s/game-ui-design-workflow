function escHtml(val) {
  return String(val ?? "").replace(/[&<>"']/g, ch => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[ch]));
}
function sanitizeCssColor(col, fallback) {
  const s = String(col || "").trim();
  if (/^(#[0-9a-fA-F]{3,8}|rgba?\(\s*[\d.,%\s]+\)|hsla?\(\s*[\d.,%\s]+\)|[a-zA-Z]{1,32})$/.test(s)) return s;
  return fallback;
}
function normSharedRef(ref) {
  if (!ref) return "";
  let s = String(ref).trim().split(/[\\/]/).pop();
  if (s.toLowerCase().endsWith(".png")) s = s.slice(0, -4);
  if (s.endsWith("@")) s = s.slice(0, -1);
  return s;
}
function layerShadowFilter(shadow) {
  if (!shadow || typeof shadow !== "object") return "";
  const ox = Number(shadow.offsetX ?? 0);
  const oy = Number(shadow.offsetY ?? 4);
  const bl = Math.max(0, Number(shadow.blur ?? 8));
  const col = sanitizeCssColor(shadow.color, "rgba(0,0,0,0.22)");
  return `drop-shadow(${ox}px ${oy}px ${bl}px ${col})`;
}
function sliceSummaryHtml(slice) {
  if (!slice || !slice.type) return "";
  const margins = Array.isArray(slice.margins)
    ? ` [${escHtml(slice.margins.join(","))}]`
    : (slice.margins_ratio
      ? ` ratio[${escHtml(Array.isArray(slice.margins_ratio) ? slice.margins_ratio.join(",") : String(slice.margins_ratio))}]`
      : "");
  return ` | <span class="k">Slice:</span> ${escHtml(slice.type)}${margins}`;
}
function hitTestLayers(layers, cbById, cx, cy) {
  for (let i = layers.length - 1; i >= 0; i--) {
    const l = layers[i];
    const cb = cbById.get(l.id);
    if (cb && !cb.checked) continue;
    if (cx >= l.x && cx <= l.x + l.width && cy >= l.y && cy <= l.y + l.height) return l.id;
  }
  return null;
}
function applySyncBboxTargets(targets, layer) {
  if (!layer) {
    for (const [box] of targets) box.style.display = "none";
    return;
  }
  const isShared = Boolean(layer.shared_ref);
  const anc = normalizeAnchorSpec(layer.anchor);
  const ancTag = anc ? ` · [${anc.preset}]` : "";
  const labelText = `${layer.id} (z${layer.zIndex ?? 0}) · ${Math.round(layer.width)}×${Math.round(layer.height)}${ancTag}` + (isShared ? ` · ${layer.shared_ref}` : "");
  const labelInside = layer.y < 36;
  for (const [box, lbl] of targets) {
    box.style.display = "block";
    box.style.left = layer.x + "px";
    box.style.top = layer.y + "px";
    box.style.width = layer.width + "px";
    box.style.height = layer.height + "px";
    box.classList.toggle("is-shared", isShared);
    box.classList.toggle("label-inside", labelInside);
    lbl.textContent = labelText;
  }
}

const ANCHOR_PRESET_MAP = {
  "top-left":      { min: [0, 1], max: [0, 1], pivot: [0.5, 0.5], short: "↖TL" },
  "top-center":    { min: [0.5, 1], max: [0.5, 1], pivot: [0.5, 0.5], short: "↑TC" },
  "top-right":     { min: [1, 1], max: [1, 1], pivot: [0.5, 0.5], short: "↗TR" },
  "middle-left":   { min: [0, 0.5], max: [0, 0.5], pivot: [0.5, 0.5], short: "←ML" },
  "center":        { min: [0.5, 0.5], max: [0.5, 0.5], pivot: [0.5, 0.5], short: "•C" },
  "middle-right":  { min: [1, 0.5], max: [1, 0.5], pivot: [0.5, 0.5], short: "→MR" },
  "bottom-left":   { min: [0, 0], max: [0, 0], pivot: [0.5, 0.5], short: "↙BL" },
  "bottom-center": { min: [0.5, 0], max: [0.5, 0], pivot: [0.5, 0.5], short: "↓BC" },
  "bottom-right":  { min: [1, 0], max: [1, 0], pivot: [0.5, 0.5], short: "↘BR" },
  "stretch-full":  { min: [0, 0], max: [1, 1], pivot: [0.5, 0.5], short: "⤢Full" },
  "stretch-top":   { min: [0, 1], max: [1, 1], pivot: [0.5, 1], short: "⇿Top" },
  "stretch-bottom":{ min: [0, 0], max: [1, 0], pivot: [0.5, 0], short: "⇿Btm" },
  "stretch-left":  { min: [0, 0], max: [0, 1], pivot: [0, 0.5], short: "↕L" },
  "stretch-right": { min: [1, 0], max: [1, 1], pivot: [1, 0.5], short: "↕R" },
};

function normalizeAnchorSpec(raw) {
  if (!raw) return { preset: "center", ...ANCHOR_PRESET_MAP["center"] };
  if (typeof raw === "string") {
    const key = raw.trim().toLowerCase();
    const hit = ANCHOR_PRESET_MAP[key] || ANCHOR_PRESET_MAP["center"];
    return { preset: ANCHOR_PRESET_MAP[key] ? key : "center", ...hit };
  }
  if (typeof raw === "object") {
    const key = String(raw.preset || "custom").trim().toLowerCase();
    const base = ANCHOR_PRESET_MAP[key] || ANCHOR_PRESET_MAP["center"];
    return {
      preset: raw.preset || "custom",
      min: Array.isArray(raw.min) ? raw.min : base.min,
      max: Array.isArray(raw.max) ? raw.max : base.max,
      pivot: Array.isArray(raw.pivot) ? raw.pivot : base.pivot,
      short: ANCHOR_PRESET_MAP[key] ? base.short : "✦Cst",
    };
  }
  return { preset: "center", ...ANCHOR_PRESET_MAP["center"] };
}

function buildUiHierarchyModel(groups, layers, texts, canvasW, canvasH) {
  const nodesById = new Map();
  const ordered = [];
  let seq = 0;

  for (const g of (groups || [])) {
    const node = {
      id: g.id, kind: "group", zIndex: g.zIndex ?? -1, order: seq++,
      parent: g.parent || null, anchor: normalizeAnchorSpec(g.anchor),
      x: Number(g.x ?? 0), y: Number(g.y ?? 0),
      width: Number(g.width ?? canvasW), height: Number(g.height ?? canvasH),
      raw: g, children: [],
    };
    nodesById.set(node.id, node);
    ordered.push(node);
  }

  for (const l of (layers || [])) {
    const node = {
      id: l.id, kind: "layer", zIndex: Number(l.zIndex ?? 0), order: seq++,
      parent: l.parent || null, anchor: normalizeAnchorSpec(l.anchor),
      x: Number(l.x ?? 0), y: Number(l.y ?? 0),
      width: Number(l.width ?? 0), height: Number(l.height ?? 0),
      previewSrc: l.previewSrc, file: l.file, shared_ref: l.shared_ref, slice: l.slice,
      raw: l, children: [],
    };
    nodesById.set(node.id, node);
    ordered.push(node);
  }

  (texts || []).forEach((t, idx) => {
    const fs = Number(t.fontSize || t.font_size || 24);
    const estW = Math.max(40, String(t.text || "").length * fs * 0.65);
    const estH = Math.max(24, fs * 1.4);
    const cx = Number(t.centerX ?? ((t.x ?? 0) + estW / 2));
    const cy = Number(t.centerY ?? ((t.y ?? 0) + estH / 2));
    const tid = t.id || ("txt_" + String(idx + 1).padStart(2, "0"));
    const node = {
      id: tid, kind: "text", zIndex: t.zIndex != null ? Number(t.zIndex) : 9000, order: seq++,
      parent: t.parent || null, anchor: normalizeAnchorSpec(t.anchor),
      x: Math.round(cx - estW / 2), y: Math.round(cy - estH / 2),
      width: Math.round(estW), height: Math.round(estH),
      text: t.text || "", fontSize: fs, color: t.color || t.fill || "#FFFFFF",
      raw: t, children: [],
    };
    nodesById.set(node.id, node);
    ordered.push(node);
  });

  const roots = [];
  for (const node of ordered) {
    const p = node.parent && nodesById.has(node.parent) && node.parent !== node.id ? nodesById.get(node.parent) : null;
    if (p) p.children.push(node);
    else roots.push(node);
  }
  const sortChildren = (arr) => {
    arr.sort((a, b) => (a.zIndex !== b.zIndex ? a.zIndex - b.zIndex : a.order - b.order));
    for (const item of arr) sortChildren(item.children);
  };
  sortChildren(roots);
  return { nodesById, roots, ordered, canvasRect: { x: 0, y: 0, width: canvasW, height: canvasH } };
}

function computeAnchoredSummary(node, model) {
  const p = node.parent && model.nodesById.has(node.parent) ? model.nodesById.get(node.parent) : null;
  const pr = p || model.canvasRect;
  const [ax0, ay0] = node.anchor.min;
  const [ax1, ay1] = node.anchor.max;
  const [pvx, pvy] = node.anchor.pivot;
  const cl = node.x - pr.x, cr = (node.x + node.width) - pr.x;
  const cb = (pr.y + pr.height) - (node.y + node.height), ct = (pr.y + pr.height) - node.y;
  const oMinX = cl - ax0 * pr.width, oMinY = cb - ay0 * pr.height;
  const oMaxX = cr - ax1 * pr.width, oMaxY = ct - ay1 * pr.height;
  const sdX = oMaxX - oMinX, sdY = oMaxY - oMinY;
  const anX = oMinX + sdX * pvx, anY = oMinY + sdY * pvy;
  return {
    parentRect: pr,
    parentLabel: p ? p.id : "Canvas(Root)",
    anchoredX: +anX.toFixed(2),
    anchoredY: +anY.toFixed(2),
    sizeDelta: [+sdX.toFixed(2), +sdY.toFixed(2)],
    offsetMin: [+oMinX.toFixed(2), +oMinY.toFixed(2)],
    offsetMax: [+oMaxX.toFixed(2), +oMaxY.toFixed(2)],
    isStretch: ax0 !== ax1 || ay0 !== ay1,
  };
}

function renderAnchorOverlay(stageEl, node, model) {
  let ov = stageEl.querySelector(".anchor-overlay");
  if (!ov) {
    ov = document.createElement("div");
    ov.className = "anchor-overlay";
    stageEl.appendChild(ov);
  }
  if (!node) {
    ov.style.display = "none";
    ov.innerHTML = "";
    return;
  }
  const info = computeAnchoredSummary(node, model);
  const pr = info.parentRect;
  const [ax0, ay0] = node.anchor.min;
  const [ax1, ay1] = node.anchor.max;
  const x0 = pr.x + ax0 * pr.width;
  const x1 = pr.x + ax1 * pr.width;
  const y0 = pr.y + (1 - ay1) * pr.height;
  const y1 = pr.y + (1 - ay0) * pr.height;
  ov.innerHTML = "";
  ov.style.display = "block";

  if (node.parent) {
    const pf = document.createElement("div");
    pf.className = "anchor-parent-frame";
    pf.style.left = pr.x + "px";
    pf.style.top = pr.y + "px";
    pf.style.width = pr.width + "px";
    pf.style.height = pr.height + "px";
    ov.appendChild(pf);
  }
  if (info.isStretch) {
    const st = document.createElement("div");
    st.className = "anchor-stretch";
    st.style.left = x0 + "px";
    st.style.top = y0 + "px";
    st.style.width = Math.max(4, x1 - x0) + "px";
    st.style.height = Math.max(4, y1 - y0) + "px";
    ov.appendChild(st);
  } else {
    const pin = document.createElement("div");
    pin.className = "anchor-pin";
    pin.style.left = x0 + "px";
    pin.style.top = y0 + "px";
    ov.appendChild(pin);
  }
  const lbl = document.createElement("div");
  lbl.className = "anchor-pin-label";
  lbl.style.left = ((x0 + x1) / 2) + "px";
  lbl.style.top = Math.max(18, y0) + "px";
  lbl.textContent = `⚓ ${node.anchor.preset} ← ${info.parentLabel}`;
  ov.appendChild(lbl);
}

function renderHierarchySidebar(opts) {
  const {
    container, model, treeMode, collapsedIds, imgById, textElById, cbById, rowById,
    focusedSharedRef, onHover, onSelect, onVisibilityChange, onToggleCollapse,
  } = opts;
  container.innerHTML = "";
  cbById.clear();
  rowById.clear();

  function setSubtreeChecked(node, checked) {
    const cb = cbById.get(node.id);
    if (cb) cb.checked = checked;
    const row = rowById.get(node.id);
    if (row) row.classList.toggle("hidden-layer", !checked);
    const img = imgById.get(node.id);
    if (img) img.style.display = checked ? "block" : "none";
    const tel = textElById && textElById.get(node.id);
    if (tel) tel.style.display = checked ? "" : "none";
    if (treeMode && node.children && node.children.length) {
      for (const ch of node.children) setSubtreeChecked(ch, checked);
    }
  }

  let firstMatched = null;
  let matchedCount = 0;

  function appendRow(node, depth) {
    const lr = normSharedRef(node.shared_ref);
    const isMatch = Boolean(focusedSharedRef && node.shared_ref && (lr === focusedSharedRef || lr.split("@")[0] === focusedSharedRef));
    if (isMatch) {
      matchedCount += 1;
      if (!firstMatched) firstMatched = node;
    }

    const row = document.createElement("div");
    row.className = "layer-item" + (node.shared_ref ? " is-shared" : "") + (isMatch ? " focused-shared" : "");
    row.dataset.id = node.id;
    row.dataset.search = `${node.id} ${node.file || ""} ${node.shared_ref || ""} ${node.text || ""} ${node.anchor.preset} ${node.parent || ""}`.toLowerCase();
    if (treeMode && depth > 0) row.style.paddingLeft = (8 + depth * 14) + "px";

    if (treeMode) {
      if (node.children.length > 0) {
        const tg = document.createElement("span");
        tg.className = "tree-toggle-btn";
        tg.textContent = collapsedIds.has(node.id) ? "▸" : "▾";
        tg.title = "展开 / 折叠子节点";
        tg.addEventListener("click", (e) => {
          e.stopPropagation();
          onToggleCollapse(node.id);
        });
        row.appendChild(tg);
      } else {
        const sp = document.createElement("span");
        sp.className = "tree-toggle-spacer";
        row.appendChild(sp);
      }
    }

    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = true;
    cb.addEventListener("click", (e) => e.stopPropagation());
    cb.addEventListener("change", () => {
      setSubtreeChecked(node, cb.checked);
      if (onVisibilityChange) onVisibilityChange();
    });
    row.appendChild(cb);
    cbById.set(node.id, cb);

    if (node.kind === "layer") {
      const thumb = document.createElement("div");
      thumb.className = "layer-thumb";
      const timg = document.createElement("img");
      timg.src = node.previewSrc;
      timg.alt = "";
      thumb.appendChild(timg);
      row.appendChild(thumb);
    } else {
      const kb = document.createElement("span");
      kb.className = "node-kind-badge " + (node.kind === "text" ? "kind-text" : "kind-group");
      kb.textContent = node.kind === "text" ? "T" : "G";
      row.appendChild(kb);
    }

    const nm = document.createElement("span");
    nm.className = "name";
    nm.textContent = node.kind === "text" ? `${node.id}: ${node.text}` : node.id;
    nm.title = node.file || node.text || node.id;
    row.appendChild(nm);

    const anc = document.createElement("span");
    anc.className = "anchor-badge";
    anc.textContent = node.anchor.short;
    anc.title = `anchor=${node.anchor.preset} min=[${node.anchor.min.join(",")}] max=[${node.anchor.max.join(",")}]`;
    row.appendChild(anc);

    if (node.shared_ref) {
      const badge = document.createElement("span");
      badge.className = "shared-tag";
      badge.textContent = "公共";
      badge.title = "shared_ref: " + node.shared_ref;
      row.appendChild(badge);
    }

    row.addEventListener("mouseenter", () => onHover(node.id));
    row.addEventListener("mouseleave", () => onHover(null));
    row.addEventListener("click", () => onSelect(node.id));
    container.appendChild(row);
    rowById.set(node.id, row);

    if (treeMode && !collapsedIds.has(node.id)) {
      for (const ch of node.children) appendRow(ch, depth + 1);
    }
  }

  if (treeMode) {
    for (const root of model.roots) appendRow(root, 0);
  } else {
    const flatLayers = model.ordered.filter(n => n.kind === "layer").sort((a, b) => b.zIndex - a.zIndex);
    for (const node of flatLayers) appendRow(node, 0);
  }
  return { firstMatched, matchedCount };
}

function mountTextNode(t, idx, bitmapFonts) {
  const el = document.createElement("div");
  el.className = "text-node";
  const tid = t.id || ("txt_" + String(idx + 1).padStart(2, "0"));
  const tz = (t.zIndex != null && Number.isFinite(Number(t.zIndex))) ? Number(t.zIndex) : 9000;
  el.style.zIndex = String(tz);
  const isCentered = (t.centerX != null && t.centerY != null);
  const px = isCentered ? t.centerX : (t.x ?? 0);
  const py = isCentered ? t.centerY : (t.y ?? 0);
  el.style.left = px + "px";
  el.style.top = py + "px";
  if (isCentered) {
    el.style.transform = "translate(-50%, -50%)";
  }
  const fontSize = Number(t.fontSize || t.font_size || 36);
  const text = String(t.text || "");
  const bf = (t.font && bitmapFonts && bitmapFonts[t.font]) ? bitmapFonts[t.font] : null;
  if (bf && bf.chars && bf.src) {
    const scale = fontSize / Math.max(1, Number(bf.lineHeight || 1));
    const ls = Number(t.letterSpacing || 0);
    const spaceCh = bf.chars["32"];
    const defaultSpace = spaceCh ? Number(spaceCh[6]) : (Number(bf.lineHeight || fontSize) * 0.45);
    const placements = [];
    let cursorX = 0;
    let minLeft = 0, minTop = 0, maxRight = 0, maxBottom = fontSize;
    for (let i = 0; i < text.length; i++) {
      const code = text.charCodeAt(i);
      const trail = (i < text.length - 1) ? ls : 0;
      if (code === 32 || !bf.chars[String(code)]) {
        cursorX += defaultSpace * scale + trail;
        if (cursorX > maxRight) maxRight = cursorX;
        continue;
      }
      const [gx, gy, gw, gh, xoff, yoff, xadv] = bf.chars[String(code)];
      if (gw > 0 && gh > 0) {
        const lx = cursorX + xoff * scale;
        const ty = yoff * scale;
        const sw = gw * scale;
        const sh = gh * scale;
        placements.push({ gx, gy, sw, sh, lx, ty });
        if (lx < minLeft) minLeft = lx;
        if (ty < minTop) minTop = ty;
        if (lx + sw > maxRight) maxRight = lx + sw;
        if (ty + sh > maxBottom) maxBottom = ty + sh;
      }
      cursorX += xadv * scale + trail;
      if (cursorX > maxRight) maxRight = cursorX;
    }
    el.style.display = "inline-block";
    el.style.width = Math.max(1, Math.ceil(maxRight - minLeft)) + "px";
    el.style.height = Math.max(1, Math.ceil(maxBottom - minTop)) + "px";
    const bgW = Number(bf.scaleW || 1) * scale;
    const bgH = Number(bf.scaleH || 1) * scale;
    for (const p of placements) {
      const span = document.createElement("span");
      span.className = "bmfont-glyph";
      span.style.position = "absolute";
      span.style.left = (p.lx - minLeft) + "px";
      span.style.top = (p.ty - minTop) + "px";
      span.style.width = p.sw + "px";
      span.style.height = p.sh + "px";
      span.style.backgroundImage = `url("${bf.src}")`;
      span.style.backgroundRepeat = "no-repeat";
      span.style.backgroundPosition = `${-p.gx * scale}px ${-p.gy * scale}px`;
      span.style.backgroundSize = `${bgW}px ${bgH}px`;
      el.appendChild(span);
    }
    return { tid, el };
  }
  el.textContent = text;
  el.style.fontSize = fontSize + "px";
  el.style.color = t.color || t.fill || "#FFFFFF";
  const sw = t.strokeWidth || t.stroke_width || 0;
  if (sw > 0) {
    el.style.webkitTextStroke = `${sw}px ${t.strokeColor || t.stroke_color || t.stroke || "#000000"}`;
    el.style.paintOrder = "stroke fill";
  }
  return { tid, el };
}