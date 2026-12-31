(function () {
  var c = document.getElementById("zc"), ctx = c.getContext("2d"), field = document.getElementById("polygon"), pts = JSON.parse(field.value || "[]"), img = new Image(), drag = -1, edit = window.ZONE_EDIT;
  c.width = 960; c.height = 540;
  function size() { if (img.naturalWidth) { c.width = img.naturalWidth; c.height = img.naturalHeight; } }
  function draw() {
    ctx.clearRect(0, 0, c.width, c.height);
    if (img.complete && img.naturalWidth) ctx.drawImage(img, 0, 0, c.width, c.height);
    else { ctx.strokeStyle = "#c5cedb"; for (var i = 1; i < 10; i++) { ctx.beginPath(); ctx.moveTo(i * c.width / 10, 0); ctx.lineTo(i * c.width / 10, c.height); ctx.moveTo(0, i * c.height / 10); ctx.lineTo(c.width, i * c.height / 10); ctx.stroke(); } }
    if (pts.length) {
      ctx.beginPath(); pts.forEach(function (p, i) { var x = p[0] * c.width, y = p[1] * c.height; i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }); ctx.closePath();
      ctx.fillStyle = "rgba(214,69,69,0.30)"; ctx.fill(); ctx.strokeStyle = "#d64545"; ctx.lineWidth = Math.max(3, c.width / 300); ctx.stroke();
      pts.forEach(function (p) { ctx.beginPath(); ctx.arc(p[0] * c.width, p[1] * c.height, Math.max(6, c.width / 150), 0, 7); ctx.fillStyle = "#fff"; ctx.fill(); ctx.stroke(); });
    }
    field.value = JSON.stringify(pts);
  }
  function pos(e) { var r = c.getBoundingClientRect(); return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))]; }
  function near(p) { var r = c.getBoundingClientRect(), best = -1; pts.forEach(function (q, i) { if (Math.hypot((q[0] - p[0]) * r.width, (q[1] - p[1]) * r.height) < 12) best = i; }); return best; }
  if (edit) {
    c.addEventListener("mousedown", function (e) { var p = pos(e), i = near(p); if (i >= 0) drag = i; else { pts.push(p); draw(); } });
    c.addEventListener("mousemove", function (e) { if (drag >= 0) { pts[drag] = pos(e); draw(); } });
    window.addEventListener("mouseup", function () { drag = -1; });
    document.getElementById("undo").onclick = function () { pts.pop(); draw(); };
    document.getElementById("clear").onclick = function () { pts = []; draw(); };
  }
  function ref() {
    var s = document.getElementById("site").value, cam = document.getElementById("cam").value, note = document.getElementById("refnote");
    img = new Image(); img.onload = function () { size(); draw(); note.textContent = "Reference image: the latest real " + (cam ? "camera frame or analysis image" : "analysis image") + " for this site. Detection boxes in it are only a guide."; };
    img.onerror = function () { c.width = 960; c.height = 540; draw(); note.textContent = "No reference image yet for this site. Upload or capture something first to draw on a real view. Until then you can draw on a blank grid (coordinates are fractions of the frame)."; };
    img.src = window.REF + "?site=" + s + (cam ? "&camera=" + cam : "") + "&t=" + Date.now();
  }
  if (document.getElementById("site")) { document.getElementById("site").onchange = ref; document.getElementById("cam").onchange = ref; ref(); } draw();
})();
