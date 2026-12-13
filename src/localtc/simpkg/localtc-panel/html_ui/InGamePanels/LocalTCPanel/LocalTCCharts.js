// The sim's own charts (LIDO's and the FAA's, MSFS 2024's) in LocalTC's panel: the sim's charts API, as its own tablet
// uses it (JS_LISTENER_CHARTS). The charts' pictures are the sim's, drawn by it: they only show inside the sim, which is
// why they're here and not in LocalTC's window. Which airports, and which chart first: from LocalTC (/api/panel/flight).
var LOCALTC_APP = "http://127.0.0.1:47810";
var LOCALTC_CHART_KINDS = [  // LIDO's and the FAA's kinds of chart, as the tabs
    ["Ground", ["AGC", "APC", "AFC", "AOI", "LVC", "APD", "HOT", "LAH"]],
    ["SID", ["SID", "SIDPT", "SID Initial Climb", "ObstDep", "DP", "ODP"]],
    ["STAR", ["STAR"]],
    ["Approach", ["IAC", "VAC", "IAP", "MIN"]],
    ["Other", []]
];
var LOCALTC_PHASE_KIND = { PARKED: "Ground", PUSHBACK: "Ground", TAXI_OUT: "Ground", RUNWAY_HOLD: "SID", TAKEOFF: "SID",
    DEPARTURE: "SID", CRUISE: "STAR", ARRIVAL: "STAR", APPROACH: "Approach", LANDING: "Approach", TAXI_IN: "Ground" };

function LocalTCCharts(root) {
    this.root = root;
    this.words = {};
    this.flight = { airports: [], phase: "", runways: {}, procedures: {} };
    this.icao = "";
    this.provider = "LIDO";
    this.kind = "";
    this.light = false;
    this.index = {};  // "KSAN LIDO" -> the kinds of chart and their charts
    this.request = 0;
    this.waiting = {};
    this.zoom = 1;
    this.at = [0, 0];
    this.chart = null;
    this.pages = [];
    this.page = 0;
    this.view = null;  // the sim's chart view (its picture's name comes by SendLiveViewName)
    this.build();
}

LocalTCCharts.prototype.say = function (english) { return this.words[english] || english; };

LocalTCCharts.prototype.make = function (tag, cls, text, parent) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined && text !== null) el.textContent = text;
    if (parent) parent.appendChild(el);
    return el;
};

LocalTCCharts.prototype.build = function () {
    var self = this;
    this.root.innerHTML = "";
    this.bar = this.make("div", "ltc-bar", null, this.root);
    this.kinds = this.make("div", "ltc-bar", null, this.root);
    this.list = this.make("div", "ltc-list", null, this.root);
    this.viewer = this.make("div", "ltc-viewer", null, this.root);
    this.viewer.style.display = "none";
    this.tools = this.make("div", "ltc-bar", null, this.viewer);
    this.frame = this.make("div", "ltc-frame", null, this.viewer);
    this.image = this.make("img", "ltc-chart", null, this.frame);
    var from = null;
    this.frame.addEventListener("mousedown", function (e) { from = [e.clientX - self.at[0], e.clientY - self.at[1]]; e.preventDefault(); });
    this.frame.addEventListener("mousemove", function (e) {
        if (!from) return;
        self.at = [e.clientX - from[0], e.clientY - from[1]];
        self.place();
    });
    ["mouseup", "mouseleave"].forEach(function (n) { self.frame.addEventListener(n, function () { from = null; }); });
    this.frame.addEventListener("wheel", function (e) { self.zoomBy(e.deltaY < 0 ? 1.2 : 1 / 1.2); e.preventDefault(); });
};

LocalTCCharts.prototype.button = function (parent, text, on, fn) {
    var b = this.make("div", "ltc-button" + (on ? " on" : ""), text, parent);
    b.addEventListener("click", fn);
    return b;
};

// --- the sim's charts API ---------------------------------------------------------------------------------------------

LocalTCCharts.prototype.connect = function (then) {
    var self = this;
    if (this.ready) { then(); return; }
    this.whenReady = then;
    if (this.listener) return;
    if (typeof RegisterViewListener === "undefined") { this.note("These charts come with MSFS 2024."); return; }
    this.listener = RegisterViewListener("JS_LISTENER_CHARTS", function () {
        self.ready = true;
        if (self.whenReady) self.whenReady();
    });
    this.listener.on("SendChartIndex", function (id, index) { self.answer(id, index, null); });
    this.listener.on("SendChartIndexError", function (id, code) { self.answer(id, null, code); });
    this.listener.on("SendChartPages", function (id, pages) { self.answer(id, pages, null); });
    this.listener.on("SendChartPagesError", function (id, code) { self.answer(id, null, code); });
    this.listener.on("SendLiveViewName", function (view, name, url) {
        if (view === self.view && url === self.url) { self.image.src = name; self.image.style.visibility = "visible"; }
    });
    setTimeout(function () { if (!self.ready) self.note("These charts come with MSFS 2024."); }, 8000);
};

LocalTCCharts.prototype.ask = function (call, args, done) {
    // (Numbers of our own, far from the ones the sim's tablet and the aircraft's count up: one listener each, but the
    // answers come by number)
    var id = 0x4c540000 + (++this.request);
    this.waiting[id] = done;
    this.listener.call.apply(this.listener, [call, id].concat(args));
};

LocalTCCharts.prototype.answer = function (id, got, code) {
    var done = this.waiting[id];
    if (!done) return;  // somebody else's
    delete this.waiting[id];
    done(got, code);
};

// --- what's shown -----------------------------------------------------------------------------------------------------

LocalTCCharts.prototype.show = function () {
    var self = this;
    var xhr = new XMLHttpRequest();
    xhr.open("GET", LOCALTC_APP + "/api/panel/flight", true);
    xhr.timeout = 3000;
    xhr.onload = function () {
        try { self.flight = JSON.parse(xhr.responseText); } catch (e) { /* as it was */ }
        self.words = self.flight.words || self.words;
        self.open();
    };
    xhr.onerror = xhr.ontimeout = function () { self.open(); };
    xhr.send();
};

LocalTCCharts.prototype.open = function () {
    var airports = this.flight.airports || [];
    var now = this.flight.now || (airports[0] || {}).icao || "";
    if (now !== this.lastNow) {  // another airport's turn (the arrival's, once in the cruise): its charts, the phase's first
        this.lastNow = now;
        this.icao = now;
        this.kind = "";
    }
    this.header();
    if (!this.icao) { this.note("Start a flight in LocalTC to see its airports' charts."); return; }
    this.load();
};

LocalTCCharts.prototype.header = function () {
    var self = this;
    this.bar.innerHTML = "";
    (this.flight.airports || []).forEach(function (a) {
        self.button(self.bar, a.icao, a.icao === self.icao, function () { self.icao = a.icao; self.kind = ""; self.back(); self.header(); self.load(); });
    });
    this.make("div", "ltc-gap", "", this.bar);
    ["LIDO", "FAA"].forEach(function (p) {
        self.button(self.bar, p, p === self.provider, function () { self.provider = p; self.kind = ""; self.back(); self.header(); self.load(); });
    });
};

LocalTCCharts.prototype.note = function (english) {
    this.kinds.innerHTML = "";
    this.list.innerHTML = "";
    this.make("div", "ltc-note", this.say(english), this.list);
};

LocalTCCharts.prototype.load = function () {
    var self = this, key = this.icao + " " + this.provider;
    if (this.index[key]) { this.fill(this.index[key]); return; }
    this.note("Loading the charts...");
    this.connect(function () {
        self.ask("GET_CHARTS_INDEX", [{ __Type: "JS_ICAO", type: "A", region: "", airport: "", ident: self.icao }, self.provider], function (index, code) {
            if (index) self.index[key] = self.sorted(index);
            if (key !== self.icao + " " + self.provider) return;
            if (index) self.fill(self.index[key]);
            else self.note(code === 1 ? "No charts for this airport." : "The sim couldn't load the charts. Try again in a moment.");
        });
    });
};

LocalTCCharts.prototype.sorted = function (index) {
    var kinds = LOCALTC_CHART_KINDS.map(function (k) { return [k[0], []]; });
    (index.charts || []).forEach(function (group) {
        var at = kinds.length - 1;
        LOCALTC_CHART_KINDS.forEach(function (k, i) { if (k[1].indexOf(group.name) >= 0) at = i; });
        (group.charts || []).forEach(function (c) { kinds[at][1].push(c); });
    });
    return kinds.filter(function (k) { return k[1].length; });
};

LocalTCCharts.prototype.wanted = function (chart) {
    // The flight's own first: its SID, its STAR, the approaches to its runway
    var mine = ((this.flight.procedures || {})[this.icao] || []).map(function (p) { return p.replace(/[^A-Z0-9]/gi, "").toUpperCase(); });
    var name = String(chart.name || "").replace(/\bRNAV\b/g, "").replace(/[^A-Z0-9]/gi, "").toUpperCase();
    for (var i = 0; i < mine.length; i++) if (mine[i] && name.indexOf(mine[i].slice(0, 5)) >= 0) return 2;
    var runway = (this.flight.runways || {})[this.icao];
    var for_it = (chart.runways || []).some(function (r) { return String(r.number === undefined ? r : r.number + (r.designator || "")).indexOf(runway) >= 0; });
    return runway && (for_it || new RegExp("(^|[^0-9])" + runway + "([^0-9LRC]|$)").test(chart.name || "")) ? 1 : 0;
};

LocalTCCharts.prototype.fill = function (kinds) {
    var self = this;
    if (!kinds.length) { this.note("No charts for this airport."); return; }
    if (!this.kind) {
        var first = LOCALTC_PHASE_KIND[this.flight.phase] || "Ground";
        if (this.icao === this.flight.destination && first === "SID") first = "STAR";
        this.kind = kinds.some(function (k) { return k[0] === first; }) ? first : kinds[0][0];
    }
    this.kinds.innerHTML = "";
    kinds.forEach(function (k) {
        self.button(self.kinds, self.say(k[0]), k[0] === self.kind, function () { self.kind = k[0]; self.back(); self.fill(kinds); });
    });
    this.list.innerHTML = "";
    var charts = (kinds.filter(function (k) { return k[0] === self.kind; })[0] || ["", []])[1].slice();
    charts.map(function (c, i) { return [self.wanted(c), i, c]; }).sort(function (a, b) { return b[0] - a[0] || a[1] - b[1]; }).forEach(function (x) {
        var row = self.make("div", "ltc-row" + (x[0] ? " mine" : ""), LOCALTC_LIDO_NAMES[x[2].name] ? self.say(LOCALTC_LIDO_NAMES[x[2].name]) : x[2].name, self.list);
        row.addEventListener("click", function () { self.pick(x[2]); });
    });
};

var LOCALTC_LIDO_NAMES = { AGC: "Ground chart", APC: "Parking chart", AFC: "Airport facility chart", AOI: "Airport information", LVC: "Low visibility chart" };

LocalTCCharts.prototype.pick = function (chart) {
    var self = this;
    this.chart = chart;
    this.list.style.display = this.kinds.style.display = "none";
    this.viewer.style.display = "flex";
    this.image.style.visibility = "hidden";
    this.pages = [];
    this.page = 0;
    this.toolbar();
    this.ask("GET_CHART_PAGES", [chart.guid], function (got) {
        if (self.chart !== chart) return;
        self.pages = (got && got.pages) || [];
        if (!self.pages.length) { self.back(); self.note("The sim couldn't load the charts. Try again in a moment."); return; }
        self.turn(0);
    });
};

LocalTCCharts.prototype.toolbar = function () {
    var self = this;
    this.tools.innerHTML = "";
    this.button(this.tools, this.say("Back"), false, function () { self.back(); });
    this.make("div", "ltc-title", this.chart ? this.icao + "  " + this.chart.name : "", this.tools);
    if (this.pages.length > 1) this.button(this.tools, (this.page + 1) + "/" + this.pages.length, false, function () { self.turn((self.page + 1) % self.pages.length); });
    this.button(this.tools, "-", false, function () { self.zoomBy(1 / 1.3); });
    this.button(this.tools, "+", false, function () { self.zoomBy(1.3); });
    this.button(this.tools, this.say(this.light ? "Night" : "Day"), false, function () { self.light = !self.light; self.turn(self.page, true); });
};

LocalTCCharts.prototype.turn = function (page, same) {
    var self = this;
    this.page = page;
    this.toolbar();
    var urls = this.pages[page].urls || [], want = this.light ? "light" : "dark";
    var url = (urls.filter(function (u) { return u.name.indexOf(want) >= 0; })[0] || urls[0] || {}).url;
    if (!url) return;
    this.url = url;
    if (!same) { this.zoom = 1; this.at = [0, 0]; }
    this.place();
    var set = function () { self.listener.call("SET_CHART_VIEW_URL", self.view, url); };
    if (this.view) { set(); return; }
    this.listener.call("CREATE_CHART_VIEW").then(function (id) { self.view = id; set(); });
};

LocalTCCharts.prototype.place = function () {
    // The whole page across the window at zoom 1, the rest by dragging it
    var page = this.pages[this.page];
    if (!page) return;
    var wide = this.frame.clientWidth || 400, high = this.frame.clientHeight || 400;
    var scale = Math.min(wide / page.width, high / page.height) * this.zoom;
    this.image.style.width = Math.round(page.width * scale) + "px";
    this.image.style.height = Math.round(page.height * scale) + "px";
    this.image.style.left = Math.round((wide - page.width * scale) / 2 + this.at[0]) + "px";
    this.image.style.top = Math.round((high - page.height * scale) / 2 + this.at[1]) + "px";
};

LocalTCCharts.prototype.zoomBy = function (by) {
    var to = Math.max(1, Math.min(8, this.zoom * by));
    this.at = to === 1 ? [0, 0] : [this.at[0] * to / this.zoom, this.at[1] * to / this.zoom];
    this.zoom = to;
    this.place();
};

LocalTCCharts.prototype.back = function () {
    this.chart = null;
    this.viewer.style.display = "none";
    this.list.style.display = this.kinds.style.display = "";
};

LocalTCCharts.prototype.close = function () {  // the panel closed: the sim's chart view given back
    if (this.view && this.listener) this.listener.call("DESTROY_CHART_VIEW", this.view);
    this.view = null;
    this.image.src = "";
    this.back();
};
