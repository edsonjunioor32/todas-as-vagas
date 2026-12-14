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
    location: { href: 'https://edsonjunioor32.github.io/todas-as-vagas/jobs-worker.js?v=2' },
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
  };
}

function samplePortalFixture() {
  const index = {
    schema_version: 1,
    source_schema_version: 4,
    generated_at: '2026-12-13T12:00:00+00:00',
    count: 3,
    companies: 3,
    fresh_days: 3,
    failed_sources: [],
    paused_sources: [],
    source_warning_after_hours: 24,
    source_last_success_at: {},
    source_failure_started_at: {},
    detail_chunk_size: 2,
    detail_chunk_count: 2,
    details_dir: 'portal-details',
    dict: {
      source: ['gupy', 'inhire'],
      company: ['Acme', 'Beta', 'Gamma'],
      area: ['TI e Desenvolvimento'],
      seniority: ['Pleno'],
      work_model: ['remote'],
      market: ['BR'],
      country: ['BR'],
      currency: ['BRL'],
      city: ['São Paulo, SP', 'Recife, PE'],
      ct: ['CLT', 'PJ'],
      pub: ['2026-12-13', '2026-12-12', '2026-12-10'],
      seen: ['2026-12-13'],
    },
    company_glassdoor: {
      '0': [4.6, 210, 'https://www.glassdoor.com.br/Avaliacoes/Acme-E1.htm', '2026-12-12'],
    },
    jobs: {
      title: ['Dev Backend', 'Analista Dados', 'Vendedor'],
      src: [0, 1, 0],
      cmp: [0, 1, 2],
      area: [0, 0, 0],
      sen: [0, 0, 0],
      wm: [0, 0, 0],
      mk: [0, 0, 0],
      co: [0, 0, 0],
      city: [0, 1, 0],
      pub: [0, 1, 2],
      seen: [0, 0, 0],
      ct: [0, 1, 0],
      np: [1, 1, 1],
      pcd: [0, 2],
      blind: [1],
    },
  };
  const chunks = {
    'chunk-000.json': {
      schema_version: 1,
      chunk_index: 0,
      start: 0,
      count: 2,
      url: ['https://example.com/jobs/1', 'https://example.com/jobs/2'],
      sk: ['Python · FastAPI', 'SQL · dbt'],
      exp: ['', ''],
      smin: [9000, null],
      smax: [12000, null],
      cur: [0, 0],
    },
    'chunk-001.json': {
      schema_version: 1,
      chunk_index: 1,
      start: 2,
      count: 1,
      url: ['https://example.com/jobs/3'],
      sk: ['CRM'],
      exp: [''],
      smin: [4000],
      smax: [5000],
      cur: [0],
    },
  };
  const fit = {
    schema_version: 1,
    terms: ['Kubernetes', 'Salesforce'],
    jobs: {
      'https://example.com/jobs/1': { m: [0], p: [], c: [], x: [], q: 95 },
      'https://example.com/jobs/3': { m: [1], p: [], c: [], x: [], q: 80 },
    },
  };
  return { index, chunks, fit };
}

test('jobs-worker.js carrega portal-index.json e busca chunks de detalhe apenas sob demanda', async () => {
  const { index, chunks, fit } = samplePortalFixture();
  const fetched = [];
  const harness = loadWorkerHarness(async url => {
    const target = String(url);
    fetched.push(target);
    if (target.includes('portal-index.json')) return { ok: true, json: async () => index };
    if (target.includes('chunk-000.json')) return { ok: true, json: async () => chunks['chunk-000.json'] };
    if (target.includes('chunk-001.json')) return { ok: true, json: async () => chunks['chunk-001.json'] };
    if (target.includes('fit.json')) return { ok: true, json: async () => fit };
    return { ok: false, json: async () => ({}) };
  });

  const [loaded] = await harness.send({ type: 'load', requestId: 1, force: false });
  assert.equal(loaded.type, 'loaded');
  assert.equal(loaded.meta.count, 3);
  assert.deepEqual(fetched, ['./data/portal-index.json']);

  // Página 1 (tamanho 2) deve buscar apenas chunk-000.json, nunca vagas.json nem fit.json
  const [page1] = await harness.send({
    type: 'query',
    requestId: 2,
    filters: {},
    sort: 'recent',
    page: 1,
    pageSize: 2,
  });
  assert.equal(page1.pageJobs.length, 2);
  assert.equal(page1.pageJobs[0].url, 'https://example.com/jobs/1');
  assert.equal(page1.pageJobs[0].salaryMin, 9000);
  assert.equal(page1.pageJobs[0].glassdoorRating, 4.6);
  assert.equal(page1.pageJobs[1].blindSelection, true);
  assert.deepEqual(fetched, ['./data/portal-index.json', './data/portal-details/chunk-000.json']);

  // Página 2 deve buscar chunk-001.json sob demanda
  const [page2] = await harness.send({ type: 'page', requestId: 3, page: 2, pageSize: 2 });
  assert.equal(page2.pageJobs.length, 1);
  assert.equal(page2.pageJobs[0].url, 'https://example.com/jobs/3');
  assert.equal(page2.pageJobs[0].pcd, true);
  assert.deepEqual(fetched, [
    './data/portal-index.json',
    './data/portal-details/chunk-000.json',
    './data/portal-details/chunk-001.json',
  ]);

  // Revisitar Página 1 usa cache em memória sem nova requisição
  await harness.send({ type: 'page', requestId: 4, page: 1, pageSize: 2 });
  assert.equal(fetched.length, 3);

  // loadFit sob demanda hidrata keywords e torna "salesforce" pesquisável
  const [fitRes] = await harness.send({ type: 'loadFit', requestId: 5 });
  assert.equal(fitRes.type, 'fitLoaded');
  assert.equal(fitRes.updated, 2);
  const [qFit] = await harness.send({
    type: 'query',
    requestId: 6,
    filters: { search: 'salesforce' },
    sort: 'recent',
    page: 1,
    pageSize: 10,
  });
  assert.equal(qFit.totalFiltered, 1);
  assert.equal(qFit.pageJobs[0].title, 'Vendedor');
});

test('app.js remove carregamento eager de fit.json no bootstrap inicial e usa Worker v=2', () => {
  const app = fs.readFileSync(path.join(root, 'docs', 'app.js'), 'utf8');
  assert.doesNotMatch(app, /function scheduleFitLoad\(/);
  const bootstrapMatch = app.match(/function finishCatalogBootstrap\([\s\S]*?\n  \}/);
  assert.ok(bootstrapMatch, 'finishCatalogBootstrap não encontrada');
  assert.doesNotMatch(bootstrapMatch[0], /scheduleFitLoad/);
  assert.match(bootstrapMatch[0], /ensureFitIndexWhenNeeded\(\)/);
  assert.match(app, /new Worker\('\.\/jobs-worker\.js\?v=2'\)/);
});

test('jobs-worker.js faz fallback para vagas.json se portal-index vier malformado e sanitiza details_dir inseguro', async () => {
  const { index, chunks } = samplePortalFixture();
  const unsafeIndex = { ...index, details_dir: '../escape' };
  const fetched = [];
  const harness = loadWorkerHarness(async url => {
    const target = String(url);
    fetched.push(target);
    if (target.includes('portal-index.json')) return { ok: true, json: async () => unsafeIndex };
    if (target.includes('portal-details/chunk-000.json')) return { ok: true, json: async () => chunks['chunk-000.json'] };
    return { ok: false, json: async () => ({}) };
  });
  await harness.send({ type: 'load', requestId: 1, force: false });
  await harness.send({ type: 'query', requestId: 2, filters: {}, sort: 'recent', page: 1, pageSize: 2 });
  assert.deepEqual(fetched, ['./data/portal-index.json', './data/portal-details/chunk-000.json']);

  const brokenFetched = [];
  const fallbackHarness = loadWorkerHarness(async url => {
    const target = String(url);
    brokenFetched.push(target);
    if (target.includes('portal-index.json')) {
      return { ok: true, json: async () => ({ schema_version: 1, count: 1, jobs: {} }) };
    }
    if (target.includes('vagas.json')) {
      return {
        ok: true,
        json: async () => ({
          schema_version: 4,
          generated_at: '2026-12-13T12:00:00+00:00',
          count: 1,
          companies: 1,
          dict: {
            source: ['gupy'], company: ['Acme'], area: ['TI'], seniority: ['Pleno'],
            work_model: ['remote'], market: ['BR'], country: ['BR'], currency: ['BRL'],
          },
          jobs: {
            title: ['Dev'], src: [0], cmp: [0], area: [0], sen: [0], wm: [0], mk: [0], co: [0],
            city: ['SP'], pub: ['2026-12-13'], seen: ['2026-12-13'], exp: [''],
            url: ['https://example.com/1'], np: [1], sk: [''], smin: [null], smax: [null],
            cur: [0], pcd: [0], blind: [0], ct: ['CLT'],
          },
        }),
      };
    }
    return { ok: false, json: async () => ({}) };
  });
  const [res] = await fallbackHarness.send({ type: 'load', requestId: 10, force: false });
  assert.equal(res.meta.count, 1);
  assert.deepEqual(brokenFetched, ['./data/portal-index.json', './data/vagas.json']);
});
