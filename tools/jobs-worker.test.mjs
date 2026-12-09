import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);
const filterTerms = require(path.join(root, 'docs', 'filter-terms.js'));

function loadWorkerHarness(fetchImpl) {
  const workerPath = path.join(root, 'docs', 'jobs-worker.js');
  const source = fs.readFileSync(workerPath, 'utf8');
  const posted = [];
  const sandbox = {
    console,
    Date,
    Intl,
    Map,
    Math,
    Number,
    Object,
    Set,
    String,
    URL,
    Array,
    Boolean,
    Error,
    fetch: fetchImpl,
    importScripts: () => {
      sandbox.TodasAsVagasFilterTerms = filterTerms;
    },
    postMessage: message => posted.push(message),
    location: { href: 'https://edsonjunioor32.github.io/todas-as-vagas/jobs-worker.js' },
  };
  sandbox.self = sandbox;
  sandbox.globalThis = sandbox;
  vm.runInNewContext(source, sandbox, { filename: workerPath });
  return {
    async send(message) {
      const before = posted.length;
      await sandbox.onmessage({ data: message });
      return posted.slice(before);
    },
    posted,
  };
}

function sampleV4Snapshot() {
  return {
    schema_version: 4,
    generated_at: '2026-12-08T12:00:00+00:00',
    fresh_days: 3,
    count: 3,
    companies: 3,
    failed_sources: [],
    source_warning_after_hours: 24,
    source_last_success_at: {},
    source_failure_started_at: {},
    dict: {
      source: ['gupy', 'inhire', 'solides'],
      company: ['=EvilCorp', 'Nubank', 'Stone'],
      area: ['TI e Desenvolvimento', 'Comercial e Vendas'],
      seniority: ['Sênior/Especialista', 'Pleno'],
      work_model: ['remote', 'hybrid', 'on-site'],
      market: ['BR', 'Global remote'],
      country: ['BR'],
      currency: ['BRL'],
    },
    jobs: {
      src: [0, 1, 2],
      cmp: [0, 1, 2],
      title: ['Engenheiro Python', 'Analista de Suporte Estágio', 'Vendedor Externo'],
      area: [0, 0, 1],
      sen: [0, 1, 1],
      wm: [0, 1, 2],
      mk: [0, 1, 0],
      co: [0, 0, 0],
      city: ['São Paulo, SP', 'Belo Horizonte, MG', 'Curitiba, PR'],
      pub: ['2026-12-08T10:00:00+00:00', '2026-12-07T10:00:00+00:00', '2026-12-01T10:00:00+00:00'],
      seen: ['2026-12-08T10:00:00+00:00', '2026-12-07T10:00:00+00:00', '2026-12-01T10:00:00+00:00'],
      exp: ['', '', ''],
      url: ['https://a.example/job/1', 'https://b.example/job/2', 'https://c.example/job/3'],
      np: [2, 1, 1],
      sk: ['Python · SQL', 'Atendimento', 'CRM'],
      smin: [12000, null, 4000],
      smax: [16000, null, 6000],
      cur: [0, 0, 0],
      pcd: [1, 0, 0],
      blind: [0, 1, 0],
      ct: ['CLT', 'PJ', 'CLT'],
      gdr: [4.5, null, 3.8],
      gdc: [120, null, 50],
      gdu: ['https://www.glassdoor.com.br/Avaliacoes/Evil-E1.htm', '', 'https://www.glassdoor.com.br/Avaliacoes/Stone-E2.htm'],
      gdt: ['2026-12-08', '', '2026-12-08'],
    },
  };
}

test('jobs-worker.js carrega snapshot v4, filtra, pagina, aplica fit.json e exporta CSV seguro', async () => {
  const snapshot = sampleV4Snapshot();
  const fitPayload = {
    schema_version: 1,
    terms: ['Kubernetes', 'Docker'],
    jobs: {
      'https://a.example/job/1': { m: [0], p: [1], c: [], x: [], q: 90 },
    },
  };
  const fetchCalls = [];
  const harness = loadWorkerHarness(async (url, opts) => {
    fetchCalls.push({ url, opts });
    if (String(url).includes('vagas.json')) {
      return { ok: true, json: async () => snapshot };
    }
    if (String(url).includes('fit.json')) {
      return { ok: true, json: async () => fitPayload };
    }
    return { ok: false, json: async () => ({}) };
  });

  const [loaded] = await harness.send({ type: 'load', requestId: 1, force: false });
  assert.equal(loaded.type, 'loaded');
  assert.equal(loaded.requestId, 1);
  assert.equal(loaded.meta.count, 3);
  assert.equal(loaded.meta.sourcesCount, 3);
  assert.equal(loaded.facets.companies.length, 3);
  assert.equal(loaded.recentCompanies.length, 3);
  assert.equal(fetchCalls[0].opts.cache, 'no-cache');

  // Query com exclusão de "estágio" e paginação de 1 por página
  const [q1] = await harness.send({
    type: 'query',
    requestId: 2,
    filters: { excludeTerms: 'estágio' },
    sort: 'recent',
    page: 1,
    pageSize: 1,
  });
  assert.equal(q1.type, 'results');
  assert.equal(q1.totalFiltered, 2);
  assert.equal(q1.totalPages, 2);
  assert.equal(q1.pageJobs.length, 1);
  assert.equal(q1.pageJobs[0].title, 'Engenheiro Python');
  // Campos internos privados não devem trafegar no structured clone do postMessage
  assert.equal('_search' in q1.pageJobs[0], false);
  assert.equal('_company' in q1.pageJobs[0], false);

  // Paginação direta sem refiltrar
  const [p2] = await harness.send({ type: 'page', requestId: 3, page: 2, pageSize: 1 });
  assert.equal(p2.page, 2);
  assert.equal(p2.pageJobs[0].title, 'Vendedor Externo');

  // Ordenação por avaliação Glassdoor (null no final) e filtro unrated
  const [qRating] = await harness.send({
    type: 'query',
    requestId: 4,
    filters: {},
    sort: 'rating',
    page: 1,
    pageSize: 10,
  });
  assert.deepEqual(Array.from(qRating.pageJobs, j => j.company), ['=EvilCorp', 'Stone', 'Nubank']);

  const [qUnrated] = await harness.send({
    type: 'query',
    requestId: 5,
    filters: { rating: 'unrated' },
    sort: 'recent',
    page: 1,
    pageSize: 10,
  });
  assert.deepEqual(Array.from(qUnrated.pageJobs, j => j.company), ['Nubank']);

  // Enriquecimento via fit.json torna "kubernetes" pesquisável
  const [fitRes] = await harness.send({ type: 'loadFit', requestId: 6 });
  assert.equal(fitRes.type, 'fitLoaded');
  assert.equal(fitRes.updated, 1);

  const [qFit] = await harness.send({
    type: 'query',
    requestId: 7,
    filters: { search: 'kubernetes' },
    sort: 'recent',
    page: 1,
    pageSize: 10,
  });
  assert.equal(qFit.totalFiltered, 1);
  assert.equal(qFit.pageJobs[0].keywords.includes('Kubernetes'), true);

  // Exportação CSV no worker protege fórmula "=EvilCorp"
  const [csvRes] = await harness.send({ type: 'exportCsv', requestId: 8 });
  assert.equal(csvRes.type, 'csv');
  assert.ok(csvRes.content.startsWith('\uFEFF"Cargo";"Empresa"'));
  assert.ok(csvRes.content.includes('"\'=EvilCorp"'));
});

test('index.html declara worker-src self e app.js integra Web Worker com fallback transparente', () => {
  const html = fs.readFileSync(path.join(root, 'docs', 'index.html'), 'utf8');
  const app = fs.readFileSync(path.join(root, 'docs', 'app.js'), 'utf8');
  assert.match(html, /worker-src\s+'self'/);
  assert.match(app, /new Worker\(['"]\.\/jobs-worker\.js/);
  assert.match(app, /workerState/);
});
