/* MarketingIQ operator interface.
 *
 * A dependency-free single-page app served by the FastAPI backend. It talks only to the
 * same-origin /api/v1 endpoints with a short-lived bearer token kept in sessionStorage.
 * All dynamic text is inserted with textContent (never innerHTML) to avoid script injection.
 */
"use strict";

(() => {
  const TOKEN_KEY = "marketingiq.token";
  const meta = (name, fallback) => document.querySelector(`meta[name="${name}"]`)?.content || fallback;
  const BRAND = { name: meta("app-name", "ReachFits"), tagline: meta("app-tagline", "") };
  const ORG_KEY = "marketingiq.org";

  const CRITERION_KINDS = [
    "industry",
    "country",
    "location",
    "employee_min",
    "employee_max",
    "company_size",
    "active_hiring",
    "business_service",
    "keyword",
    "presence_signal",
  ];

  const FRIENDLY_ERRORS = {
    SECTION_NOT_ALLOWED: "You don't have access to this part of ReachFits. Ask an organization admin to add it under User access.",
    SENDING_NOT_ALLOWED: "You can prepare drafts, but sending needs approval from someone allowed to send. Ask an admin under User access.",
    PRODUCT_NOT_ALLOWED: "You don't have access to this product. Ask an admin to add it under User access.",
    MEMBER_CREDIT_LIMIT_REACHED: "You've reached your monthly paid-credit limit. An admin can raise it under User access.",
    ACCESS_ADMIN_UNRESTRICTED: "Admins always have full access. Change the role first to limit what this person can do.",
    ACCESS_UNKNOWN_PRODUCT: "One of the chosen products no longer exists. Refresh the page and try again.",
    ACCESS_UNKNOWN_SECTION: "One of the chosen sections isn't recognised. Refresh the page and try again.",
    AGENT_PRIOR_CONSENT_REQUIRED: "This country requires the person's prior consent for business email. Choose Consent and say how it was given, or reject the draft.",
    WHATSAPP_NOT_CONNECTED: "WhatsApp isn't connected. An admin can connect it on the WhatsApp page.",
    WHATSAPP_WINDOW_CLOSED: "The 24-hour WhatsApp window has closed. WhatsApp only allows an approved template now.",
    WHATSAPP_CONSENT_REQUIRED: "Confirm that this person agreed to be contacted on WhatsApp.",
    WHATSAPP_INTRO_TEMPLATE_MISSING: "Add your approved intro template's name in WhatsApp settings first.",
    WHATSAPP_PHONE_INVALID: "Enter the WhatsApp number with its country code.",
    WHATSAPP_KEY_REJECTED: "Kapso rejected the API key. Check it in WhatsApp settings.",
    WHATSAPP_TEMPLATE_NOT_FOUND: "WhatsApp doesn't know that template, or it isn't approved yet.",
    WHATSAPP_SEND_FAILED: "WhatsApp didn't accept the message. Try again, or check the number.",
    WHATSAPP_UNREACHABLE: "Kapso couldn't be reached. Try again in a minute.",
    WHATSAPP_KEY_AND_NUMBER_REQUIRED: "Enter the Kapso API key and the phone number ID.",
    OPPORTUNITY_KEYWORDS_REQUIRED: "Add at least one search word.",
    OPPORTUNITY_SOURCES_REQUIRED: "Choose at least one place to look.",
    OPPORTUNITY_TENDER_NOT_FOR_OUTREACH: "Tenders are answered through the buyer's official channel, not by outreach.",
    OPPORTUNITY_DOMAIN_REQUIRED: "Enter the buyer's website to add it to companies.",
    GLOBAL_TENDERS_ALREADY_FETCHED_TODAY: "Worldwide tenders were already fetched in the last day; the next fetch runs tomorrow morning.",
    OPPORTUNITY_MIXED_PRODUCTS: "Send signals for one product at a time; one agent run drafts for one product.",
    OUTBOUND_DRAFT_NOT_APPROVED: "Approve the draft before sending it.",
    OUTBOUND_DRAFT_ALREADY_SENT: "This draft has already been sent.",
    OUTBOUND_RECIPIENT_SUPPRESSED: "This recipient is on the suppression list (unsubscribed or blocked).",
    OUTBOUND_VERIFIED_EMAIL_REQUIRED: "The contact needs a verified (VALID) email before sending.",
    OUTBOUND_REQUALIFICATION_REQUIRED:
      "Company intelligence changed since qualification. Re-assess fit and re-qualify first.",
    OUTBOUND_QUALIFICATION_NOT_ACTIONABLE: "The lead is not qualified for outreach.",
    OUTBOUND_BUYER_ROLE_ALIGNMENT_REQUIRED: "The contact does not match the recommended buyer role.",
    OUTBOUND_IDEMPOTENCY_KEY_REUSED: "Send request conflicted with another draft. Try again.",
    REPLY_ALREADY_HANDLED: "This reply was already answered or dismissed.",
    REPLY_RECIPIENT_SUPPRESSED: "This person is unsubscribed or suppressed; the answer was not sent.",
    REPLY_SMTP_NOT_CONFIGURED: "SMTP is not configured, so answers cannot be sent.",
    CAMPAIGN_DRAFT_LANGUAGE_UNSUPPORTED: "That draft language is not supported.",
    CAMPAIGN_DRAFT_VERIFIED_EMAIL_REQUIRED: "Verify the contact's email before drafting a campaign.",
    CAMPAIGN_DRAFT_VALUE_PROPOSITION_REQUIRED:
      "Add a value proposition to the product before drafting campaigns.",
    CAMPAIGN_DRAFT_QUALIFICATION_NOT_ACTIONABLE: "The lead is not qualified for outreach.",
    CAMPAIGN_DRAFT_REQUALIFICATION_REQUIRED:
      "Company intelligence changed. Re-assess fit and re-qualify before drafting.",
    CAMPAIGN_DRAFT_BUYER_ROLE_ALIGNMENT_REQUIRED:
      "The contact does not match the recommended buyer role.",
    CAMPAIGN_DRAFT_ALREADY_APPROVED: "This draft is already approved.",
    CAMPAIGN_DRAFT_ALREADY_REJECTED: "This draft is already rejected.",
    CAMPAIGN_DRAFT_EDIT_REQUIRED_AFTER_REJECTION: "Edit the rejected draft before approving it.",
    CONTACT_DISCOVERY_BUYER_ROLE_REQUIRED:
      "The qualification has no recommended buyer role. Add buyer roles to the product.",
    CONTACT_DISCOVERY_DOMAIN_REQUIRED: "The company needs a domain for contact discovery.",
    EMAIL_FIND_NAME_REQUIRED: "The contact needs a first and last name to find an email.",
    EMAIL_REQUIRED: "Enter an email address to verify.",
    OPPORTUNITY_REQUIRES_SENT_ATTEMPT: "Opportunities can only be created from a sent email.",
    OPPORTUNITY_STAGE_CANNOT_MOVE_BACKWARD: "Opportunity stages cannot move backward.",
    OPPORTUNITY_STAGE_IS_TERMINAL: "This opportunity is already closed.",
    OPPORTUNITY_WON_REQUIRES_PROPOSAL: "Move the opportunity to PROPOSAL before marking it WON.",
    INVALID_OPPORTUNITY_STAGE_TRANSITION: "That stage change is not allowed.",
    ORCHESTRATION_ACTIVE_ICP_REQUIRED: "Activate an ICP for this product first.",
    ORCHESTRATION_CURRENT_FIT_REQUIRED: "A current fit assessment is required first.",
    ORCHESTRATION_ACTIONABLE_QUALIFICATION_REQUIRED: "An actionable qualification is required first.",
    ORCHESTRATION_PROVIDER_CREDIT_APPROVAL_REQUIRED:
      "Contact discovery spends provider credits. Tick “Allow provider credits” to continue.",
  };

  Object.assign(FRIENDLY_ERRORS, {
    PLAYBOOK_NOT_FOUND: "No playbook matches this product yet (playbooks exist for CardIQ, TechSelectAI, Unifyri, AttendanceIQ, ManpowerIQ, CCTVIQ, Yardsyncs, PortSyncs and Terminal Intelligence).",
    EMPLOYEE_NAME_REQUIRED: "Give your marketing employee a name.",
    EMPLOYEE_TIMEZONE_UNKNOWN: "That time zone isn't recognised. Use a name like Asia/Riyadh or Africa/Cairo.",
    EMPLOYEE_WORK_DAYS_INVALID: "Pick at least one working day.",
    EMPLOYEE_SHIFT_HOUR_INVALID: "The shift hour must be between 0 and 23.",
    EMPLOYEE_DAILY_TARGET_OUT_OF_RANGE: "Companies per day must be between 1 and 20.",
    EMPLOYEE_CREDIT_BUDGET_OUT_OF_RANGE: "Paid credits per day must be between 0 and 300.",
    EMPLOYEE_PRODUCT_UNKNOWN: "One of the chosen products no longer exists. Refresh the page and try again.",
    EMPLOYEE_LESSON_EMPTY: "Write the rule first.",
    EMPLOYEE_MESSAGE_EMPTY: "Write a message first.",
    AGENT_PRODUCT_REQUIRED: "Pick the product, or name it in the instruction (for example \"for CardIQ\").",
    AGENT_COMPANIES_NOT_FOUND: "Those companies are no longer in your list. Refresh the page and try again.",
    AGENT_COUNT_OUT_OF_RANGE: "Ask for between 1 and 50 companies per run.",
    AGENT_BUDGET_OUT_OF_RANGE: "The credit budget must be between 0 and 1000.",
    AGENT_LAWFUL_BASIS_REQUIRED: "This person is in Saudi Arabia or Egypt: choose the lawful basis and say how it was obtained before approving.",
    MEDIA_IMAGE_TOO_LARGE: "Images can be up to 1.5 MB. Try a smaller or compressed version.",
    MEDIA_IMAGE_INVALID: "Use a PNG, JPEG, GIF or WebP image.",
    MEDIA_LIMIT_REACHED: "A product can have up to 10 images and videos. Remove one first.",
    MEDIA_VIDEO_LINK_INVALID: "Enter the video address, starting with https://",
    MEDIA_LINK_INVALID: "Links must start with https://",
    MEDIA_NOT_FOUND: "One of the chosen images or videos was removed. Choose again.",
    PLAN_LIMIT_CREDITS: "This month's data credits are used up. Lookups resume next month, or ask us to change your plan.",
    PLAN_LIMIT_AI: "This month's AI allowance is used up. Drafts use templates until next month, or ask us to change your plan.",
    PLAN_LIMIT_SEATS: "Your plan has no free seats. Remove someone or ask us to change your plan.",
    MAILBOX_LIMIT_REACHED: "You can add up to 20 mailboxes.",
    DAILY_SENDING_LIMIT_REACHED: "All your mailboxes have reached today's limit. It will go out on the next working day, or add another mailbox.",
    MAILBOXES_PAUSED: "All your mailboxes are paused. Resume one on the Mailboxes page.",
    DATA_KEY_INVALID: "That doesn't look like an API key.",
    DATA_KEY_REJECTED: "Hunter didn't accept this key. Copy it again from your Hunter account.",
    DATA_PROVIDER_INVALID: "Unknown provider.",
    MAILBOX_NOT_SET_UP: "Add a mailbox first (Account → Mailboxes and data).",
    MAILBOX_FROM_INVALID: "Enter a valid From email address.",
    MAILBOX_HOST_INVALID: "Enter the server name, for example smtp.your-provider.com.",
    MAILBOX_PORT_INVALID: "Enter a port between 1 and 65535.",
    MAILBOX_PASSWORD_REQUIRED: "Enter the mailbox password.",
    INVITE_ALREADY_MEMBER: "This person is already in your organization.",
    INVITE_ROLE_INVALID: "Choose a role.",
    ACCOUNT_EMAIL_INVALID: "Enter a valid email address.",
    TEAM_LAST_ADMIN: "Keep at least one admin in the organization.",
    TEAM_CANNOT_REMOVE_SELF: "You can't remove yourself. Ask another admin.",
    ORGANIZATION_IS_YOURS: "That's your own organization; it can't be paused from here.",
    OUTBOUND_PROVIDER_NOT_CONFIGURED: "Add a mailbox first (Account → Mailboxes and data) before sending.",
    CALENDAR_NOT_CONNECTED: "Connect your Google or Microsoft 365 calendar first (Meetings page).",
    CALENDAR_RECONNECT_NEEDED: "Calendar access has expired. Reconnect your calendar on the Meetings page.",
    CALENDAR_UNAVAILABLE: "Your calendar didn't answer. Try again in a minute.",
    CALENDAR_PROVIDER_NOT_CONFIGURED: "This calendar connection isn't set up on the server yet.",
    PUBLIC_URL_NOT_SET: "Set MARKETINGIQ_PUBLIC_URL in the hosting settings first.",
    BOOKING_LINK_INVALID: "Use 3–48 lowercase letters, numbers or dashes for your booking link.",
    BOOKING_LINK_TAKEN: "That booking link is already used. Try another.",
    BOOKING_HOURS_INVALID: "The end time must be after the start time.",
    BOOKING_DAYS_REQUIRED: "Choose at least one day.",
    BOOKING_LINK_URL_REQUIRED: "Add your meeting link (starting with https://).",
    BOOKING_TIMEZONE_INVALID: "Choose a valid time zone.",
    MEETING_TIME_IN_PAST: "Choose a time in the future.",
    MEETING_GUEST_EMAIL_INVALID: "Enter a valid email address.",
    MEETING_OUTCOME_REQUIRED: "Choose how the meeting went.",
    MEETING_NOT_SCHEDULED: "This meeting is no longer scheduled.",
    SIGNATURE_EMPTY: "The signature is empty after cleaning. Paste the signature text or HTML.",
    SIGNATURE_TOO_LONG: "The signature is too long (20,000 characters at most).",
    SIGNATURE_NAME_REQUIRED: "Give the signature a name and enter your name.",
    SIGNATURE_LIMIT_REACHED: "You can keep up to 10 signatures. Delete one first.",
    AGENT_LANGUAGE_UNSUPPORTED: "The agent writes in English or Arabic.",
    AGENT_ITEM_NOT_WAITING: "This email was already decided.",
    AGENT_SEND_ALREADY_PROCESSED: "This email was already sent or cancelled.",
    OUTBOUND_CONSENT_REQUIRED: "This company is in a country where marketing email needs the person's consent (PDPL). Record the lawful basis in the send dialog, or record consent on the Playbook tab first.",
    STEP_BLOCKED: "This step is blocked (see the reason). Record consent first, or skip it.",
    STEP_ALREADY_CLOSED: "This step is already done or skipped.",
    LEAD_DISQUALIFIED: "This company is disqualified for this product (see the score card).",
    AI_NOT_CONFIGURED: "AI is not configured, so this needs a person to write it.",
    DISCOVERY_NOTES_REQUIRED: "Paste your discovery-call notes first (at least a few sentences).",
    CONSENT_SOURCE_REQUIRED: "Describe how and where the consent was given.",
    COMPANY_DOMAIN_REQUIRED: "Add the company's website domain first.",
    DECISION_MAKERS_PERSONAS_REQUIRED: "Add target personas (or buyer roles) to the product first.",
    HUNTER_NOT_CONFIGURED: "Hunter is not configured, and no email pattern is known for this company yet.",
    EMAIL_VERIFIER_NOT_CONFIGURED: "No email checker is set up. Add a Reoon, ZeroBounce or Hunter API key.",
    CAMPAIGN_DRAFT_CONTACT_EXCLUDED: "This person was excluded. Reset the review to use them.",
    CAMPAIGN_DRAFT_CONTACT_EMPLOYMENT_NOT_CURRENT:
      "Evidence says this person no longer holds the role (or sources conflict). Approve them manually if you know otherwise.",
    OUTBOUND_CONTACT_EXCLUDED: "This person was excluded from outreach.",
    OUTBOUND_CONTACT_EMPLOYMENT_NOT_CURRENT: "Evidence says this person may no longer work there.",
    PERSONA_NAME_DUPLICATE: "Two personas have the same name.",
  });

  const OUTCOME_TEXT = {
    READY_FOR_DRAFT: "Ready: at least one qualified decision-maker has a verified email.",
    EMAIL_UNVERIFIED: "Decision-makers found, but their emails are not verified yet.",
    CONTACT_FOUND_EMAIL_MISSING: "Decision-makers found, but no email yet. Allow provider credits or use Find email.",
    INSUFFICIENT_EVIDENCE: "People found, but the evidence is too weak to target anyone yet.",
    NO_RELEVANT_DECISION_MAKER: "People were found, but none match the target personas.",
    NO_CONTACTS_FOUND: "No named people were found in the sources checked.",
  };

  FRIENDLY_ERRORS.AUTOMATION_POLICY_ALREADY_EXISTS =
    "This company already has a schedule for that product. Manage it under Automation.";

  const STOP_REASONS = {
    DECISION_MAKERS_CONTACT_FOUND_EMAIL_MISSING:
      "Decision-makers found on public sources. Emails are missing: allow provider credits or open Contacts.",
    DECISION_MAKERS_EMAIL_UNVERIFIED: "Decision-makers found; their emails still need verification.",
    DECISION_MAKERS_INSUFFICIENT_EVIDENCE: "People found, but not enough evidence to target them. Review Contacts.",
    DECISION_MAKERS_NO_RELEVANT_DECISION_MAKER: "No one matching the target personas was found.",
    DECISION_MAKERS_NO_CONTACTS_FOUND: "No named people were found. Allow provider credits to search Hunter.",
    HUMAN_CAMPAIGN_GATE: "Ready for you: contacts found. Draft, review and approve a campaign next.",
    NO_READY_STEP: "No further automatic step is available. Check the plan below.",
    PROVIDER_CREDIT_APPROVAL_REQUIRED:
      "Stopped before contact discovery because it spends provider credits.",
  };

  const GOOD = new Set([
    "CONNECTED",
    "ACTIVE", "COMPLETED", "COMPLETE", "SENT", "APPROVED", "VALID", "HIGH_PRIORITY", "QUALIFIED",
    "WON", "EXACT", "STRONG", "A", "B", "available", "DONE", "CURRENT", "true", "MATCH", "FRESH",
  ]);
  const WARN = new Set([
    "NOT_CONFIGURED",
    "DRAFT", "PARTIAL", "PENDING", "RUNNING", "NEEDS_MORE_RESEARCH", "NURTURE", "STALE", "RISKY",
    "ACCEPT_ALL", "C", "READY", "CONFLICTED", "UNVERIFIABLE", "PARTIAL_MATCH", "UNKNOWN",
    "DRAFT_READY", "WAITING_APPROVAL", "QUEUED", "RESEARCHED",
  ]);
  const BAD = new Set([
    "FAILED", "REJECTED", "INVALID", "NOT_QUALIFIED", "LOST", "D", "ARCHIVED", "not_configured",
    "BLOCKED", "false", "NO_MATCH",
  ]);
  const INFO = new Set(["CONTACTED", "RESPONDED", "MEETING", "PROPOSAL", "IN_PROGRESS", "SCHEDULED"]);
  WARN.add("PAUSED");
  ["CURRENT_CONFIRMED", "READY_FOR_DRAFT", "VERIFIED", "HIGH"].forEach((x) => GOOD.add(x));
  ["NEW", "WATCHING", "PURSUING", "BID_SUBMITTED"].forEach((x) => INFO.add(x));
  GOOD.add("WON");
  [
    "CURRENT_LIKELY", "MEDIUM", "EMAIL_UNVERIFIED", "CONTACT_FOUND_EMAIL_MISSING", "CURRENT_UNCERTAIN",
    "PROVIDER_FOUND", "UNVERIFIED", "INSUFFICIENT_EVIDENCE", "LOW", "UNKNOWN", "PATTERN_PREDICTED", "PUBLISHED",
  ].forEach((x) => WARN.add(x));
  ["FORMER", "CONFLICTING", "EXCLUDED", "NOT_RELEVANT", "NONE"].forEach((x) => BAD.add(x));

  const state = {
    token: safeGet(TOKEN_KEY),
    orgId: safeGet(ORG_KEY),
    me: null,
    renderId: 0,
    productCache: null,
  };

  // ---------------------------------------------------------------------------------------
  // Utilities

  function safeGet(key) {
    try {
      return sessionStorage.getItem(key);
    } catch {
      return null;
    }
  }

  function safeSet(key, value) {
    try {
      if (value === null) sessionStorage.removeItem(key);
      else sessionStorage.setItem(key, value);
    } catch {
      /* storage unavailable: keep in memory only */
    }
  }

  function h(tag, props, ...children) {
    const el = document.createElement(tag);
    if (props) {
      for (const [key, value] of Object.entries(props)) {
        if (value === undefined || value === null || value === false) continue;
        if (key === "class") el.className = value;
        else if (key.startsWith("on") && typeof value === "function") {
          el.addEventListener(key.slice(2).toLowerCase(), value);
        } else if (key === "value") el.value = value;
        else if (key === "checked") el.checked = Boolean(value);
        else if (key === "selected") el.selected = Boolean(value);
        else if (value === true) el.setAttribute(key, "");
        else el.setAttribute(key, String(value));
      }
    }
    append(el, children);
    return el;
  }

  function append(el, children) {
    for (const child of children.flat(Infinity)) {
      if (child === null || child === undefined || child === false) continue;
      el.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return el;
  }

  function clear(el) {
    while (el.firstChild) el.removeChild(el.firstChild);
    return el;
  }

  function fmtDate(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return date.toLocaleString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function fmtValue(value) {
    if (value === null || value === undefined || value === "") return "—";
    if (Array.isArray(value)) return value.map(fmtValue).join(", ");
    if (typeof value === "object") {
      if ("min" in value || "max" in value) {
        const min = value.min ?? null;
        const max = value.max ?? null;
        if (min === null && max === null) return "—";
        if (min === null) return `up to ${max}`;
        if (max === null) return `${min}+`;
        return min === max ? String(min) : `${min}–${max}`;
      }
      return JSON.stringify(value);
    }
    if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toFixed(2);
    return String(value);
  }

  function fmtPct(value) {
    if (value === null || value === undefined) return "—";
    const n = Number(value);
    if (Number.isNaN(n)) return String(value);
    return `${Math.round(n <= 1 ? n * 100 : n)}%`;
  }

  function badge(value, label) {
    const text = value === null || value === undefined ? "—" : String(value);
    let tone = "";
    if (GOOD.has(text)) tone = "good";
    else if (WARN.has(text)) tone = "warn";
    else if (BAD.has(text)) tone = "bad";
    else if (INFO.has(text)) tone = "info";
    return h("span", { class: `badge ${tone}`, title: text }, label || humanize(text));
  }

  // NEEDS_MORE_RESEARCH -> "Needs more research"; abbreviations such as AI or SMTP stay as they are.
  const ACRONYMS = new Set(["A", "B", "C", "D", "AI", "SMTP", "IMAP", "ICP", "CIO", "CTO", "CEO", "HR", "IT", "API", "URL", "SA", "AE", "EG", "OM", "KW", "QA", "BH"]);
  function humanize(text) {
    const value = String(text ?? "");
    if (!/^[A-Z0-9_ ]+$/.test(value) && !/^[a-z0-9_]+$/.test(value)) return value;
    if (ACRONYMS.has(value)) return value;
    const words = value.replaceAll("_", " ").toLowerCase().trim();
    return words.charAt(0).toUpperCase() + words.slice(1);
  }

  function slugify(text) {
    return text
      .toLowerCase()
      .normalize("NFKD")
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 100);
  }

  function csv(value) {
    return (value || "")
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);
  }

  function numOrNull(value) {
    if (value === "" || value === null || value === undefined) return null;
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  }

  function newKey() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return `send-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
  }

  function toast(message, isError = false) {
    const box = document.getElementById("toasts");
    const item = h("div", { class: `toast${isError ? " error" : ""}` }, message);
    box.append(item);
    setTimeout(() => item.remove(), isError ? 7000 : 3500);
  }

  // ---------------------------------------------------------------------------------------
  // API

  class ApiError extends Error {
    constructor(status, message) {
      super(message);
      this.status = status;
    }
  }

  function describeError(data, status) {
    if (data && typeof data === "object" && "detail" in data) {
      const detail = data.detail;
      if (typeof detail === "string") return FRIENDLY_ERRORS[detail] || detail;
      if (Array.isArray(detail)) {
        return detail
          .map((item) => {
            const where = (item.loc || []).filter((part) => part !== "body").join(".");
            return where ? `${where}: ${item.msg}` : item.msg;
          })
          .join("; ");
      }
    }
    if (status === 403) return "You do not have permission for this action.";
    if (status >= 500) return "The server hit an error. Please try again.";
    return `Request failed (${status}).`;
  }

  async function api(method, path, body) {
    const headers = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (state.token) headers.Authorization = `Bearer ${state.token}`;
    const response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
    });
    const text = await response.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = text;
      }
    }
    if (response.status === 401 && state.token && !path.endsWith("/auth/login")) {
      logout("Your session expired. Please sign in again.");
      throw new ApiError(401, "Session expired");
    }
    if (!response.ok) throw new ApiError(response.status, describeError(data, response.status));
    return data;
  }

  const orgPath = (path) => `/api/v1/organizations/${encodeURIComponent(state.orgId)}${path}`;
  const get = (path) => api("GET", orgPath(path));
  const post = (path, body = {}) => api("POST", orgPath(path), body);
  const put = (path, body) => api("PUT", orgPath(path), body);
  const patch = (path, body) => api("PATCH", orgPath(path), body);

  async function soft(promise, fallback = null) {
    try {
      return await promise;
    } catch (error) {
      if (error.status === 401) throw error;
      return fallback;
    }
  }

  async function run(button, action, successMessage) {
    const buttons = button ? [button] : [];
    buttons.forEach((b) => (b.disabled = true));
    try {
      const result = await action();
      if (successMessage) toast(successMessage);
      return result;
    } catch (error) {
      if (error.status !== 401) toast(error.message, true);
      return undefined;
    } finally {
      buttons.forEach((b) => (b.disabled = false));
    }
  }

  async function products(force = false) {
    if (!state.productCache || force) state.productCache = await get("/products");
    return state.productCache;
  }

  // ---------------------------------------------------------------------------------------
  // Modal

  function modal(title, bodyNodes, { submitLabel = "Save", onSubmit, danger = false } = {}) {
    const error = h("div", { class: "error-text", hidden: true });
    const submit = h("button", { class: `btn ${danger ? "danger" : "primary"}`, type: "submit" }, submitLabel);
    const close = () => backdrop.remove();
    const form = h(
      "form",
      {
        class: "modal",
        onsubmit: async (event) => {
          event.preventDefault();
          submit.disabled = true;
          error.hidden = true;
          try {
            await onSubmit();
            close();
          } catch (err) {
            if (err.status === 401) {
              close();
              return;
            }
            error.textContent = err.message;
            error.hidden = false;
          } finally {
            submit.disabled = false;
          }
        },
      },
      h("h2", null, title),
      error,
      bodyNodes,
      h(
        "div",
        { class: "actions" },
        h("button", { class: "btn", type: "button", onclick: close }, "Cancel"),
        onSubmit ? submit : null,
      ),
    );
    const backdrop = h(
      "div",
      {
        class: "modal-backdrop",
        onclick: (event) => {
          if (event.target === backdrop) close();
        },
      },
      form,
    );
    document.body.append(backdrop);
    const first = form.querySelector("input, select, textarea");
    if (first) first.focus();
    return { close };
  }

  function field(label, input, hint) {
    return h("label", { class: "field" }, h("span", null, label), input, hint ? h("span", { class: "hint" }, hint) : null);
  }

  function input(props = {}) {
    return h("input", { type: "text", ...props });
  }

  function select(options, props = {}) {
    return h(
      "select",
      props,
      options.map((opt) =>
        typeof opt === "string"
          ? h("option", { value: opt, selected: props.value === opt }, opt)
          : h("option", { value: opt.value, selected: props.value === opt.value }, opt.label),
      ),
    );
  }

  function table(columns, rows, { onRowClick, empty = "Nothing here yet.", selectedId } = {}) {
    if (!rows || rows.length === 0) return h("div", { class: "empty" }, empty);
    return h(
      "div",
      { class: "table-wrap" },
      h(
        "table",
        null,
        h("thead", null, h("tr", null, columns.map((col) => h("th", null, col.label)))),
        h(
          "tbody",
          null,
          rows.map((row) =>
            h(
              "tr",
              {
                class: [onRowClick ? "clickable" : "", selectedId && row.id === selectedId ? "selected" : ""]
                  .filter(Boolean)
                  .join(" "),
                onclick: onRowClick
                  ? (event) => {
                      if (event.target.closest("button, a, input, select")) return;
                      onRowClick(row);
                    }
                  : null,
              },
              columns.map((col) => h("td", null, col.render ? col.render(row) : fmtValue(row[col.key]))),
            ),
          ),
        ),
      ),
    );
  }

  function genericTable(items, empty) {
    if (!items || items.length === 0) return h("div", { class: "empty" }, empty || "No data yet.");
    const keys = Object.keys(items[0]).filter((key) => !key.endsWith("_id") && key !== "organization_id");
    return table(
      keys.map((key) => ({
        label: key.replaceAll("_", " "),
        key,
        render: (row) => (key.endsWith("rate") ? fmtPct(row[key]) : fmtValue(row[key])),
      })),
      items,
    );
  }

  function jsonDetails(label, value) {
    if (value === null || value === undefined) return null;
    return h("details", null, h("summary", null, label), h("pre", { class: "json" }, JSON.stringify(value, null, 2)));
  }

  function kv(pairs) {
    return h(
      "dl",
      { class: "kv" },
      pairs.filter(Boolean).map(([key, value]) => [h("dt", null, key), h("dd", null, value instanceof Node ? value : fmtValue(value))]),
    );
  }

  // ---------------------------------------------------------------------------------------
  // Auth & shell

  function logout(message) {
    state.token = null;
    state.me = null;
    state.productCache = null;
    safeSet(TOKEN_KEY, null);
    renderLogin(message);
  }

  function renderLogin(message) {
    const root = clear(document.getElementById("app"));
    const error = h("div", { class: "error-text", hidden: !message }, message || "");
    const email = input({ type: "email", name: "email", autocomplete: "username", required: true });
    const password = input({ type: "password", name: "password", autocomplete: "current-password", required: true, minlength: 8 });
    const submit = h("button", { class: "btn primary", type: "submit" }, "Sign in");
    root.append(
      h(
        "div",
        { class: "login-wrap" },
        h(
          "form",
          {
            class: "card login-card",
            onsubmit: async (event) => {
              event.preventDefault();
              submit.disabled = true;
              error.hidden = true;
              try {
                const result = await api("POST", "/api/v1/auth/login", {
                  email: email.value.trim(),
                  password: password.value,
                });
                state.token = result.access_token;
                safeSet(TOKEN_KEY, state.token);
                await boot();
              } catch (err) {
                error.textContent = err.status === 401 ? "Incorrect email or password." : err.message;
                error.hidden = false;
              } finally {
                submit.disabled = false;
              }
            },
          },
          h("a", { class: "brand", href: "/" }, h("img", { src: "/static/favicon.svg", alt: "" }), brandWord()),
          h("h1", { class: "login-title" }, "Welcome back"),
          h("p", { class: "muted" }, `Sign in to ${BRAND.name}.`),
          error,
          field("Email", email),
          field("Password", password),
          submit,
          h("p", { class: "login-links small" },
            h("a", { href: "/forgot-password" }, "Forgot your password?"),
            h("a", { href: "/signup" }, `New to ${BRAND.name}? Request access`),
          ),
        ),
      ),
    );
    email.focus();
  }

  async function boot() {
    if (!state.token) {
      renderLogin();
      return;
    }
    try {
      state.me = await api("GET", "/api/v1/me");
    } catch (error) {
      if (error.status !== 401) renderLogin(error.message);
      return;
    }
    const memberships = state.me.memberships || [];
    if (memberships.length === 0) {
      const root = clear(document.getElementById("app"));
      root.append(
        h(
          "div",
          { class: "login-wrap" },
          h(
            "div",
            { class: "card login-card" },
            h("h2", null, "No organization access"),
            h("p", null, "Your account is not a member of any organization yet. Ask an administrator to add you."),
            h("button", { class: "btn", onclick: () => logout() }, "Sign out"),
          ),
        ),
      );
      return;
    }
    if (!memberships.some((m) => m.organization_id === state.orgId)) {
      state.orgId = memberships[0].organization_id;
      safeSet(ORG_KEY, state.orgId);
    }
    const active = currentMembership();
    if (active && active.organization_status && active.organization_status !== "ACTIVE") {
      renderAccountStatus(active);
      return;
    }
    if (!location.hash || location.hash === "#" || location.hash === "#/") location.hash = "#/dashboard";
    else render();
  }

  // Page key -> access section (application/access.py). Pages not listed are always open.
  const PAGE_SECTION = {
    agent: "agent", employee: "agent", replies: "replies", whatsapp: "whatsapp", meetings: "meetings",
    "follow-ups": "follow-ups", opportunities: "opportunities", "global-tenders": "opportunities",
    companies: "companies", automation: "automation", products: "products", signatures: "signatures",
    suppressions: "suppressions", reports: "reports", insights: "reports", costs: "reports", mailbox: "mailboxes",
  };

  function canOpen(pageKey) {
    const sections = currentMembership()?.access?.sections;
    const section = PAGE_SECTION[pageKey];
    return !sections || !section || sections.includes(section);
  }

  function isAdmin() {
    return currentMembership()?.role === "ORGANIZATION_ADMIN";
  }

  function currentMembership() {
    return (state.me?.memberships || []).find((m) => m.organization_id === state.orgId);
  }

  function shell(active, content) {
    const membership = currentMembership();
    const memberships = state.me.memberships || [];
    const counts = state.navCounts || {};
    const link = (href, label, key) =>
      !canOpen(key) ? null : h(
        "a",
        { href, class: active === key ? "active" : "", "aria-current": active === key ? "page" : null },
        h("span", null, label),
        counts[key] ? h("span", { class: "count", "aria-label": `${counts[key]} waiting` }, String(counts[key])) : null,
      );
    const group = (title) => h("div", { class: "nav-group" }, title);
    const orgSwitch =
      memberships.length > 1
        ? select(
            memberships.map((m) => ({ value: m.organization_id, label: m.organization_name || m.organization_id })),
            {
              value: state.orgId,
              onchange: (event) => {
                state.orgId = event.target.value;
                state.productCache = null;
                safeSet(ORG_KEY, state.orgId);
                location.hash = "#/dashboard";
                render();
              },
            },
          )
        : null;
    return h(
      "div",
      { class: "shell" },
      h(
        "aside",
        { class: "sidebar" },
        h("a", { class: "brand", href: "#/dashboard" }, h("img", { src: "/static/favicon.svg", alt: "" }), brandWord()),
        h(
          "nav",
          { class: "nav" },
          group("Today"),
          link("#/dashboard", "Overview", "dashboard"),
          link("#/employee", "Marketing employee", "employee"),
          link("#/agent", "Campaign agent", "agent"),
          link("#/replies", "Replies", "replies"),
          link("#/whatsapp", "WhatsApp", "whatsapp"),
          link("#/meetings", "Meetings", "meetings"),
          link("#/follow-ups", "Follow-ups", "follow-ups"),
          group("Pipeline"),
          link("#/opportunities", "Opportunities", "opportunities"),
          link("#/global-tenders", "Worldwide tenders", "global-tenders"),
          link("#/companies", "Companies", "companies"),
          link("#/automation", "Automation", "automation"),
          group("Setup"),
          link("#/products", "Products & ICPs", "products"),
          link("#/signatures", "Email signatures", "signatures"),
          link("#/suppressions", "Do-not-contact list", "suppressions"),
          group("Reports"),
          link("#/reports", "Dashboard", "reports"),
          link("#/insights", "Insights", "insights"),
          link("#/costs", "Costs", "costs"),
          group("Account"),
          link("#/team", "Team and plan", "team"),
          isAdmin() ? link("#/access", "User access", "access") : null,
          link("#/mailbox", "Mailboxes and data", "mailbox"),
          state.me.is_super_admin ? link("#/admin", "Organizations", "admin") : null,
        ),
        h("div", { class: "spacer" }),
        orgSwitch,
        h(
          "div",
          { class: "who" },
          h("strong", null, membership?.organization_name || "Organization"),
          h("div", null, state.me.email),
          h("div", null, humanize(membership?.role || "")),
          h("a", { href: "#", onclick: (e) => (e.preventDefault(), logout()) }, "Sign out"),
        ),
      ),
      h("main", { class: "main" }, content),
    );
  }

  function pageHead(title, sub, actions, crumbs) {
    return h(
      "div",
      { class: "page-head" },
      h("div", null, crumbs ? h("div", { class: "crumbs" }, crumbs) : null, h("h1", null, title), sub ? h("div", { class: "sub" }, sub) : null),
      actions ? h("div", { class: "row" }, actions) : null,
    );
  }

  // ---------------------------------------------------------------------------------------
  // Router

  const routes = [
    [/^#\/dashboard$/, "dashboard", () => viewDashboard()],
    [/^#\/products$/, "products", () => viewProducts()],
    [/^#\/products\/([^/]+)$/, "products", (m) => viewProduct(m[1])],
    [/^#\/companies$/, "companies", () => viewCompanies()],
    [/^#\/companies\/([^/]+)(?:\/([a-z]+))?$/, "companies", (m) => viewCompany(m[1], m[2] || "overview")],
    [/^#\/automation$/, "automation", () => viewAutomation()],
    [/^#\/employee$/, "employee", () => viewEmployee()],
    [/^#\/agent$/, "agent", () => viewAgent()],
    [/^#\/agent\/([^/]+)$/, "agent", (m) => viewAgentRun(m[1])],
    [/^#\/insights$/, "insights", () => viewInsights()],
    [/^#\/suppressions$/, "suppressions", () => viewSuppressions()],
    [/^#\/signatures$/, "signatures", () => viewSignatures()],
    [/^#\/team$/, "team", () => viewTeam()],
    [/^#\/access$/, "access", () => viewAccess()],
    [/^#\/mailbox$/, "mailbox", () => viewMailbox()],
    [/^#\/admin$/, "admin", () => viewAdmin()],
    [/^#\/follow-ups$/, "follow-ups", () => viewFollowUps()],
    [/^#\/replies$/, "replies", () => viewReplies()],
    [/^#\/whatsapp$/, "whatsapp", () => viewWhatsApp(null)],
    [/^#\/whatsapp\/([\w-]+)$/, "whatsapp", (m) => viewWhatsApp(m[1])],
    [/^#\/meetings(?:\/([a-z-]+))?$/, "meetings", (m) => viewMeetings(m[1])],
    [/^#\/opportunities(?:\?.*)?$/, "opportunities", () => viewOpportunities()],
    [/^#\/global-tenders(?:\?.*)?$/, "global-tenders", () => viewGlobalTenders()],
    [/^#\/costs$/, "costs", () => viewCosts()],
    [/^#\/reports$/, "reports", () => viewReports()],
  ];

  async function render() {
    if (!state.me) return;
    const id = ++state.renderId;
    const hash = location.hash || "#/dashboard";
    const match = routes.map(([re, key, fn]) => [hash.match(re), key, fn]).find(([m]) => m);
    const [m, key, fn] = match || [null, "dashboard", () => viewDashboard()];
    const root = clear(document.getElementById("app"));
    root.append(shell(key, h("div", { class: "boot" }, "Loading…")));
    refreshNavCounts();
    let content;
    try {
      content = canOpen(key)
        ? await fn(m)
        : h("div", { class: "card" }, h("h2", null, "You don't have access to this page"), h("p", null, "Ask an organization admin to add it under User access."));
    } catch (error) {
      if (error.status === 401) return;
      content = h("div", { class: "card" }, h("h2", null, "Something went wrong"), h("p", null, error.message));
    }
    if (id !== state.renderId) return;
    clear(root).append(shell(key, content));
  }

  const refresh = () => {
    state.navCountsAt = 0;
    return render();
  };

  // Amber counters in the menu: replies and follow-ups waiting for a person.
  async function refreshNavCounts() {
    if (Date.now() - (state.navCountsAt || 0) < 60000) return;
    state.navCountsAt = Date.now();
    const [replies, followUps, meetings] = await Promise.all([
      soft(get("/replies?status=NEW"), null),
      soft(get("/follow-ups?status=AWAITING_APPROVAL"), null),
      soft(get("/meetings"), null),
    ]);
    const next = {
      replies: replies?.length || 0,
      "follow-ups": followUps?.length || 0,
      meetings: (meetings || []).filter((m) => m.needs_outcome).length,
    };
    const changed = JSON.stringify(next) !== JSON.stringify(state.navCounts || {});
    state.navCounts = next;
    if (changed) {
      const nav = document.querySelector(".sidebar");
      if (nav) {
        const key = (location.hash.match(/^#\/([a-z-]+)/) || [])[1] || "dashboard";
        const fresh = shell(key, h("div")).querySelector(".sidebar");
        nav.replaceWith(fresh);
      }
    }
  }

  // ---------------------------------------------------------------------------------------
  // Dashboard

  async function viewDashboard() {
    const [productList, companies, research, outbound, ai, replies, followUps, report] = await Promise.all([
      products(true),
      get("/companies"),
      soft(get("/providers/status"), []),
      soft(get("/outbound/providers/status"), []),
      soft(get("/campaign-ai/status"), null),
      soft(get("/replies?status=NEW"), []),
      soft(get("/follow-ups?status=AWAITING_APPROVAL"), []),
      soft(get("/costs/report?days=30"), null),
    ]);
    const [meetings, calendar] = await Promise.all([soft(get("/meetings"), []), soft(get("/calendar"), null)]);
    const toRecord = meetings.filter((m) => m.needs_outcome).length;
    const nextMeeting = meetings.find((m) => !m.needs_outcome && m.status === "SCHEDULED");
    const calendarOk = calendar?.connection?.status === "ACTIVE";
    const activeProducts = productList.filter((p) => p.status === "ACTIVE");
    const funnel = report?.funnel || {};
    const toResearch = companies.filter((c) => (c.lifecycle_status || "discovered") === "discovered").length;

    // What a person should do today, most time-sensitive first.
    const needs = [
      [replies.length, true, "Prospect replies to answer", "Each has a suggested answer and two meeting times.", "#/replies", "Answer replies"],
      [followUps.length, true, "Follow-ups waiting for approval", "They are due now; send, edit or skip each one.", "#/follow-ups", "Review follow-ups"],
      [toRecord, true, "Meetings to record", nextMeeting ? `Next: ${nextMeeting.guest_name}, ${meetingWhen(nextMeeting)}` : "Say how each meeting went so the pipeline moves on.", "#/meetings", "Open meetings"],
      [toResearch, false, "Companies not worked on yet", "Advance them to research, qualify and find decision makers.", "#/companies", "Open companies"],
    ];
    const due = needs.filter(([count, urgent]) => urgent && count > 0);

    const hasIcp =
      activeProducts.length > 0 &&
      (await Promise.all(activeProducts.map((p) => soft(get(`/products/${p.id}/icps`), [])))).some((list) => list.some((icp) => icp.is_active));
    const sending = outbound.find((p) => p.provider_key === "SMTP");
    const mailbox = await soft(get("/mailbox/status"), null);
    const hunter = research.find((p) => p.provider_key === "HUNTER");
    const setup = [
      [activeProducts.length > 0, "Add and activate a product", "What you sell, the value proposition and the buyer roles.", "#/products"],
      [hasIcp, "Set an ideal customer profile", "Industries, countries and company size you sell to.", "#/products"],
      [companies.length > 0, "Add target companies", "One by one, a CSV list, or your own contact list.", "#/companies"],
      [Boolean(sending?.configured), "Connect email sending", "SMTP settings in the hosting environment.", null],
      [Boolean(mailbox?.configured), "Connect reply detection", "IMAP settings for the same mailbox, so replies stop follow-ups and appear under Replies.", null],
    ];
    const setupDone = setup.every(([done]) => done);
    const money = (value) => (value == null ? "—" : `${report.currency} ${Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 })}`);

    return h(
      "div",
      null,
      pageHead("Today", due.length ? "Start with the items marked in amber." : `${currentMembership()?.organization_name || ""}: nothing is waiting for you.`),
      h(
        "div",
        { class: "card" },
        h("div", { class: "card-head" }, h("h2", null, "Needs you")),
        due.length === 0 ? h("div", { class: "all-clear" }, "✓ No replies or follow-ups are waiting.") : null,
        h(
          "ul",
          { class: "needs" },
          needs.map(([count, urgent, title, text, href, action]) =>
            h(
              "li",
              { class: urgent && count > 0 ? "due" : "" },
              h("div", { class: "n" }, String(count)),
              h("div", { class: "what" }, h("strong", null, title), h("span", { class: "muted small" }, text)),
              h("a", { class: `btn ${urgent && count > 0 ? "primary" : ""}`, href }, action),
            ),
          ),
        ),
      ),
      report
        ? h(
            "div",
            { class: "card" },
            h("div", { class: "card-head" }, h("h2", null, "Last 30 days"), h("a", { href: "#/costs", class: "small" }, "Costs and rates")),
            h(
              "div",
              { class: "figures" },
              [
                ["Emails sent", funnel.emails_sent ?? 0],
                ["Replies", funnel.replies ?? 0],
                ["Meetings", funnel.meetings ?? 0],
                ["Won", funnel.won ?? 0],
                ["Cost per meeting", money(report.unit_costs?.per_meeting)],
              ].map(([label, value]) => h("div", null, h("div", { class: "value" }, String(value)), h("div", { class: "label" }, label))),
            ),
          )
        : null,
      h(
        "div",
        { class: "grid cols-2" },
        setupDone
          ? null
          : h(
              "div",
              { class: "card" },
              h("h2", null, "Finish setting up"),
              h(
                "ol",
                { class: "steps" },
                setup.map(([done, title, text, href], index) =>
                  h(
                    "li",
                    null,
                    h("div", { class: `num ${done ? "done" : ""}` }, done ? "✓" : String(index + 1)),
                    h("div", null, href ? h("a", { href }, h("strong", null, title)) : h("strong", null, title), h("div", { class: "muted small" }, text)),
                  ),
                ),
              ),
            ),
        setupDone
          ? null
          : h(
          "div",
          { class: "card" },
          h("h2", null, "Connections"),
          table(
            [
              { label: "Service", render: (r) => r[0] },
              { label: "Status", render: (r) => badge(r[1] ? "CONNECTED" : "NOT_CONFIGURED") },
              { label: "Note", render: (r) => h("span", { class: "muted small" }, r[2]) },
            ],
            [
              ["Email sending", Boolean(sending?.configured), "Your SMTP mailbox"],
              ["Reply detection", Boolean(mailbox?.configured), mailbox?.configured
                ? `Checks ${mailbox.mailbox} every 10 minutes${mailbox.last_activity_at ? ` · new mail last processed ${fmtDate(mailbox.last_activity_at)}` : ""}`
                : "Add IMAP_HOST, IMAP_USERNAME and IMAP_PASSWORD in the hosting settings"],
              ["Company and people data (Hunter)", Boolean(hunter?.credentials_configured), "Uses provider credits"],
              ["AI writing", Boolean(ai?.configured), ai?.model ? `Model ${ai.model}` : ""],
              ["Your calendar", calendarOk, calendarOk ? `${calendar.connection.account_email || ""} · booking page ${calendar.settings?.enabled ? "on" : "off"}` : "Connect Google or Microsoft 365 on the Meetings page"],
            ],
          ),
          h("p", { class: "muted small" }, "Change these in the hosting environment settings."),
        ),
      ),
      setupDone
        ? h(
            "div",
            { class: "connections" },
            h("span", { class: "muted small" }, "Connections"),
            [
              ["Email sending", Boolean(sending?.configured)],
              ["Hunter", Boolean(hunter?.credentials_configured)],
              ["AI writing", Boolean(ai?.configured)],
              ["Calendar", calendarOk],
            ].map(([label, ok]) => h("span", { class: `badge ${ok ? "good" : "warn"}` }, `${label}: ${ok ? "connected" : "not set up"}`)),
          )
        : null,
    );
  }

  // ---------------------------------------------------------------------------------------
  // Products & ICPs

  function criteriaEditor(initial = []) {
    const list = h("div");
    const datalistId = "criteria-kinds";
    if (!document.getElementById(datalistId)) {
      document.body.append(h("datalist", { id: datalistId }, CRITERION_KINDS.map((k) => h("option", { value: k }))));
    }
    const addRow = (item = { kind: "industry", value: "", weight: 3, required: false }) => {
      const kind = input({ list: datalistId, value: item.kind, placeholder: "kind", "aria-label": "Criterion kind" });
      const value = input({ value: item.value, placeholder: "value, e.g. Logistics", "aria-label": "Criterion value" });
      const weight = input({ type: "number", min: 1, max: 100, value: item.weight ?? 3, "aria-label": "Weight" });
      const required = h("input", { type: "checkbox", checked: item.required, "aria-label": "Required" });
      const row = h(
        "div",
        { class: "criteria-row" },
        kind,
        value,
        weight,
        h("label", { class: "row small" }, required, "Required"),
        h("button", { class: "btn small", type: "button", title: "Remove", onclick: () => row.remove() }, "×"),
      );
      row._read = () => ({
        kind: kind.value.trim(),
        value: value.value.trim(),
        weight: Number(weight.value) || 3,
        required: required.checked,
      });
      list.append(row);
    };
    initial.forEach((item) => addRow(item));
    const node = h(
      "div",
      { class: "field" },
      h("span", { class: "small muted" }, "Kind · value · weight (1–100) · required"),
      list,
      h("button", { class: "btn small", type: "button", onclick: () => addRow() }, "+ Add criterion"),
    );
    return {
      node,
      value: () => [...list.children].map((row) => row._read()).filter((c) => c.kind && c.value),
    };
  }

  function openProductForm(product, onSaved) {
    const name = input({ value: product?.name || "", required: true, maxlength: 200 });
    const slug = input({ value: product?.slug || "", required: true, pattern: "[a-z0-9]+(-[a-z0-9]+)*", maxlength: 100 });
    if (!product) name.addEventListener("input", () => (slug.value = slugify(name.value)));
    const description = h("textarea", { maxlength: 10000 }, product?.description || "");
    const value = h("textarea", { maxlength: 10000 }, product?.value_proposition || "");
    const knowledge = h("textarea", { maxlength: 20000, rows: 6 }, product?.knowledge_base || "");
    const booking = input({ type: "url", value: product?.booking_url || "", maxlength: 500, pattern: "https://.+", placeholder: "https://calendly.com/you/20min" });
    const proofs = h("textarea", { rows: 3, maxlength: 2400, placeholder: "One per line, e.g. Cut truck waiting time at the gate by 30% in the first month" });
    proofs.value = (product?.proof_points || []).join("\n");
    const min = input({ type: "number", min: 0, value: product?.employee_min ?? "" });
    const max = input({ type: "number", min: 0, value: product?.employee_max ?? "" });
    const primary = input({ value: (product?.primary_buyer_roles || []).join(", ") });
    const secondary = input({ value: (product?.secondary_buyer_roles || []).join(", ") });
    const criteria = criteriaEditor(product?.criteria || []);
    modal(
      product ? `Edit ${product.name}` : "New product",
      [
        h("div", { class: "form-grid" }, field("Name", name), field("Slug", slug, "Lowercase letters, numbers and hyphens")),
        field("Description", description),
        field("Value proposition", value, "Required for campaign drafting: the core benefit for the buyer."),
        field("Knowledge base for replies", knowledge, "FAQ, pricing notes, integrations, links. The reply assistant answers only from this and the value proposition."),
        field("Meeting booking link", booking, "Optional: your Calendly / Google or Microsoft booking page, offered with two suggested times."),
        field("Proof points", proofs, "Real results from customers, one per line. The proof-point email variant quotes one word for word; leave empty if you don't have any yet."),
        h("div", { class: "form-grid" }, field("Min employees", min), field("Max employees", max)),
        field("Primary buyer roles", primary, "Comma separated, e.g. CIO, IT Director, HR Director"),
        field("Secondary buyer roles", secondary, "Comma separated"),
        h("h3", null, "Product criteria"),
        criteria.node,
      ],
      {
        submitLabel: product ? "Save product" : "Create product",
        onSubmit: async () => {
          const body = {
            name: name.value.trim(),
            slug: slug.value.trim(),
            description: description.value.trim() || null,
            value_proposition: value.value.trim() || null,
            knowledge_base: knowledge.value.trim() || null,
            booking_url: booking.value.trim() || null,
            proof_points: proofs.value.split("\n").map((x) => x.trim()).filter(Boolean).slice(0, 8),
            employee_min: numOrNull(min.value),
            employee_max: numOrNull(max.value),
            primary_buyer_roles: csv(primary.value),
            secondary_buyer_roles: csv(secondary.value),
            criteria: criteria.value(),
          };
          const saved = product ? await put(`/products/${product.id}`, body) : await post("/products", body);
          state.productCache = null;
          toast(product ? "Product saved" : "Product created");
          onSaved(saved);
        },
      },
    );
  }

  function openIcpForm(productId, icp, onSaved) {
    const name = input({ value: icp?.name || "", required: true, maxlength: 200 });
    const min = input({ type: "number", min: 0, value: icp?.employee_min ?? "" });
    const max = input({ type: "number", min: 0, value: icp?.employee_max ?? "" });
    const criteria = criteriaEditor(
      icp?.criteria || [
        { kind: "industry", value: "", weight: 5, required: false },
        { kind: "country", value: "", weight: 3, required: false },
      ],
    );
    modal(
      icp ? `Revise ICP: ${icp.name}` : "New ideal customer profile",
      [
        icp ? h("p", { class: "muted" }, "Saving creates a new ICP version. Earlier assessments keep the version they used.") : null,
        field("Name", name),
        h("div", { class: "form-grid" }, field("Min employees", min), field("Max employees", max)),
        h("h3", null, "Targeting criteria"),
        criteria.node,
      ],
      {
        submitLabel: icp ? "Save new version" : "Create ICP",
        onSubmit: async () => {
          const body = {
            name: name.value.trim(),
            employee_min: numOrNull(min.value),
            employee_max: numOrNull(max.value),
            criteria: criteria.value(),
          };
          const saved = icp ? await put(`/icps/${icp.id}`, body) : await post(`/products/${productId}/icps`, body);
          toast(icp ? "ICP saved" : "ICP created");
          onSaved(saved);
        },
      },
    );
  }

  async function viewProducts() {
    const list = await products(true);
    return h(
      "div",
      null,
      pageHead(
        "Products & ICPs",
        "What you sell and who you sell it to.",
        h("button", { class: "btn primary", onclick: () => openProductForm(null, (p) => (location.hash = `#/products/${p.id}`)) }, "+ New product"),
      ),
      h(
        "div",
        { class: "card" },
        table(
          [
            { label: "Product", render: (p) => h("strong", null, p.name) },
            { label: "Status", render: (p) => badge(p.status) },
            { label: "Primary buyer roles", render: (p) => fmtValue(p.primary_buyer_roles) },
            { label: "Criteria", render: (p) => (p.criteria || []).length },
            { label: "Updated", render: (p) => fmtDate(p.updated_at) },
          ],
          list,
          { onRowClick: (p) => (location.hash = `#/products/${p.id}`), empty: "No products yet. Create your first product." },
        ),
      ),
    );
  }

  // ---------------------------------------------------------------------------------------
  // Product images and videos for emails

  const MEDIA_TIP = "Mail apps can't play video, so a video shows as a preview picture (YouTube) or a button that opens it. Keep first emails light: one image or one video works best for reaching the inbox.";

  function readFileAsDataUrl(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("The file couldn't be read."));
      reader.readAsDataURL(file);
    });
  }

  function mediaThumb(m) {
    if (m.preview_url) return h("img", { class: "media-thumb", src: m.preview_url, alt: m.title, loading: "lazy" });
    return h("div", { class: "media-thumb media-play", "aria-hidden": "true" }, "▶");
  }

  function productMediaCard(productId) {
    const card = h("div", { class: "card" }, h("p", { class: "muted" }, "Loading images and videos…"));
    const draw = async () => {
      const list = await soft(get(`/products/${productId}/media`), []);
      const fileInput = h("input", { type: "file", accept: "image/png,image/jpeg,image/gif,image/webp", class: "visually-hidden" });
      const addImage = h("button", { class: "btn" }, "Add image");
      addImage.onclick = () => fileInput.click();
      fileInput.onchange = () => {
        const file = fileInput.files?.[0];
        if (!file) return;
        if (file.size > 1500000) { toast("Images can be up to 1.5 MB. Try a smaller or compressed version.", true); return; }
        const title = input({ value: file.name.replace(/\.[a-z0-9]+$/i, "").replace(/[-_]+/g, " "), maxlength: 160 });
        const link = input({ type: "url", maxlength: 1000, placeholder: "https://… (optional)" });
        const byDefault = h("input", { type: "checkbox" });
        modal("Add image", [
          field("Description", title, "Shown if the image doesn't load, and read by screen readers."),
          field("Opens this page when clicked", link),
          h("label", { class: "check" }, byDefault, " Include in emails by default"),
        ], {
          submitLabel: "Upload image",
          onSubmit: async () => {
            const data = await readFileAsDataUrl(file);
            await post(`/products/${productId}/media`, { kind: "IMAGE", data, title: title.value.trim() || null, link_url: link.value.trim() || null, include_by_default: byDefault.checked });
            toast("Image added");
            draw();
          },
        });
        fileInput.value = "";
      };
      const addVideo = h("button", { class: "btn" }, "Add video link");
      addVideo.onclick = () => {
        const url = input({ type: "url", required: true, maxlength: 1000, placeholder: "https://www.youtube.com/watch?v=…" });
        const title = input({ maxlength: 160, placeholder: "Watch: how it works in 2 minutes" });
        const byDefault = h("input", { type: "checkbox" });
        modal("Add video link", [
          field("Video address", url, "YouTube links show a preview picture; other links show a button."),
          field("Text shown with it", title),
          h("label", { class: "check" }, byDefault, " Include in emails by default"),
        ], {
          submitLabel: "Add video",
          onSubmit: async () => {
            await post(`/products/${productId}/media`, { kind: "VIDEO", link_url: url.value.trim(), title: title.value.trim() || null, include_by_default: byDefault.checked });
            toast("Video added");
            draw();
          },
        });
      };
      const rows = list.map((m) => {
        const def = h("input", { type: "checkbox", checked: m.include_by_default });
        def.onchange = () => run(def, () => patch(`/products/${productId}/media/${m.id}`, { include_by_default: def.checked }), def.checked ? "Included by default" : "Not included by default").catch(() => draw());
        const remove = h("button", { class: "btn small danger" }, "Remove");
        remove.onclick = () => run(remove, async () => {
          if (!confirm(`Remove "${m.title}"? Emails already sent keep showing it only if it is still here.`)) return;
          await api("DELETE", orgPath(`/products/${productId}/media/${m.id}`));
          draw();
        }, "Removed");
        return h("div", { class: "media-row" },
          mediaThumb(m),
          h("div", { class: "media-info" },
            h("strong", null, m.title),
            h("div", { class: "muted small" }, m.kind === "VIDEO" ? "Video link" : `Image · ${Math.round((m.size_bytes || 0) / 1024)} KB`),
            m.link_url ? h("a", { class: "small", href: m.link_url, target: "_blank", rel: "noopener noreferrer" }, m.kind === "VIDEO" ? "Open video" : "Opens a page") : null,
          ),
          h("label", { class: "check small" }, def, " Default"),
          remove,
        );
      });
      card.replaceChildren(
        h("div", { class: "card-head" }, h("h2", null, "Images and videos for emails"), h("div", { class: "row" }, addImage, addVideo, fileInput)),
        list.length ? h("div", { class: "media-list" }, rows) : h("p", { class: "muted" }, "No images or videos yet. Add a product screenshot or a short demo video to show below the email text."),
        h("p", { class: "muted small" }, MEDIA_TIP),
      );
    };
    draw();
    return card;
  }

  // Checkboxes to pick images/videos for one email. value(): ids, or null when nothing exists.
  function mediaPicker(productId) {
    const box = h("div", { class: "media-pick" });
    let items = [];
    const boxes = new Map();
    const holder = h("div", { class: "field" }, h("span", null, "Images and videos"), box);
    holder.hidden = true;
    if (productId) {
      soft(get(`/products/${productId}/media`), []).then((list) => {
        items = list;
        if (!list.length) return;
        holder.hidden = false;
        box.replaceChildren(...list.map((m) => {
          const cb = h("input", { type: "checkbox", checked: m.include_by_default });
          boxes.set(m.id, cb);
          cb.onchange = () => {
            const chosen = [...boxes.values()].filter((x) => x.checked);
            if (chosen.length > 3) { cb.checked = false; toast("Up to 3 images or videos per email.", true); }
          };
          return h("label", { class: "check media-choice" }, cb, mediaThumb(m), h("span", null, m.title));
        }), h("p", { class: "muted small" }, "Shown below the text, before your signature."));
      });
    }
    return {
      el: holder,
      value: () => (items.length ? [...boxes.entries()].filter(([, cb]) => cb.checked).map(([id]) => id) : null),
    };
  }

  async function viewProduct(productId) {
    const [product, icps, personas] = await Promise.all([
      get(`/products/${productId}`),
      get(`/products/${productId}/icps`),
      soft(get(`/products/${productId}/personas`), null),
    ]);
    const active = product.status === "ACTIVE";
    return h(
      "div",
      null,
      pageHead(
        product.name,
        h("span", null, badge(product.status), " ", h("span", { class: "mono" }, product.slug)),
        [
          h("button", { class: "btn", onclick: () => openProductForm(product, refresh) }, "Edit"),
          h(
            "button",
            {
              class: active ? "btn danger" : "btn primary",
              onclick: (e) =>
                run(e.currentTarget, async () => {
                  await patch(`/products/${product.id}/activation`, { active: !active });
                  state.productCache = null;
                  refresh();
                }, active ? "Product deactivated" : "Product activated"),
            },
            active ? "Deactivate" : "Activate",
          ),
        ],
        h("a", { href: "#/products" }, "Products"),
      ),
      productMediaCard(product.id),
      h(
        "div",
        { class: "grid cols-2" },
        h(
          "div",
          { class: "card" },
          h("h2", null, "Positioning"),
          kv([
            ["Description", product.description],
            ["Value proposition", product.value_proposition],
            ["Reply knowledge base", product.knowledge_base ? `${product.knowledge_base.length} characters` : "Not set"],
            ["Booking link", product.booking_url],
            ["Employee range", `${product.employee_min ?? "any"} – ${product.employee_max ?? "any"}`],
            ["Primary buyer roles", product.primary_buyer_roles],
            ["Secondary buyer roles", product.secondary_buyer_roles],
          ]),
        ),
        h(
          "div",
          { class: "card" },
          h("h2", null, "Product criteria"),
          table(
            [
              { label: "Kind", key: "kind" },
              { label: "Value", key: "value" },
              { label: "Weight", key: "weight" },
              { label: "Required", render: (c) => (c.required ? "Yes" : "No") },
            ],
            product.criteria,
            { empty: "No product criteria." },
          ),
        ),
      ),
      h(
        "div",
        { class: "card" },
        h(
          "div",
          { class: "card-head" },
          h("h2", null, "Ideal customer profiles"),
          h("button", { class: "btn primary", onclick: () => openIcpForm(product.id, null, refresh) }, "+ New ICP"),
        ),
        h("p", { class: "muted small" }, "Fit assessments use the active ICP. Activate one ICP per product."),
        table(
          [
            { label: "Name", render: (i) => h("strong", null, i.name) },
            { label: "Version", key: "version" },
            { label: "Active", render: (i) => badge(i.is_active ? "ACTIVE" : "DRAFT") },
            { label: "Criteria", render: (i) => (i.criteria || []).map((c) => `${c.kind}: ${c.value}`).join(" · ") || "—" },
            {
              label: "",
              render: (i) =>
                h(
                  "div",
                  { class: "row" },
                  h("button", { class: "btn small", onclick: () => openIcpForm(product.id, i, refresh) }, "Revise"),
                  h(
                    "button",
                    {
                      class: "btn small",
                      onclick: (e) =>
                        run(e.currentTarget, async () => {
                          await patch(`/icps/${i.id}/activation`, { active: !i.is_active });
                          refresh();
                        }, i.is_active ? "ICP deactivated" : "ICP activated"),
                    },
                    i.is_active ? "Deactivate" : "Activate",
                  ),
                ),
            },
          ],
          icps,
          { empty: "No ICPs yet. Create one to start assessing companies." },
        ),
      ),
      personas ? personaCard(product, personas) : null,
    );
  }

  // Suggested starting points only. The discovery engine never assumes these roles; they are
  // saved as ordinary, editable personas on the product.
  const PERSONA_TEMPLATES = [
    { name: "Executive leadership", titles: ["CEO", "Managing Director", "General Manager", "Founder", "Owner"], departments: ["Executive", "Management"], seniorities: ["C-level"], max_contacts: 1 },
    { name: "IT leadership", titles: ["CIO", "CTO", "IT Director", "Head of IT", "IT Manager", "Head of Technology"], departments: ["IT", "Technology", "Digital"], seniorities: ["C-level", "Director", "Head"], max_contacts: 2 },
    { name: "HR leadership", titles: ["CHRO", "HR Director", "Head of HR", "Head of People", "Chief People Officer", "HR Manager"], departments: ["HR", "People"], seniorities: ["C-level", "Director", "Head"], max_contacts: 2 },
    { name: "Communications", titles: ["Head of Communications", "Communications Director", "Corporate Communications Manager", "PR Manager"], departments: ["Communications", "PR"], seniorities: ["Director", "Head", "Manager"], max_contacts: 1 },
    { name: "Marketing", titles: ["CMO", "Marketing Director", "Head of Marketing", "Brand Manager"], departments: ["Marketing"], seniorities: ["C-level", "Director", "Head"], max_contacts: 1 },
  ];

  function personaCard(product, data) {
    const rows = data.personas.length ? data.personas : data.effective;
    return h(
      "div",
      { class: "card" },
      h(
        "div",
        { class: "card-head" },
        h("h2", null, "Target personas"),
        h("button", { class: "btn primary", onclick: () => openPersonaEditor(product, data.personas) }, "Edit personas"),
      ),
      h(
        "p",
        { class: "muted small" },
        data.derived_from_buyer_roles
          ? "No personas saved yet, so decision-maker discovery uses the product's buyer roles below. Add personas for better targeting."
          : "Decision-maker discovery looks for these people at qualified companies, best 1–3 per persona.",
      ),
      table(
        [
          { label: "Persona", render: (p) => h("strong", null, p.name) },
          { label: "Titles", render: (p) => (p.titles || []).join(", ") || "—" },
          { label: "Departments", render: (p) => (p.departments || []).join(", ") || "—" },
          { label: "Seniority", render: (p) => (p.seniorities || []).join(", ") || "—" },
          { label: "Max people", key: "max_contacts" },
          { label: "Active", render: (p) => (p.is_active === false ? badge("PAUSED") : badge("ACTIVE")) },
        ],
        rows,
        { empty: "No personas and no buyer roles. Add personas to find decision-makers." },
      ),
    );
  }

  function openPersonaEditor(product, existing) {
    const list = h("div", { class: "persona-list" });
    const rows = [];
    const addRow = (p = {}) => {
      const r = {
        id: p.id || null,
        name: input({ value: p.name || "", maxlength: 120, placeholder: "e.g. IT leadership" }),
        titles: input({ value: (p.titles || []).join(", "), placeholder: "CIO, IT Director, Head of IT" }),
        departments: input({ value: (p.departments || []).join(", "), placeholder: "IT, Technology" }),
        seniorities: input({ value: (p.seniorities || []).join(", "), placeholder: "C-level, Director, Head" }),
        max: select(["1", "2", "3"], { value: String(p.max_contacts || 2) }),
        active: h("input", { type: "checkbox", checked: p.is_active !== false }),
      };
      const box = h(
        "fieldset",
        { class: "persona-row" },
        h("div", { class: "grid cols-2" }, field("Persona name", r.name), field("Job titles (comma separated)", r.titles)),
        h(
          "div",
          { class: "grid cols-3" },
          field("Departments", r.departments),
          field("Seniority", r.seniorities),
          field("Max people", r.max),
        ),
        h(
          "div",
          { class: "row" },
          h("label", { class: "check" }, r.active, "Active"),
          h(
            "button",
            {
              class: "btn small danger",
              type: "button",
              onclick: () => {
                rows.splice(rows.indexOf(r), 1);
                box.remove();
              },
            },
            "Remove",
          ),
        ),
      );
      rows.push(r);
      list.append(box);
    };
    (existing.length ? existing : []).forEach(addRow);
    const template = select(
      [{ value: "", label: "Add from a suggested template…" }, ...PERSONA_TEMPLATES.map((t) => ({ value: t.name, label: t.name }))],
      {
        onchange: (event) => {
          const t = PERSONA_TEMPLATES.find((x) => x.name === event.target.value);
          if (t) addRow(t);
          event.target.value = "";
        },
      },
    );
    modal(
      `Target personas · ${product.name}`,
      [
        h("p", { class: "muted small" }, "Personas describe who to reach. Templates are only suggestions; edit them freely. Up to 12 personas."),
        list,
        h("div", { class: "row" }, h("button", { class: "btn", type: "button", onclick: () => addRow() }, "+ Blank persona"), template),
      ],
      {
        submitLabel: "Save personas",
        onSubmit: async () => {
          const personas = rows
            .filter((r) => r.name.value.trim())
            .map((r, index) => ({
              id: r.id,
              name: r.name.value.trim(),
              titles: csv(r.titles.value),
              departments: csv(r.departments.value),
              seniorities: csv(r.seniorities.value),
              max_contacts: Number(r.max.value) || 2,
              priority: index + 1,
              is_active: r.active.checked,
            }));
          await put(`/products/${product.id}/personas`, { personas });
          toast("Personas saved");
          refresh();
        },
      },
    );
  }

  // ---------------------------------------------------------------------------------------
  // Companies

  function openCompanyForm(onSaved) {
    const f = {
      domain: input({ required: true, placeholder: "example.com" }),
      canonical_name: input({ required: true }),
      website_url: input({ placeholder: "https://example.com" }),
      country_code: input({ maxlength: 2, placeholder: "SA" }),
      industry: input(),
      employee_min: input({ type: "number", min: 0 }),
      employee_max: input({ type: "number", min: 0 }),
      description: h("textarea"),
      lifecycle_status: input({ placeholder: "e.g. target, prospect, customer" }),
      private_notes: h("textarea"),
    };
    modal(
      "Add company",
      [
        h("div", { class: "form-grid" }, field("Domain", f.domain), field("Company name", f.canonical_name)),
        h("div", { class: "form-grid" }, field("Website", f.website_url), field("Country code", f.country_code, "ISO 2-letter code")),
        h("div", { class: "form-grid" }, field("Industry", f.industry), field("Lifecycle status", f.lifecycle_status)),
        h("div", { class: "form-grid" }, field("Min employees", f.employee_min), field("Max employees", f.employee_max)),
        field("Description", f.description),
        field("Private notes", f.private_notes, "Visible only to your organization"),
      ],
      {
        submitLabel: "Add company",
        onSubmit: async () => {
          const body = {};
          for (const [key, el] of Object.entries(f)) {
            const raw = el.value.trim();
            if (key.startsWith("employee_")) body[key] = numOrNull(raw);
            else if (key === "country_code") body[key] = raw ? raw.toUpperCase() : null;
            else body[key] = raw || null;
          }
          const saved = await post("/companies", body);
          toast("Company added");
          onSaved(saved);
        },
      },
    );
  }

  function openImport() {
    const file = h("input", { type: "file", accept: ".csv,text/csv" });
    const text = h("textarea", { rows: 8, placeholder: "company_name,domain,country_code,industry\nAcme Logistics,acme.example,SA,Logistics" });
    file.addEventListener("change", async () => {
      if (file.files[0]) text.value = await file.files[0].text();
    });
    const report = h("div");
    let previewed = false;
    const previewButton = h(
      "button",
      {
        class: "btn",
        type: "button",
        onclick: (e) =>
          run(e.currentTarget, async () => {
            const result = await post("/company-imports/preview", { content: text.value });
            previewed = true;
            clear(report).append(importReport(result, true));
          }),
      },
      "Preview",
    );
    modal(
      "Import companies from CSV",
      [
        h(
          "p",
          { class: "muted small" },
          "Required columns: company_name, domain. Optional: country_code, industry, employee_min, employee_max, website_url, lifecycle_status, private_notes. Up to 1,000 rows.",
        ),
        field("CSV file", file),
        field("…or paste CSV", text),
        h("div", { class: "row" }, previewButton),
        report,
      ],
      {
        submitLabel: "Import",
        onSubmit: async () => {
          if (!previewed) {
            const result = await post("/company-imports/preview", { content: text.value });
            previewed = true;
            clear(report).append(importReport(result, true));
            throw new ApiError(0, "Check the preview, then click Import again.");
          }
          const result = await post("/company-imports", { content: text.value });
          toast(`Imported: ${result.new_tenant_relationships} new, ${result.already_attached} already present`);
          refresh();
        },
      },
    );
  }

  function openContactImport() {
    const file = h("input", { type: "file", accept: ".csv,text/csv" });
    const text = h("textarea", { rows: 8, placeholder: "company,website,first_name,last_name,title,email,linkedin\nAcme Logistics,acme.example,Sara,Ali,CIO,sara@acme.example," });
    file.addEventListener("change", async () => {
      if (file.files[0]) text.value = await file.files[0].text();
    });
    const listName = input({ required: true, maxlength: 120, placeholder: "e.g. GITEX 2026 leads" });
    const trusted = h("input", { type: "checkbox" });
    const report = h("div");
    let previewed = false;
    const show = (r, title) =>
      clear(report).append(
        h(
          "div",
          { class: "stack" },
          h("h3", null, title),
          kv([
            ["Rows", r.total_rows],
            ["People to import", r.imported],
            ["Already imported", r.duplicates],
            ["On the suppression list", r.suppressed],
            ["New companies", r.new_companies],
            ["Rows with problems", r.invalid_count],
          ]),
          r.invalid.length ? table([{ label: "Row", key: "row" }, { label: "Problem", key: "error" }], r.invalid.slice(0, 50)) : null,
        ),
      );
    const doPreview = async () => {
      const r = await post("/contact-imports/preview", { content: text.value });
      previewed = true;
      show(r, "Preview");
    };
    modal(
      "Import contacts from your own list",
      [
        h(
          "p",
          { class: "muted small" },
          "Columns (any order, common names accepted): company, website or domain, first_name, last_name or name, title, email, linkedin. Each row needs a name or a business email, and a company website or business email. Up to 2,000 rows. Companies are added to your list; each person joins the company's decision-makers once it is qualified, with the same role and email checks.",
        ),
        field("List name", listName),
        field("CSV file", file),
        field("…or paste CSV", text),
        h("label", { class: "check" }, trusted, " Trusted list: pre-approve these people (you know they are current and relevant). Emails are still verified before sending."),
        h("div", { class: "row" }, h("button", { class: "btn", type: "button", onclick: (e) => run(e.currentTarget, doPreview) }, "Preview")),
        report,
      ],
      {
        submitLabel: "Import",
        onSubmit: async () => {
          if (!previewed) {
            await doPreview();
            throw new ApiError(0, "Check the preview, then click Import again.");
          }
          const r = await post("/contact-imports", { content: text.value, list_name: listName.value.trim(), trusted: trusted.checked });
          toast(`Imported ${r.imported} people at ${r.relationship_ids.length} companies`);
          if (r.relationship_ids.length) {
            const companies = (await get("/companies")).filter((c) => r.relationship_ids.includes(c.id));
            openAdvanceCompanies(companies, { imported: true });
          } else {
            refresh();
          }
        },
      },
    );
  }

  function importReport(result, isPreview) {
    return h(
      "div",
      { class: "stack" },
      h("h3", null, isPreview ? "Preview" : "Result"),
      kv([
        ["Rows", result.total_rows],
        ["Valid / invalid", `${result.valid_rows} / ${result.invalid_rows}`],
        ["New companies", result.new_companies],
        ["Already in your list", result.already_attached],
      ]),
      (result.warnings || []).length ? h("div", { class: "muted small" }, result.warnings.join(" · ")) : null,
      table(
        [
          { label: "Row", key: "row_number" },
          { label: "Company", key: "company_name" },
          { label: "Domain", key: "domain" },
          { label: "Action", render: (r) => badge(r.action) },
          { label: "Issues", render: (r) => [...(r.errors || []), ...(r.warnings || [])].join("; ") || "—" },
        ],
        (result.rows || []).slice(0, 200),
      ),
    );
  }

  async function viewCompanies() {
    const list = await get("/companies");
    const filter = input({ type: "search", placeholder: "Filter by name, domain, industry, country or notes (e.g. Priority 1, Navis)…" });
    const holder = h("div");
    const draw = () => {
      const q = filter.value.trim().toLowerCase();
      const rows = q
        ? list.filter((c) => [c.canonical_name, c.domain, c.industry, c.country_code, c.lifecycle_status, c.private_notes].some((v) => (v || "").toLowerCase().includes(q)))
        : list;
      clear(holder).append(
        table(
          [
            { label: "Company", render: (c) => h("strong", null, c.canonical_name) },
            { label: "Domain", key: "domain" },
            { label: "Industry", key: "industry" },
            { label: "Country", key: "country_code" },
            { label: "Employees", render: (c) => fmtValue({ min: c.employee_min, max: c.employee_max }) },
            { label: "Lifecycle", render: (c) => (c.lifecycle_status ? badge(c.lifecycle_status) : "—") },
          ],
          rows,
          { onRowClick: (c) => (location.hash = `#/companies/${c.id}`), empty: list.length ? "No companies match the filter." : "No companies yet. Add one or import a CSV." },
        ),
      );
    };
    filter.addEventListener("input", draw);
    draw();
    const shown = () => {
      const q = filter.value.trim().toLowerCase();
      return q
        ? list.filter((c) => [c.canonical_name, c.domain, c.industry, c.country_code, c.lifecycle_status, c.private_notes].some((v) => (v || "").toLowerCase().includes(q)))
        : list;
    };
    return h(
      "div",
      null,
      pageHead("Companies", `${list.length} target companies`, [
        h("button", { class: "btn primary", onclick: () => openCompaniesToAgent(shown(), filter.value.trim()) }, "Send to agent…"),
        h("button", { class: "btn", onclick: () => openAdvanceCompanies(list) }, "Advance companies…"),
        h("button", { class: "btn", onclick: openImport }, "Import CSV"),
        h("button", { class: "btn", onclick: openContactImport }, "Import contacts"),
        h("button", { class: "btn", onclick: () => openCompanyForm((c) => (location.hash = `#/companies/${c.id}`)) }, "+ Add company"),
      ]),
      h("div", { class: "card" }, h("div", { class: "field" }, filter), holder),
    );
  }

  async function openCompaniesToAgent(rows, query) {
    const productList = await products();
    if (!productList.length) throw new ApiError(0, "Add a product first.");
    const product = select(productList.map((p) => ({ value: p.id, label: p.name })));
    const fresh = h("input", { type: "checkbox", checked: true });
    const limit = input({ type: "number", min: 1, max: 50, value: Math.min(5, rows.length || 5) });
    const variants = h("input", { type: "checkbox", checked: true });
    const cost = h("p", { class: "muted small" });
    // Industry filter: one checkbox per industry in the list; terminal and port ones start ticked.
    const counts = new Map();
    rows.forEach((c) => {
      const key = (c.industry || "").trim() || "(no industry)";
      counts.set(key, (counts.get(key) || 0) + 1);
    });
    const industries = [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    const isTerminal = (name) => /terminal|port|dry port|inland/i.test(name);
    const anyTerminal = industries.some(([name]) => isTerminal(name));
    const boxes = industries.map(([name, n]) => {
      const box = h("input", { type: "checkbox", checked: anyTerminal ? isTerminal(name) : true });
      box.addEventListener("change", () => update());
      return [name, box, h("label", { class: "check" }, box, ` ${name} (${n})`)];
    });
    const setAll = (fn) => {
      boxes.forEach(([name, box]) => (box.checked = fn(name)));
      update();
    };
    const industryField = h(
      "div",
      { class: "field" },
      h("label", null, "Industry"),
      h(
        "div",
        { class: "row" },
        h("button", { class: "btn small", type: "button", onclick: () => setAll(isTerminal) }, "Terminals and ports only"),
        h("button", { class: "btn small", type: "button", onclick: () => setAll(() => true) }, "All"),
        h("button", { class: "btn small", type: "button", onclick: () => setAll(() => false) }, "None"),
      ),
      h("div", { class: "industry-list" }, boxes.map(([, , label]) => label)),
    );
    const pick = () => {
      const max = Math.max(1, Math.min(50, Number(limit.value) || 5));
      const allowed = new Set(boxes.filter(([, box]) => box.checked).map(([name]) => name));
      return rows
        .filter((c) => allowed.has((c.industry || "").trim() || "(no industry)"))
        .filter((c) => !fresh.checked || (c.lifecycle_status || "discovered").toLowerCase() === "discovered")
        .slice(0, max);
    };
    const update = () => {
      const n = pick().length;
      cost.textContent = n === 0 ? "No companies match these choices." : `${n} compan${n === 1 ? "y" : "ies"}, in the order shown. Up to ${n * 13} paid credits for finding decision makers and verifying emails (about 13 per company); already-researched companies are not charged again. Nothing is sent until you approve each email.`;
    };
    [fresh, limit].forEach((el) => el.addEventListener("input", update));
    update();
    modal(
      "Send companies to the campaign agent",
      [
        h("p", { class: "muted small" }, query ? `From the ${rows.length} companies matching “${query}”.` : `From all ${rows.length} companies. Filter the list first (for example “Priority 1” or a country) to choose who goes first.`),
        h("div", { class: "form-grid" }, field("Product", product), field("How many", limit, "1–50 per run. Start small: each one uses paid credits.")),
        industryField,
        h("label", { class: "check" }, fresh, " Only companies still marked “discovered” (skip ones you've already worked on)"),
        h("label", { class: "check" }, variants, " Test email styles (rotate the first email between variants)"),
        cost,
      ],
      {
        submitLabel: "Start agent",
        onSubmit: async () => {
          const chosen = pick();
          if (!chosen.length) throw new ApiError(0, "No companies match that choice.");
          const runInfo = await post("/agent/runs/from-companies", {
            relationship_ids: chosen.map((c) => c.id),
            product_id: product.value,
            test_variants: variants.checked,
          });
          toast("The agent is on it. Each draft waits for your approval.");
          location.hash = `#/agent/${runInfo.id}`;
        },
      },
    );
  }

  async function openAdvanceCompanies(list, { imported = false } = {}) {
    const productList = await products();
    const product = select(productList.map((p) => ({ value: p.id, label: p.name })));
    const scope = select(
      [
        { value: "discovered", label: "Companies marked “discovered”" },
        { value: "all", label: imported ? "The companies from this import" : "All companies" },
      ],
      { value: imported ? "all" : "discovered" },
    );
    const limit = input({ type: "number", min: 1, max: 100, value: 20 });
    const credits = h("input", { type: "checkbox", checked: true });
    const progress = h("div", { class: "muted small" });
    modal(
      "Advance companies",
      [
        h("p", { class: "muted small" }, "Runs the safe steps for each company, one after another: research → fit → qualification → decision makers. It stops before drafting; nothing is emailed."),
        h("div", { class: "form-grid" }, field("Product", product), field("Which companies", scope)),
        field("At most", limit, "Companies per run (1–100)"),
        h("label", { class: "check" }, credits, " Allow provider credits: Hunter company research (size, industry, country) and people search. Already-researched companies are not charged again within the freshness window."),
        progress,
      ],
      {
        submitLabel: "Run",
        onSubmit: async () => {
          const max = Math.max(1, Math.min(100, Number(limit.value) || 20));
          const targets = list.filter((c) => scope.value === "all" || (c.lifecycle_status || "").toLowerCase() === "discovered").slice(0, max);
          if (!targets.length) throw new ApiError(0, "No companies match that choice.");
          const tally = { ready: 0, qualified: 0, research: 0, failed: 0 };
          for (const [index, c] of targets.entries()) {
            progress.textContent = `${index + 1} / ${targets.length}: ${c.canonical_name}…`;
            try {
              const result = await post(`/companies/${c.id}/automation/run?product_id=${encodeURIComponent(product.value)}`, {
                allow_provider_credits: credits.checked,
              });
              const status = result.plan?.qualification_status;
              if (result.plan?.state === "READY_FOR_HUMAN_CAMPAIGN_REVIEW") tally.ready += 1;
              else if (["HIGH_PRIORITY", "QUALIFIED"].includes(status)) tally.qualified += 1;
              else tally.research += 1;
            } catch (error) {
              if (error.status === 401) throw error;
              tally.failed += 1;
            }
          }
          toast(`Done: ${tally.ready} ready to email, ${tally.qualified} qualified (need contacts), ${tally.research} still need research or did not fit, ${tally.failed} failed.`);
          refresh();
        },
      },
    );
  }

  const COMPANY_TABS = [
    ["overview", "Overview & workflow"],
    ["research", "Research"],
    ["fit", "Fit & qualification"],
    ["playbook", "Playbook"],
    ["contacts", "Decision makers"],
    ["campaigns", "Campaigns"],
    ["pipeline", "Pipeline"],
  ];

  async function viewCompany(id, tab) {
    const [company, productList] = await Promise.all([get(`/companies/${id}`), products()]);
    const base = `/companies/${id}`;
    const ctx = { id, base, company, productList, productName: (pid) => productList.find((p) => p.id === pid)?.name || "Unknown product" };
    const tabView = {
      overview: companyOverview,
      research: companyResearch,
      fit: companyFit,
      playbook: companyPlaybook,
      contacts: companyContacts,
      campaigns: companyCampaigns,
      pipeline: companyPipeline,
    }[tab] || companyOverview;
    const body = await tabView(ctx);
    return h(
      "div",
      null,
      pageHead(
        company.canonical_name,
        h(
          "span",
          { class: "row" },
          company.domain ? h("a", { href: company.website_url || `https://${company.domain}`, target: "_blank", rel: "noopener noreferrer" }, company.domain) : null,
          company.industry ? h("span", { class: "muted" }, company.industry) : null,
          company.country_code ? h("span", { class: "muted" }, company.country_code) : null,
          company.lifecycle_status ? badge(company.lifecycle_status) : null,
        ),
        null,
        h("a", { href: "#/companies" }, "Companies"),
      ),
      h("nav", { class: "tabs" }, COMPANY_TABS.map(([key, label]) => h("a", { href: `#/companies/${id}/${key}`, class: key === tab ? "active" : "" }, label))),
      body,
    );
  }

  function productSelect(productList, { onlyActive = true, value } = {}) {
    const options = productList.filter((p) => !onlyActive || p.status === "ACTIVE").map((p) => ({ value: p.id, label: p.name }));
    return { el: select(options, { value: value || options[0]?.value }), empty: options.length === 0 };
  }

  async function companyOverview(ctx) {
    const { company, productList, base } = ctx;
    const picker = productSelect(productList);
    const credits = h("input", { type: "checkbox" });
    const output = h("div");

    const drawPlan = (plan, result) => {
      append(clear(output), [
        result ? h("div", { class: "card" }, h("strong", null, STOP_REASONS[result.stop_reason] || result.stop_reason), result.executed_steps?.length ? h("div", { class: "muted small" }, `Ran: ${result.executed_steps.map((s) => s.step || s).join(" → ")}`) : null) : null,
        h(
          "div",
          { class: "row" },
          h("span", null, "State: "),
          badge(plan.state),
          plan.qualification_status ? [h("span", null, " Qualification: "), badge(plan.qualification_status)] : null,
          h(
            "span",
            { class: "muted" },
            plan.contact_mode === "DECISION_MAKERS"
              ? ` Ready decision-makers: ${plan.contact_count}`
              : ` Contacts: ${plan.contact_count}`,
          ),
        ),
        h(
          "ol",
          { class: "steps" },
          plan.steps.map((step, index) =>
            h(
              "li",
              null,
              h("div", { class: `num ${step.status === "DONE" ? "done" : ""}` }, step.status === "DONE" ? "✓" : index + 1),
              h(
                "div",
                null,
                h("strong", null, step.step.replaceAll("_", " ").toLowerCase()),
                " ",
                badge(step.status),
                step.requires_provider_credits ? h("span", { class: "badge warn" }, "Hunter with credits") : null,
                step.credit_retry_available ? h("span", { class: "badge info" }, "can retry with credits") : null,
                h("div", { class: "muted small" }, step.reason),
              ),
            ),
          ),
        ),
        plan.next_action_hint ? h("div", { class: "card stack" }, h("strong", null, "What to do next: "), plan.next_action_hint) : null,
        plan.state === "READY_FOR_HUMAN_CAMPAIGN_REVIEW"
          ? h("a", { class: "btn primary", href: `#/companies/${ctx.id}/campaigns` }, "Draft a campaign →")
          : null,
      ]);
    };

    const lifecycle = input({ value: company.lifecycle_status || "", maxlength: 50 });
    const notes = h("textarea", { maxlength: 10000 }, company.private_notes || "");

    return h(
      "div",
      { class: "grid cols-2" },
      h(
        "div",
        { class: "card" },
        h("h2", null, "Guided workflow"),
        picker.empty
          ? h("div", { class: "empty" }, "Activate a product with an ICP first. ", h("a", { href: "#/products" }, "Go to products"))
          : [
              h("p", { class: "muted small" }, "Runs the safe automatic steps (research, fit, qualification, contact discovery) and stops before anything is sent. Drafting, approval and sending stay manual."),
              field("Product", picker.el),
              h("label", { class: "check" }, credits, "Allow provider credits (Hunter search, email find and verification)"),
              h(
                "div",
                { class: "row" },
                h(
                  "button",
                  {
                    class: "btn",
                    onclick: (e) =>
                      run(e.currentTarget, async () => {
                        const plan = await get(`${base}/automation/plan?product_id=${encodeURIComponent(picker.el.value)}`);
                        drawPlan(plan);
                      }),
                  },
                  "Check plan",
                ),
                h(
                  "button",
                  {
                    class: "btn primary",
                    onclick: (e) =>
                      run(e.currentTarget, async () => {
                        const result = await post(`${base}/automation/run?product_id=${encodeURIComponent(picker.el.value)}`, {
                          allow_provider_credits: credits.checked,
                          contact_provider: "HUNTER",
                          max_contacts: 10,
                          max_steps: 4,
                        });
                        drawPlan(result.plan, result);
                      }, "Workflow advanced"),
                  },
                  "Run safe steps",
                ),
                h(
                  "button",
                  {
                    class: "btn",
                    title: "Re-run these steps automatically every week",
                    onclick: (e) =>
                      run(e.currentTarget, async () => {
                        await post("/automation-policies", {
                          relationship_id: ctx.id,
                          product_id: picker.el.value,
                          cadence_minutes: 10080,
                          allow_provider_credits: credits.checked,
                          contact_provider: "HUNTER",
                          max_contacts: 10,
                          max_steps: 4,
                        });
                      }, "Weekly schedule created. Manage it under Automation."),
                  },
                  "Schedule weekly",
                ),
              ),
              output,
            ],
      ),
      h(
        "div",
        { class: "card" },
        h("h2", null, "Company details"),
        kv([
          ["Domain", company.domain],
          ["Website", company.website_url],
          ["Industry", company.industry],
          ["Country", company.country_code],
          ["Employees", { min: company.employee_min, max: company.employee_max }],
          ["Description", company.description],
        ]),
        h("h3", null, "Your notes"),
        field("Lifecycle status", lifecycle),
        field("Private notes", notes),
        h(
          "button",
          {
            class: "btn primary",
            onclick: (e) =>
              run(e.currentTarget, async () => {
                await patch(base, { lifecycle_status: lifecycle.value.trim() || null, private_notes: notes.value.trim() || null });
              }, "Saved"),
          },
          "Save notes",
        ),
      ),
    );
  }

  function openAddFact(base) {
    const key = select([
      { value: "industry", label: "Industry" },
      { value: "country", label: "Country (2-letter code, e.g. SA)" },
      { value: "employee_count", label: "Number of employees" },
      { value: "company_description", label: "Company description" },
      { value: "keywords", label: "Keywords (comma separated)" },
      { value: "locations", label: "Locations (comma separated)" },
    ]);
    const value = input({ required: true, maxlength: 2000 });
    const source = input({ maxlength: 2000, placeholder: "Where you know this from, e.g. a meeting, their website, a call" });
    const url = input({ type: "url", maxlength: 2048, placeholder: "https://… (optional)" });
    modal(
      "Add a fact you know",
      [
        h("p", { class: "muted small" }, "Recorded as entered by you. Fit uses it like research results; a newer, more confident research fact can still replace it."),
        field("Fact", key),
        field("Value", value),
        field("Source", source),
        field("Link", url),
      ],
      {
        submitLabel: "Add fact",
        onSubmit: async () => {
          let v = value.value.trim();
          if (key.value === "country") v = v.toUpperCase();
          if (key.value === "employee_count") {
            v = Number(v.replace(/[, ]/g, ""));
            if (!Number.isFinite(v) || v < 1) throw new ApiError(0, "Enter the number of employees.");
          }
          if (["keywords", "locations"].includes(key.value)) v = v.split(",").map((x) => x.trim()).filter(Boolean);
          await post(`${base}/facts`, {
            fact_key: key.value,
            value: v,
            classification: "CUSTOMER_PROVIDED",
            confidence: 90,
            observed_at: new Date().toISOString(),
            evidence: [{ reference_text: source.value.trim() || "Entered by a user", reference_url: url.value.trim() || null, retrieved_at: new Date().toISOString() }],
          });
          toast("Fact added. Re-assess fit to use it.");
          refresh();
        },
      },
    );
  }

  async function companyResearch(ctx) {
    const { base } = ctx;
    const [runs, intel] = await Promise.all([get(`${base}/research-runs`), get(`${base}/intelligence`)]);
    const mode = select(
      [
        { value: "PUBLIC_ONLY", label: "Public web only (free)" },
        { value: "PUBLIC_THEN_EXTERNAL", label: "Public web, then external providers" },
        { value: "EXTERNAL_ONLY", label: "External providers only" },
      ],
      { value: "PUBLIC_ONLY" },
    );
    const force = h("input", { type: "checkbox" });
    return h(
      "div",
      null,
      h(
        "div",
        { class: "card" },
        h("h2", null, "Run research"),
        h("div", { class: "form-grid" }, field("Mode", mode), h("label", { class: "check" }, force, "Force refresh (ignore recent results)")),
        h(
          "button",
          {
            class: "btn primary",
            onclick: (e) =>
              run(e.currentTarget, async () => {
                await post(`${base}/research`, { mode: mode.value, providers: [], force_refresh: force.checked });
                refresh();
              }, "Research completed"),
          },
          "Run research",
        ),
      ),
      h(
        "div",
        { class: "card" },
        h("div", { class: "card-head" }, h("h2", null, "Company intelligence"), h("button", { class: "btn small", onclick: () => openAddFact(base) }, "+ Add fact")),
        table(
          [
            { label: "Fact", render: (f) => h("strong", null, f.fact_key.replaceAll("_", " ")) },
            { label: "Value", render: (f) => fmtValue(f.value) },
            { label: "Confidence", render: (f) => fmtValue(f.confidence) },
            { label: "Freshness", render: (f) => badge(f.staleness_status) },
            { label: "Conflict", render: (f) => badge(f.conflict_status) },
            { label: "Review", render: (f) => badge(f.review_status) },
            { label: "Evidence", render: (f) => jsonDetails(`${f.observation_count} observation(s)`, f.evidence_summary) },
          ],
          intel,
          { empty: "No intelligence yet. Run research to collect public evidence." },
        ),
      ),
      h(
        "div",
        { class: "card" },
        h("h2", null, "Research runs"),
        table(
          [
            { label: "Started", render: (r) => fmtDate(r.started_at) },
            { label: "Mode", key: "mode" },
            { label: "Status", render: (r) => badge(r.status) },
            { label: "Providers", render: (r) => `${fmtValue(r.providers_succeeded)} / ${fmtValue(r.providers_attempted)}` },
            { label: "Errors", render: (r) => fmtValue(r.error_summary) },
          ],
          runs,
          { empty: "No research runs yet." },
        ),
      ),
    );
  }

  async function companyFit(ctx) {
    const { base, productList, productName } = ctx;
    const [assessments, qualifications] = await Promise.all([get(`${base}/fit-assessments`), get(`${base}/qualifications`)]);
    const picker = productSelect(productList);
    const icpSelect = select([], {});
    const loadIcps = async () => {
      clear(icpSelect);
      if (!picker.el.value) return;
      const icps = await get(`/products/${picker.el.value}/icps`);
      const active = icps.filter((i) => i.is_active);
      append(icpSelect, [active.map((i) => h("option", { value: i.id }, `${i.name} (v${i.version})`))]);
      if (active.length === 0) icpSelect.append(h("option", { value: "" }, "No active ICP"));
    };
    picker.el.addEventListener("change", loadIcps);
    if (!picker.empty) await loadIcps();

    const qualify = (assessment, button) =>
      run(button, async () => {
        await post(`${base}/qualifications`, { fit_assessment_id: assessment.id });
        refresh();
      }, "Lead qualified");

    return h(
      "div",
      null,
      h(
        "div",
        { class: "card" },
        h("h2", null, "Assess fit"),
        picker.empty
          ? h("div", { class: "empty" }, "No active products. ", h("a", { href: "#/products" }, "Activate a product"))
          : [
              h("div", { class: "form-grid" }, field("Product", picker.el), field("ICP", icpSelect)),
              h(
                "div",
                { class: "row" },
                h(
                  "button",
                  {
                    class: "btn primary",
                    onclick: (e) =>
                      run(e.currentTarget, async () => {
                        if (!icpSelect.value) throw new ApiError(0, "Activate an ICP for this product first.");
                        await post(`${base}/fit-assessments`, { product_id: picker.el.value, icp_id: icpSelect.value });
                        refresh();
                      }, "Fit assessed"),
                  },
                  "Assess fit",
                ),
                h(
                  "button",
                  {
                    class: "btn",
                    onclick: (e) =>
                      run(e.currentTarget, async () => {
                        await post(`${base}/fit-assessments/evaluate-all-products`, { product_id: null });
                        refresh();
                      }, "All active products assessed"),
                  },
                  "Assess all active products",
                ),
              ),
            ],
      ),
      h(
        "div",
        { class: "card" },
        h("h2", null, "Fit assessments"),
        table(
          [
            { label: "Product", render: (a) => productName(a.product_id) },
            { label: "Grade", render: (a) => badge(a.grade) },
            { label: "Score", render: (a) => fmtValue(a.fit_score) },
            { label: "Evidence coverage", render: (a) => fmtPct(a.evidence_coverage) },
            { label: "Status", render: (a) => badge(a.status) },
            { label: "Evaluated", render: (a) => fmtDate(a.evaluated_at) },
            { label: "Explanation", render: (a) => jsonDetails("details", a.explanation) },
            { label: "", render: (a) => h("button", { class: "btn small primary", onclick: (e) => qualify(a, e.currentTarget) }, "Qualify") },
          ],
          assessments,
          { empty: "No assessments yet." },
        ),
      ),
      h(
        "div",
        { class: "card" },
        h("h2", null, "Lead qualifications"),
        table(
          [
            { label: "Product", render: (q) => productName(q.product_id) },
            { label: "Grade", render: (q) => badge(q.qualification_grade) },
            { label: "Score", render: (q) => fmtValue(q.qualification_score) },
            { label: "Status", render: (q) => badge(q.status) },
            { label: "Buyer role", render: (q) => fmtValue(q.recommended_buyer_role) },
            {
              label: "Why",
              render: (q) =>
                h(
                  "details",
                  null,
                  h("summary", null, "reasons"),
                  h("div", { class: "small" }, h("strong", null, "Positive"), h("ul", { class: "reason-list" }, (q.positive_reasons || []).map((r) => h("li", null, fmtValue(r))))),
                  h("div", { class: "small" }, h("strong", null, "Negative"), h("ul", { class: "reason-list" }, (q.negative_reasons || []).map((r) => h("li", null, fmtValue(r))))),
                  q.research_gaps?.length ? h("div", { class: "small" }, h("strong", null, "Research gaps: "), fmtValue(q.research_gaps)) : null,
                ),
            },
            { label: "Qualified", render: (q) => fmtDate(q.qualified_at) },
            {
              label: "",
              render: (q) =>
                h(
                  "div",
                  { class: "row" },
                  h(
                    "button",
                    {
                      class: "btn small",
                      onclick: (e) =>
                        run(e.currentTarget, async () => {
                          await post(`${base}/qualifications/${q.qualification_id}/reevaluate`);
                          refresh();
                        }, "Re-qualified"),
                    },
                    "Re-evaluate",
                  ),
                  ["HIGH_PRIORITY", "QUALIFIED"].includes(q.status)
                    ? h("button", { class: "btn small primary", onclick: () => openDiscover(ctx, q.qualification_id) }, "Find contacts")
                    : null,
                ),
            },
          ],
          qualifications,
          { empty: "No qualifications yet. Qualify a fit assessment above." },
        ),
      ),
    );
  }

  function openDiscover(ctx, qualificationId, qualifications) {
    const qualSelect = qualifications
      ? select(qualifications.map((q) => ({ value: q.qualification_id, label: `${ctx.productName(q.product_id)} · ${q.status} · ${fmtDate(q.qualified_at)}` })))
      : null;
    const max = input({ type: "number", min: 1, max: 25, value: 10 });
    const force = h("input", { type: "checkbox" });
    modal(
      "Discover contacts",
      [
        h("p", { class: "muted" }, "Searches the contact provider (Hunter) for people matching the recommended buyer role. This spends provider credits."),
        qualSelect ? field("Qualification", qualSelect) : null,
        field("Max contacts", max),
        h("label", { class: "check" }, force, "Force refresh"),
      ],
      {
        submitLabel: "Discover",
        onSubmit: async () => {
          const found = await post(`${ctx.base}/contacts/discover`, {
            qualification_id: qualSelect ? qualSelect.value : qualificationId,
            provider: "HUNTER",
            max_results: Number(max.value) || 10,
            force_refresh: force.checked,
          });
          toast(`${found.length} contact(s) found`);
          location.hash = `#/companies/${ctx.id}/contacts`;
          refresh();
        },
      },
    );
  }

  async function companyContacts(ctx) {
    const { base } = ctx;
    const [contacts, qualifications] = await Promise.all([get(`${base}/contacts`), get(`${base}/qualifications`)]);
    const productIds = [...new Set(qualifications.map((q) => q.product_id))];
    if (!state.dmProduct || !productIds.includes(state.dmProduct)) state.dmProduct = productIds[0] || null;
    const legacy = await legacyContacts(ctx, contacts, qualifications);
    if (!state.dmProduct) {
      return h(
        "div",
        null,
        h("div", { class: "card" }, h("h2", null, "Decision makers"), h("div", { class: "empty" }, "Qualify this company for a product first (Fit & qualification tab).")),
        legacy,
      );
    }
    const summary = await get(`${base}/decision-makers?product_id=${encodeURIComponent(state.dmProduct)}`);
    const latest = qualifications.find((q) => q.product_id === state.dmProduct);
    const actionable = latest && ["HIGH_PRIORITY", "QUALIFIED"].includes(latest.status);
    const credits = h("input", { type: "checkbox" });
    const picker = select(
      productIds.map((pid) => ({ value: pid, label: ctx.productName(pid) })),
      {
        value: state.dmProduct,
        onchange: (event) => {
          state.dmProduct = event.target.value;
          refresh();
        },
      },
    );
    const discover = (button, force) =>
      run(button, async () => {
        const result = await post(`${base}/decision-makers/discover`, {
          product_id: state.dmProduct,
          allow_provider_credits: credits.checked,
          force_refresh: force,
        });
        toast(OUTCOME_TEXT[result.run.outcome] || "Search complete");
        refresh();
      });
    const last = summary.last_run;
    const providers = summary.providers || {};
    const rows = summary.contacts.filter((c) => c.role_match !== null);
    const personaLabel = (c) =>
      c.persona_name
        ? h("span", null, h("strong", null, c.persona_name), c.persona_rank ? h("span", { class: "badge good", title: "Selected for this persona" }, `#${c.persona_rank}`) : null)
        : h("span", { class: "muted" }, "no persona match");
    return h(
      "div",
      null,
      h(
        "div",
        { class: "card" },
        h(
          "div",
          { class: "card-head" },
          h("h2", null, "Decision makers"),
          h("div", { class: "row" }, productIds.length > 1 ? picker : h("span", { class: "muted" }, ctx.productName(state.dmProduct))),
        ),
        h(
          "p",
          { class: "muted small" },
          "Free first: the company's own website (people and the email addresses it publishes), the company's email pattern, and a Gravatar check. Then — only if you allow credits — one filtered Hunter search, email finding, and a mailbox check for the top people. A guessed address is never used until a mailbox check confirms it. LinkedIn links are shown only when a source published them; LinkedIn is never scraped.",
        ),
        summary.derived_personas
          ? h("p", { class: "small" }, "Using the product's buyer roles as personas. ", h("a", { href: `#/products/${state.dmProduct}` }, "Define target personas"), " for better results.")
          : null,
        actionable
          ? h(
              "div",
              { class: "row" },
              h("label", { class: "check" }, credits, "Allow provider credits", providers.hunter_configured ? null : h("span", { class: "muted small" }, " (Hunter not configured)")),
              h("button", { class: "btn primary", onclick: (e) => discover(e.currentTarget, false) }, "Discover decision makers"),
              last ? h("button", { class: "btn", title: "Ignore cached results and search again", onclick: (e) => discover(e.currentTarget, true) }, "Refresh") : null,
            )
          : h("div", { class: "empty" }, `The latest qualification is ${latest ? latest.status.replaceAll("_", " ").toLowerCase() : "missing"}. Contacts can be searched once the company is qualified.`),
        summary.outcome || last
          ? h(
              "div",
              { class: "notice" },
              badge(summary.outcome || last.outcome),
              " ",
              OUTCOME_TEXT[summary.outcome || last.outcome] || "",
              last ? h("div", { class: "muted small" }, `Last search ${fmtDate(last.at)}${last.credits_allowed ? " · with provider credits" : " · public sources only"}${providers.ai_configured ? " · AI role check on" : " · AI role check off (rules only)"}`) : null,
            )
          : null,
        !actionable && rows.length === 0
          ? null
          : table(
          [
            { label: "Target persona", render: personaLabel },
            { label: "Person", render: (c) => h("div", null, h("strong", null, c.full_name || "—"), c.linkedin_url && /^https:\/\/www\.linkedin\.com\/in\//.test(c.linkedin_url) ? h("div", null, h("a", { href: c.linkedin_url, target: "_blank", rel: "noopener noreferrer", class: "small" }, "public profile ↗")) : null) },
            { label: "Current title", render: (c) => fmtValue(c.job_title) },
            { label: "Email", render: (c) => (c.email ? h("div", null, h("span", { class: "mono small" }, c.email), " ", badge(c.email_state)) : badge(c.email_state)) },
            { label: "Employment", render: (c) => badge(c.employment_status) },
            {
              label: "Confidence",
              render: (c) => h("span", { title: (c.suitability_components || {}).rule || "" }, badge(c.suitability), c.suitability_score !== null && c.suitability_score !== undefined ? h("span", { class: "muted small" }, ` ${c.suitability_score}/100`) : null),
            },
            { label: "Status", render: (c) => h("span", null, badge(c.contact_status), c.review_status ? h("span", { class: "muted small" }, ` (${c.review_status.toLowerCase()})`) : null) },
          ],
          rows,
          { onRowClick: (c) => openDecisionMaker(ctx, c.id), empty: last ? "No people found yet." : "Not searched yet. Click “Discover decision makers”." },
        ),
      ),
      h(
        "details",
        { class: "card", open: contacts.length > 0 && rows.length === 0 },
        h("summary", null, `All contact records (${contacts.length})`),
        legacy,
      ),
    );
  }

  async function openDecisionMaker(ctx, contactId) {
    const { base } = ctx;
    let detail;
    try {
      detail = await get(`${base}/decision-makers/${contactId}`);
    } catch (error) {
      if (error.status !== 401) toast(error.message, true);
      return;
    }
    const note = h("textarea", { maxlength: 500, placeholder: "Optional note for the audit trail" });
    let dialog;
    const act = (button, path, body, message) =>
      run(button, async () => {
        await post(`${base}/decision-makers/${contactId}/${path}`, body);
        toast(message);
        dialog.close();
        refresh();
      });
    const components = detail.suitability_components || {};
    const sourceLabel = {
      COMPANY_WEBSITE: "Company website",
      PROVIDER_RECORD: "Provider record",
      PROVIDER_SOURCE_PAGE: "Page cited by provider",
      PUBLIC_PROFILE_URL: "Public profile link",
      EMAIL_VERIFICATION: "Email verification",
      MANUAL: "Manual",
    };
    dialog = modal(detail.full_name || "Person", [
      kv([
        ["Target persona", detail.persona_name ? `${detail.persona_name}${detail.persona_rank ? ` (#${detail.persona_rank})` : ""}` : "No persona match"],
        ["Current title", detail.job_title],
        detail.position_raw && detail.position_raw !== detail.job_title ? ["Title as reported", detail.position_raw] : null,
        ["Department / seniority", [detail.department, detail.seniority].filter(Boolean).join(" · ") || null],
        ["Role match", h("span", null, badge(detail.role_match), ` ${detail.role_confidence ?? "—"}% · ${detail.role_resolver === "AI" ? "AI" : detail.role_resolver === "MANUAL" ? "manual" : "rules"}`)],
        ["Why", detail.role_reason],
        ["Employment", h("span", null, badge(detail.employment_status), " ", h("span", { class: "muted small" }, detail.employment_reason || ""))],
        ["Confidence", h("span", null, badge(detail.suitability), ` ${components.score ?? "—"}/100 — role ${components.role ?? 0}, employment ${components.employment ?? 0}, evidence ${components.evidence ?? 0}, email ${components.email ?? 0}`)],
        ["Rule applied", components.rule],
        ["Status", h("span", null, badge(detail.contact_status), detail.review_status ? ` · reviewed: ${detail.review_status.toLowerCase()}` : "")],
        detail.review_note ? ["Review note", detail.review_note] : null,
        ["Last checked", fmtDate(detail.employment_checked_at)],
      ]),
      h("h3", null, "Emails"),
      detail.emails.length
        ? table(
            [
              { label: "Email", render: (e) => h("span", { class: "mono" }, e.email) },
              { label: "State", render: (e) => badge(e.state) },
              { label: "Found via", render: (e) => `${e.source_provider}${e.origin ? ` · ${e.origin.replaceAll("_", " ").toLowerCase()}` : ""}` },
              { label: "Verified", render: (e) => (e.verified_at ? `${fmtDate(e.verified_at)} · ${(e.verification_source || "").replaceAll("_", " ").toLowerCase()}` : "not yet") },
            ],
            detail.emails,
          )
        : h("div", { class: "empty" }, "No email yet. An address comes from a provider, from you, or from the company's own email pattern — a pattern guess is only used once a checker confirms the mailbox."),
      h("h3", null, "Evidence"),
      table(
        [
          { label: "Source", render: (e) => h("div", null, h("strong", null, sourceLabel[e.source_type] || e.source_type), e.provider_key ? h("div", { class: "muted small" }, e.provider_key) : null) },
          { label: "Says", render: (e) => h("div", null, e.claimed_title ? h("div", null, e.claimed_title) : null, e.snippet ? h("div", { class: "muted small" }, e.snippet) : null) },
          { label: "Link", render: (e) => (e.source_url && /^https?:\/\//i.test(e.source_url) ? h("a", { href: e.source_url, target: "_blank", rel: "noopener noreferrer" }, (() => { try { return new URL(e.source_url).hostname; } catch { return "open"; } })()) : "—") },
          { label: "Retrieved", render: (e) => h("div", null, fmtDate(e.retrieved_at), e.still_on_page === false ? h("div", { class: "badge bad" }, "no longer listed") : null, e.last_seen_on ? h("div", { class: "muted small" }, `last seen ${fmtDate(e.last_seen_on)}`) : null) },
        ],
        detail.evidence,
        { empty: "No evidence stored." },
      ),
      detail.history.length ? jsonDetails(`Audit trail (${detail.history.length})`, detail.history.map((x) => ({ action: x.action, at: x.at, ...(x.details || {}) }))) : null,
      field("Review note", note),
      h(
        "div",
        { class: "row" },
        detail.first_name && detail.last_name
          ? h("button", { class: "btn", type: "button", onclick: (e) => act(e.currentTarget, "find-email", {}, "Email search complete") }, "Find email")
          : null,
        detail.emails.length ? h("button", { class: "btn", type: "button", onclick: (e) => act(e.currentTarget, "verify-email", {}, "Verification complete") }, "Verify email") : null,
        detail.review_status !== "APPROVED" ? h("button", { class: "btn primary", type: "button", onclick: (e) => act(e.currentTarget, "review", { action: "APPROVE", note: note.value.trim() || null }, "Approved") }, "Approve person") : null,
        detail.review_status !== "EXCLUDED" ? h("button", { class: "btn danger", type: "button", onclick: (e) => act(e.currentTarget, "review", { action: "EXCLUDE", note: note.value.trim() || null }, "Excluded") }, "Exclude person") : null,
        detail.review_status ? h("button", { class: "btn", type: "button", onclick: (e) => act(e.currentTarget, "review", { action: "RESET", note: note.value.trim() || null }, "Review reset") }, "Reset review") : null,
        detail.contact_status === "READY_FOR_DRAFT"
          ? h("a", { class: "btn primary", href: `#/companies/${ctx.id}/campaigns`, onclick: () => { state.draftContact = contactId; dialog.close(); } }, "Write email →")
          : null,
      ),
      h("p", { class: "muted small" }, "Find email tries the company's email pattern first (free), then Hunter. Every address is checked by the cheapest email checker you have set up (Reoon or ZeroBounce), with Hunter as the fallback. Approve/Exclude are recorded in the audit trail."),
    ]);
  }

  async function legacyContacts(ctx, contacts, qualifications) {
    const { base } = ctx;
    const actionable = qualifications.filter((q) => ["HIGH_PRIORITY", "QUALIFIED"].includes(q.status));
    const verify = (contact) => {
      const email = input({ type: "email", value: contact.emails?.[0]?.email || "" });
      modal(
        `Verify email for ${contact.full_name || "contact"}`,
        [field("Email", email, "Leave as is to verify the email already found."), h("p", { class: "muted small" }, "Uses Hunter verification credits.")],
        {
          submitLabel: "Verify",
          onSubmit: async () => {
            await post(`${base}/contacts/${contact.id}/verify-email`, { provider: "AUTO", force_refresh: false, email: email.value.trim() || null });
            toast("Verification complete");
            refresh();
          },
        },
      );
    };
    return h(
      "div",
      null,
      h(
        "div",
        { class: "card" },
        h(
          "div",
          { class: "card-head" },
          h("h2", null, "Contacts"),
          actionable.length
            ? h("button", { class: "btn primary", onclick: () => openDiscover(ctx, null, actionable) }, "Discover contacts")
            : h("span", { class: "muted small" }, "Qualify the company to discover contacts."),
        ),
        table(
          [
            { label: "Name", render: (c) => h("strong", null, c.full_name || [c.first_name, c.last_name].filter(Boolean).join(" ") || "—") },
            { label: "Title", render: (c) => fmtValue(c.job_title) },
            { label: "Role match", render: (c) => h("span", null, badge(c.buyer_role_match), " ", h("span", { class: "muted small" }, c.normalized_buyer_role || "")) },
            { label: "Confidence", render: (c) => fmtValue(c.confidence) },
            {
              label: "Emails",
              render: (c) =>
                (c.emails || []).length
                  ? h("div", null, c.emails.map((e) => h("div", null, h("span", { class: "mono" }, e.email), " ", badge(e.verification_status))))
                  : h("span", { class: "muted" }, "none"),
            },
            {
              label: "",
              render: (c) =>
                h(
                  "div",
                  { class: "row" },
                  h(
                    "button",
                    {
                      class: "btn small",
                      onclick: (e) =>
                        run(e.currentTarget, async () => {
                          await post(`${base}/contacts/${c.id}/find-email`, { provider: "HUNTER", force_refresh: false });
                          refresh();
                        }, "Email search complete"),
                    },
                    "Find email",
                  ),
                  h("button", { class: "btn small", onclick: () => verify(c) }, "Verify email"),
                  (c.emails || []).some((e) => e.verification_status === "VALID")
                    ? h("a", { class: "btn small primary", href: `#/companies/${ctx.id}/campaigns`, onclick: () => (state.draftContact = c.id) }, "Write email")
                    : null,
                ),
            },
          ],
          contacts,
          { empty: "No contacts yet." },
        ),
      ),
    );
  }

  async function companyCampaigns(ctx) {
    const { base } = ctx;
    const [drafts, contacts, qualifications, ai, opportunities] = await Promise.all([
      get(`${base}/campaign-drafts`),
      get(`${base}/contacts`),
      get(`${base}/qualifications`),
      soft(get("/campaign-ai/status"), null),
      get(`${base}/opportunities`),
    ]);
    const contactName = (id) => {
      const c = contacts.find((x) => x.id === id);
      return c ? c.full_name || [c.first_name, c.last_name].filter(Boolean).join(" ") || c.job_title || "Contact" : "Contact";
    };
    const actionable = qualifications.filter((q) => ["HIGH_PRIORITY", "QUALIFIED"].includes(q.status));
    const qualSelect = select(actionable.map((q) => ({ value: q.qualification_id, label: `${ctx.productName(q.product_id)} · ${q.status}` })));
    const contactSelect = h("select");
    const readinessBox = h("div", { class: "stack" });
    const ALIGNED = ["EXACT", "STRONG", "PARTIAL"];
    // Same rule as the server (email_policy.py): verified, or accept-all with Hunter score 80+.
    const sendableEmail = (e) => e.verification_status === "VALID" || (e.verification_status === "ACCEPT_ALL" && (e.verification_score || 0) >= 80);
    // Mirrors the server's drafting gates so the reason is visible before clicking Draft.
    const readiness = (c) => {
      const blockers = [];
      if (c.review_status === "EXCLUDED") blockers.push({ code: "excluded", text: "excluded from outreach" });
      else if (c.review_status !== "APPROVED" && ["FORMER", "CONFLICTING"].includes(c.employment_status)) blockers.push({ code: "employment", text: "may no longer work there" });
      if (!ALIGNED.includes(c.buyer_role_match) && c.review_status !== "EXCLUDED") blockers.push({ code: "role", text: "role not matched to your buyer personas" });
      const emails = c.emails || [];
      if (!emails.length) blockers.push({ code: "no_email", text: "no email found" });
      else if (!emails.some(sendableEmail)) blockers.push({ code: "unverified", text: "email not verified" });
      return blockers;
    };
    const personAction = (contactId, path, body, message) => async (event) => {
      await run(event.currentTarget, async () => {
        await post(`${base}/decision-makers/${contactId}/${path}`, body);
        state.draftContact = contactId;
        refresh();
      }, message);
    };
    const describeContact = () => {
      clear(readinessBox);
      const c = contacts.find((x) => x.id === contactSelect.value);
      if (!c) return;
      const blockers = readiness(c);
      if (!blockers.length) {
        const acceptAll = !(c.emails || []).some((e) => e.verification_status === "VALID");
        readinessBox.append(
          h("div", { class: "muted small" }, "✓ Ready to draft."),
          acceptAll
            ? h("div", { class: "small" }, badge("ACCEPT_ALL"), " This company's mail server accepts every address, so the mailbox can't be fully confirmed. Hunter's score for this address is 80 or more.")
            : "",
        );
        return;
      }
      const named = Boolean(c.full_name || (c.first_name && c.last_name));
      append(readinessBox, [
        h("div", { class: "small" }, h("strong", null, "Before drafting: "), blockers.map((b) => b.text).join("; "), "."),
        h(
          "div",
          { class: "row" },
          blockers.some((b) => b.code === "role" || b.code === "employment") && named
            ? h("button", { class: "btn small", type: "button", onclick: personAction(c.id, "review", { action: "APPROVE", note: "Approved from Campaigns" }, "Approved") }, "Approve this person")
            : null,
          blockers.some((b) => b.code === "no_email") && c.first_name && c.last_name
            ? h("button", { class: "btn small", type: "button", onclick: personAction(c.id, "find-email", {}, "Email search complete") }, "Find email (may use a credit)")
            : null,
          blockers.some((b) => b.code === "unverified")
            ? h("button", { class: "btn small", type: "button", onclick: personAction(c.id, "verify-email", {}, "Verification complete") }, "Verify email (uses a check)")
            : null,
          h("a", { class: "btn small", href: `#/companies/${ctx.id}/contacts` }, "Review evidence"),
        ),
        blockers.some((b) => b.code === "role")
          ? h("p", { class: "muted small" }, "Approve only after checking the evidence. To match titles like this automatically, add them to a persona under Products & ICPs.")
          : null,
      ]);
    };
    const fillContacts = () => {
      clear(contactSelect);
      const eligible = contacts
        .filter((c) => c.qualification_id === qualSelect.value && c.review_status !== "EXCLUDED")
        .map((c) => ({ c, blockers: readiness(c) }))
        .sort((a, b) => a.blockers.length - b.blockers.length);
      append(contactSelect, [
        eligible.map(({ c, blockers }) =>
          h(
            "option",
            { value: c.id, selected: state.draftContact === c.id },
            `${blockers.length ? "○" : "●"} ${contactName(c.id)}${c.job_title ? ` — ${c.job_title}` : ""}${blockers.length ? ` (${blockers.map((b) => b.text).join(", ")})` : " (ready)"}`,
          ),
        ),
      ]);
      if (!eligible.length) contactSelect.append(h("option", { value: "" }, "No contacts for this qualification"));
      describeContact();
    };
    contactSelect.addEventListener("change", describeContact);
    qualSelect.addEventListener("change", fillContacts);
    fillContacts();
    const cta = input({ maxlength: 500, placeholder: "e.g. Book a 20-minute demo next week" });
    const language = select(DRAFT_LANGUAGES, { value: state.draftLanguage || "auto" });
    language.addEventListener("change", () => (state.draftLanguage = language.value));

    const generate = (useAi, button) =>
      run(button, async () => {
        if (!contactSelect.value) throw new ApiError(0, "Choose a contact first.");
        const body = { qualification_id: qualSelect.value, contact_id: contactSelect.value, call_to_action: cta.value.trim() || null, language: language.value };
        const draft = useAi
          ? await post(`${base}/campaign-drafts/ai`, { ...body, fallback_to_deterministic: true })
          : await post(`${base}/campaign-drafts`, { ...body, channel: "EMAIL" });
        state.draftContact = null;
        state.selectedDraft = draft.id;
        refresh();
      }, "Draft created");

    const selected = drafts.find((d) => d.id === state.selectedDraft) || drafts[0];
    const editor = selected ? await draftEditor(ctx, selected, contactName, opportunities) : null;

    return h(
      "div",
      null,
      h(
        "div",
        { class: "card" },
        h("h2", null, "New campaign draft"),
        actionable.length === 0
          ? h("div", { class: "empty" }, "Qualify the company and find contacts first.")
          : [
              h("div", { class: "form-grid" }, field("Qualification", qualSelect), h("div", null, field("Contact", contactSelect), readinessBox)),
              h("div", { class: "form-grid" }, field("Call to action (optional)", cta), field("Language", language)),
              h("p", { class: "muted small" }, "Auto writes in the company's language: Arabic for Arab countries, French, Spanish, German, Turkish, Portuguese or Italian where they apply, otherwise English. Arabic and English have a non-AI template; other languages need AI."),
              h(
                "div",
                { class: "row" },
                h("button", { class: "btn primary", disabled: !ai?.configured, title: ai?.configured ? "" : "OpenAI is not configured", onclick: (e) => generate(true, e.currentTarget) }, "Draft with AI"),
                h("button", { class: "btn", onclick: (e) => generate(false, e.currentTarget) }, "Draft from template"),
              ),
              h("p", { class: "muted small" }, "Drafts are grounded in the company's verified intelligence. Nothing is sent until you approve and click Send."),
            ],
      ),
      h(
        "div",
        { class: "card" },
        h("h2", null, "Drafts"),
        table(
          [
            { label: "Subject", render: (d) => h("strong", null, d.subject || "(no subject)") },
            { label: "To", render: (d) => contactName(d.contact_id) },
            { label: "Status", render: (d) => badge(d.status) },
            { label: "Revision", key: "revision_number" },
            { label: "Angle", render: (d) => fmtValue(d.message_angle) },
            { label: "Created", render: (d) => fmtDate(d.created_at) },
          ],
          drafts,
          {
            empty: "No drafts yet.",
            selectedId: selected?.id,
            onRowClick: (d) => {
              state.selectedDraft = d.id;
              refresh();
            },
          },
        ),
      ),
      editor,
    );
  }

  async function draftEditor(ctx, draft, contactName, opportunities) {
    const { base } = ctx;
    const draftBase = `${base}/campaign-drafts/${draft.id}`;
    const [attempts, history] = await Promise.all([get(`${draftBase}/send-attempts`), get(`${draftBase}/history`)]);
    const sentAttempt = attempts.find((a) => a.status === "SENT");
    const sequence = sentAttempt ? await soft(get(`${draftBase}/send-attempts/${sentAttempt.id}/follow-ups`), []) : [];
    const sent = attempts.find((a) => a.status === "SENT");
    const subject = input({ value: draft.subject || "", maxlength: 255 });
    const body = h("textarea", { rows: 12, maxlength: 20000 }, draft.body || "");
    const cta = input({ value: draft.call_to_action || "", maxlength: 500 });
    const reason = input({ maxlength: 500, placeholder: "Why this change or approval (optional)" });
    const locked = Boolean(sent);

    const approve = (button) =>
      run(button, async () => {
        await post(`${draftBase}/approve`, { reason: reason.value.trim() || null });
        refresh();
      }, "Draft approved");

    const reject = () => {
      const why = input({ required: true, maxlength: 500 });
      modal("Reject draft", [field("Reason", why)], {
        submitLabel: "Reject",
        danger: true,
        onSubmit: async () => {
          await post(`${draftBase}/reject`, { reason: why.value.trim() });
          toast("Draft rejected");
          refresh();
        },
      });
    };

    const send = async () => {
      const key = newKey();
      const sig = await signatureSelect();
      const media = mediaPicker(draft.product_id);
      const followUpsOn = h("input", { type: "checkbox", checked: true });
      const followUpMode = select([
        { value: "approve", label: "after I approve each one (Follow-ups page)" },
        { value: "auto", label: "automatically, Sun–Thu working hours, within the daily limit" },
      ]);
      const basis = select([
        { value: "", label: "— not needed / already recorded —" },
        { value: "CONSENT", label: "The person agreed to receive emails from us" },
        { value: "EXISTING_RELATIONSHIP", label: "Existing customer or partner contact" },
        { value: "LEGAL_REVIEWED", label: "Other basis confirmed by our counsel" },
      ]);
      const basisSource = input({ maxlength: 500, placeholder: "How and where, e.g. \"Agreed on LinkedIn on 2 Dec 2026\"" });
      modal(
        "Send email",
        [
          h("p", null, "Send this approved email to ", h("strong", null, contactName(draft.contact_id)), " now?"),
          h("div", { class: "email-preview" }, h("strong", null, draft.subject), "\n\n", draft.body),
          h("div", { class: "field" }, h("span", null, "Signature"), sig.el, sig.empty ? h("a", { class: "small", href: "#/signatures" }, "Add your signature") : null),
          media.el,
          h("p", { class: "muted small" }, "Your signature and an unsubscribe link are added below the text. The email is sent once only."),
          h("label", { class: "check" }, followUpsOn, " Follow up if there is no reply: 2 short emails in the same thread, after 3 and 7 days. They stop automatically on any reply, bounce or unsubscribe."),
          h("div", { class: "field" }, h("span", null, "Follow-ups are sent"), followUpMode),
          h("details", null, h("summary", null, "Lawful basis (Saudi Arabia, Egypt — PDPL)"),
            h("p", { class: "muted small" }, "Marketing email to people at companies in these countries needs their consent or another lawful basis. It is recorded with your name and the date."),
            field("Basis", basis), field("How and where", basisSource)),
        ],
        {
          submitLabel: "Send now",
          onSubmit: async () => {
            const attempt = await post(`${draftBase}/send`, {
              provider: "SMTP",
              idempotency_key: key,
              follow_ups: followUpsOn.checked,
              follow_up_auto_send: followUpMode.value === "auto",
              lawful_basis: basis.value || null,
              lawful_basis_source: basisSource.value.trim() || null,
              signature_id: sig.el.value || null,
              media_ids: media.value(),
            });
            if (attempt.status === "SENT") toast(attempt.follow_ups?.length ? `Email sent · ${attempt.follow_ups.length} follow-ups scheduled` : "Email sent");
            else toast(`Send failed: ${attempt.error_category || attempt.status}`, true);
            refresh();
          },
        },
      );
    };

    const opportunityFor = (attempt) => opportunities.find((o) => o.send_attempt_id === attempt.id);

    return h(
      "div",
      { class: "card" },
      h(
        "div",
        { class: "card-head" },
        h("h2", null, "Review draft"),
        h("div", { class: "row" }, badge(draft.status), h("span", { class: "badge" }, LANGUAGE_NAMES[draft.language] || draft.language || "English"), draft.personalization_snapshot?.ai_fallback_reason ? h("span", { class: "badge warn", title: `AI drafting failed (${draft.personalization_snapshot.ai_fallback_detail || draft.personalization_snapshot.ai_fallback_reason}); the fixed template was used. Try "Draft with AI" again.` }, "Template (AI fallback)") : null, h("span", { class: "muted small" }, `Revision ${draft.revision_number} · to ${contactName(draft.contact_id)}`)),
      ),
      locked
        ? h("div", null, h("div", { class: "email-preview" }, h("strong", null, draft.subject), "\n\n", draft.body))
        : [
            item.draft_note ? h("p", { class: item.draft_source === "AI" ? "muted small" : "warn-note small" }, item.draft_note) : null,
        item.variant ? h("p", { class: "muted small" }, `Style: ${VARIANT_SHORT[item.variant] || item.variant}`) : null,
        (item.ai_tells || []).length
          ? h("div", { class: "warn-note small" }, "Reads as machine-written; consider rewording: ",
            item.ai_tells.map((t) => `${t.label} (“${t.text}”)`).join("; "))
          : null,
        field("Subject", subject),
            field("Body", body),
            field("Call to action", cta),
            field("Review note", reason),
            h(
              "div",
              { class: "row" },
              h(
                "button",
                {
                  class: "btn",
                  onclick: (e) =>
                    run(e.currentTarget, async () => {
                      await patch(draftBase, {
                        subject: subject.value,
                        body: body.value,
                        call_to_action: cta.value || null,
                        reason: reason.value.trim() || null,
                      });
                      refresh();
                    }, "Changes saved"),
                },
                "Save changes",
              ),
              draft.status !== "APPROVED" ? h("button", { class: "btn primary", onclick: (e) => approve(e.currentTarget) }, "Approve") : null,
              draft.status !== "REJECTED" ? h("button", { class: "btn danger", onclick: reject }, "Reject") : null,
              draft.status === "APPROVED" ? h("button", { class: "btn primary", onclick: send }, "Send email…") : null,
            ),
          ],
      h("h3", { class: "stack" }, "Send attempts"),
      table(
        [
          { label: "Requested", render: (a) => fmtDate(a.requested_at) },
          { label: "Status", render: (a) => badge(a.status) },
          { label: "Error", render: (a) => fmtValue(a.error_category) },
          {
            label: "",
            render: (a) =>
              a.status !== "SENT"
                ? null
                : opportunityFor(a)
                  ? h("a", { href: `#/companies/${ctx.id}/pipeline` }, `Opportunity: ${opportunityFor(a).stage}`)
                  : h(
                      "button",
                      {
                        class: "btn small primary",
                        onclick: (e) =>
                          run(e.currentTarget, async () => {
                            await post(`${base}/opportunities`, { send_attempt_id: a.id });
                            location.hash = `#/companies/${ctx.id}/pipeline`;
                          }, "Opportunity created"),
                      },
                      "Track as opportunity",
                    ),
          },
        ],
        attempts,
        { empty: "Not sent yet." },
      ),
      sentAttempt
        ? [
            h("h3", { class: "stack" }, "Follow-ups"),
            sequence.length
              ? followUpTable(sequence, refresh, { showCompany: false })
              : h(
                  "div",
                  { class: "row" },
                  h("span", { class: "muted small" }, "No follow-ups scheduled for this email."),
                  h("button", { class: "btn small", onclick: (e) => run(e.currentTarget, async () => { await post(`${draftBase}/send-attempts/${sentAttempt.id}/follow-ups`, { auto_send: false }); refresh(); }, "Follow-ups scheduled") }, "Schedule 2 follow-ups"),
                ),
          ]
        : null,
      h(
        "details",
        null,
        h("summary", null, `Review history (${history.length})`),
        table(
          [
            { label: "Rev", key: "revision_number" },
            { label: "Action", render: (e) => badge(e.action) },
            { label: "Status", render: (e) => badge(e.status) },
            { label: "Reason", render: (e) => fmtValue(e.reason) },
            { label: "When", render: (e) => fmtDate(e.created_at) },
          ],
          history,
        ),
      ),
    );
  }

  const DRAFT_LANGUAGES = [
    { value: "auto", label: "Auto (company's country)" },
    { value: "en", label: "English" },
    { value: "ar", label: "Arabic — العربية" },
    { value: "fr", label: "French (AI)" },
    { value: "es", label: "Spanish (AI)" },
    { value: "de", label: "German (AI)" },
    { value: "tr", label: "Turkish (AI)" },
    { value: "pt", label: "Portuguese (AI)" },
    { value: "it", label: "Italian (AI)" },
  ];
  const LANGUAGE_NAMES = { en: "English", ar: "Arabic", fr: "French", es: "Spanish", de: "German", tr: "Turkish", pt: "Portuguese", it: "Italian" };

  const FOLLOW_UP_REASONS = {
    CONVERSATION_REPLIED: "they replied",
    CONVERSATION_POSITIVE_REPLY: "they replied (positive)",
    CONVERSATION_NEGATIVE_REPLY: "they replied (not interested)",
    CONVERSATION_BOUNCED: "the email bounced",
    CONVERSATION_OPT_OUT: "they unsubscribed",
    CONVERSATION_COMPLAINT: "spam complaint",
    RECIPIENT_SUPPRESSED: "address is on the suppression list",
    EMAIL_NOT_VERIFIED: "email no longer verified",
    CONTACT_EXCLUDED: "person was excluded",
    CONTACT_EMPLOYMENT_NOT_CURRENT: "person may have left",
    SKIPPED_BY_USER: "skipped by you",
    NOT_CONFIGURED: "SMTP is not configured",
  };

  function followUpTable(items, onChange, { showCompany = true } = {}) {
    const edit = (f) => {
      const subject = input({ value: f.subject, maxlength: 255 });
      const body = h("textarea", { rows: 12, maxlength: 20000 }, f.body);
      modal("Edit follow-up", [field("Subject", subject), field("Body", body)], {
        onSubmit: async () => {
          await patch(`/follow-ups/${f.id}`, { subject: subject.value, body: body.value });
          toast("Follow-up saved");
          onChange();
        },
      });
    };
    const act = (button, f, path, body, message) =>
      run(button, async () => {
        const result = await post(`/follow-ups/${f.id}/${path}`, body);
        const items = Array.isArray(result) ? result : [result];
        if (path === "send" && items[0]?.status !== "SENT") toast(`Not sent: ${FOLLOW_UP_REASONS[items[0]?.stop_reason] || items[0]?.stop_reason || items[0]?.status}`, true);
        else toast(message);
        onChange();
      });
    return table(
      [
        ...(showCompany
          ? [{ label: "To", render: (f) => h("div", null, h("strong", null, f.contact_name || f.recipient || "Contact"), h("div", { class: "muted small" }, f.company_name || "")) }]
          : []),
        { label: "Step", render: (f) => `#${f.step}` },
        { label: "Subject", render: (f) => h("details", null, h("summary", null, f.subject), h("div", { class: "email-preview" }, f.body)) },
        { label: "Due / sent", render: (f) => fmtDate(f.sent_at || f.due_at) },
        { label: "Status", render: (f) => h("div", null, badge(f.status), f.auto_send && ["SCHEDULED"].includes(f.status) ? h("span", { class: "badge info" }, "auto") : null, f.stop_reason ? h("div", { class: "muted small" }, FOLLOW_UP_REASONS[f.stop_reason] || f.stop_reason) : null) },
        {
          label: "",
          render: (f) =>
            ["SCHEDULED", "AWAITING_APPROVAL"].includes(f.status)
              ? h(
                  "div",
                  { class: "row" },
                  h("button", { class: "btn small primary", onclick: (e) => act(e.currentTarget, f, "send", undefined, "Follow-up sent") }, "Send now"),
                  h("button", { class: "btn small", onclick: () => edit(f) }, "Edit"),
                  h("button", { class: "btn small", onclick: (e) => act(e.currentTarget, f, "skip", { cancel_sequence: false }, "Skipped") }, "Skip"),
                  h("button", { class: "btn small danger", onclick: (e) => act(e.currentTarget, f, "skip", { cancel_sequence: true }, "Sequence stopped") }, "Stop all"),
                )
              : null,
        },
      ],
      items,
      { empty: "Nothing here." },
    );
  }

  const REPLY_INTENTS = {
    MEETING_REQUEST: "Wants a meeting",
    INTERESTED: "Interested",
    QUESTION: "Question",
    NOT_NOW: "Not now",
    NOT_INTERESTED: "Not interested",
    UNSUBSCRIBE: "Unsubscribe",
    OUT_OF_OFFICE: "Out of office",
    OTHER: "Other",
  };

  function replyCard(r) {
    const subject = input({ value: r.suggested_subject || `Re: ${r.subject || ""}`, maxlength: 255 });
    const body = h("textarea", { rows: 10, maxlength: 20000 }, r.suggested_body || "");
    const intent = select(Object.entries(REPLY_INTENTS).map(([value, label]) => ({ value, label })), { value: r.intent });
    intent.addEventListener("change", () => run(intent, async () => { await post(`/replies/${r.id}/intent`, { intent: intent.value }); }, "Intent saved"));
    const act = (button, path, payload, message) => run(button, async () => { await post(`/replies/${r.id}/${path}`, payload); refresh(); }, message);
    const send = (button, thenUnsubscribe) =>
      run(button, async () => {
        await post(`/replies/${r.id}/send`, { subject: subject.value.trim(), body: body.value.trim(), then_unsubscribe: thenUnsubscribe });
        refresh();
      }, thenUnsubscribe ? "Answer sent and contact unsubscribed" : "Answer sent");
    const unsubscribeAsk = r.intent === "UNSUBSCRIBE";
    return h(
      "div",
      { class: "card" },
      h(
        "div",
        { class: "card-head" },
        h("div", null, h("h2", null, r.contact_name || r.from_email || "Prospect"), h("div", { class: "muted small" }, `${r.company_name || ""} · ${r.product_name || ""} · ${fmtDate(r.received_at)}`)),
        h("div", { class: "row" }, h("span", { class: "badge info" }, REPLY_INTENTS[r.intent] || r.intent), r.intent_source === "AI" ? h("span", { class: "badge" }, "AI") : null, r.outcome ? badge(r.outcome) : null),
      ),
      r.summary ? h("p", null, h("strong", null, "Summary: "), r.summary) : null,
      h("div", { class: "email-preview" }, h("strong", null, r.subject || "(no subject)"), "\n\n", r.body_text || ""),
      h("div", { class: "form-grid" }, field("Intent", intent), r.suggested_slots?.length ? field("Suggested times", h("div", null, r.suggested_slots.map((slot) => h("div", { class: "small" }, slot.label)))) : null),
      !r.has_knowledge_base ? h("p", { class: "muted small" }, "Tip: add a knowledge base (and a booking link) to the product so the AI can answer questions; otherwise it says it will confirm and come back.") : null,
      field("Answer subject", subject),
      field("Answer", body, "Review before sending. Sent in the same email thread."),
      h(
        "div",
        { class: "action-bar" },
        h(
          "div",
          { class: "row" },
          h("button", { class: "btn primary", onclick: (e) => send(e.currentTarget, false) }, "Send answer"),
          unsubscribeAsk ? h("button", { class: "btn", onclick: (e) => send(e.currentTarget, true) }, "Send and unsubscribe") : null,
          h("button", { class: "btn", onclick: (e) => act(e.currentTarget, "suggest", undefined, "New suggestion written") }, "Rewrite with AI"),
          h("button", {
            class: "btn",
            title: "Pick a time and send a calendar invitation",
            onclick: () => openScheduleMeeting({
              replyId: r.id,
              name: r.contact_name || "",
              email: r.from_email || r.recipient || "",
              company: r.company_name || "",
              suggested: (r.suggested_slots || []).map((slot) => slot.start),
            }),
          }, "Schedule meeting"),
          h("button", {
            class: "btn",
            title: "Only if they asked to talk on WhatsApp or shared their number for it",
            onclick: () => whatsappStartModal({ name: r.contact_name || "", replyId: r.id, companyId: r.organization_company_id || null }),
          }, "Continue on WhatsApp"),
        ),
        h(
          "div",
          { class: "outcome", role: "group", "aria-label": "Record the outcome" },
          h("span", null, "Outcome:"),
          h("button", { class: "btn small", onclick: (e) => act(e.currentTarget, "meeting-booked", {}, "Meeting recorded in the pipeline") }, "Meeting booked"),
          h("button", { class: "btn small", onclick: (e) => act(e.currentTarget, "not-interested", undefined, "Marked not interested") }, "Not interested"),
          h("button", { class: "btn small danger", onclick: (e) => act(e.currentTarget, "unsubscribe", undefined, "Unsubscribed") }, "Unsubscribe"),
          h("button", { class: "btn small link", onclick: (e) => act(e.currentTarget, "dismiss", undefined, "Dismissed") }, "Dismiss"),
        ),
      ),
    );
  }

  // ---------------------------------------------------------------------------------------
  // WhatsApp (Kapso): conversations with people who wrote first or agreed, AI-suggested replies

  const WA_ERRORS_HINT = "WhatsApp allows free-form messages only within 24 hours of the person's last message. After that, only an approved template can be sent.";

  function whatsappSetupModal(conn, onDone) {
    const key = input({ type: "password", autocomplete: "off", placeholder: conn.connected ? "Saved; leave empty to keep it" : "Kapso project API key", maxlength: 300 });
    const phoneId = input({ value: conn.phone_number_id || "", placeholder: "Phone number ID from Kapso", maxlength: 64 });
    const display = input({ value: conn.display_number || "", placeholder: "+966 5x xxx xxxx", maxlength: 32 });
    const intro = input({ value: conn.intro_template || "", placeholder: "e.g. reachfits_intro", maxlength: 120 });
    const alertsTpl = input({ value: conn.alerts_template || "", placeholder: "e.g. reachfits_alert", maxlength: 120 });
    const lang = input({ value: conn.template_language || "en", maxlength: 10 });
    const alertsPhone = input({ value: conn.alerts_phone || "", placeholder: "Admin number with country code", maxlength: 32 });
    modal(conn.connected ? "WhatsApp settings" : "Connect WhatsApp", [
      h("p", { class: "muted small" }, "Uses Kapso (official WhatsApp Cloud API). Create a project at kapso.ai, connect your WhatsApp Business number there, then paste the API key and the number's Phone number ID. ReachFits registers its webhook with Kapso for you."),
      h("div", { class: "form-grid" }, field("Kapso API key", key), field("Phone number ID", phoneId)),
      field("Your WhatsApp number (shown to the team)", display),
      h("h3", null, "Approved templates"),
      h("p", { class: "muted small" }, "Create these in Kapso as WhatsApp templates and wait for Meta's approval. Intro (Utility or Marketing): \"Hello {{1}}, thank you for your interest. This is the team you were in touch with by email; you can reply here any time.\" Alerts (Utility): \"ReachFits: {{1}}\""),
      h("div", { class: "form-grid" }, field("Intro template name", intro, "Starts a chat with someone who agreed"), field("Alerts template name", alertsTpl, "Drafts waiting, tenders closing")),
      h("div", { class: "form-grid" }, field("Template language code", lang, "en, ar, en_US…"), field("Send alerts to", alertsPhone, "Leave empty for no WhatsApp alerts")),
    ], {
      submitLabel: conn.connected ? "Save" : "Connect",
      onSubmit: async () => {
        const result = await put("/whatsapp", {
          api_key: key.value.trim() || null,
          phone_number_id: phoneId.value.trim() || null,
          display_number: display.value.trim() || null,
          intro_template: intro.value.trim() || null,
          alerts_template: alertsTpl.value.trim() || null,
          template_language: lang.value.trim() || "en",
          alerts_phone: alertsPhone.value.trim() || null,
        });
        toast(result.webhook_registered ? "WhatsApp connected" : "Saved. The webhook isn't registered yet; see the note on the WhatsApp page.");
        onDone();
      },
    });
  }

  function whatsappStartModal(prefill = {}) {
    const phone = input({ value: prefill.phone || "", placeholder: "+966 5x xxx xxxx", maxlength: 32, required: true });
    const name = input({ value: prefill.name || "", maxlength: 200 });
    const consent = h("input", { type: "checkbox" });
    modal("Start a WhatsApp chat", [
      h("p", { class: "muted small" }, "Only for someone who asked to be contacted on WhatsApp or shared their number for that. WhatsApp bans numbers that message people without their agreement. The first message is your approved intro template."),
      field("WhatsApp number", phone, "With country code"),
      field("Name", name),
      h("label", { class: "check" }, consent, " This person agreed to be contacted on WhatsApp"),
    ], {
      submitLabel: "Send intro",
      onSubmit: async () => {
        const convo = await post("/whatsapp/conversations", {
          phone: phone.value.trim(),
          contact_name: name.value.trim() || null,
          inbound_reply_id: prefill.replyId || null,
          organization_company_id: prefill.companyId || null,
          consent_confirmed: consent.checked,
        });
        toast("Intro sent");
        location.hash = `#/whatsapp/${convo.id}`;
      },
    });
  }

  async function viewWhatsApp(conversationId) {
    const conn = await get("/whatsapp");
    const admin = currentMembership()?.role === "ORGANIZATION_ADMIN";
    const writable = currentMembership()?.role !== "READ_ONLY";
    const settingsBtn = h("button", { class: "btn", disabled: !admin }, conn.connected ? "WhatsApp settings" : "Connect WhatsApp");
    settingsBtn.onclick = () => whatsappSetupModal(conn, () => render());
    if (!conn.connected) {
      return h("div", null,
        pageHead("WhatsApp", "Continue conversations on WhatsApp with people who wrote to you or agreed to be contacted there.", [settingsBtn]),
        h("div", { class: "card" },
          h("h2", null, "Not connected yet"),
          h("p", null, "ReachFits uses Kapso, a provider of the official WhatsApp Cloud API. You'll need a Kapso account and a WhatsApp Business number that isn't in use on the WhatsApp app."),
          h("p", { class: "muted small" }, "ReachFits never starts WhatsApp chats from company discovery or the campaign agent: first contact is by email. WhatsApp is for people who reply, write to you, or agree to talk there."),
          !admin ? h("p", { class: "muted small" }, "Ask an organization admin to connect WhatsApp.") : null));
    }
    const startBtn = h("button", { class: "btn primary", disabled: !writable || !conn.intro_template, title: conn.intro_template ? "" : "Add an approved intro template in WhatsApp settings first" }, "Start a chat");
    startBtn.onclick = () => whatsappStartModal();
    const list = await get("/whatsapp/conversations");
    const convo = conversationId ? await get(`/whatsapp/conversations/${conversationId}`) : null;
    const item = (c) => h("a", { class: `wa-item${c.id === conversationId ? " active" : ""}${c.unread ? " unread" : ""}`, href: `#/whatsapp/${c.id}` },
      h("div", { class: "row between" }, h("strong", null, c.contact_name || `+${c.wa_phone}`), h("span", { class: "muted small" }, c.last_message_at ? fmtDate(c.last_message_at) : "")),
      c.company_name ? h("div", { class: "small muted" }, c.company_name) : null,
      h("div", { class: "small wa-preview" }, c.last_preview || ""));
    const notes = [];
    if (!conn.webhook_registered) notes.push(h("p", { class: "error-text small" }, `Incoming messages can't arrive yet: the webhook isn't registered with Kapso${conn.last_error ? ` (${conn.last_error})` : ""}. Open WhatsApp settings and save again${conn.webhook_url ? `, or add this webhook in Kapso by hand: ${conn.webhook_url}` : ""}.`));
    let chat;
    if (!convo) {
      chat = h("div", { class: "card wa-chat empty" }, list.length ? "Choose a conversation." : "No conversations yet. They appear when someone messages your WhatsApp number, or when you start a chat with someone who agreed.");
    } else {
      const box = h("textarea", { rows: 3, maxlength: 4096, placeholder: convo.window_open ? "Write a reply" : "The 24-hour window is closed" , disabled: !convo.window_open || !writable });
      const sendBtn = h("button", { class: "btn primary", disabled: !convo.window_open || !writable }, "Send");
      sendBtn.onclick = () => run(sendBtn, async () => {
        if (!box.value.trim()) return;
        await post(`/whatsapp/conversations/${convo.id}/send`, { body: box.value.trim() });
        render();
      }, "Sent");
      const suggestBtn = h("button", { class: "btn", disabled: !convo.window_open || !writable }, "Suggest reply");
      suggestBtn.onclick = () => run(suggestBtn, async () => {
        const s = await post(`/whatsapp/conversations/${convo.id}/suggest`, {});
        box.value = s.reply || "";
        box.focus();
      }, "Suggestion ready: review it before sending");
      const archiveBtn = h("button", { class: "btn small link", disabled: !writable }, convo.archived ? "Unarchive" : "Archive");
      archiveBtn.onclick = () => run(archiveBtn, async () => { await patch(`/whatsapp/conversations/${convo.id}`, { archived: !convo.archived }); location.hash = "#/whatsapp"; });
      const bubbles = convo.messages.map((m) => h("div", { class: `wa-msg ${m.direction === "INBOUND" ? "in" : "out"}` },
        h("div", { class: "wa-body" }, m.body),
        h("div", { class: "wa-meta" }, `${new Date(m.sent_at).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}${m.direction === "OUTBOUND" ? ` · ${m.status}` : ""}`),
        m.error ? h("div", { class: "small error-text" }, m.error) : null));
      const thread = h("div", { class: "wa-thread" }, bubbles);
      setTimeout(() => { thread.scrollTop = thread.scrollHeight; }, 0);
      chat = h("div", { class: "card wa-chat" },
        h("div", { class: "card-head" },
          h("div", null, h("h2", null, convo.contact_name || `+${convo.wa_phone}`), h("div", { class: "muted small" }, [`+${convo.wa_phone}`, convo.company_name].filter(Boolean).join(" · "))),
          archiveBtn),
        thread,
        convo.window_open
          ? h("p", { class: "muted small" }, `You can reply freely until ${new Date(convo.window_closes_at).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}.`)
          : h("p", { class: "muted small" }, WA_ERRORS_HINT),
        box,
        h("div", { class: "row" }, sendBtn, suggestBtn));
    }
    return h("div", null,
      pageHead("WhatsApp", `Conversations on ${conn.display_number || "your WhatsApp number"}. Replies are sent only when you press Send; AI only suggests the text.`, [startBtn, settingsBtn]),
      notes,
      h("div", { class: "wa-layout" },
        h("div", { class: "card wa-list" }, list.length ? list.map(item) : h("div", { class: "empty" }, "No conversations yet.")),
        chat));
  }

  // ---------------------------------------------------------------------------------------
  // Meetings: calendar connection, booking page, upcoming meetings and outcomes

  const WEEKDAY_LABELS = [["6", "Sun"], ["0", "Mon"], ["1", "Tue"], ["2", "Wed"], ["3", "Thu"], ["4", "Fri"], ["5", "Sat"]];
  const MEETING_OUTCOMES = { INTERESTED: "Interested: keep talking", PROPOSAL: "Send a proposal", NOT_NOW: "Not now", LOST: "Not a fit / lost" };
  const PROVIDER_NAMES = { GOOGLE: "Google Calendar", MICROSOFT: "Microsoft 365" };
  const CALENDAR_FLASH = {
    connected: ["Calendar connected", false],
    "not-connected": ["The calendar wasn't connected (access was not granted).", true],
    "calendar-link-expired": ["The connection link expired. Please try again.", true],
    "calendar-connect-failed": ["The calendar couldn't be connected. Please try again.", true],
    "calendar-connect-no-offline-access": ["The calendar didn't allow access while you're away. Remove the app's access in your account settings and connect again.", true],
  };

  const meetingWhen = (m) => {
    const start = new Date(m.start_at);
    const end = new Date(m.end_at);
    const day = start.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
    const t = (d) => d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    return `${day}, ${t(start)}–${t(end)}`;
  };
  const slotLabel = (iso) => {
    const d = new Date(iso);
    return `${d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}, ${d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}`;
  };

  async function connectCalendar(button, provider) {
    await run(button, async () => {
      const res = await post(`/calendar/connect/${provider.toLowerCase()}`, {});
      if (res?.url && /^https:\/\//.test(res.url)) location.assign(res.url);
    });
  }

  function openBookingSettings(settings) {
    const slug = input({ value: settings.slug, maxlength: 48, pattern: "[a-z0-9-]{3,48}", required: true });
    const host = input({ value: settings.host_name, maxlength: 120, required: true });
    const title = input({ value: settings.title, maxlength: 160, required: true });
    const about = h("textarea", { rows: 3, maxlength: 1000, placeholder: "What the call is about, shown on the booking page." });
    about.value = settings.description || "";
    const num = (value, min, max) => input({ type: "number", min, max, value });
    const duration = select([15, 20, 30, 45, 60].map((n) => ({ value: String(n), label: `${n} minutes` })), { value: String(settings.duration_minutes) });
    const buffer = num(settings.buffer_minutes, 0, 60);
    const notice = num(settings.min_notice_hours, 1, 168);
    const horizon = num(settings.horizon_days, 3, 60);
    const perDay = num(settings.max_per_day, 1, 12);
    const start = input({ type: "time", value: settings.day_start, required: true });
    const end = input({ type: "time", value: settings.day_end, required: true });
    const zone = input({ value: settings.timezone, list: "tz-list", required: true });
    if (!document.getElementById("tz-list")) {
      const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : ["Asia/Riyadh", "Asia/Dubai", "Africa/Cairo", "Europe/London", "UTC"];
      document.body.append(h("datalist", { id: "tz-list" }, zones.map((z) => h("option", { value: z }))));
    }
    const days = WEEKDAY_LABELS.map(([value, label]) => {
      const box = h("input", { type: "checkbox", value, checked: settings.weekdays.includes(Number(value)) });
      return [box, h("label", { class: "check" }, box, ` ${label}`)];
    });
    const conference = select([
      { value: "PROVIDER", label: "Google Meet or Teams link (from your calendar)" },
      { value: "CUSTOM", label: "My own meeting link (for example Zoom)" },
      { value: "NONE", label: "No video link (phone or in person)" },
    ], { value: settings.conference });
    const location = input({ value: settings.location_url || "", maxlength: 500, placeholder: "https://zoom.us/j/…" });
    const locationField = field("Your meeting link", location);
    const syncLocation = () => (locationField.hidden = conference.value !== "CUSTOM");
    conference.addEventListener("change", syncLocation);
    syncLocation();
    const enabled = h("input", { type: "checkbox", checked: settings.enabled });
    modal("Booking page", [
      field("Your link", slug, `${location_origin()}/book/…  Lowercase letters, numbers and dashes.`),
      h("div", { class: "form-grid" }, field("Your name on the page", host), field("Meeting name", title)),
      field("Description", about),
      h("div", { class: "form-grid" }, field("Length", duration), field("Video", conference)),
      locationField,
      field("Days", h("div", { class: "row wrap" }, days.map(([, label]) => label))),
      h("div", { class: "form-grid" }, field("From", start), field("Until", end)),
      field("Time zone", zone, "Your working hours are in this zone; prospects see times in their own zone."),
      h("div", { class: "form-grid" }, field("Gap between meetings (minutes)", buffer), field("Minimum notice (hours)", notice)),
      h("div", { class: "form-grid" }, field("Show days ahead", horizon), field("Most meetings per day", perDay)),
      h("label", { class: "check" }, enabled, " Booking page is on"),
    ], {
      submitLabel: "Save booking page",
      onSubmit: async () => {
        await put("/booking-settings", {
          slug: slug.value.trim().toLowerCase(),
          enabled: enabled.checked,
          host_name: host.value.trim(),
          title: title.value.trim(),
          description: about.value.trim() || null,
          duration_minutes: Number(duration.value),
          buffer_minutes: Number(buffer.value),
          min_notice_hours: Number(notice.value),
          horizon_days: Number(horizon.value),
          max_per_day: Number(perDay.value),
          timezone: zone.value.trim(),
          weekdays: days.filter(([box]) => box.checked).map(([box]) => Number(box.value)),
          day_start: start.value,
          day_end: end.value,
          conference: conference.value,
          location_url: location.value.trim() || null,
        });
        toast("Booking page saved");
        render();
      },
    });
  }
  const location_origin = () => window.location.origin;

  async function openScheduleMeeting(prefill = {}) {
    const free = await soft(get("/meetings/free-times"), null);
    if (!free) {
      toast(FRIENDLY_ERRORS.CALENDAR_NOT_CONNECTED, true);
      return;
    }
    const options = (prefill.suggested || []).concat(free.slots || []);
    const unique = [...new Set(options.map((iso) => new Date(iso).toISOString()))].filter((iso) => new Date(iso) > new Date());
    const when = select([...unique.slice(0, 40).map((iso) => ({ value: iso, label: slotLabel(iso) })), { value: "", label: "Another time…" }]);
    const custom = input({ type: "datetime-local" });
    const customField = field("Date and time (your computer's time zone)", custom);
    const sync = () => (customField.hidden = when.value !== "");
    when.addEventListener("change", sync);
    sync();
    const duration = select([15, 20, 30, 45, 60, 90].map((n) => ({ value: String(n), label: `${n} minutes` })), { value: "30" });
    const name = input({ value: prefill.name || "", maxlength: 160, required: true });
    const email = input({ type: "email", value: prefill.email || "", maxlength: 320, required: true });
    const company = input({ value: prefill.company || "", maxlength: 160 });
    const title = input({ value: "", maxlength: 200, placeholder: "Leave empty to use your meeting name" });
    const note = h("textarea", { rows: 2, maxlength: 2000, placeholder: "Agenda or notes for the invitation (optional)" });
    modal("Schedule a meeting", [
      h("p", { class: "muted small" }, "Free times from your calendar. The invitation (with the video link) is sent from your calendar."),
      h("div", { class: "form-grid" }, field("When", when), field("Length", duration)),
      customField,
      h("div", { class: "form-grid" }, field("Name", name), field("Email", email)),
      h("div", { class: "form-grid" }, field("Company", company), field("Title", title)),
      field("Notes", note),
    ], {
      submitLabel: "Send invitation",
      onSubmit: async () => {
        const start = when.value || (custom.value ? new Date(custom.value).toISOString() : "");
        if (!start) throw new Error("Choose a time.");
        await post("/meetings", {
          start,
          duration_minutes: Number(duration.value),
          guest_name: name.value.trim(),
          guest_email: email.value.trim(),
          guest_company: company.value.trim() || null,
          title: title.value.trim() || null,
          note: note.value.trim() || null,
          reply_id: prefill.replyId || null,
        });
        toast("Meeting scheduled and invitation sent");
        state.navCountsAt = 0;
        if (prefill.after) prefill.after();
        else render();
      },
    });
  }

  function openMeetingOutcome(m) {
    const outcome = select(Object.entries(MEETING_OUTCOMES).map(([value, label]) => ({ value, label })), { value: "INTERESTED" });
    const note = h("textarea", { rows: 3, maxlength: 2000, placeholder: "What was agreed, next step…" });
    modal(`How did it go? ${m.guest_name}`, [
      field("Outcome", outcome, "“Send a proposal” moves the company to Proposal in the pipeline; “Not a fit” moves it to Lost."),
      field("Notes", note),
    ], {
      submitLabel: "Save outcome",
      onSubmit: async () => {
        await post(`/meetings/${m.id}/outcome`, { status: "COMPLETED", outcome: outcome.value, note: note.value.trim() || null });
        toast("Outcome saved");
        refresh();
      },
    });
  }

  function meetingActions(m) {
    const buttons = [];
    if (m.status === "SCHEDULED" && m.needs_outcome) {
      const done = h("button", { class: "btn small primary" }, "Record outcome");
      done.onclick = () => openMeetingOutcome(m);
      const noShow = h("button", { class: "btn small" }, "No-show");
      noShow.onclick = () => run(noShow, async () => { await post(`/meetings/${m.id}/outcome`, { status: "NO_SHOW" }); refresh(); }, "Marked as no-show");
      buttons.push(done, noShow);
    } else if (m.status === "SCHEDULED") {
      const cancel = h("button", { class: "btn small danger" }, "Cancel");
      cancel.onclick = () => run(cancel, async () => {
        if (!confirm(`Cancel the meeting with ${m.guest_name}? They'll get a cancellation from your calendar.`)) return;
        await post(`/meetings/${m.id}/cancel`, {});
        refresh();
      }, "Meeting cancelled");
      buttons.push(cancel);
    }
    return h("div", { class: "row" }, buttons);
  }

  async function viewMeetings(flash) {
    if (flash && CALENDAR_FLASH[flash]) {
      const [message, isError] = CALENDAR_FLASH[flash];
      setTimeout(() => toast(message, isError), 50);
      history.replaceState(null, "", "#/meetings");
    } else if (flash) {
      setTimeout(() => toast(FRIENDLY_ERRORS[flash.toUpperCase().replaceAll("-", "_")] || "The calendar couldn't be connected.", true), 50);
      history.replaceState(null, "", "#/meetings");
    }
    const [status, upcoming, recent] = await Promise.all([get("/calendar"), get("/meetings"), get("/meetings?scope=recent")]);
    const conn = status.connection;
    const settings = status.settings;
    const ready = conn && conn.status === "ACTIVE";
    const toRecord = upcoming.filter((m) => m.needs_outcome);
    const ahead = upcoming.filter((m) => !m.needs_outcome);
    const past = recent.filter((m) => m.status !== "SCHEDULED");

    const scheduleBtn = h("button", { class: "btn primary", disabled: !ready }, "Schedule meeting");
    scheduleBtn.onclick = () => openScheduleMeeting();

    const connectButtons = ["GOOGLE", "MICROSOFT"].map((provider) => {
      const available = status.providers[provider];
      const btn = h("button", { class: `btn ${available ? "" : "disabled"}`, disabled: !available || !status.public_url_set }, `Connect ${PROVIDER_NAMES[provider]}`);
      btn.onclick = () => connectCalendar(btn, provider);
      return btn;
    });
    const missing = ["GOOGLE", "MICROSOFT"].filter((p) => !status.providers[p]);
    const calendarCard = h("div", { class: "card" },
      h("div", { class: "card-head" }, h("h2", null, "Your calendar"), conn ? badge(conn.status === "ACTIVE" ? "CONNECTED" : "FAILED", conn.status === "ACTIVE" ? "Connected" : "Reconnect needed") : badge("NOT_CONFIGURED", "Not connected")),
      conn
        ? h("div", null,
            h("p", null, h("strong", null, PROVIDER_NAMES[conn.provider] || conn.provider), conn.account_email ? ` · ${conn.account_email}` : ""),
            conn.status !== "ACTIVE" ? h("p", { class: "muted small" }, "Access has expired or was removed. Connect again to keep booking meetings.") : null,
            h("div", { class: "row" },
              conn.status !== "ACTIVE" ? (() => { const b = h("button", { class: "btn primary" }, "Reconnect"); b.onclick = () => connectCalendar(b, conn.provider); return b; })() : null,
              (() => {
                const b = h("button", { class: "btn small" }, "Disconnect");
                b.onclick = () => run(b, async () => {
                  if (!confirm("Disconnect your calendar? Your booking page stops working until you connect again.")) return;
                  await api("DELETE", orgPath("/calendar"));
                  render();
                }, "Calendar disconnected");
                return b;
              })(),
            ),
          )
        : h("div", null,
            h("p", null, "Connect the calendar you use for meetings. Free times come from it, and meetings are added to it with a Meet or Teams link."),
            h("div", { class: "row" }, connectButtons),
            !status.public_url_set ? h("p", { class: "muted small" }, "Set MARKETINGIQ_PUBLIC_URL in the hosting settings first.") : null,
            missing.length
              ? h("details", { class: "small" },
                  h("summary", null, `${missing.map((p) => PROVIDER_NAMES[p]).join(" and ")}: not set up on the server yet`),
                  h("ul", null, missing.map((p) => h("li", null,
                    p === "GOOGLE" ? "Google: add GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET" : "Microsoft: add MICROSOFT_OAUTH_CLIENT_ID and MICROSOFT_OAUTH_CLIENT_SECRET",
                    status.redirect_uris?.[p.toLowerCase()] ? h("div", { class: "muted" }, "Redirect URI to register: ", h("code", null, status.redirect_uris[p.toLowerCase()])) : null,
                  ))),
                )
              : null,
          ),
    );

    const copyBtn = h("button", { class: "btn small" }, "Copy link");
    copyBtn.onclick = () => run(copyBtn, async () => { await navigator.clipboard.writeText(settings.booking_url || ""); }, "Booking link copied");
    const editBtn = h("button", { class: "btn small" }, "Edit");
    editBtn.onclick = () => openBookingSettings(settings);
    const dayNames = WEEKDAY_LABELS.filter(([v]) => settings.weekdays.includes(Number(v))).map(([, l]) => l).join(", ");
    const bookingCard = h("div", { class: "card" },
      h("div", { class: "card-head" }, h("h2", null, "Your booking page"), h("div", { class: "row" }, settings.booking_url && ready && settings.enabled ? copyBtn : null, editBtn)),
      settings.booking_url ? h("p", null, ready && settings.enabled ? h("a", { href: settings.booking_url, target: "_blank", rel: "noopener" }, settings.booking_url) : h("span", { class: "muted" }, settings.booking_url)) : null,
      h("p", { class: "muted small" }, `${settings.title}, ${settings.duration_minutes} minutes · ${dayNames} ${settings.day_start}–${settings.day_end} (${settings.timezone})`),
      h("p", { class: "muted small" }, !settings.enabled ? "The booking page is off." : ready ? "Suggested answers to replies include two free times and this link." : "Works once your calendar is connected."),
    );

    const columns = [
      { label: "When", render: (m) => h("div", null, h("strong", null, meetingWhen(m)), m.guest_timezone ? h("div", { class: "muted small" }, `Their time zone: ${m.guest_timezone}`) : null) },
      { label: "With", render: (m) => h("div", null, h("strong", null, m.guest_name), h("div", { class: "muted small" }, [m.guest_company, m.guest_email].filter(Boolean).join(" · "))) },
      { label: "Meeting", render: (m) => h("div", null, m.title, m.join_url && /^https:\/\//.test(m.join_url) ? h("div", null, h("a", { class: "small", href: m.join_url, target: "_blank", rel: "noopener noreferrer" }, "Join link")) : null, m.guest_note ? h("div", { class: "muted small" }, m.guest_note) : null) },
      { label: "Booked", render: (m) => h("span", { class: "small" }, m.source === "BOOKING_PAGE" ? "By them" : "By you") },
      { label: "", render: meetingActions },
    ];
    return h("div", null,
      pageHead("Meetings", "Meetings with prospects, from your booking page or scheduled by you. After each meeting, record how it went; the pipeline moves with it.", [scheduleBtn]),
      toRecord.length
        ? h("div", { class: "card" }, h("h2", null, `How did these go? (${toRecord.length})`), table(columns, toRecord))
        : null,
      h("div", { class: "card" }, h("h2", null, `Upcoming (${ahead.length})`),
        table(columns, ahead, { empty: ready ? "No meetings booked yet. Share your booking link, or schedule one from a reply." : "Connect your calendar to start booking meetings." })),
      h("div", { class: "grid cols-2" }, calendarCard, bookingCard),
      past.length
        ? h("div", { class: "card" }, h("h2", null, "Recent"),
            table([
              { label: "When", render: (m) => meetingWhen(m) },
              { label: "With", render: (m) => h("div", null, h("strong", null, m.guest_name), h("div", { class: "muted small" }, m.guest_company || "")) },
              { label: "Result", render: (m) => h("div", null, badge(m.status), m.outcome ? h("div", { class: "small" }, MEETING_OUTCOMES[m.outcome] || m.outcome) : null) },
              { label: "Notes", render: (m) => h("span", { class: "muted small" }, m.outcome_note || "") },
            ], past))
        : null,
    );
  }

  // ---------------------------------------------------------------------------------------
  // Opportunity radar: open tenders and buying signals that match each product

  const OPP_STATUS = { NEW: "New", WATCHING: "Watching", PURSUING: "Pursuing", BID_SUBMITTED: "Bid submitted", WON: "Won", LOST: "Lost", DISMISSED: "Dismissed" };
  const OPP_SOURCES = { TENDER_PORTALS: "Official tender portals (Etimad, Esnad, CAPT, Monaqasat…)", WORLD_BANK: "World Bank notices", AI_WEB: "AI web search (news and announcements)" };
  const OPP_SOURCE_SHORT = { TENDER_PORTALS: "Tender portals", WORLD_BANK: "World Bank", AI_WEB: "AI web" };
  const OPP_COUNTRIES = [["SA", "Saudi Arabia"], ["EG", "Egypt"], ["AE", "UAE"], ["QA", "Qatar"], ["KW", "Kuwait"], ["OM", "Oman"], ["BH", "Bahrain"], ["JO", "Jordan"], ["IQ", "Iraq"], ["MA", "Morocco"], ["DJ", "Djibouti"]];
  const splitWords = (text) => text.split(/[\n,،]+/).map((w) => w.trim()).filter(Boolean);

  function daysLeft(value) {
    if (!value) return null;
    const ms = new Date(value).getTime() - Date.now();
    return Math.ceil(ms / 86400000);
  }

  function openOpportunityProfile(products, profile, after) {
    const productSel = select(products.map((p) => ({ value: p.id, label: p.name })), { value: profile?.product_id, disabled: !!profile });
    const keywords = h("textarea", { rows: 5, placeholder: "One per line or comma separated, in English and Arabic" });
    keywords.value = (profile?.keywords || []).join("\n");
    const exclude = h("textarea", { rows: 2, placeholder: "Words that pull in unrelated tenders" });
    exclude.value = (profile?.exclude_keywords || []).join(", ");
    const chosen = new Set(profile?.countries || ["SA", "EG", "AE"]);
    const countryBoxes = OPP_COUNTRIES.map(([code, label]) => {
      const cb = h("input", { type: "checkbox", checked: chosen.has(code) });
      cb.dataset.code = code;
      return h("label", { class: "check small" }, cb, ` ${label}`);
    });
    const srcChosen = new Set(profile?.sources || Object.keys(OPP_SOURCES));
    const sourceBoxes = Object.entries(OPP_SOURCES).map(([key, label]) => {
      const cb = h("input", { type: "checkbox", checked: srcChosen.has(key) });
      cb.dataset.key = key;
      return h("label", { class: "check" }, cb, ` ${label}`);
    });
    const minScore = input({ type: "number", min: 0, max: 100, value: profile?.min_score ?? 60 });
    const active = h("input", { type: "checkbox", checked: profile ? profile.active : true });
    const digest = h("input", { type: "checkbox", checked: profile ? profile.digest : true });
    const suggest = h("button", { class: "btn small", type: "button" }, "Suggest search words");
    suggest.onclick = () => run(suggest, async () => {
      const result = await post("/opportunities/suggest-keywords", { product_id: productSel.value });
      const existing = splitWords(keywords.value);
      const merged = [...existing, ...result.keywords.filter((k) => !existing.some((e) => e.toLowerCase() === k.toLowerCase()))];
      keywords.value = merged.join("\n");
      const ex = splitWords(exclude.value);
      exclude.value = [...ex, ...result.exclude_keywords.filter((k) => !ex.includes(k))].join(", ");
    }, "Search words added. Review them before saving.");
    modal(profile ? `Radar for ${profile.product_name || "product"}` : "Set up a radar", [
      field("Product", productSel, "The product description guides AI search and scoring."),
      field("Search words", keywords, "Words buyers use in tender titles and project news."),
      h("div", { class: "row" }, suggest),
      field("Leave out items that mention", exclude),
      h("div", { class: "field" }, h("span", null, "Countries"), h("div", { class: "check-grid" }, countryBoxes)),
      h("div", { class: "field" }, h("span", null, "Where to look"), sourceBoxes),
      field("Keep items scoring at least", minScore, "0 to 100. Lower it to see more, raise it to see fewer."),
      h("label", { class: "check" }, active, " Active (also used for the free worldwide tenders fetch)"),
      h("label", { class: "check" }, digest, " Email admins when new items are found"),
    ], {
      submitLabel: profile ? "Save radar" : "Create radar",
      onSubmit: async () => {
        await put("/opportunities/profiles", {
          product_id: productSel.value,
          keywords: splitWords(keywords.value),
          exclude_keywords: splitWords(exclude.value),
          countries: countryBoxes.map((l) => l.querySelector("input")).filter((c) => c.checked).map((c) => c.dataset.code),
          sources: sourceBoxes.map((l) => l.querySelector("input")).filter((c) => c.checked).map((c) => c.dataset.key),
          min_score: Number(minScore.value || 60),
          active: active.checked,
          digest: digest.checked,
        });
        toast(profile ? "Radar saved" : "Radar created. Run it now to see the first results.");
        after();
      },
    });
  }

  function openOpportunity(o, products, after) {
    const status = select(Object.entries(OPP_STATUS).map(([value, label]) => ({ value, label })), { value: o.status });
    const notes = h("textarea", { rows: 4, maxlength: 5000, placeholder: "Bid owner, documents to buy, questions deadline…" });
    notes.value = o.notes || "";
    const product = products.find((p) => p.id === o.product_id);
    const left = daysLeft(o.deadline_at);
    modal(o.title, [
      h("p", { class: "muted small" }, [o.kind === "TENDER" ? "Tender" : "Buying signal", o.buyer_name, o.country, product ? `for ${product.name}` : null].filter(Boolean).join(" · ")),
      o.deadline_at ? h("p", null, h("strong", null, `Deadline ${fmtDate(o.deadline_at)}`), left !== null ? ` (${left > 0 ? `${left} days left` : "today"})` : "") : null,
      o.value_text ? h("p", null, `Value: ${o.value_text}`) : null,
      o.summary ? h("p", { class: "small" }, o.summary) : null,
      h("p", { class: "small" }, h("strong", null, `Fit ${o.fit_score}: `), o.fit_reason || ""),
      o.url && /^https?:\/\//.test(o.url) ? h("p", null, h("a", { href: o.url, target: "_blank", rel: "noopener noreferrer" }, "Open the source page")) : null,
      o.kind === "TENDER" ? h("p", { class: "muted small" }, "Tenders are answered through the buyer's official channel, so they are not sent to the campaign agent.") : h("p", { class: "muted small" }, "Use “Send to agent” in the list to have the campaign agent research this buyer and draft an email for your approval."),
      field("Status", status),
      field("Notes", notes),
    ], {
      submitLabel: "Save",
      onSubmit: async () => {
        await patch(`/opportunities/${o.id}`, { status: status.value, notes: notes.value });
        toast("Saved");
        after();
      },
    });
  }

  function openAddBuyer(o, after) {
    const domain = input({ value: o.buyer_domain || "", placeholder: "buyer-website.com", maxlength: 255 });
    modal(`Add ${o.buyer_name || "the buyer"} to companies`, [
      field("Company website", domain, "Their own website domain. Research and the campaign agent start from it."),
    ], {
      submitLabel: "Add to companies",
      onSubmit: async () => {
        await post(`/opportunities/${o.id}/add-to-companies`, { domain: domain.value.trim() || null });
        toast("Added to companies");
        after();
      },
    });
  }

  function sendSignalsToAgent(signals, button) {
    const missing = signals.filter((o) => !o.buyer_domain && !o.organization_company_id);
    const go = async (domains) => {
      const runInfo = await post("/agent/runs/from-opportunities", { opportunity_ids: signals.map((o) => o.id), domains });
      toast("The agent is on it. Each draft waits for your approval.");
      location.hash = `#/agent/${runInfo.id}`;
    };
    if (missing.length) {
      const inputs = missing.map((o) => [o, input({ value: "", placeholder: "buyer-website.com", maxlength: 255 })]);
      modal("Buyer websites needed", [
        h("p", { class: "muted small" }, "The agent starts from each buyer's own website. Add the ones the radar couldn't find."),
        inputs.map(([o, el]) => field(o.buyer_name || o.title, el)),
      ], {
        submitLabel: "Send to agent",
        onSubmit: async () => {
          const domains = {};
          inputs.forEach(([o, el]) => { if (el.value.trim()) domains[o.id] = el.value.trim(); });
          await go(domains);
        },
      });
      return;
    }
    const names = signals.map((o) => o.buyer_name || o.buyer_domain).filter(Boolean);
    run(button, async () => {
      if (!confirm(`Send ${signals.length === 1 ? names[0] || "this buyer" : `${signals.length} buyers`} to the campaign agent? It researches each one, finds a decision maker and drafts an email. Nothing is sent until you approve it.`)) return;
      await go({});
    });
  }

  // ---------------------------------------------------------------------------------------
  // Worldwide tenders: free official sources, fetched once a day with each radar's search words

  const GLOBAL_SOURCE_LABELS = { TED: "EU (TED)", UK_FTS: "UK Find a Tender", CANADABUYS: "CanadaBuys", SAM_GOV: "SAM.gov (US)", WB_WORLD: "World Bank" };

  async function viewGlobalTenders() {
    const params = new URLSearchParams(location.hash.split("?")[1] || "");
    const filters = { status: params.get("status") || "OPEN", source: params.get("source") || "", product: params.get("product") || "", q: params.get("q") || "" };
    const query = new URLSearchParams({ scope: "global" });
    if (filters.status !== "ALL") query.set("status", filters.status);
    if (filters.source) query.set("source", filters.source);
    if (filters.product) query.set("product_id", filters.product);
    if (filters.q) query.set("q", filters.q);
    const [profiles, items, products] = await Promise.all([
      get("/opportunities/profiles"),
      get(`/opportunities?${query}`),
      get("/products"),
    ]);
    const writable = currentMembership()?.role !== "READ_ONLY";
    const refreshView = () => render();
    const setFilter = (key, value) => {
      const next = new URLSearchParams({ ...filters, [key]: value });
      [...next.keys()].forEach((k) => { if (!next.get(k) || (k === "status" && next.get(k) === "OPEN")) next.delete(k); });
      location.hash = `#/global-tenders${next.toString() ? `?${next}` : ""}`;
    };
    const dayMs = 20 * 3600 * 1000;
    const rows = profiles.map((pr) => {
      const s = pr.global_last_run_summary;
      const fetchedRecently = pr.global_last_run_at && Date.now() - new Date(pr.global_last_run_at).getTime() < dayMs;
      const btn = h("button", { class: "btn small", disabled: !writable || fetchedRecently || !pr.active }, fetchedRecently ? "Fetched today" : "Fetch now");
      btn.onclick = () => run(btn, async () => {
        const r = await post(`/opportunities/profiles/${pr.id}/run-global`, {});
        toast(`${r.added} new of ${r.found} found${r.notes?.length ? `. ${r.notes[0]}` : ""}`);
        refreshView();
      });
      return h("div", { class: "radar-row" },
        h("div", null,
          h("strong", null, pr.product_name || "Product"),
          h("div", { class: "muted small" }, pr.keywords.filter((k) => /^[\x00-\x7F]*$/.test(k)).slice(0, 6).join(", ")),
          h("div", { class: "muted small" }, pr.global_last_run_at
            ? `Last fetched ${fmtDate(pr.global_last_run_at)}: ${s?.added ?? 0} new of ${s?.found ?? 0}${s?.notes?.length ? `. ${s.notes.join(" ")}` : ""}`
            : "Not fetched yet; it runs every morning.")),
        h("div", { class: "row" }, btn));
    });

    const statusSel = select([{ value: "OPEN", label: "Open (not dismissed or closed)" }, { value: "ALL", label: "All" }, ...Object.entries(OPP_STATUS).map(([value, label]) => ({ value, label }))], { value: filters.status, "aria-label": "Status" });
    statusSel.onchange = () => setFilter("status", statusSel.value);
    const sourceSel = select([{ value: "", label: "All sources" }, ...Object.entries(GLOBAL_SOURCE_LABELS).map(([value, label]) => ({ value, label }))], { value: filters.source, "aria-label": "Source" });
    sourceSel.onchange = () => setFilter("source", sourceSel.value);
    const productSel = select([{ value: "", label: "All products" }, ...products.map((p) => ({ value: p.id, label: p.name }))], { value: filters.product, "aria-label": "Product" });
    productSel.onchange = () => setFilter("product", productSel.value);
    const search = input({ type: "search", value: filters.q, placeholder: "Search title or buyer", "aria-label": "Search" });
    search.onchange = () => setFilter("q", search.value.trim());
    const quick = (o, next, label) => {
      const b = h("button", { class: "btn small", disabled: !writable }, label);
      b.onclick = (e) => { e.stopPropagation(); run(b, async () => { await patch(`/opportunities/${o.id}`, { status: next }); refreshView(); }, OPP_STATUS[next]); };
      return b;
    };
    const productName = (id) => products.find((p) => p.id === id)?.name;
    const columns = [
      { label: "Fit", render: (o) => h("span", { class: `fit-score ${o.fit_score >= 80 ? "high" : o.fit_score >= 60 ? "mid" : "low"}` }, String(o.fit_score)) },
      { label: "Tender", render: (o) => h("div", null,
          h("strong", null, o.title),
          h("div", { class: "muted small" }, [o.buyer_name, o.country, GLOBAL_SOURCE_LABELS[o.source], productName(o.product_id) ? `for ${productName(o.product_id)}` : null].filter(Boolean).join(" · ")),
          o.value_text ? h("div", { class: "muted small" }, `Value: ${o.value_text}`) : null) },
      { label: "Deadline", render: (o) => {
          const left = daysLeft(o.deadline_at);
          if (left === null) return h("span", { class: "muted small" }, "See notice");
          return h("div", { class: "small" }, new Date(o.deadline_at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }),
            h("div", { class: left <= 7 ? "error-text" : "muted" }, left > 0 ? `${left} days left` : left === 0 ? "Today" : "Closed"));
        } },
      { label: "Status", render: (o) => badge(o.status, OPP_STATUS[o.status]) },
      { label: "", render: (o) => {
          const actions = [];
          if (o.url && /^https?:\/\//.test(o.url)) actions.push(h("a", { class: "btn small", href: o.url, target: "_blank", rel: "noopener noreferrer", onclick: (e) => e.stopPropagation() }, "Notice"));
          if (o.status === "NEW") actions.push(quick(o, "WATCHING", "Watch"), quick(o, "PURSUING", "Pursue"), quick(o, "DISMISSED", "Dismiss"));
          return h("div", { class: "row" }, actions);
        } },
    ];
    return h("div", null,
      pageHead("Worldwide tenders", "Open public tenders from free official sources: the EU (TED), UK Find a Tender, CanadaBuys, the World Bank, and SAM.gov when its key is set. Fetched once every morning with each product radar's English search words. Reading a notice is free; check each one for registration, local-partner or bid-bond rules before bidding.", []),
      h("div", { class: "card" },
        h("div", { class: "card-head" }, h("h2", null, "Daily fetch")),
        profiles.length ? h("div", { class: "radar-list" }, rows)
          : h("div", { class: "empty" }, "Set up a radar on the Opportunities page first; its search words are used here too.")),
      h("div", { class: "card" },
        h("div", { class: "filters row" }, statusSel, sourceSel, productSel, search),
        table(columns, items, { onRowClick: (o) => openOpportunity(o, products, refreshView), empty: "No worldwide tenders yet. They appear after the morning fetch." })),
    );
  }

  async function viewOpportunities() {
    const params = new URLSearchParams(location.hash.split("?")[1] || "");
    const filters = { status: params.get("status") || "OPEN", kind: params.get("kind") || "", product: params.get("product") || "", q: params.get("q") || "" };
    const query = new URLSearchParams({ scope: "radar" });
    if (filters.status !== "ALL") query.set("status", filters.status);
    if (filters.kind) query.set("kind", filters.kind);
    if (filters.product) query.set("product_id", filters.product);
    if (filters.q) query.set("q", filters.q);
    const [profiles, items, products] = await Promise.all([
      get("/opportunities/profiles"),
      get(`/opportunities?${query}`),
      get("/products"),
    ]);
    const writable = currentMembership()?.role !== "READ_ONLY";
    const refreshView = () => render();
    const setFilter = (key, value) => {
      const next = new URLSearchParams({ ...filters, [key]: value });
      [...next.keys()].forEach((k) => { if (!next.get(k) || (k === "status" && next.get(k) === "OPEN")) next.delete(k); });
      location.hash = `#/opportunities${next.toString() ? `?${next}` : ""}`;
    };

    const unprofiled = products.filter((p) => !profiles.some((pr) => pr.product_id === p.id));
    const addBtn = h("button", { class: "btn primary", disabled: !writable || unprofiled.length === 0 }, "Set up a radar");
    addBtn.onclick = () => openOpportunityProfile(unprofiled, null, refreshView);

    const profileRows = profiles.map((pr) => {
      const runBtn = h("button", { class: "btn small primary", disabled: !writable }, "Run now");
      runBtn.onclick = () => run(runBtn, async () => {
        const s = await post(`/opportunities/profiles/${pr.id}/run`, {});
        toast(`${s.added} new of ${s.found} found${s.notes?.length ? `. ${s.notes[0]}` : ""}`);
        refreshView();
      });
      const editBtn = h("button", { class: "btn small", disabled: !writable }, "Edit");
      editBtn.onclick = () => openOpportunityProfile(products, pr, refreshView);
      const removeBtn = h("button", { class: "btn small danger", disabled: !writable }, "Remove");
      removeBtn.onclick = () => run(removeBtn, async () => {
        if (!confirm(`Remove the radar for ${pr.product_name}? Items already found stay in the list.`)) return;
        await api("DELETE", orgPath(`/opportunities/profiles/${pr.id}`));
        refreshView();
      }, "Radar removed");
      const s = pr.last_run_summary;
      return h("div", { class: "radar-row" },
        h("div", null,
          h("strong", null, pr.product_name || "Product"), " ", pr.active ? badge("ACTIVE", "On demand") : badge("PAUSED", "Paused"),
          h("div", { class: "muted small" }, `${pr.keywords.slice(0, 6).join(", ")}${pr.keywords.length > 6 ? ` +${pr.keywords.length - 6}` : ""}`),
          h("div", { class: "muted small" }, [pr.countries.join(", ") || "All countries", pr.sources.map((x) => OPP_SOURCE_SHORT[x] || x).join(" + "), `min fit ${pr.min_score}`].join(" · ")),
          h("div", { class: "muted small" }, pr.last_run_at ? `Last run ${fmtDate(pr.last_run_at)}: ${s?.added ?? 0} new of ${s?.found ?? 0}${s?.notes?.length ? `. ${s.notes.join(" ")}` : ""}` : "Not run yet."),
        ),
        h("div", { class: "row" }, runBtn, editBtn, removeBtn),
      );
    });

    const statusSel = select([{ value: "OPEN", label: "Open (not dismissed or closed)" }, { value: "ALL", label: "All" }, ...Object.entries(OPP_STATUS).map(([value, label]) => ({ value, label }))], { value: filters.status, "aria-label": "Status" });
    statusSel.onchange = () => setFilter("status", statusSel.value);
    const kindSel = select([{ value: "", label: "Tenders and signals" }, { value: "TENDER", label: "Tenders" }, { value: "SIGNAL", label: "Buying signals" }], { value: filters.kind, "aria-label": "Kind" });
    kindSel.onchange = () => setFilter("kind", kindSel.value);
    const productSel = select([{ value: "", label: "All products" }, ...products.map((p) => ({ value: p.id, label: p.name }))], { value: filters.product, "aria-label": "Product" });
    productSel.onchange = () => setFilter("product", productSel.value);
    const search = input({ type: "search", value: filters.q, placeholder: "Search title or buyer", "aria-label": "Search" });
    search.onchange = () => setFilter("q", search.value.trim());

    // One run drafts for one product, so the bulk button needs a product chosen in the filter.
    const newSignals = items.filter((o) => o.kind === "SIGNAL" && o.status === "NEW" && (!filters.product || o.product_id === filters.product));
    const bulkAgent = filters.product && newSignals.length > 1
      ? h("button", { class: "btn small primary", disabled: !writable }, `Send ${newSignals.length} new signals to agent`)
      : null;
    if (bulkAgent) bulkAgent.onclick = () => sendSignalsToAgent(newSignals.slice(0, 50), bulkAgent);
    const quick = (o, next, label) => {
      const b = h("button", { class: "btn small", disabled: !writable }, label);
      b.onclick = (e) => { e.stopPropagation(); run(b, async () => { await patch(`/opportunities/${o.id}`, { status: next }); refreshView(); }, `${OPP_STATUS[next]}`); };
      return b;
    };
    const columns = [
      { label: "Fit", render: (o) => h("span", { class: `fit-score ${o.fit_score >= 80 ? "high" : o.fit_score >= 60 ? "mid" : "low"}` }, String(o.fit_score)) },
      { label: "Opportunity", render: (o) => h("div", null,
          h("strong", null, o.title),
          h("div", { class: "muted small" }, [o.kind === "TENDER" ? "Tender" : "Signal", o.buyer_name, o.country].filter(Boolean).join(" · ")),
          o.fit_reason ? h("div", { class: "muted small" }, o.fit_reason) : null) },
      { label: "Deadline", render: (o) => {
          const left = daysLeft(o.deadline_at);
          if (left === null) return h("span", { class: "muted small" }, "—");
          return h("div", { class: "small" }, new Date(o.deadline_at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }),
            h("div", { class: left <= 7 ? "error-text" : "muted" }, left > 0 ? `${left} days left` : left === 0 ? "Today" : "Closed"));
        } },
      { label: "Status", render: (o) => badge(o.status, OPP_STATUS[o.status]) },
      { label: "", render: (o) => {
          const actions = [];
          if (o.url && /^https?:\/\//.test(o.url)) actions.push(h("a", { class: "btn small", href: o.url, target: "_blank", rel: "noopener noreferrer", onclick: (e) => e.stopPropagation() }, "Source"));
          if (o.status === "NEW") actions.push(quick(o, "WATCHING", "Watch"), quick(o, "PURSUING", "Pursue"), quick(o, "DISMISSED", "Dismiss"));
          if (o.kind === "SIGNAL" && o.status !== "DISMISSED") {
            const agentBtn = h("button", { class: "btn small primary", disabled: !writable }, "Send to agent");
            agentBtn.onclick = (e) => { e.stopPropagation(); sendSignalsToAgent([o], agentBtn); };
            actions.push(agentBtn);
          }
          if (o.kind === "SIGNAL" && !o.organization_company_id) {
            const add = h("button", { class: "btn small", disabled: !writable }, "Add to companies");
            add.onclick = (e) => { e.stopPropagation(); openAddBuyer(o, refreshView); };
            actions.push(add);
          } else if (o.organization_company_id) {
            actions.push(h("a", { class: "btn small", href: `#/companies/${o.organization_company_id}`, onclick: (e) => e.stopPropagation() }, "Company"));
          }
          return h("div", { class: "row" }, actions);
        } },
    ];

    return h("div", null,
      pageHead("Opportunities", "Open tenders and buying signals that match your products. Radars use AI web search, so they run only when you press Run now. Tenders are for bidding; signals can go to the campaign agent, which drafts emails for your approval.", [addBtn]),
      h("div", { class: "card" },
        h("div", { class: "card-head" }, h("h2", null, "Radars")),
        profiles.length ? h("div", { class: "radar-list" }, profileRows)
          : h("div", { class: "empty" }, products.length ? "Set up a radar for a product: pick search words and countries, then run it." : "Add a product first; each radar searches for one product."),
      ),
      h("div", { class: "card" },
        h("div", { class: "filters row" }, statusSel, kindSel, productSel, search, bulkAgent),
        table(columns, items, { onRowClick: (o) => openOpportunity(o, products, refreshView), empty: profiles.length ? "Nothing matches yet. Run a radar, or lower its minimum fit score." : "Results appear here once a radar has run." }),
      ),
    );
  }

  // The second word of a two-word name ("ReachFits") takes the accent colour, as in the logo.
  function brandWord() {
    const match = /^([A-Z][a-z]+)([A-Z][A-Za-z]+)$/.exec(BRAND.name);
    return match ? h("span", null, match[1], h("span", { class: "name-accent" }, match[2])) : BRAND.name;
  }

  // ---------------------------------------------------------------------------------------
  // SaaS: account status, team, plan usage, mailbox, platform admin

  const ROLE_LABELS = {
    ORGANIZATION_ADMIN: "Admin: everything, including team and mailbox",
    MARKETING_USER: "Team member: research, drafts, sending, replies, meetings",
    READ_ONLY: "Read only",
  };

  function renderAccountStatus(membership) {
    const root = clear(document.getElementById("app"));
    const pending = membership.organization_status === "PENDING";
    const resend = h("button", { class: "btn" }, "Send the confirmation email again");
    resend.onclick = () => run(resend, () => api("POST", "/api/v1/auth/resend-verification", {}), "Confirmation email sent");
    root.append(
      h("div", { class: "login-wrap" },
        h("div", { class: "card login-card" },
          h("a", { class: "brand", href: "/" }, h("img", { src: "/static/favicon.svg", alt: "" }), brandWord()),
          h("h1", { class: "login-title" }, pending ? "Your request is being reviewed" : "This account is not active"),
          h("p", null, pending
            ? `Thanks for signing up ${membership.organization_name || ""}. We review each request and email you as soon as it's approved, usually within one working day.`
            : "Access for this organization has been paused. Contact us if you think this is a mistake."),
          pending && !state.me.email_verified ? h("p", { class: "muted" }, `Please also confirm your email address (${state.me.email}) using the link we sent.`) : null,
          h("div", { class: "row" }, pending && !state.me.email_verified ? resend : null, h("button", { class: "btn", onclick: () => logout() }, "Sign out")),
        ),
      ),
    );
  }

  const meterRow = (label, meter, unit) => {
    const limit = meter.limit;
    const pct = limit ? Math.min(100, Math.round((meter.used / Math.max(limit, 1)) * 100)) : 0;
    return h("div", { class: "meter-row" },
      h("div", { class: "row between" }, h("strong", null, label), h("span", { class: "small" }, limit == null ? `${meter.used} ${unit} · no limit` : `${meter.used} of ${limit} ${unit}`)),
      limit == null ? null : h("div", { class: `meter ${pct >= 90 ? "warn" : ""}` }, h("span", { class: `fill w${Math.round(pct / 5) * 5}` })),
    );
  };

  function planCard(plan) {
    return h("div", { class: "card" },
      h("div", { class: "card-head" }, h("h2", null, "Plan and usage this month"), badge("ACTIVE", plan.plan_name)),
      meterRow("Company and people data", plan.credits, "credits"),
      meterRow("AI writing and searches", plan.ai, "actions"),
      meterRow("Team members", plan.seats, "seats"),
      h("p", { class: "muted small" }, "Usage resets on the 1st of each month. When data credits run out, lookups pause; when AI actions run out, drafts use templates. Contact us to change your plan."),
    );
  }

  function sendingDetailsCard(address, manage) {
    const box = h("textarea", { rows: 3, maxlength: 300, disabled: !manage, placeholder: "Company name, street, city, country" });
    box.value = address || "";
    const save = h("button", { class: "btn", disabled: !manage }, "Save address");
    save.onclick = () => run(save, async () => { await put("/sending-settings", { postal_address: box.value.trim() || null }); }, "Address saved");
    return h("div", { class: "card" },
      h("h2", null, "Postal address in emails"),
      h("p", { class: "muted small" }, "Anti-spam laws in many countries require a postal address in every marketing email. It's printed in small text under the unsubscribe line. Use the company address from your website or privacy policy, never a home address."),
      !address ? h("p", { class: "warn-note small" }, "Not set yet: emails go out without an address.") : null,
      field("Address", box),
      manage ? h("div", { class: "row" }, save) : h("p", { class: "muted small" }, "Only organization admins can change it."));
  }

  async function viewTeam() {
    const data = await get("/team");
    const manage = data.can_manage;
    const inviteBtn = h("button", { class: "btn primary", disabled: !manage }, "Invite someone");
    inviteBtn.onclick = () => {
      const email = input({ type: "email", required: true, maxlength: 320 });
      const role = select(Object.entries(ROLE_LABELS).map(([value, label]) => ({ value, label })), { value: "MARKETING_USER" });
      modal("Invite a team member", [field("Email", email), field("Role", role)], {
        submitLabel: "Send invitation",
        onSubmit: async () => {
          await post("/team/invites", { email: email.value.trim(), role: role.value });
          toast("Invitation sent");
          render();
        },
      });
    };
    const roleControl = (m) => {
      if (!manage) return h("span", null, humanize(m.role));
      const pick = select(Object.keys(ROLE_LABELS).map((value) => ({ value, label: humanize(value) })), { value: m.role });
      pick.onchange = () => run(pick, () => put(`/team/members/${m.user_id}`, { role: pick.value }), "Role changed").catch(() => render());
      return pick;
    };
    return h("div", null,
      pageHead("Team", "People in your organization and what each can do.", [
        manage ? h("a", { class: "btn", href: "#/access" }, "User access…") : null,
        inviteBtn,
      ]),
      h("div", { class: "card" }, h("h2", null, `Members (${data.members.length})`),
        table([
          { label: "Person", render: (m) => h("div", null, h("strong", null, m.full_name || m.email), m.is_you ? " (you)" : "", h("div", { class: "muted small" }, m.email)) },
          { label: "Role", render: roleControl },
          { label: "Joined", render: (m) => fmtDate(m.joined_at) },
          { label: "", render: (m) => {
            if (!manage || m.is_you) return "";
            const b = h("button", { class: "btn small danger" }, "Remove");
            b.onclick = () => run(b, async () => {
              if (!confirm(`Remove ${m.email} from the organization?`)) return;
              await api("DELETE", orgPath(`/team/members/${m.user_id}`));
              render();
            }, "Removed");
            return b;
          } },
        ], data.members)),
      manage && data.invites.length
        ? h("div", { class: "card" }, h("h2", null, "Invitations waiting"),
            table([
              { label: "Email", render: (i) => i.email },
              { label: "Role", render: (i) => humanize(i.role) },
              { label: "Expires", render: (i) => fmtDate(i.expires_at) },
              { label: "", render: (i) => {
                const b = h("button", { class: "btn small" }, "Cancel");
                b.onclick = () => run(b, async () => { await api("DELETE", orgPath(`/team/invites/${i.id}`)); render(); }, "Invitation cancelled");
                return b;
              } },
            ], data.invites))
        : null,
      planCard(data.plan),
      sendingDetailsCard(data.postal_address, manage),
    );
  }

  // ---------------------------------------------------------------------------------------
  // User access: what each team member can see and do (admins only)

  function accessForm(options, access) {
    const a = access || {};
    const allSections = h("input", { type: "checkbox", checked: !a.sections });
    const sectionBoxes = options.sections.map((s) => {
      const box = h("input", { type: "checkbox", checked: !a.sections || a.sections.includes(s.key) });
      return [s.key, box, h("label", { class: "check" }, box, ` ${s.label}`)];
    });
    const syncSections = () => sectionBoxes.forEach(([, box]) => (box.disabled = allSections.checked));
    allSections.addEventListener("change", () => {
      if (allSections.checked) sectionBoxes.forEach(([, box]) => (box.checked = true));
      syncSections();
    });
    syncSections();
    const send = h("input", { type: "checkbox", checked: a.can_send !== false });
    const agent = h("input", { type: "checkbox", checked: !!a.can_run_agent });
    const allProducts = h("input", { type: "checkbox", checked: !a.product_ids });
    const productBoxes = options.products.map((p) => {
      const box = h("input", { type: "checkbox", checked: !a.product_ids || a.product_ids.includes(p.id) });
      return [p.id, box, h("label", { class: "check" }, box, ` ${p.name}${p.status === "ACTIVE" ? "" : " (inactive)"}`)];
    });
    const syncProducts = () => productBoxes.forEach(([, box]) => (box.disabled = allProducts.checked));
    allProducts.addEventListener("change", () => {
      if (allProducts.checked) productBoxes.forEach(([, box]) => (box.checked = true));
      syncProducts();
    });
    syncProducts();
    const limit = input({ type: "number", min: 0, max: 100000, placeholder: "No limit", value: a.monthly_credit_limit ?? "" });
    const nodes = [
      h("div", { class: "field" }, h("label", null, "Sections they can use"),
        h("label", { class: "check" }, allSections, " All sections"),
        h("div", { class: "industry-list" }, sectionBoxes.map(([, , label]) => label)),
        h("p", { class: "muted small" }, "Hidden sections disappear from their menu, and ReachFits refuses changes there. Companies, products and signatures stay readable so other pages work.")),
      h("div", { class: "field" }, h("label", null, "What they can do"),
        h("label", { class: "check" }, agent, " Can run the campaign agent and add companies (paid lookups, within the credit limit below)"),
        h("label", { class: "check" }, send, " Can approve and send emails and WhatsApp messages"),
        h("p", { class: "muted small" }, "Untick sending to let them prepare drafts and follow-ups that someone else approves. Read-only members can only look.")),
      h("div", { class: "field" }, h("label", null, "Products they work on"),
        h("label", { class: "check" }, allProducts, " All products"),
        h("div", { class: "industry-list" }, productBoxes.map(([, , label]) => label))),
      field("Monthly paid-credit limit for their agent runs", limit, "Leave empty for no limit. Each company the agent works on uses about 13 credits."),
    ];
    const value = () => {
      const sections = allSections.checked ? null : sectionBoxes.filter(([, b]) => b.checked).map(([k]) => k);
      const productIds = allProducts.checked ? null : productBoxes.filter(([, b]) => b.checked).map(([id]) => id);
      if (productIds && !productIds.length) throw new ApiError(0, "Choose at least one product, or tick All products.");
      return {
        sections,
        can_send: send.checked,
        can_run_agent: agent.checked,
        product_ids: productIds,
        monthly_credit_limit: limit.value === "" ? null : Number(limit.value),
      };
    };
    return { nodes, value };
  }

  function accessSummary(access, options, role) {
    if (role === "ORGANIZATION_ADMIN") return { sections: "Everything (admin)", sending: "Yes", agent: "Yes", products: "All", limit: "No limit" };
    const a = access || {};
    const names = new Map(options.products.map((p) => [p.id, p.name]));
    return {
      sections: a.sections ? `${a.sections.length} of ${options.sections.length}` : "All",
      sending: a.can_send === false ? "Drafts only" : "Yes",
      agent: role === "MARKETING_USER" && a.can_run_agent ? "Yes" : "No",
      products: a.product_ids ? a.product_ids.map((id) => names.get(id) || "Removed product").join(", ") : "All",
      limit: a.monthly_credit_limit == null ? "No limit" : `${a.monthly_credit_limit} credits`,
    };
  }

  async function viewAccess() {
    if (!isAdmin()) return h("div", { class: "card" }, h("h2", null, "Only organization admins can manage user access"));
    const [data, options] = await Promise.all([get("/team"), get("/team/access-options")]);
    const invite = () => {
      const email = input({ type: "email", required: true, maxlength: 320 });
      const role = select(Object.entries(ROLE_LABELS).map(([value, label]) => ({ value, label })), { value: "MARKETING_USER" });
      const form = accessForm(options, null);
      const limits = h("div", null, form.nodes);
      const sync = () => (limits.hidden = role.value === "ORGANIZATION_ADMIN");
      role.addEventListener("change", sync);
      sync();
      modal("Invite a team member", [field("Email", email), field("Role", role), limits], {
        submitLabel: "Send invitation",
        onSubmit: async () => {
          const access = role.value === "ORGANIZATION_ADMIN" ? null : form.value();
          await post("/team/invites", { email: email.value.trim(), role: role.value, access });
          toast("Invitation sent. They choose their own password from the email.");
          render();
        },
      });
    };
    const edit = (m) => {
      const form = accessForm(options, m.access);
      modal(`Access for ${m.full_name || m.email}`, form.nodes, {
        submitLabel: "Save access",
        onSubmit: async () => {
          await put(`/team/members/${m.user_id}/access`, form.value());
          toast("Access saved. It applies the next time they open a page.");
          render();
        },
      });
    };
    const row = (m) => accessSummary(m.access, options, m.role);
    return h("div", null,
      pageHead("User access", "Invite people and choose what each one can see and do.", [h("button", { class: "btn primary", onclick: invite }, "Invite someone")]),
      h("div", { class: "card" }, h("h2", null, `Members (${data.members.length})`),
        table([
          { label: "Person", render: (m) => h("div", null, h("strong", null, m.full_name || m.email), m.is_you ? " (you)" : "", h("div", { class: "muted small" }, m.email)) },
          { label: "Role", render: (m) => humanize(m.role) },
          { label: "Sections", render: (m) => row(m).sections },
          { label: "Agent", render: (m) => row(m).agent },
          { label: "Sending", render: (m) => row(m).sending },
          { label: "Products", render: (m) => row(m).products },
          { label: "Credit limit", render: (m) => h("div", null, row(m).limit, h("div", { class: "muted small" }, `${m.credits_this_month || 0} used this month`)) },
          { label: "", render: (m) => m.role === "ORGANIZATION_ADMIN" ? h("span", { class: "muted small" }, "Full access") : h("button", { class: "btn small", onclick: () => edit(m) }, "Edit access") },
        ], data.members),
        h("p", { class: "muted small" }, "Change someone's role on the Team page. Admins always have full access, including this page.")),
      data.invites.length
        ? h("div", { class: "card" }, h("h2", null, "Invitations waiting"),
            table([
              { label: "Email", render: (i) => i.email },
              { label: "Role", render: (i) => humanize(i.role) },
              { label: "Access", render: (i) => { const s = accessSummary(i.access, options, i.role); return `${s.sections} sections · sending: ${s.sending} · products: ${s.products} · ${s.limit}`; } },
              { label: "Expires", render: (i) => fmtDate(i.expires_at) },
              { label: "", render: (i) => {
                const b = h("button", { class: "btn small" }, "Cancel");
                b.onclick = () => run(b, async () => { await api("DELETE", orgPath(`/team/invites/${i.id}`)); render(); }, "Invitation cancelled");
                return b;
              } },
            ], data.invites))
        : null,
    );
  }

  function mailboxForm(box, onDone) {
    const v = (x) => (x == null ? "" : String(x));
    const b = box || {};
    const fromName = input({ value: v(b.from_name), maxlength: 120, placeholder: "Your company or your name" });
    const fromEmail = input({ type: "email", value: v(b.from_email), maxlength: 320, required: true, placeholder: "sales@your-company.com" });
    const smtpHost = input({ value: v(b.smtp_host), maxlength: 255, required: true, placeholder: "smtp.your-provider.com" });
    const smtpPort = input({ type: "number", value: v(b.smtp_port || 587), min: 1, max: 65535 });
    const security = (value) => select([{ value: "STARTTLS", label: "STARTTLS (usually 587 / 143)" }, { value: "SSL", label: "SSL/TLS (usually 465 / 993)" }], { value });
    const smtpSecurity = security(b.smtp_security || "STARTTLS");
    const smtpUser = input({ value: v(b.smtp_username), maxlength: 320, placeholder: "Usually the email address" });
    const smtpPass = input({ type: "password", maxlength: 500, autocomplete: "new-password", placeholder: box ? "Saved. Leave empty to keep it" : "" });
    const imapHost = input({ value: v(b.imap_host), maxlength: 255, placeholder: "imap.your-provider.com" });
    const imapPort = input({ type: "number", value: v(b.imap_port || 993), min: 1, max: 65535 });
    const imapSecurity = security(b.imap_security || "SSL");
    const imapUser = input({ value: v(b.imap_username), maxlength: 320, placeholder: "Leave empty to use the sending login" });
    const imapPass = input({ type: "password", maxlength: 500, autocomplete: "new-password", placeholder: "Leave empty to use the sending password" });
    const folder = input({ value: v(b.imap_folder || "INBOX"), maxlength: 120 });
    const limit = input({ type: "number", min: 1, max: 200, value: v(b.daily_limit || 40) });
    const established = h("input", { type: "checkbox" });
    const dkimSelector = input({ value: v(b.dkim_selector), maxlength: 63, placeholder: "Found automatically for Google, Microsoft and Zoho" });
    modal(box ? `Edit ${box.from_email}` : "Add a sending mailbox", [
      h("div", { class: "form-grid" }, field("From name", fromName), field("From email", fromEmail)),
      h("div", { class: "form-grid" }, field("SMTP server", smtpHost), field("Port", smtpPort)),
      h("div", { class: "form-grid" }, field("Security", smtpSecurity), field("Login", smtpUser)),
      field("Password", smtpPass, "For Google Workspace or Microsoft 365, use an app password."),
      h("div", { class: "form-grid" },
        field("Emails per day", limit, "30–50 is safe for cold email from one address."),
        box ? h("span") : h("label", { class: "check" }, established, " This address already sends email every day (skip the warm-up)")),
      h("h3", null, "Reading replies"),
      h("p", { class: "muted small" }, "Recommended: replies and bounces are found automatically, and follow-ups stop when someone answers."),
      h("div", { class: "form-grid" }, field("IMAP server", imapHost), field("Port", imapPort)),
      h("div", { class: "form-grid" }, field("Security", imapSecurity), field("Folder", folder)),
      h("div", { class: "form-grid" }, field("Login", imapUser), field("Password", imapPass)),
      field("DKIM selector (optional)", dkimSelector, "Only if your provider uses a custom one, so the domain check can find your DKIM key."),
    ], {
      submitLabel: box ? "Save changes" : "Add mailbox",
      onSubmit: async () => {
        const body = {
          from_name: fromName.value.trim() || null, from_email: fromEmail.value.trim(),
          smtp_host: smtpHost.value.trim(), smtp_port: Number(smtpPort.value), smtp_security: smtpSecurity.value,
          smtp_username: smtpUser.value.trim() || null, smtp_password: smtpPass.value || null,
          imap_host: imapHost.value.trim() || null, imap_port: imapHost.value.trim() ? Number(imapPort.value) : null,
          imap_security: imapHost.value.trim() ? imapSecurity.value : null,
          imap_username: imapUser.value.trim() || null, imap_password: imapPass.value || null,
          imap_folder: folder.value.trim() || null, daily_limit: Number(limit.value) || 40,
          established: established.checked,
          dkim_selector: dkimSelector.value.trim() || null,
        };
        const saved = box ? await put(`/mailboxes/${box.id}`, body) : await post("/mailboxes", body);
        // Check the domain's records right away; the result shows in the list.
        try { await post(`/mailboxes/${saved.id}/domain-check`, {}); } catch (e) { /* shown as not checked */ }
        toast(box ? "Mailbox saved" : "Mailbox added. Send a test to check it.");
        onDone();
      },
    });
  }

  const HEALTH_STATUS = { pass: ["CONNECTED", "OK"], warn: ["RISKY", "Improve"], fail: ["FAILED", "Missing"], unknown: ["UNKNOWN", "Unknown"] };

  function domainHealthModal(b, onDone) {
    const result = b.domain_health;
    const recheck = h("button", { class: "btn small", type: "button" }, "Check again");
    const body = result
      ? [
          h("p", null, result.score != null ? h("strong", null, `Score ${result.score} / 100`) : null,
            result.provider ? h("span", { class: "muted" }, ` · Sending through ${result.provider}`) : null),
          h("div", { class: "health-list" }, result.checks.map((c) => h("div", { class: "health-row" },
            h("div", { class: "row between" }, h("strong", null, c.label), badge(HEALTH_STATUS[c.status][0], HEALTH_STATUS[c.status][1])),
            h("div", { class: "small muted" }, c.detail),
            c.fix ? h("div", { class: "small health-fix" }, h("span", null, "Fix: "), h("code", null, c.fix)) : null))),
          h("p", { class: "muted small" }, `Checked ${fmtDate(b.domain_checked_at)}. DNS changes can take up to a few hours to show.`),
          recheck,
        ]
      : [h("p", null, "Not checked yet."), recheck];
    const dialog = modal(`Domain health: ${result?.domain || b.from_email.split("@")[1]}`, body, { submitLabel: "Done", onSubmit: async () => {} });
    recheck.onclick = () => run(recheck, async () => {
      await post(`/mailboxes/${b.id}/domain-check`, {});
      dialog.close();
      onDone();
    }, "Domain checked");
  }

  const TEST_WORDS = { OK: "works", LOGIN_FAILED: "login failed (check the login and password)", SERVER_UNREACHABLE: "server not reachable (check server, port and security)", REJECTED: "message rejected", NOT_CONFIGURED: "not set up", FOLDER_NOT_FOUND: "folder not found", PASSWORD_UNREADABLE: "password must be entered again" };

  function dataKeysCard(keys, admin) {
    if (keys.uses_platform_data) {
      return h("div", { class: "card" },
        h("div", { class: "card-head" }, h("h2", null, "Company and email data"), badge("CONNECTED", `Included with ${BRAND.name}`)),
        h("p", { class: "muted" }, "Company facts, people search and email checks use the platform's data access, within your plan's monthly credits."));
    }
    const rows = keys.keys.map((k) => {
      const add = h("button", { class: "btn small", disabled: !admin }, k.configured ? "Replace" : "Add key");
      add.onclick = () => {
        const value = input({ type: "password", required: true, maxlength: 500, autocomplete: "off" });
        modal(`${k.label} API key`, [
          field("API key", value, k.provider === "HUNTER" ? "Hunter → API in your Hunter account. It is checked before saving." : `From your ${k.label} account dashboard.`),
        ], {
          submitLabel: "Save key",
          onSubmit: async () => {
            await put(`/data-keys/${k.provider}`, { api_key: value.value.trim() });
            toast(`${k.label} connected`);
            render();
          },
        });
      };
      const remove = h("button", { class: "btn small danger", disabled: !admin }, "Remove");
      remove.onclick = () => run(remove, async () => {
        if (!confirm(`Remove the ${k.label} key? Lookups with ${k.label} stop.`)) return;
        await api("DELETE", orgPath(`/data-keys/${k.provider}`));
        render();
      }, "Key removed");
      return h("div", { class: "row between key-row" },
        h("div", null, h("strong", null, k.label), h("div", { class: "muted small" },
          k.provider === "HUNTER" ? "Company facts, people search, email finder" : "Email checks (cheaper than Hunter's)"),
          k.last_error ? h("div", { class: "small error-text" }, k.last_error) : null),
        h("div", { class: "row" }, k.configured ? badge("CONNECTED", `…${k.last_four}`) : badge("NOT_CONFIGURED", "Not connected"), add, k.configured ? remove : null));
    });
    return h("div", { class: "card" },
      h("h2", null, "Company and email data"),
      h("p", { class: "muted small" }, "Connect your own accounts; each provider bills you directly. Without a Hunter key the agent uses only free sources (company websites and team pages), so fewer contacts are found."),
      h("div", { class: "key-list" }, rows));
  }

  async function viewMailbox() {
    const [data, keys] = await Promise.all([get("/mailbox"), get("/data-keys")]);
    const admin = currentMembership()?.role === "ORGANIZATION_ADMIN";
    const boxes = data.mailboxes || [];
    const addBtn = h("button", { class: "btn primary", disabled: !admin }, "Add mailbox");
    addBtn.onclick = () => mailboxForm(null, () => render());
    const actions = (b) => {
      const test = h("button", { class: "btn small", disabled: !admin }, "Test");
      test.onclick = () => run(test, async () => {
        const r = await post(`/mailboxes/${b.id}/test`, {});
        toast(`Sending: ${TEST_WORDS[r.sending] || r.sending}${r.reading ? ` · Reading replies: ${TEST_WORDS[r.reading] || r.reading}` : ""}`, r.sending !== "OK" || (r.reading && r.reading !== "OK"));
        render();
      });
      const edit = h("button", { class: "btn small", disabled: !admin }, "Edit");
      edit.onclick = () => mailboxForm(b, () => render());
      const toggle = h("button", { class: "btn small", disabled: !admin }, b.active ? "Pause" : "Resume");
      toggle.onclick = () => run(toggle, async () => { await post(`/mailboxes/${b.id}/${b.active ? "pause" : "resume"}`, {}); render(); }, b.active ? "Paused" : "Resumed");
      const remove = h("button", { class: "btn small danger", disabled: !admin }, "Remove");
      remove.onclick = () => run(remove, async () => {
        if (!confirm(`Remove ${b.from_email}? Follow-ups to people emailed from it will go out from another mailbox.`)) return;
        await api("DELETE", orgPath(`/mailboxes/${b.id}`));
        render();
      }, "Mailbox removed");
      return h("div", { class: "row" }, test, edit, toggle, remove);
    };
    const status = (b) => !b.active
      ? h("div", null, badge("FAILED", "Paused"), b.paused_reason ? h("div", { class: "small muted" }, b.paused_reason) : null)
      : b.verified_at ? badge("CONNECTED", "Working") : b.last_error ? h("div", null, badge("FAILED", "Test failed"), h("div", { class: "small muted" }, b.last_error)) : badge("NOT_CONFIGURED", "Not tested yet");
    const summary = boxes.length
      ? `Today: ${data.sent_today} of ${data.today_capacity} emails sent across ${boxes.filter((b) => b.active).length} active mailbox${boxes.filter((b) => b.active).length === 1 ? "" : "es"}. When all are full, scheduled emails wait for the next working day.`
      : data.uses_platform_mailbox
        ? "This organization sends through the server's mailbox. Add mailboxes to send from your own addresses and share the volume between them."
        : "Add at least one mailbox before sending. Nothing is sent until one is set up.";
    return h("div", null,
      pageHead("Mailboxes and data", "The addresses your emails go out from, and the data sources used to find people.", [addBtn]),
      h("div", { class: "card" },
        h("p", null, summary),
        boxes.length ? table([
          { label: "Mailbox", render: (b) => h("div", null, h("strong", null, b.from_email), h("div", { class: "muted small" }, [b.from_name, b.reply_detection ? "reads replies" : "replies not read"].filter(Boolean).join(" · "))) },
          { label: "Per day", render: (b) => h("div", null, `${b.sent_today ?? 0} / ${b.today_limit}`, b.warming_up ? h("div", { class: "muted small" }, `Warming up to ${b.daily_limit}`) : null) },
          { label: "Status", render: status },
          { label: "Domain", render: (b) => {
              const r = b.domain_health;
              const btn = h("button", { class: "btn small", disabled: !admin }, r ? (r.score != null ? `${r.score} / 100` : "See notes") : "Check");
              btn.onclick = () => (r ? domainHealthModal(b, () => render()) : run(btn, async () => { await post(`/mailboxes/${b.id}/domain-check`, {}); render(); }, "Domain checked"));
              const failing = r ? r.checks.filter((c) => c.status === "fail").map((c) => c.label.split(" ")[0]) : [];
              return h("div", null, btn, failing.length ? h("div", { class: "small error-text" }, `Missing: ${failing.join(", ")}`) : null);
            } },
          { label: "", render: actions },
        ], boxes) : null,
        h("p", { class: "muted small" }, "New addresses start at 10 emails a day and add 5 a day until they reach their limit. A mailbox pauses itself if 8% or more of its recent emails bounce. Follow-ups always go out from the mailbox that sent the first email. The domain score checks the DNS records (SPF, DKIM, DMARC, MX) that Gmail and Outlook look at before trusting your email."),
        !admin ? h("p", { class: "muted small" }, "Only organization admins can change mailboxes and data keys.") : null,
      ),
      dataKeysCard(keys, admin),
    );
  }

  async function viewAdmin() {
    if (!state.me.is_super_admin) return h("div", { class: "card" }, h("p", null, "Only the platform owner can open this page."));
    const [orgs, plans] = await Promise.all([api("GET", "/api/v1/admin/organizations"), api("GET", "/api/v1/admin/plans")]);
    const setStatus = (o, statusValue, label, message) => {
      const b = h("button", { class: `btn small ${statusValue === "ACTIVE" ? "primary" : statusValue === "PENDING" ? "" : "danger"}` }, label);
      b.onclick = () => run(b, async () => {
        if (statusValue !== "ACTIVE" && !confirm(`${label} ${o.name}?`)) return;
        await api("POST", `/api/v1/admin/organizations/${o.id}/status`, { status: statusValue });
        render();
      }, message);
      return b;
    };
    const editPlan = (o) => {
      const plan = select(plans.map((p) => ({ value: p.key, label: `${p.name}${p.credits == null ? " (no limits)" : `: ${p.credits} credits, ${p.ai} AI, ${p.seats} seats`}` })), { value: o.usage.plan });
      const num = (value) => input({ type: "number", min: 0, value: value == null ? "" : String(value), placeholder: "Plan default" });
      const credits = num(o.credit_limit);
      const ai = num(o.ai_limit);
      const seats = num(o.seat_limit);
      const platform = h("input", { type: "checkbox", checked: o.uses_platform_mailbox });
      const platformData = h("input", { type: "checkbox", checked: o.uses_platform_data });
      modal(`Plan: ${o.name}`, [
        field("Plan", plan),
        h("div", { class: "form-grid" }, field("Data credits / month", credits), field("AI actions / month", ai)),
        field("Seats", seats, "Leave a limit empty to use the plan's."),
        h("label", { class: "check" }, platform, " May send through the server's mailbox (only your own organizations)"),
        h("label", { class: "check" }, platformData, " Uses your Hunter/Reoon/ZeroBounce access within its plan (only with the providers' written permission)"),
      ], {
        submitLabel: "Save plan",
        onSubmit: async () => {
          const n = (x) => (x.value === "" ? null : Number(x.value));
          await api("PUT", `/api/v1/admin/organizations/${o.id}/plan`, { plan: plan.value, credit_limit: n(credits), ai_limit: n(ai), seat_limit: n(seats), uses_platform_mailbox: platform.checked, uses_platform_data: platformData.checked });
          toast("Plan saved");
          render();
        },
      });
    };
    const pending = orgs.filter((o) => o.status === "PENDING");
    const columns = [
      { label: "Organization", render: (o) => h("div", null, h("strong", null, o.name), h("div", { class: "muted small" }, [o.website, o.country_code, `since ${fmtDate(o.created_at)}`].filter(Boolean).join(" · ")), o.signup_note ? h("div", { class: "small" }, o.signup_note) : null) },
      { label: "Owner", render: (o) => h("div", null, o.owner_name || "", h("div", { class: "muted small" }, o.owner_email || ""), o.owner_verified ? null : h("div", { class: "small" }, badge("PENDING", "Email not confirmed"))) },
      { label: "Status", render: (o) => badge(o.status === "ACTIVE" ? "ACTIVE" : o.status === "PENDING" ? "PENDING" : "FAILED", humanize(o.status)) },
      { label: "Plan and usage", render: (o) => h("div", { class: "small" }, h("strong", null, o.usage.plan_name), h("div", { class: "muted" }, `Data ${o.usage.credits.used}${o.usage.credits.limit == null ? "" : `/${o.usage.credits.limit}`} · AI ${o.usage.ai.used}${o.usage.ai.limit == null ? "" : `/${o.usage.ai.limit}`} · Seats ${o.usage.seats.used}${o.usage.seats.limit == null ? "" : `/${o.usage.seats.limit}`}`)) },
      { label: "", render: (o) => {
        const edit = h("button", { class: "btn small" }, "Plan");
        edit.onclick = () => editPlan(o);
        const actions = [edit];
        if (o.status === "PENDING") actions.unshift(setStatus(o, "ACTIVE", "Approve", "Approved; the owner has been emailed"), setStatus(o, "REJECTED", "Decline", "Declined"));
        else if (o.status === "ACTIVE") actions.push(setStatus(o, "SUSPENDED", "Suspend", "Suspended"));
        else actions.push(setStatus(o, "ACTIVE", "Reactivate", "Reactivated"));
        return h("div", { class: "row" }, actions);
      } },
    ];
    return h("div", null,
      pageHead("Organizations", "Approve new sign-ups, set plans and watch usage. Billing is handled outside the app."),
      pending.length ? h("div", { class: "card" }, h("h2", null, `Waiting for approval (${pending.length})`), table(columns, pending)) : null,
      h("div", { class: "card" }, h("h2", null, `All organizations (${orgs.length})`), table(columns, orgs)),
    );
  }

  async function viewReplies() {
    const all = await get("/replies");
    const open = all.filter((r) => r.status === "NEW");
    const done = all.filter((r) => r.status !== "NEW").slice(0, 100);
    return h(
      "div",
      null,
      pageHead("Replies", "Prospect replies found by the mailbox scanner. Each one has a suggested answer with two meeting times; review it, send it, and record the outcome."),
      open.length ? open.map(replyCard) : h("div", { class: "card" }, h("div", { class: "empty" }, "No replies waiting. Replies appear here after the mailbox scan (IMAP settings and its cron job).")),
      h(
        "div",
        { class: "card" },
        h("h2", null, `Handled (${done.length})`),
        table(
          [
            { label: "From", render: (r) => h("div", null, h("strong", null, r.contact_name || r.from_email || ""), h("div", { class: "muted small" }, r.company_name || "")) },
            { label: "Intent", render: (r) => REPLY_INTENTS[r.intent] || r.intent },
            { label: "Reply", render: (r) => h("details", null, h("summary", null, r.subject || "(no subject)"), h("div", { class: "email-preview" }, r.body_text || ""), r.answer_body ? h("div", { class: "email-preview" }, h("strong", null, "Our answer: "), r.answer_body) : null) },
            { label: "Status", render: (r) => h("div", null, badge(r.status), r.outcome ? h("div", { class: "muted small" }, r.outcome) : null) },
            { label: "When", render: (r) => fmtDate(r.answered_at || r.received_at) },
            { label: "", render: (r) => (r.outcome ? null : h("button", { class: "btn small", onclick: (e) => run(e.currentTarget, async () => { await post(`/replies/${r.id}/meeting-booked`, {}); refresh(); }, "Meeting recorded in the pipeline") }, "Meeting booked")) },
          ],
          done,
          { empty: "Nothing handled yet." },
        ),
      ),
    );
  }

  function openCostSettings(settings) {
    const currency = input({ value: settings.currency || "USD", maxlength: 3, required: true });
    const num = (value) => input({ type: "number", min: 0, step: "0.0001", value: value ?? "" });
    const credit = num(settings.provider_credit_cost);
    const check = num(settings.email_check_cost);
    const aiIn = num(settings.ai_input_per_million);
    const aiOut = num(settings.ai_output_per_million);
    const search = num(settings.web_search_cost);
    const fixed = num(settings.monthly_fixed_cost);
    modal(
      "Cost settings",
      [
        h("p", { class: "muted small" }, "Your own prices. Leave a field empty if you don't pay for it; usage still shows."),
        field("Currency", currency, "3 letters, e.g. USD, SAR, EGP"),
        h("div", { class: "form-grid" }, field("Hunter: price per credit", credit, "Plan price ÷ credits per month"), field("AI web search: price per search", search)),
        h("div", { class: "form-grid" }, field("Email check (Reoon / ZeroBounce): price per check", check, "Plan price ÷ checks included"), h("div")),
        h("div", { class: "form-grid" }, field("AI: price per 1M input tokens", aiIn), field("AI: price per 1M output tokens", aiOut)),
        field("Monthly fixed costs", fixed, "Subscriptions and hosting, spread over the period"),
      ],
      {
        onSubmit: async () => {
          await put("/costs/settings", {
            currency: currency.value.trim().toUpperCase(),
            provider_credit_cost: numOrNull(credit.value),
            email_check_cost: numOrNull(check.value),
            ai_input_per_million: numOrNull(aiIn.value),
            ai_output_per_million: numOrNull(aiOut.value),
            web_search_cost: numOrNull(search.value),
            monthly_fixed_cost: numOrNull(fixed.value),
          });
          toast("Cost settings saved");
          refresh();
        },
      },
    );
  }

  async function viewCosts() {
    const days = state.costDays || 30;
    const [report, settings] = await Promise.all([get(`/costs/report?days=${days}`), get("/costs/settings")]);
    const money = (value) => (value == null ? "—" : `${report.currency} ${Number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
    const period = select([{ value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" }, { value: "90", label: "Last 90 days" }, { value: "365", label: "Last 12 months" }], { value: String(days) });
    period.addEventListener("change", () => { state.costDays = Number(period.value); refresh(); });
    const f = report.funnel;
    const u = report.unit_costs;
    const tile = (label, value, sub) => h("div", { class: "card" }, h("div", { class: "muted small" }, label), h("h2", null, value), sub ? h("div", { class: "muted small" }, sub) : null);
    return h(
      "div",
      null,
      pageHead("Costs", "Estimated spend per lead, reply and meeting, from recorded usage and your own prices.", [period, h("button", { class: "btn", onclick: () => openCostSettings(settings) }, "Cost settings")]),
      report.prices_missing.length
        ? h("div", { class: "card" }, h("p", { class: "muted" }, `No price set for: ${report.prices_missing.join(", ")}. Those lines count as zero until you add a price in Cost settings.`))
        : null,
      h(
        "div",
        { class: "grid cols-4" },
        tile("Total spend (estimate)", money(report.total_cost), `${days} days`),
        tile("Cost per lead", money(u.per_lead), `${f.leads} people with a verified email`),
        tile("Cost per reply", money(u.per_reply), `${f.replies} conversations replied`),
        tile("Cost per meeting", money(u.per_meeting), `${f.meetings} meetings`),
      ),
      h(
        "div",
        { class: "grid cols-2" },
        h(
          "div",
          { class: "card" },
          h("h2", null, "Funnel"),
          kv([
            ["Companies added", f.companies_added],
            ["Qualified", f.qualified],
            ["Contacts found", f.contacts_found],
            ["Leads (verified email)", f.leads],
            ["Emails sent", `${f.emails_sent} (+${f.follow_ups_sent} follow-ups)`],
            ["Replies", f.replies],
            ["Meetings", f.meetings],
            ["Won", f.won],
            ["Cost per email sent", money(u.per_email_sent)],
            ["Cost per company added", money(u.per_company_added)],
          ]),
        ),
        h(
          "div",
          { class: "card" },
          h("h2", null, "Spend"),
          table(
            [
              { label: "Item", render: (l) => h("div", null, l.label, l.estimated_quantity ? h("div", { class: "muted small" }, `${l.estimated_quantity} counted as 1 credit each (Hunter does not report credits)`) : null) },
              { label: "Usage", render: (l) => `${Number(l.quantity).toLocaleString()} ${l.unit === "1M tokens" ? "tokens" : l.unit + (l.quantity === 1 ? "" : "s")}` },
              { label: "Price", render: (l) => (l.unit_price == null ? (l.priced ? "" : "not set") : `${money(l.unit_price)} / ${l.unit}`) },
              { label: "Cost", render: (l) => money(l.cost) },
            ],
            report.cost_lines,
          ),
          h("p", { class: "muted small" }, `${report.usage.ai_calls} AI calls in this period.`),
        ),
      ),
      h(
        "div",
        { class: "card" },
        h("h2", null, "By product"),
        h("p", { class: "muted small" }, "Where your emails are working. Spend is not split by product."),
        table(
          [
            { label: "Product", render: (p) => p.product_name },
            { label: "Emails sent", render: (p) => p.emails_sent },
            { label: "Replies", render: (p) => p.replies },
            { label: "Reply rate", render: (p) => (p.reply_rate == null ? "—" : `${Math.round(p.reply_rate * 100)}%`) },
            { label: "Meetings", render: (p) => p.meetings },
            { label: "Meeting rate", render: (p) => (p.meeting_rate == null ? "—" : `${Math.round(p.meeting_rate * 100)}%`) },
            { label: "Won", render: (p) => p.won },
          ],
          report.per_product,
          { empty: "No emails sent in this period." },
        ),
      ),
    );
  }

  // ---------------------------------------------------------------------------------------
  // Charts (plain SVG: no chart library, nothing loaded from outside)

  const SVG_NS = "http://www.w3.org/2000/svg";
  function svg(tag, attrs, ...children) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs || {})) if (value !== null && value !== undefined) el.setAttribute(key, String(value));
    for (const child of children.flat(Infinity)) if (child) el.append(child instanceof Node ? child : document.createTextNode(String(child)));
    return el;
  }

  function niceMax(value) {
    if (value <= 4) return 4;
    const step = Math.pow(10, Math.floor(Math.log10(value)));
    const top = [1, 2, 2.5, 5, 10].map((m) => m * step).find((n) => n >= value);
    return top || value;
  }

  function chartTooltip(container) {
    const tip = h("div", { class: "chart-tip", role: "status" });
    container.append(tip);
    return {
      show(x, y, html) {
        clear(tip).append(...html);
        tip.style.display = "block";
        const box = container.getBoundingClientRect();
        const left = Math.min(Math.max(x + 12, 0), box.width - tip.offsetWidth - 4);
        tip.style.left = `${left}px`;
        tip.style.top = `${Math.max(y - tip.offsetHeight - 10, 0)}px`;
      },
      hide() {
        tip.style.display = "none";
      },
    };
  }

  // Weekly lines: one axis (all counts), direct end labels + legend, crosshair tooltip.
  function lineChart(points, series, { height = 260 } = {}) {
    const wrap = h("div", { class: "chart" });
    // Draw at roughly the on-screen width so text stays at its real size on phones too.
    const width = Math.max(340, Math.min(1000, (window.innerWidth || 1000) - (window.innerWidth < 900 ? 40 : 320)));
    const pad = { top: 16, right: 92, bottom: 28, left: 36 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;
    const max = niceMax(Math.max(1, ...points.flatMap((p) => series.map((s) => p[s.key] || 0))));
    const x = (i) => pad.left + (points.length <= 1 ? plotW / 2 : (i * plotW) / (points.length - 1));
    const y = (v) => pad.top + plotH - (v / max) * plotH;
    const ticks = [0, max / 2, max];
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `Weekly ${series.map((s) => s.label.toLowerCase()).join(", ")}` });
    ticks.forEach((t) => {
      root.append(svg("line", { x1: pad.left, x2: pad.left + plotW, y1: y(t), y2: y(t), class: "grid" }));
      root.append(svg("text", { x: pad.left - 8, y: y(t) + 4, "text-anchor": "end", class: "axis" }, String(Math.round(t))));
    });
    const labelEvery = Math.max(1, Math.ceil(points.length / 7));
    points.forEach((p, i) => {
      if (i % labelEvery === 0 || i === points.length - 1)
        root.append(svg("text", { x: x(i), y: height - 8, "text-anchor": "middle", class: "axis" }, new Date(p.week_start).toLocaleDateString(undefined, { day: "numeric", month: "short" })));
    });
    // End labels, nudged apart so they never overlap.
    const ends = series.map((s) => ({ s, y: y(points.at(-1)?.[s.key] || 0) })).sort((a, b) => a.y - b.y);
    for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 14) ends[i].y = ends[i - 1].y + 14;
    series.forEach((s) => {
      const d = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p[s.key] || 0).toFixed(1)}`).join(" ");
      root.append(svg("path", { d, class: "line", style: `stroke: var(${s.color})` }));
      const last = points.length - 1;
      if (last >= 0) root.append(svg("circle", { cx: x(last), cy: y(points[last][s.key] || 0), r: 4, class: "dot", style: `fill: var(${s.color})` }));
    });
    ends.forEach(({ s, y: ly }) => {
      const value = points.at(-1)?.[s.key] || 0;
      root.append(svg("text", { x: pad.left + plotW + 10, y: ly + 4, class: "end-label" }, `${s.label} ${value}`));
    });
    const cross = svg("line", { y1: pad.top, y2: pad.top + plotH, class: "crosshair", visibility: "hidden" });
    root.append(cross);
    const hit = svg("rect", { x: pad.left, y: pad.top, width: plotW, height: plotH, fill: "transparent" });
    root.append(hit);
    wrap.append(root);
    const tip = chartTooltip(wrap);
    const move = (event) => {
      const box = root.getBoundingClientRect();
      const sx = ((event.clientX - box.left) / box.width) * width;
      const i = Math.max(0, Math.min(points.length - 1, Math.round(((sx - pad.left) / plotW) * (points.length - 1))));
      const p = points[i];
      if (!p) return;
      cross.setAttribute("x1", x(i));
      cross.setAttribute("x2", x(i));
      cross.setAttribute("visibility", "visible");
      tip.show((x(i) / width) * box.width, (pad.top / height) * box.height + 40, [
        h("strong", null, `Week of ${new Date(p.week_start).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}`),
        ...series.map((s) => h("div", { class: "tip-row" }, h("span", { class: "key", style: `background: var(${s.color})` }), `${s.label}: ${p[s.key] || 0}`)),
      ]);
    };
    hit.addEventListener("mousemove", move);
    hit.addEventListener("mouseleave", () => {
      cross.setAttribute("visibility", "hidden");
      tip.hide();
    });
    const legend = h(
      "div",
      { class: "legend" },
      series.map((s) => h("span", null, h("span", { class: "key", style: `background: var(${s.color})` }), s.label)),
    );
    return h("div", null, legend, wrap);
  }

  // Horizontal bars for one measure: one colour, value at the bar end, tooltip on hover.
  function barList(rows, { format = (v) => String(v), note = null } = {}) {
    const max = Math.max(1, ...rows.map((r) => r.value));
    const wrap = h("div", { class: "bars chart" });
    const tip = chartTooltip(wrap);
    rows.forEach((r) => {
      const row = h(
        "div",
        { class: "bar-row", tabindex: "0" },
        h("span", { class: "bar-label" }, r.label),
        h("span", { class: "bar-track" }, h("span", { class: "bar", style: `width: ${r.value ? Math.max(2, (r.value / max) * 100) : 0}%` })),
        h("span", { class: "bar-value" }, format(r.value)),
      );
      const show = () => {
        const box = wrap.getBoundingClientRect();
        const rb = row.getBoundingClientRect();
        tip.show(rb.left - box.left + rb.width * 0.4, rb.top - box.top + 4, [h("strong", null, r.label), h("div", null, r.detail || format(r.value))]);
      };
      row.addEventListener("mouseenter", show);
      row.addEventListener("focus", show);
      row.addEventListener("mouseleave", () => tip.hide());
      row.addEventListener("blur", () => tip.hide());
      wrap.append(row);
    });
    return h("div", null, wrap, note ? h("p", { class: "muted small" }, note) : null);
  }

  // ---------------------------------------------------------------------------------------
  // Dashboard (Reports)

  const INTENT_LABELS = { MEETING_REQUEST: "Wants a meeting", INTERESTED: "Interested", QUESTION: "Question", NOT_NOW: "Not now", NOT_INTERESTED: "Not interested", UNSUBSCRIBE: "Unsubscribe", OUT_OF_OFFICE: "Out of office", OTHER: "Other" };

  const HEALTH_LABELS = {
    STALLED: "Stalled in stage",
    SINGLE_THREADED: "Only one contact",
    NO_ACTIVITY_30_DAYS: "No activity in 30 days",
    NO_VALUE: "No deal value",
    NO_NEXT_ACTION: "No next action",
  };

  function pipelineHealthCard(health, money) {
    if (!health) return null;
    const counts = Object.entries(health.issue_counts || {});
    const v = health.velocity;
    return h(
      "div",
      { class: "card" },
      h("h2", null, `Pipeline health (${health.open} open)`),
      h("p", { class: "muted small" }, "Open deals that need attention. Stalled means longer than 1.5× the typical time in that stage (at least 14 days)."),
      counts.length
        ? h("div", { class: "row" }, counts.map(([key, n]) => h("span", { class: "chip" }, `${HEALTH_LABELS[key] || humanize(key)}: ${n}`)))
        : null,
      v
        ? h("p", null, `Velocity: ${money(v.value_per_day)} per day · win rate ${Math.round(v.win_rate * 100)}% · median cycle ${v.median_cycle_days} days`)
        : h("p", { class: "muted small" }, health.note || ""),
      table(
        [
          { label: "Company", render: (r) => r.company || "—" },
          { label: "Stage", render: (r) => humanize(r.stage) },
          { label: "Days in stage", render: (r) => String(r.days_in_stage) },
          { label: "Last activity", render: (r) => (r.last_activity ? fmtDate(r.last_activity) : "—") },
          { label: "Needs", render: (r) => (r.issues.length ? r.issues.map((i) => HEALTH_LABELS[i] || humanize(i)).join(", ") : "Nothing") },
        ],
        health.deals,
        { empty: "No open deals." },
      ),
    );
  }

  async function viewReports() {
    const days = state.reportDays || 90;
    const data = await get(`/dashboard?days=${days}`);
    const period = select(
      [
        { value: "30", label: "Last 30 days" },
        { value: "90", label: "Last 90 days" },
        { value: "180", label: "Last 6 months" },
        { value: "365", label: "Last 12 months" },
      ],
      { value: String(data.period.days), "aria-label": "Period" },
    );
    period.addEventListener("change", () => {
      state.reportDays = Number(period.value);
      refresh();
    });
    const pct = (v) => (v == null ? "—" : `${Math.round(v * 100)}%`);
    const money = (v) => (v == null ? "—" : `${data.currency} ${Number(v).toLocaleString(undefined, { maximumFractionDigits: 2 })}`);
    const delta = (k, fmt, lowerIsBetter = false) => {
      const { value, previous } = data.kpis[k];
      if (value == null || previous == null) return h("div", { class: "delta" }, "No earlier period to compare");
      const diff = value - previous;
      if (Math.abs(diff) < 1e-9) return h("div", { class: "delta" }, "Same as the previous period");
      const better = lowerIsBetter ? diff < 0 : diff > 0;
      return h("div", { class: `delta ${better ? "up" : "down"}` }, `${diff > 0 ? "▲" : "▼"} ${fmt(Math.abs(diff))} vs previous ${data.period.days} days`);
    };
    const tile = (label, value, sub) => h("div", { class: "card stat" }, h("div", { class: "label" }, label), h("div", { class: "value" }, value), sub);
    const k = data.kpis;
    const hasActivity = data.weekly.some((w) => w.emails_sent || w.replies || w.meetings);
    const tableView = (headers, rows) =>
      h("details", { class: "table-view" }, h("summary", null, "Show as table"), table(headers.map(([label, key]) => ({ label, key })), rows));

    return h(
      "div",
      null,
      pageHead("Dashboard", "How outreach is performing: activity, results and where each lead stands.", [period]),
      h(
        "div",
        { class: "grid cols-5 kpis" },
        tile("Emails sent", String(k.emails_sent.value), delta("emails_sent", (v) => String(v))),
        tile("Reply rate", pct(k.reply_rate.value), delta("reply_rate", (v) => `${Math.round(v * 100)} pts`)),
        tile("Meetings", String(k.meetings.value), delta("meetings", (v) => String(v))),
        tile("Open opportunities", String(k.open_opportunities.value), h("div", { class: "delta" }, "Contacted to proposal")),
        tile("Cost per meeting", money(k.cost_per_meeting.value), delta("cost_per_meeting", money, true)),
      ),
      h(
        "div",
        { class: "card" },
        h("div", { class: "card-head" }, h("h2", null, "Weekly activity")),
        hasActivity
          ? lineChart(data.weekly, [
              { key: "emails_sent", label: "Emails sent", color: "--chart-1" },
              { key: "replies", label: "Replies", color: "--chart-2" },
              { key: "meetings", label: "Meetings", color: "--chart-3" },
            ])
          : h("div", { class: "empty" }, "No emails sent in this period yet. Send your first approved email from a company's Campaigns tab."),
        tableView([["Week of", "week_start"], ["Emails sent", "emails_sent"], ["Replies", "replies"], ["Meetings", "meetings"]], data.weekly),
      ),
      h(
        "div",
        { class: "grid cols-2" },
        h(
          "div",
          { class: "card" },
          h("h2", null, "Funnel"),
          h("p", { class: "muted small" }, "From companies added to deals won in this period. Each step counts what happened in the period."),
          barList(data.funnel.map((f) => ({ label: f.label, value: f.value }))),
        ),
        h(
          "div",
          { class: "card" },
          h("h2", null, "Pipeline today"),
          h("p", { class: "muted small" }, "Where every opportunity stands now."),
          barList(data.pipeline.map((p) => ({ label: humanize(p.stage), value: p.count }))),
          h("a", { href: "#/companies", class: "small" }, "Open companies"),
        ),
      ),
      h(
        "div",
        { class: "grid cols-2" },
        h(
          "div",
          { class: "card" },
          h("h2", null, "Results by product"),
          data.per_product.length
            ? barList(
                data.per_product.map((p) => ({
                  label: p.product_name,
                  value: p.reply_rate || 0,
                  detail: `${p.emails_sent} sent, ${p.replies} replies, ${p.meetings} meetings (${pct(p.meeting_rate)} meeting rate)`,
                })),
                { format: pct, note: "Reply rate per product. Hover a bar for emails, replies and meetings." },
              )
            : h("div", { class: "empty" }, "No emails sent in this period."),
        ),
        h(
          "div",
          { class: "card" },
          h("h2", null, "What prospects replied"),
          data.reply_intents.length
            ? barList(data.reply_intents.map((r) => ({ label: INTENT_LABELS[r.intent] || humanize(r.intent), value: r.count })))
            : h("div", { class: "empty" }, "No replies captured yet. Replies appear after the mailbox scan."),
          h("a", { href: "#/replies", class: "small" }, "Open replies"),
        ),
      ),
      pipelineHealthCard(data.pipeline_health, money),
      h(
        "div",
        { class: "card" },
        h("h2", null, "Recent activity"),
        table(
          [
            { label: "When", render: (r) => fmtDate(r.at) },
            { label: "What", render: (r) => ({ EMAIL_SENT: "Email sent", REPLY: "Reply received", MEETING: "Meeting booked" })[r.kind] || humanize(r.kind) },
            { label: "Company", render: (r) => r.company || "—" },
            { label: "Person", render: (r) => r.contact || "—" },
          ],
          data.recent,
          { empty: "Nothing in this period yet." },
        ),
      ),
    );
  }

  async function viewFollowUps() {
    const all = await get("/follow-ups");
    const groups = [
      ["Waiting for your approval", all.filter((f) => f.status === "AWAITING_APPROVAL"), "Due now. Send, edit or skip each one."],
      ["Scheduled", all.filter((f) => f.status === "SCHEDULED").sort((a, b) => String(a.due_at).localeCompare(String(b.due_at))), "Sent automatically when marked auto; otherwise moved to approval when due."],
      ["Recent", all.filter((f) => !["AWAITING_APPROVAL", "SCHEDULED"].includes(f.status)).slice(0, 50), "Sent, skipped and failed follow-ups."],
    ];
    return h(
      "div",
      null,
      pageHead("Follow-ups", "Up to 2 follow-ups per email, in the same thread. Any reply, bounce or unsubscribe stops the sequence."),
      groups.map(([title, items, hint]) =>
        h("div", { class: "card" }, h("div", { class: "card-head" }, h("h2", null, `${title} (${items.length})`)), h("p", { class: "muted small" }, hint), followUpTable(items, refresh)),
      ),
    );
  }

  const STAGES = ["CONTACTED", "RESPONDED", "MEETING", "PROPOSAL", "WON", "LOST"];

  // ---------------------------------------------------------------------------------------
  // Playbook: lead score with evidence, website signals, outreach sequence (drafts only)

  const CHANNEL_LABELS = {
    EMAIL: "Email (first touch)",
    EMAIL_FOLLOW_UP: "Email follow-up",
    EMAIL_BREAKUP: "Email (last note)",
    LINKEDIN_CONNECT: "LinkedIn connection",
    LINKEDIN_MESSAGE: "LinkedIn message",
    WHATSAPP: "WhatsApp",
    CALL: "Call",
  };

  function evidenceList(items) {
    const rows = (items || []).filter((e) => e && (e.label || e.url));
    if (!rows.length) return null;
    return h("ul", { class: "evidence" }, rows.map((e) => h("li", { class: "small" },
      e.label ? h("span", null, e.label, " ") : null,
      e.url ? h("a", { href: e.url, target: "_blank", rel: "noopener noreferrer" }, "source") : null)));
  }

  async function companyPlaybook(ctx) {
    const { base, productList } = ctx;
    const picker = productSelect(productList);
    if (picker.empty) return h("div", { class: "card" }, h("div", { class: "empty" }, "Add an active product first."));
    const out = h("div");
    const contactPick = h("select");

    const load = async () => {
      clear(out);
      const pid = picker.el.value;
      let score;
      try {
        score = await get(`${base}/playbook?product_id=${encodeURIComponent(pid)}`);
      } catch (error) {
        append(out, h("div", { class: "card" }, h("div", { class: "empty" }, error.message)));
        return;
      }
      const steps = await get(`${base}/sequence?product_id=${encodeURIComponent(pid)}`);
      append(out, [scoreCard(score), signalsCard(score, pid), sequenceCard(score, steps, pid)]);
    };

    const scoreCard = (score) =>
      h("div", { class: "card" },
        h("div", { class: "row spread" },
          h("h2", null, `Lead score: ${score.score}/100, tier `, badge(score.tier)),
          h("span", { class: "muted small" }, `${score.playbook}${score.playbook_status !== "active" ? " · draft playbook — confirm product scope" : ""}`)),
        h("p", null, h("strong", null, "Next action: "), score.action),
        score.disqualified ? h("p", { class: "error" }, score.disqualified) : null,
        score.segment ? h("p", { class: "muted small" }, `Segment: ${score.segment.label}`) : null,
        table(
          [
            { label: "Part", render: (p) => h("strong", null, p.part) },
            { label: "Points", render: (p) => `${p.points} / ${p.max}` },
            { label: "Criteria and evidence", render: (p) => h("div", null, p.criteria.map((c) => h("div", { class: "criterion" },
                h("span", null, `${c.name}: `), badge(c.result), h("span", { class: "muted small" }, ` ${c.points}/${c.max}${c.note ? " · " + c.note : ""}`),
                evidenceList(c.evidence)))) },
          ],
          score.parts,
        ),
        score.gaps.length ? h("div", null, h("h3", null, "Gaps to close"), h("ul", null, score.gaps.map((g) => h("li", null, g)))) : null,
      );

    const signalsCard = (score, pid) => {
      const refreshBtn = h("button", { class: "btn small primary" }, "Check website for signals");
      refreshBtn.onclick = () => run(refreshBtn, async () => {
        const res = await post(`${base}/playbook/signals?product_id=${encodeURIComponent(pid)}`, {});
        toast(`Read ${res.pages_read.length} page(s); ${res.signals.length} signal(s) on record`);
        await load();
      });
      return h("div", { class: "card" },
        h("div", { class: "row spread" }, h("h2", null, "Buying signals"), refreshBtn),
        h("p", { class: "muted small" }, "Read from the company's own website (home, careers, news, about). Each signal keeps the page and the exact sentence; stale ones (only older years) do not count."),
        table(
          [
            { label: "Signal", render: (s) => s.label },
            { label: "Quote", render: (s) => h("span", { class: "quote" }, s.quote) },
            { label: "Source", render: (s) => (s.source_url ? h("a", { href: s.source_url, target: "_blank", rel: "noopener noreferrer" }, "open page") : "—") },
            { label: "", render: (s) => (s.stale ? badge("STALE") : badge("FRESH")) },
          ],
          score.signals,
          { empty: "No signals on record yet. Check the website, or wait for news." },
        ));
    };

    const sequenceCard = (score, steps, pid) => {
      clear(contactPick);
      score.contacts.forEach((c) => contactPick.append(h("option", { value: c.id }, `${c.name || "—"} — ${c.title || ""}${c.committee_role ? ` (${humanize(c.committee_role)})` : ""}`)));
      const planBtn = h("button", { class: "btn small primary" }, "Plan sequence");
      planBtn.onclick = () => run(planBtn, async () => {
        if (!contactPick.value) throw new Error("Find decision makers first (Decision makers tab).");
        await post(`${base}/sequence`, { product_id: pid, contact_id: contactPick.value });
        await load();
      }, "Sequence drafted — nothing is sent automatically");
      const consentBtn = h("button", { class: "btn small" }, "Record consent");
      consentBtn.onclick = () => recordConsent(contactPick.value);
      const briefBtn = h("button", { class: "btn small" }, "Discovery-call brief");
      briefBtn.onclick = () => run(briefBtn, async () => showBrief(await get(`${base}/discovery-brief?product_id=${encodeURIComponent(pid)}`)));
      const shown = steps.filter((s) => !contactPick.value || s.contact_id === contactPick.value);
      contactPick.onchange = () => load();
      return h("div", { class: "card" },
        h("div", { class: "row spread" }, h("h2", null, "Outreach sequence"), h("div", { class: "row" }, briefBtn, consentBtn, planBtn)),
        h("div", { class: "field" }, h("span", null, "Person"), contactPick),
        h("p", { class: "muted small" }, "Steps are drafts. You send LinkedIn, WhatsApp and calls yourself; the first email goes through the Campaigns tab. In Saudi Arabia and Egypt, email and call steps stay blocked until consent is recorded (PDPL)."),
        table(
          [
            { label: "#", render: (s) => s.step },
            { label: "When", render: (s) => h("div", null, fmtDate(s.planned_for), h("div", { class: "muted small" }, s.calendar_note || "")) },
            { label: "Channel", render: (s) => CHANNEL_LABELS[s.channel] || s.channel },
            { label: "Draft", render: (s) => h("div", null,
                h("div", { class: "muted small" }, s.purpose),
                s.subject ? h("strong", null, s.subject) : null,
                h("pre", { class: "draft", dir: s.language === "ar" ? "rtl" : "auto" }, s.body),
                s.blocked_reason ? h("div", { class: "error small" }, s.blocked_reason) : null,
                h("div", { class: "muted small" }, s.draft_source === "AI" ? `AI draft (${s.prompt_ref})` : s.draft_source === "TEMPLATE" ? "Template draft" : "")) },
            { label: "Status", render: (s) => badge(s.status) },
            { label: "", render: (s) => stepActions(s) },
          ],
          shown,
          { empty: "No sequence yet. Pick a person and press Plan sequence." },
        ));
    };

    const stepActions = (step) => {
      if (["DONE", "SKIPPED"].includes(step.status)) return null;
      const act = (action, label) => {
        const b = h("button", { class: `btn small${action === "approve" ? " primary" : ""}` }, label);
        b.onclick = () => run(b, async () => { await post(`${base}/sequence/${step.id}/decision`, { action }); await load(); });
        return b;
      };
      const copy = h("button", { class: "btn small" }, "Copy");
      copy.onclick = () => navigator.clipboard?.writeText(step.subject ? `${step.subject}\n\n${step.body}` : step.body).then(() => toast("Copied"));
      if (step.status === "BLOCKED") return h("div", { class: "row" }, act("skip", "Skip"));
      return h("div", { class: "row" }, copy, step.status === "DRAFT" ? act("approve", "Approve") : act("done", "Mark sent"), act("skip", "Skip"));
    };

    const recordConsent = (contactId) => {
      if (!contactId) return toast("Pick a person first", true);
      const channel = select([{ value: "EMAIL", label: "Email" }, { value: "WHATSAPP", label: "WhatsApp" }, { value: "ANY", label: "Any channel (email, WhatsApp, calls)" }]);
      const basis = select([{ value: "CONSENT", label: "The person agreed" }, { value: "EXISTING_RELATIONSHIP", label: "Existing customer or partner" }, { value: "LEGAL_REVIEWED", label: "Other basis confirmed by counsel" }]);
      const source = input({ required: true, maxlength: 500, placeholder: "How and where, e.g. \"Replied yes on LinkedIn\"" });
      const when = input({ type: "date" });
      modal("Record consent", [field("Channel", channel), field("Basis", basis), field("How and where", source), field("Date given", when)], {
        submitLabel: "Record",
        onSubmit: async () => {
          await post(`${base}/consents`, { contact_id: contactId, channel: channel.value, basis: basis.value, source: source.value.trim(), obtained_on: when.value || null });
          toast("Consent recorded; matching steps are unblocked");
          await load();
        },
      });
    };

    const showBrief = (brief) => {
      const b = brief.brief || {};
      const list = (title, items) => (items && items.length ? [h("h3", null, title), h("ul", null, items.map((i) => h("li", null, typeof i === "string" ? i : (i.text ? `${i.text} — ${i.source}` : `${humanize(i.role || "")}: ${(i.people || []).join(", ")}`))))] : null);
      modal(`Discovery brief — ${brief.company}`, [
        h("p", { class: "muted small" }, `${brief.product} · score ${brief.score}/100 · tier ${brief.tier} · ${brief.draft_source === "AI" ? brief.prompt_ref : "template"}`),
        list("What we already know", b.researched_context),
        list("Why now (hypotheses to test)", b.why_now_hypotheses),
        list("Questions, in call order", b.questions),
        list("Stakeholders", b.stakeholders),
        b.upfront_contract ? [h("h3", null, "Opening"), h("p", null, b.upfront_contract)] : null,
        list("Confirm on the call", b.risks),
      ], { submitLabel: "Close", onSubmit: async () => {} });
    };

    const contentBtn = h("button", { class: "btn small" }, "Draft LinkedIn post");
    contentBtn.onclick = () => run(contentBtn, async () => {
      const res = await post(`/products/${picker.el.value}/linkedin-post`, { language: "en" });
      const p = res.post || {};
      modal("LinkedIn post draft", [
        h("p", { class: "muted small" }, `Edit and post it yourself. ${res.prompt_ref}`),
        h("h3", null, "Hook options"), h("ul", null, (p.hooks || []).map((x) => h("li", null, x))),
        h("pre", { class: "draft" }, p.body || ""),
        p.first_comment ? h("p", null, h("strong", null, "First comment: "), p.first_comment) : null,
        h("p", { class: "muted small" }, (p.hashtags || []).join(" ")),
      ], { submitLabel: "Close", onSubmit: async () => {} });
    });
    const llmsBtn = h("a", { class: "btn small", href: "#", onclick: async (e) => {
      e.preventDefault();
      const text = await get("/llms.txt").catch((error) => { toast(error.message, true); return null; });
      if (text) modal("llms.txt for your website", [h("p", { class: "muted small" }, "Built from your products' own descriptions. Review, then publish it at your website's /llms.txt."), h("pre", { class: "draft" }, text)], { submitLabel: "Close", onSubmit: async () => {} });
    } }, "Website llms.txt");
    picker.el.onchange = () => load();
    await load();
    return h("div", null,
      h("div", { class: "card row spread" }, h("div", { class: "field" }, h("span", null, "Product"), picker.el), h("div", { class: "row" }, contentBtn, llmsBtn)),
      out);
  }

  async function companyPipeline(ctx) {
    const { base } = ctx;
    const opportunities = await get(`${base}/opportunities`);
    const move = (opp) => {
      const stage = select(STAGES.filter((s) => s !== opp.stage), {});
      const note = h("textarea", { maxlength: 2000 });
      modal(`Move opportunity from ${opp.stage}`, [field("New stage", stage), field("Note", note)], {
        submitLabel: "Move",
        onSubmit: async () => {
          await post(`${base}/opportunities/${opp.id}/stage`, { stage: stage.value, note: note.value.trim() || null });
          toast("Stage updated");
          refresh();
        },
      });
    };
    const edit = (opp) => {
      const value = input({ type: "number", min: 0, step: "any", value: opp.estimated_value ?? "" });
      const currency = input({ maxlength: 3, value: opp.currency || "SAR" });
      const next = input({ maxlength: 500, value: opp.next_action || "" });
      modal("Edit opportunity", [h("div", { class: "form-grid" }, field("Estimated value", value), field("Currency", currency)), field("Next action", next)], {
        onSubmit: async () => {
          await patch(`${base}/opportunities/${opp.id}`, {
            estimated_value: numOrNull(value.value),
            currency: currency.value.trim().toUpperCase() || null,
            next_action: next.value.trim() || null,
          });
          toast("Opportunity saved");
          refresh();
        },
      });
    };
    return h(
      "div",
      { class: "card" },
      h("h2", null, "Opportunities"),
      h("p", { class: "muted small" }, "Opportunities start from a sent email. Stages move forward: contacted → responded → meeting → proposal → won/lost."),
      table(
        [
          { label: "Stage", render: (o) => badge(o.stage) },
          { label: "Value", render: (o) => (o.estimated_value != null ? `${fmtValue(o.estimated_value)} ${o.currency || ""}` : "—") },
          { label: "Next action", render: (o) => fmtValue(o.next_action) },
          { label: "Created", render: (o) => fmtDate(o.created_at) },
          { label: "Updated", render: (o) => fmtDate(o.updated_at) },
          {
            label: "",
            render: (o) =>
              h(
                "div",
                { class: "row" },
                ["WON", "LOST"].includes(o.stage) ? null : h("button", { class: "btn small primary", onclick: () => move(o) }, "Move stage"),
                h("button", { class: "btn small", onclick: () => edit(o) }, "Edit"),
              ),
          },
        ],
        opportunities,
        { empty: "No opportunities yet. Send an approved email, then track it as an opportunity." },
      ),
    );
  }

  // ---------------------------------------------------------------------------------------
  // Insights & suppressions

  // ---------------------------------------------------------------------------------------
  // Automation: company discovery and scheduled workflows

  const CADENCES = [
    { value: "360", label: "Every 6 hours" },
    { value: "1440", label: "Daily" },
    { value: "4320", label: "Every 3 days" },
    { value: "10080", label: "Weekly" },
  ];
  const HEADCOUNTS = ["1-10", "11-50", "51-200", "201-500", "501-1000", "1001-5000", "5001-10000", "10001+"];
  const DISCOVERY_ERRORS = {
    DISCOVERY_PROVIDER_NOT_CONFIGURED: "The search source is not configured (HUNTER_API_KEY, or the AI provider's API key).",
    DISCOVERY_NO_DISCOVER_ACCESS: "Your Hunter plan does not include Discover.",
    DISCOVERY_RATE_LIMITED: "The search provider's rate limit was reached; it will retry on the next run.",
    DISCOVERY_AUTHENTICATION_ERROR: "The search provider rejected the API key.",
    DISCOVERY_INVALID_FILTER: "Hunter rejected one of the filters. Edit the rule.",
    DISCOVERY_RUN_AS_PERMISSION_DENIED: "The rule's owner no longer has permission to run it.",
    DISCOVERY_DAILY_LIMIT: "Today's AI search limit is used up; the rule runs again tomorrow.",
    DISCOVERY_UNKNOWN_SOURCE: "This rule's search source is no longer available. Edit the rule.",
    DISCOVERY_INSUFFICIENT_BALANCE: "The AI provider account has no balance left.",
    DISCOVERY_MALFORMED_RESPONSE: "The AI search returned an unusable answer; it will retry on the next run.",
    DISCOVERY_INCOMPLETE_RESPONSE: "The AI search did not finish; it will retry on the next run.",
    DISCOVERY_SEARCH_UNAVAILABLE: "DeepSeek search is unavailable right now; it will retry on the next run.",
    DISCOVERY_NETWORK_ERROR: "The search provider could not be reached; it will retry on the next run.",
    DISCOVERY_PROVIDER_UNAVAILABLE: "The search provider is temporarily unavailable; it will retry on the next run.",
  };
  const AI_SOURCE = "AI_WEB_SEARCH";

  const cadenceLabel = (minutes) =>
    CADENCES.find((c) => Number(c.value) === Number(minutes))?.label || `Every ${Math.round(minutes / 60)} h`;

  function criteriaSummary(c) {
    if (c.query) return `“${c.query}”`;
    const parts = [];
    if (c.countries?.length) parts.push(c.countries.join(", "));
    if (c.industries?.length) parts.push(c.industries.join(", "));
    if (c.keywords?.length) parts.push(`keywords: ${c.keywords.join(", ")}`);
    if (c.headcounts?.length) {
      const low = c.headcounts[0].split(/[-+]/)[0];
      const last = c.headcounts[c.headcounts.length - 1];
      const high = last.endsWith("+") ? "+" : `–${last.split("-")[1]}`;
      parts.push(`${low}${high} staff`);
    }
    return parts.join(" · ") || "—";
  }

  function criteriaForm(initial = {}) {
    const query = input({ maxlength: 500, value: initial.query || "", placeholder: "Optional: describe the companies in plain English, e.g. Container terminal operators in the GCC" });
    const countries = input({ value: (initial.countries || []).join(", "), placeholder: "SA, AE, QA" });
    const keywords = input({ value: (initial.keywords || []).join(", "), placeholder: "logistics, ports, shipping" });
    const industries = input({ value: (initial.industries || []).join(", "), placeholder: "Optional: Hunter industry names, e.g. Transportation, Logistics, Supply Chain and Storage" });
    const boxes = HEADCOUNTS.map((value) => {
      const box = h("input", { type: "checkbox", value, checked: (initial.headcounts || []).includes(value) });
      return { value, box, label: h("label", { class: "row small" }, box, value) };
    });
    const node = h(
      "div",
      null,
      field("Describe the companies (optional)", query, "If filled, this description is used instead of the filters below."),
      h("div", { class: "form-grid" }, field("Countries", countries, "2-letter codes, comma separated"), field("Keywords", keywords, "Comma separated; companies matching any keyword")),
      field("Industries (optional)", industries, "Must match Hunter's industry names; unrecognised names are searched as keywords."),
      h("div", { class: "field" }, h("span", { class: "small muted" }, "Company size (employees)"), h("div", { class: "row" }, boxes.map((b) => b.label))),
    );
    return {
      node,
      value: () => ({
        query: query.value.trim() || null,
        countries: csv(countries.value).map((c) => c.toUpperCase()),
        keywords: csv(keywords.value),
        industries: csv(industries.value),
        headcounts: boxes.filter((b) => b.box.checked).map((b) => b.value),
      }),
    };
  }

  function openRuleForm(productList, productId, criteria, onSaved, sourceName = "Hunter Discover") {
    const source = criteria.provider_key || "HUNTER";
    const product = select(productList.map((p) => ({ value: p.id, label: p.name })), { value: productId });
    const name = input({ maxlength: 200, value: `${productList.find((p) => p.id === productId)?.name || "Product"} discovery` });
    const form = criteriaForm(criteria);
    const cadence = select(CADENCES, { value: "1440" });
    const maxNew = input({ type: "number", min: 1, max: 100, value: 20 });
    const workflow = h("input", { type: "checkbox", checked: true });
    const credits = h("input", { type: "checkbox" });
    modal(
      "Automatic company discovery",
      [
        h(
          "p",
          { class: "muted small" },
          source === AI_SOURCE
            ? `On each run, ${BRAND.name} asks ${sourceName} to research the web (each run counts toward today's AI search limit), keeps only companies backed by a page the search actually read, adds up to the limit of companies you don't have yet, marks them “discovered”, and optionally runs research → fit → qualification on each. Nothing is ever emailed without your approval.`
            : `On each run, ${BRAND.name} searches Hunter Discover (free, no credits), adds up to the limit of companies you don't have yet, marks them “discovered”, and optionally runs research → fit → qualification on each. Nothing is ever emailed without your approval.`,
        ),
        h("p", { class: "small" }, h("strong", null, "Search with: "), sourceName),
        h("div", { class: "form-grid" }, field("Rule name", name), field("Product", product)),
        form.node,
        h("div", { class: "form-grid" }, field("How often", cadence), field("New companies per run (max)", maxNew)),
        h("label", { class: "check" }, workflow, "Run research, fit and qualification on each new company"),
        h("label", { class: "check" }, credits, "Also find contacts via Hunter for qualified companies (uses Hunter credits)"),
      ],
      {
        submitLabel: "Create rule",
        onSubmit: async () => {
          await post("/company-discovery/policies", {
            name: name.value.trim() || null,
            product_id: product.value,
            provider_key: source,
            ...form.value(),
            cadence_minutes: Number(cadence.value),
            max_new_per_run: Number(maxNew.value) || 20,
            run_workflow: workflow.checked,
            allow_provider_credits: credits.checked,
            enabled: true,
          });
          toast("Discovery rule created. It runs on the next scheduled check.");
          onSaved();
        },
      },
    );
  }

  async function showRuns(rule) {
    const runs = await get(`/company-discovery/policies/${rule.id}/runs`);
    modal(`Runs: ${rule.name}`, [
      table(
        [
          { label: "Started", render: (r) => fmtDate(r.started_at) },
          { label: "Status", render: (r) => badge(r.status) },
          { label: "Found", key: "candidates_found" },
          { label: "Added", key: "companies_added" },
          { label: "Already had", key: "already_known" },
          { label: "Workflows ok / stopped", render: (r) => `${r.workflows_completed} / ${r.workflows_failed}` },
          { label: "Notes", render: (r) => (r.error_code ? DISCOVERY_ERRORS[r.error_code] || r.error_code : (r.notes || []).join(" ")) || "—" },
        ],
        runs,
        { empty: "No runs yet." },
      ),
    ]);
  }

  // ---------------------------------------------------------------------------------------
  // Campaign agent: instruction -> discovered, researched companies -> drafts for approval

  const AGENT_ITEM_LABELS = {
    QUEUED: "Waiting",
    RESEARCHED: "Researched",
    DRAFT_READY: "Needs your approval",
    APPROVED: "Approved, scheduled",
    SENT: "Sent",
    REJECTED: "Rejected",
    SKIPPED: "Skipped",
  };
  const AGENT_RUN_LABELS = {
    RUNNING: "Working",
    WAITING_APPROVAL: "Waiting for your approval",
    COMPLETED: "Done",
    FAILED: "Stopped",
    CANCELLED: "Cancelled",
  };

  const shortText = (text, max) => {
    const clean = String(text || "").replace(/\s+/g, " ").trim();
    return clean.length > max ? clean.slice(0, max - 1) + "…" : clean;
  };

  const VARIANT_SHORT = { V1: "V1 · your usual style", V2: "V2 · their news + free sample", V3: "V3 · customer result + call", V4: "V4 · 1-2-3 reply menu" };

  function variantResultsCard() {
    const box = h("div", { class: "card" }, h("h2", null, "Which email style works"), h("p", { class: "muted small" }, "Loading…"));
    soft(get("/agent/variant-results"), []).then((rows) => {
      clear(box);
      box.append(h("h2", null, "Which email style works"));
      if (!rows.length) {
        box.append(h("p", { class: "muted small" }, "Results appear here once emails from runs with style testing have been sent. Counted: positive replies (interested, asked a question, asked to meet) and meetings booked, not opens."));
        return;
      }
      rows.forEach((p) => {
        box.append(
          h("h3", null, p.product_name || "Product"),
          table([
            { label: "Style", render: (v) => h("span", { title: v.label }, VARIANT_SHORT[v.variant] || v.variant) },
            { label: "Sent", render: (v) => String(v.sent) },
            { label: "Positive replies", render: (v) => `${v.positives}${v.positive_rate != null ? ` (${v.positive_rate}%)` : ""}` },
            { label: "Meetings", render: (v) => String(v.meetings) },
          ], p.variants),
          h("p", { class: p.verdict.status === "WINNER" ? "small" : "muted small" }, p.verdict.text));
      });
    });
    return box;
  }

  // ---------------------------------------------------------------------------------------
  // Marketing employee: a named AI colleague working a daily shift on top of the campaign agent.

  const EMPLOYEE_STATES = {
    working: ["Working", "info"],
    waiting_for_you: ["Waiting for you", "warn"],
    idle: ["At work", "good"],
    off: ["Off work", ""],
  };
  const WEEKDAYS = [[7, "Sun"], [1, "Mon"], [2, "Tue"], [3, "Wed"], [4, "Thu"], [5, "Fri"], [6, "Sat"]];

  async function viewEmployee() {
    const [data, productList] = await Promise.all([get("/employee"), products(true)]);
    const active = productList.filter((p) => p.status === "ACTIVE");
    if (!data.employee) return employeeHire(active);
    const e = data.employee;
    const st = data.status;
    const [stateLabel, stateTone] = EMPLOYEE_STATES[st.state] || [st.state, ""];

    // --- status and what waits for you
    const shiftBtn = h("button", { class: "btn" }, "Start today's shift now");
    shiftBtn.onclick = () => run(shiftBtn, async () => {
      const r = await post("/employee/shift?force=true", {});
      if (r.result.status === "skipped") throw new Error(EMPLOYEE_SKIPS[r.result.reason] || r.result.reason);
      render();
    }, "Shift started");
    const n = st.needs_you;
    const waiting = [
      n.drafts ? h("a", { href: st.run_id ? `#/agent/${st.run_id}` : "#/agent" }, `${n.drafts} draft${n.drafts === 1 ? "" : "s"} to approve`) : null,
      n.replies ? h("a", { href: "#/replies" }, `${n.replies} repl${n.replies === 1 ? "y" : "ies"} to answer`) : null,
      n.follow_ups ? h("a", { href: "#/follow-ups" }, `${n.follow_ups} follow-up${n.follow_ups === 1 ? "" : "s"} to approve`) : null,
    ].filter(Boolean);

    // --- chat
    const log = h("div", { class: "emp-chat-log" });
    const drawMessages = (messages) => {
      clear(log);
      if (!messages.length) log.append(h("p", { class: "muted small" }, `Ask ${e.name} how things are going, say "Contact 5 companies for <product>", or "Remember: <rule>".`));
      for (const m of messages) log.append(h("div", { class: `emp-msg ${m.role === "user" ? "me" : "them"}` }, h("span", { class: "who" }, m.role === "user" ? (m.asker || "You") : e.name), h("p", null, m.text)));
      log.scrollTop = log.scrollHeight;
    };
    drawMessages(data.messages);
    const box = h("textarea", { rows: 2, maxlength: 2000, placeholder: `Message ${e.name}…` });
    const sendBtn = h("button", { class: "btn primary" }, "Send");
    sendBtn.onclick = () => run(sendBtn, async () => {
      if (!box.value.trim()) throw new Error("Write a message first.");
      const answer = await post("/employee/chat", { message: box.value.trim() });
      box.value = "";
      const fresh = await get("/employee");
      drawMessages(fresh.messages);
      const started = answer.actions.find((a) => a.type === "campaign_started");
      if (started) toast("Research started. Drafts will wait for your approval in the campaign agent.");
      if (answer.actions.some((x) => x.type === "lesson_added")) render();
    });
    box.onkeydown = (ev) => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); sendBtn.click(); } };

    // --- lessons
    const lessonInput = input({ maxlength: 300, placeholder: "For example: keep emails under 120 words" });
    const addLesson = h("button", { class: "btn" }, "Add rule");
    addLesson.onclick = () => run(addLesson, async () => {
      if (!lessonInput.value.trim()) throw new Error("Write the rule first.");
      await post("/employee/lessons", { text: lessonInput.value.trim() });
      render();
    }, "Rule added");
    const lessons = e.lessons.length
      ? h("ol", { class: "emp-lessons" }, e.lessons.map((l, i) => {
          const remove = h("button", { class: "btn small" }, "Remove");
          remove.onclick = () => run(remove, async () => { await api("DELETE", orgPath(`/employee/lessons/${i}`)); render(); });
          return h("li", null, h("span", null, l.text), h("span", { class: "muted small" }, ` · ${LESSON_SOURCES[l.source] || l.source}`), " ", remove);
        }))
      : h("p", { class: "muted small" }, "No rules yet. When you reject a draft with a note, the note becomes a rule here.");

    // --- reports
    const reports = data.reports.length
      ? data.reports.map((r, i) => h("div", { class: "emp-report" },
          h("h3", null, i === 0 ? `Latest report · ${r.date}` : r.date),
          h("ul", null, r.summary.map((line) => h("li", null, line))),
          h("p", { class: "small" }, h("strong", null, "Plan: "), r.plan.join(" ")),
          r.agent_run_id ? h("a", { href: `#/agent/${r.agent_run_id}`, class: "small" }, "Open this shift's run") : null))
      : [h("p", { class: "muted small" }, "The first report appears after the first shift.")];

    return h("div", null,
      pageHead(`${e.name} · ${e.title}`, "Works a daily shift: researches companies and drafts emails for your approval, writes a report, and learns from your review notes. Nothing is sent without your approval.", [shiftBtn]),
      h("div", { class: "card emp-status" },
        h("div", { class: "row" }, h("span", { class: `badge ${stateTone}` }, stateLabel), h("strong", null, st.activity.split(" · waiting for you")[0])),
        waiting.length ? h("p", null, "Waiting for you: ", ...waiting.flatMap((a, i) => (i ? [" · ", a] : [a]))) : h("p", { class: "muted small" }, "Nothing is waiting for you."),
      ),
      h("div", { class: "grid cols-2" },
        h("div", { class: "card" }, h("h2", null, `Chat with ${e.name}`), log, box, h("div", { class: "row" }, sendBtn)),
        h("div", { class: "card" }, h("h2", null, "Reports"), ...reports),
      ),
      h("div", { class: "card" }, h("h2", null, "What I've learned from your reviews"), h("p", { class: "muted small" }, "New drafts follow these as style rules. They never add facts to an email."), lessons, h("div", { class: "row" }, lessonInput, addLesson)),
      employeeSettings(e, active),
      employeeOffice(e),
    );
  }

  const EMPLOYEE_SKIPS = {
    OFF: "Your marketing employee is switched off. Turn it on in the settings below.",
    ALREADY_DONE_TODAY: "Today's shift has already started. Open the latest report to see it.",
    NO_PRODUCTS: "Choose at least one active product in the settings below.",
  };
  const LESSON_SOURCES = { review: "from a review note", chat: "told in chat", manual: "added here" };

  function employeeHire(active) {
    const name = input({ maxlength: 80, value: "Nadia" });
    const picks = active.map((p) => [p.id, h("input", { type: "checkbox", checked: true })]);
    const hire = h("button", { class: "btn primary" }, "Hire");
    hire.onclick = () => run(hire, async () => {
      await put("/employee", { name: name.value.trim(), product_ids: picks.filter(([, b]) => b.checked).map(([id]) => id) });
      render();
    }, "Hired");
    return h("div", null,
      pageHead("Marketing employee", "A named AI colleague who works a daily shift for you: each working morning it researches companies for your products and drafts one email each, writes a short report, and learns from your review notes. Every email waits for your approval."),
      h("div", { class: "card" },
        field("Name", name, "Shown in ReachFits and, if you connect it, on its office door in Unifyri Office."),
        h("div", { class: "field" }, h("span", null, "Products it works on (one per day, in turn)"),
          active.length ? h("div", { class: "row wrap" }, picks.map(([id, box]) => h("label", { class: "check" }, box, " ", active.find((p) => p.id === id).name))) : h("p", { class: "muted small" }, "Add an active product first.")),
        h("p", { class: "muted small" }, "It starts with 5 companies a day, free sources only (no paid credits), Sunday to Thursday at 08:00 Riyadh time. You can change all of this after hiring."),
        h("div", { class: "row" }, hire),
      ),
    );
  }

  function employeeSettings(e, active) {
    const name = input({ maxlength: 80, value: e.name });
    const title = input({ maxlength: 120, value: e.title });
    const enabled = h("input", { type: "checkbox", checked: e.enabled });
    const target = input({ type: "number", min: 1, max: 20, value: e.daily_target });
    const credits = input({ type: "number", min: 0, max: 300, value: e.daily_credit_budget });
    const countries = input({ maxlength: 40, value: e.countries.join(", "), placeholder: "SA, AE, EG (empty = the playbook's countries)" });
    const hour = input({ type: "number", min: 0, max: 23, value: e.shift_hour });
    const zone = input({ maxlength: 64, value: e.timezone });
    const days = WEEKDAYS.map(([d, label]) => [d, h("input", { type: "checkbox", checked: e.work_days.includes(d) }), label]);
    const picks = active.map((p) => [p.id, h("input", { type: "checkbox", checked: e.product_ids.includes(p.id) }), p.name]);
    const save = h("button", { class: "btn primary" }, "Save");
    save.onclick = () => run(save, async () => {
      await put("/employee", {
        name: name.value.trim(), title: title.value.trim(), enabled: enabled.checked,
        daily_target: Number(target.value), daily_credit_budget: Number(credits.value),
        countries: countries.value.split(/[ ,]+/).filter(Boolean), shift_hour: Number(hour.value),
        timezone: zone.value.trim(), work_days: days.filter(([, b]) => b.checked).map(([d]) => d),
        product_ids: picks.filter(([, b]) => b.checked).map(([id]) => id),
      });
      render();
    }, "Saved");
    return h("div", { class: "card" },
      h("h2", null, "Settings"),
      h("label", { class: "check" }, enabled, " At work (turn off to pause the daily shift)"),
      h("div", { class: "row" }, field("Name", name), field("Title", title)),
      h("div", { class: "field" }, h("span", null, "Products (one per day, in turn)"), h("div", { class: "row wrap" }, picks.map(([, box, label]) => h("label", { class: "check" }, box, " ", label)))),
      h("div", { class: "row" },
        field("Companies per day", target),
        field("Paid credits per day", credits, "0 = free sources only."),
        field("Countries", countries)),
      h("div", { class: "field" }, h("span", null, "Working days"), h("div", { class: "row wrap" }, days.map(([, box, label]) => h("label", { class: "check" }, box, " ", label)))),
      h("div", { class: "row" }, field("Shift starts at (hour)", hour), field("Time zone", zone)),
      h("p", { class: "muted small" }, "The daily shift needs the employee cron line (python -m marketingiq.jobs.run_marketing_employee) next to the campaign agent's. Changes make you the person whose permissions and limits its runs use."),
      h("div", { class: "row" }, save),
    );
  }

  function employeeOffice(e) {
    const out = h("div");
    const issue = h("button", { class: "btn" }, e.office_connected ? "Make a new key" : "Make a key");
    issue.onclick = () => run(issue, async () => {
      if (e.office_connected && !confirm("A new key stops the old one working. Continue?")) return;
      const { key } = await post("/employee/office-key", {});
      clear(out).append(
        h("p", { class: "small" }, "Copy this key now; it is shown only once."),
        h("pre", { class: "emp-key" }, key),
        h("p", { class: "small" }, "ReachFits address: ", h("code", null, location.origin)),
      );
    });
    return h("div", { class: "card" },
      h("h2", null, "Unifyri Office"),
      h("p", { class: "muted small" }, `Give ${e.name} an office in Unifyri Office: its door shows what it's doing and what waits for you, and anyone can knock to chat. In Unifyri Office, an admin adds an AI colleague with this ReachFits address and key.`),
      h("p", { class: "small" }, e.office_connected ? "A key has been made. Make a new one if it was lost." : "Not connected yet."),
      h("div", { class: "row" }, issue),
      out,
    );
  }

  async function viewAgent() {
    const [productList, runs] = await Promise.all([products(true), get("/agent/runs")]);
    const active = productList.filter((p) => p.status === "ACTIVE");
    const instruction = h("textarea", { rows: 2, maxlength: 300, placeholder: "Contact 5 companies for CardIQ Identity in Saudi Arabia" });
    const productPick = select([{ value: "", label: "From the instruction" }, ...active.map((p) => ({ value: p.id, label: p.name }))]);
    const count = input({ type: "number", min: 1, max: 50, placeholder: "From the instruction (default 5)" });
    const budget = input({ type: "number", min: 0, max: 1000, placeholder: "Automatic: 13 per company" });
    const testVariants = h("input", { type: "checkbox", checked: true });
    const understood = h("p", { class: "muted small" });
    let timer = null;
    instruction.oninput = () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        if (!instruction.value.trim()) return void (understood.textContent = "");
        const r = await soft(post("/agent/interpret", { instruction: instruction.value }), null);
        if (!r) return;
        understood.textContent = `Understood: ${r.count || 5} companies · ${r.product_name || "product not recognised, pick one"} · ${r.countries.length ? r.countries.join(", ") : "playbook countries"}`;
      }, 400);
    };
    const startBtn = h("button", { class: "btn primary" }, "Start");
    startBtn.onclick = () => run(startBtn, async () => {
      if (!instruction.value.trim()) throw new Error("Write what the agent should do.");
      const body = { instruction: instruction.value.trim() };
      if (budget.value !== "") body.credit_budget = Number(budget.value);
      if (productPick.value) body.product_id = productPick.value;
      if (count.value) body.count = Number(count.value);
      body.test_variants = testVariants.checked;
      const created = await post("/agent/runs", body);
      location.hash = `#/agent/${created.id}`;
    });
    return h("div", null,
      pageHead("Campaign agent", "Tell the agent what to do. It finds companies, researches them, finds decision makers and drafts emails. Nothing is sent until you approve each email."),
      h("div", { class: "card" },
        field("Instruction", instruction),
        understood,
        h("div", { class: "row" },
          field("Product", productPick),
          field("Number of companies", count),
          field("Paid credit budget", budget, "Hunter and email-check credits this run may use; 0 = free sources only."),
        ),
        h("label", { class: "check" }, testVariants, " Test email styles: rotate your usual style with three shorter variants to learn which gets more meetings"),
        h("div", { class: "row" }, startBtn),
      ),
      variantResultsCard(),
      h("div", { class: "card" },
        h("h2", null, "Runs"),
        table(
          [
            { label: "Instruction", render: (r) => h("a", { href: `#/agent/${r.id}`, title: r.instruction }, shortText(r.instruction, 90)) },
            { label: "Status", render: (r) => badge(r.status, AGENT_RUN_LABELS[r.status]) },
            { label: "Progress", render: (r) => Object.entries(r.counts).map(([k, n]) => `${AGENT_ITEM_LABELS[k] || k}: ${n}`).join(" · ") || "—" },
            { label: "Credits", render: (r) => `${r.credits_used} / ${r.credit_budget}` },
            { label: "Started", render: (r) => fmtDate(r.created_at) },
          ],
          runs,
          { empty: "No runs yet." },
        ),
      ),
    );
  }

  async function viewAgentRun(runId) {
    const renderId = state.renderId;
    const root = h("div");
    let data = await get(`/agent/runs/${runId}`);
    const alive = () => state.renderId === renderId;

    const draw = () => {
      clear(root);
      const cancelBtn = h("button", { class: "btn small" }, "Cancel run");
      cancelBtn.onclick = () => run(cancelBtn, async () => {
        if (!confirm("Cancel this run? Scheduled emails that have not gone out will not be sent.")) return;
        data = await post(`/agent/runs/${runId}/cancel`, {});
        draw();
      });
      const working = data.status === "RUNNING";
      append(root, [
        pageHead(shortText(data.instruction, 120), `${AGENT_RUN_LABELS[data.status] || data.status} · ${data.credits_used} of ${data.credit_budget} paid credits used`,
          ["RUNNING", "WAITING_APPROVAL"].includes(data.status) ? [cancelBtn] : null,
          [h("a", { href: "#/agent" }, "Campaign agent")]),
        working ? workingCard() : null,
        data.error ? h("div", { class: "card error" },
          h("p", null, data.error),
          data.status === "FAILED" ? (() => {
            const again = h("button", { class: "btn primary" }, "Try again");
            again.onclick = () => run(again, async () => {
              data = await post(`/agent/runs/${runId}/resume`, {});
              render();
            }, "Resumed");
            return h("div", { class: "row" }, again, h("span", { class: "muted small" }, "Continues where it stopped; companies already done are kept."));
          })() : null,
        ) : null,
        ...data.items.filter((i) => i.status === "DRAFT_READY").map(approvalCard),
        h("div", { class: "card" },
          h("h2", null, "Companies"),
          table(
            [
              { label: "Company", render: (i) => h("div", null, h("a", { href: `#/companies/${i.relationship_id}` }, i.company), h("div", { class: "muted small" }, i.domain || "")) },
              { label: "Why it was picked", render: (i) => h("div", { class: "small" }, i.found_because || "—", (i.source_urls || []).length ? h("div", null, i.source_urls.map((u, n) => h("a", { href: u, target: "_blank", rel: "noopener noreferrer", style: "margin-right:8px" }, `source ${n + 1}`))) : null) },
              { label: "Person", render: (i) => (i.contact_name ? h("div", null, i.contact_name, h("div", { class: "muted small" }, `${i.contact_title || ""}${i.email ? " · " + i.email : ""}`)) : "—") },
              { label: "Score", render: (i) => (i.score != null ? h("span", null, `${i.score} `, badge(i.tier)) : "—") },
              { label: "Status", render: (i) => h("div", null, badge(i.status, AGENT_ITEM_LABELS[i.status]), i.send_at && i.status === "APPROVED" ? h("div", { class: "muted small" }, `Sends ${fmtDate(i.send_at)}`) : null, i.note ? h("div", { class: "muted small" }, i.note) : null, i.status === "APPROVED" ? cancelSendBtn(i) : null) },
            ],
            data.items,
            { empty: working ? "Searching for companies…" : "No companies." },
          ),
        ),
        h("div", { class: "card" },
          h("h2", null, "What the agent did"),
          h("ul", { class: "agent-log" }, data.events.map((e) => h("li", null, h("span", { class: "muted small" }, fmtDate(e.at), " "), e.text))),
        ),
      ]);
    };

    const workingCard = () => {
      const next = data.items.find((i) => i.status === "QUEUED" || i.status === "RESEARCHED");
      const step = !next
        ? "Searching the web for companies that match the profile…"
        : next.status === "QUEUED"
          ? `Researching ${next.company}: website, fit, decision makers and email checks…`
          : `Checking buying signals and writing the email for ${next.company}…`;
      const ready = data.items.filter((i) => ["DRAFT_READY", "APPROVED", "SENT"].includes(i.status)).length;
      return h("div", { class: "card agent-working", role: "status", "aria-live": "polite" },
        h("span", { class: "agent-spinner", "aria-hidden": "true" }),
        h("div", null,
          h("strong", null, step),
          h("div", { class: "muted small" }, `${ready} of ${data.target_count} email(s) ready so far. Each company takes about 1–3 minutes. You can leave this page; the agent keeps working.`),
        ),
      );
    };

    const cancelSendBtn = (item) => {
      const b = h("button", { class: "btn small" }, "Cancel send");
      b.onclick = () => run(b, async () => {
        data = await post(`/agent/runs/${runId}/items/${item.relationship_id}/cancel-send`, {});
        draw();
      }, "Send cancelled");
      return b;
    };

    const approvalCard = (item) => {
      const subject = input({ value: item.subject || "", maxlength: 255, dir: "auto" });
      const body = h("textarea", { rows: 12, maxlength: 20000, dir: item.language === "ar" ? "rtl" : "auto" });
      body.value = item.body || "";
      const basis = select([
        { value: "", label: "Choose…" },
        { value: "CONSENT", label: "The person agreed to receive this" },
        { value: "EXISTING_RELATIONSHIP", label: "Existing customer or partner" },
        { value: "LEGAL_REVIEWED", label: "Other basis confirmed by counsel" },
      ]);
      const source = input({ maxlength: 500, placeholder: "How and when, e.g. \"Asked for details on LinkedIn, 1 Dec\"" });
      const sigPick = select([{ value: "", label: "My default signature" }, { value: "NONE", label: "No signature" }]);
      soft(get("/signatures"), []).then((list) => {
        list.forEach((sg) => sigPick.insertBefore(h("option", { value: sg.id }, `${sg.label}${sg.is_default ? " (default)" : ""}`), sigPick.lastChild));
        if (!list.length) sigPick.after(h("a", { class: "small sig-hint", href: "#/signatures" }, "Add your signature"));
      });
      const mediaPick = mediaPicker(data.product_id);
      const approveBtn = h("button", { class: "btn primary" }, "Approve and schedule");
      approveBtn.onclick = () => run(approveBtn, async () => {
        const payload = { subject: subject.value, body: body.value, signature_id: sigPick.value || null, media_ids: mediaPick.value() };
        if (item.needs_lawful_basis) {
          if (!basis.value || !source.value.trim()) throw new Error("Choose the lawful basis and say how it was obtained.");
          payload.lawful_basis = basis.value;
          payload.lawful_basis_source = source.value.trim();
        }
        data = await post(`/agent/runs/${runId}/items/${item.relationship_id}/approve`, payload);
        draw();
      }, "Approved. It will be sent in the recipient's working hours.");
      const other = item.language === "ar" ? "en" : "ar";
      const rewriteBtn = h("button", { class: "btn" }, other === "en" ? "Rewrite in English" : "Rewrite in Arabic");
      rewriteBtn.onclick = () => run(rewriteBtn, async () => {
        data = await post(`/agent/runs/${runId}/items/${item.relationship_id}/redraft`, { language: other });
        draw();
      }, "Rewritten");
      const rejectBtn = h("button", { class: "btn" }, "Reject");
      rejectBtn.onclick = () => run(rejectBtn, async () => {
        const reason = prompt("Why? (optional, helps the next drafts)") || "";
        data = await post(`/agent/runs/${runId}/items/${item.relationship_id}/reject`, { reason });
        draw();
      });
      return h("div", { class: "card approval" },
        h("div", { class: "row spread" },
          h("h2", null, `${item.company} → ${item.contact_name || "decision maker"}`),
          h("span", null, `Score ${item.score} `, badge(item.tier)),
        ),
        h("p", { class: "muted small" }, `${item.contact_title || ""}${item.email ? " · " + item.email : ""}${item.country ? " · " + item.country : ""}`),
        (item.signals || []).length
          ? h("ul", { class: "small" }, item.signals.map((sg) => h("li", null, `${sg.label}: “${sg.quote}” `, sg.url ? h("a", { href: sg.url, target: "_blank", rel: "noopener noreferrer" }, "source") : null)))
          : h("p", { class: "muted small" }, "No recent buying signal on their website; the email relies on the company profile."),
        item.draft_note ? h("p", { class: item.draft_source === "AI" ? "muted small" : "warn-note small" }, item.draft_note) : null,
        field("Subject", subject),
        field("Email", body, "Your signature and the unsubscribe link are added below this text when it is sent."),
        field("Signature", sigPick),
        mediaPick.el,
        item.needs_lawful_basis
          ? h("div", null,
            item.prior_consent_required ? h("p", { class: "warn-note small" }, `${item.country} requires the person's prior consent even for business email. Approve only with "Consent" and how it was given.`) : null,
            h("div", { class: "row" }, field(item.prior_consent_required ? "Lawful basis" : "Lawful basis (Saudi/Egypt PDPL)", basis), field("How and when it was obtained", source)))
          : null,
        h("div", { class: "row" }, approveBtn, rewriteBtn, rejectBtn),
      );
    };

    const loop = async () => {
      while (alive() && location.hash === `#/agent/${runId}`) {
        if (data.status === "RUNNING") {
          try {
            const next = await post(`/agent/runs/${runId}/advance`, {});
            // During a site restart the server can answer with a page instead of data.
            if (next && typeof next === "object" && Array.isArray(next.items)) data = next;
            else await new Promise((r) => setTimeout(r, 15000));
          } catch (error) {
            toast(error.message, true);
            await new Promise((r) => setTimeout(r, 15000));
          }
          if (!document.activeElement || !root.contains(document.activeElement)) draw();
        } else {
          // keep scheduled sends moving while the page is open
          await new Promise((r) => setTimeout(r, 60000));
          if (!(alive() && location.hash === `#/agent/${runId}`)) break;
          if (data.status === "WAITING_APPROVAL" || data.items.some((i) => i.status === "APPROVED")) {
            const next = await soft(post(`/agent/runs/${runId}/advance`, {}), null);
            if (next && typeof next === "object" && Array.isArray(next.items) && (!document.activeElement || !root.contains(document.activeElement))) {
              data = next;
              draw();
            }
          } else break;
        }
      }
    };
    draw();
    setTimeout(loop, 300);
    return root;
  }

  async function viewAutomation() {
    const [productList, rules, schedules, companies, research, sourceList] = await Promise.all([
      products(true),
      get("/company-discovery/policies"),
      soft(get("/automation-policies"), []),
      get("/companies"),
      soft(get("/providers/status"), []),
      soft(get("/company-discovery/sources"), []),
    ]);
    const hunterReady = research.some((p) => p.provider_key === "HUNTER" && p.credentials_configured);
    const sources = sourceList.length ? sourceList : [{ key: "HUNTER", label: "Hunter Discover", configured: hunterReady, costs_credits: false }];
    const sourceName = (key) => sources.find((s) => s.key === (key || "HUNTER"))?.label || (key === AI_SOURCE ? "AI web search" : "Hunter Discover");
    const aiReady = sources.some((s) => s.costs_credits && s.configured);
    const sourcePick = select(
      sources.map((s) => ({ value: s.key, label: s.costs_credits ? `${s.label}${s.provider ? ` (${s.provider})` : ""}, uses AI credits` : `${s.label}, free` })),
      { value: "HUNTER" },
    );
    const sourceHint = h("span", { class: "hint" });
    const describeSource = () => {
      const s = sources.find((x) => x.key === sourcePick.value);
      if (!s) return void (sourceHint.textContent = "");
      if (!s.configured) {
        sourceHint.textContent = s.configuration_error || (s.costs_credits ? "Not configured: add the AI provider's API key in the hosting settings, then Restart." : "Not configured: add HUNTER_API_KEY in the hosting settings, then Restart.");
        return;
      }
      sourceHint.textContent = s.costs_credits
        ? `${s.model || ""} · ${Math.max(0, (s.daily_limit || 0) - (s.used_today || 0))} of ${s.daily_limit} AI searches left today. Only companies backed by a web page the search actually read are listed.`
        : "Free: Hunter Discover uses no credits.";
    };
    sourcePick.addEventListener("change", describeSource);
    describeSource();
    const productName = (id) => productList.find((p) => p.id === id)?.name || "—";
    const companyName = (id) => companies.find((c) => c.id === id)?.canonical_name || "—";

    // --- find companies now -----------------------------------------------------------
    const finder = h("div");
    const results = h("div");
    const picker = productSelect(productList, { onlyActive: false });
    let form = criteriaForm();
    const loadSuggestion = async () => {
      if (!picker.el.value) return;
      const suggestion = await soft(get(`/company-discovery/suggest?product_id=${encodeURIComponent(picker.el.value)}`), {});
      form = criteriaForm(suggestion || {});
      clear(finder).append(form.node);
    };
    picker.el.addEventListener("change", loadSuggestion);
    await loadSuggestion();

    const drawResults = (preview) => {
      const checks = new Map();
      const addButton = h("button", { class: "btn primary" }, "Add selected companies");
      addButton.addEventListener("click", () =>
        run(addButton, async () => {
          const chosen = preview.companies.filter((c) => checks.get(c.domain)?.checked);
          if (!chosen.length) throw new ApiError(0, "Select at least one company.");
          const result = await post("/company-discovery/add", { companies: chosen.map((c) => ({ domain: c.domain, name: c.name })) });
          toast(`${result.added.length} companies added`);
          chosen.forEach((c) => (c.already_in_list = true));
          drawResults(preview);
        }),
      );
      const hasEvidence = preview.companies.some((c) => c.rationale || (c.source_urls || []).length);
      const evidence = {
        label: "Why it matches",
        render: (c) =>
          h(
            "div",
            { class: "small" },
            c.rationale ? h("div", null, c.rationale) : null,
            (c.source_urls || []).map((url, i) => [h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, `source ${i + 1}`), " "]),
          ),
      };
      append(clear(results), [
        h("div", { class: "card-head" }, h("h3", null, `${preview.companies.length} companies found${preview.total_results ? ` (of ${preview.total_results} matching)` : ""}`), preview.companies.length ? addButton : null),
        (preview.notes || []).length ? h("p", { class: "muted small" }, preview.notes.join(" ")) : null,
        table(
          [
            {
              label: "",
              render: (c) => {
                const box = h("input", { type: "checkbox", checked: !c.already_in_list, disabled: c.already_in_list, "aria-label": `Select ${c.name}` });
                checks.set(c.domain, box);
                return box;
              },
            },
            { label: "Company", render: (c) => h("strong", null, c.name) },
            { label: "Domain", render: (c) => h("a", { href: `https://${c.domain}`, target: "_blank", rel: "noopener noreferrer" }, c.domain) },
            ...(hasEvidence ? [evidence] : []),
            { label: "", render: (c) => (c.already_in_list ? badge("already in list") : null) },
          ],
          preview.companies,
          { empty: "No companies matched. Try fewer filters or a broader description." },
        ),
      ]);
    };

    return h(
      "div",
      null,
      pageHead("Automation", "Find new target companies automatically and keep their research up to date. Emails always need your approval."),
      hunterReady
        ? null
        : h("div", { class: "card" }, h("strong", null, "Hunter is not configured. "), aiReady ? "Contact search needs a HUNTER_API_KEY; you can still find companies with AI web search." : "Company discovery and contact search need a HUNTER_API_KEY in the hosting settings (Setup Python App → Environment variables), then Restart."),
      h(
        "div",
        { class: "card" },
        h("div", { class: "card-head" }, h("h2", null, "Find companies now")),
        h("p", { class: "muted small" }, "Filters are pre-filled from the product's active ICP. Hunter Discover is free; AI web search uses your AI provider and counts toward a daily limit."),
        picker.empty
          ? h("div", { class: "empty" }, "Create a product first.")
          : [h("div", { class: "form-grid" }, field("Product", picker.el), h("label", { class: "field" }, h("span", null, "Search with"), sourcePick, sourceHint)), finder],
        h(
          "div",
          { class: "row" },
          h(
            "button",
            {
              class: "btn primary",
              disabled: picker.empty,
              onclick: (e) =>
                run(e.currentTarget, async () => {
                  const preview = await post("/company-discovery/preview", { ...form.value(), provider_key: sourcePick.value });
                  drawResults(preview);
                }),
            },
            "Search",
          ),
          h(
            "button",
            {
              class: "btn",
              disabled: picker.empty,
              onclick: () => openRuleForm(productList, picker.el.value, { ...form.value(), provider_key: sourcePick.value }, refresh, sourceName(sourcePick.value)),
            },
            "Save as automatic rule…",
          ),
        ),
        results,
      ),
      h(
        "div",
        { class: "card" },
        h("div", { class: "card-head" }, h("h2", null, "Automatic discovery rules")),
        table(
          [
            { label: "Rule", render: (r) => h("div", null, h("strong", null, r.name), h("div", { class: "muted small" }, productName(r.product_id))) },
            { label: "Looks for", render: (r) => h("div", null, criteriaSummary(r), h("div", { class: "muted small" }, sourceName(r.provider_key))) },
            { label: "Schedule", render: (r) => `${cadenceLabel(r.cadence_minutes)} · up to ${r.max_new_per_run}` },
            { label: "Then", render: (r) => (r.run_workflow ? (r.allow_provider_credits ? "Research → qualify → contacts" : "Research → qualify") : "Just add") },
            { label: "Status", render: (r) => badge(r.enabled ? "ACTIVE" : "PAUSED") },
            {
              label: "Last run",
              render: (r) =>
                r.last_run_at
                  ? h("div", null, badge(r.last_status), h("div", { class: "muted small" }, r.last_error_code ? DISCOVERY_ERRORS[r.last_error_code] || r.last_error_code : fmtDate(r.last_run_at)))
                  : "—",
            },
            { label: "Next run", render: (r) => (r.enabled ? fmtDate(r.next_run_at) : "—") },
            {
              label: "",
              render: (r) =>
                h(
                  "div",
                  { class: "row" },
                  h(
                    "button",
                    {
                      class: "btn small primary",
                      onclick: (e) =>
                        run(e.currentTarget, async () => {
                          const result = await post(`/company-discovery/policies/${r.id}/run`);
                          if (result.status === "FAILED") throw new ApiError(0, DISCOVERY_ERRORS[result.error_code] || result.error_code);
                          toast(`Added ${result.companies_added} new companies (${result.already_known} already in your list)`);
                          refresh();
                        }),
                    },
                    "Run now",
                  ),
                  h(
                    "button",
                    {
                      class: "btn small",
                      onclick: (e) =>
                        run(e.currentTarget, async () => {
                          await patch(`/company-discovery/policies/${r.id}`, { enabled: !r.enabled });
                          refresh();
                        }, r.enabled ? "Rule paused" : "Rule resumed"),
                    },
                    r.enabled ? "Pause" : "Resume",
                  ),
                  h("button", { class: "btn small", onclick: (e) => run(e.currentTarget, () => showRuns(r)) }, "History"),
                ),
            },
          ],
          rules,
          { empty: "No rules yet. Search above, then “Save as automatic rule…”." },
        ),
      ),
      h(
        "div",
        { class: "card" },
        h("h2", null, "Scheduled company workflows"),
        h("p", { class: "muted small" }, "Per-company schedules that keep research, fit and qualification current. Create one from a company's page with “Schedule weekly”."),
        table(
          [
            { label: "Company", render: (s) => h("a", { href: `#/companies/${s.organization_company_id}` }, companyName(s.organization_company_id)) },
            { label: "Product", render: (s) => productName(s.product_id) },
            { label: "Schedule", render: (s) => cadenceLabel(s.cadence_minutes) },
            { label: "Contacts", render: (s) => (s.allow_provider_credits ? "Yes (credits)" : "No") },
            { label: "Status", render: (s) => badge(s.enabled ? "ACTIVE" : "PAUSED") },
            { label: "Last run", render: (s) => (s.last_run_at ? h("span", null, badge(s.last_status), " ", h("span", { class: "muted small" }, s.last_error_code || fmtDate(s.last_run_at))) : "—") },
            { label: "Next run", render: (s) => (s.enabled ? fmtDate(s.next_run_at) : "—") },
            {
              label: "",
              render: (s) =>
                h(
                  "button",
                  {
                    class: "btn small",
                    onclick: (e) =>
                      run(e.currentTarget, async () => {
                        await patch(`/automation-policies/${s.id}`, { enabled: !s.enabled });
                        refresh();
                      }, s.enabled ? "Schedule paused" : "Schedule resumed"),
                  },
                  s.enabled ? "Pause" : "Resume",
                ),
            },
          ],
          schedules,
          { empty: "No company schedules yet." },
        ),
      ),
    );
  }

  async function viewInsights() {
    const productList = await products();
    const picker = select([{ value: "", label: "All products" }, ...productList.map((p) => ({ value: p.id, label: p.name }))], { value: state.insightProduct || "" });
    picker.addEventListener("change", () => {
      state.insightProduct = picker.value;
      refresh();
    });
    const q = state.insightProduct ? `?product_id=${encodeURIComponent(state.insightProduct)}` : "";
    const [summary, roles, angles, grades, industries, cycle] = await Promise.all([
      get(`/learning/conversion-summary${q}`),
      soft(get(`/learning/buyer-role-performance${q}`), []),
      soft(get(`/learning/message-angle-performance${q}`), []),
      soft(get(`/learning/qualification-grade-performance${q}`), []),
      soft(get(`/learning/industry-performance${q}`), []),
      soft(get(`/learning/cycle-time${q}`), null),
    ]);
    const counts = summary.counts || {};
    const rates = summary.rates || {};
    return h(
      "div",
      null,
      pageHead("Insights", `Observed outcomes from ${summary.sample_size} opportunities. Descriptive, not predictive.`, picker),
      h(
        "div",
        { class: "grid cols-2" },
        h("div", { class: "card" }, h("h2", null, "Funnel counts"), kv(Object.entries(counts).map(([k, v]) => [k.replaceAll("_", " "), v]))),
        h("div", { class: "card" }, h("h2", null, "Conversion rates"), kv(Object.entries(rates).map(([k, v]) => [k.replaceAll("_", " "), fmtPct(v)]))),
      ),
      h("div", { class: "card" }, h("h2", null, "By buyer role"), genericTable(roles)),
      h("div", { class: "card" }, h("h2", null, "By message angle"), genericTable(angles)),
      h("div", { class: "card" }, h("h2", null, "By qualification grade"), genericTable(grades)),
      h("div", { class: "card" }, h("h2", null, "By industry"), genericTable(industries)),
      cycle ? h("div", { class: "card" }, h("h2", null, "Cycle time"), jsonDetails("show", cycle)) : null,
    );
  }

  // ---------------------------------------------------------------------------------------
  // Email signatures: who is writing (used in drafts) and the signature added when sending

  const SIG_TAGS = new Set(["A", "B", "STRONG", "I", "EM", "U", "S", "BR", "P", "DIV", "SPAN", "FONT", "SMALL", "BIG", "SUB", "SUP", "HR", "IMG", "TABLE", "THEAD", "TBODY", "TFOOT", "TR", "TD", "TH", "UL", "OL", "LI", "CENTER", "H1", "H2", "H3", "H4", "BLOCKQUOTE"]);

  // Builds a preview of server-cleaned signature HTML with DOM methods (no HTML injection).
  function signaturePreview(html) {
    const box = h("div", { class: "sig-preview" });
    const doc = new DOMParser().parseFromString(`<body>${html || ""}</body>`, "text/html");
    const copy = (node, into) => {
      node.childNodes.forEach((child) => {
        if (child.nodeType === Node.TEXT_NODE) return void into.append(document.createTextNode(child.textContent));
        if (child.nodeType !== Node.ELEMENT_NODE) return;
        if (!SIG_TAGS.has(child.tagName)) return void copy(child, into);
        const el = document.createElement(child.tagName.toLowerCase());
        for (const attr of child.attributes) {
          const name = attr.name.toLowerCase();
          if (name === "style") {
            attr.value.split(";").forEach((decl) => {
              const at = decl.indexOf(":");
              if (at > 0) el.style.setProperty(decl.slice(0, at).trim(), decl.slice(at + 1).trim());
            });
          } else if (!name.startsWith("on")) {
            el.setAttribute(name, attr.value);
          }
        }
        if (el.tagName === "A") { el.target = "_blank"; el.rel = "noopener noreferrer"; }
        copy(child, el);
        into.append(el);
      });
    };
    copy(doc.body, box);
    return box;
  }

  async function viewSignatures() {
    const list = await get("/signatures");
    const editor = (item) => {
      const label = input({ value: item?.label || "", maxlength: 80, placeholder: "Work signature" });
      const name = input({ value: item?.sender_name || "", maxlength: 120, placeholder: "Your full name" });
      const title = input({ value: item?.sender_title || "", maxlength: 120, placeholder: "Your job title" });
      const company = input({ value: item?.sender_company || "", maxlength: 160, placeholder: "Your company" });
      const code = h("textarea", { rows: 9, maxlength: 20000, dir: "ltr", placeholder: "Paste your signature here: HTML (for example copied from Outlook or Gmail's source) or plain text." });
      code.value = item?.html || "";
      const isDefault = h("input", { type: "checkbox", checked: item ? item.is_default : list.length === 0 });
      const previewBox = h("div", { class: "sig-preview-wrap" }, item ? signaturePreview(item.html) : h("p", { class: "muted small" }, "The preview appears here."));
      const previewBtn = h("button", { class: "btn small", type: "button" }, "Preview");
      previewBtn.onclick = () => run(previewBtn, async () => {
        const res = await post("/signatures/preview", { signature: code.value });
        clear(previewBox);
        previewBox.append(signaturePreview(res.html));
      });
      modal(item ? "Edit signature" : "New signature", [
        field("Name of this signature", label),
        h("div", { class: "form-grid" }, field("Your name", name, "Used to introduce you in drafts: “My name is …”"), field("Your title", title)),
        field("Company", company, "Leave empty to use your organization's name."),
        field("Signature", code, "Links and images must use web addresses (https). Scripts and tracking code are removed."),
        h("div", { class: "row" }, previewBtn),
        previewBox,
        h("label", { class: "check" }, isDefault, " Use by default for my emails"),
      ], {
        submitLabel: "Save signature",
        onSubmit: async () => {
          const body = { label: label.value.trim(), sender_name: name.value.trim(), sender_title: title.value.trim() || null, sender_company: company.value.trim() || null, signature: code.value, is_default: isDefault.checked };
          if (item) await put(`/signatures/${item.id}`, body);
          else await post("/signatures", body);
          toast("Signature saved");
          render();
        },
      });
    };
    const addBtn = h("button", { class: "btn primary" }, "Add signature");
    addBtn.onclick = () => editor(null);
    return h("div", null,
      pageHead("Email signatures", "Your name and title introduce you in every draft; the signature is added below each email when it is sent.", [addBtn]),
      list.length
        ? h("div", { class: "sig-grid" }, list.map((item) => {
            const edit = h("button", { class: "btn small" }, "Edit");
            edit.onclick = () => editor(item);
            const makeDefault = h("button", { class: "btn small" }, "Make default");
            makeDefault.onclick = () => run(makeDefault, async () => { await post(`/signatures/${item.id}/default`, {}); render(); });
            const remove = h("button", { class: "btn small danger" }, "Delete");
            remove.onclick = () => run(remove, async () => {
              if (!confirm(`Delete the signature “${item.label}”?`)) return;
              await api("DELETE", orgPath(`/signatures/${item.id}`));
              render();
            });
            return h("div", { class: "card" },
              h("div", { class: "row spread" }, h("h2", null, item.label, " ", item.is_default ? badge("DEFAULT", "Default") : null), h("div", { class: "row" }, edit, item.is_default ? null : makeDefault, remove)),
              h("p", { class: "muted small" }, [item.sender_name, item.sender_title, item.sender_company].filter(Boolean).join(" · ")),
              signaturePreview(item.html),
            );
          }))
        : h("div", { class: "card" }, h("div", { class: "empty" }, "No signature yet. Add one so drafts introduce you by name and your emails end with your signature.")),
    );
  }

  // Signature picker for send dialogs: default first, then the others, then "no signature".
  async function signatureSelect() {
    const list = await soft(get("/signatures"), []);
    const options = list.map((s) => ({ value: s.id, label: `${s.label}${s.is_default ? " (default)" : ""}` }));
    options.push({ value: "NONE", label: "No signature" });
    const el = select(options);
    const def = list.find((s) => s.is_default);
    if (def) el.value = def.id;
    return { el, empty: list.length === 0 };
  }

  async function viewSuppressions() {
    const list = await get("/outbound/suppressions");
    const email = input({ type: "email", required: true, placeholder: "person@company.com" });
    const reason = input({ maxlength: 500 });
    const source = select(["MANUAL", "OPT_OUT", "BOUNCE", "COMPLAINT"], { value: "MANUAL" });
    return h(
      "div",
      null,
      pageHead("Suppression list", "Addresses that will never be emailed. Recipients who click unsubscribe are added automatically."),
      h(
        "form",
        {
          class: "card",
          onsubmit: (event) => {
            event.preventDefault();
            run(event.submitter, async () => {
              await post("/outbound/suppressions", { email: email.value.trim(), reason: reason.value.trim() || null, source: source.value });
              refresh();
            }, "Address suppressed");
          },
        },
        h("h2", null, "Add address"),
        h("div", { class: "form-grid" }, field("Email", email), field("Source", source)),
        field("Reason", reason),
        h("button", { class: "btn primary", type: "submit" }, "Suppress"),
      ),
      h(
        "div",
        { class: "card" },
        table(
          [
            { label: "Email", render: (s) => h("span", { class: "mono" }, s.email) },
            { label: "Source", render: (s) => badge(s.source) },
            { label: "Reason", render: (s) => fmtValue(s.reason) },
            { label: "Added", render: (s) => fmtDate(s.created_at) },
          ],
          list,
          { empty: "No suppressed addresses." },
        ),
      ),
    );
  }

  // ---------------------------------------------------------------------------------------

  window.addEventListener("hashchange", () => {
    if (state.me) render();
  });
  document.addEventListener("DOMContentLoaded", boot);
})();
