// MSFS 2024's own charts (LIDO's and the FAA's) for LocalTC's EFB: picked in its Charts tab, shown here. The sim gives its
// charts to pages inside it only, and draws their pictures itself: so while this window is open it asks LocalTC what the
// EFB wants (/api/panel/charts), hands over the lists the sim gives it, and shows the chart picked there over the radio
// log, with "Back" to it. By the sim's charts API, as its own tablet uses it (JS_LISTENER_CHARTS).
var LOCALTC_CHARTS = "http://127.0.0.1:47810/api/panel/charts";

function LocalTCCharts(root, onShow) {
    this.root = root;
    this.onShow = onShow;  // told when a chart takes the window, and when it's put away
    this.words = null;
    this.light = false;
    this.request = 0;
    this.waiting = {};
    this.zoom = 1;
    this.at = [0, 0];
    this.chart = null;
    this.pages = [];
    this.page = 0;
    this.view = null;  // the sim's chart view (its picture's name comes by SendLiveViewName)
    this.polling = false;
    this.build();
}

LocalTCCharts.prototype.say = function (english) { return (this.words || {})[english] || english; };

LocalTCCharts.prototype.make = function (tag, cls, text, parent) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    if (parent) parent.appendChild(el);
    return el;
};

LocalTCCharts.prototype.build = function () {
    var self = this, from = null;
    this.tools = this.make("div", "ltc-bar", "", this.root);
    this.frame = this.make("div", "ltc-frame", "", this.root);
    this.note = this.make("div", "ltc-note", "", this.frame);
    this.image = this.make("img", "ltc-chart", "", this.frame);
    this.frame.addEventListener("mousedown", function (e) { from = [e.clientX - self.at[0], e.clientY - self.at[1]]; e.preventDefault(); });
    this.frame.addEventListener("mousemove", function (e) {
        if (!from) return;
        self.at = [e.clientX - from[0], e.clientY - from[1]];
        self.place();
    });
    ["mouseup", "mouseleave"].forEach(function (n) { self.frame.addEventListener(n, function () { from = null; }); });
    this.frame.addEventListener("wheel", function (e) { self.zoomBy(e.deltaY < 0 ? 1.2 : 1 / 1.2); e.preventDefault(); });
};

// --- LocalTC ----------------------------------------------------------------------------------------------------------

LocalTCCharts.prototype.send = function (what) {
    var xhr = new XMLHttpRequest();
    xhr.open("POST", LOCALTC_CHARTS, true);
    xhr.setRequestHeader("Content-Type", "text/plain");
    xhr.send(JSON.stringify(what));
};

LocalTCCharts.prototype.start = function () {
    this.polling = true;
    this.poll();
};

LocalTCCharts.prototype.poll = function () {
    var self = this;
    clearTimeout(this.next);
    if (!this.polling) return;
    var again = function (ms) { clearTimeout(self.next); self.next = setTimeout(function () { self.poll(); }, ms); };
    var xhr = new XMLHttpRequest();
    xhr.open("GET", LOCALTC_CHARTS + (this.words ? "" : "?words=1"), true);
    xhr.timeout = 3000;
    xhr.onload = function () {
        var got = null;
        try { got = JSON.parse(xhr.responseText); } catch (e) { /* the next one */ }
        again(1000);
        if (!got || !self.polling) return;
        if (got.words) self.words = got.words;
        (got.ask || []).forEach(function (a) { self.list(a.icao, a.provider); });
        if (got.show && got.show.n !== self.shown) self.pick(got.show);
    };
    xhr.onerror = xhr.ontimeout = function () { again(3000); };
    xhr.send();
};

// --- the sim's charts API -----------------------------------------------------------------------------------------------

LocalTCCharts.prototype.connect = function (then) {
    var self = this;
    if (this.ready) { then(); return; }
    (this.whenReady = this.whenReady || []).push(then);
    if (this.listener) return;
    if (typeof RegisterViewListener === "undefined") { this.send({ supported: false }); return; }
    this.listener = RegisterViewListener("JS_LISTENER_CHARTS", function () {
        self.ready = true;
        self.send({ supported: true });
        self.whenReady.splice(0).forEach(function (f) { f(); });
    });
    this.listener.on("SendChartIndex", function (id, index) { self.answer(id, index, null); });
    this.listener.on("SendChartIndexError", function (id, code) { self.answer(id, null, code); });
    this.listener.on("SendChartPages", function (id, pages) { self.answer(id, pages, null); });
    this.listener.on("SendChartPagesError", function (id, code) { self.answer(id, null, code); });
    this.listener.on("SendLiveViewName", function (view, name, url) {
        if (view !== self.view || url !== self.url) return;
        self.image.src = name;
        self.image.style.visibility = "visible";
        self.note.textContent = "";
    });
    setTimeout(function () { if (!self.ready) self.send({ supported: false }); }, 8000);  // (MSFS 2020 has no charts)
};

LocalTCCharts.prototype.ask = function (call, args, done) {
    var id = 0x4c540000 + (++this.request);  // (numbers of our own: the answers come by number)
    this.waiting[id] = done;
    this.listener.call.apply(this.listener, [call, id].concat(args));
};

LocalTCCharts.prototype.answer = function (id, got, code) {
    var done = this.waiting[id];
    if (!done) return;  // somebody else's
    delete this.waiting[id];
    done(got, code);
};

LocalTCCharts.prototype.list = function (icao, provider) {
    var self = this;
    this.connect(function () {
        self.ask("GET_CHARTS_INDEX", [{ __Type: "JS_ICAO", type: "A", region: "", airport: "", ident: icao }, provider], function (index, code) {
            var charts = [];
            ((index || {}).charts || []).forEach(function (group) {
                (group.charts || []).forEach(function (c) { charts.push({ id: c.guid, name: c.name, kind: group.name }); });
            });
            self.send({ icao: icao, provider: provider, charts: charts, failed: !index && code !== 1 });  // (1: none there)
        });
    });
};

// --- the chart shown ------------------------------------------------------------------------------------------------------

LocalTCCharts.prototype.pick = function (chart) {
    var self = this;
    this.shown = chart.n;
    this.chart = chart;
    this.pages = [];
    this.page = 0;
    this.image.style.visibility = "hidden";
    this.note.textContent = this.say("Loading ...");
    this.onShow(true);
    this.toolbar();
    this.connect(function () {
        self.ask("GET_CHART_PAGES", [chart.id], function (got) {
            if (self.chart !== chart) return;
            self.pages = (got && got.pages) || [];
            if (self.pages.length) self.turn(0);
            else self.note.textContent = self.say("The sim couldn't load the chart. Pick it again in a moment.");
        });
    });
};

LocalTCCharts.prototype.button = function (text, fn) {
    this.make("div", "ltc-button", text, this.tools).addEventListener("click", fn);
};

LocalTCCharts.prototype.toolbar = function () {
    var self = this;
    this.tools.innerHTML = "";
    this.button(this.say("Back"), function () { self.back(); });
    this.make("div", "ltc-title", this.chart.icao + "  " + this.say(this.chart.name), this.tools);
    if (this.pages.length > 1) this.button((this.page + 1) + "/" + this.pages.length, function () { self.turn((self.page + 1) % self.pages.length); });
    this.button("-", function () { self.zoomBy(1 / 1.3); });
    this.button("+", function () { self.zoomBy(1.3); });
    this.button(this.say(this.light ? "Night" : "Day"), function () { self.light = !self.light; if (self.pages.length) self.turn(self.page, true); });
};

LocalTCCharts.prototype.turn = function (page, same) {
    var self = this, urls = this.pages[page].urls || [], want = this.light ? "light" : "dark";
    this.page = page;
    this.toolbar();
    var url = (urls.filter(function (u) { return u.name.indexOf(want) >= 0; })[0] || urls[0] || {}).url;
    if (!url) return;
    this.url = url;
    if (!same) { this.zoom = 1; this.at = [0, 0]; }
    this.place();
    var set = function () { if (self.view) self.listener.call("SET_CHART_VIEW_URL", self.view, self.url); };
    if (this.view) { set(); return; }
    this.listener.call("CREATE_CHART_VIEW").then(function (id) {
        if (self.view || !self.chart) { self.listener.call("DESTROY_CHART_VIEW", id); return; }  // put away meanwhile
        self.view = id;
        set();
    });
};

LocalTCCharts.prototype.place = function () {
    // The whole page in the window at zoom 1, the rest by dragging it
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

LocalTCCharts.prototype.drop = function () {  // the sim's chart view given back
    if (this.view && this.listener) this.listener.call("DESTROY_CHART_VIEW", this.view);
    this.view = this.chart = null;
    this.image.removeAttribute("src");
    this.onShow(false);
};

LocalTCCharts.prototype.back = function () {  // to the radio log, and the EFB told
    if (this.chart) this.send({ closed: this.chart.n });
    this.drop();
};

LocalTCCharts.prototype.stop = function () {  // the window closed: nothing runs hidden; the chart's there again when it opens
    this.polling = false;
    clearTimeout(this.next);
    this.drop();
    this.shown = 0;
};
