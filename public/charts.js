// Small chart kit used by the analytics and AI model pages (no libraries).
// Every chart has hover and keyboard-focus details and a plain table view.
"use strict";

// One-hue ramp for "how much" (confusion matrices), light to dark.
const RAMP = ["#cde2fb", "#9ec5f4", "#6da7ec", "#256abf", "#184f95", "#0d366b"];
const SERIES_COLORS = ["#2a78d6", "#eb6834"];

/* A panel with a title and a "Table" switch: the same numbers as plain text. */
function chartPanel(title, subtitle, chartNode, tableNode) {
  const body = h("div", {}, chartNode);
  const head = h("div", { class: "panel-head" },
    h("div", {}, h("h2", {}, title), subtitle ? h("p", { class: "panel-sub" }, subtitle) : null));
  if (tableNode) {
    const button = h("button", { class: "btn btn-quiet btn-small", type: "button", "aria-pressed": "false" }, t("Table"));
    button.addEventListener("click", () => {
      const showTable = button.getAttribute("aria-pressed") !== "true";
      button.setAttribute("aria-pressed", String(showTable));
      button.textContent = showTable ? t("Chart") : t("Table");
      body.replaceChildren(showTable ? h("div", { class: "table-scroll" }, tableNode) : chartNode);
    });
    head.append(button);
  }
  return h("section", { class: "panel" }, head, body);
}

function dataTable(headers, rows, numericFrom = 1) {
  return h("table", { class: "data" },
    h("thead", {}, h("tr", {}, headers.map((text, i) => h("th", { class: i >= numericFrom ? "num" : "" }, text)))),
    h("tbody", {}, rows.map((row) =>
      h("tr", {}, row.map((cell, i) => h("td", { class: i >= numericFrom ? "num" : "" }, cell))))));
}

/* Horizontal bars for a handful of categories. One series, so one colour and
   no legend; the value sits at the tip of every bar.
   options.highlight - label drawn in the accent colour while the others are grey. */
function barList(rows, options = {}) {
  const format = options.format || formatNumber;
  const max = Math.max(...rows.map((row) => row.value), options.max || 0, 1e-9);
  const total = rows.reduce((sum, row) => sum + row.value, 0);
  return h("div", { class: "bars" }, rows.map((row) => {
    const muted = options.highlight !== undefined && row.label !== options.highlight;
    const details = () => [
      h("div", { class: "tooltip-title" }, row.label),
      h("div", { class: "tooltip-row" }, h("strong", {}, format(row.value)),
        options.share && total ? h("span", {}, t("{share} of all", { share: percent(row.value / total) })) : null,
        row.note ? h("span", {}, row.note) : null),
    ];
    const line = h("div", { class: "bar-row", tabindex: "0" },
      h("div", { class: "bar-label" }, row.label),
      h("div", { class: "bar-track" },
        h("div", { class: `bar-fill ${muted ? "muted" : ""}`.trim(), style: { width: `${(row.value / max) * 82}%` } }),
        h("span", { class: "bar-value" }, format(row.value))));
    line.addEventListener("pointermove", (event) => tooltip.show(event.clientX, event.clientY, ...details()));
    line.addEventListener("pointerleave", () => tooltip.hide());
    line.addEventListener("focus", () => {
      const box = line.getBoundingClientRect();
      tooltip.show(box.left + box.width / 2, box.top, ...details());
    });
    line.addEventListener("blur", () => tooltip.hide());
    return line;
  }));
}

function niceStep(max, ticks) {
  const rough = Math.max(max, 1) / ticks;
  const power = Math.pow(10, Math.floor(Math.log10(rough)));
  const step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= rough);
  return Math.max(1, step);
}

/* Line chart over days. series = [{name, values}], labels = ["2026-10-01", ...].
   One shared y-axis, 2px lines, a crosshair that snaps to the nearest day and a
   tooltip that lists every series. Arrow keys move the crosshair. */
function lineChart(labels, series) {
  const wrap = h("div", { class: "chart", tabindex: "0", role: "img",
    "aria-label": t("Line chart: {series} per day. Use the Table button for the numbers.",
      { series: series.map((s) => s.name).join(", ") }) });
  const legend = h("div", { class: "legend" }, series.map((s, i) =>
    h("span", { class: "legend-item" },
      h("span", { class: "legend-line", style: { borderTopColor: SERIES_COLORS[i] } }), s.name)));
  const holder = h("div", {});
  wrap.append(legend, holder);

  const height = 220, pad = { top: 12, right: 64, bottom: 24, left: 34 };
  let active = null;

  function draw() {
    const width = Math.max(holder.clientWidth, 280);
    const innerW = width - pad.left - pad.right, innerH = height - pad.top - pad.bottom;
    const maxValue = Math.max(1, ...series.flatMap((s) => s.values));
    const step = niceStep(maxValue, 4);
    const top = Math.ceil(maxValue / step) * step;
    const x = (i) => pad.left + (labels.length === 1 ? innerW / 2 : (i / (labels.length - 1)) * innerW);
    const y = (v) => pad.top + innerH - (v / top) * innerH;

    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, height, "aria-hidden": "true" });
    for (let value = 0; value <= top; value += step) {
      root.append(
        svg("line", { x1: pad.left, x2: width - pad.right, y1: y(value), y2: y(value),
          stroke: value === 0 ? "#c3c2cc" : "#e7e6ee", "stroke-width": 1 }),
        svg("text", { x: pad.left - 8, y: y(value) + 4, "text-anchor": "end" }, String(value)));
    }
    const every = Math.ceil(labels.length / Math.max(2, Math.floor(innerW / 70)));
    labels.forEach((label, i) => {
      if (i % every === 0 && labels.length - 1 - i >= every / 2 || i === labels.length - 1) {
        root.append(svg("text", { x: x(i), y: height - 6, "text-anchor": "middle" }, formatDay(label)));
      }
    });

    const cross = svg("line", { y1: pad.top, y2: pad.top + innerH, stroke: "#8c89a0", "stroke-width": 1, visibility: "hidden" });
    root.append(cross);

    const dots = [];
    const ends = series.map((s) => y(s.values[s.values.length - 1]));
    series.forEach((s, index) => {
      const color = SERIES_COLORS[index];
      const points = s.values.map((v, i) => `${x(i)},${y(v)}`).join(" ");
      root.append(svg("polyline", { points, fill: "none", stroke: color, "stroke-width": 2,
        "stroke-linejoin": "round", "stroke-linecap": "round" }));
      const last = s.values.length - 1;
      root.append(svg("circle", { cx: x(last), cy: y(s.values[last]), r: 4, fill: color, stroke: "#fff", "stroke-width": 2 }));
      // label the line end only when the two ends are far enough apart to read
      if (series.length === 1 || Math.abs(ends[0] - ends[1]) >= 14) {
        root.append(svg("text", { class: "end-label", x: x(last) + 9, y: y(s.values[last]) + 4 }, s.name));
      }
      const dot = svg("circle", { r: 4, fill: color, stroke: "#fff", "stroke-width": 2, visibility: "hidden" });
      root.append(dot);
      dots.push(dot);
    });

    function select(index, clientX, clientY) {
      active = Math.min(labels.length - 1, Math.max(0, index));
      cross.setAttribute("x1", x(active));
      cross.setAttribute("x2", x(active));
      cross.setAttribute("visibility", "visible");
      series.forEach((s, i) => {
        dots[i].setAttribute("cx", x(active));
        dots[i].setAttribute("cy", y(s.values[active]));
        dots[i].setAttribute("visibility", "visible");
      });
      const box = root.getBoundingClientRect();
      tooltip.show(clientX ?? box.left + (x(active) / width) * box.width, clientY ?? box.top + 30,
        h("div", { class: "tooltip-title" }, formatDay(labels[active])),
        ...series.map((s, i) => h("div", { class: "tooltip-row" },
          h("i", { class: "tooltip-key", style: { borderTopColor: SERIES_COLORS[i] } }),
          h("strong", {}, formatNumber(s.values[active])), h("span", {}, s.name))));
    }
    function clear() {
      active = null;
      cross.setAttribute("visibility", "hidden");
      dots.forEach((dot) => dot.setAttribute("visibility", "hidden"));
      tooltip.hide();
    }
    root.addEventListener("pointermove", (event) => {
      const box = root.getBoundingClientRect();
      const px = ((event.clientX - box.left) / box.width) * width;
      select(Math.round(((px - pad.left) / innerW) * (labels.length - 1)), event.clientX, event.clientY);
    });
    root.addEventListener("pointerleave", clear);
    wrap.onkeydown = (event) => {
      if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
        event.preventDefault();
        select((active ?? labels.length - 1) + (event.key === "ArrowRight" ? 1 : -1));
      } else if (event.key === "Escape") clear();
    };
    wrap.onblur = clear;
    holder.replaceChildren(root);
  }

  setTimeout(draw, 0);                        // first drawing, also when the tab is in the background
  new ResizeObserver(draw).observe(holder);   // redraw when the width changes
  return wrap;
}

/* Confusion matrix: rows = correct answer, columns = model's answer. */
function heatmap(labels, matrix, rowTitle, columnTitle) {
  const max = Math.max(1, ...matrix.flat());
  const table = h("table", { class: "heat" });
  table.append(h("thead", {},
    h("tr", {}, h("th", { class: "axis" }, `${rowTitle} ↓  ${columnTitle} →`), labels.map((label) => h("th", { scope: "col" }, label)))));
  const body = h("tbody", {});
  matrix.forEach((row, r) => {
    const tr = h("tr", {}, h("th", { scope: "row" }, labels[r]));
    row.forEach((count, c) => {
      const level = count === 0 ? -1 : Math.min(RAMP.length - 1, Math.floor((count / max) * (RAMP.length - 1) + 0.5));
      const cell = h("td", { tabindex: "0", class: level >= 3 ? "light-ink" : "",
        style: { background: level < 0 ? "#f4f4f8" : RAMP[level] } }, count === 0 ? "" : String(count));
      const share = row.reduce((a, b) => a + b, 0);
      const details = () => [
        h("div", { class: "tooltip-title" }, `${rowTitle}: ${labels[r]} · ${columnTitle}: ${labels[c]}`),
        h("div", { class: "tooltip-row" }, h("strong", {}, String(count)),
          h("span", {}, share ? t("{share} of {label}", { share: percent(count / share), label: labels[r] }) : "")),
      ];
      cell.addEventListener("pointermove", (event) => tooltip.show(event.clientX, event.clientY, ...details()));
      cell.addEventListener("pointerleave", () => tooltip.hide());
      cell.addEventListener("focus", () => {
        const box = cell.getBoundingClientRect();
        tooltip.show(box.left, box.bottom - 10, ...details());
      });
      cell.addEventListener("blur", () => tooltip.hide());
      tr.append(cell);
    });
    body.append(tr);
  });
  table.append(body);
  const scale = h("div", { class: "scale" }, t("fewer"),
    h("span", { class: "scale-ramp" }, RAMP.map((color) => h("i", { style: { background: color } }))), t("more requests"));
  return h("div", {}, h("div", { class: "table-scroll" }, table), scale);
}

function meter(share) {
  return h("div", { class: "meter" },
    h("div", { class: "meter-fill", style: { width: `${Math.round((share || 0) * 100)}%` } }));
}
