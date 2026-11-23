"use strict";

const form = document.querySelector("#search");
const query = document.querySelector("#query");
const country = document.querySelector("#country");
const kind = document.querySelector("#kind");
const clear = document.querySelector("#clear");
const about = document.querySelector("#about");

function normalize(value) {
  return value.normalize("NFKC").toLocaleLowerCase("ru").replaceAll("ё", "е")
    .replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

// Each search entry uses the same card the reader can open and check.
const entries = Array.from(document.querySelectorAll("#list details"), card => {
  const fields = Array.from(card.querySelectorAll("strong, small, .tag, .country, .dossier p"), field => field.textContent);
  return { card, text: normalize([card.dataset.alias, ...fields].join(" ")) };
});

function applySearch() {
  const term = normalize(query.value);
  const words = term ? term.split(/\s+/) : [];
  let count = 0;
  for (const { card, text } of entries) {
    const matches = (!country.value || card.dataset.country === country.value)
      && (!kind.value || card.dataset.kind === kind.value)
      && words.every(word => text.includes(word));
    card.hidden = !matches;
    if (matches) count += 1;
    else card.open = false;
  }
  const filtered = Boolean(query.value.trim() || country.value || kind.value);
  document.querySelector("#results-title").textContent = filtered ? "Результаты поиска" : "События выпуска";
  document.querySelector("#list").hidden = count === 0;
  document.querySelector("#empty").hidden = count !== 0;
  document.querySelector("#status").textContent = "Показано " + count + " из " + entries.length;
  clear.hidden = !filtered || count === 0;
}

function resetSearch() {
  form.reset();
  country.value = "";
  kind.value = "";
  for (const { card } of entries) card.open = false;
  applySearch();
  query.focus();
}

form.addEventListener("submit", event => {
  event.preventDefault();
  applySearch();
});
query.addEventListener("input", () => {
  if (!query.value) applySearch();
});
country.addEventListener("change", applySearch);
kind.addEventListener("change", applySearch);
for (const button of document.querySelectorAll("[data-query]")) {
  button.addEventListener("click", () => {
    query.value = button.dataset.query;
    applySearch();
  });
}
clear.addEventListener("click", resetSearch);
document.querySelector("#reset").addEventListener("click", resetSearch);
document.querySelector("#open-about").addEventListener("click", () => about.showModal());
applySearch();
