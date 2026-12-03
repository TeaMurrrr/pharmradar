const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
function el(tag, text = '', cls = '') {
  return {tag, textContent: text, className: cls, children: [], attrs: {}, events: {},
    append(...items) {this.children.push(...items);},
    replaceChildren(...items) {this.children = items;},
    setAttribute(k,v) {this.attrs[k] = v;},
    addEventListener(k,v) {this.events[k] = v;}, focus() {}};
}
const context = vm.createContext({el});
const code = fs.readFileSync('frontend/dist/cards.js', 'utf8');
vm.runInContext(code.slice(code.indexOf('function dossierWorkbook(')), context);
const section = {title:'Клиника', headers:['Группа','Результат','Источник'], paragraphs:[], rows:[['ARV-766','14 из 28','https://example.org/source']]};
const book = context.dossierWorkbook({title:'Досье', period:'2024', cases:Array(5).fill(section), clinical_table:section, evidence:[], sources:[]});
const [tabs, view] = book.children;
assert.equal(tabs.children.length, 9);
assert.equal(tabs.children[0].attrs['aria-selected'], 'true');
tabs.children[6].events.click();
assert.equal(tabs.children[6].attrs['aria-selected'], 'true');
assert.equal(tabs.children[0].attrs['aria-selected'], 'false');
const body = view.children[1].children[0].children[1];
assert.equal(body.children[0].children[2].textContent, '14 из 28');
assert.equal(body.children[0].children[3].children[0].href, 'https://example.org/source');
console.log('dossier workbook checks passed');
const withCard = context.dossierWorkbook({title:'Drug', cases:Array(5).fill(section), product_card:{...section, title:'Карточка препарата Drug'}, evidence:[], sources:[]});
assert.equal(withCard.children[0].children[0].textContent, 'Карточка препарата');
assert.equal(withCard.children[1].children[0].textContent, 'Карточка препарата Drug');
