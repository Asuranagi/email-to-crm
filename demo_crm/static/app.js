"use strict";

const API = "/demo";
const MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня",
  "июля", "августа", "сентября", "октября", "ноября", "декабря"];
// Те же замены, что у сервиса при проверке цитат (extractor/checks.py): кавычки, тире, ё, мягкий перенос.
const MATCH_CHARS = Object.fromEntries([
  ...[..."«»„“”‟″"].map((c) => [c, '"']),
  ...[..."‘’‚‛′`"].map((c) => [c, "'"]),
  ...[..."‐‑‒–—―−"].map((c) => [c, "-"]),
  ["ё", "е"], ["Ё", "Е"], ["…", "..."], ["\u00ad", ""],
]);

const state = { cards: [], dictionaries: null };
const $ = (selector) => document.querySelector(selector);

/* ---------- DOM ---------- */

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "dataset") Object.assign(el.dataset, value);
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? "" : value);
  }
  return fill(el, ...children);
}

// replaceChildren, который, как h(), раскрывает массивы и пропускает null.
function fill(el, ...children) {
  el.replaceChildren();
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : String(child));
  }
  return el;
}

const unique = (items) => [...new Set(items)].sort((a, b) => a - b);

/* ---------- HTTP ---------- */

class RequestError extends Error {
  constructor(message, code = null, details = null) {
    super(message);
    this.code = code;
    this.details = details;
  }
}

async function request(path, options = {}) {
  let response;
  try {
    const headers = options.body ? { "Content-Type": "application/json" } : {};
    response = await fetch(API + path, { ...options, headers });
  } catch {
    throw new RequestError("Сервер демо не отвечает. Проверьте, что он запущен.");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const error = body && body.error;
    if (error) throw new RequestError(error.message, error.code, error.details);
    throw new RequestError(`Сервер ответил ошибкой ${response.status}.`, `http_${response.status}`);
  }
  return body;
}

/* ---------- Сообщения ---------- */

function renderStatus(el, kind, title, { text = null, lines = [], code = null } = {}) {
  el.hidden = false;
  el.className = `status status-${kind}`;
  fill(el,
    kind === "busy" ? h("span", { class: "spinner", "aria-hidden": "true" }) : null,
    h("strong", {}, title),
    text ? h("span", {}, text) : null,
    code ? h("span", { class: "code" }, code) : null,
    lines.length ? h("ul", {}, lines.map((line) => h("li", {}, line))) : null,
  );
  return el;
}

function errorOptions(error) {
  const lines = Array.isArray(error.details)
    ? error.details.map((d) => (d && d.message ? d.message : String(d)))
    : [];
  return { text: error.message, lines, code: error.code };
}

function setBusy(busy) {
  for (const button of document.querySelectorAll("#sync, #manual-form button[type=submit]")) {
    button.disabled = busy;
  }
}

/* ---------- Форматирование ---------- */

function formatDate(iso) {
  // Время показываем как в письме, без перевода в часовой пояс браузера.
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/.exec(iso || "");
  if (!m) return iso || "—";
  const date = `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}`;
  return m[4] ? `${date}, ${m[4]}:${m[5]}` : `${date} ${m[1]}`;
}

function dictionaryName(list, code) {
  const items = state.dictionaries ? state.dictionaries[list] : [];
  const item = items.find((x) => (x.code ?? x.sku) === code);
  return item ? item.name : code;
}

const typeName = (code) => dictionaryName("request_types", code);
const urgencyName = (code) => dictionaryName("urgency_levels", code);
const productName = (sku) => dictionaryName("products", sku);

function urgencyBadge(level) {
  return level ? h("span", { class: `badge urgency-${level}` }, urgencyName(level)) : null;
}

function typeBadge(code) {
  return h("span", { class: "badge" }, typeName(code));
}

function reviewBadge(count) {
  return count ? h("span", { class: "badge badge-review" }, `проверить: ${count}`) : null;
}

function emptyValue() {
  return h("span", { class: "empty-value", title: "В письме этого нет" }, "—");
}

function productLabel(product) {
  const name = product.sku ? productName(product.sku) : `«${product.raw_name}»`;
  return product.quantity ? `${name} × ${product.quantity}` : name;
}

/* ---------- Список ---------- */

const receivedAt = (card) => card.received_at || card.created_at;

function table(columns, rows, className = null) {
  return h("table", { class: className },
    h("thead", {}, h("tr", {}, columns.map(([title, cls]) => h("th", { class: cls }, title)))),
    h("tbody", {}, rows));
}

function cardRow(card, ...cells) {
  const open = () => { location.hash = `#card/${card.id}`; };
  return h("tr", { tabindex: "0", onclick: open, onkeydown: (e) => { if (e.key === "Enter") open(); } }, cells);
}

function dateCell(card) {
  return h("td", { class: "col-date" }, formatDate(receivedAt(card)),
    card.source === "manual" ? h("span", { class: "small muted" }, "вручную") : null);
}

function leadRow(card) {
  const products = card.products.length
    ? h("ul", { class: "products" },
      card.products.slice(0, 3).map((p) => h("li", {}, productLabel(p))),
      card.products.length > 3 ? h("li", { class: "muted" }, `и ещё ${card.products.length - 3}`) : null)
    : emptyValue();
  return cardRow(card,
    dateCell(card),
    h("td", {}, card.company ? h("strong", {}, card.company) : emptyValue(),
      h("span", { class: "small muted" }, card.crm_client_id ? `в базе: ${card.crm_client_id}` : "новый клиент")),
    h("td", {}, card.contact || card.contact_email || emptyValue(),
      card.contact && card.contact_email ? h("span", { class: "small muted" }, card.contact_email) : null),
    h("td", {},
      h("div", { class: "badges" }, typeBadge(card.request_type), reviewBadge(card.needs_review)),
      h("div", { class: "summary" }, card.summary)),
    h("td", { class: "col-products" }, products),
    h("td", { class: "col-urgency" }, urgencyBadge(card.urgency)));
}

function renderList() {
  const view = $("#list-view");
  const cards = [...state.cards].sort((a, b) => Date.parse(receivedAt(b)) - Date.parse(receivedAt(a)));
  if (!cards.length) {
    fill(view, h("p", { class: "empty" },
      "Карточек пока нет. Нажмите «Проверить почту» или вставьте письмо вручную."));
    return;
  }
  const leads = cards.filter((c) => c.status === "ok" && c.request_type !== "not_lead");
  const other = cards.filter((c) => c.status === "ok" && c.request_type === "not_lead");
  const failed = cards.filter((c) => c.status === "error");

  fill(view,
    h("h2", {}, "Заявки ", h("span", { class: "count" }, leads.length)),
    leads.length
      ? table([["Получено", "col-date"], ["Компания"], ["Контакт"], ["Суть"], ["Товары", "col-products"],
        ["Срочность", "col-urgency"]], leads.map(leadRow))
      : h("p", { class: "empty" }, "Заявок нет."),
    other.length ? [
      h("h2", {}, "Не заявки ", h("span", { class: "count" }, other.length)),
      h("p", { class: "muted small" }, "Автоответы, рассылки, спам — карточку по ним заводить не нужно."),
      table([["Получено", "col-date"], ["От"], ["Тема"], ["Суть"]], other.map((card) => cardRow(card,
        dateCell(card), h("td", {}, card.from), h("td", {}, card.subject),
        h("td", {}, h("div", { class: "summary" }, card.summary)))), "grey"),
    ] : null,
    failed.length ? [
      h("h2", {}, "Не удалось обработать ", h("span", { class: "count" }, failed.length)),
      table([["Получено", "col-date"], ["От"], ["Тема"], ["Ошибка"]], failed.map((card) => cardRow(card,
        dateCell(card), h("td", {}, card.from), h("td", {}, card.subject || "без темы"),
        h("td", {}, card.error.message, h("span", { class: "small muted" }, card.error.code))))),
    ] : null,
  );
}

/* ---------- Карточка ---------- */

const fieldMatches = (field, path) =>
  field === path || field.startsWith(`${path}.`) || path.startsWith(`${field}.`);

function productsTable(products) {
  return h("table", { class: "items" },
    h("thead", {}, h("tr", {}, h("th", {}, "Позиция каталога"), h("th", {}, "Как написал клиент"), h("th", {}, "Кол-во"))),
    h("tbody", {}, products.map((p) => h("tr", {},
      h("td", {}, p.sku ? [productName(p.sku), h("span", { class: "small muted" }, p.sku)]
        : h("span", { class: "empty-value" }, "не определена")),
      h("td", {}, p.raw_name),
      h("td", {}, p.quantity ?? emptyValue())))));
}

function cardRows(card) {
  const company = card.company || {};
  const contact = card.contact;
  const deadline = card.deadline;
  return [
    { path: "request_type", label: "Тип обращения",
      value: [typeName(card.request_type), h("span", { class: "code-hint" }, card.request_type)] },
    { path: "crm_client_id", label: "Клиент в базе", value: card.crm_client_id || "не найден — новый клиент" },
    { path: "company.name", label: "Компания", value: company.name },
    { path: "company.inn", label: "ИНН", value: company.inn },
    { path: "contact.full_name", label: "Контакт", value: contact.full_name },
    { path: "contact.position", label: "Должность", value: contact.position },
    { path: "contact.email", label: "Email", value: contact.email },
    { path: "contact.phone", label: "Телефон", value: contact.phone },
    { path: "summary", label: "Суть", value: card.summary },
    { path: "products", label: "Товары", value: card.products.length ? productsTable(card.products) : null },
    { path: "urgency", label: "Срочность", value: [urgencyBadge(card.urgency.level), " ", card.urgency.reason] },
    { path: "deadline", label: "Срок", value: deadline
      ? [deadline.date ? formatDate(deadline.date) : "дата не определена",
        h("span", { class: "code-hint" }, `«${deadline.raw}»`)]
      : null },
  ];
}

function fieldRow(row) {
  const empty = row.value === null || row.value === undefined || row.value === "";
  return h("div", { class: row.flags.length ? "field review" : "field", dataset: row.ref ? { ref: row.ref } : {} },
    h("div", { class: "field-label" },
      row.label,
      row.ref ? h("sup", { class: "ref" }, row.ref) : null,
      row.flags.length ? h("span", { class: "tag-review" }, "проверить") : null),
    h("div", { class: "field-value" },
      empty ? emptyValue() : row.value,
      row.flags.map((flag) => h("div", { class: "review-reason" }, flag.reason))));
}

function metaLine(meta) {
  if (!meta) return null;
  const parts = [`модель ${meta.model}`, `попыток: ${meta.attempts}`,
    `токены: ${meta.prompt_tokens} + ${meta.completion_tokens}`];
  if (meta.cost_usd !== null) parts.push(`$${meta.cost_usd.toFixed(4)}`);
  parts.push(`${(meta.total_ms / 1000).toFixed(1)} с`);
  return h("p", { class: "meta" }, `Обработка: ${parts.join(" · ")}`);
}

function cardBox(card, meta) {
  const rows = cardRows(card);
  const quotes = [];
  let next = 1;
  for (const row of rows) {
    const evidence = card.evidence.filter((e) => rows.find((r) => fieldMatches(e.field, r.path)) === row);
    if (evidence.length) {
      row.ref = next++;
      quotes.push(...evidence.map((e) => ({ ref: row.ref, label: row.label, quote: e.quote })));
    }
    row.flags = card.needs_review.filter((f) => fieldMatches(f.field, row.path));
  }
  const unplaced = card.needs_review.filter((f) => !rows.some((r) => fieldMatches(f.field, r.path)));
  const box = h("div", { class: "box" },
    h("h3", {}, "Карточка"),
    rows.map(fieldRow),
    unplaced.map((flag) => fieldRow({ label: flag.field, value: null, flags: [flag] })),
    metaLine(meta));
  return { box, quotes };
}

/* ---------- Подсветка цитат ---------- */

function normalizeWithMap(text) {
  let norm = "";
  const map = [];
  let space = true;
  for (let i = 0; i < text.length; i++) {
    const ch = MATCH_CHARS[text[i]] ?? text[i];
    if (/\s/.test(ch)) {
      if (!space) { norm += " "; map.push(i); space = true; }
      continue;
    }
    for (const c of ch.toLowerCase()) { norm += c; map.push(i); }
    space = ch === "" ? space : false;
  }
  return { norm, map };
}

function highlight(text, quotes, found) {
  const { norm, map } = normalizeWithMap(text);
  const ranges = [];
  for (const q of quotes) {
    const needle = normalizeWithMap(q.quote).norm.trim();
    if (!needle) continue;
    for (let at = norm.indexOf(needle); at !== -1; at = norm.indexOf(needle, at + needle.length)) {
      ranges.push({ start: map[at], end: map[at + needle.length - 1] + 1, ref: q.ref });
      found.add(q);
    }
  }
  const fragment = document.createDocumentFragment();
  if (!ranges.length) {
    fragment.append(text);
    return fragment;
  }
  const labels = Object.fromEntries(quotes.map((q) => [q.ref, q.label]));
  const points = unique([0, text.length, ...ranges.flatMap((r) => [r.start, r.end])]);
  for (let i = 0; i < points.length - 1; i++) {
    const [from, to] = [points[i], points[i + 1]];
    const refs = unique(ranges.filter((r) => r.start <= from && r.end >= to).map((r) => r.ref));
    const piece = text.slice(from, to);
    fragment.append(refs.length
      ? h("mark", { dataset: { refs: refs.join(" ") }, title: refs.map((r) => labels[r]).join(", ") }, piece)
      : piece);
    const ending = unique(ranges.filter((r) => r.end === to).map((r) => r.ref));
    if (ending.length) fragment.append(h("sup", { class: "ref" }, ending.join(",")));
  }
  return fragment;
}

function htmlToText(html) {
  const marked = html.replace(/<br\s*\/?>/gi, "\n").replace(/<\/(p|div|li|tr|h\d)>/gi, "\n");
  return new DOMParser().parseFromString(marked, "text/html").body.textContent.replace(/\n{3,}/g, "\n\n").trim();
}

function emailBox(email, raw, quotes) {
  const found = new Set();
  const mark = (text) => highlight(text || "", quotes, found);
  const headers = [["От", email.from], ["Ответить", email.reply_to], ["Кому", email.to],
    ["Дата", email.date ? formatDate(email.date) : null], ["Тема", email.subject]].filter(([, value]) => value);
  const body = email.text_is_html ? htmlToText(email.text) : email.text;

  const box = h("div", { class: "box" },
    h("h3", {}, "Исходное письмо"),
    quotes.length ? h("p", { class: "legend" },
      "Подсвечены цитаты из evidence. Номер у цитаты — поле карточки слева; наведите на поле, чтобы найти его цитату.")
      : null,
    h("dl", { class: "email-headers" }, headers.map(([name, value]) => [h("dt", {}, name), h("dd", {}, mark(value))])),
    h("div", { class: "email-body" }, mark(body)));

  const missing = quotes.filter((q) => !found.has(q));
  if (missing.length) {
    box.append(h("div", { class: "missing" },
      h("strong", {}, "Цитаты, которых нет в тексте письма:"),
      h("ul", {}, missing.map((q) => h("li", {}, `${q.label}: «${q.quote}»`)))));
  }
  if (raw) box.append(h("details", {}, h("summary", {}, "Исходный .eml"), h("pre", {}, raw)));
  return box;
}

function linkHover(container) {
  const setActive = (refs) => {
    container.querySelectorAll(".active").forEach((el) => el.classList.remove("active"));
    for (const ref of refs) {
      container.querySelectorAll(`.field[data-ref="${ref}"], mark[data-refs~="${ref}"]`)
        .forEach((el) => el.classList.add("active"));
    }
  };
  container.addEventListener("mouseover", (event) => {
    const target = event.target.closest(".field[data-ref], mark[data-refs]");
    setActive(!target ? [] : target.dataset.ref ? [target.dataset.ref] : target.dataset.refs.split(" "));
  });
  container.addEventListener("mouseleave", () => setActive([]));
}

function renderDetail(record) {
  const { card, email } = record;
  const title = (card && ((card.company && card.company.name) || card.contact.full_name)) || email.subject || "Без темы";
  const head = h("div", { class: "detail-head" },
    h("div", {},
      h("a", { href: "#" }, "← Все карточки"),
      h("h2", {}, title),
      h("div", { class: "badges" },
        card ? [typeBadge(card.request_type), urgencyBadge(card.urgency.level), reviewBadge(card.needs_review.length)]
          : h("span", { class: "badge badge-error" }, "не обработано"))),
    h("div", { class: "muted small" },
      `Получено ${formatDate(email.date || record.created_at)} · `,
      record.source === "manual" ? "вставлено вручную" : "из почты",
      ` · карточка № ${record.id}`));

  let left;
  let quotes = [];
  if (card) {
    ({ box: left, quotes } = cardBox(card, record.meta));
  } else {
    left = h("div", { class: "box" },
      renderStatus(h("div"), "error", "Сервис не обработал письмо.", { text: record.error.message, code: record.error.code }));
  }
  const detail = h("div", { class: "detail" }, left, emailBox(email, record.raw, quotes));
  linkHover(detail);
  return [head, detail];
}

/* ---------- Экраны ---------- */

function showList() {
  $("#detail-view").hidden = true;
  $("#list-view").hidden = false;
}

async function showDetail(id) {
  const view = $("#detail-view");
  $("#list-view").hidden = true;
  view.hidden = false;
  fill(view, h("p", { class: "muted" }, "Загружаю карточку…"));
  try {
    fill(view, ...renderDetail(await request(`/cards/${id}`)));
  } catch (error) {
    fill(view, h("a", { href: "#" }, "← Все карточки"),
      renderStatus(h("div"), "error", "Не удалось открыть карточку.", errorOptions(error)));
  }
  window.scrollTo(0, 0);
}

function route() {
  const match = /^#card\/(\d+)$/.exec(location.hash);
  if (match) showDetail(Number(match[1]));
  else showList();
}

async function loadCards() {
  try {
    state.cards = await request("/cards");
    renderList();
  } catch (error) {
    fill($("#list-view"),
      renderStatus(h("div"), "error", "Не удалось загрузить карточки.", errorOptions(error)));
  }
}

async function loadDictionaries() {
  try {
    state.dictionaries = await request("/dictionaries");
  } catch (error) {
    renderStatus($("#status"), "warn", "Справочники сервиса недоступны, вместо названий показаны коды.",
      errorOptions(error));
  }
}

/* ---------- Действия ---------- */

async function syncInbox() {
  const box = $("#status");
  setBusy(true);
  renderStatus(box, "busy", "Проверяю почту…",
    { text: "Новые письма уходят в API сервиса, на каждое модель тратит несколько секунд." });
  try {
    const result = await request("/inbox/sync", { method: "POST" });
    await loadCards();
    if (location.hash) location.hash = "";
    if (!result.fetched) {
      renderStatus(box, "ok", "Новых писем нет.");
      return;
    }
    const text = [`Новых писем: ${result.fetched}.`, `Карточек создано: ${result.saved.length}.`];
    if (result.duplicates) text.push(`Уже были в CRM: ${result.duplicates}.`);
    if (result.failed.length) {
      text.push(`Не обработано: ${result.failed.length} — эти письма остались непрочитанными, повторите позже.`);
      renderStatus(box, "warn", "Почта проверена, но не всё обработано.", {
        text: text.join(" "),
        lines: result.failed.map((f) => `«${f.subject || "без темы"}»: ${f.error.message}`),
      });
    } else {
      renderStatus(box, "ok", "Почта проверена.", { text: text.join(" ") });
    }
  } catch (error) {
    renderStatus(box, "error", "Не удалось проверить почту.", errorOptions(error));
  } finally {
    setBusy(false);
  }
}

function setupManualForm() {
  const panel = $("#manual");
  const form = $("#manual-form");
  const status = $("#manual-status");

  const applyMode = () => {
    const raw = form.elements.mode.value === "raw";
    for (const [selector, active] of [["#manual-fields", !raw], ["#manual-raw", raw]]) {
      $(selector).hidden = !active;
      $(selector).disabled = !active;
    }
  };
  const open = (show) => {
    panel.hidden = !show;
    status.hidden = true;
    if (show) form.querySelector("fieldset:not([disabled]) input, fieldset:not([disabled]) textarea").focus();
  };

  $("#manual-toggle").addEventListener("click", () => open(panel.hidden));
  $("#manual-cancel").addEventListener("click", () => open(false));
  form.addEventListener("change", (event) => { if (event.target.name === "mode") applyMode(); });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(form);
    const payload = data.get("mode") === "raw"
      ? { raw: data.get("raw") }
      : Object.fromEntries(["from", "reply_to", "subject", "body"]
        .map((name) => [name, data.get(name).trim()])
        .filter(([, value]) => value));
    setBusy(true);
    renderStatus(status, "busy", "Обрабатываю письмо…", { text: "Письмо ушло в API, модель отвечает несколько секунд." });
    try {
      const record = await request("/emails/manual", { method: "POST", body: JSON.stringify(payload) });
      form.reset();
      applyMode();
      open(false);
      await loadCards();
      renderStatus($("#status"), "ok", "Письмо обработано, карточка создана.");
      location.hash = `#card/${record.id}`;
    } catch (error) {
      renderStatus(status, "error", "Не удалось обработать письмо.", errorOptions(error));
    } finally {
      setBusy(false);
    }
  });
}

async function init() {
  $("#sync").addEventListener("click", syncInbox);
  setupManualForm();
  window.addEventListener("hashchange", route);
  await loadDictionaries();
  await loadCards();
  route();
}

init();
