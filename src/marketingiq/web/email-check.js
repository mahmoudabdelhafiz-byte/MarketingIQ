/* Free deliverability check: calls /api/v1/public/domain-check and shows each record with
   the fix to apply. DOM built with createElement/textContent only (no HTML strings). */
(function () {
  "use strict";
  var form = document.getElementById("form");
  var input = document.getElementById("domain");
  var selector = document.getElementById("selector");
  var go = document.getElementById("go");
  var error = document.getElementById("error");
  var result = document.getElementById("result");
  var STATUS = { pass: "Pass", warn: "Improve", fail: "Missing", unknown: "Not found" };

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function showError(text) {
    error.textContent = text;
    error.hidden = !text;
  }

  function render(data) {
    var box = document.getElementById("score-box");
    var score = data.score;
    document.getElementById("score").textContent = score == null ? "–" : String(score);
    box.className = "score" + (score == null ? "" : score >= 85 ? " good" : score >= 50 ? " mid" : " bad");
    var failing = data.checks.filter(function (c) { return c.status === "fail"; }).length;
    document.getElementById("result-title").textContent =
      score == null ? data.domain : failing ? data.domain + ": " + failing + " record" + (failing > 1 ? "s" : "") + " to fix" : data.domain + " looks ready";
    document.getElementById("result-sub").textContent = data.provider
      ? "Mail for this domain is handled by " + data.provider + "."
      : "We couldn't tell which email provider this domain uses.";
    var list = document.getElementById("checks");
    while (list.firstChild) list.removeChild(list.firstChild);
    data.checks.forEach(function (c) {
      var li = el("li");
      li.appendChild(el("span", "chip " + c.status, STATUS[c.status] || c.status));
      li.appendChild(el("h3", null, c.label));
      li.appendChild(el("p", null, c.detail));
      if (c.fix) {
        var fix = el("div", "fix");
        fix.appendChild(el("code", null, c.fix));
        var copy = el("button", "copy", "Copy");
        copy.type = "button";
        copy.addEventListener("click", function () {
          var text = c.fix.replace(/^Add a TXT record on [^:]+: /, "").replace(/^"|"$/g, "");
          (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject())
            .then(function () { copy.textContent = "Copied"; })
            .catch(function () { copy.textContent = "Select and copy"; });
        });
        fix.appendChild(copy);
        li.appendChild(fix);
      }
      list.appendChild(li);
    });
    result.hidden = false;
    result.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var domain = input.value.trim();
    if (!domain) { showError("Enter a domain, for example yourcompany.com."); input.focus(); return; }
    showError("");
    go.disabled = true;
    go.textContent = "Checking…";
    fetch("/api/v1/public/domain-check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ domain: domain, dkim_selector: selector.value.trim() || null }),
    })
      .then(function (response) {
        if (response.status === 400) throw new Error("That doesn't look like a domain. Try yourcompany.com.");
        if (response.status === 429) throw new Error("Too many checks for now. Try again in an hour.");
        if (!response.ok) throw new Error("The check didn't finish. Try again in a minute.");
        return response.json();
      })
      .then(function (data) {
        render(data);
        try { history.replaceState(null, "", "?d=" + encodeURIComponent(data.domain)); } catch (e) { /* ignore */ }
      })
      .catch(function (err) { showError(err.message); })
      .finally(function () { go.disabled = false; go.textContent = "Check domain"; });
  });

  var preset = new URLSearchParams(location.search).get("d");
  if (preset) { input.value = preset; form.requestSubmit ? form.requestSubmit() : null; }
})();
