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

test('index.html corrige CSP sem hash inline, ordem de meta tags, analytics externo, SEO e acessibilidade', () => {
  const html = fs.readFileSync(path.join(root, 'docs', 'index.html'), 'utf8');
  const charsetPos = html.indexOf('<meta charset="utf-8">');
  const cspPos = html.indexOf('http-equiv="Content-Security-Policy"');
  const firstScriptPos = html.indexOf('<script');
  assert.ok(charsetPos > 0 && cspPos > charsetPos && firstScriptPos > cspPos, 'meta charset e CSP devem preceder scripts');
  assert.doesNotMatch(html, /'sha256-/);
  assert.doesNotMatch(html, /<script(?![^>]*\bsrc=)[^>]*>/i);
  assert.match(html, /<script src="\.\/analytics\.js/);
  assert.match(html, /todos-os-cursos-icon\.webp/);
  assert.match(html, /loading="lazy"/);
  assert.match(html, /og-image\.png/);
  assert.doesNotMatch(html, /fit-entry\.css/);
  assert.match(html, /id="statusMessage" role="status">/);
  assert.doesNotMatch(html, /id="pageLabel"[^>]*aria-live/);
  assert.match(html, /<img class="brand-mark"[^>]*alt=""/);
  assert.ok(fs.existsSync(path.join(root, 'docs', 'analytics.js')), 'docs/analytics.js ausente');
  assert.ok(fs.existsSync(path.join(root, 'docs', 'assets', 'todos-os-cursos-icon.webp')), 'icone WebP ausente');
  assert.ok(fs.existsSync(path.join(root, 'docs', 'og-image.png')), 'docs/og-image.png ausente');
  assert.equal(fs.existsSync(path.join(root, 'docs', 'assets', 'todos-os-cursos-icon.jpg')), false);
  assert.equal(fs.existsSync(path.join(root, 'docs', 'redesign.css')), false);
  assert.equal(fs.existsSync(path.join(root, 'docs', 'redesign-grid.css')), false);
  assert.equal(fs.existsSync(path.join(root, 'docs', 'fit-entry.css')), false);
  const robots = fs.readFileSync(path.join(root, 'docs', 'robots.txt'), 'utf8');
  assert.match(robots, /^Disallow:\s*\/data\/$/m);
});

test('styles.css corrige overflow-x, collapse 960px, accent-gold, verified, status-error e contraste WCAG AA', () => {
  const css = fs.readFileSync(path.join(root, 'docs', 'styles.css'), 'utf8');
  assert.doesNotMatch(css, /html,\s*body\s*\{\s*overflow-x:\s*hidden;/);
  assert.match(css, /body\s*\{\s*overflow-x:\s*clip;/);
  assert.doesNotMatch(css, /var\(--accent\)/);
  assert.match(css, /\.glassdoor-rating\s*\{[^}]*color:\s*var\(--accent-gold\)/);
  assert.doesNotMatch(css, /\.company-meta\s+\.verified/);
  assert.match(css, /\.company-name\s+\.verified/);
  assert.match(css, /\.status-error\s*\{/);
  assert.doesNotMatch(css, /(?<![a-z-])color:\s*var\(--brand\);/);
  const media960 = css.slice(css.indexOf('@media (max-width: 960px)'), css.indexOf('@media (max-width: 680px)'));
  assert.match(media960, /\.filters\.is-collapsed\s+#filtersContent\s*\{\s*display:\s*none;/);
});

test('aderencia/ corrige #resumeFile .sr-only, lazy-load mammoth, pdf.destroy() e contraste WCAG AA', () => {
  const fitHtml = fs.readFileSync(path.join(root, 'docs', 'aderencia', 'index.html'), 'utf8');
  const fitApp = fs.readFileSync(path.join(root, 'docs', 'aderencia', 'app.js'), 'utf8');
  const fitCss = fs.readFileSync(path.join(root, 'docs', 'aderencia', 'styles.css'), 'utf8');

  assert.match(fitHtml, /id="resumeFile"[^>]*class="sr-only"/);
  assert.doesNotMatch(fitHtml, /id="resumeFile"[^>]*\bhidden\b/);
  assert.doesNotMatch(fitHtml, /mammoth\.browser\.min\.js/);
  assert.match(fitApp, /mammoth\.browser\.min\.js/);
  assert.match(fitApp, /pdf\.destroy\(\)/);
  assert.match(fitApp, /const numberFormatter\s*=\s*new Intl\.NumberFormat\('pt-BR'\)/);
  assert.match(fitCss, /\.sr-only\s*\{/);
  assert.match(fitCss, /\.upload-zone:focus-within/);
  assert.doesNotMatch(fitCss, /var\(--accent,/);
  assert.doesNotMatch(fitCss, /var\(--input-bg,/);
  assert.match(fitCss, /\[data-theme=["']light["']\]/);
});
