/**
 * Atualiza a lista de possíveis subdomínios InHire usando fontes da web aberta.
 * Objetivo de cobertura: TODOS os tenants públicos, não só os já conhecidos.
 * Por isso nenhuma fonte aqui tem teto fixo de páginas/índices/resultados: cada
 * uma é percorrida até esvaziar (resumeKey / search_after / page / todos os
 * índices do Common Crawl). Falhas isoladas não interrompem a rotina: o coletor
 * principal também usa a lista-base versionada em inhire_tenants_seed.json.
 *
 * Fontes: Wayback CDX, urlscan, crt.sh, Common Crawl, snapshot público
 * (public-data/data/vagas.json, feedback loop) e revalidação da blocklist INFRA
 * via resolve público da InHire. O tenant 'akadseguros' (Akad Seguros) é o teste
 * de regressão desta cobertura: ele estava ativo e fora da seed.
 */
const fs = require('fs');
const path = require('path');

const DIR = __dirname;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

const SEED_FILE = 'inhire_tenants_seed.json';
const RESOLVE_API = 'https://api.inhire.app/tenants/public/config/resolve/';
const PUBLIC_DATA_URL = 'https://raw.githubusercontent.com/edsonjunioor32/todas-as-vagas/public-data/data/vagas.json';
const INFRA = new Set([
  'www', 'api', 'auth', 'app', 'status', 'mcp', 'mcp-dev', 'inhub', 'login',
  'admin', 'inhire-admin', 'saml-setup', 'sso-setup', 'preview', 'senior',
  'files', 'portal', 'board', 'people', 'new', 'novo', 'conteudo', 'docs',
  'email', 'lp', 'hub', 'webinar', 'analytics', 'analytics-ss'
]);
const discovered = new Set();

function addDiscoveredSlug(value) {
  const slug = String(value || '').toLowerCase().trim();
  if (!/^[a-z0-9-]{2,}$/.test(slug) || INFRA.has(slug)) return false;
  discovered.add(slug);
  return true;
}

function collectFromText(value) {
  const text = String(value || '').replace(/\\\//g, '/').replace(/%2f/gi, '/');
  for (const match of text.matchAll(/\b([a-z0-9-]+)\.inhire\.app\b/gi)) {
    addDiscoveredSlug(match[1]);
  }
}

async function resolveTenantActive(slug) {
  // Validador canônico, sem auth: o resolve público confirma existência e status.
  try {
    const data = JSON.parse(await getText(RESOLVE_API + encodeURIComponent(slug), 20000));
    const tenant = data && data.tenant ? data.tenant : data;
    return tenant && String(tenant.status || '').toLowerCase() === 'active';
  } catch {
    return false;
  }
}

async function revalidateInfra() {
  // A blocklist INFRA nunca é permanente: um slug bloqueado só continua fora se
  // o resolve público confirmar que ele não é um tenant ativo.
  const candidates = new Set();
  for (const file of [SEED_FILE, 'inhire_tenants.json', 'inhire_all_tenants.json']) {
    try {
      for (const tenant of JSON.parse(fs.readFileSync(path.join(DIR, file), 'utf8').replace(/^\uFEFF/, ''))) {
        const slug = String(tenant && tenant.slug || '').toLowerCase().trim();
        if (INFRA.has(slug)) candidates.add(slug);
      }
    } catch {}
  }
  const confirmed = [];
  for (const slug of [...candidates].sort()) {
    if (await resolveTenantActive(slug)) {
      discovered.add(slug);
      confirmed.push(slug);
    }
    await sleep(250);
  }
  console.log('[INFRA] ' + confirmed.length + ' de ' + candidates.size + ' slugs bloqueados revalidados como tenants ativos: ' + (confirmed.join(', ') || 'nenhum') + '.');
}

async function publicDataSnapshot() {
  // Feedback loop: todo tenant com vaga já publicada no snapshot público existe.
  // Hoje são ~409 slugs, todos já na seed — o valor é detectar a deriva futura.
  console.log('[Snapshot public-data] extraindo slugs das URLs já publicadas...');
  try {
    const data = JSON.parse(await getText(PUBLIC_DATA_URL, 120000));
    const urls = (data && data.jobs && Array.isArray(data.jobs.url)) ? data.jobs.url : [];
    let found = 0;
    for (const url of urls) {
      const match = String(url || '').match(/https?:\/\/([a-z0-9-]+)\.inhire\.app/i);
      if (match && addDiscoveredSlug(match[1])) found += 1;
    }
    console.log('[Snapshot public-data] ' + found + ' slugs; acumulados: ' + discovered.size + '.');
  } catch (error) {
    console.log(`[Snapshot public-data] indisponível: ${error.message}`);
  }
}

function mergeDiscoveredIntoSeed() {
  let current = [];
  try {
    current = JSON.parse(fs.readFileSync(path.join(DIR, SEED_FILE), 'utf8').replace(/^\uFEFF/, ''));
  } catch {}

  const bySlug = new Map();
  for (const item of Array.isArray(current) ? current : []) {
    const slug = String(item && item.slug || '').toLowerCase().trim();
    if (!/^[a-z0-9-]{2,}$/.test(slug) || INFRA.has(slug)) continue;
    const tenantName = String(item && item.tenantName || slug).trim() || slug;
    bySlug.set(slug, { slug, tenantName });
  }

  const before = bySlug.size;
  for (const slug of [...discovered].sort()) {
    if (!bySlug.has(slug)) bySlug.set(slug, { slug, tenantName: slug });
  }

  const merged = [...bySlug.values()].sort((a, b) => a.slug.localeCompare(b.slug));
  const changed = JSON.stringify(current) !== JSON.stringify(merged);
  if (changed) {
    writeIfUseful(SEED_FILE, JSON.stringify(merged, null, 2) + '\n');
  }
  console.log('[Seed] ' + (merged.length - before) + ' novos candidatos; ' + merged.length + ' tenants candidatos persistidos.');
}


async function getText(url, timeout = 45000) {
  const response = await fetch(url, {
    headers: { 'User-Agent': 'radar-vagas/3.0' },
    signal: AbortSignal.timeout(timeout)
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.text();
}

function writeIfUseful(file, content) {
  if (!content || !String(content).trim()) return false;
  fs.writeFileSync(path.join(DIR, file), content, 'utf8');
  return true;
}

async function wayback() {
  // Sem teto: percorre todas as páginas com resumeKey até esvaziar. Com
  // output=json + showResumeKey=true, a chave vem como última linha do lote.
  console.log('[Wayback] procurando subdomínios...');
  let resumeKey = '';
  let pages = 0;
  const allText = [];
  try {
    for (;;) {
      const url = 'https://web.archive.org/cdx/search/cdx?url=*.inhire.app/*&output=json&fl=original&collapse=urlkey&filter=statuscode:200&showResumeKey=true&limit=100000'
        + (resumeKey ? `&resumeKey=${encodeURIComponent(resumeKey)}` : '');
      const rows = JSON.parse(await getText(url, 120000));
      if (!Array.isArray(rows) || !rows.length) break;
      pages += 1;
      let nextKey = '';
      const lines = [];
      for (const row of rows) {
        const value = Array.isArray(row) ? String(row[0] || '') : '';
        if (/^https?:\/\//i.test(value)) lines.push(value);
        else if (value) nextKey = value;
      }
      const text = lines.join('\n');
      if (text) allText.push(text);
      collectFromText(text);
      if (!nextKey || nextKey === resumeKey) break;
      resumeKey = nextKey;
      await sleep(500);
    }
    writeIfUseful('wb_app.txt', allText.join('\n'));
    console.log('[Wayback] ' + pages + ' páginas; acumulados: ' + discovered.size + '.');
  } catch (error) {
    console.log(`[Wayback] indisponível: ${error.message}`);
  }
}

async function urlscan() {
  console.log('[urlscan] procurando subdomínios...');
  const base = 'https://urlscan.io/api/v1/search/?q=domain:inhire.app&size=100';
  let searchAfter = '';
  const all = [];
  try {
    // Sem teto de páginas: segue search_after até a API devolver menos de 100
    // resultados ou ficar sem cursor. (O teto antigo de 20/30 páginas cortava a
    // enumeração no meio.)
    for (let page = 0; ; page += 1) {
      const url = `${base}${searchAfter ? `&search_after=${encodeURIComponent(searchAfter)}` : ''}`;
      const response = JSON.parse(await getText(url, 30000));
      collectFromText(JSON.stringify(response));
      const results = Array.isArray(response.results) ? response.results : [];
      all.push(...results);
      if (results.length < 100) break;
      const sort = results.at(-1) && results.at(-1).sort;
      if (!Array.isArray(sort) || !sort.length) break;
      searchAfter = sort.join(',');
      await sleep(1400);
    }
    writeIfUseful('us_app_paged.json', JSON.stringify({ results: all }));
    console.log('[urlscan] ' + all.length + ' resultados; acumulados: ' + discovered.size + '.');
  } catch (error) {
    console.log(`[urlscan] indisponível: ${error.message}`);
  }
}

async function crtSh() {
  console.log('[crt.sh] procurando certificados para subdomínios...');
  try {
    const text = await getText('https://crt.sh/?q=%25.inhire.app&output=json', 60000);
    writeIfUseful('crt_inhire.json', text);
    collectFromText(text);
    console.log('[crt.sh] acumulados: ' + discovered.size + '.');
  } catch (error) {
    console.log('[crt.sh] indisponível: ' + error.message);
  }
}

async function commonCrawl() {
  // Sem teto: TODOS os índices de collinfo.json (o limite antigo de 24/48
  // deixava índices de fora) e, dentro de cada índice, todas as páginas
  // (page=0,1,2...) até a resposta vir vazia.
  console.log('[Common Crawl] procurando subdomínios...');
  let indexes;
  try {
    const info = JSON.parse(await getText('https://index.commoncrawl.org/collinfo.json', 30000));
    indexes = info.map(item => item.id);
  } catch (error) {
    console.log(`[Common Crawl] índices indisponíveis: ${error.message}`);
    return;
  }

  const chunks = [];
  for (const index of indexes) {
    let pages = 0;
    try {
      for (let page = 0; ; page += 1) {
        const text = await getText(
          `https://index.commoncrawl.org/${index}-index?url=*.inhire.app/*&output=json&fl=url&filter=status:200&page=${page}`,
          45000
        );
        if (!text.trim()) break;
        pages += 1;
        collectFromText(text);
        chunks.push(text.trim());
        await sleep(350);
      }
      console.log(`  ${index}: ${pages} páginas`);
    } catch (error) {
      console.log(`  ${index}: sem resposta útil`);
    }
    await sleep(350);
  }
  writeIfUseful('cc_app.jsonl', `${chunks.join('\n')}\n`);
}

(async () => {
  await wayback();
  await urlscan();
  await crtSh();
  await commonCrawl();
  await publicDataSnapshot();
  await revalidateInfra();
  mergeDiscoveredIntoSeed();
  console.log('[Descoberta] concluída; ' + discovered.size + ' hosts públicos candidatos encontrados.');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
