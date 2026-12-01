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
      if (createDossier) cardDetail.querySelector('[data-action="dossier"]').click();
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
  cardDetail.append(dossierDraft(card));
  if (card.kind === "drug") cardDetail.append(dossierSources(card));
  cardDetail.append(form, status);
}

function dossierDraft(card, period = () => dateRange(sinceInput.value, throughInput.value), diseaseQuery = "") {
  const panel = el("section");
  const button = el("button", "Составить досье", "primary");
  button.dataset.action = "dossier";
  button.type = "button";
  const status = el("p");
  status.setAttribute("role", "status");
  const content = el("div", "", "event-report");
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const bounds = period();
      if (!bounds.since || !bounds.through) throw Error("Задайте период «С» и «По» в поиске событий.");
      status.textContent = "Собираем досье и загружаем материалы источников…";
      const data = await cardRequest("/" + card.id + "/dossier", {...bounds, disease_query: diseaseQuery});
      content.replaceChildren(el("h3", "Черновик досье · " + data.card.name),
        el("p", displayDay(data.since) + " – " + displayDay(data.through)),
        el("p", data.note));
      if (diseaseQuery) {
        const scope = el("details");
        scope.append(el("summary", "Включённые формы · " + data.scope_cards.length));
        for (const member of data.scope_cards) scope.append(el("p", member.name));
        content.append(scope);
      }
      if (data.summary) {
        content.append(el("p", data.summary.message));
        const scheme = data.summary.scheme;
        if (scheme) {
          content.append(el("h4", "Сводная схема лечения"), el("p", scheme.text),
            el("h4", "Критерии целевых пациентов"), el("p", scheme.population),
            el("p", scheme.limitations), el("p", "Источник: " + scheme.source));
          if (scheme.source_ids.length) content.append(el("p", "Материалы: " + scheme.source_ids.join(", ")));
        }
        const cohort = data.summary.russian_cohort;
        if (cohort) {
          const measures = {eligible_patients:"Подходящие пациенты", incidence:"Новые случаи за год",
            prevalence:"Распространённость", unknown:"Вид численности не установлен"};
          content.append(el("h4", "Когорта пациентов в России"), el("p", cohort.description),
            el("p", "Численность по Qwen: " + (cohort.count === null ? "не установлена" : cohort.count.toLocaleString("ru-RU"))
              + (cohort.year ? " · " + cohort.year + " год" : "")),
            el("p", measures[cohort.measure]),
            el("p", cohort.reference_note), el("p", cohort.limitations),
            el("p", "Источник: Qwen. Российская численность требует проверки."));
          if (cohort.population_match === "broader") {
            content.append(el("p", "Указанная численность относится к более широкой популяции."));
          }
        }
      }
      for (const [index, section] of data.sections.entries()) {
        let target = content;
        if (index < 2) {
          target = el("details");
          target.append(el("summary", index === 0 ? "Критерии пациентов в исследованиях" : "Схемы в исследованиях"));
          content.append(target);
        } else {
          target.append(el("h4", section.title));
        }
        for (const item of section.items) {
          if (item.diseases?.length) target.append(el("p", item.diseases.join(", ")));
          target.append(el("p", item.title + " · источник " + item.source_id),
            el("p", item.text));
        }
        target.append(el("p", section.gap));
      }
      content.append(el("h4", "Источники"));
      for (const material of data.materials) {
        const proof = material.proof;
        content.append(el("p", proof.id + " · " + proof.source + " · "
          + (displayDay(proof.published) || "Дата публикации не указана")));
        if (proof.linked_versions?.length) {
          content.append(el("p", "Связанные записи каталога: " + proof.linked_versions.join(", ")));
        }
        if (material.message) content.append(el("p", material.message));
        for (const link of material.links || proof.links) {
          const a = el("a", link.title);
          a.href = link.url;
          content.append(a, el("br"));
        }
      }
      status.textContent = "Черновик готов · событий " + data.event_count;
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  panel.append(button, status, content);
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
        const choose = el("button", "Составить досье · " + card.name, "outline");
        choose.type = "button";
        choose.addEventListener("click", () => select(card));
        if (kind === "disease") variants.append(choose);
        else results.append(choose);
      }
      status.textContent = cards.length ? (kind === "disease"
        ? "Общее досье охватывает формы, найденные по названию и сохранённым алиасам."
        : "Выберите объект досье.") : "Карточка ещё не создана.";
      if (!cards.length) {
        const create = el("button", "Создать карточку и составить досье", "primary");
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
