"use strict";

// Календарные дни сравниваются как YYYY-MM-DD. Часовой пояс компьютера
// не должен сдвигать границы периода и дату в карточке на предыдущий день.
function isoDay(input) {
  const value = input.trim();
  if (!value) return "";
  const local = /^(\d{1,2})([./])(\d{1,2})\2(\d{4})$/.exec(value);
  const iso = local ? [local[4], local[3].padStart(2, "0"), local[1].padStart(2, "0")].join("-") : value;
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso) && !iso.startsWith("0000")) {
    const instant = new Date(iso + "T00:00:00Z");
    if (!Number.isNaN(instant.getTime()) && instant.toISOString().slice(0, 10) === iso) return iso;
  }
  throw Error("Введите существующую дату в формате ДД/ММ/ГГГГ.");
}

function displayDay(iso) {
  return iso ? iso.split("-").reverse().join("/") : "";
}

function displayTime(value) {
  if (!value) return "";
  const utc = new Date(value).toISOString();
  return displayDay(utc.slice(0, 10)) + " " + utc.slice(11, 16) + " UTC";
}

function displayScope(scope) {
  // Журнал sync хранит полуоткрытый интервал. В отчёте показываем
  // фактический последний день. Описания ручных выборок сохраняем как есть.
  const match = /^(\d{4}-\d{2}-\d{2})\/(\d{4}-\d{2}-\d{2})$/.exec(scope);
  if (!match) return scope;
  const last = new Date(match[2] + "T00:00:00Z");
  last.setUTCDate(last.getUTCDate() - 1);
  return displayDay(match[1]) + " – " + displayDay(last.toISOString().slice(0, 10));
}

function dateRange(first, last) {
  const since = isoDay(first);
  const through = isoDay(last);
  if (since && through && since > through) throw Error("Дата «По» должна быть не раньше даты «С».");
  return {since, through};
}
