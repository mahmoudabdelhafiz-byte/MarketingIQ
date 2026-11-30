/* Public homepage: old app links, the dotted market field, scroll reveals, and pausing the
   hero scene while it is off-screen. No external requests. */
(function () {
  "use strict";

  // Links saved before the app moved to /app (for example /#/agent/123) keep working.
  if (/^#\/[a-z]/.test(location.hash)) {
    location.replace("/app" + location.hash);
    return;
  }

  var NS = "http://www.w3.org/2000/svg";
  var dots = document.querySelector(".scene .dots");
  if (dots) {
    // A quiet, deterministic dot field on the left half of the scene (the market).
    var seed = 7;
    var rand = function () {
      seed = (seed * 9301 + 49297) % 233280;
      return seed / 233280;
    };
    for (var x = 620; x < 960; x += 22) {
      for (var y = 40; y < 440; y += 22) {
        var r = rand();
        if (r < 0.55) continue;
        var c = document.createElementNS(NS, "circle");
        c.setAttribute("cx", String(x + (rand() - 0.5) * 6));
        c.setAttribute("cy", String(y + (rand() - 0.5) * 6));
        c.setAttribute("r", r > 0.93 ? "1.7" : "1.1");
        c.setAttribute("fill-opacity", String(0.1 + (1 - Math.abs(x - 790) / 240) * 0.25));
        c.style.animationDelay = (-rand() * 5).toFixed(2) + "s";
        dots.appendChild(c);
      }
    }
  }

  if (!("IntersectionObserver" in window)) {
    document.querySelectorAll(".reveal").forEach(function (el) {
      el.classList.add("in");
    });
    return;
  }
  var reveal = new IntersectionObserver(
    function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add("in");
          reveal.unobserve(entry.target);
        }
      });
    },
    { rootMargin: "0px 0px -10% 0px" }
  );
  document.querySelectorAll(".reveal").forEach(function (el) {
    reveal.observe(el);
  });

  var pause = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      entry.target.classList.toggle("paused", !entry.isIntersecting);
    });
  });
  document.querySelectorAll(".scene, .ticker").forEach(function (el) {
    pause.observe(el);
  });
})();
