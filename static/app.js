document.querySelectorAll("canvas[data-chart]").forEach(function (c) {
  var cfg = JSON.parse(c.dataset.chart);
  cfg.options = Object.assign({responsive: true, plugins: {legend: {display: cfg.type !== "bar"}}}, cfg.options || {});
  new Chart(c, cfg);
});
