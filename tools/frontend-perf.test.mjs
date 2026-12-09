import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);
const app = fs.readFileSync(path.join(root, 'docs', 'app.js'), 'utf8');
const filterTerms = require(path.join(root, 'docs', 'filter-terms.js'));

test('filter-terms expõe matchesNormalizedExcludedTerm sem renormalizar texto', () => {
  assert.equal(typeof filterTerms.matchesNormalizedExcludedTerm, 'function');
  const terms = filterTerms.parseExcludedTerms('vitru, estágio, sem experiência');
  assert.equal(filterTerms.matchesNormalizedExcludedTerm('analista de suporte vitru bh', terms), true);
  assert.equal(filterTerms.matchesNormalizedExcludedTerm('estagio em administracao', terms), true);
  assert.equal(filterTerms.matchesNormalizedExcludedTerm('engenheiro de software pleno', terms), false);
  assert.equal(filterTerms.matchesNormalizedExcludedTerm('vitru', []), false);
});

test('app.js não retém state.meta/state.fit nem aloca keywordGroups por vaga em decode()', () => {
  assert.doesNotMatch(app, /state\.meta\s*=\s*data/);
  assert.doesNotMatch(app, /state\.fit\s*=\s*payload/);
  const decodeMatch = app.match(/function decode\(data\)\s*\{[\s\S]*?\n  \}/);
  assert.ok(decodeMatch, 'decode() não encontrada');
  assert.doesNotMatch(decodeMatch[0], /keywordGroups\s*:/);
  assert.match(decodeMatch[0], /item\._company\s*=/);
  assert.match(decodeMatch[0], /item\._cities\s*=/);
  assert.match(decodeMatch[0], /item\._contracts\s*=/);
});

test('app.js aplica early-return em attachFitData e evita render() redundante quando fit.json está vazio', () => {
  const attachMatch = app.match(/function attachFitData\(payload\)\s*\{[\s\S]*?\n  \}/);
  assert.ok(attachMatch, 'attachFitData() não encontrada');
  assert.match(attachMatch[0], /if\s*\(!terms\.length/);
  assert.match(attachMatch[0], /return\s+updated/);
  assert.match(app, /if\s*\(attachFitData\(payload\)\s*>\s*0\)/);
});

test('app.js limita #companyOptions a 150 itens e usa DocumentFragment nos datalists', () => {
  assert.match(app, /countValues\(state\.jobs\.map\(job => job\.company\)\)\.slice\(0,\s*150\)/);
  assert.match(app, /document\.createDocumentFragment\(\)/);
});

test('app.js usa pré-normalização e matchesNormalizedExcludedTerm em filterJobs e separa renderPage()', () => {
  const filterMatch = app.match(/function filterJobs\(\)\s*\{[\s\S]*?\n  \}/);
  assert.ok(filterMatch, 'filterJobs() não encontrada');
  assert.match(filterMatch[0], /matchesNormalizedExcludedTerm\(job\._search,\s*excludedTerms\)/);
  assert.match(filterMatch[0], /!job\._company\.includes\(company\)/);
  assert.match(filterMatch[0], /job\._contracts\.includes\(/);
  assert.match(filterMatch[0], /job\._cities\.some\(/);
  assert.doesNotMatch(filterMatch[0], /normalize\(job\.company\)/);
  assert.doesNotMatch(filterMatch[0], /normalize\(contractLabel\(type\)\)/);

  assert.match(app, /function renderPage\(\)\s*\{/);
  assert.match(app, /elements\.previousPage\.addEventListener\('click',\s*\(\)\s*=>\s*\{[\s\S]*?renderPage\(\);/);
  assert.match(app, /elements\.nextPage\.addEventListener\('click',\s*\(\)\s*=>\s*\{[\s\S]*?renderPage\(\);/);
});

test('app.js faz cache de Intl formatters, corrige tag(), normalizeUrl(), csvCell() e submit do form', () => {
  assert.match(app, /const timeFormatter = new Intl\.DateTimeFormat/);
  assert.match(app, /const ratingFormatter = new Intl\.NumberFormat/);
  assert.match(app, /const currencyFormatters = new Map\(\)/);
  const pubClockMatch = app.match(/function publicationClock\(value\)\s*\{[\s\S]*?\n  \}/);
  assert.ok(pubClockMatch);
  assert.doesNotMatch(pubClockMatch[0], /new Intl\.DateTimeFormat/);

  // tag() prefixa cada token de variante (ex: "workplace remote" -> "tag tag-workplace tag-remote")
  const tagMatch = app.match(/function tag\(text,\s*variant = ''\)\s*\{[\s\S]*?\n  \}/);
  assert.ok(tagMatch);
  assert.match(tagMatch[0], /split\(\/\\s\+\/\)/);

  // normalizeUrl() exige https: via new URL()
  const normUrlMatch = app.match(/function normalizeUrl\(value\)\s*\{[\s\S]*?\n  \}/);
  assert.ok(normUrlMatch);
  assert.match(normUrlMatch[0], /new URL\(/);
  assert.match(normUrlMatch[0], /protocol !== 'https:'/);

  // csvCell() escapa \t e \r além de =+-@
  const csvMatch = app.match(/function csvCell\(value\)\s*\{[\s\S]*?\n  \}/);
  assert.ok(csvMatch);
  assert.match(csvMatch[0], /\\t/);
  assert.match(csvMatch[0], /\\r/);

  // #filtersForm intercepta submit
  assert.match(app, /elements\.filtersForm\.addEventListener\('submit'/);
  assert.match(app, /event\.preventDefault\(\)/);
});
