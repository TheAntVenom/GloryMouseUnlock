// Minimal Property Inspector plumbing (Stream Deck's WebSocket protocol), no external libraries.
// Every input with data-key="name" is saved into the button's settings under that name.
// data-default sets its starting value; <output for="id"> shows a slider's value.
// window.piReady() runs once connected; window.piMessage(payload) receives messages from the plugin.
// A page can define window.piChanged(settings, changedKey) to react (show/hide rows, live preview).
(function () {
  var ws = null, uuid = null, settings = {};
  var inputs = Array.prototype.slice.call(document.querySelectorAll("[data-key]"));

  function read(el) {
    if (el.type === "checkbox") return el.checked;
    if (el.type === "range" || el.type === "number") return Number(el.value);
    return el.value;
  }
  function write(el, v) {
    if (el.type === "checkbox") el.checked = !!v;
    else el.value = v;
    var out = document.querySelector('output[for="' + el.id + '"]');
    if (out) out.textContent = el.value + (el.dataset.unit || "");
  }
  function defaults() {
    inputs.forEach(function (el) {
      var k = el.dataset.key;
      if (settings[k] === undefined) {
        var d = el.dataset.default;
        settings[k] = el.type === "checkbox" ? d === "true" : (el.type === "range" || el.type === "number") ? Number(d) : d;
      }
    });
  }
  function show() {
    inputs.forEach(function (el) { write(el, settings[el.dataset.key]); });
    if (window.piChanged) window.piChanged(settings, null);
  }
  function save() {
    if (ws && ws.readyState === 1) ws.send(JSON.stringify({ event: "setSettings", context: uuid, payload: settings }));
  }
  window.piGetSettings = function () { return settings; };
  window.piSendToPlugin = function (payload) {
    if (ws && ws.readyState === 1) ws.send(JSON.stringify({ event: "sendToPlugin", context: uuid, action: window.piAction, payload: payload }));
  };

  inputs.forEach(function (el) {
    // Sliders update their label while dragging, and save + notify once let go.
    if (el.type === "range") el.addEventListener("input", function () { write(el, el.value); });
    el.addEventListener("change", function () {
      settings[el.dataset.key] = read(el);
      write(el, settings[el.dataset.key]);
      save();
      if (window.piChanged) window.piChanged(settings, el.dataset.key);
    });
  });

  window.connectElgatoStreamDeckSocket = function (port, inUuid, registerEvent, info, actionInfo) {
    uuid = inUuid;
    var a = JSON.parse(actionInfo);
    window.piAction = a.action;
    settings = (a.payload && a.payload.settings) || {};
    defaults();
    show();
    ws = new WebSocket("ws://127.0.0.1:" + port);
    ws.onopen = function () {
      ws.send(JSON.stringify({ event: registerEvent, uuid: uuid }));
      save(); // store the defaults so the button keeps them
      if (window.piReady) window.piReady();
    };
    ws.onmessage = function (e) {
      var m = JSON.parse(e.data);
      if (m.event === "didReceiveSettings") { settings = m.payload.settings || {}; defaults(); show(); }
      if (m.event === "sendToPropertyInspector" && window.piMessage) window.piMessage(m.payload || {});
    };
  };
})();
