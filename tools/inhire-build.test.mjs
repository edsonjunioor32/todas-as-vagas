import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const BUILD_SRC = fs.readFileSync(path.resolve(__dirname, '..', 'busca_vagas', 'build_public_inhire.js'), 'utf8');
const HARVEST_SRC = fs.readFileSync(path.resolve(__dirname, '..', 'busca_vagas', 'harvest_inhire_public.js'), 'utf8');

test('harvest_inhire_public decodifica %2f antes de extrair subdomínios', () => {
  assert.match(HARVEST_SRC, /%2f/i);
});

test('build_public_inhire não retenta HTTP 404/4xx permanentes', () => {
  assert.match(BUILD_SRC, /error\.status\s*>=\s*400\s*&&\s*error\.status\s*<\s*500/);
});

import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const {
  cachedJobsForFailedTenants,
  deduplicateTenants,
  fetchTenantListing,
  hasValidTenantListing,
  resolvedTenantIdentity
} = require('../busca_vagas/inhire_tenant_resolver.js');

test('tenant com jobsPage vazio é válido, mas resposta sem jobsPage é falha estrutural', () => {
  assert.equal(hasValidTenantListing({ tenantName: 'Empresa', jobsPage: [] }), true);
  assert.equal(hasValidTenantListing({ tenantName: 'Empresa' }), false);
  assert.equal(hasValidTenantListing({ tenantName: 'Empresa', jobsPage: null }), false);
});

test('resolver público extrai tenant canônico ativo da configuração do subdomínio', () => {
  assert.deepEqual(
    resolvedTenantIdentity({ subdomain: { tenantId: 'alconkofre' }, tenant: { status: 'active' } }),
    { tenantId: 'alconkofre', status: 'active', active: true }
  );
});

test('listagem 404 resolve alias ativo e tenta uma vez com o tenant canônico', async () => {
  const calls = [];
  const fetchJson = async (url, headers) => {
    calls.push({ url, headers });
    if (calls.length === 1) return { __error: 'HTTP 404', __status: 404 };
    if (calls.length === 2) return { subdomain: { tenantId: 'alconkofre' }, tenant: { status: 'active' } };
    return { tenantName: 'Aldak Tecnologia', jobsPage: [] };
  };
  const result = await fetchTenantListing('aldaktecnologia', {
    api: 'https://api.inhire.app/job-posts/public/pages',
    resolveApi: 'https://api.inhire.app/tenants/public/config/resolve/',
    headers: { Accept: 'application/json' },
    fetchJson
  });
  assert.equal(result.tenantId, 'alconkofre');
  assert.equal(result.resolvedAlias, true);
  assert.equal(result.data.tenantName, 'Aldak Tecnologia');
  assert.equal(calls.length, 3);
  assert.equal(calls[0].headers['X-Tenant'], 'aldaktecnologia');
  assert.equal(calls[2].headers['X-Tenant'], 'alconkofre');
});

test('falha diferente de 404 não aciona resolução de alias', async () => {
  let calls = 0;
  const fetchJson = async () => {
    calls += 1;
    return { __error: 'HTTP 403', __status: 403 };
  };
  const result = await fetchTenantListing('tenant', {
    api: 'https://api.inhire.app/job-posts/public/pages',
    resolveApi: 'https://api.inhire.app/tenants/public/config/resolve/',
    headers: {},
    fetchJson
  });
  assert.equal(result.tenantId, 'tenant');
  assert.equal(result.resolvedAlias, false);
  assert.equal(calls, 1);
});

test('falha transitória resolve identidade canônica para cache sem repetir listagem', async () => {
  const calls = [];
  const fetchJson = async (url, headers) => {
    calls.push({ url, headers });
    if (calls.length === 1) return { __error: 'HTTP 503', __status: 503 };
    return { subdomain: { tenantId: 'alconkofre' }, tenant: { status: 'active' } };
  };
  const result = await fetchTenantListing('aldaktecnologia', {
    api: 'https://api.inhire.app/job-posts/public/pages',
    resolveApi: 'https://api.inhire.app/tenants/public/config/resolve/',
    headers: {},
    fetchJson
  });
  assert.equal(result.tenantId, 'alconkofre');
  assert.equal(result.resolvedAlias, false);
  assert.equal(result.data.__status, 503);
  assert.equal(calls.length, 2);
  assert.match(calls[1].url, /resolve\/aldaktecnologia$/);
});

test('deduplica aliases pelo ID canônico e mantém a URL pública do alias', () => {
  const tenants = deduplicateTenants([
    { slug: 'alconkofre', tenantId: 'alconkofre' },
    { slug: 'aldaktecnologia', tenantId: 'alconkofre' }
  ]);
  assert.deepEqual(tenants, [{ slug: 'aldaktecnologia', tenantId: 'alconkofre' }]);
});

test('preserva apenas vagas em cache dos tenants cuja listagem falhou', () => {
  const previous = [
    { id: 'tenant-a:job-1', careerPage: 'https://tenant-a.inhire.app/vagas' },
    { id: 'tenant-b:job-2', careerPage: 'https://tenant-b.inhire.app/vagas' }
  ];
  const retained = cachedJobsForFailedTenants(previous, [{ slug: 'tenant-a' }], []);
  assert.deepEqual(retained, [previous[0]]);
});
test('não restaura cache de alias que falhou quando o tenant canônico coletou com sucesso', () => {
  const previous = [
    { id: 'alconkofre:job-antiga', careerPage: 'https://aldaktecnologia.inhire.app/vagas' }
  ];
  const retained = cachedJobsForFailedTenants(
    previous,
    [{ slug: 'aldaktecnologia', tenantId: 'aldaktecnologia' }],
    [],
    ['alconkofre']
  );
  assert.deepEqual(retained, []);
});
