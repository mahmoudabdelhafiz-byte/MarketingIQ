/* Public booking page: list free times, take the visitor's details, confirm the meeting. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const slug = decodeURIComponent((location.pathname.split("/")[2] || "").trim());
  const ref = new URLSearchParams(location.search).get("r") || "";
  const api = `/api/v1/public/booking/${encodeURIComponent(slug)}`;
  const visitorZone = (() => {
    try { return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"; } catch { return "UTC"; }
  })();
  const state = { info: null, zone: visitorZone, day: null, slot: null };

  const el = (tag, attrs, ...children) => {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([key, value]) => {
      if (key === "onclick") node.addEventListener("click", value);
      else if (value !== null && value !== undefined) node.setAttribute(key, value);
    });
    children.flat().forEach((child) => child != null && node.append(child));
    return node;
  };
  const fmt = (iso, options) => new Intl.DateTimeFormat(undefined, { timeZone: state.zone, ...options }).format(new Date(iso));
  const dayKey = (iso) => new Intl.DateTimeFormat("en-CA", { timeZone: state.zone, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(iso));
  const zoneLabel = (zone) => zone.replace(/_/g, " ").split("/").pop();

  const MESSAGES = {
    BOOKING_TIME_TAKEN: "That time has just been taken. Please choose another.",
    BOOKING_ALREADY_BOOKED: "You already have a meeting booked with us. Check your calendar invitation.",
    BOOKING_TRY_LATER: "Too many bookings right now. Please try again in a few minutes.",
    MEETING_GUEST_EMAIL_INVALID: "Enter a valid email address.",
    MEETING_GUEST_NAME_REQUIRED: "Enter your name.",
    BOOKING_UNAVAILABLE: "Booking isn't available right now. Please reply to the email instead.",
  };

  function showState(text) {
    $("state").textContent = text;
    $("state").hidden = false;
    $("choose").hidden = true;
    $("form").hidden = true;
  }

  async function load() {
    let response;
    try {
      response = await fetch(api + (ref ? `?r=${encodeURIComponent(ref)}` : ""), { headers: { Accept: "application/json" } });
    } catch {
      return showState("Couldn't load free times. Check your connection and refresh the page.");
    }
    if (response.status === 404) return showState("This booking page doesn't exist or has been switched off.");
    const data = await response.json().catch(() => null);
    if (!response.ok || !data) return showState(MESSAGES[data?.detail] || "Booking isn't available right now. Please reply to the email instead.");
    state.info = data;
    renderHost();
    const zones = [...new Set([visitorZone, data.timezone])];
    const pick = $("zone");
    zones.forEach((zone) => pick.append(el("option", { value: zone }, zoneLabel(zone) + (zone === visitorZone ? " (your time)" : ""))));
    pick.value = state.zone;
    pick.addEventListener("change", () => { state.zone = pick.value; state.day = null; renderDays(); });
    const prefill = data.prefill || {};
    if (prefill.name) $("name").value = prefill.name;
    if (prefill.email) $("email").value = prefill.email;
    if (prefill.company) $("company").value = prefill.company;
    renderDays();
  }

  function renderHost() {
    const info = state.info;
    document.title = `${info.title} with ${info.host_name}`;
    $("org").textContent = info.organization_name || "";
    $("meeting-title").textContent = info.title;
    $("with").textContent = `with ${info.host_name}`;
    $("duration").textContent = `${info.duration_minutes} minutes`;
    $("where").textContent = info.conference;
    $("about").textContent = info.description || "";
  }

  function grouped() {
    const days = new Map();
    for (const slot of state.info.slots) {
      const key = dayKey(slot);
      if (!days.has(key)) days.set(key, []);
      days.get(key).push(slot);
    }
    return days;
  }

  function renderDays() {
    const days = grouped();
    if (!days.size) return showState("No free times in the next two weeks. Please reply to the email and we'll find a time.");
    $("state").hidden = true;
    $("choose").hidden = false;
    $("form").hidden = true;
    if (!state.day || !days.has(state.day)) state.day = days.keys().next().value;
    const strip = $("days");
    strip.replaceChildren(
      ...[...days.entries()].map(([key, slots]) =>
        el("button", { type: "button", class: "day", role: "option", "aria-selected": String(key === state.day), "aria-label": fmt(slots[0], { weekday: "long", day: "numeric", month: "long" }), onclick: () => { state.day = key; renderDays(); } },
          el("span", { class: "wd" }, fmt(slots[0], { weekday: "short" })),
          el("span", { class: "dn" }, fmt(slots[0], { day: "numeric" })),
          el("span", { class: "mo" }, fmt(slots[0], { month: "short" })),
        ),
      ),
    );
    const times = days.get(state.day);
    $("times-title").textContent = `Free times on ${fmt(times[0], { weekday: "long", day: "numeric", month: "long" })}`;
    $("times").replaceChildren(
      ...times.map((slot) => el("button", { type: "button", class: "time", role: "option", onclick: () => chooseTime(slot) }, fmt(slot, { hour: "numeric", minute: "2-digit" }))),
    );
  }

  function chooseTime(slot) {
    state.slot = slot;
    $("choose").hidden = true;
    $("form").hidden = false;
    $("error").textContent = "";
    $("chosen").textContent = `${fmt(slot, { weekday: "long", day: "numeric", month: "long" })}, ${fmt(slot, { hour: "numeric", minute: "2-digit" })} (${zoneLabel(state.zone)} time)`;
    $("name").focus();
  }

  $("back").addEventListener("click", () => { $("form").hidden = true; $("choose").hidden = false; });

  $("form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = $("name").value.trim();
    const email = $("email").value.trim();
    if (!name) return ($("error").textContent = MESSAGES.MEETING_GUEST_NAME_REQUIRED);
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) return ($("error").textContent = MESSAGES.MEETING_GUEST_EMAIL_INVALID);
    const button = $("submit");
    button.disabled = true;
    button.textContent = "Booking…";
    try {
      const response = await fetch(api, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          start: state.slot, name, email,
          company: $("company").value.trim() || null,
          note: $("note").value.trim() || null,
          timezone: visitorZone, ref: ref || null, website: $("website").value || null,
        }),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        const code = typeof data?.detail === "string" ? data.detail : "";
        $("error").textContent = MESSAGES[code] || "The meeting couldn't be booked. Please try again.";
        if (code === "BOOKING_TIME_TAKEN") {
          state.info.slots = state.info.slots.filter((slot) => slot !== state.slot);
          setTimeout(renderDays, 1600);
        }
        return;
      }
      $("form").hidden = true;
      $("done").hidden = false;
      $("done-when").textContent = `${fmt(data.start_at, { weekday: "long", day: "numeric", month: "long" })} at ${fmt(data.start_at, { hour: "numeric", minute: "2-digit" })} (${zoneLabel(state.zone)} time), with ${data.host_name}.`;
      $("done-mail").textContent = `A calendar invitation is on its way to ${data.email}.`;
      if (data.join_url && /^https:\/\//.test(data.join_url)) {
        const link = $("done-join");
        link.href = data.join_url;
        link.rel = "noopener noreferrer";
        link.hidden = false;
      }
    } catch {
      $("error").textContent = "The meeting couldn't be booked. Check your connection and try again.";
    } finally {
      button.disabled = false;
      button.textContent = "Confirm meeting";
    }
  });

  if (!slug) showState("This booking page doesn't exist.");
  else load();
})();
