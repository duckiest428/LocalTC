// LocalTC's toolbar panel in the sim (for VR): the app's own panel page, from the app on this PC (its panel port,
// [ui] panel_port, 47810 unless changed). Loaded when the panel opens, emptied when it closes (nothing runs hidden).
// After bbrks/msfs2020-toolbar-theflightsimkit (MIT).
var LOCALTC_URL = "http://127.0.0.1:47810/static/panel.html";

class IngamePanelLocalTC extends TemplateElement {
    constructor() {
        super(...arguments);
        this.ingameUi = null;
        this.iframeElement = null;
    }
    connectedCallback() {
        super.connectedCallback();
        var self = this;
        this.ingameUi = this.querySelector("ingame-ui");
        this.iframeElement = document.getElementById("LocalTCPanelIframe");
        this.chartsElement = document.getElementById("LocalTCCharts");
        this.charts = null;
        var tabs = { log: document.getElementById("LocalTCTabLog"), charts: document.getElementById("LocalTCTabCharts") };
        var tab = function (charts) {  // the radio log, or the sim's charts (LocalTCCharts.js)
            tabs.log.className = "ltc-button" + (charts ? "" : " on");
            tabs.charts.className = "ltc-button" + (charts ? " on" : "");
            self.iframeElement.style.display = charts ? "none" : "";
            self.chartsElement.style.display = charts ? "flex" : "none";
            self.onCharts = charts;
            if (!charts) return;
            if (!self.charts) self.charts = new LocalTCCharts(self.chartsElement);
            self.charts.show();
        };
        if (tabs.log && tabs.charts && this.chartsElement) {
            tabs.log.addEventListener("click", function () { tab(false); });
            tabs.charts.addEventListener("click", function () { tab(true); });
        }
        if (this.ingameUi) {
            this.ingameUi.addEventListener("panelActive", function () {
                if (self.iframeElement) {
                    self.iframeElement.src = LOCALTC_URL + "?t=" + Date.now();
                }
                if (self.onCharts && self.charts) self.charts.show();
            });
            this.ingameUi.addEventListener("panelInactive", function () {
                if (self.iframeElement) {
                    self.iframeElement.src = "";
                }
                if (self.charts) self.charts.close();
            });
        }
    }
    disconnectedCallback() {
        super.disconnectedCallback();
    }
}
window.customElements.define("ingamepanel-localtc", IngamePanelLocalTC);
checkAutoload();
