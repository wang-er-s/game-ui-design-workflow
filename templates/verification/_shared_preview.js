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
  const labelText = `${layer.id} (z${layer.zIndex}) · ${layer.width}×${layer.height}` + (isShared ? ` · ${layer.shared_ref}` : "");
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