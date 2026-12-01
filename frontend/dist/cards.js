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

async function openCard(id) {
  if (!directory.open) directory.showModal();
  const version = ++directoryVersion;
  cardList.replaceChildren();
  cardDetail.replaceChildren();
  $("cards-pager").hidden = true;
  directoryStatus.textContent = "Открываем карточку…";
  try {
    const card = await cardRequest("/" + id);
    if (version === directoryVersion) showDirectoryCard(card);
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
  const model = el("button", "Запросить синонимы заболевания у Qwen", "outline");
  model.type = "button";
  suggest.type = "button";
  const save = el("button", "Сохранить проверенные алиасы", "primary");
  async function getSuggestions(useModel) {
    model.disabled = true;
    suggest.disabled = true;
    status.textContent = useModel ? "Qwen подбирает варианты…" : "Проверяем написания…";
    try {
      const data = await cardRequest("/" + card.id + "/suggest", useModel ? {mode: "qwen"} : {});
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
      model.disabled = false;
    }
  }
  suggest.addEventListener("click", () => getSuggestions(false));
  model.addEventListener("click", () => getSuggestions(true));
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
  if (card.kind === "disease") form.append(model);
  form.append(options, manualLabel, manual, save);
  cardDetail.replaceChildren(
    el("h3", card.name), el("p", card.aliases.length
      ? "Алиасы · " + card.aliases.join(", ") : "Алиасы ещё не добавлены."),
    events
  );
  if (card.kind === "drug") cardDetail.append(dossierSources(card));
  cardDetail.append(form, status);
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

if (local) {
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
