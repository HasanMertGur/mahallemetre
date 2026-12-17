// Canlı/tünel ortamında göreceli yol (/api/...), yerel statik açılışta :8000 kullan
const API_BASE =
  window.location.protocol === "file:" ||
  ((window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost") &&
    window.location.port &&
    window.location.port !== "8000")
    ? "http://127.0.0.1:8000"
    : "";

// Leaflet Canvas renderer CSS var(...) çözemediği için renkler hex tutulur
const CATEGORY_META = {
  transit: {
    label: "Ulaşım",
    color: "#2563eb",
    how: "Metro/banliyö/vapur/otogar (3.0), tramvay (2.0) ve otobüs/dolmuş durağı (1.0) ağırlıklarıyla seçili ölçeğe (Türkiye/İl/İlçe) göre puanlanır.",
  },
  health: {
    label: "Sağlık",
    color: "#dc2626",
    how: "Hastane (5.0), aile sağlığı/poliklinik (2.5), diş merkezi (2.0), lab/fizik tedavi (1.2) ve eczane (0.9, tek başına en fazla 2.7 etki) ile puanlanır; hastane/ASM en üstte gösterilir.",
  },
  daily: {
    label: "Market & Alışveriş",
    color: "#d97706",
    how: "Semt pazarı (2.0), süpermarket (1.5), fırın/kasap/manav (1.1) ve bakkal/büfe (0.8) etkisine ek olarak tür çeşitliliği bonusuyla seçili ölçeğe göre puanlanır.",
  },
  green: {
    label: "Parklar & Yeşil Alan",
    color: "#15803d",
    how: "Parkların alan büyüklüğü (m²) ve koru/mesire niteliklerine göre seçili ölçeğin akıllı eşiğiyle puanlanır.",
  },
  sports: {
    label: "Spor & Oyun Alanları",
    color: "#0d9488",
    how: "Kapalı spor/fitness salonu/yüzme havuzu/stadyum (2.5) ile açık saha ve çocuk oyun alanlarının (1.0) toplam etkisinden seçili ölçeğe göre hesaplanır.",
  },
  education: {
    label: "Eğitim",
    color: "#7c3aed",
    how: "Okul, anaokulu/kreş ve üniversiteler (1.0) ile kurs/etüt/dil okullarının (0.7) yoğunluğundan seçili ölçeğin akıllı eşiğiyle puanlanır.",
  },
  social: {
    label: "Sosyal Yaşam",
    color: "#db2777",
    how: "Sinema/tiyatro/kütüphane/kültür merkezi/AVM/müze (2.0), kafe/restoran/pastane/kıraathane (1.0) ve tür çeşitliliği bonusuyla seçili ölçeğe göre puanlanır.",
  },
};

const DEFAULT_WEIGHTS = {
  transit: 5,
  health: 5,
  daily: 5,
  green: 5,
  sports: 5,
  education: 5,
  social: 5,
};

const ANITKABIR_LOC = {
  lat: 39.92505,
  lon: 32.83694,
  label: "Anıtkabir",
  blockRadiusM: 280,
};
const ANITKABIR_BLOCK_MSG = "Anıtkabir puanlamaya kapalıdır; lütfen başka bir konum seç.";

function distanceMetersApprox(lat1, lon1, lat2, lon2) {
  const cosLat = Math.max(0.3, Math.cos(((lat1 + lat2) * 0.5 * Math.PI) / 180));
  const dy = (lat2 - lat1) * 111320;
  const dx = (lon2 - lon1) * 111320 * cosLat;
  return Math.hypot(dx, dy);
}

function isAnitkabirCoords(lat, lon) {
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return false;
  return distanceMetersApprox(lat, lon, ANITKABIR_LOC.lat, ANITKABIR_LOC.lon) <= ANITKABIR_LOC.blockRadiusM;
}

function isAnitkabirText(text) {
  if (!text) return false;
  const norm = String(text)
    .replace(/[İIı]/g, "i")
    .replace(/[Şş]/g, "s")
    .replace(/[Ğğ]/g, "g")
    .replace(/[Üü]/g, "u")
    .replace(/[Öö]/g, "o")
    .replace(/[Çç]/g, "c")
    .toLowerCase();
  return /\banitkabir\b/i.test(norm);
}

const state = {
  lat: ANITKABIR_LOC.lat,
  lon: ANITKABIR_LOC.lon,
  label: ANITKABIR_LOC.label,
  isAnitkabirDefault: true,
  radius: 600,
  scaleScope: "turkey",
  province: "Ankara",
  weights: { ...DEFAULT_WEIGHTS },
  activeMapFilter: "all",
  mapMode: "explore", // "explore" = keşif modu, "pick" = konum seçme modu
  pendingPick: null,
  currentReport: null,
  customDestination: null,
  compareList: [],
  nominatimSessionCache: new Map(),
  reverseGeocodeCache: new Map(),
  reverseAddressDetailsCache: new Map(),
};

const WEIGHT_URL_KEYS = ["transit", "health", "daily", "green", "sports", "education", "social"];

let map = null;
let centerMarker = null;
let radiusCircle = null;
let pendingPickMarker = null;
let poiCanvasRenderer = null;
let poiLayerGroup = null;
let poiMarkerIndex = [];
let sliderDebounceTimer = null;
let scoreRequestSeq = 0;
let demographicsRequestSeq = 0;
let commuteRequestSeq = 0;
let compareRequestSeq = 0;
const reverseGeocodeInFlight = new Map();

function getScoreTier(score) {
  if (score >= 80) return { label: "Çok İyi", cls: "tier-high", color: "var(--score-high)" };
  if (score >= 60) return { label: "İyi", cls: "tier-high", color: "var(--score-high)" };
  if (score >= 40) return { label: "Orta", cls: "tier-mid", color: "var(--score-mid)" };
  return { label: "Zayıf", cls: "tier-low", color: "var(--score-low)" };
}

function escapeHtml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function isCoordinateLabel(label) {
  return typeof label === "string" && /^Seçilen Nokta\s*\(/.test(label);
}

async function resolveAddressDetails(lat, lon) {
  const cacheKey = `${lat.toFixed(5)},${lon.toFixed(5)}`;
  if (state.reverseAddressDetailsCache.has(cacheKey)) {
    return state.reverseAddressDetailsCache.get(cacheKey);
  }
  if (reverseGeocodeInFlight.has(cacheKey)) {
    return reverseGeocodeInFlight.get(cacheKey);
  }

  const fallbackLabel = `Seçilen Nokta (${lat.toFixed(4)}, ${lon.toFixed(4)})`;
  const fallbackDetails = {
    label: fallbackLabel,
    neighborhood: "",
    district: "",
    province: "",
  };

  const requestPromise = (async () => {
    try {
      const params = new URLSearchParams({
        format: "json",
        lat: String(lat),
        lon: String(lon),
        zoom: "18",
        addressdetails: "1",
      });

      const res = await fetch(`https://nominatim.openstreetmap.org/reverse?${params.toString()}`, {
        headers: {
          Accept: "application/json",
          "Accept-Language": "tr",
        },
      });
      if (!res.ok) return fallbackDetails;

      const data = await res.json();
      const addr = data.address || {};
      const cityDistrict = addr.city_district || "";
      const isCityDistMahalle = /(?:Mahallesi|Mah\.?|Köyü)$/i.test(cityDistrict);
      const mahalle =
        addr.neighbourhood ||
        addr.suburb ||
        addr.quarter ||
        addr.village ||
        (isCityDistMahalle ? cityDistrict : "") ||
        "";
      const sokak = addr.road || addr.pedestrian || addr.residential || addr.footway || "";
      const ilRaw = addr.province || addr.state || "";
      const rawCity = addr.city || "";
      const ilFallbackDistrict =
        !addr.town && !addr.county && (!cityDistrict || isCityDistMahalle) && rawCity && rawCity !== ilRaw
          ? rawCity
          : "";
      const ilce =
        addr.town ||
        addr.county ||
        (!isCityDistMahalle ? cityDistrict : "") ||
        addr.district ||
        addr.municipality ||
        ilFallbackDistrict ||
        "";
      const il = ilRaw || rawCity;

      let formatted = "";
      if (mahalle && sokak) {
        const mahalleShort = mahalle.replace(/\s+Mahallesi$/i, " Mah.");
        formatted = `${mahalleShort}, ${sokak}`;
      } else if (mahalle || sokak) {
        formatted = mahalle || sokak;
      } else if (data.display_name) {
        formatted = data.display_name.split(",").slice(0, 2).join(", ").trim();
      }

      const details = {
        label: formatted || fallbackLabel,
        neighborhood: mahalle,
        district: ilce,
        province: il,
      };
      state.reverseAddressDetailsCache.set(cacheKey, details);
      state.reverseGeocodeCache.set(cacheKey, details.label);
      return details;
    } catch (err) {
      console.warn("Ters geocode çözümlenemedi:", err);
      return fallbackDetails;
    }
  })().finally(() => {
    reverseGeocodeInFlight.delete(cacheKey);
  });

  reverseGeocodeInFlight.set(cacheKey, requestPromise);
  return requestPromise;
}

async function resolveReadableAddress(lat, lon) {
  const details = await resolveAddressDetails(lat, lon);
  return details.label;
}

function updateResolvedLabel(lat, lon, newLabel) {
  if (!newLabel || isCoordinateLabel(newLabel)) return;

  if (Math.abs(state.lat - lat) < 0.0001 && Math.abs(state.lon - lon) < 0.0001) {
    state.label = newLabel;
    syncUrlWithState();
    const labelEl = document.getElementById("report-label");
    if (labelEl) labelEl.textContent = newLabel;
    if (state.currentReport) state.currentReport.label = newLabel;
    if (centerMarker && state.currentReport) {
      centerMarker.setPopupContent(
        `<strong>${escapeHtml(newLabel)}</strong><br/>Genel Puan: ${state.currentReport.overall_score}/100`
      );
    }
  }

  let changed = false;
  state.compareList.forEach((item) => {
    if (Math.abs(item.lat - lat) < 0.0001 && Math.abs(item.lon - lon) < 0.0001 && item.label !== newLabel) {
      item.label = newLabel;
      changed = true;
    }
  });

  if (changed) {
    saveCompareList();
    renderComparePills();
    if (!document.getElementById("view-compare").hidden && state.compareList.length >= 2) {
      fetchAndRenderComparison();
    }
  }
}

function initMap() {
  map = L.map("map", {
    center: [state.lat, state.lon],
    zoom: state.isAnitkabirDefault ? 16 : state.radius >= 1000 ? 14 : 15,
    zoomControl: true,
  });

  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> katkıcıları',
    maxZoom: 19,
  }).addTo(map);

  poiCanvasRenderer = L.canvas({ padding: 0.5, tolerance: 4 });
  poiLayerGroup = L.layerGroup().addTo(map);

  map.on("click", (e) => {
    if (state.mapMode !== "pick") return;

    const clickedLat = Number(e.latlng.lat.toFixed(5));
    const clickedLon = Number(e.latlng.lng.toFixed(5));
    showPickConfirmation(clickedLat, clickedLon);
  });

  map.on("move zoom", positionPickConfirmBar);
}

function positionPickConfirmBar() {
  if (!map || !state.pendingPick) return;
  const bar = document.getElementById("pick-confirm-bar");
  const pane = map.getContainer();
  if (!bar || !pane || bar.hidden) return;

  const pt = map.latLngToContainerPoint([state.pendingPick.lat, state.pendingPick.lon]);
  const padX = Math.min(152, Math.floor((bar.offsetWidth || 272) / 2) + 10);
  const maxX = Math.max(padX, pane.clientWidth - padX);
  const clampedX = Math.min(Math.max(pt.x, padX), maxX);

  const flipBelow = pt.y < 180;
  const minY = flipBelow ? 28 : 128;
  const maxY = flipBelow ? Math.max(minY, pane.clientHeight - 136) : Math.max(minY, pane.clientHeight - 40);
  const clampedY = Math.min(Math.max(pt.y, minY), maxY);
  bar.classList.toggle("flipped-below", flipBelow);
  bar.style.left = `${Math.round(clampedX)}px`;
  bar.style.top = `${Math.round(clampedY)}px`;
}

function clearPendingPick() {
  if (pendingPickMarker && map) {
    map.removeLayer(pendingPickMarker);
  }
  pendingPickMarker = null;
  state.pendingPick = null;

  const bar = document.getElementById("pick-confirm-bar");
  if (bar) bar.hidden = true;
}

function showPickConfirmation(lat, lon) {
  if (!map) return;
  clearPendingPick();

  const addrEl = document.getElementById("pick-confirm-address");
  const subEl = document.getElementById("pick-confirm-sub");
  const confirmBtn = document.getElementById("btn-pick-confirm");
  const cancelBtn = document.getElementById("btn-pick-cancel");
  const bar = document.getElementById("pick-confirm-bar");

  if (isAnitkabirCoords(lat, lon)) {
    state.pendingPick = { lat, lon, label: ANITKABIR_LOC.label, blocked: true };
    pendingPickMarker = L.circleMarker([lat, lon], {
      radius: 8,
      color: "#ffffff",
      weight: 2.5,
      fillColor: "#c84b31",
      fillOpacity: 1,
      interactive: false,
    }).addTo(map);
    if (addrEl) addrEl.textContent = "Anıtkabir";
    if (subEl) subEl.textContent = "Anıtkabir puanlamaya kapalıdır; haritada başka bir nokta seçebilirsin.";
    if (confirmBtn) confirmBtn.hidden = true;
    if (cancelBtn) cancelBtn.textContent = "Tamam";
    bar.hidden = false;
    positionPickConfirmBar();
    return;
  }

  if (subEl) subEl.textContent = "Onaylarsanız mevcut analiz bu nokta için yenilenecektir.";
  if (confirmBtn) confirmBtn.hidden = false;
  if (cancelBtn) cancelBtn.textContent = "Vazgeç";

  const initialLabel = `Seçilen Nokta (${lat.toFixed(4)}, ${lon.toFixed(4)})`;
  state.pendingPick = { lat, lon, label: initialLabel };

  pendingPickMarker = L.circleMarker([lat, lon], {
    radius: 8,
    color: "#ffffff",
    weight: 2.5,
    fillColor: "#b42318",
    fillOpacity: 1,
    interactive: false,
  }).addTo(map);

  addrEl.textContent = `${lat.toFixed(4)}, ${lon.toFixed(4)} · Adres çözümleniyor...`;
  bar.hidden = false;
  positionPickConfirmBar();

  resolveReadableAddress(lat, lon).then((readable) => {
    if (
      state.pendingPick &&
      Math.abs(state.pendingPick.lat - lat) < 0.00001 &&
      Math.abs(state.pendingPick.lon - lon) < 0.00001
    ) {
      state.pendingPick.label = readable;
      addrEl.textContent = readable;
      positionPickConfirmBar();
    }
  });
}

function setMapMode(mode) {
  state.mapMode = mode;
  clearPendingPick();
  if (map) map.closePopup();

  const exploreBtn = document.getElementById("btn-mode-explore");
  const pickBtn = document.getElementById("btn-mode-pick");
  const instructionEl = document.getElementById("map-instruction-text");
  const mapEl = document.getElementById("map");

  const isPick = mode === "pick";
  exploreBtn.classList.toggle("active", !isPick);
  pickBtn.classList.toggle("active", isPick);
  mapEl.classList.toggle("pick-mode", isPick);

  instructionEl.textContent = isPick
    ? "Seçim modu — analiz etmek istediğiniz noktaya haritada tıklayın"
    : "Gezinme modu — haritayı kaydırabilir, noktalara tıklayarak detayları görebilirsiniz";
}

function initMapModeSwitch() {
  document.getElementById("btn-mode-explore").addEventListener("click", () => setMapMode("explore"));
  document.getElementById("btn-mode-pick").addEventListener("click", () => setMapMode("pick"));

  document.getElementById("btn-pick-cancel").addEventListener("click", () => {
    clearPendingPick();
  });

  document.getElementById("btn-pick-confirm").addEventListener("click", async () => {
    if (!state.pendingPick || state.pendingPick.blocked || isAnitkabirCoords(state.pendingPick.lat, state.pendingPick.lon)) {
      return;
    }
    const picked = { ...state.pendingPick };
    clearPendingPick();
    setMapMode("explore");

    await selectLocation(picked.lat, picked.lon, picked.label, false);
    if (isCoordinateLabel(picked.label)) {
      const readable = await resolveReadableAddress(picked.lat, picked.lon);
      updateResolvedLabel(picked.lat, picked.lon, readable);
    }
  });
}

function renderMapMarkers() {
  if (!map || !state.currentReport) return;

  if (centerMarker) map.removeLayer(centerMarker);
  if (radiusCircle) map.removeLayer(radiusCircle);
  poiLayerGroup.clearLayers();
  poiMarkerIndex = [];

  const centerLatLng = [state.lat, state.lon];

  radiusCircle = L.circle(centerLatLng, {
    radius: state.radius,
    color: "#c84b31",
    weight: 1.5,
    opacity: 0.8,
    fillColor: "#c84b31",
    fillOpacity: 0.08,
    interactive: false,
  }).addTo(map);

  centerMarker = L.circleMarker(centerLatLng, {
    radius: 8,
    color: "#ffffff",
    weight: 2.5,
    fillColor: "#16181c",
    fillOpacity: 1,
    interactive: true,
  })
    .bindPopup(`<strong>${escapeHtml(state.label)}</strong><br/>Genel Puan: ${state.currentReport.overall_score}/100`)
    .addTo(map);

  const pois = state.currentReport.map_pois || [];
  pois.forEach((poi) => {
    if (state.activeMapFilter !== "all" && poi.category !== state.activeMapFilter) {
      return;
    }

    const meta = CATEGORY_META[poi.category] || { label: poi.category, color: "#5c646d" };
    const marker = L.circleMarker([poi.lat, poi.lon], {
      renderer: poiCanvasRenderer,
      radius: 5.5,
      color: "#ffffff",
      weight: 1.2,
      fillColor: meta.color,
      fillOpacity: 0.9,
      interactive: true,
    });

    marker.bindPopup(
      `<strong>${escapeHtml(poi.name)}</strong><br/>` +
        `<span style="color:${meta.color};font-weight:600">${escapeHtml(meta.label)}</span> · ${poi.distance_m} m`
    );

    marker.addTo(poiLayerGroup);
    poiMarkerIndex.push({ poi, marker });
  });
}

function renderMapFilterBar() {
  const bar = document.getElementById("map-filter-bar");
  const counts = {};
  if (state.currentReport && state.currentReport.categories) {
    Object.entries(state.currentReport.categories).forEach(([k, v]) => {
      counts[k] = v.count;
    });
  }

  const buttons = [
    { key: "all", label: "Tümü", color: null },
    ...Object.entries(CATEGORY_META).map(([key, meta]) => ({
      key,
      label: meta.label,
      color: meta.color,
      count: counts[key] ?? 0,
    })),
  ];

  bar.innerHTML = buttons
    .map((b) => {
      const isActive = state.activeMapFilter === b.key ? "active" : "";
      const dot = b.color ? `<span class="cat-dot" style="background:${b.color}"></span>` : "";
      const countText = typeof b.count === "number" ? ` (${b.count})` : "";
      return `<button type="button" class="filter-pill ${isActive}" data-filter="${b.key}">${dot}${escapeHtml(b.label)}${countText}</button>`;
    })
    .join("");

  bar.querySelectorAll(".filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activeMapFilter = btn.dataset.filter;
      renderMapFilterBar();
      renderMapMarkers();
    });
  });
}

function loadStateFromUrl() {
  try {
    const params = new URLSearchParams(window.location.search);
    const lat = Number(params.get("lat"));
    const lon = Number(params.get("lon"));
    if (
      params.has("lat") &&
      params.has("lon") &&
      Number.isFinite(lat) &&
      Number.isFinite(lon) &&
      lat >= -90 &&
      lat <= 90 &&
      lon >= -180 &&
      lon <= 180
    ) {
      const lbl = (params.get("label") || "").trim();
      if (!isAnitkabirCoords(lat, lon) && !isAnitkabirText(lbl)) {
        state.lat = lat;
        state.lon = lon;
        state.label = lbl ? lbl.slice(0, 120) : `Seçilen Nokta (${lat.toFixed(4)}, ${lon.toFixed(4)})`;
        state.isAnitkabirDefault = false;
      }
    }

    const r = Number(params.get("r"));
    if ([400, 600, 1000].includes(r)) {
      state.radius = r;
    }

    const sc = (params.get("scope") || "").trim();
    if (["turkey", "province", "district"].includes(sc)) {
      state.scaleScope = sc;
    }

    const wRaw = params.get("w");
    if (wRaw) {
      const parts = wRaw.split(",").map((x) => Number(x));
      if (parts.length === WEIGHT_URL_KEYS.length && parts.every((v) => Number.isFinite(v))) {
        WEIGHT_URL_KEYS.forEach((key, idx) => {
          state.weights[key] = Math.min(10, Math.max(1, Math.round(parts[idx])));
        });
      }
    }
  } catch (err) {
    console.warn("URL parametreleri okunamadı:", err);
  }
}

function buildShareUrl() {
  const url = new URL(window.location.href);
  url.search = "";
  url.searchParams.set("lat", state.lat.toFixed(5));
  url.searchParams.set("lon", state.lon.toFixed(5));
  url.searchParams.set("r", String(state.radius));
  url.searchParams.set("label", state.label);

  const weightsArr = WEIGHT_URL_KEYS.map((k) => state.weights[k]);
  const isDefault = weightsArr.every((v) => v === 5);
  if (!isDefault) {
    url.searchParams.set("w", weightsArr.join(","));
  }
  if (state.scaleScope && state.scaleScope !== "turkey") {
    url.searchParams.set("scope", state.scaleScope);
  }
  return url.toString();
}

function syncUrlWithState() {
  if (state.isAnitkabirDefault) return;
  try {
    const shareUrl = buildShareUrl();
    window.history.replaceState(null, "", shareUrl);
  } catch (err) {
    console.warn("URL güncellenemedi:", err);
  }
}

function initShareButton() {
  const shareBtn = document.getElementById("btn-share-link");
  const shareText = document.getElementById("btn-share-link-text");
  if (!shareBtn) return;

  let resetTimer = null;
  shareBtn.addEventListener("click", async () => {
    const url = buildShareUrl();
    let copied = false;
    try {
      await navigator.clipboard.writeText(url);
      copied = true;
    } catch {
      const ta = document.createElement("textarea");
      ta.value = url;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      try {
        ta.select();
        copied = document.execCommand("copy");
      } finally {
        document.body.removeChild(ta);
      }
    }

    if (copied) {
      shareBtn.classList.add("copied");
      if (shareText) shareText.textContent = "Kopyalandı ✓";
      clearTimeout(resetTimer);
      resetTimer = setTimeout(() => {
        shareBtn.classList.remove("copied");
        if (shareText) shareText.textContent = "Paylaş";
      }, 1800);
    }
  });
}

function initPdfDownloadButton() {
  const pdfBtn = document.getElementById("btn-download-pdf");
  const pdfText = document.getElementById("btn-download-pdf-text");
  if (!pdfBtn) return;

  let resetTimer = null;
  pdfBtn.addEventListener("click", async () => {
    if (state.isAnitkabirDefault) return;
    pdfBtn.disabled = true;
    if (pdfText) pdfText.textContent = "Hazırlanıyor...";

    try {
      const details = await resolveAddressDetails(state.lat, state.lon);
      const payload = {
        lat: state.lat,
        lon: state.lon,
        radius_meters: state.radius,
        weights: state.weights,
        scale_scope: state.scaleScope,
        label: state.label,
        neighborhood: details.neighborhood || null,
        district: details.district || null,
        province: details.province || null,
      };
      if (state.customDestination) {
        payload.dest_lat = state.customDestination.lat;
        payload.dest_lon = state.customDestination.lon;
        payload.dest_label = state.customDestination.label;
      }

      const res = await fetch(`${API_BASE}/api/report/pdf`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);

      const disposition = res.headers.get("Content-Disposition") || "";
      const match = disposition.match(/filename="([^"]+)"/i);
      const filename = match ? match[1] : "mahallemetre-rapor.pdf";

      const blob = await res.blob();
      const blobUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      setTimeout(() => URL.revokeObjectURL(blobUrl), 1500);

      if (pdfText) pdfText.textContent = "İndirildi ✓";
      clearTimeout(resetTimer);
      resetTimer = setTimeout(() => {
        if (pdfText) pdfText.textContent = "PDF Rapor";
      }, 1800);
    } catch (err) {
      console.error("PDF indirilemedi:", err);
      if (pdfText) pdfText.textContent = "Hata";
      clearTimeout(resetTimer);
      resetTimer = setTimeout(() => {
        if (pdfText) pdfText.textContent = "PDF Rapor";
      }, 2000);
    } finally {
      pdfBtn.disabled = false;
    }
  });
}

function setAnitkabirUiMode(active) {
  const summaryCard = document.querySelector(".summary-card");
  if (summaryCard) summaryCard.classList.toggle("anitkabir-mode", active);

  const toggleHidden = (el, hide) => {
    if (el) el.hidden = hide;
  };
  toggleHidden(document.querySelector(".score-denominator"), active);
  toggleHidden(document.querySelector(".summary-actions"), active);
  toggleHidden(document.getElementById("overall-tier"), active);
  toggleHidden(document.getElementById("report-scale-badge"), active);
  toggleHidden(document.getElementById("total-pois-text"), active);
  toggleHidden(document.getElementById("overall-summary"), active);
  toggleHidden(document.getElementById("commute-card"), active);
  toggleHidden(document.getElementById("demographics-card"), active);
  toggleHidden(document.getElementById("map-filter-bar"), active);
  toggleHidden(document.querySelector(".categories-section .section-hint"), active);
  toggleHidden(document.querySelector(".categories-section .section-subnote"), active);

  const sparseEl = document.getElementById("sparse-warning");
  if (sparseEl) sparseEl.hidden = true;
}

function renderAnitkabirLanding() {
  setAnitkabirUiMode(true);
  state.currentReport = null;

  document.getElementById("report-label").textContent = ANITKABIR_LOC.label;
  document.getElementById("report-coords").textContent = "39.9251, 32.8369 · Ankara";
  document.getElementById("overall-score").textContent = "∞";

  const barEl = document.getElementById("overall-bar");
  barEl.style.width = "100%";
  barEl.style.backgroundColor = "#c84b31";

  const categoriesEl = document.getElementById("categories-list");
  if (categoriesEl) {
    categoriesEl.innerHTML = Object.entries(CATEGORY_META)
      .map(
        ([, meta]) => `
        <article class="category-card">
          <div class="category-trigger category-trigger-static">
            <div class="category-top-row">
              <div class="category-title-group">
                <span class="cat-dot" style="background:${meta.color}"></span>
                <span class="category-name">${escapeHtml(meta.label)}</span>
              </div>
              <div class="category-score-group">
                <span class="category-score category-score-infinity">∞</span>
              </div>
            </div>
            <div class="progress-track">
              <div class="progress-fill" style="width:100%;background-color:${meta.color}"></div>
            </div>
          </div>
        </article>
      `
      )
      .join("");
  }

  if (map) {
    if (centerMarker) map.removeLayer(centerMarker);
    if (radiusCircle) {
      map.removeLayer(radiusCircle);
      radiusCircle = null;
    }
    if (poiLayerGroup) poiLayerGroup.clearLayers();
    poiMarkerIndex = [];

    centerMarker = L.circleMarker([ANITKABIR_LOC.lat, ANITKABIR_LOC.lon], {
      radius: 9,
      color: "#ffffff",
      weight: 2.5,
      fillColor: "#c84b31",
      fillOpacity: 1,
      interactive: true,
    })
      .bindPopup("<strong>Anıtkabir</strong><br/>∞")
      .addTo(map);
  }
}

async function selectLocation(lat, lon, label, panMap = false) {
  if (isAnitkabirCoords(lat, lon) || isAnitkabirText(label)) {
    return;
  }

  state.isAnitkabirDefault = false;
  state.activeMapFilter = "all";
  setAnitkabirUiMode(false);
  state.lat = lat;
  state.lon = lon;
  state.label = label;
  syncUrlWithState();

  const commutePanel = document.getElementById("commute-dest-panel");
  const commuteDropdown = document.getElementById("commute-dest-dropdown");
  const commuteChangeBtn = document.getElementById("btn-commute-change");
  if (commutePanel) commutePanel.hidden = true;
  if (commuteDropdown) commuteDropdown.hidden = true;
  if (commuteChangeBtn) {
    commuteChangeBtn.setAttribute("aria-expanded", "false");
    commuteChangeBtn.textContent = "Hedef Değiştir";
  }

  fetchAndRenderDemographics(lat, lon, label);
  fetchAndRenderCommute(lat, lon);
  await fetchAndRenderScore();

  if (panMap && map) {
    const zoom = state.radius >= 1000 ? 14 : 15;
    map.setView([lat, lon], zoom, { animate: true });
  }
}

function renderCommuteCard(data) {
  const titleEl = document.getElementById("commute-title");
  const resetBtn = document.getElementById("btn-commute-reset");
  const container = document.getElementById("commute-body");
  if (!container) return;

  if (!data || !data.destination || !data.google_maps_url) {
    container.innerHTML = `<p class="demo-empty">Rota bilgisi şu an hazırlanamadı.</p>`;
    return;
  }

  const {
    destination,
    distance_crow_km: distKm,
    is_custom_destination: isCustom,
    google_maps_url: gmapsUrl,
    reason_note: reasonNote,
  } = data;

  if (titleEl) {
    titleEl.textContent = "Ulaşım & Rota";
  }
  if (resetBtn) {
    resetBtn.hidden = !isCustom;
  }

  const targetTag = isCustom ? "Özel Hedef" : "Şehir Merkezi";
  const cityPrefix = destination.city ? `${escapeHtml(destination.city)} · ` : "";
  const distText = distKm != null ? `~${formatPctTr(distKm)} km kuş uçuşu` : "";
  const explanationText =
    reasonNote ||
    "Açık kaynak harita verilerinde anlık trafik yoğunluğu, saatlik yoğunluk değişimleri, belediye canlı sefer saatleri ve toplu taşıma aktarma süreleri bulunmadığı için tahmini süre üretilmez. Araç, toplu taşıma ve yürüyüş seçeneklerini güncel verilerle görmek için rotayı Google Haritalar'da açabilirsin.";

  container.innerHTML = `
    <div class="commute-target-box">
      <div class="commute-target-head">
        <span class="commute-target-tag">${targetTag}</span>
        ${distText ? `<span class="commute-target-meta">${cityPrefix}${distText}</span>` : ""}
      </div>
      <div class="commute-target-name">${escapeHtml(destination.name)}</div>
    </div>

    <a href="${escapeHtml(gmapsUrl)}" target="_blank" rel="noopener noreferrer" class="commute-gmaps-cta">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <polygon points="3 11 22 2 13 21 11 13 3 11" />
      </svg>
      <span>Google Haritalar'da Canlı Rota ve Süre Gör ↗</span>
    </a>

    <p class="commute-note">${escapeHtml(explanationText)}</p>
  `;
}

async function fetchAndRenderCommute(lat, lon) {
  const reqId = ++commuteRequestSeq;
  const container = document.getElementById("commute-body");
  if (container) {
    container.innerHTML = `<p class="demo-loading">Rota bilgisi hazırlanıyor...</p>`;
  }

  try {
    const details = await resolveAddressDetails(lat, lon);
    if (reqId !== commuteRequestSeq) return;

    const bodyPayload = {
      lat,
      lon,
      province: details.province || null,
    };
    if (state.customDestination) {
      bodyPayload.dest_lat = state.customDestination.lat;
      bodyPayload.dest_lon = state.customDestination.lon;
      bodyPayload.dest_label = state.customDestination.label;
    }

    const res = await fetch(`${API_BASE}/api/commute`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(bodyPayload),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);

    const data = await res.json();
    if (reqId !== commuteRequestSeq) return;
    renderCommuteCard(data);
  } catch (err) {
    if (reqId !== commuteRequestSeq) return;
    console.warn("Rota bilgisi alınamadı:", err);
    if (container) {
      container.innerHTML = `<p class="demo-empty">Rota bilgisi şu an hazırlanamadı.</p>`;
    }
  }
}

function initCommuteDestinationControl() {
  const changeBtn = document.getElementById("btn-commute-change");
  const resetBtn = document.getElementById("btn-commute-reset");
  const panel = document.getElementById("commute-dest-panel");
  const form = document.getElementById("commute-dest-form");
  const input = document.getElementById("commute-dest-input");
  const dropdown = document.getElementById("commute-dest-dropdown");
  const feedback = document.getElementById("commute-dest-feedback");
  if (!changeBtn || !panel || !form || !input) return;

  let destAbort = null;
  let destTimer = null;

  function applyCustomTarget(lat, lon, label) {
    state.customDestination = { lat, lon, label };
    panel.hidden = true;
    dropdown.hidden = true;
    feedback.hidden = true;
    changeBtn.setAttribute("aria-expanded", "false");
    changeBtn.textContent = "Hedef Değiştir";
    fetchAndRenderCommute(state.lat, state.lon);
  }

  changeBtn.addEventListener("click", () => {
    const willOpen = panel.hidden;
    panel.hidden = !willOpen;
    changeBtn.setAttribute("aria-expanded", String(willOpen));
    changeBtn.textContent = willOpen ? "Kapat" : "Hedef Değiştir";
    dropdown.hidden = true;
    feedback.hidden = true;
    if (willOpen) input.focus();
  });

  if (resetBtn) {
    resetBtn.addEventListener("click", () => {
      state.customDestination = null;
      panel.hidden = true;
      dropdown.hidden = true;
      feedback.hidden = true;
      input.value = "";
      changeBtn.setAttribute("aria-expanded", "false");
      changeBtn.textContent = "Hedef Değiştir";
      fetchAndRenderCommute(state.lat, state.lon);
    });
  }

  async function searchCustomDestinations(q, signal) {
    const params = new URLSearchParams({
      q,
      lat: String(state.lat),
      lon: String(state.lon),
      bbox: TURKEY_PHOTON_BBOX,
      limit: "6",
    });
    const res = await fetch(`https://photon.komoot.io/api/?${params.toString()}`, {
      signal,
      headers: { Accept: "application/json" },
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    const out = [];
    for (const feat of data.features || []) {
      const p = feat.properties || {};
      const coords = feat.geometry && feat.geometry.coordinates;
      if (!coords || coords.length < 2) continue;
      if (p.countrycode && p.countrycode.toUpperCase() !== "TR") continue;
      const title = p.name || p.street || p.district || "Konum";
      const subParts = [p.district || p.suburb, p.city || p.state].filter(Boolean);
      out.push({
        title,
        sub: subParts.join(", ") || "Türkiye",
        lat: Number(coords[1]),
        lon: Number(coords[0]),
        label: title,
      });
    }
    return out.slice(0, 5);
  }

  function renderDestResults(items) {
    if (!items || items.length === 0) {
      dropdown.innerHTML = `<div class="dropdown-status">Eşleşen hedef bulunamadı. Koordinat veya daha açık bir isim yaz.</div>`;
      dropdown.hidden = false;
      return;
    }
    dropdown.innerHTML = items
      .map(
        (it, idx) => `
        <button type="button" class="dropdown-item" data-idx="${idx}">
          <div class="dropdown-row-top">
            <span class="dropdown-title">${escapeHtml(it.title)}</span>
            <span class="dropdown-type">${it.isCoordinate ? "Koordinat" : "Hedef"}</span>
          </div>
          <span class="dropdown-sub">${escapeHtml(it.sub)}</span>
        </button>
      `
      )
      .join("");
    dropdown.hidden = false;
    dropdown.querySelectorAll(".dropdown-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        const picked = items[Number(btn.dataset.idx)];
        if (picked) applyCustomTarget(picked.lat, picked.lon, picked.label);
      });
    });
  }

  input.addEventListener("input", () => {
    const raw = input.value.trim();
    feedback.hidden = true;
    clearTimeout(destTimer);

    const coords = parseCoordinateQuery(raw);
    if (coords) {
      if (destAbort) destAbort.abort();
      renderDestResults([
        {
          title: `${coords.lat.toFixed(5)}, ${coords.lon.toFixed(5)}`,
          sub: "Bu koordinatı rota hedefi olarak seç",
          lat: coords.lat,
          lon: coords.lon,
          label: `Hedef (${coords.lat.toFixed(4)}, ${coords.lon.toFixed(4)})`,
          isCoordinate: true,
        },
      ]);
      return;
    }

    if (raw.length < 3) {
      if (destAbort) destAbort.abort();
      dropdown.hidden = true;
      return;
    }

    destTimer = setTimeout(async () => {
      if (destAbort) destAbort.abort();
      destAbort = new AbortController();
      dropdown.innerHTML = `<div class="dropdown-status">Hedef aranıyor...</div>`;
      dropdown.hidden = false;
      try {
        const items = await searchCustomDestinations(raw, destAbort.signal);
        renderDestResults(items);
      } catch (err) {
        if (err.name === "AbortError") return;
        dropdown.hidden = true;
      }
    }, 320);
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearTimeout(destTimer);
    if (destAbort) destAbort.abort();

    const raw = input.value.trim();
    const destSubmitBtn = form.querySelector(".commute-dest-submit");
    feedback.hidden = true;
    const coords = parseCoordinateQuery(raw);
    if (coords) {
      applyCustomTarget(coords.lat, coords.lon, `Hedef (${coords.lat.toFixed(4)}, ${coords.lon.toFixed(4)})`);
      return;
    }
    if (raw.length < 2) {
      feedback.textContent = "Lütfen bir kurum, semt veya koordinat yaz.";
      feedback.hidden = false;
      return;
    }
    if (destSubmitBtn) {
      destSubmitBtn.disabled = true;
      destSubmitBtn.textContent = "Aranıyor...";
    }
    try {
      const items = await searchCustomDestinations(raw);
      if (items.length === 1) {
        applyCustomTarget(items[0].lat, items[0].lon, items[0].label);
      } else {
        renderDestResults(items);
      }
    } catch {
      feedback.textContent = "Hedef araması şu an yanıt vermedi.";
      feedback.hidden = false;
    } finally {
      if (destSubmitBtn) {
        destSubmitBtn.disabled = false;
        destSubmitBtn.textContent = "Seç";
      }
    }
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      dropdown.hidden = true;
    }
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest("#commute-card")) {
      dropdown.hidden = true;
    }
  });
}

function formatNumberTr(value) {
  return Number(value || 0).toLocaleString("tr-TR");
}

function formatDecTr(value, digits = 1) {
  return Number(value || 0).toLocaleString("tr-TR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function formatPctTr(value) {
  return formatDecTr(value, 1);
}

function renderGenderBarHtml(femaleCount, maleCount, femalePct, malePct) {
  return `
    <div class="demo-gender-wrap">
      <div class="demo-gender-bar" aria-label="Cinsiyet dağılımı">
        <div class="demo-gender-fill-f" style="width: ${femalePct}%"></div>
        <div class="demo-gender-fill-m" style="width: ${malePct}%"></div>
      </div>
      <div class="demo-gender-legend">
        <span><span class="demo-dot demo-dot-f"></span>Kadın %${formatPctTr(femalePct)} (${formatNumberTr(femaleCount)})</span>
        <span><span class="demo-dot demo-dot-m"></span>Erkek %${formatPctTr(malePct)} (${formatNumberTr(maleCount)})</span>
      </div>
    </div>
  `;
}

function renderDemographicsCard(data) {
  const container = document.getElementById("demographics-body");
  if (!container) return;

  if (!data || !data.available) {
    container.innerHTML = `<p class="demo-empty">${escapeHtml((data && data.message) || "Bu konum için demografi verisi bulunamadı.")}</p>`;
    return;
  }

  const dist = data.district;
  const mah = data.neighborhood;
  const age = data.age_groups;
  const prov = data.province_summary;

  if (!dist) {
    if (!prov) {
      container.innerHTML = `<p class="demo-empty">${escapeHtml(data.message || "Bu konum için demografi verisi bulunamadı.")}</p>`;
      return;
    }
    const provGender =
      prov.female != null && prov.male != null
        ? renderGenderBarHtml(prov.female, prov.male, prov.female_pct, prov.male_pct)
        : "";
    container.innerHTML = `
      <div class="demo-block">
        <div class="demo-block-head">
          <span class="demo-block-title">${escapeHtml(prov.province)} İli</span>
          <span class="demo-block-year">TÜİK ${prov.year}</span>
        </div>
        <div class="demo-stat-grid">
          <div class="demo-stat">
            <span class="demo-stat-label">İl Toplam Nüfusu</span>
            <span class="demo-stat-value">${formatNumberTr(prov.total)} kişi</span>
          </div>
          <div class="demo-stat">
            <span class="demo-stat-label">Türkiye Nüfus Payı</span>
            <span class="demo-stat-value">%${Number(prov.share_of_turkey_pct || 0).toFixed(2).replace(".", ",")}</span>
          </div>
        </div>
        ${provGender}
      </div>
      <p class="demo-source-note">
        Kaynak: TÜİK ADNKS (${prov.year}). ${escapeHtml(data.detail_note || "")} Mahalle puanına dahil değildir.
      </p>
    `;
    return;
  }

  const mahSuffix = mah && mah.kind === "Köy" ? "Köyü" : "Mahallesi";
  const mahGenderHtml =
    mah && mah.female != null && mah.male != null
      ? renderGenderBarHtml(mah.female, mah.male, mah.female_pct, mah.male_pct)
      : `<p class="demo-empty" style="margin-top:4px;font-size:11.5px;">Cinsiyet kırılımı TÜİK'te ilçe ve il düzeyinde yayımlanır.</p>`;

  const mahHtml = mah
    ? `
      <div class="demo-block">
        <div class="demo-block-head">
          <span class="demo-block-title">${escapeHtml(mah.name)} ${mahSuffix}</span>
          <span class="demo-block-year">TÜİK ${mah.year}</span>
        </div>
        <div class="demo-stat-grid">
          <div class="demo-stat">
            <span class="demo-stat-label">${escapeHtml(mah.kind || "Mahalle")} Nüfusu</span>
            <span class="demo-stat-value">${formatNumberTr(mah.total)} kişi</span>
          </div>
          <div class="demo-stat">
            <span class="demo-stat-label">İlçe Nüfusundaki Payı</span>
            <span class="demo-stat-value">%${formatPctTr(mah.share_of_district_pct)}</span>
          </div>
        </div>
        ${mahGenderHtml}
      </div>
    `
    : `
      <div class="demo-block">
        <p class="demo-empty">Bu nokta için mahalle adı eşleştirilemedi; aşağıda ilçe ve il demografisi gösteriliyor.</p>
      </div>
    `;

  const distGenderHtml =
    dist.female != null && dist.male != null
      ? renderGenderBarHtml(dist.female, dist.male, dist.female_pct, dist.male_pct)
      : "";

  let ageBlockHtml = "";
  if (age && Array.isArray(age.groups) && age.groups.length > 0) {
    const maxAgePct = Math.max(...age.groups.map((g) => g.pct), 1);
    const ageRowsHtml = age.groups
      .map((g) => {
        const barWidth = Math.min(100, Math.round((g.pct / maxAgePct) * 100));
        return `
          <div class="demo-age-row" title="${escapeHtml(g.label)}: ${formatNumberTr(g.count)} kişi">
            <span class="demo-age-label">${escapeHtml(g.label)}</span>
            <div class="demo-age-track">
              <div class="demo-age-fill" style="width: ${barWidth}%"></div>
            </div>
            <span class="demo-age-pct">%${formatPctTr(g.pct)}</span>
          </div>
        `;
      })
      .join("");

    const ageHeading =
      age.scope === "district"
        ? "İlçe Yaş Grubu Dağılımı"
        : `${escapeHtml(age.scope_label || dist.province)} Yaş Grubu Dağılımı`;

    const provBadges = [];
    if (prov && prov.median_age != null) {
      provBadges.push(`Ortanca yaş: <strong>${formatPctTr(prov.median_age)}</strong>`);
    }
    if (prov && prov.avg_household_size != null) {
      provBadges.push(`Ort. hanehalkı: <strong>${Number(prov.avg_household_size).toFixed(2).replace(".", ",")}</strong> kişi`);
    }
    const provExtraHtml = provBadges.length
      ? `<p class="demo-empty" style="margin-top:6px;font-size:11.5px;">${escapeHtml(prov.province)} genelinde ${provBadges.join(" · ")}</p>`
      : "";

    ageBlockHtml = `
      <div class="demo-block">
        <div class="demo-block-head">
          <span class="demo-block-title">${ageHeading}</span>
          <span class="demo-block-year">TÜİK ${age.year}</span>
        </div>
        <div class="demo-age-list">${ageRowsHtml}</div>
        ${provExtraHtml}
      </div>
    `;
  }

  const areaSrc = dist.area_source === "HGM" ? "Harita Genel Müdürlüğü" : "OpenStreetMap sınırları";
  const provNote = prov
    ? ` ${escapeHtml(prov.province)} ili toplam nüfusu ${formatNumberTr(prov.total)} kişidir.`
    : "";

  container.innerHTML = `
    ${mahHtml}
    <div class="demo-block">
      <div class="demo-block-head">
        <span class="demo-block-title">${escapeHtml(dist.name)} İlçesi (${escapeHtml(dist.province)})</span>
        <span class="demo-block-year">TÜİK ${dist.year}</span>
      </div>
      <div class="demo-stat-grid">
        <div class="demo-stat">
          <span class="demo-stat-label">İlçe Toplam Nüfusu</span>
          <span class="demo-stat-value">${formatNumberTr(dist.total)} kişi</span>
        </div>
        <div class="demo-stat">
          <span class="demo-stat-label">Nüfus Yoğunluğu</span>
          <span class="demo-stat-value">${formatDecTr(dist.density_per_km2, 1)} kişi/km²</span>
        </div>
      </div>
      ${distGenderHtml}
    </div>
    ${ageBlockHtml}
    <p class="demo-source-note">
      Kaynak: TÜİK ADNKS (${dist.year} nüfus/cinsiyet${age ? `, ${age.year} yaş dağılımı` : ""}) · ${areaSrc} (${formatNumberTr(Math.round(dist.area_km2))} km²).${provNote} Mahalle puanına dahil değildir.
    </p>
  `;
}

async function fetchAndRenderDemographics(lat, lon, label) {
  const reqId = ++demographicsRequestSeq;
  const container = document.getElementById("demographics-body");
  if (container) {
    container.innerHTML = `<p class="demo-loading">Demografi verisi yükleniyor...</p>`;
  }

  try {
    const details = await resolveAddressDetails(lat, lon);
    if (reqId !== demographicsRequestSeq) return;

    const res = await fetch(`${API_BASE}/api/demographics`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        neighborhood: details.neighborhood || null,
        district: details.district || null,
        province: details.province || null,
        label: label || details.label || null,
        lat,
        lon,
      }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);

    const data = await res.json();
    if (reqId !== demographicsRequestSeq) return;
    renderDemographicsCard(data);
  } catch (err) {
    if (reqId !== demographicsRequestSeq) return;
    console.warn("Demografi verisi alınamadı:", err);
    if (container) {
      container.innerHTML = `<p class="demo-empty">Demografi verisi şu an yüklenemedi.</p>`;
    }
  }
}

async function fetchAndRenderScore() {
  if (state.isAnitkabirDefault) {
    renderAnitkabirLanding();
    return;
  }
  const reqId = ++scoreRequestSeq;
  try {
    let provinceHint = null;
    let districtHint = null;
    const cached = state.reverseAddressDetailsCache.get(`${state.lat.toFixed(5)},${state.lon.toFixed(5)}`);
    if (cached) {
      provinceHint = cached.province || null;
      districtHint = cached.district || null;
    }

    const res = await fetch(`${API_BASE}/api/score`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        lat: state.lat,
        lon: state.lon,
        radius_meters: state.radius,
        weights: state.weights,
        label: state.label,
        scale_scope: state.scaleScope,
        province: provinceHint,
        district: districtHint,
      }),
    });

    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }

    const reportData = await res.json();
    if (reqId !== scoreRequestSeq) return;

    state.currentReport = reportData;
    renderReportPanel();
    renderMapFilterBar();
    renderMapMarkers();
  } catch (err) {
    if (reqId !== scoreRequestSeq) return;
    console.error("Karne alınamadı:", err);
    document.getElementById("overall-summary").textContent =
      "Sunucuya şu an ulaşılamadı. İnternet bağlantını kontrol edip tekrar deneyebilirsin.";
  }
}

function renderReportPanel() {
  const report = state.currentReport;
  if (!report) return;

  document.getElementById("report-label").textContent = state.label || report.label;
  document.getElementById("report-coords").textContent =
    `${state.lat.toFixed(4)}, ${state.lon.toFixed(4)} · ${Math.round(report.radius_meters)} m yarıçap`;

  const scoreEl = document.getElementById("overall-score");
  const tierEl = document.getElementById("overall-tier");
  const barEl = document.getElementById("overall-bar");

  const tier = getScoreTier(report.overall_score);
  scoreEl.textContent = report.overall_score;
  tierEl.textContent = tier.label;
  tierEl.className = `tier-pill ${tier.cls}`;
  barEl.style.width = `${report.overall_score}%`;
  barEl.style.backgroundColor = tier.color;

  document.getElementById("total-pois-text").textContent = `${report.total_pois_found} mekan incelendi`;
  document.getElementById("overall-summary").textContent = report.summary;
  document.getElementById("data-source-text").textContent = report.data_source;
  const scaleBadgeEl = document.getElementById("report-scale-badge");
  if (scaleBadgeEl) {
    scaleBadgeEl.textContent = report.scale_label || "Türkiye Geneli Ölçeği";
  }

  const sparseEl = document.getElementById("sparse-warning");
  sparseEl.hidden = report.total_pois_found >= 10;

  updateAddCompareButtonState();
  renderCategoriesList(report.categories);
}

function renderCategoriesList(categories) {
  const container = document.getElementById("categories-list");
  const openKeys = new Set(
    Array.from(container.querySelectorAll(".category-trigger[aria-expanded='true']")).map(
      (el) => el.dataset.category
    )
  );

  const totalWeight = Object.values(categories || {}).reduce(
    (sum, c) => sum + (c && c.excluded ? 0 : c.weight || 0),
    0
  );

  container.innerHTML = Object.entries(CATEGORY_META)
    .map(([key, meta]) => {
      const cat = categories[key];
      if (!cat) return "";

      const isOpen = openKeys.has(key);
      const isExcluded = Boolean(cat.excluded);
      const tier = getScoreTier(cat.score);
      const impactPct = !isExcluded && totalWeight > 0 ? Math.round((cat.weight / totalWeight) * 100) : 0;
      const impactCls = cat.weight >= 8 ? "impact-high" : cat.weight <= 2 ? "impact-low" : "impact-mid";
      const impactHtml = isExcluded
        ? `<span class="impact-pill impact-excluded" title="Resmi durak verisi olmadığı için genel puana katılmaz">Puana dahil değil</span>`
        : `<span class="impact-pill ${impactCls}" title="Genel puandaki ağırlık payı">%${impactPct} etki</span>`;
      const scoreHtml = isExcluded
        ? `<span class="category-score category-score-excluded" title="Genel puana dahil değil">—</span>`
        : `<span class="category-score" style="color:${tier.color}">${cat.score}</span>`;
      const fillWidth = isExcluded ? 0 : cat.score;
      const excludedBannerHtml =
        isExcluded && (cat.exclusion_note || cat.reason)
          ? `<p class="category-excluded-note">${escapeHtml(cat.exclusion_note || cat.reason)}</p>`
          : "";
      const closestHtml =
        cat.closest && cat.closest.length > 0
          ? `<ul class="closest-list">${cat.closest
              .map(
                (item) =>
                  `<li class="closest-item" data-poi-name="${escapeHtml(item.name)}" data-poi-dist="${item.distance_m}" data-category="${key}">
                     <span class="closest-name">${escapeHtml(item.name)}${item.area_m2 ? ` (${formatNumberTr(item.area_m2)} m²)` : ""}</span>
                     <span class="closest-dist">${item.distance_m} m</span>
                   </li>`
              )
              .join("")}</ul>`
          : "";

      return `
        <article class="category-card${isExcluded ? " category-card-excluded" : ""}">
          <button
            type="button"
            class="category-trigger"
            data-category="${key}"
            aria-expanded="${isOpen}"
          >
            <div class="category-top-row">
              <div class="category-title-group">
                <span class="cat-dot" style="background:${meta.color}"></span>
                <span class="category-name">${escapeHtml(cat.label)}</span>
                <span class="category-count">(${cat.count})</span>
              </div>
              <div class="category-score-group">
                ${impactHtml}
                ${scoreHtml}
                <span class="chevron" aria-hidden="true">
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                    <polyline points="6 9 12 15 18 9" />
                  </svg>
                </span>
              </div>
            </div>
            <div class="progress-track">
              <div class="progress-fill" style="width:${fillWidth}%;background-color:${meta.color}"></div>
            </div>
          </button>
          ${excludedBannerHtml}

          <div class="category-detail" ${isOpen ? "" : "hidden"}>
            <p class="category-reason">${escapeHtml(cat.reason)}</p>
            ${closestHtml}
            <p class="how-note"><strong>Nasıl hesaplandı?</strong> ${escapeHtml(meta.how)}</p>
          </div>
        </article>
      `;
    })
    .join("");

  container.querySelectorAll(".category-trigger").forEach((trigger) => {
    trigger.addEventListener("click", () => {
      const expanded = trigger.getAttribute("aria-expanded") === "true";
      trigger.setAttribute("aria-expanded", String(!expanded));
      const detail = trigger.parentElement.querySelector(".category-detail");
      if (detail) detail.hidden = expanded;
    });
  });

  container.querySelectorAll(".closest-item").forEach((row) => {
    row.addEventListener("click", () => {
      if (state.mapMode !== "explore") {
        setMapMode("explore");
      }
      const targetName = row.dataset.poiName;
      const targetCat = row.dataset.category;
      const targetDist = Number(row.dataset.poiDist);

      if (state.activeMapFilter !== "all" && state.activeMapFilter !== targetCat) {
        state.activeMapFilter = "all";
        renderMapFilterBar();
        renderMapMarkers();
      }

      const match =
        poiMarkerIndex.find(
          (entry) =>
            entry.poi.name === targetName &&
            entry.poi.category === targetCat &&
            Number(entry.poi.distance_m) === targetDist
        ) ||
        poiMarkerIndex.find(
          (entry) => entry.poi.name === targetName && entry.poi.category === targetCat
        );
      if (match && map) {
        map.panTo([match.poi.lat, match.poi.lon], { animate: true });
        match.marker.openPopup();
      }
    });
  });
}

function updateSliderFill(input) {
  const min = Number(input.min || 1);
  const max = Number(input.max || 10);
  const val = Number(input.value);
  const pct = max > min ? ((val - min) / (max - min)) * 100 : 0;
  input.style.setProperty("--pct", `${pct}%`);
}

function initSliders() {
  const container = document.getElementById("sliders-container");

  container.innerHTML = Object.entries(CATEGORY_META)
    .map(([key, meta]) => {
      const val = state.weights[key];
      return `
        <div class="slider-row">
          <label class="slider-label" for="slider-${key}" title="${escapeHtml(meta.label)}">
            <span class="cat-dot" style="background:${meta.color}"></span>
            <span>${escapeHtml(meta.label)}</span>
          </label>
          <input
            type="range"
            id="slider-${key}"
            class="range-slider"
            min="1"
            max="10"
            step="1"
            value="${val}"
            data-key="${key}"
          />
          <span id="slider-val-${key}" class="slider-val">${val}</span>
        </div>
      `;
    })
    .join("");

  container.querySelectorAll(".range-slider").forEach((input) => {
    updateSliderFill(input);
    input.addEventListener("input", (e) => {
      const key = e.target.dataset.key;
      const val = Number(e.target.value);
      state.weights[key] = val;
      document.getElementById(`slider-val-${key}`).textContent = val;
      updateSliderFill(e.target);

      updateWeightsTag();

      clearTimeout(sliderDebounceTimer);
      sliderDebounceTimer = setTimeout(() => {
        syncUrlWithState();
        fetchAndRenderScore();
        if (state.compareList.length >= 2 && !document.getElementById("view-compare").hidden) {
          fetchAndRenderComparison();
        }
      }, 180);
    });
  });

  const toggleBtn = document.getElementById("weights-toggle");
  const bodyEl = document.getElementById("weights-body");
  toggleBtn.addEventListener("click", () => {
    const expanded = toggleBtn.getAttribute("aria-expanded") === "true";
    toggleBtn.setAttribute("aria-expanded", String(!expanded));
    bodyEl.hidden = expanded;
  });

  document.getElementById("btn-reset-weights").addEventListener("click", () => {
    state.weights = { ...DEFAULT_WEIGHTS };
    Object.entries(DEFAULT_WEIGHTS).forEach(([k, v]) => {
      const slider = document.getElementById(`slider-${k}`);
      const badge = document.getElementById(`slider-val-${k}`);
      if (slider) {
        slider.value = v;
        updateSliderFill(slider);
      }
      if (badge) badge.textContent = v;
    });

    updateWeightsTag();
    syncUrlWithState();
    fetchAndRenderScore();
    if (state.compareList.length >= 2 && !document.getElementById("view-compare").hidden) {
      fetchAndRenderComparison();
    }
  });

  updateWeightsTag();
}

function updateWeightsTag() {
  const values = Object.values(state.weights);
  const allEqual = values.every((v) => v === values[0]);
  const tag = document.getElementById("weights-mode-label");
  tag.textContent = allEqual ? `Eşit ağırlık (${values[0]}/10)` : "Kişisel profil aktif";
}

const TURKEY_PHOTON_BBOX = "25.50,35.50,45.00,42.50";
let searchDebounceTimer = null;
let searchAbortController = null;
let currentSuggestions = [];
let highlightedSuggestionIdx = -1;

function isInsideTurkeyBounds(lat, lon) {
  return lat >= 35.5 && lat <= 42.5 && lon >= 25.5 && lon <= 45.0;
}

function parseCoordinateQuery(rawQuery) {
  const cleaned = rawQuery.trim().replace(/^@/, "").replace(/^\((.*)\)$/, "$1").trim();
  const match = cleaned.match(
    /^(-?\d{1,2}\.\d+)\s*°?\s*([NSKG])?\s*[,;\s]\s*(-?\d{1,3}\.\d+)\s*°?\s*([EWDB])?$/i
  );
  if (!match) return null;

  let lat = Number(match[1]);
  const latDir = (match[2] || "").toUpperCase();
  let lon = Number(match[3]);
  const lonDir = (match[4] || "").toUpperCase();

  if (latDir === "S" || latDir === "G") lat = -Math.abs(lat);
  if (lonDir === "W" || lonDir === "B") lon = -Math.abs(lon);

  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
  return { lat, lon };
}

function buildCoordinateSuggestion(coords) {
  const inBounds = isInsideTurkeyBounds(coords.lat, coords.lon);
  return {
    title: `${coords.lat.toFixed(5)}, ${coords.lon.toFixed(5)}`,
    sub: inBounds
      ? "Bu koordinatın karnesini hesapla"
      : "Dikkat: Türkiye sınırı dışında — veri bulunamayabilir",
    typeLabel: "Koordinat",
    label: `Seçilen Nokta (${coords.lat.toFixed(4)}, ${coords.lon.toFixed(4)})`,
    lat: coords.lat,
    lon: coords.lon,
    isCoordinate: true,
  };
}

function stripHouseNumber(query) {
  return query
    .replace(/\b(?:no|kapı|daire|d|kat|apt|blok)\s*[:.]?\s*\d+[a-zA-Z0-9/-]*\b/gi, "")
    .replace(/\s+/g, " ")
    .trim();
}

function normalizeTurkishAddressQuery(rawQuery) {
  const cleaned = rawQuery
    .replace(/(?:^|\s)(?:mah\.|mh\.)/gi, " ")
    .replace(/(?:^|\s)(?:mahallesi|mahalle|mah|mh)(?=\s|$|[.,])/gi, " ")
    .replace(/(?:^|\s)(?:sk\.|sok\.)/gi, " Sokak ")
    .replace(/(?:^|\s)(?:sokak|sokağı|sk|sok)(?=\s|$|[.,])/gi, " Sokak ")
    .replace(/(?:^|\s)(?:cad\.|cd\.)/gi, " Caddesi ")
    .replace(/(?:^|\s)(?:caddesi|cadde|cad|cd)(?=\s|$|[.,])/gi, " Caddesi ")
    .replace(/(?:^|\s)(?:blv\.|bulv\.)/gi, " Bulvarı ")
    .replace(/(?:^|\s)(?:bulvarı|bulvar|blv|bulv)(?=\s|$|[.,])/gi, " Bulvarı ")
    .replace(/\s+/g, " ")
    .trim();
  return cleaned || rawQuery.trim();
}

function getPhotonTypeLabel(props) {
  const val = props.osm_value || props.type || "";
  if (val === "house" || props.housenumber) return "Kapı No";
  if (["residential", "unclassified", "tertiary", "secondary", "primary", "living_street", "pedestrian", "street"].includes(val)) {
    return "Sokak / Cadde";
  }
  if (["suburb", "neighbourhood", "quarter", "village"].includes(val)) return "Mahalle";
  if (val === "park") return "Park";
  return "Konum";
}

function formatPhotonFeature(feat) {
  const p = feat.properties || {};
  const coords = feat.geometry?.coordinates || [];
  if (coords.length < 2) return null;

  const lon = Number(coords[0]);
  const lat = Number(coords[1]);
  const streetWithNo = p.street
    ? p.housenumber
      ? `${p.street} No: ${p.housenumber}`
      : p.street
    : "";

  const title = p.name || streetWithNo || p.district || "Seçilen Konum";
  const subParts = [];
  if (streetWithNo && p.name && p.name !== p.street) subParts.push(streetWithNo);
  if (p.district && p.district !== title) subParts.push(p.district);
  if (p.city && p.city !== p.district) subParts.push(p.city);
  if (p.state && !subParts.includes(p.state) && p.state !== p.city) subParts.push(p.state);

  const mahalleShort = p.district
    ? `${p.district.replace(/\s+Mahallesi$/i, "")} Mah.`
    : "";
  const label =
    mahalleShort && title !== p.district && !title.includes(p.district)
      ? `${mahalleShort}, ${title}`
      : title;

  return {
    title,
    sub: subParts.join(", ") || "Türkiye",
    typeLabel: getPhotonTypeLabel(p),
    label,
    lat,
    lon,
  };
}

function formatNominatimItem(item) {
  const addr = item.address || {};
  const parts = (item.display_name || "").split(",");
  const title = addr.road
    ? addr.house_number
      ? `${addr.road} No: ${addr.house_number}`
      : addr.road
    : parts.slice(0, 2).join(", ").trim();
  const mahalle = addr.neighbourhood || addr.suburb || addr.quarter || "";
  const mahalleShort = mahalle ? `${mahalle.replace(/\s+Mahallesi$/i, "")} Mah.` : "";
  const label = mahalleShort && title !== mahalle ? `${mahalleShort}, ${title}` : title;

  return {
    title,
    sub: parts.slice(1, 4).join(", ").trim() || "Türkiye",
    typeLabel: addr.house_number ? "Kapı No" : addr.road ? "Sokak / Cadde" : "Konum",
    label,
    lat: Number(item.lat),
    lon: Number(item.lon),
  };
}

async function queryPhotonApi(q, signal) {
  const params = new URLSearchParams({
    q,
    lat: String(state.lat),
    lon: String(state.lon),
    bbox: TURKEY_PHOTON_BBOX,
    limit: "10",
  });
  const res = await fetch(`https://photon.komoot.io/api/?${params.toString()}`, {
    signal,
    headers: { Accept: "application/json" },
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data = await res.json();

  const seen = new Set();
  const formatted = [];
  for (const feat of data.features || []) {
    const p = feat.properties || {};
    if (p.countrycode && p.countrycode.toUpperCase() !== "TR") continue;
    const item = formatPhotonFeature(feat);
    if (!item || isAnitkabirCoords(item.lat, item.lon) || isAnitkabirText(item.title) || isAnitkabirText(item.label)) continue;
    const dedupKey = `${item.title.toLowerCase()}|${item.sub.toLowerCase()}`;
    if (seen.has(dedupKey)) continue;
    seen.add(dedupKey);
    formatted.push(item);
  }

  const typePriority = {
    "Kapı No": 0,
    "Sokak / Cadde": 1,
    "Mahalle": 2,
    "Park": 3,
    "Konum": 4,
  };
  formatted.sort((a, b) => (typePriority[a.typeLabel] ?? 5) - (typePriority[b.typeLabel] ?? 5));
  return formatted.slice(0, 6);
}

async function fetchPhotonSuggestions(rawQuery, signal) {
  const normalized = normalizeTurkishAddressQuery(rawQuery);
  let items = await queryPhotonApi(normalized, signal);
  if (items.length === 0) {
    const stripped = stripHouseNumber(normalized);
    if (stripped.length >= 2 && stripped !== normalized) {
      items = await queryPhotonApi(stripped, signal);
    }
  }
  if (items.length === 0) {
    const parts = normalized.split(" ").filter(Boolean);
    if (parts.length >= 2) {
      const tail = parts.slice(1).join(" ");
      if (tail.length >= 3) {
        items = await queryPhotonApi(tail, signal);
      }
    }
  }
  return items;
}

async function fetchNominatimFallback(rawQuery) {
  const params = new URLSearchParams({
    q: rawQuery,
    format: "json",
    addressdetails: "1",
    countrycodes: "tr",
    limit: "5",
  });
  const res = await fetch(`https://nominatim.openstreetmap.org/search?${params.toString()}`, {
    headers: { Accept: "application/json", "Accept-Language": "tr" },
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data = await res.json();
  return (data || [])
    .map(formatNominatimItem)
    .filter((item) => item && !isAnitkabirCoords(item.lat, item.lon) && !isAnitkabirText(item.title) && !isAnitkabirText(item.label));
}

function initSearch() {
  const form = document.getElementById("search-form");
  const input = document.getElementById("search-input");
  const submitBtn = document.getElementById("search-submit");
  const dropdown = document.getElementById("search-dropdown");
  const feedback = document.getElementById("search-feedback");

  async function applyCoordinateSearch(lat, lon) {
    dropdown.hidden = true;
    currentSuggestions = [];
    highlightedSuggestionIdx = -1;

    if (isAnitkabirCoords(lat, lon)) {
      feedback.textContent = ANITKABIR_BLOCK_MSG;
      feedback.hidden = false;
      return;
    }

    if (!isInsideTurkeyBounds(lat, lon)) {
      feedback.textContent = "Not: Girilen koordinat Türkiye sınırları dışında kalıyor.";
      feedback.hidden = false;
    } else {
      feedback.hidden = true;
    }

    const initialLabel = `Seçilen Nokta (${lat.toFixed(4)}, ${lon.toFixed(4)})`;
    input.value = `${lat.toFixed(5)}, ${lon.toFixed(5)}`;
    await selectLocation(lat, lon, initialLabel, true);

    const readable = await resolveReadableAddress(lat, lon);
    updateResolvedLabel(lat, lon, readable);
  }

  function applySuggestion(item) {
    if (item.isCoordinate) {
      applyCoordinateSearch(item.lat, item.lon);
      return;
    }
    if (isAnitkabirCoords(item.lat, item.lon) || isAnitkabirText(item.title) || isAnitkabirText(item.label)) {
      dropdown.hidden = true;
      currentSuggestions = [];
      highlightedSuggestionIdx = -1;
      feedback.textContent = ANITKABIR_BLOCK_MSG;
      feedback.hidden = false;
      return;
    }
    dropdown.hidden = true;
    feedback.hidden = true;
    currentSuggestions = [];
    highlightedSuggestionIdx = -1;
    input.value = item.label;
    selectLocation(item.lat, item.lon, item.label, true);
  }

  function renderDropdownItems(items) {
    currentSuggestions = items;
    highlightedSuggestionIdx = -1;

    if (!items || items.length === 0) {
      dropdown.innerHTML = `<div class="dropdown-status">Eşleşen sokak/adres bulunamadı. Yazımı sadeleştir veya haritadan seç.</div>`;
      dropdown.hidden = false;
      return;
    }

    dropdown.innerHTML = items
      .map(
        (item, idx) => `
        <button type="button" class="dropdown-item" data-idx="${idx}">
          <div class="dropdown-row-top">
            <span class="dropdown-title">${escapeHtml(item.title)}</span>
            <span class="dropdown-type">${escapeHtml(item.typeLabel)}</span>
          </div>
          <span class="dropdown-sub">${escapeHtml(item.sub)}</span>
        </button>
      `
      )
      .join("");

    dropdown.hidden = false;
    dropdown.querySelectorAll(".dropdown-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        const chosen = currentSuggestions[Number(btn.dataset.idx)];
        if (chosen) applySuggestion(chosen);
      });
    });
  }

  function updateHighlight() {
    const buttons = dropdown.querySelectorAll(".dropdown-item");
    buttons.forEach((btn, idx) => {
      btn.classList.toggle("active", idx === highlightedSuggestionIdx);
    });
    if (highlightedSuggestionIdx >= 0 && buttons[highlightedSuggestionIdx]) {
      buttons[highlightedSuggestionIdx].scrollIntoView({ block: "nearest" });
    }
  }

  input.addEventListener("input", () => {
    const rawQuery = input.value.trim();
    feedback.hidden = true;
    clearTimeout(searchDebounceTimer);

    const coords = parseCoordinateQuery(rawQuery);
    if (coords) {
      if (searchAbortController) searchAbortController.abort();
      if (isAnitkabirCoords(coords.lat, coords.lon)) {
        dropdown.hidden = true;
        currentSuggestions = [];
        feedback.textContent = ANITKABIR_BLOCK_MSG;
        feedback.hidden = false;
        return;
      }
      renderDropdownItems([buildCoordinateSuggestion(coords)]);
      return;
    }

    if (isAnitkabirText(rawQuery)) {
      if (searchAbortController) searchAbortController.abort();
      dropdown.hidden = true;
      currentSuggestions = [];
      feedback.textContent = ANITKABIR_BLOCK_MSG;
      feedback.hidden = false;
      return;
    }

    if (rawQuery.length < 3) {
      if (searchAbortController) searchAbortController.abort();
      dropdown.hidden = true;
      currentSuggestions = [];
      return;
    }

    const cacheKey = `photon:${rawQuery.toLowerCase()}`;
    if (state.nominatimSessionCache.has(cacheKey)) {
      renderDropdownItems(state.nominatimSessionCache.get(cacheKey));
      return;
    }

    searchDebounceTimer = setTimeout(async () => {
      if (searchAbortController) searchAbortController.abort();
      searchAbortController = new AbortController();

      dropdown.innerHTML = `<div class="dropdown-status">Adres önerileri aranıyor...</div>`;
      dropdown.hidden = false;

      try {
        const items = await fetchPhotonSuggestions(rawQuery, searchAbortController.signal);
        if (items.length > 0) {
          state.nominatimSessionCache.set(cacheKey, items);
        }
        renderDropdownItems(items);
      } catch (err) {
        if (err.name === "AbortError") return;
        console.warn("Canlı arama hatası:", err);
        dropdown.hidden = true;
      }
    }, 320);
  });

  input.addEventListener("keydown", (e) => {
    if (dropdown.hidden || currentSuggestions.length === 0) return;

    if (e.key === "ArrowDown") {
      e.preventDefault();
      highlightedSuggestionIdx = (highlightedSuggestionIdx + 1) % currentSuggestions.length;
      updateHighlight();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      highlightedSuggestionIdx =
        highlightedSuggestionIdx <= 0 ? currentSuggestions.length - 1 : highlightedSuggestionIdx - 1;
      updateHighlight();
    } else if (e.key === "Enter" && highlightedSuggestionIdx >= 0) {
      e.preventDefault();
      applySuggestion(currentSuggestions[highlightedSuggestionIdx]);
    } else if (e.key === "Escape") {
      dropdown.hidden = true;
      highlightedSuggestionIdx = -1;
    }
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearTimeout(searchDebounceTimer);
    if (searchAbortController) searchAbortController.abort();

    const rawQuery = input.value.trim();
    feedback.hidden = true;

    const coords = parseCoordinateQuery(rawQuery);
    if (coords) {
      await applyCoordinateSearch(coords.lat, coords.lon);
      return;
    }

    if (isAnitkabirText(rawQuery)) {
      dropdown.hidden = true;
      currentSuggestions = [];
      feedback.textContent = ANITKABIR_BLOCK_MSG;
      feedback.hidden = false;
      return;
    }

    if (rawQuery.length < 2) {
      dropdown.hidden = true;
      feedback.textContent = "Lütfen en az 2 karakterlik bir mahalle, sokak veya cadde adı yaz.";
      feedback.hidden = false;
      return;
    }

    const cacheKey = `submit:${rawQuery.toLowerCase()}`;
    if (state.nominatimSessionCache.has(cacheKey)) {
      renderDropdownItems(state.nominatimSessionCache.get(cacheKey));
      return;
    }

    submitBtn.disabled = true;
    submitBtn.textContent = "Aranıyor...";
    try {
      let items = await fetchPhotonSuggestions(rawQuery);
      if (items.length === 0) {
        items = await fetchNominatimFallback(rawQuery);
      }
      if (items.length === 0) {
        const stripped = stripHouseNumber(rawQuery);
        if (stripped.length >= 2 && stripped !== rawQuery) {
          items = await fetchNominatimFallback(stripped);
        }
      }

      if (items.length > 0) {
        state.nominatimSessionCache.set(cacheKey, items);
      }
      if (items.length === 0) {
        dropdown.hidden = true;
        feedback.textContent = "Türkiye sınırları içinde eşleşen adres bulunamadı. Sokak veya ilçe adını ekleyip tekrar dene.";
        feedback.hidden = false;
      } else {
        renderDropdownItems(items);
      }
    } catch (err) {
      console.error("Adres arama hatası:", err);
      feedback.textContent = "Adres araması şu an yanıt vermedi. Haritadan Konum Seç ile de nokta seçebilirsin.";
      feedback.hidden = false;
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Ara";
    }
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".search-column")) {
      dropdown.hidden = true;
    }
  });
}

function initRadiusControl() {
  document.querySelectorAll(".radius-control .seg-btn").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.radius) === state.radius);
    btn.addEventListener("click", () => {
      const newRadius = Number(btn.dataset.radius);
      if (newRadius === state.radius) return;

      state.radius = newRadius;
      document.querySelectorAll(".radius-control .seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      syncUrlWithState();

      fetchAndRenderScore();
      if (state.compareList.length >= 2 && !document.getElementById("view-compare").hidden) {
        fetchAndRenderComparison();
      }
    });
  });
}

function initScaleScopeControl() {
  document.querySelectorAll(".scope-control .scope-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.scope === state.scaleScope);
    btn.addEventListener("click", () => {
      const newScope = btn.dataset.scope;
      if (!newScope || newScope === state.scaleScope) return;

      state.scaleScope = newScope;
      document.querySelectorAll(".scope-control .scope-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      syncUrlWithState();

      fetchAndRenderScore();
      if (state.compareList.length >= 2 && !document.getElementById("view-compare").hidden) {
        fetchAndRenderComparison();
      }
    });
  });
}

const COMPARE_STORAGE_KEY = "mk_compare_list";

function loadSavedCompareList() {
  try {
    const raw = localStorage.getItem(COMPARE_STORAGE_KEY);
    if (!raw) return;
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return;

    state.compareList = parsed
      .filter(
        (item) =>
          item &&
          typeof item.label === "string" &&
          item.label.trim().length > 0 &&
          typeof item.lat === "number" &&
          typeof item.lon === "number" &&
          Number.isFinite(item.lat) &&
          Number.isFinite(item.lon) &&
          item.lat >= -90 &&
          item.lat <= 90 &&
          item.lon >= -180 &&
          item.lon <= 180 &&
          !isAnitkabirCoords(item.lat, item.lon) &&
          !isAnitkabirText(item.label)
      )
      .map((item) => ({ ...item, label: item.label.trim().slice(0, 200) }))
      .slice(0, 4);
  } catch (err) {
    console.warn("Kayıtlı karşılaştırma listesi okunamadı:", err);
    state.compareList = [];
  }
}

function saveCompareList() {
  try {
    localStorage.setItem(COMPARE_STORAGE_KEY, JSON.stringify(state.compareList));
  } catch (err) {
    console.warn("Karşılaştırma listesi kaydedilemedi:", err);
  }
}

function switchView(target) {
  const tabReport = document.getElementById("tab-report");
  const tabCompare = document.getElementById("tab-compare");
  const viewReport = document.getElementById("view-report");
  const viewCompare = document.getElementById("view-compare");
  const searchStrip = document.getElementById("search-strip");

  const isReport = target === "report";
  tabReport.classList.toggle("active", isReport);
  tabCompare.classList.toggle("active", !isReport);
  viewReport.hidden = !isReport;
  viewCompare.hidden = isReport;

  if (searchStrip) {
    searchStrip.hidden = !isReport;
  }

  if (isReport && map) {
    setTimeout(() => map.invalidateSize(), 50);
  } else if (!isReport) {
    if (state.compareList.length >= 2) {
      fetchAndRenderComparison();
    } else {
      document.getElementById("compare-summary-banner").hidden = true;
      document.getElementById("compare-table-wrap").hidden = true;
      document.getElementById("compare-empty").hidden = false;
    }
  }
}

function openLocationFromCompare(loc) {
  switchView("report");
  selectLocation(loc.lat, loc.lon, loc.label, true);
}

function initTabsAndCompare() {
  const tabReport = document.getElementById("tab-report");
  const tabCompare = document.getElementById("tab-compare");

  loadSavedCompareList();
  updateCompareBadge();
  renderComparePills();

  tabReport.addEventListener("click", () => switchView("report"));
  tabCompare.addEventListener("click", () => switchView("compare"));

  document.getElementById("btn-add-compare").addEventListener("click", () => {
    addToCompare({ label: state.label, lat: state.lat, lon: state.lon });
  });

  document.getElementById("btn-compare-sample").addEventListener("click", () => {
    state.compareList = [
      { label: "Kadıköy, İstanbul", lat: 40.9906, lon: 29.0292 },
      { label: "Çankaya, Ankara", lat: 39.9035, lon: 32.8595 },
    ];
    saveCompareList();
    renderComparePills();
    updateCompareBadge();
    updateAddCompareButtonState();
    fetchAndRenderComparison();
  });
}

function isAlreadyInCompare(lat, lon) {
  return state.compareList.some(
    (item) => Math.abs(item.lat - lat) < 0.0001 && Math.abs(item.lon - lon) < 0.0001
  );
}

function addToCompare(loc) {
  if (isAlreadyInCompare(loc.lat, loc.lon)) {
    return;
  }
  if (state.compareList.length >= 4) {
    alert("En fazla 4 konumu aynı anda karşılaştırabilirsin.");
    return;
  }
  const entry = { label: loc.label, lat: loc.lat, lon: loc.lon };
  state.compareList.push(entry);
  saveCompareList();
  updateCompareBadge();
  updateAddCompareButtonState();
  renderComparePills();

  if (isCoordinateLabel(entry.label)) {
    resolveReadableAddress(entry.lat, entry.lon).then((readable) =>
      updateResolvedLabel(entry.lat, entry.lon, readable)
    );
  }

  if (!document.getElementById("view-compare").hidden && state.compareList.length >= 2) {
    fetchAndRenderComparison();
  }
}

function removeFromCompare(index) {
  state.compareList.splice(index, 1);
  saveCompareList();
  updateCompareBadge();
  updateAddCompareButtonState();
  renderComparePills();

  if (state.compareList.length >= 2) {
    fetchAndRenderComparison();
  } else {
    document.getElementById("compare-summary-banner").hidden = true;
    document.getElementById("compare-table-wrap").hidden = true;
    document.getElementById("compare-empty").hidden = false;
  }
}

function updateCompareBadge() {
  const badge = document.getElementById("compare-count-badge");
  badge.textContent = state.compareList.length;
  badge.hidden = state.compareList.length === 0;
}

function updateAddCompareButtonState() {
  const btn = document.getElementById("btn-add-compare");
  const txt = document.getElementById("btn-add-compare-text");
  const added = isAlreadyInCompare(state.lat, state.lon);
  btn.classList.toggle("added", added);
  txt.textContent = added ? "Listede" : "Kıyasla";
}

function renderComparePills() {
  const container = document.getElementById("compare-pills");
  container.innerHTML = state.compareList
    .map(
      (loc, idx) => `
      <span class="compare-pill">
        <button type="button" class="compare-pill-label" data-index="${idx}" title="Karneyi görmek için tıkla">${escapeHtml(loc.label)}</button>
        <button type="button" class="pill-remove" data-index="${idx}" aria-label="Kaldır">×</button>
      </span>
    `
    )
    .join("");

  container.querySelectorAll(".compare-pill-label").forEach((btn) => {
    btn.addEventListener("click", () => {
      const loc = state.compareList[Number(btn.dataset.index)];
      if (loc) openLocationFromCompare(loc);
    });
  });

  container.querySelectorAll(".pill-remove").forEach((btn) => {
    btn.addEventListener("click", () => removeFromCompare(Number(btn.dataset.index)));
  });
}

async function fetchAndRenderComparison() {
  if (state.compareList.length < 2) return;
  const reqId = ++compareRequestSeq;

  try {
    const res = await fetch(`${API_BASE}/api/compare`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        locations: state.compareList,
        radius_meters: state.radius,
        weights: state.weights,
        scale_scope: state.scaleScope,
      }),
    });

    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (reqId !== compareRequestSeq) return;
    renderComparisonTable(data);
  } catch (err) {
    if (reqId !== compareRequestSeq) return;
    console.error("Karşılaştırma alınamadı:", err);
    document.getElementById("compare-empty").hidden = true;
    document.getElementById("compare-summary-banner").hidden = false;
    document.getElementById("compare-summary-text").textContent =
      "Karşılaştırma verileri şu an yüklenemedi. Lütfen tekrar dene.";
  }
}

function renderComparisonTable(data) {
  document.getElementById("compare-empty").hidden = true;
  document.getElementById("compare-summary-banner").hidden = false;
  document.getElementById("compare-table-wrap").hidden = false;
  document.getElementById("compare-summary-text").textContent = data.comparison_summary;

  const locations = data.locations || [];
  const table = document.getElementById("compare-table");

  const maxOverall = Math.max(...locations.map((l) => l.overall_score));
  const hasOverallWinner =
    maxOverall > 0 && locations.filter((l) => l.overall_score === maxOverall).length < locations.length;

  const headerRow = `
    <thead>
      <tr>
        <th>Kriter (${Math.round(data.radius_meters)} m)</th>
        ${locations
          .map(
            (l, idx) =>
              `<th>
                 <button type="button" class="compare-th-btn" data-index="${idx}" title="Bu konumun karnesine git">
                   <span>${escapeHtml(l.label)}</span>
                   <span aria-hidden="true">↗</span>
                 </button>
               </th>`
          )
          .join("")}
      </tr>
    </thead>
  `;

  const overallRow = `
    <tr class="compare-row-hero">
      <td>Genel Puan</td>
      ${locations
        .map((l) => {
          const isBest = hasOverallWinner && l.overall_score === maxOverall;
          return `<td class="${isBest ? "cell-best" : ""}">${l.overall_score} / 100<span class="cell-sub">${l.total_pois_found} mekan</span></td>`;
        })
        .join("")}
    </tr>
  `;

  const catRows = Object.entries(CATEGORY_META)
    .map(([key, meta]) => {
      const activeScores = locations
        .filter((l) => !l.categories[key]?.excluded)
        .map((l) => l.categories[key]?.score ?? 0);
      const maxCat = activeScores.length > 0 ? Math.max(...activeScores) : 0;

      return `
        <tr>
          <td>
            <span style="display:inline-flex;align-items:center;gap:8px;font-weight:500;">
              <span class="cat-dot" style="background:${meta.color}"></span>
              ${escapeHtml(meta.label)}
            </span>
          </td>
          ${locations
            .map((l) => {
              const cat = l.categories[key];
              if (cat && cat.excluded) {
                return `<td><span class="cell-muted">Muaf</span><span class="cell-sub">Durak verisi yok</span></td>`;
              }
              const isBest =
                cat.score === maxCat &&
                maxCat > 0 &&
                activeScores.filter((s) => s === maxCat).length < activeScores.length;
              return `<td class="${isBest ? "cell-best" : ""}">${cat.score}<span class="cell-sub">${cat.count} mekan</span></td>`;
            })
            .join("")}
        </tr>
      `;
    })
    .join("");

  table.innerHTML = `${headerRow}<tbody>${overallRow}${catRows}</tbody>`;

  table.querySelectorAll(".compare-th-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const loc = state.compareList[Number(btn.dataset.index)];
      if (loc) openLocationFromCompare(loc);
    });
  });
}

function initFeedbackModal() {
  const modal = document.getElementById("feedback-modal");
  const openBtn = document.getElementById("btn-open-feedback");
  const closeBtn = document.getElementById("btn-close-feedback");
  const cancelBtn = document.getElementById("btn-cancel-feedback");
  const form = document.getElementById("feedback-form");
  const emailInput = document.getElementById("feedback-email");
  const submitBtn = document.getElementById("feedback-submit");
  const statusEl = document.getElementById("feedback-status");

  let closeTimer = null;

  function closeModal() {
    clearTimeout(closeTimer);
    modal.hidden = true;
    statusEl.hidden = true;
    statusEl.classList.remove("error");
  }

  openBtn.addEventListener("click", () => {
    clearTimeout(closeTimer);
    document.getElementById("feedback-location").value = `${state.label} (${state.lat.toFixed(4)}, ${state.lon.toFixed(4)})`;
    document.getElementById("feedback-note").value = "";
    statusEl.hidden = true;
    statusEl.classList.remove("error");
    modal.hidden = false;
  });

  closeBtn.addEventListener("click", closeModal);
  cancelBtn.addEventListener("click", closeModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.hidden) closeModal();
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = emailInput.value.trim();
    const note = document.getElementById("feedback-note").value.trim();
    if (!email || note.length < 5) {
      statusEl.textContent = "Lütfen geçerli bir e-posta ve en az 5 karakterlik mesaj yaz.";
      statusEl.classList.add("error");
      statusEl.hidden = false;
      return;
    }

    submitBtn.disabled = true;
    submitBtn.textContent = "Gönderiliyor...";
    statusEl.hidden = true;
    statusEl.classList.remove("error");

    try {
      const res = await fetch(`${API_BASE}/api/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email,
          feedback_type: document.getElementById("feedback-type").value,
          message: note,
          location: state.label,
          lat: state.lat,
          lon: state.lon,
        }),
      });
      let data = {};
      try {
        data = await res.json();
      } catch {
        data = {};
      }
      if (!res.ok) {
        let errMsg = `HTTP ${res.status}`;
        if (typeof data.detail === "string" && data.detail.trim()) {
          errMsg = data.detail;
        } else if (Array.isArray(data.detail) && data.detail.length > 0) {
          errMsg = "Lütfen geçerli bir e-posta adresi ve en az 5 karakterlik bir mesaj gir.";
        }
        throw new Error(errMsg);
      }

      statusEl.textContent = data.message || "Mesajın iletildi. Teşekkürler!";
      statusEl.hidden = false;
      closeTimer = setTimeout(closeModal, 1400);
    } catch (err) {
      statusEl.textContent = err.message || "Gönderim sırasında bir hata oluştu, lütfen tekrar dene.";
      statusEl.classList.add("error");
      statusEl.hidden = false;
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Gönder";
    }
  });
}

document.addEventListener("DOMContentLoaded", async () => {
  loadStateFromUrl();
  initMap();
  initMapModeSwitch();
  initSliders();
  initSearch();
  initRadiusControl();
  initScaleScopeControl();
  initShareButton();
  initPdfDownloadButton();
  initCommuteDestinationControl();
  initTabsAndCompare();
  initFeedbackModal();

  if (state.isAnitkabirDefault) {
    renderAnitkabirLanding();
  } else {
    fetchAndRenderDemographics(state.lat, state.lon, state.label);
    fetchAndRenderCommute(state.lat, state.lon);
    if (isCoordinateLabel(state.label)) {
      resolveReadableAddress(state.lat, state.lon).then((readable) =>
        updateResolvedLabel(state.lat, state.lon, readable)
      );
    }
    await fetchAndRenderScore();
  }
});
