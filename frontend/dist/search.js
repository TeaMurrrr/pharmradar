"use strict";

const $ = (id) => document.getElementById(id);
const local = document.documentElement.dataset.store === "sqlite";
const demo = !local && new URLSearchParams(location.search).get("demo") === "1";
if (demo) {
  document.documentElement.dataset.demo = "";
  $("catalog-mode").textContent = "Учебный выпуск · Июнь 2025";
  const sample = $("historical-events");
  sample.replaceWith(sample.content.cloneNode(true));
}
const form = $("search"), query = $("query"), country = $("country"), kind = $("kind");
const sinceInput = $("since"), throughInput = $("through");
const countries = {"США":"US", "Япония":"JP", "Китай":"CN", "Россия":"RU"};
const labels = Object.fromEntries(Object.entries(countries).map(([label, code]) => [code, label]));
const pageSize = 50;
let offset = 0;
let request;
let selectedCard;
let aliasLookup;
let searchTimer;

function normalize(text) {
  return text.normalize("NFKC").toLocaleLowerCase("ru").replaceAll("ё","е")
    .replace(/[^\p{L}\p{N}]+/gu," ").trim();
}

// В явно открытом учебном выпуске в DOM попадают только четыре строки.
// Описание остаётся внутри шаблона до открытия соответствующей строки.
const preview = Array.from(document.querySelectorAll("#list details"), card => {
  const fields = Array.from(card.querySelectorAll("strong, small, .tag, .country"), e => e.textContent);
  const template = card.querySelector("template");
  card.addEventListener("toggle", () => {
    if (card.open && template.isConnected) template.replaceWith(template.content.cloneNode(true));
  });
  const date = card.querySelector("time").dateTime;
  return {card, date, text:normalize([card.dataset.alias, ...fields, date, displayDay(date)].join(" "))};
});

function markResults(count, matched, status) {
  const filtered = selectedCard || query.value.trim() || country.value || kind.value || sinceInput.value || throughInput.value;
  $("results-title").textContent = selectedCard ? "События · " + selectedCard.name :
    filtered ? "Результаты поиска" : local ? "События" : "События учебного выпуска";
  $("list").hidden = count === 0;
  $("empty").hidden = count !== 0;
  $("status").textContent = status;
  $("clear").hidden = !filtered || !count;
  $("pager").hidden = !local || matched <= pageSize;
  $("prev").disabled = offset === 0;
  $("next").disabled = offset + count >= matched;
}

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function icon(name, cls="icon") {
  const node = document.createElementNS("http://www.w3.org/2000/svg","svg");
  node.setAttribute("class",cls);
  node.setAttribute("aria-hidden","true");
  const use = document.createElementNS(node.namespaceURI,"use");
  use.setAttribute("href","#i-"+name);
  node.append(use);
  return node;
}

function cardFor(r) {
  const card = el("details"), row = el("summary","","columns"), name = el("span","","molecule");
  const trial = r.kind === "trial";
  const identifier = r.study_id || r.subtitle;
  const provenance = [r.source, identifier].filter(Boolean).join(" · ");
  name.append(el("strong",r.molecule),el("small",provenance));
  const stamp = el("time",displayDay(r.date) || "Неизвестна");
  if (r.date) stamp.dateTime = r.date;
  stamp.title = r.published ? "Дата публикации" : "Дата события";
  const dateCell = el("span","","date-cell");
  dateCell.append(stamp);
  if (!r.published && r.event_date) dateCell.append(el("small","дата события"));
  const places = (r.countries || [r.country]).map(code => labels[code]).join(", ");
  row.append(name,el("span",r.type_label,trial ? "tag trial" : "tag"),el("span",places,"country"),dateCell,icon("chevron","icon more"));
  let expanded;
  card.append(row);
  card.addEventListener("toggle", () => {
    if (!card.open || expanded) return;
    expanded = eventDetails(r);
    card.append(expanded.detail);
    expanded.loadDetails();
  });
  return card;
}

function eventDetails(r) {
  const detail = el("div","","dossier");
  detail.append(el("h3","Запись источника"),el("p",[r.source, r.study_id, "Ключ "+r.key].filter(Boolean).join(" · ")));
  detail.append(el("p","Публикация — "+(displayDay(r.published) || "не указана")+". Событие — "+(displayDay(r.event_date) || "не указано")+
    ". Получено в каталог — "+displayTime(r.retrieved)+"."));
  let reportId = r.id;
  // Каталог старой версии API возвращает одну запись без confirmations.
  const confirmations = Array.isArray(r.confirmations) ? r.confirmations : [];
  if (confirmations.length > 1) {
    detail.append(el("h3","Подтверждения события"));
    for (const proof of confirmations) {
      const select = el("button","Открыть отчёт · " + proof.source,"outline");
      select.type = "button";
      select.addEventListener("click", () => {
        reportId = proof.id;
        loaded = false;
        loadDetails();
      });
      detail.append(el("p",[proof.source, labels[proof.country], proof.key, "срез " + proof.run, proof.scope,
        proof.published && "публикация " + displayDay(proof.published),
        proof.event_date && "событие " + displayDay(proof.event_date)].filter(Boolean).join(" · ")), select);
    }
  }
  const links = el("div","","sources");
  for (const card of r.cards || []) {
    const button = el("button",card.name,"outline");
    button.type = "button";
    button.addEventListener("click", () => searchCardEvents(card));
    const dossier = el("button", "Составить досье · " + card.name, "outline");
    dossier.type = "button";
    dossier.addEventListener("click", () => openCard(card.id, true));
    links.append(button);
    if (card.kind === "drug") links.append(dossier);
  }
  for (const source of r.links) {
    const a = el("a",source.title);
    a.href = source.url;
    links.append(a);
  }
  // Только раскрытие строки запрашивает содержание. Результат живёт
  // в этой строке до следующего поиска. При ошибке доступен повтор.
  let loaded = false;
  const button = el("button","Повторить загрузку","outline");
  button.hidden = true;
  button.type = "button";
  const report = el("div","","event-report");
  report.setAttribute("aria-live","polite");
  let pending;
  async function loadDetails() {
    if (loaded || pending === reportId) return;
    const id = reportId;
    pending = id;
    button.hidden = true;
    button.disabled = true;
    report.textContent = "Загружаем отчёт…";
    try {
      const response = await fetch("/api/records/"+id+"/report",{cache:"no-store"});
      const data = await response.json();
      if (reportId !== id) return;
      if (!response.ok) throw Error(data.error || "Не удалось загрузить отчёт");
      report.replaceChildren(el("h3",data.origin));
      for (const section of data.sections) {
        report.append(el("h4",section.title),el("p",section.text));
      }
      if (!data.sections.length) report.append(el("p","Содержание доступно по ссылке на первоисточник."));
      for (const link of data.links) {
        if (r.links.some(source => source.url === link.url)) continue;
        const a = el("a",link.title);
        a.href = link.url;
        report.append(a,document.createElement("br"));
      }
      if (data.sections.length) {
        const summarize = el("button", "Составить краткий отчёт через Qwen", "outline");
        summarize.type = "button";
        const summary = el("p");
        summary.setAttribute("role", "status");
        summarize.addEventListener("click", async () => {
          summarize.disabled = true;
          summary.textContent = "Готовим отчёт по выбранному источнику…";
          try {
            const response = await fetch("/api/records/" + id + "/summary", {
              method: "POST", headers: {"Content-Type":"application/json"}, body: "{}"
            });
            const result = await response.json();
            if (response.status === 404 && result.error === "Команда не найдена") {
              throw Error("Эта версия локального сервера не поддерживает отчёт Qwen. Перезапустите Фармрадар и обновите страницу.");
            }
            if (!response.ok) throw Error(result.error || "Ошибка при составлении отчёта (HTTP " + response.status + ")");
            summary.textContent = result.summary;
          } catch (error) {
            summary.textContent = error.message;
            summarize.disabled = false;
          }
        });
        report.append(summarize,summary);
      }
      loaded = true;
    } catch (error) {
      if (reportId !== id) return;
      report.textContent = error.message;
      button.hidden = false;
    } finally {
      if (pending === id) {pending = null; button.disabled = false;}
    }
  }
  button.addEventListener("click", loadDetails);
  detail.append(links,button,report);
  return {detail, loadDetails};
}

function showAliasStatus(text) {
  const status = $("query-aliases");
  status.textContent = text;
  status.hidden = !text;
}

function aliasesFor(value, bounds) {
  if (!bounds.since || !bounds.through || selectedCard) return null;
  if (aliasLookup?.query === value) return aliasLookup;
  aliasLookup = null;
  if (!/\p{L}/u.test(value)) return null;
  const lookup = {query:value, result:null};
  lookup.pending = fetch("/api/search/aliases", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify({q:value})
  }).then(async response => {
    const data = await response.json();
    if (!response.ok || !Array.isArray(data.aliases)) {
      throw Error(data.error || "Не удалось получить варианты названия");
    }
    return data;
  }).catch(error => ({aliases:[], error:error.message}))
    .then(result => {lookup.result = result;});
  aliasLookup = lookup;
  return lookup;
}

async function fetchMatches(params, signal) {
  const response = await fetch("/api/search?"+params,{signal,cache:"no-store"});
  const data = await response.json();
  if (!response.ok) throw Error(data.error || "Ошибка локальной базы");
  return data;
}

function showMatches(data, start, replaceRows = true) {
  if (replaceRows) {
    $("list").querySelectorAll("details").forEach(card => card.remove());
    $("list").append(...data.items.map(cardFor));
  }
  const count = data.items.length;
  markResults(count,data.total,count ? (start+1)+"–"+(start+count)+" из "+data.total : "Найдено 0");
}

async function applySearch(start=0) {
  clearTimeout(searchTimer);
  showAliasStatus("");
  offset = start;
  $("search-error").hidden = true;
  // Изменение даже ошибочного периода отменяет выдачу прежнего запроса.
  if (request) request.abort();
  request = null;
  $("period-error").textContent = "";
  $("load-period").hidden = true;
  $("clear-period").hidden = !sinceInput.value && !throughInput.value;
  let bounds;
  try {
    bounds = dateRange(sinceInput.value, throughInput.value);
  } catch (error) {
    $("period-error").textContent = error.message;
    for (const id of ["list","empty","pager"]) $(id).hidden = true;
    $("status").textContent = "";
    return;
  }
  $("load-period").hidden = !(local && bounds.since && bounds.through);
  if (!local) {
    // В автономном выпуске применяем те же точные даты и обе включительные
    // границы, что и в SQLite. Числа даты не участвуют в поиске слов.
    const dates = [];
    let remaining;
    try {
      remaining = query.value.replace(/(?<![\p{L}\p{N}_])(\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{4})(?![\p{L}\p{N}_])/gu, token => {
        dates.push(isoDay(token));
        return " ";
      });
    } catch (error) {
      for (const id of ["list","empty","pager"]) $(id).hidden = true;
      $("status").textContent = "";
      $("clear").hidden = false;
      $("search-error").textContent = error.message;
      $("search-error").hidden = false;
      return;
    }
    const term = normalize(remaining);
    const words = term ? term.split(/\s+/) : [];
    let count = 0;
    for (const {card, date, text} of preview) {
      card.hidden = (country.value && card.dataset.country !== country.value) ||
        (kind.value && card.dataset.kind !== kind.value) ||
        (bounds.since && date < bounds.since) || (bounds.through && date > bounds.through) ||
        !dates.every(wanted => wanted === date) ||
        !words.every(word => text.includes(word));
      if (card.hidden) card.open = false;
      else count++;
    }
    markResults(count,count,"Показано "+count+" из "+preview.length);
    return;
  }
  // Более старый ответ может прийти после нового фильтра. Отменяем прежний
  // запрос и сверяем контроллер перед заменой списка, сохраняя порядок выдачи.
  const controller = new AbortController();
  request = controller;
  const params = new URLSearchParams({q:query.value,country:countries[country.value] || "",kind:kind.value,
    ...bounds,limit:String(pageSize),offset:String(offset)});
  if (selectedCard) params.set("card",selectedCard.id);
  const lookup = aliasesFor(query.value.trim(), bounds);
  $("status").textContent = "Поиск в локальной базе…";
  try {
    let data;
    if (lookup && !lookup.result) {
      showAliasStatus("Подбираем алиасы через Qwen…");
      data = await fetchMatches(params, controller.signal);
      if (controller !== request) return;
      showMatches(data, start);
      $("pager").hidden = true;
      await lookup.pending;
      if (controller !== request) return;
    }
    const displayed = data;
    const {aliases = [], queried, error} = lookup?.result || {};
    if (!data || aliases.length) {
      for (const name of aliases) params.append("alias", name);
      data = await fetchMatches(params, controller.signal);
    }
    if (controller !== request) return;
    showMatches(data, start, data !== displayed);
    showAliasStatus(error ? "Поиск по локальным названиям. "+error :
      aliases.length ? "Алиасы Qwen · "+aliases.join(", ") :
      queried ? "Qwen · 0 дополнительных алиасов" : "");
  } catch (error) {
    if (controller !== request || error.name === "AbortError") return;
    for (const id of ["list","empty","pager"]) $(id).hidden = true;
    $("clear").hidden = false;
    $("status").textContent = "";
    showAliasStatus("");
    $("search-error").textContent = "Поиск не выполнен. "+error.message;
    $("search-error").hidden = false;
  }
}

function resetSearch({run = true} = {}) {
  selectedCard = null;
  form.reset();
  country.value = kind.value = "";
  clearPeriodInputs();
  preview.forEach(({card}) => {card.open = false;});
  if (run) {
    applySearch();
    query.focus();
  }
}

async function showAbout() {
  $("about").showModal();
  if (!local) return;
  await showSources();
}

async function showSources() {
  const panel = $("coverage");
  panel.textContent = "Читаем журнал источников…";
  try {
    const response = await fetch("/api/sources", {cache:"no-store"});
    if (!response.ok) throw Error();
    const sources = await response.json();
    const states = {complete:"Выборка обработана",partial:"Частичное покрытие",
      unavailable:"Недоступно",interrupted:"Сбор прерван",running:"Идёт загрузка",
      restart_required:"Требуется повтор"};
    panel.replaceChildren();
    for (const source of sources) {
      const link = el("a",source.name);
      link.href = source.url;
      const title = el("h3");
      title.append(link);
      const modes = {registry:"Реестр Минздрава", api:"API",
        publication:"Публикации и файлы", import:"Импорт выгрузки"};
      const mode = modes[source.mode];
      const latest = source.latest;
      const status = latest ? states[latest.status] :
        source.mode === "import" ? "Ожидается импорт" : "Ещё не проверялся";
      panel.append(title, el("p", [labels[source.country], mode, status,
        Number.isInteger(source.indexed) && "Записей в каталоге: " + source.indexed,
        latest && displayScope(latest.scope), latest && latest.note].filter(Boolean).join(" · ")));
    }
  } catch {
    panel.textContent = "Не удалось прочитать журнал источников.";
  }
}

$("import-index").addEventListener("change", async event => {
  const input = event.currentTarget;
  const file = input.files[0];
  if (!file) return;
  const status = $("import-status");
  input.disabled = true;
  status.textContent = "Импортируем метаданные…";
  try {
    const response = await fetch("/api/import", {
      method:"POST", headers:{"Content-Type":"application/json"}, body:file
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error);
    status.textContent = "Обработано записей: " + result.records;
    await Promise.all([showSources(), applySearch()]);
  } catch (error) {
    status.textContent = "Ошибка импорта. " + error.message;
  } finally {
    input.disabled = false;
    input.value = "";
  }
});

form.addEventListener("submit", event => {
  event.preventDefault();
  if (selectedCard?.kind !== "disease") selectedCard = null;
  if (aliasLookup?.result?.error) aliasLookup = null;
  applySearch();
});
query.addEventListener("input", event => {
  clearTimeout(searchTimer);
  if (request) request.abort();
  request = null;
  if (aliasLookup?.query !== query.value.trim()) aliasLookup = null;
  showAliasStatus("");
  if (selectedCard?.kind !== "disease") selectedCard = null;
  if (!query.value) applySearch();
  else if (local && !event.isComposing) searchTimer = setTimeout(applySearch, 450);
});
for (const field of [country,kind]) field.addEventListener("change", () => applySearch());
$("load-period").addEventListener("click", async () => {
  const bounds = dateRange(sinceInput.value, throughInput.value);
  const caption = displayDay(bounds.since) + " – " + displayDay(bounds.through);
  const status = $("load-status"), button = $("load-period");
  button.disabled = true;
  status.textContent = caption + " · Проверяем покрытие и загружаем недостающие дни…";
  try {
    const response = await fetch("/api/period", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({...bounds, kind:kind.value, country:countries[country.value] || ""})
    });
    const data = await response.json();
    if (!response.ok) throw Error(data.error || "Ошибка загрузки");
    const message = data.runs.length ? "Новых срезов: " + data.runs.length +
      (Number.isInteger(data.records) ? ", записей в них: " + data.records : "") + "." : "Новых срезов нет.";
    status.textContent = caption + " · " + (data.errors.length
      ? message + " " + data.errors.map(e => [e.source, e.scope && displayScope(e.scope), e.error].filter(Boolean).join(" — ")).join(" · ")
      : data.runs.length ? message : "Подключённые источники уже проверены за этот период. Данные взяты из базы.");
    await applySearch();
  } catch (error) {
    status.textContent = caption + " · " + error.message;
  } finally {
    button.disabled = false;
  }
});

function clearPeriodInputs() {
  for (const field of [sinceInput,throughInput]) {
    field.value = "";
    $(field.id+"-picker").value = "";
  }
}

for (const field of [sinceInput,throughInput]) {
  const picker = $(field.id+"-picker");
  picker.addEventListener("change", () => {
    field.value = displayDay(picker.value);
    applySearch();
  });
  function acceptDate() {
    try {
      const iso = isoDay(field.value);
      picker.value = iso;
      field.value = displayDay(iso);
    } catch {
      picker.value = "";
    }
    applySearch();
  }
  field.addEventListener("change",acceptDate);
  field.addEventListener("keydown", e => {
    if (e.key === "Enter") { e.preventDefault(); acceptDate(); }
  });
  // Применяем полную дату во время ввода, без дополнительной кнопки.
  field.addEventListener("input", () => {
    if (!field.value || /^\d{1,2}[./]\d{1,2}[./]\d{4}$/.test(field.value)) acceptDate();
  });
}
$("clear-period").addEventListener("click", () => {
  clearPeriodInputs();
  applySearch();
  sinceInput.focus();
});
for (const button of document.querySelectorAll("[data-query]")) {
  button.addEventListener("click", () => {selectedCard = null; query.value = button.dataset.query; applySearch();});
}
$("clear").addEventListener("click",resetSearch);
$("reset").addEventListener("click",resetSearch);
$("prev").addEventListener("click",() => applySearch(Math.max(0,offset-pageSize)));
$("next").addEventListener("click",() => applySearch(offset+pageSize));
$("open-about").addEventListener("click",showAbout);
if (local) {
  country.add(new Option("Россия","Россия"));
  document.querySelector(".intro").textContent = "Клинические исследования и регистрационные события в России, США, Японии и Китае.";
  $("empty").querySelector("strong").textContent = "В каталоге совпадений нет";
  $("reset").textContent = "Показать весь каталог";
  $("about-title").textContent = "Источники и охват";
  $("open-about").lastChild.textContent = "Источники и охват";
  $("historical-about").hidden = true;
  $("coverage").hidden = false;
  $("import-panel").hidden = false;
  $("date-column").textContent = "Дата";
}
if (local || demo) applySearch();
