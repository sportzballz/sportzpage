(function () {
  "use strict";

  if (!window.location.pathname.startsWith("/subscriber/")) return;

  function sessionId() {
    var key = "tdsp-analytics-session";
    var existing = window.sessionStorage.getItem(key);
    if (existing) return existing;
    var value = window.crypto && window.crypto.randomUUID
      ? window.crypto.randomUUID()
      : String(Date.now()) + "-" + Math.random().toString(36).slice(2);
    window.sessionStorage.setItem(key, value);
    return value;
  }

  function viewport() {
    if (window.innerWidth < 600) return "small";
    if (window.innerWidth < 1000) return "medium";
    return "large";
  }

  var referrerPath = "";
  try {
    var referrer = new URL(document.referrer);
    if (referrer.host === window.location.host) referrerPath = referrer.pathname;
  } catch (_error) {
    referrerPath = "";
  }

  var payload = JSON.stringify({
    page_path: window.location.pathname,
    referrer_path: referrerPath,
    market: document.body.dataset.market || "unknown",
    session_id: sessionId(),
    viewport: viewport(),
    reader_timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "unknown"
  });
  var url = "/api/analytics";
  if (navigator.sendBeacon) {
    navigator.sendBeacon(url, new Blob([payload], { type: "application/json" }));
  } else {
    fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: payload,
      credentials: "same-origin",
      keepalive: true
    }).catch(function () {});
  }
}());
