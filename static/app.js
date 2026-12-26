(() => {
  const $ = (s) => document.querySelector(s);
  const form = $("#form"), qEl = $("#q"), photoEl = $("#photo");
  let data = null, photoFile = null;

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const money = (n) => "$" + Math.round(n).toLocaleString("en-US");

  function setStatus(html, isErr) {
    const s = $("#status");
    s.hidden = !html;
    s.className = "status" + (isErr ? " error" : "");
    s.innerHTML = html || "";
  }

  function setPhoto(file) {
    photoFile = file;
    const p = $("#preview");
    if (!file) { p.hidden = true; return; }
    $("#preview-img").src = URL.createObjectURL(file);
    $("#preview-text").textContent = "Searching with your photo" + (qEl.value.trim() ? " and “" + qEl.value.trim() + "”" : "");
    p.hidden = false;
  }

  async function shrink(file) {
    // Downscale big phone photos in the browser before upload.
    try {
      const bmp = await createImageBitmap(file);
      const m = Math.max(bmp.width, bmp.height);
      if (m <= 1024 && file.size < 1.5e6) return file;
      const sc = Math.min(1, 1024 / m);
      const c = document.createElement("canvas");
      c.width = Math.round(bmp.width * sc); c.height = Math.round(bmp.height * sc);
      c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
      return await new Promise((res) => c.toBlob((b) => res(b || file), "image/jpeg", 0.88));
    } catch { return file; }
  }

  async function search() {
    const q = qEl.value.trim();
    if (!q && !photoFile) { setStatus("Type a piece or add a photo.", true); return; }
    setStatus('<span class="loading"></span>' + (photoFile ? "Reading your photo and searching listings…" : "Searching listings…"));
    $("#results").innerHTML = ""; $("#elsewhere").hidden = true;
    let r;
    try {
      if (photoFile) {
        const fd = new FormData();
        fd.append("photo", await shrink(photoFile), "photo.jpg");
        if (q) fd.append("q", q);
        r = await fetch("/api/search/photo", { method: "POST", body: fd });
      } else {
        r = await fetch("/api/search?q=" + encodeURIComponent(q));
      }
      data = await r.json();
    } catch (e) {
      setStatus("Search failed. Please try again.", true); return;
    }
    if (data.error) { setStatus(esc(data.error), true); $("#controls").hidden = true; showLinks(data.links); return; }
    if (photoFile && data.photo) {
      $("#preview-text").textContent = "Photo looks like: " + data.photo.query + (q ? " · using “" + q + "”" : " · searching “" + data.query + "”");
    }
    render();
  }

  function fillSelect(sel, values) {
    const cur = sel.value;
    sel.innerHTML = '<option value="">All</option>' + values.map((v) => `<option>${esc(v)}</option>`).join("");
    if (values.includes(cur)) sel.value = cur;
  }

  function filtered() {
    const size = $("#f-size").value, cond = $("#f-cond").value, plat = $("#f-plat").value;
    const max = parseFloat($("#f-max").value);
    return data.results.filter((r) =>
      (!size || r.size === size) && (!cond || r.condition === cond) && (!plat || r.platform === plat) &&
      (!(max > 0) || r.price <= max));
  }

  function render() {
    if (!data) return;
    $("#controls").hidden = false;
    fillSelect($("#f-size"), data.sizes || []);
    fillSelect($("#f-cond"), data.conditions || []);
    fillSelect($("#f-plat"), [...new Set(data.results.map((r) => r.platform))].sort());
    const rows = filtered();
    const w = parseInt($("#blend").value, 10) / 100; // 0 = cheapest, 1 = best match/confidence
    const n = rows.length;
    const byPrice = [...rows].sort((a, b) => a.price - b.price);
    const byConf = [...rows].sort((a, b) => b.confidence - a.confidence || a.price - b.price);
    const pr = new Map(byPrice.map((r, i) => [r.id, n > 1 ? i / (n - 1) : 0]));
    const cr = new Map(byConf.map((r, i) => [r.id, n > 1 ? i / (n - 1) : 0]));
    const sorted = [...rows].sort((a, b) => {
      const sa = (1 - w) * pr.get(a.id) + w * cr.get(a.id);
      const sb = (1 - w) * pr.get(b.id) + w * cr.get(b.id);
      return sa - sb || a.price - b.price;
    });
    const src = Object.entries(data.sources || {}).map(([k, v]) =>
      v.ok ? `${esc(k)} ${v.count}` : `${esc(k)}: ${esc(v.note || "unavailable")}`).join(" · ");
    setStatus(`${data.count} listings for “${esc(data.query)}” · ${src} · ${data.elapsed}s`);
    $("#count").textContent = rows.length === data.count ? `${rows.length} shown` : `${rows.length} of ${data.count} shown`;
    $("#results").innerHTML = sorted.map((r, i) => card(r, i + 1)).join("");
    showLinks(data.links);
  }

  function card(r, i) {
    const img = r.thumb || r.image;
    const strong = (r.auth_score || 0) >= 0.85;
    return `<a class="card" href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">
      <div class="ph"><span class="rank">${i}</span>${img ? `<img loading="lazy" src="${esc(img)}" alt="" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'noimg',textContent:'No photo'}))">` : '<div class="noimg">No photo</div>'}</div>
      <div class="meta">
        <span class="plat">${esc(r.platform)}</span>
        <span class="title">${esc(r.title)}</span>
        <div class="row"><span class="price">${money(r.price)}${r.price_native ? `<small>${esc(r.price_native)}</small>` : ""}${r.duplicates > 1 ? `<small>×${r.duplicates} listings</small>` : ""}</span><span class="cond">${esc([r.size ? "Size " + r.size : "", r.condition || ""].filter(Boolean).join(" · "))}</span></div>
        <div class="scores"><span>Match ${Math.round((r.match || 0) * 100)}%</span><span>Confidence ${Math.round((r.confidence || 0) * 100)}%</span></div>
        <div class="bar"><i style="width:${Math.round((r.confidence || 0) * 100)}%"></i></div>
        ${r.auth_label ? `<span class="badge${strong ? " strong" : ""}" title="${esc(r.auth_why || "")}">${esc(r.auth_label)}</span>` : ""}
      </div></a>`;
  }

  function showLinks(links) {
    const el = $("#elsewhere");
    if (!links || !links.length) { el.hidden = true; return; }
    el.hidden = false;
    el.innerHTML = `<h2>Search elsewhere</h2><ul>${links.map((l) =>
      `<li><a href="${esc(l.url)}" target="_blank" rel="noopener noreferrer">${esc(l.platform)}</a> — ${esc(l.why)}</li>`).join("")}</ul>`;
  }

  form.addEventListener("submit", (e) => { e.preventDefault(); search(); });
  photoEl.addEventListener("change", () => { if (photoEl.files[0]) { setPhoto(photoEl.files[0]); search(); } });
  $("#clear-photo").addEventListener("click", () => { setPhoto(null); photoEl.value = ""; });
  ["f-size", "f-cond", "f-plat"].forEach((id) => $("#" + id).addEventListener("change", render));
  $("#f-max").addEventListener("input", render);
  $("#blend").addEventListener("input", render);

  let depth = 0;
  window.addEventListener("dragenter", (e) => { e.preventDefault(); depth++; document.body.classList.add("drag"); });
  window.addEventListener("dragleave", () => { if (--depth <= 0) { depth = 0; document.body.classList.remove("drag"); } });
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => {
    e.preventDefault(); depth = 0; document.body.classList.remove("drag");
    const f = e.dataTransfer.files && e.dataTransfer.files[0];
    if (f && f.type.startsWith("image/")) { setPhoto(f); search(); }
  });

  fetch("/api/sources").then((r) => r.json()).then((list) => {
    $("#sources").innerHTML = list.map((s) => `<li><span class="dot ${esc(s.status)}"></span><b>${esc(s.name)}</b> — ${esc(s.status === "live" ? "" : s.status + ". ")}${esc(s.why)}</li>`).join("");
  }).catch(() => {});

  const params = new URLSearchParams(location.search);
  if (params.get("q")) { qEl.value = params.get("q"); search(); }
})();
