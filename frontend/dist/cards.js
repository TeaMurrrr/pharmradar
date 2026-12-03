"use strict";

const directory = $("cards");
const cardKind = $("card-kind");
const cardQuery = $("card-query");
const directoryStatus = $("cards-status");
const cardDetail = $("card-detail");
const cardList = $("card-list");
let directoryOffset = 0;
let directoryVersion = 0;

async function cardRequest(path, data) {
  const response = await fetch("/api/cards" + path, data === undefined ? {
    cache: "no-store"
  } : {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.error);
  return result;
}

async function listDirectory(start = 0) {
  const version = ++directoryVersion;
  directoryOffset = start;
  directoryStatus.textContent = "Читаем справочник…";
  cardDetail.replaceChildren();
  cardList.replaceChildren();
  $("cards-pager").hidden = true;
  const params = new URLSearchParams({kind: cardKind.value, q: cardQuery.value, offset: start});
  try {
    const cards = await cardRequest("?" + params);
    if (version !== directoryVersion) return;
    directoryStatus.textContent = cards.length ? "" : "Карточки не найдены.";
    for (const card of cards) {
      const row = el("li");
      const button = el("button", card.name, "text-button");
      button.addEventListener("click", () => showDirectoryCard(card));
      row.append(button);
      cardList.append(row);
    }
    $("cards-pager").hidden = start === 0 && cards.length < 50;
    $("cards-prev").disabled = start === 0;
    $("cards-next").disabled = cards.length < 50;
  } catch (error) {
    if (version === directoryVersion) directoryStatus.textContent = error.message;
  }
}

async function openCard(id, createDossier = false) {
  if (!directory.open) directory.showModal();
  const version = ++directoryVersion;
  cardList.replaceChildren();
  cardDetail.replaceChildren();
  $("cards-pager").hidden = true;
  directoryStatus.textContent = "Открываем карточку…";
  try {
    const card = await cardRequest("/" + id);
    if (version === directoryVersion) {
      showDirectoryCard(card);
      if (createDossier && card.kind === "drug") cardDetail.querySelector('[data-action="dossier"]').click();
    }
  } catch (error) {
    if (version === directoryVersion) directoryStatus.textContent = error.message;
  }
}

function searchCardEvents(card) {
  query.value = "";
  selectedCard = card;
  if (directory.open) directory.close();
  applySearch();
}

function showDirectoryCard(card) {
  ++directoryVersion;
  directoryStatus.textContent = "";
  cardKind.value = card.kind;
  cardList.replaceChildren();
  $("cards-pager").hidden = true;
  const events = el("button", "Показать связанные события", "outline");
  events.addEventListener("click", () => searchCardEvents(card));
  const status = el("p");
  status.setAttribute("role", "status");
  const form = el("form", "", "card-form");
  const options = el("fieldset");
  options.hidden = true;
  options.append(el("legend", "Варианты названия"));
  const manual = el("input");
  manual.id = "manual-alias";
  manual.maxLength = 240;
  const manualLabel = el("label", "Добавить алиас вручную");
  manualLabel.htmlFor = manual.id;
  const suggest = el("button", "Варианты написания", "outline");
  suggest.type = "button";
  const save = el("button", "Сохранить проверенные алиасы", "primary");
  async function getSuggestions() {
    suggest.disabled = true;
    status.textContent = "Проверяем написания…";
    try {
      const data = await cardRequest("/" + card.id + "/suggest", {});
      options.replaceChildren(el("legend", "Отметьте проверенные варианты"));
      for (const value of data.aliases) {
        const label = el("label", "", "alias-option");
        const check = el("input");
        check.type = "checkbox";
        check.value = value;
        label.append(check, document.createTextNode(value));
        options.append(label);
      }
      options.hidden = data.aliases.length === 0;
      status.textContent = data.aliases.length ? "" : "Новых вариантов нет.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      suggest.disabled = false;
    }
  }
  suggest.addEventListener("click", getSuggestions);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const aliases = Array.from(options.querySelectorAll(":checked"), item => item.value);
    if (manual.value.trim()) aliases.push(manual.value.trim());
    if (!aliases.length) {
      status.textContent = "Введите алиас или отметьте проверенный вариант.";
      return;
    }
    save.disabled = true;
    try {
      const updated = await cardRequest("/" + card.id + "/aliases", {aliases});
      if (form.isConnected) {
        showDirectoryCard(updated);
        directoryStatus.textContent = "Алиасы сохранены.";
      }
      if (query.value || selectedCard) applySearch(offset);
    } catch (error) {
      status.textContent = error.message;
    } finally {
      save.disabled = false;
    }
  });
  form.append(suggest);
  form.append(options, manualLabel, manual, save);
  cardDetail.replaceChildren(
    el("h3", card.name), el("p", card.aliases.length
      ? "Алиасы · " + card.aliases.join(", ") : "Алиасы ещё не добавлены."),
    events
  );
  if (card.kind === "drug") cardDetail.append(dossierDraft(card));
  if (card.kind === "drug") cardDetail.append(dossierSources(card));
  cardDetail.append(form, status);
}

async function requestDossier(card, params, progress) {
  const response = await fetch("/api/cards/" + card.id + "/dossier", {
    method: "POST",
    headers: {"Content-Type": "application/json", "Accept": "application/x-ndjson"},
    body: JSON.stringify(params)
  });
  if (!response.ok) {
    const data = await response.json();
    throw Error(data.error || "Не удалось начать сборку");
  }
  if (!response.headers.get("Content-Type")?.includes("application/x-ndjson")) {
    return await response.json();
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "", result;
  function consume(line) {
    if (!line.trim()) return;
    const event = JSON.parse(line);
    if (event.type === "progress") progress(event.message);
    if (event.type === "error") throw Error(event.message);
    if (event.type === "result") result = event.data;
  }
  try {
    while (true) {
      const {value, done} = await reader.read();
      buffer += decoder.decode(value, {stream: !done});
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) consume(line);
      if (done) break;
    }
    consume(buffer);
    if (!result) throw Error("Сборка прервалась до получения отчёта. Повторите запрос.");
    return result;
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

function dossierDraft(card, period = () => dateRange(sinceInput.value, throughInput.value), diseaseQuery = "") {
  if (card.kind !== "drug") return el("p", "Для досье выберите препарат.");
  const panel = el("section", "", "dossier-builder");
  const button = el("button", card.kind === "drug" ? "Выбрать показание" : "Составить досье", "primary");
  button.dataset.action = "dossier";
  button.type = "button";
  const status = el("p");
  status.setAttribute("role", "status");
  const content = el("div", "", "event-report");
  const choices = el("div", "", "dossier-indications");
  let indicationId = null;
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const bounds = period();
      if (!bounds.since || !bounds.through) throw Error("Задайте период «С» и «По» в поиске событий.");
      if (card.kind === "drug" && indicationId === null) {
        status.textContent = "Ищем показания в локальном каталоге…";
        const options = await cardRequest("/" + card.id + "/indications");
        choices.replaceChildren();
        button.hidden = options.length > 0;
        for (const option of options) {
          const group = el("section", "", "dossier-indication");
          group.append(el("h3", option.card.name));
          const choose = el("button", "Выбрать показание", "outline");
          choose.type = "button";
          choose.addEventListener("click", () => {
            if (button.disabled) return;
            indicationId = option.card.id;
            choices.replaceChildren(el("h3", card.name),
              el("p", "Показание · " + option.card.name));
            choices.classList.add("is-selected");
            button.hidden = false;
            button.textContent = "Составить досье";
            const change = el("button", "Изменить показание", "outline");
            change.type = "button";
            change.addEventListener("click", () => {
              if (button.disabled) return;
              indicationId = null;
              choices.classList.remove("is-selected");
              button.textContent = "Выбрать показание";
              content.replaceChildren();
              button.click();
            });
            choices.append(change);
            status.textContent = "Показание выбрано. Можно начать сборку.";
            button.focus();
          });
          const evidence = el("details");
          evidence.append(el("summary", "Основания связи"));
          for (const proof of option.evidence) {
            evidence.append(el("p", (proof.kind_label || "Основание") + " · " + (proof.event_label || proof.source) + " · " + (proof.country || "") + " · " +
              (proof.published || proof.event_date || "Дата неизвестна") + " · " + proof.basis));
            const verify = el("button", "Проверить подробности источника", "outline");
            verify.type = "button";
            const verification = el("p");
            verify.addEventListener("click", async () => {
              verify.disabled = true;
              verification.textContent = "Загружаем подробности источника…";
              try {
                const response = await fetch("/api/records/" + proof.id + "/report", {cache:"no-store"});
                const report = await response.json();
                if (!response.ok) throw Error(report.error);
                const names = [card.name, ...(card.aliases || [])].map(n => n.normalize("NFKC").toLowerCase());
                const roles = (report.intervention_roles || []).filter(r => names.includes(r.name.normalize("NFKC").toLowerCase()));
                verification.textContent = roles.length
                  ? roles.map(r => r.role + " · " + r.groups.join(", ") + " · актуальная версия " + (r.version_date || "дата неизвестна") + " · " + r.path).join("\n")
                  : "Роль или показание не подтверждены структурированными данными. Откройте первоисточник.";
              } catch (error) {
                verification.textContent = error.message || "Источник недоступен.";
              } finally {
                verify.disabled = false;
              }
            });
            evidence.append(verify, verification);
            for (const link of proof.links || []) {
              if (!/^https?:\/\//i.test(link.url)) continue;
              const a = el("a", link.title || "Источник");
              a.href = link.url;
              a.target = "_blank";
              a.rel = "noopener noreferrer";
              evidence.append(a);
            }
          }
          group.append(el("p", "Связанных источников · " + option.evidence.length), choose, evidence);
          choices.append(group);
        }
        if (!options.length) button.textContent = "Повторить поиск показаний";
        status.textContent = options.length
          ? "Выберите заболевание или его форму для досье."
          : "В локальном каталоге нет связанных показаний. Требуется уточнить данные.";
        return;
      }
      status.textContent = "Собираем досье и загружаем материалы источников…";
      const data = await requestDossier(card, {...bounds, disease_query: diseaseQuery, ...(indicationId === null ? {} : {indication_id: indicationId})}, message => { status.textContent = message; });
      content.replaceChildren(dossierReport(data));
      status.textContent = "Черновик готов · событий " + data.event_count;
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  panel.append(choices, status, button, content);
  return panel;
}

function dossierReport(data) {
  const panel = el("article", "", "dossier-document");
  const report = data.report;
  if (!report) throw Error("Обновите локальный сервер для отчёта по Word-шаблону.");
  panel.append(el("h3", report.title), el("p", report.period),
    el("p", report.message), el("p", report.note));
  const format = el("select");
  format.setAttribute("aria-label", "Формат досье");
  for (const [value, label] of [["xlsx", "Excel — основной"], ["docx", "Word — дополнительно"]]) {
    const option = el("option", label); option.value = value; format.append(option);
  }
  const download = el("button", "Скачать Excel", "primary");
  format.addEventListener("change", () => { download.textContent = format.value === "xlsx" ? "Скачать Excel" : "Скачать Word"; });
  download.type = "button";
  const downloadStatus = el("p");
  downloadStatus.setAttribute("role", "status");
  let cohortDirty = false;
  download.addEventListener("click", async () => {
    if (cohortDirty) return;
    download.disabled = true;
    try {
      const response = await fetch(format.value === "xlsx" ? "/api/dossier/export.xlsx" : "/api/dossier/export", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify(report)
      });
      if (!response.ok) {
        const error = await response.json();
        throw Error(error.error || "Не удалось создать Файл досье");
      }
      const url = URL.createObjectURL(await response.blob());
      const a = el("a");
      a.href = url;
      a.download = "pharmradar-dossier." + format.value;
      panel.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      downloadStatus.textContent = "Файл досье подготовлен.";
    } catch (error) {
      downloadStatus.textContent = error.message;
    } finally {
      download.disabled = cohortDirty;
    }
  });
  panel.append(format, download, downloadStatus);
  panel.append(cohortEditor(data, panel, () => {
    cohortDirty = true;
    download.disabled = true;
    downloadStatus.textContent = "Сценарий изменён. Перед выгрузкой отчёта пересчитайте когорту.";
  }));
  panel.append(dossierWorkbook(report));
  return panel;
}

function dossierSources(card) {
  const panel = el("section");
  const button = el("button", "Основания досье", "outline");
  button.type = "button";
  const list = el("ol");
  const message = el("p");
  message.setAttribute("role", "status");
  let next = 0;
  let bounds;
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      bounds = bounds || dateRange(sinceInput.value, throughInput.value);
      const params = new URLSearchParams({...bounds, offset: next});
      const data = await cardRequest("/" + card.id + "/dossier-sources?" + params);
      for (const event of data.events) {
        const row = el("li");
        row.append(el("strong", event.title));
        for (const proof of event.proofs) {
          const info = el("details");
          info.append(el("summary", [proof.source, proof.key, labels[proof.country]].join(" · ")));
          info.append(el("p", "Публикация: " + (displayDay(proof.published) || "не указана")
            + " · Событие: " + (displayDay(proof.event_date) || "дата не указана")));
          info.append(el("p", "Версия " + proof.id + " · Срез " + proof.run
            + " · Получено " + displayTime(proof.retrieved) + " · SHA-256 " + proof.sha));
          for (const link of proof.links) {
            const a = el("a", link.title);
            a.href = link.url;
            info.append(a, el("br"));
          }
          row.append(info);
        }
        list.append(row);
      }
      next += data.events.length;
      const period = [data.since && "с " + displayDay(data.since),
        data.through && "по " + displayDay(data.through)].filter(Boolean).join(" ");
      message.textContent = "Текущие версии каталога · " + (period || "за все даты")
        + " · Событий: " + next + " из " + data.total;
      button.hidden = next >= data.total;
      button.textContent = "Показать ещё";
    } catch (error) {
      message.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  panel.append(message, list, button);
  return panel;
}

function setupDossierMenu() {
  const dialog = $("dossier");
  const form = $("dossier-form");
  const status = $("dossier-status");
  const results = $("dossier-results");
  let version = 0;
  function invalidate() {
    ++version;
    results.replaceChildren();
    status.textContent = "";
  }
  form.addEventListener("input", invalidate);
  $("dossier-kind").addEventListener("change", () => {
    const drug = $("dossier-kind").value === "drug";
    $("dossier-query-label").textContent = drug
      ? "Название препарата или код разработки" : "Заболевание или его форма";
    $("dossier-query").placeholder = drug ? "Например, ARV-766" : "Например, рак предстательной железы";
    form.querySelector(".dossier-period-note").textContent = drug
      ? "Период обнаружения событий. После выбора препарата укажите заболевание для досье."
      : "Период обнаружения событий. Можно выбрать общее заболевание или отдельную форму.";
  });
  dialog.addEventListener("close", invalidate);
  $("open-dossier").hidden = false;
  $("open-dossier").addEventListener("click", () => {
    $("dossier-since").value = sinceInput.value;
    $("dossier-through").value = throughInput.value;
    invalidate();
    dialog.showModal();
    $("dossier-query").focus();
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    invalidate();
    const current = version;
    const submit = form.querySelector('button');
    try {
      const bounds = dateRange($("dossier-since").value, $("dossier-through").value);
      if (!bounds.since || !bounds.through) throw Error("Укажите обе даты периода.");
      const kind = $("dossier-kind").value;
      const name = $("dossier-query").value.trim();
      if (!name) throw Error("Введите название заболевания или препарата.");
      submit.disabled = true;
      status.textContent = "Ищем карточки…";
      const params = new URLSearchParams({kind, q: name});
      const cards = await cardRequest("?" + params);
      if (current !== version) return;
      async function select(card, diseaseQuery = "") {
        if (current !== version) return;
        const draft = dossierDraft(card, () => bounds, diseaseQuery);
        results.replaceChildren(draft);
        status.textContent = card.name;
        draft.querySelector('[data-action="dossier"]').click();
      }
      const variants = el("details");
      if (kind === "disease" && cards.length) {
        const all = el("button", "Составить общее досье · " + name, "primary");
        all.type = "button";
        all.addEventListener("click", () => select({...cards[0], name}, name));
        results.append(all, variants);
        variants.append(el("summary", "Выбрать отдельную форму"));
      }
      for (const card of cards) {
        const choose = el("button", (kind === "drug" ? "Выбрать препарат · " : "Выбрать форму · ") + card.name, "outline");
        choose.type = "button";
        choose.addEventListener("click", () => select(card));
        if (kind === "disease") variants.append(choose);
        else results.append(choose);
      }
      status.textContent = cards.length ? (kind === "disease"
        ? "Общее досье охватывает формы, найденные по названию и сохранённым алиасам."
        : "Выберите объект досье.") : "Карточка ещё не создана.";
      if (!cards.length) {
        const create = el("button", kind === "drug" ? "Создать карточку препарата" : "Создать карточку и составить досье", "primary");
        create.type = "button";
        create.addEventListener("click", async () => {
          create.disabled = true;
          try {
            const card = await cardRequest("", {kind, name});
            await select(card);
          } catch (error) {
            if (current === version) status.textContent = error.message;
            create.disabled = false;
          }
        });
        results.append(create);
      }
    } catch (error) {
      if (current === version) status.textContent = error.message;
    } finally {
      submit.disabled = false;
    }
  });
}

if (local) {
  setupDossierMenu();
  $("pick-disease").hidden = false;
  $("pick-disease").addEventListener("click", () => {
    cardKind.value = "disease";
    cardQuery.value = "";
    directory.showModal();
    listDirectory();
  });
  $("open-cards").hidden = false;
  $("open-cards").addEventListener("click", () => {
    directory.showModal();
    listDirectory();
  });
  $("cards-search").addEventListener("submit", event => {
    event.preventDefault();
    listDirectory();
  });
  cardKind.addEventListener("change", () => listDirectory());
  $("cards-prev").addEventListener("click", () => listDirectory(directoryOffset - 50));
  $("cards-next").addEventListener("click", () => listDirectory(directoryOffset + 50));
  $("new-card").addEventListener("click", async event => {
    const name = cardQuery.value.trim();
    if (!name) {
      directoryStatus.textContent = "Введите название карточки.";
      cardQuery.focus();
      return;
    }
    const button = event.currentTarget;
    button.disabled = true;
    const version = ++directoryVersion;
    try {
      const card = await cardRequest("", {kind: cardKind.value, name});
      if (version === directoryVersion) showDirectoryCard(card);
    } catch (error) {
      if (version === directoryVersion) directoryStatus.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
}


function cohortEditor(data, panel, onDirty = () => {}) {
  const revision = cohortRevision();
  const box = el("details");
  box.append(el("summary", "Рассчитать российскую когорту"));
  const draftKey = cohortDraftKey(data);
  let draftMessage = "";
  if (!data.cohortScenario && draftKey) {
    try {
      const raw = localStorage.getItem(draftKey);
      if (raw) {
        data.cohortScenario = cohortDraft(JSON.parse(raw));
        draftMessage = "Восстановлен черновик ввода. Проверьте источники и пересчитайте: сохранённые значения ещё не включены в отчёт.";
      }
    } catch (_) { draftMessage = "Не удалось прочитать сохранённый черновик."; }
  }
  const form = el("form");
  function field(parent, title, type = "text") {
    const label = el("label", title);
    const input = el("input");
    input.type = type;
    input.required = true;
    label.append(input);
    parent.append(label);
    return input;
  }
  form.append(el("p", "Все доли относятся к предыдущей группе, одному году и территории РФ. Значения не подставляются из Qwen."));
  const population = field(form, "Исходная национальная группа пациентов");
  const count = field(form, "Численность", "number");
  count.min = "0"; count.step = "1";
  const year = field(form, "Год", "number");
  year.min = "1900"; year.max = "2100";
  const source = field(form, "Источник численности: документ, ссылка, таблица");
  const measureLabel = el("label", "Вид численности");
  const measure = el("select");
  for (const [value, title] of [["annual_flow", "Новые подходящие пациенты за год"], ["point_prevalence", "Пациенты на определённую дату"]]) {
    const option = el("option", title); option.value = value; measure.append(option);
  }
  measureLabel.append(measure); form.append(measureLabel);
  const steps = el("div"), fields = [];
  const add = el("button", "Добавить переход"); add.type = "button";
  function addStep() {
    if (fields.length >= 20) return;
    const group = el("fieldset"); group.append(el("legend", "Переход " + (fields.length + 1)));
    const name = field(group, "Следующая группа");
    const fraction = field(group, "Доля от предыдущей группы (0–1)", "number");
    fraction.min = "0"; fraction.max = "1"; fraction.step = "any";
    const reference = field(group, "Источник и основание применимости доли");
    const remove = el("button", "Удалить переход"); remove.type = "button";
    const entry = {name, fraction, reference, group};
    remove.addEventListener("click", () => {
      fields.splice(fields.indexOf(entry), 1); group.remove();
      fields.forEach((f, i) => { f.group.querySelector("legend").textContent = "Переход " + (i + 1); });
      changed();
    });
    group.append(remove);
    fields.push(entry); steps.append(group);
  }
  add.addEventListener("click", () => { addStep(); changed(); }); addStep();
  form.append(steps, add);
  const reviewed = field(form, "Подтверждаю сверку источников, знаменателей и применимости долей", "checkbox");
  const submit = el("button", "Пересчитать и включить в отчёт"); submit.type = "submit";
  const status = el("p"); status.setAttribute("role", "status");
  status.textContent = draftMessage || data.cohortDraftMessage || "";
  const forget = el("button", "Удалить сохранённый черновик");
  forget.type = "button";
  forget.addEventListener("click", () => {
    try {
      if (draftKey) localStorage.removeItem(draftKey);
      status.textContent = "Сохранённый черновик удалён. Открытый расчёт сохранён до закрытия страницы.";
    } catch (_) { status.textContent = "Не удалось удалить черновик."; }
  });
  function changed() {
    revision.change(); reviewed.checked = false; onDirty();
    status.textContent = "Входы изменены. Проверьте доли относительно предыдущей группы и повторите расчёт.";
  }
  form.addEventListener("input", event => {
    if (event.target !== reviewed) changed();
  });
  function readDraft() {
    return cohortDraft({base: {population: population.value,
      count: count.value, year: year.value, measure: measure.value,
      source: source.value}, steps: fields.map(f => ({population: f.name.value,
      fraction: f.fraction.value, source: f.reference.value}))});
  }
  const save = el("button", "Сохранить черновик сценария");
  save.type = "button";
  save.addEventListener("click", () => {
    try {
      if (!draftKey) throw Error("Нет идентификатора карточки: сохранение недоступно.");
      const draft = readDraft();
      localStorage.setItem(draftKey, JSON.stringify(draft));
      data.cohortScenario = draft;
      status.textContent = "Черновик сохранён в этом браузере. Расчёт и Отчёт не изменены; для применения нужен пересчёт.";
    } catch (error) { status.textContent = "Черновик не сохранён: " + error.message; }
  });
  const exportDraft = el("button", "Скачать сценарий"); exportDraft.type = "button";
  exportDraft.addEventListener("click", () => {
    try {
      const file = {format: "pharmradar-cohort-v1", context: cohortFileContext(data), draft: readDraft()};
      const url = URL.createObjectURL(new Blob([JSON.stringify(file, null, 2)], {type: "application/json"}));
      const a = el("a"); a.href = url; a.download = "pharmradar-cohort.json";
      box.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      status.textContent = "Сценарий выгружен. Файл содержит ввод и ссылки, без отчёта и подтверждения сверки.";
    } catch (error) { status.textContent = error.message; }
  });
  const importLabel = el("label", "Загрузить сценарий из файла (заменяет поля формы)");
  const importFile = el("input"); importFile.type = "file"; importFile.accept = ".json,application/json";
  importLabel.append(importFile);
  importFile.addEventListener("change", async () => {
    const file = importFile.files[0]; if (!file) return;
    const before = revision.current();
    try {
      if (file.size > 200000) throw Error("Сценарий превышает 200 КБ");
      const draft = readCohortFile(await file.text(), data);
      if (!revision.accepts(before)) throw Error("Поля изменились во время чтения файла. Повторите загрузку.");
      fillDraft(draft); changed();
      status.textContent = "Сценарий загружен в форму. Проверьте источники, сохраните черновик или пересчитайте. Отчёт пока не изменён.";
    } catch (error) { status.textContent = "Сценарий не загружен: " + error.message; }
    finally { importFile.value = ""; }
  });
  form.append(save, exportDraft, importLabel, submit, forget, status);
  form.addEventListener("submit", async event => {
    event.preventDefault(); submit.disabled = true;
    const requestRevision = revision.current();
    try {
      const common = {year: Number(year.value), measure: measure.value, territory: "RU", status: reviewed.checked ? "reviewed" : "unverified"};
      let parent = population.value.trim();
      const scenario = {base: {...common, population: parent, count: Number(count.value), source: source.value.trim(), unit: "patients", coverage: "national"}, steps: fields.map(f => {
        const step = {...common, parent, population: f.name.value.trim(), fraction: Number(f.fraction.value), source: f.reference.value.trim()};
        parent = step.population; return step;
      })};
      const response = await fetch("/api/cohort/estimate", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(scenario)});
      const result = await response.json();
      if (!response.ok) throw Error(result.error || "Ошибка расчёта");
      if (!revision.accepts(requestRevision)) throw Error("Входы изменились во время расчёта. Повторите пересчёт.");
      data.cohortScenario = scenario;
      try {
        if (draftKey) localStorage.setItem(draftKey, JSON.stringify(cohortDraft(scenario)));
        data.cohortDraftMessage = draftKey ? "Ввод сохранён в этом браузере для выбранного препарата, показания и периода." : "Нет идентификатора карточки: ввод доступен только на этой странице.";
      } catch (_) { data.cohortDraftMessage = "Расчёт выполнен, но браузер не сохранил черновик."; }
      const original = data.cohortOriginalRows || data.report.cases[0].rows;
      data.cohortOriginalRows = original;
      data.report.cases[0].rows = original.filter(r => r[0] !== "Расчёт целевой когорты").concat(result.rows);
      panel.replaceWith(dossierReport(data));
    } catch (error) { status.textContent = error.message; }
    finally { submit.disabled = false; }
  });
  function fillDraft(saved) {
    population.value = saved.base.population; count.value = saved.base.count;
    year.value = saved.base.year; source.value = saved.base.source;
    measure.value = saved.base.measure; reviewed.checked = false;
    while (fields.length > saved.steps.length) fields.pop().group.remove();
    while (fields.length < saved.steps.length) addStep();
    saved.steps.forEach((s, i) => {
      fields[i].name.value = s.population; fields[i].fraction.value = s.fraction;
      fields[i].reference.value = s.source;
    });
  }
  if (data.cohortScenario) fillDraft(data.cohortScenario);
  box.append(form);
  return box;
}


function cohortDraftKey(data) {
  if (data.card?.id == null) return null;
  return "pharmradar:cohort:v1:" + JSON.stringify([
    data.card.kind, data.card.id, data.indication?.id ?? null,
    data.since, data.through,
    (data.scope_cards || []).map(c => String(c.id)).sort()
  ]);
}

function cohortDraft(value) {
  if (!value || typeof value !== "object" || !value.base ||
      !Array.isArray(value.steps) || value.steps.length > 20) throw Error("Неверный черновик");
  const text = v => {
    if (typeof v !== "string" || v.length > 4000) throw Error("Неверное поле");
    return v;
  };
  const number = v => {
    // Черновик хранит пустое поле отдельно от нуля и не запускает расчёт.
    if (typeof v === "string" && v.length <= 100 &&
        (v.trim() === "" || Number.isFinite(Number(v)))) return v;
    if (typeof v !== "number" || !Number.isFinite(v)) throw Error("Неверное число");
    return v;
  };
  const base = {population: text(value.base.population), count: number(value.base.count),
    year: number(value.base.year), measure: text(value.base.measure), source: text(value.base.source)};
  const steps = value.steps.map(s => ({population: text(s.population),
    fraction: number(s.fraction), source: text(s.source)}));
  return {base, steps};
}


function cohortRevision() {
  let value = 0;
  return {change: () => { value += 1; }, current: () => value,
    accepts: request => request === value};
}


function cohortFileContext(data) {
  const normalize = s => (s || "").trim().toLowerCase();
  return {kind: data.card?.kind || "", card: normalize(data.card?.name),
    indication: normalize(data.indication?.name), since: data.since,
    through: data.through,
    forms: (data.scope_cards || []).map(c => normalize(c.name)).sort()};
}

function readCohortFile(text, data) {
  if (text.length > 200000) throw Error("Сценарий превышает 200 КБ");
  const file = JSON.parse(text);
  if (!file || file.format !== "pharmradar-cohort-v1") throw Error("Неизвестный формат сценария");
  const expected = cohortFileContext(data);
  if (!expected.card || JSON.stringify(file.context) !== JSON.stringify(expected))
    throw Error("Не совпадают препарат/заболевание, показание, формы или период");
  return cohortDraft(file.draft);
}


function dossierWorkbook(report) {
  const book = el("section", "", "dossier-workbook");
  const tabs = el("div", "", "dossier-sheet-tabs");
  tabs.setAttribute("role", "tablist"); tabs.setAttribute("aria-label", "Листы досье");
  const view = el("div", "", "dossier-sheet-view"); view.setAttribute("role", "tabpanel");
  const names = ["Пациенты РФ", "Применение", "Клиническое сравнение", "Потребность", "Решение"];
  const sheets = [{name: "Досье", title: report.title, headers: ["Поле", "Сведения"],
    rows: [["Показание", report.indication], ["Период", report.period], ["Статус", report.message],
      ["Ограничения", report.note]], paragraphs: []},
    ...report.cases.map((section, i) => ({...section, name: names[i]}))];
  if (report.product_card) sheets.unshift({...report.product_card, name: "Карточка препарата"});
  if (report.clinical_table) sheets.push({...report.clinical_table, name: "Клинические результаты"});
  sheets.push({name: "Материалы", title: "Материалы и основания отбора", paragraphs: [],
    headers: ["Источник ID", "Материал", "Текст"], rows: report.evidence.map(e => [e.source_id, e.title, e.text])});
  sheets.push({name: "Источники", title: "Источники", paragraphs: [],
    headers: ["ID", "Источник", "Дата", "Доступность", "Документ", "Ссылка"],
    rows: report.sources.flatMap(s => (s.links.length ? s.links : [{}]).map(l => [s.id, s.name, s.published, s.status, l.title, l.url]))});
  const buttons = [];
  function show(index) {
    buttons.forEach((b, i) => { b.setAttribute("aria-selected", String(i === index)); b.tabIndex = i === index ? 0 : -1; });
    const sheet = sheets[index];
    view.className = "dossier-sheet-view" + (sheet.name === "Карточка препарата" ? " product-card-sheet" : "");
    view.replaceChildren(el("h4", sheet.title));
    for (const p of sheet.paragraphs || []) view.append(el("p", p));
    const scroll = el("div", "", "dossier-table");
    const table = el("table"), head = el("thead"), header = el("tr");
    header.append(el("th", "№"));
    sheet.headers.forEach((h, i) => { const th = el("th", String.fromCharCode(65+i) + " · " + h); th.scope = "col"; header.append(th); });
    head.append(header); table.append(head);
    const body = el("tbody");
    sheet.rows.forEach((values, i) => {
      const tr = el("tr"); const number = el("th", String(i+1)); number.scope = "row"; tr.append(number);
      values.forEach(value => {
        const td = el("td");
        const text = value == null ? "Не указано" : String(value);
        if (/^https?:\/\/[^\s]+$/.test(text)) { const a = el("a", "Открыть источник"); a.href = text; a.target = "_blank"; a.rel = "noopener noreferrer"; td.append(a); }
        else td.textContent = text;
        tr.append(td);
      });
      body.append(tr);
    });
    table.append(body); scroll.append(table); view.append(scroll);
    if (!sheet.rows.length) view.append(el("p", "Данные для этого листа не получены."));
  }
  sheets.forEach((sheet, i) => {
    const button = el("button", sheet.name); button.type = "button"; button.setAttribute("role", "tab");
    button.addEventListener("click", () => show(i));
    button.addEventListener("keydown", event => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === "Home" ? 0 : event.key === "End" ? sheets.length-1 : (i + (event.key === "ArrowRight" ? 1 : -1) + sheets.length) % sheets.length;
      show(next); buttons[next].focus();
    });
    buttons.push(button); tabs.append(button);
  });
  book.append(tabs, view); show(0);
  return book;
}
