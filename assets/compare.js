/* Data page: today beside 2001, 2008 and 2020. Draws the lines compare.py calculated; nothing is calculated here
   except the vertical scale, which fits 2001, 2008 and today, or 2020 too when the box is ticked. */
(function () {
  "use strict";
  var source = document.getElementById("compare-data"), el = document.getElementById("compare-chart");
  if (!source || !el || !window.UW) return;
  var data = JSON.parse(source.textContent), fit = document.getElementById("compare-fit");
  var buttons = Array.prototype.slice.call(document.querySelectorAll("[data-compare]"));
  var current = data.views[0].id;
  var DASH = { "Today": "solid", "2001": "dash", "2008": "dot", "2020": "dashdot" };
  var months = [];
  for (var m = data.from; m <= data.to; m++) months.push(m);

  function view() { return data.views.filter(function (v) { return v.id === current; })[0]; }
  function suffix(v) { return v.unit === "%" ? "%" : v.unit === "points" ? " pts" : " wks"; }
  function range(v) {
    var all = [];
    Object.keys(v.lines).forEach(function (e) {
      if (e !== "2020" || fit.checked) v.lines[e].forEach(function (y) { if (y !== null) all.push(y); });
    });
    var lo = Math.min.apply(null, all.concat(0)), hi = Math.max.apply(null, all.concat(0)), pad = (hi - lo) * 0.08;
    return [lo - pad, hi + pad];
  }
  function draw() {
    var v = view(), t = window.UW.themes[window.UW.themeName()], y = range(v), traces = [], notes = [];
    var phone = window.matchMedia("(max-width: 759px)").matches, s = suffix(v), f = "%{y:+." + v.decimals + "f}" + s;
    ["2001", "2008", "2020", "Today"].forEach(function (e) {
      var color = e === "Today" ? t.accent : e === "2020" ? t.greys[1] : t.greys[0];
      traces.push({ x: months, y: v.lines[e], name: e, mode: "lines", connectgaps: false, meta: { episode: e },
                    line: { color: color, dash: DASH[e], width: e === "Today" ? 3.5 : 2 },
                    hovertemplate: f + "<extra>" + e + "</extra>" });
    });
    traces.push({ x: ["2001", "2008", "2020"].map(function (e) { return data.recession[e]; }),
                  y: ["2001", "2008", "2020"].map(function (e) { return v.lines[e][data.recession[e] - data.from]; }),
                  text: ["2001", "2008", "2020"], mode: "markers", name: "Recession began", cliponaxis: true,
                  marker: { symbol: "diamond", size: 10, color: t.greys[0] }, hovertemplate: "%{text}: recession began<extra></extra>" });
    var last = v.lines.Today.length - 1;
    while (last > 0 && v.lines.Today[last] === null) last--;
    notes.push({ x: months[last], y: v.lines.Today[last], text: "Today", ax: 16, ay: v.worst === "max" ? -24 : 24,
                 arrowcolor: t.accent, font: { color: t.text } });
    var y2020 = v.lines["2020"].slice(-data.from).filter(function (n) { return n !== null; });
    var end = v.worst === "max" ? Math.max.apply(null, y2020) : Math.min.apply(null, y2020);
    if (end > y[1] || end < y[0]) {
      notes.push({ x: 4, y: v.worst === "max" ? 1 : 0, yref: "paper", yanchor: v.worst === "max" ? "top" : "bottom",
                   xanchor: "left", showarrow: false, font: { color: t.text }, name: "off-scale", bgcolor: t.bg,
                   text: (phone ? "2020: " : "2020 runs off the scale: ") + (end > 0 ? "+" : "\u2212") + Math.abs(end).toLocaleString("en-US",
                         { minimumFractionDigits: v.decimals, maximumFractionDigits: v.decimals }) + s });
    }
    var layout = {
      height: 380, margin: { l: phone ? 48 : 60, r: 14, t: 8, b: 44 }, paper_bgcolor: t.bg, plot_bgcolor: t.bg,
      font: { family: "system-ui, -apple-system, Segoe UI, Roboto, sans-serif", size: 12, color: t.text },
      hovermode: "x unified", dragmode: false, legend: { orientation: "h", y: 1.02, yanchor: "bottom", x: 0 }, annotations: notes,
      hoverlabel: { bgcolor: t.hoverBg, bordercolor: t.axis, font: { color: t.hoverText } },
      xaxis: { title: { text: "Months since unemployment was lowest" }, dtick: 12, range: [data.from, data.to], fixedrange: true,
               showgrid: false, zeroline: true, zerolinecolor: t.axis, linecolor: t.axis, hoverformat: "d" },
      yaxis: { range: y, ticksuffix: s, gridcolor: t.grid, zeroline: true, zerolinecolor: t.axis, fixedrange: true }
    };
    return window.Plotly.react(el, traces, layout, { responsive: true, displayModeBar: false }).then(function () {
      el.dataset.ready = current;
    });
  }
  function show(id) {
    current = id;
    buttons.forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.compare === id)); });
    document.querySelectorAll("[data-compare-table]").forEach(function (t) { t.hidden = t.dataset.compareTable !== id; });
    return draw();
  }
  buttons.forEach(function (b) { b.addEventListener("click", function () { show(b.dataset.compare); }); });
  fit.addEventListener("change", draw);
  document.addEventListener("uw:theme", draw);
  window.matchMedia("(max-width: 759px)").addEventListener("change", draw);
  document.getElementById("compare-png").addEventListener("click", function () {
    var v = view();
    var layout = Object.assign({}, el.layout, { title: { text: v.name + ": change since unemployment was lowest. History, not a forecast · Unemployment Watch",
      x: 0.01, font: { size: 16 } }, margin: { l: 70, r: 20, t: 80, b: 50 } });
    window.Plotly.toImage({ data: el.data, layout: layout }, { format: "png", width: 1200, height: 600 }).then(function (url) {
      var a = document.createElement("a");
      a.href = url; a.download = "compare_" + v.id + ".png";
      document.body.appendChild(a); a.click(); a.remove();
    });
  });
  show(current);
})();
