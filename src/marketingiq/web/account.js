/* Account pages: request access, verify email, forgot/reset password, join a team. */
(() => {
  "use strict";
  const TOKEN_KEY = "marketingiq.token";
  const brand = document.querySelector('meta[name="app-name"]')?.content || "ReachFits";
  const token = new URLSearchParams(location.search).get("t") || "";
  const view = document.getElementById("view");

  const MESSAGES = {
    ACCOUNT_EXISTS: "An account with this email already exists. Sign in, or reset your password.",
    ACCOUNT_EMAIL_INVALID: "Enter a valid work email address.",
    ACCOUNT_PASSWORD_TOO_SHORT: "Use at least 12 characters for the password.",
    ACCOUNT_DETAILS_REQUIRED: "Fill in your name and company.",
    ACCOUNT_LINK_EXPIRED: "This link has expired or was already used. Ask for a new one.",
    INVITE_NOT_VALID: "This invitation has expired, was cancelled or was already used. Ask for a new one.",
    INVITE_SIGN_IN_FIRST: "Sign in with the invited email address to accept.",
  };

  const el = (tag, attrs, ...children) => {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([key, value]) => {
      if (key === "onsubmit") node.addEventListener("submit", value);
      else if (key === "onclick") node.addEventListener("click", value);
      else if (value === true) node.setAttribute(key, "");
      else if (value !== false && value !== null && value !== undefined) node.setAttribute(key, value);
    });
    children.flat().forEach((child) => child != null && node.append(child));
    return node;
  };
  const show = (...nodes) => view.replaceChildren(...nodes);
  const field = (label, input, hint) => el("label", null, el("span", null, ...[].concat(label)), input, hint ? el("span", { class: "hint" }, hint) : null);
  const opt = (text) => [text, " ", el("span", { class: "opt" }, "(optional)")];
  const links = (...items) => el("p", { class: "links" }, items.map(([href, text]) => el("a", { href }, text)));

  async function call(method, url, body, bearer) {
    const headers = { Accept: "application/json" };
    if (body) headers["Content-Type"] = "application/json";
    if (bearer) headers.Authorization = `Bearer ${bearer}`;
    const response = await fetch(url, { method, headers, body: body ? JSON.stringify(body) : undefined });
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      const code = typeof data?.detail === "string" ? data.detail : "";
      const error = new Error(MESSAGES[code] || (response.status === 429 ? "Too many attempts. Try again later." : code && !code.includes("_") ? code : "Something went wrong. Please try again."));
      error.status = response.status;
      throw error;
    }
    return data;
  }

  function submitting(form, label, handler) {
    const button = el("button", { class: "primary", type: "submit" }, label);
    const error = el("p", { class: "error", role: "alert" });
    form.append(error, button);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      error.textContent = "";
      button.disabled = true;
      try {
        await handler();
      } catch (err) {
        error.textContent = err.message;
      } finally {
        button.disabled = false;
      }
    });
    return form;
  }

  function signIn(accessToken) {
    try { sessionStorage.setItem(TOKEN_KEY, accessToken); } catch { /* storage blocked: sign in manually */ }
    location.assign("/app");
  }

  // Request access ------------------------------------------------------------------------------
  function signup() {
    document.title = `Request access · ${brand}`;
    document.getElementById("panel").classList.add("wide");
    const company = el("input", { required: true, maxlength: 200, autocomplete: "organization" });
    const name = el("input", { required: true, maxlength: 160, autocomplete: "name" });
    const email = el("input", { type: "email", required: true, maxlength: 320, autocomplete: "email" });
    const password = el("input", { type: "password", required: true, minlength: 12, maxlength: 200, autocomplete: "new-password" });
    const website = el("input", { maxlength: 300, placeholder: "example.com", autocomplete: "url" });
    const country = el("select", null,
      el("option", { value: "" }, "Choose…"),
      [["SA", "Saudi Arabia"], ["AE", "United Arab Emirates"], ["EG", "Egypt"], ["QA", "Qatar"], ["KW", "Kuwait"], ["BH", "Bahrain"], ["OM", "Oman"], ["JO", "Jordan"], ["", "Other"]]
        .map(([value, label]) => el("option", { value }, label)));
    const note = el("textarea", { rows: 3, maxlength: 1000, placeholder: "What you sell and who you'd like to reach" });
    const form = el("form", { novalidate: true },
      el("div", { class: "two" }, field("Company", company), field("Your name", name)),
      el("div", { class: "two" }, field("Work email", email), field("Password", password, "At least 12 characters")),
      el("div", { class: "two" }, field(opt("Website"), website), field(opt("Country"), country)),
      field(opt("What would you use it for?"), note),
    );
    show(
      el("h1", null, `Request access to ${brand}`),
      el("p", { class: "muted" }, "Tell us about your company. We review each request and email you when your account is ready, usually within one working day."),
      submitting(form, "Request access", async () => {
        if (!company.value.trim() || !name.value.trim()) throw new Error(MESSAGES.ACCOUNT_DETAILS_REQUIRED);
        if (password.value.length < 12) throw new Error(MESSAGES.ACCOUNT_PASSWORD_TOO_SHORT);
        await call("POST", "/api/v1/auth/signup", {
          company_name: company.value.trim(), full_name: name.value.trim(), email: email.value.trim(),
          password: password.value, website: website.value.trim() || null,
          country_code: country.value || null, note: note.value.trim() || null,
        });
        show(
          el("h1", null, "Request received"),
          el("div", { class: "done" },
            el("p", null, `We've sent a confirmation link to ${email.value.trim()}. Please confirm your email address.`),
            el("p", null, "We'll email you as soon as your account is approved. You can sign in now to see the status."),
          ),
          links(["/app", "Sign in"]),
        );
      }),
      links(["/app", "Already have an account? Sign in"]),
    );
    company.focus();
  }

  // Verify email --------------------------------------------------------------------------------
  async function verify() {
    document.title = `Confirm your email · ${brand}`;
    try {
      const result = await call("POST", "/api/v1/auth/verify-email", { token });
      show(el("h1", null, "Email confirmed"), el("p", { class: "done" }, `Thanks, ${result.email} is confirmed.`), links(["/app", "Continue to sign in"]));
    } catch (err) {
      show(el("h1", null, "Link not valid"), el("p", null, err.message), el("p", { class: "muted small" }, "Sign in to send a new confirmation email."), links(["/app", "Sign in"]));
    }
  }

  // Forgot / reset password ---------------------------------------------------------------------
  function forgot() {
    document.title = `Reset your password · ${brand}`;
    const email = el("input", { type: "email", required: true, maxlength: 320, autocomplete: "email" });
    show(
      el("h1", null, "Reset your password"),
      el("p", { class: "muted" }, "Enter your email and we'll send you a link to choose a new password."),
      submitting(el("form", { novalidate: true }, field("Email", email)), "Send reset link", async () => {
        await call("POST", "/api/v1/auth/forgot-password", { email: email.value.trim() });
        show(
          el("h1", null, "Check your email"),
          el("p", { class: "done" }, `If an account exists for ${email.value.trim()}, a reset link is on its way. It works for one hour.`),
          links(["/app", "Back to sign in"]),
        );
      }),
      links(["/app", "Back to sign in"]),
    );
    email.focus();
  }

  function reset() {
    document.title = `Choose a new password · ${brand}`;
    const password = el("input", { type: "password", required: true, minlength: 12, maxlength: 200, autocomplete: "new-password" });
    const again = el("input", { type: "password", required: true, minlength: 12, maxlength: 200, autocomplete: "new-password" });
    show(
      el("h1", null, "Choose a new password"),
      submitting(el("form", { novalidate: true }, field("New password", password, "At least 12 characters"), field("Repeat it", again)), "Save password", async () => {
        if (password.value.length < 12) throw new Error(MESSAGES.ACCOUNT_PASSWORD_TOO_SHORT);
        if (password.value !== again.value) throw new Error("The two passwords don't match.");
        await call("POST", "/api/v1/auth/reset-password", { token, password: password.value });
        show(el("h1", null, "Password changed"), el("p", { class: "done" }, "You can now sign in with your new password."), links(["/app", "Sign in"]));
      }),
    );
    password.focus();
  }

  // Join a team ---------------------------------------------------------------------------------
  async function join() {
    document.title = `Join your team · ${brand}`;
    let invite;
    try {
      invite = await call("GET", `/api/v1/invites/${encodeURIComponent(token)}`);
    } catch (err) {
      show(el("h1", null, "Invitation not valid"), el("p", null, err.message), links(["/app", "Sign in"]));
      return;
    }
    const title = el("h1", null, `Join ${invite.organization_name || "your team"}`);
    const email = el("input", { type: "email", value: invite.email, readonly: true });
    const password = el("input", { type: "password", required: true, minlength: invite.has_account ? 1 : 12, maxlength: 200, autocomplete: invite.has_account ? "current-password" : "new-password" });
    if (invite.has_account) {
      show(
        title,
        el("p", { class: "muted" }, "You already have an account. Sign in to accept the invitation."),
        submitting(el("form", { novalidate: true }, field("Email", email), field("Password", password)), "Sign in and join", async () => {
          const login = await call("POST", "/api/v1/auth/login", { email: invite.email, password: password.value });
          const result = await call("POST", "/api/v1/invites/accept", { token }, login.access_token);
          signIn(result.access_token);
        }),
      );
    } else {
      const name = el("input", { required: true, maxlength: 160, autocomplete: "name" });
      show(
        title,
        el("p", { class: "muted" }, `Create your account to start working in ${brand}.`),
        submitting(el("form", { novalidate: true }, field("Email", email), field("Your name", name), field("Password", password, "At least 12 characters")), "Create account and join", async () => {
          if (!name.value.trim()) throw new Error(MESSAGES.ACCOUNT_DETAILS_REQUIRED);
          if (password.value.length < 12) throw new Error(MESSAGES.ACCOUNT_PASSWORD_TOO_SHORT);
          const result = await call("POST", "/api/v1/invites/accept", { token, full_name: name.value.trim(), password: password.value });
          signIn(result.access_token);
        }),
      );
      name.focus();
    }
  }

  const routes = { "/signup": signup, "/verify-email": verify, "/forgot-password": forgot, "/reset-password": reset, "/join": join };
  (routes[location.pathname.replace(/\/$/, "")] || signup)();
})();
