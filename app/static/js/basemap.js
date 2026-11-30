/* ============================================================
   Orbit basemap
   ------------------------------------------------------------
   Basemap engine for WRONGWAY.

   The default is a light, low-saturation street map: the product is read as
   a map of roads, so road geometry and place names lead. Satellite imagery
   is one switch away, and when it is selected it comes from orbit:

     1. Esri World Imagery (Maxar / GeoEye / Earthstar) — best detail
     2. Esri Clarity mirror — same service, separate CDN path
     3. Copernicus Sentinel-2 cloudless mosaic (ESA, 10 m, EOX)

   If a provider is blocked on the network the module fails over on
   its own, and if every orbital source is unreachable it degrades to
   the street map with a printed reason instead of an empty grey box.

   It also owns the instrument HUD: which sensor is on screen, the eye
   altitude implied by the current zoom, and the coordinate under the
   cursor. Nothing here is decorative — each number is computed.
   ============================================================ */
window.OrbitsBasemap = (function () {
  "use strict";

  var EARTH_CIRCUMFERENCE_M = 40075016.686;
  var VERTICAL_FOV_DEGREES = 50;

  var SATELLITE = [
    {
      id: "esri-world-imagery",
      label: "Esri World Imagery",
      sensor: "Maxar · GeoEye · Earthstar",
      url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      attribution:
        'Imagery &copy; <a href="https://www.esri.com/">Esri</a>, Maxar, Earthstar Geographics',
      maxNativeZoom: 19,
    },
    {
      id: "esri-clarity",
      label: "Esri Clarity mirror",
      sensor: "Maxar · community mosaic",
      url: "https://clarity.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      attribution: 'Imagery &copy; <a href="https://www.esri.com/">Esri</a> — Clarity',
      maxNativeZoom: 19,
    },
    {
      id: "sentinel-2",
      label: "Copernicus Sentinel-2",
      sensor: "ESA · cloudless 10 m mosaic",
      url: "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/g/{z}/{y}/{x}.jpg",
      attribution:
        'Sentinel-2 cloudless &copy; <a href="https://s2maps.eu">EOX</a> (ESA Copernicus)',
      maxNativeZoom: 14,
    },
  ];

  /* Light basemaps, in order of preference. Positron draws road geometry and
     place names without competing colour, which keeps report markers and
     hotspot circles the strongest marks on the map. OpenStreetMap is the
     fallback if the light style cannot be reached. */
  var STREET_PROVIDERS = [
    {
      id: "esri-light-gray",
      label: "Esri Light Gray",
      url: "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
      maxNativeZoom: 16,
      attribution:
        'Basemap &copy; <a href="https://www.esri.com/">Esri</a>, HERE, Garmin, &copy; OpenStreetMap contributors',
      labels:
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
      labelsAttribution: "Labels &copy; Esri",
    },
    {
      id: "osm",
      label: "OpenStreetMap",
      url: "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
      subdomains: "abc",
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    },
  ];

  var streetIndex = 0;

  var LABELS_URL =
    "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}";

  /* Satellite is left in true colour; the night treatment is a cold,
     pulled-down grade that keeps roads and roofs legible after dark. */
  var NIGHT_TINT = "brightness(0.62) contrast(1.26) saturate(0.6) hue-rotate(-12deg)";
  var STREET_TINT = "saturate(0.42) contrast(0.94) brightness(1.06)";

  function metresPerPixel(lat, zoom) {
    var safeLat = Math.max(-85, Math.min(85, lat || 0));
    return (
      (EARTH_CIRCUMFERENCE_M * Math.cos((safeLat * Math.PI) / 180)) /
      Math.pow(2, zoom + 8)
    );
  }

  /* Eye altitude for the current view: ground resolution × viewport height,
     converted through the (assumed 50°) vertical field of view. It reads like
     the altitude of the camera that would produce this frame. */
  function eyeAltitudeLabel(map) {
    var res = metresPerPixel(map.getCenter().lat, map.getZoom());
    var altitude = (res * map.getSize().y) / (2 * Math.tan(((VERTICAL_FOV_DEGREES / 2) * Math.PI) / 180));
    if (!isFinite(altitude) || altitude <= 0) return "—";
    if (altitude >= 1000) return (altitude / 1000).toFixed(altitude >= 10000 ? 0 : 1) + " km";
    return Math.round(altitude) + " m";
  }

  function buildHud(map) {
    var el = L.DomUtil.create("div", "map-hud");
    el.setAttribute("aria-hidden", "true");
    el.innerHTML =
      '<div class="map-hud-row"><span class="map-hud-key">source</span>' +
      '<b data-hud="source">—</b></div>' +
      '<div class="map-hud-row"><span class="map-hud-key">eye alt</span>' +
      '<b data-hud="alt">—</b></div>' +
      '<div class="map-hud-row"><span class="map-hud-key">cursor</span>' +
      '<b data-hud="cursor">—</b></div>' +
      '<div class="map-hud-note" data-hud="note" hidden></div>';
    map.getContainer().appendChild(el);
    L.DomEvent.disableClickPropagation(el);

    var source = el.querySelector('[data-hud="source"]');
    var alt = el.querySelector('[data-hud="alt"]');
    var cursor = el.querySelector('[data-hud="cursor"]');
    var note = el.querySelector('[data-hud="note"]');
    var noteTimer = null;

    return {
      element: el,
      setSource: function (provider) {
        source.textContent = provider.sensor || provider.label;
        source.title = provider.label;
      },
      refreshAltitude: function () {
        alt.textContent = eyeAltitudeLabel(map);
      },
      setCursor: function (latlng) {
        cursor.textContent = latlng
          ? latlng.lat.toFixed(5) + ", " + latlng.lng.toFixed(5)
          : "—";
      },
      note: function (message) {
        note.textContent = message;
        note.hidden = !message;
        clearTimeout(noteTimer);
        if (message) {
          noteTimer = setTimeout(function () {
            note.hidden = true;
          }, 9000);
        }
      },
    };
  }

  function install(map, options) {
    var opts = options || {};
    var startIndex = Math.max(0, Math.min(opts.start || 0, SATELLITE.length - 1));
    var providerIndex = startIndex;
    var mode = "street";
    var night = !!opts.night;
    var exhausted = false;

    var satelliteLayer = null;
    var labelLayer = null;
    var streetLayer = null;
    var streetLabelLayer = null;

    var hud = opts.hud === false ? null : buildHud(map);

    /* ---- switch control ------------------------------------------------ */
    var switcher = L.DomUtil.create("div", "basemap-switch");
    switcher.setAttribute("role", "group");
    switcher.setAttribute("aria-label", "Map imagery");
    switcher.innerHTML =
      '<button type="button" data-base="street" aria-pressed="true">Map</button>' +
      '<button type="button" data-base="satellite" aria-pressed="false">Satellite</button>' +
      '<button type="button" data-night aria-pressed="false" title="Applies to satellite imagery only">Night</button>';

    if (opts.mount) {
      switcher.className += " basemap-switch--inline";
      opts.mount.appendChild(switcher);
    } else {
      switcher.className += " basemap-switch--overlay" + (opts.compact ? " basemap-switch--compact" : "");
      map.getContainer().appendChild(switcher);
    }
    L.DomEvent.disableClickPropagation(switcher);

    function paintSwitcher() {
      Array.prototype.forEach.call(
        switcher.querySelectorAll("button"),
        function (button) {
          if (button.hasAttribute("data-night")) {
            // The night grade only exists for orbital imagery. In map mode the
            // control is disabled rather than pretending to do something.
            var orbital = mode === "satellite";
            button.disabled = !orbital;
            button.setAttribute("aria-pressed", String(orbital && night));
            button.classList.toggle("is-active", orbital && night);
            return;
          }
          var active = button.getAttribute("data-base") === mode;
          button.setAttribute("aria-pressed", String(active));
          button.classList.toggle("is-active", active);
        }
      );
    }

    /* ---- layers -------------------------------------------------------- */
    function applyTint() {
      var pane = map.getPane("tilePane");
      if (!pane) return;
      if (mode === "street") {
        pane.style.filter = STREET_TINT;
      } else {
        pane.style.filter = night ? NIGHT_TINT : "none";
      }
    }

    function buildSatellite() {
      var provider = SATELLITE[providerIndex];
      var layer = L.tileLayer(provider.url, {
        maxZoom: 19,
        maxNativeZoom: provider.maxNativeZoom,
        minZoom: 2,
        attribution: provider.attribution,
        className: "basemap-satellite",
      });

      var loaded = 0;
      var failed = 0;
      layer.on("tileload", function () {
        loaded += 1;
      });
      layer.on("tileerror", function () {
        failed += 1;
        if (loaded === 0 && failed >= 4) failover(provider);
      });
      if (hud) hud.setSource(provider);
      return layer;
    }

    function buildLabels() {
      return L.tileLayer(LABELS_URL, {
        maxZoom: 19,
        attribution: "Labels &copy; Esri",
        pane: "tilePane",
      });
    }

    function buildStreet() {
      var provider = STREET_PROVIDERS[streetIndex];
      var layer = L.tileLayer(provider.url, {
        maxZoom: 19,
        maxNativeZoom: provider.maxNativeZoom || 19,
        subdomains: provider.subdomains || "abc",
        attribution: provider.attribution,
      });

      var loaded = 0;
      var failed = 0;
      layer.on("tileload", function () {
        loaded += 1;
      });
      layer.on("tileerror", function () {
        failed += 1;
        if (loaded > 0 || failed < 4 || streetIndex >= STREET_PROVIDERS.length - 1) return;
        streetIndex += 1;
        var previous = streetLayer;
        streetLayer = buildStreet();
        if (mode === "street") {
          if (previous && map.hasLayer(previous)) map.removeLayer(previous);
          streetLayer.addTo(map);
          applyTint();
          syncStreetLabels(STREET_PROVIDERS[streetIndex]);
        }
        if (hud) {
          hud.setSource(streetSource());
          hud.note(
            provider.label +
              " did not answer — now reading " +
              STREET_PROVIDERS[streetIndex].label +
              "."
          );
        }
      });
      return layer;
    }

    function streetSource() {
      var provider = STREET_PROVIDERS[streetIndex];
      return { label: provider.label, sensor: provider.label };
    }

    /* A light base without a label layer is just grey shapes. The reference
       layer carries street and place names; providers that bake labels into
       their tiles (OpenStreetMap) skip it. */
    function syncStreetLabels(provider) {
      if (mode === "street" && provider.labels) {
        if (!streetLabelLayer) {
          streetLabelLayer = L.tileLayer(provider.labels, {
            maxZoom: 19,
            maxNativeZoom: provider.maxNativeZoom || 19,
            attribution: provider.labelsAttribution || "",
          });
        }
        if (!map.hasLayer(streetLabelLayer)) streetLabelLayer.addTo(map);
        streetLabelLayer.bringToFront();
      } else if (streetLabelLayer && map.hasLayer(streetLabelLayer)) {
        map.removeLayer(streetLabelLayer);
      }
    }

    function failover(failedProvider) {
      if (exhausted) return;
      if (SATELLITE[providerIndex] !== failedProvider) return;

      if (providerIndex < SATELLITE.length - 1) {
        providerIndex += 1;
        var previous = satelliteLayer;
        satelliteLayer = buildSatellite();
        if (mode === "satellite") {
          if (previous && map.hasLayer(previous)) map.removeLayer(previous);
          satelliteLayer.addTo(map);
          if (labelLayer) labelLayer.bringToFront();
          applyTint();
        }
        if (hud) {
          hud.note(
            failedProvider.label +
              " did not answer — now reading " +
              SATELLITE[providerIndex].label +
              "."
          );
        }
        return;
      }

      exhausted = true;
      if (hud) {
        hud.note(
          "Orbital imagery is unreachable on this network — showing the street map. The pin and coordinates still work."
        );
      }
      setMode("street");
    }

    function ensureLayers() {
      if (!satelliteLayer) satelliteLayer = buildSatellite();

      if (mode === "satellite") {
        if (!map.hasLayer(satelliteLayer)) satelliteLayer.addTo(map);
        if (opts.labels !== false) {
          if (!labelLayer) labelLayer = buildLabels();
          if (!map.hasLayer(labelLayer)) labelLayer.addTo(map);
          labelLayer.bringToFront();
        }
        if (streetLayer && map.hasLayer(streetLayer)) map.removeLayer(streetLayer);
      } else {
        if (!streetLayer) streetLayer = buildStreet();
        if (!map.hasLayer(streetLayer)) streetLayer.addTo(map);
        if (satelliteLayer && map.hasLayer(satelliteLayer)) map.removeLayer(satelliteLayer);
        if (labelLayer && map.hasLayer(labelLayer)) map.removeLayer(labelLayer);
      }
      applyTint();
      paintSwitcher();
      syncStreetLabels(STREET_PROVIDERS[streetIndex]);
      if (hud) {
        hud.setSource(mode === "street" ? streetSource() : SATELLITE[providerIndex]);
      }
    }

    function setMode(next) {
      mode = next === "street" ? "street" : "satellite";
      ensureLayers();
    }

    function setNight(on) {
      night = !!on;
      applyTint();
      paintSwitcher();
    }

    switcher.addEventListener("click", function (event) {
      var button = event.target.closest("button");
      if (!button) return;
      if (button.hasAttribute("data-night")) {
        setNight(!night);
      } else {
        setMode(button.getAttribute("data-base"));
      }
    });

    /* ---- HUD wiring ---------------------------------------------------- */
    if (hud) {
      map.on("mousemove", function (event) {
        hud.setCursor(event.latlng);
      });
      map.on("mouseout", function () {
        hud.setCursor(null);
      });
      map.on("move zoom zoomend resize", function () {
        hud.refreshAltitude();
      });
      hud.refreshAltitude();
    }

    if (opts.scale) {
      L.control
        .scale({ metric: true, imperial: false, position: "bottomright", maxWidth: 120 })
        .addTo(map);
    }

    ensureLayers();

    return {
      setMode: setMode,
      getMode: function () {
        return mode;
      },
      setNight: setNight,
      toggleNight: function () {
        setNight(!night);
      },
      provider: function () {
        return SATELLITE[providerIndex];
      },
      hud: hud,
      layers: function () {
        return { satellite: satelliteLayer, labels: labelLayer, street: streetLayer };
      },
    };
  }

  return {
    install: install,
    providers: SATELLITE,
    metresPerPixel: metresPerPixel,
    eyeAltitudeLabel: eyeAltitudeLabel,
  };
})();
