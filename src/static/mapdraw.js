/*
 * mapdraw.js -- a small map written for this project (no outside library).
 *
 * The map pictures ("tiles") come from OpenStreetMap: the world is cut into 256 x 256 pixel
 * squares; at zoom z there are 2^z x 2^z of them. To place a point we convert latitude and
 * longitude to "world pixels" with the Web Mercator formula used by all web maps:
 *     x = (lon + 180) / 360 * 256 * 2^z
 *     y = (1 - ln(tan(lat) + 1/cos(lat)) / pi) / 2 * 256 * 2^z
 * and draw only the tiles that cover the screen.
 *
 * On top of the tiles we draw what the engineer adds:
 *   - zones: click the corners of an area, then "Finish zone"
 *   - the water source: one point
 * Mouse: drag to move, wheel or +/- to zoom (smoothly, in small steps). Touch: drag with one finger.
 * Between whole zoom levels the nearest tiles are drawn slightly larger or smaller.
 * Ground levels come from the Open-Meteo elevation service (Copernicus 90 m terrain model).
 */
function MapDraw(canvas, opts) {
  var ctx = canvas.getContext('2d');
  var TILE = 256, MIN_Z = 4, MAX_Z = 18;
  var view = { lat: opts.lat || 26.72, lon: opts.lon || 88.43, z: opts.zoom || 13 };
  var tiles = {};
  var zones = [], source = null, drawing = [], mode = 'pan';
  var onChange = opts.onChange || function () {};

  function worldXY(lat, lon, z) {
    var s = TILE * Math.pow(2, z), r = lat * Math.PI / 180;
    return [(lon + 180) / 360 * s, (1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2 * s];
  }
  function latLon(x, y, z) {
    var s = TILE * Math.pow(2, z), n = Math.PI - 2 * Math.PI * y / s;
    return [180 / Math.PI * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n))), x / s * 360 - 180];
  }
  function size() {
    var w = canvas.clientWidth, h = canvas.clientHeight, dpr = window.devicePixelRatio || 1;
    if (canvas.width !== w * dpr) { canvas.width = w * dpr; canvas.height = h * dpr; }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return [w, h];
  }
  function toScreen(lat, lon) {
    var wh = size(), c = worldXY(view.lat, view.lon, view.z), p = worldXY(lat, lon, view.z);
    return [p[0] - c[0] + wh[0] / 2, p[1] - c[1] + wh[1] / 2];
  }
  function fromScreen(sx, sy) {
    var wh = size(), c = worldXY(view.lat, view.lon, view.z);
    return latLon(c[0] + sx - wh[0] / 2, c[1] + sy - wh[1] / 2, view.z);
  }
  function tile(z, x, y) {
    var n = Math.pow(2, z), key = z + '/' + x + '/' + y;
    x = ((x % n) + n) % n;
    if (y < 0 || y >= n) return null;
    if (!tiles[key]) {
      var img = new Image();
      img.onload = draw;
      img.src = 'https://tile.openstreetmap.org/' + z + '/' + x + '/' + y + '.png';
      tiles[key] = img;
    }
    return tiles[key];
  }

  function poly(pts, fill, stroke, close) {
    if (!pts.length) return;
    ctx.beginPath();
    pts.forEach(function (p, i) { var s = toScreen(p[0], p[1]); if (i) ctx.lineTo(s[0], s[1]); else ctx.moveTo(s[0], s[1]); });
    if (close) ctx.closePath();
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    ctx.strokeStyle = stroke; ctx.lineWidth = 2; ctx.stroke();
  }
  function label(text, lat, lon, color, dy) {
    var s = toScreen(lat, lon); s[1] += dy || 0;
    ctx.font = 'bold 13px Arial'; ctx.textAlign = 'center';
    ctx.lineWidth = 4; ctx.strokeStyle = '#fff'; ctx.strokeText(text, s[0], s[1]);
    ctx.fillStyle = color; ctx.fillText(text, s[0], s[1]);
  }
  function centre(pts) {
    var la = 0, lo = 0;
    pts.forEach(function (p) { la += p[0]; lo += p[1]; });
    return [la / pts.length, lo / pts.length];
  }

  var pending = false;
  function draw() {                       // at most one repaint per screen frame
    if (pending) return;
    pending = true;
    (window.requestAnimationFrame || setTimeout)(function () { pending = false; paint(); });
  }
  function paint() {
    var wh = size(), tz = Math.round(view.z), k = Math.pow(2, view.z - tz), T = TILE * k;
    var c = worldXY(view.lat, view.lon, tz);
    ctx.fillStyle = '#e8e8e8'; ctx.fillRect(0, 0, wh[0], wh[1]);
    var x0 = Math.floor((c[0] - wh[0] / 2 / k) / TILE), x1 = Math.floor((c[0] + wh[0] / 2 / k) / TILE);
    var y0 = Math.floor((c[1] - wh[1] / 2 / k) / TILE), y1 = Math.floor((c[1] + wh[1] / 2 / k) / TILE);
    for (var x = x0; x <= x1; x++) for (var y = y0; y <= y1; y++) {
      var img = tile(tz, x, y);
      if (img && img.complete && img.naturalWidth)
        ctx.drawImage(img, (x * TILE - c[0]) * k + wh[0] / 2, (y * TILE - c[1]) * k + wh[1] / 2, T + 0.5, T + 0.5);
    }
    zones.forEach(function (zn, i) {
      poly(zn.points, 'rgba(43,125,233,0.25)', '#2b7de9', true);
      var m = centre(zn.points); label(zn.name || ('Zone ' + (i + 1)), m[0], m[1], '#174ea6');
    });
    if (drawing.length) {
      poly(drawing, null, '#d93b3b', false);
      drawing.forEach(function (p) { var s = toScreen(p[0], p[1]); ctx.fillStyle = '#d93b3b'; ctx.fillRect(s[0] - 3, s[1] - 3, 6, 6); });
    }
    if (source) {
      var s = toScreen(source.lat, source.lon);
      ctx.fillStyle = '#1f8a4c'; ctx.fillRect(s[0] - 7, s[1] - 7, 14, 14);
      label(source.name, source.lat, source.lon, '#1f8a4c', -12);
    }
  }

  // ---- mouse and touch ----
  var down = null, moved = false;
  function start(x, y) { down = { x: x, y: y, c: worldXY(view.lat, view.lon, view.z) }; moved = false; }
  function move(x, y) {
    if (!down) return;
    var dx = x - down.x, dy = y - down.y;
    if (Math.abs(dx) + Math.abs(dy) > 6) moved = true;
    if (moved) { var ll = latLon(down.c[0] - dx, down.c[1] - dy, view.z); view.lat = ll[0]; view.lon = ll[1]; draw(); }
  }
  function end(x, y) {
    if (down && !moved) click(x, y);
    down = null;
  }
  function click(sx, sy) {
    var ll = fromScreen(sx, sy);
    if (mode === 'zone') { drawing.push([+ll[0].toFixed(5), +ll[1].toFixed(5)]); draw(); }
    else if (mode === 'source') {
      source = { name: (source && source.name) || 'Source', lat: +ll[0].toFixed(5), lon: +ll[1].toFixed(5) };
      mode = 'pan'; draw(); onChange('source', source);
    }
  }
  function local(e) { var r = canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }
  canvas.addEventListener('mousedown', function (e) { var p = local(e); start(p[0], p[1]); });
  window.addEventListener('mousemove', function (e) { if (down) { var p = local(e); move(p[0], p[1]); } });
  window.addEventListener('mouseup', function (e) { if (down) { var p = local(e); end(p[0], p[1]); } });
  canvas.addEventListener('touchstart', function (e) { var p = local(e.touches[0]); start(p[0], p[1]); e.preventDefault(); }, { passive: false });
  canvas.addEventListener('touchmove', function (e) { var p = local(e.touches[0]); move(p[0], p[1]); e.preventDefault(); }, { passive: false });
  canvas.addEventListener('touchend', function (e) { var t = e.changedTouches[0], p = local(t); end(p[0], p[1]); });
  canvas.addEventListener('wheel', function (e) {
    e.preventDefault();
    var d = e.deltaY * (e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 400 : 1);
    var dz = Math.max(-0.35, Math.min(0.35, -d / 400));      // one mouse-wheel notch = about a quarter level
    zoomAt(local(e), dz);
  }, { passive: false });
  canvas.addEventListener('mousemove', function (e) {
    var p = local(e), ll = fromScreen(p[0], p[1]);
    if (opts.onPointer) opts.onPointer(ll[0], ll[1], view.z);
  });
  window.addEventListener('resize', draw);

  function zoomAt(p, dz) {                                   // keep the point under the mouse still
    var before = fromScreen(p[0], p[1]);
    view.z = Math.max(MIN_Z, Math.min(MAX_Z, view.z + dz));
    var after = fromScreen(p[0], p[1]);
    view.lat += before[0] - after[0]; view.lon += before[1] - after[1]; draw();
  }
  var anim = null;
  function zoomBy(d) {                                       // buttons: glide one level in about 0.25 s
    var wh = size(), target = Math.max(MIN_Z, Math.min(MAX_Z, Math.round(view.z) + d)), steps = 8;
    if (anim) clearInterval(anim);
    var step = (target - view.z) / steps;
    anim = setInterval(function () {
      zoomAt([wh[0] / 2, wh[1] / 2], step);
      if (--steps <= 0) { clearInterval(anim); anim = null; view.z = target; draw(); }
    }, 30);
  }

  draw();
  return {
    zoomBy: zoomBy,
    setMode: function (m) { mode = m; if (m !== 'zone') drawing = []; draw(); },
    mode: function () { return mode; },
    goTo: function (lat, lon, z) { view.lat = lat; view.lon = lon; if (z) view.z = z; draw(); },
    finishZone: function () {
      if (drawing.length < 3) return null;
      var zn = { name: 'Zone ' + String.fromCharCode(65 + zones.length), points: drawing };
      zones.push(zn); drawing = []; draw(); onChange('zone', zn);
      return zn;
    },
    undoPoint: function () { drawing.pop(); draw(); },
    removeZone: function (i) { zones.splice(i, 1); draw(); },
    addZone: function (zn) { zones.push({ name: zn.name, points: zn.points }); draw(); },   // restore a saved zone
    setSource: function (s) { source = s ? { name: s.name, lat: s.lat, lon: s.lon } : null; draw(); },
    view: function () { return { lat: view.lat, lon: view.lon, zoom: view.z }; },
    zones: function () { return zones; },
    source: function () { return source; },
    redraw: draw
  };
}

// Ground level (m above sea level) for a list of [lat, lon] points, from Open-Meteo.
function fetchElevations(points) {
  var url = 'https://api.open-meteo.com/v1/elevation?latitude=' + points.map(function (p) { return p[0].toFixed(5); }).join(',') +
            '&longitude=' + points.map(function (p) { return p[1].toFixed(5); }).join(',');
  return fetch(url).then(function (r) { if (!r.ok) throw new Error('elevation service ' + r.status); return r.json(); })
                   .then(function (j) { return j.elevation; });
}
