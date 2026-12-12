import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const app = fs.readFileSync(path.join(root, 'docs', 'app.js'), 'utf8');

assert.match(
  app,
  /function selectedLabel\(value, formatter\)\s*\{[\s\S]*?return raw \? formatter\(raw\) : '';\s*\}/,
  'A interface deve ignorar valores vazios ao formar chips de filtro.'
);
assert.match(
  app,
  /add\('portal', 'Portal', selectedLabel\(elements\.sourceFilter\.value, sourceLabel\)\)/,
  'O chip de portal deve depender de uma seleção real.'
);
assert.match(
  app,
  /add\('mercado', 'Mercado', selectedLabel\(elements\.marketFilter\.value, marketLabel\)\)/,
  'O chip de mercado deve depender de uma seleção real.'
);
assert.match(
  app,
  /\['nao informado', 'portal nao informado'\]\.includes\(normalize\(value\)\)/,
  'Valores sem informação não devem virar opções de portal ou mercado.'
);

assert.match(
  app,
  /function sourceWarningSources\(data\)/,
  'O alerta de portal deve ser calculado a partir da idade da falha, não apenas da lista de falhas.'
);
assert.match(
  app,
  /source_warning_after_hours/,
  'O snapshot deve controlar o limite de 24 horas do alerta por portal.'
);
assert.match(
  app,
  /const warningSources = sourceWarningSources\(data\)/,
  'A interface deve ocultar falhas ainda dentro da tolerância de 24 horas.'
);
assert.match(
  app,
  /elements\.sourceWarning\.open = false;/,
  'O aviso de portais sem resposta deve iniciar retraído por padrão.'
);

console.log('Filtro sem seleção não gera chips fantasma.');

const html = fs.readFileSync(path.join(root, 'docs', 'index.html'), 'utf8');
assert.match(
  html,
  /<details class="source-warning" id="sourceWarning" hidden>/,
  'O aviso de portais sem resposta deve usar <details> retraído por padrão.'
);
assert.match(
  html,
  /<summary class="source-warning-summary" id="sourceWarningSummary"><\/summary>/,
  'O aviso retraído deve exibir um resumo clicável acessível.'
);
assert.match(
  html,
  /<p class="source-warning-details" id="sourceWarningDetails"><\/p>/,
  'A lista completa de portais sem resposta deve ficar dentro do corpo expansível.'
);
assert.doesNotMatch(html, /EMPRESAS MONITORADAS/i, 'O quadro de empresas monitoradas não deve aparecer no portal.');
assert.doesNotMatch(html, /id="monitoredCompanies"/, 'O contêiner de empresas monitoradas deve ser removido.');
assert.doesNotMatch(app, /renderMonitoredCompanies|greenhouse-watchlist/, 'A interface não deve buscar nem renderizar a lista removida.');
assert.match(
  app,
  /const days = Number\(elements\.periodFilter\.value \|\| 0\)/,
  'A consulta padrão deve respeitar o recorte do snapshot sem aplicar um segundo filtro móvel de 60 dias.'
);
assert.match(
  app,
  /function categoryLabel\(value\)/,
  'Categorias de fontes diferentes devem passar por uma taxonomia de exibição comum.'
);
assert.match(html, /<link rel="canonical" href="https:\/\/edsonjunioor32\.github\.io\/todas-as-vagas\/">/);
assert.match(html, /meta property="og:url" content="https:\/\/edsonjunioor32\.github\.io\/todas-as-vagas\/"/);
assert.match(html, /id="resultsTitle" aria-live="polite"/);
assert.match(html, /id="activeFilters" role="status" aria-live="polite"/);
assert.match(
  app,
  /cache: force \? 'no-store' : 'no-cache'/,
  'A visita normal deve revalidar a URL estável; a tentativa manual continua ignorando o cache.'
);
assert.match(
  app,
  /state\.jobs = decode\(data\)\.sort\(/,
  'A ordenação por recência deve acontecer uma vez ao carregar o snapshot.'
);
assert.match(
  app,
  /if \(sort !== 'recent'\) state\.filtered\.sort/,
  'A filtragem padrão deve preservar a ordem de recência sem reordenar todo o resultado.'
);
assert.doesNotMatch(
  app,
  /const sorted = \[\.\.\.state\.jobs\]\.sort/,
  'A lista de empresas recentes não deve ordenar novamente o catálogo completo.'
);
assert.doesNotMatch(
  app,
  /const version = encodeURIComponent\(state\.meta\?\./,
  'A URL do índice de aderência deve permanecer estável entre versões do catálogo.'
);
assert.match(
  app,
  /fetch\('\.\/data\/fit\.json', \{ cache: 'no-cache' \}\)/,
  'O índice de aderência deve revalidar a URL estável em vez de baixar uma cópia por versão.'
);
assert.match(
  app,
  /fetch\(`\.\/data\/vagas\.json\$\{suffix\}`, \{ cache: force \? 'no-store' : 'no-cache' \}\)/,
  'O catálogo deve revalidar a URL estável e só ignorar o cache no retry manual.'
);
