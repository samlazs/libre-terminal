// Runs inside the local provider frame. Only transmit a user pick after the host handshake.
(function () {
  "use strict";
  var origin;
  window.addEventListener("message", function (e) {
    if (e.source === parent && parent !== window && e.data === "lt:select" && e.origin !== "null") origin = e.origin;
  });
  function send(symbol, exchange) {
    var clean = typeof symbol === "string" ? symbol.replace(/\s*\([^)]*\)\s*$/, "").trim() : "";
    if (origin && clean) parent.postMessage({ type: "openbb:widget-params:update", params: { symbol: clean, exchange: exchange } }, origin);
  }
  document.addEventListener("click", function (e) {
    var cell = e.target.closest('.ag-cell[col-id="symbol"]');
    if (!cell) return;
    var row = cell.closest(".ag-row"), grid = cell.closest(".ag-root");
    var index = row && row.getAttribute("row-index");
    var exCell = grid && /^\d+$/.test(index) && (
      grid.querySelector('.ag-row[row-index="' + index + '"] [col-id="exchange"]') ||
      grid.querySelector('.ag-row[row-index="' + index + '"] [col-id="exchange_name"]')
    );
    send(cell.textContent.trim(), exCell && exCell.textContent.trim());
  });
  function attach() {
    document.querySelectorAll(".js-plotly-plot").forEach(function (plot) {
      if (!plot.on || plot.ltPick) return;
      plot.ltPick = true;
      plot.on("plotly_click", function (e) {
        var point = e.points && e.points[0];
        if (!point) return;
        var label = (point.data && (point.data.name || point.data.legendgroup)) || point.text;
        send(label);
      });
    });
  }
  attach();
  new MutationObserver(attach).observe(document.body, { childList: true, subtree: true });
})();
