/*
 * tank3d.js -- a small 3D viewer written for this project (no outside library).
 *
 * It draws the "scene" made by tank_geometry.py on an HTML canvas.
 *
 * How it works, in four steps:
 *   1. ROTATE   each 3D point (x, y, z) by two angles: "yaw" (turning around the
 *               vertical axis) and "pitch" (tilting toward the viewer).
 *   2. PROJECT  the rotated point onto the flat screen with a simple perspective:
 *               things further away are drawn a little smaller.
 *   3. SORT     all polygons from far to near and paint them in that order, so near
 *               parts cover far parts (the "painter's algorithm").
 *   4. SHADE    each polygon by how much it faces a fixed light, so the round
 *               shapes look round.
 *
 * Measurements (scene.dims, scene.labels) are drawn last, on top, and always turned to
 * face the screen, so they can be read from any angle.
 *
 * Mouse: drag to rotate, scroll to zoom. Touch: drag with one finger.
 */
function TankViewer(canvas, scene) {
  var ctx = canvas.getContext('2d');
  var yaw = 0.7, pitch = 0.35, zoom = 1.0, show = true;
  var light = norm([0.4, -0.6, 0.7]);
  var midZ = scene.height / 2;

  function norm(v) { var l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; }

  // Step 1: rotate a point (around the tank's mid-height so it spins in place)
  function rotate(p) {
    var x = p[0], y = p[1], z = p[2] - midZ;
    var cy = Math.cos(yaw), sy = Math.sin(yaw);
    var x1 = x * cy - y * sy, y1 = x * sy + y * cy;            // turn around the vertical axis
    var cp = Math.cos(pitch), sp = Math.sin(pitch);
    var y2 = y1 * cp - z * sp, z2 = y1 * sp + z * cp;          // tilt toward the viewer
    return [x1, y2, z2];                                       // y2 = depth (bigger = further away)
  }

  // Step 2: rotated point -> screen pixel
  function project(r, scale, cx, cy) {
    var dist = scene.height * 3;                               // camera distance
    var f = dist / (dist + r[1]);                              // perspective factor
    return [cx + r[0] * scale * f, cy - r[2] * scale * f];
  }

  function shade(hex, k, alpha) {
    var n = parseInt(hex.slice(1), 16);
    var r = Math.round(((n >> 16) & 255) * k), g = Math.round(((n >> 8) & 255) * k), b = Math.round((n & 255) * k);
    return 'rgba(' + r + ',' + g + ',' + b + ',' + alpha + ')';
  }

  function draw() {
    var w = canvas.clientWidth, h = canvas.clientHeight, dpr = window.devicePixelRatio || 1;
    canvas.width = w * dpr; canvas.height = h * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    var scale = zoom * Math.min(w / (scene.radius * 2.6), h / (scene.height * 1.25));
    var cx = w / 2, cy = h / 2;

    // Collect every polygon with its depth and shading (steps 1, 2, 4)
    var items = [];
    scene.parts.forEach(function (part) {
      part.polys.forEach(function (poly) {
        var rot = poly.map(rotate);
        var a = rot[0], b = rot[1], c = rot[2];
        var u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
        var nrm = norm([u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]);
        var lit = 0.55 + 0.45 * Math.abs(nrm[0] * light[0] + nrm[1] * light[1] + nrm[2] * light[2]);
        var depth = rot.reduce(function (s, p) { return s + p[1]; }, 0) / rot.length;
        items.push({ pts: rot.map(function (p) { return project(p, scale, cx, cy); }), depth: depth,
                     fill: shade(part.color, lit, part.alpha) });
      });
    });
    scene.lines.forEach(function (line) {
      var rot = line.pts.map(rotate);
      for (var i = 0; i < rot.length - 1; i++) {
        items.push({ line: [project(rot[i], scale, cx, cy), project(rot[i + 1], scale, cx, cy)],
                     depth: (rot[i][1] + rot[i + 1][1]) / 2, color: line.color });
      }
    });

    // Step 3: far to near
    items.sort(function (p, q) { return q.depth - p.depth; });
    items.forEach(function (it) {
      ctx.beginPath();
      if (it.line) {
        ctx.moveTo(it.line[0][0], it.line[0][1]); ctx.lineTo(it.line[1][0], it.line[1][1]);
        ctx.strokeStyle = it.color; ctx.lineWidth = 2.5; ctx.stroke();
      } else {
        ctx.moveTo(it.pts[0][0], it.pts[0][1]);
        for (var i = 1; i < it.pts.length; i++) ctx.lineTo(it.pts[i][0], it.pts[i][1]);
        ctx.closePath(); ctx.fillStyle = it.fill; ctx.fill();
      }
    });
    measures(scale, cx, cy);
  }

  // A point at sideways offset r (to the right of the axis on screen) and height z
  function side(r, z) { return project(rotate([r * Math.cos(yaw), -r * Math.sin(yaw), z]), scale0, cx0, cy0); }
  var scale0, cx0, cy0;
  function tag(text, x, y, align) {
    ctx.font = '12px system-ui, sans-serif';
    var w = ctx.measureText(text).width + 8, x0 = align === 'right' ? x - w : align === 'center' ? x - w / 2 : x;
    ctx.fillStyle = 'rgba(255,255,255,0.88)'; ctx.fillRect(x0, y - 9, w, 18);
    ctx.fillStyle = '#16202b'; ctx.fillText(text, x0 + 4, y + 4);
  }
  function seg(a, b) { ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke(); }
  function measures(scale, cx, cy) {
    if (!show) return;
    scale0 = scale; cx0 = cx; cy0 = cy;
    ctx.strokeStyle = '#2b3a4a'; ctx.lineWidth = 1.2;
    (scene.dims || []).forEach(function (d) {
      var a, b;
      if (d.dia !== undefined) { a = side(-d.r, d.dia); b = side(d.r, d.dia); }
      else { a = side(d.r, d.z[0]); b = side(d.r, d.z[1]); }
      seg(a, b);
      var dx = b[0] - a[0], dy = b[1] - a[1], l = Math.hypot(dx, dy) || 1, px = -dy / l * 5, py = dx / l * 5;
      seg([a[0] - px, a[1] - py], [a[0] + px, a[1] + py]); seg([b[0] - px, b[1] - py], [b[0] + px, b[1] + py]);
      var mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
      if (d.dia !== undefined) tag(d.text, mx, my - 14, 'center');
      else {                                    // along the line, like a drawing, on its outer side
        ctx.save(); ctx.translate(mx + (d.r < 0 ? -12 : 12), my); ctx.rotate(-Math.PI / 2);
        tag(d.text, 0, 0, 'center'); ctx.restore();
      }
    });
    (scene.labels || []).forEach(function (t) {
      var p = t.p ? project(rotate(t.p), scale0, cx0, cy0) : side(t.r, t.z);
      ctx.fillStyle = '#16202b'; ctx.beginPath(); ctx.arc(p[0], p[1], 3, 0, 7); ctx.fill();
      seg(p, [p[0] + 18, p[1] - 10]); tag(t.text, p[0] + 20, p[1] - 10, 'left');
    });
  }

  // Mouse and touch controls
  var dragging = false, lastX = 0, lastY = 0;
  function start(x, y) { dragging = true; lastX = x; lastY = y; }
  function move(x, y) {
    if (!dragging) return;
    yaw += (x - lastX) * 0.01;
    pitch = Math.max(-1.2, Math.min(1.2, pitch + (y - lastY) * 0.01));
    lastX = x; lastY = y; draw();
  }
  canvas.addEventListener('mousedown', function (e) { start(e.clientX, e.clientY); });
  window.addEventListener('mousemove', function (e) { move(e.clientX, e.clientY); });
  window.addEventListener('mouseup', function () { dragging = false; });
  canvas.addEventListener('touchstart', function (e) { start(e.touches[0].clientX, e.touches[0].clientY); }, { passive: true });
  canvas.addEventListener('touchmove', function (e) { move(e.touches[0].clientX, e.touches[0].clientY); e.preventDefault(); }, { passive: false });
  canvas.addEventListener('touchend', function () { dragging = false; });
  canvas.addEventListener('wheel', function (e) {
    e.preventDefault();
    zoom = Math.max(0.4, Math.min(4, zoom * (e.deltaY < 0 ? 1.1 : 0.9)));
    draw();
  }, { passive: false });
  window.addEventListener('resize', draw);
  // printing: a canvas does not print reliably, so a picture of the current view is printed instead
  window.addEventListener('beforeprint', function () {
    var img = canvas.nextElementSibling;
    if (!img || img.className !== 'print3d') {
      img = document.createElement('img'); img.className = 'print3d'; img.alt = 'tank drawing';
      canvas.parentNode.insertBefore(img, canvas.nextSibling);
    }
    img.src = canvas.toDataURL('image/png');
  });

  draw();
  canvas.addEventListener('dblclick', function () { show = !show; draw(); });     // double-click hides the measurements
  return { redraw: draw, setScene: function (s) { scene = s; midZ = s.height / 2; draw(); },
           measurements: function (on) { show = on; draw(); } };
}
