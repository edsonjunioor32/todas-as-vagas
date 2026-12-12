const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const DATA_DIR = process.env.INHIRE_OUTPUT_DIR
  ? path.resolve(process.env.INHIRE_OUTPUT_DIR)
  : path.join(ROOT, 'jobs-dashboard', 'data', 'inhire');

function removeUnsafeStaging() {
  try {
    fs.unlinkSync(path.join(DATA_DIR, 'vagas.json'));
  } catch {}
}

function fail(message) {
  removeUnsafeStaging();
  throw new Error('Base pública inválida: ' + message);
}

function readJson(name) {
  const file = path.join(DATA_DIR, name);
  if (!fs.existsSync(file)) fail(name + ' não existe');
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch {
    fail(name + ' não contém JSON válido');
  }
}

function writeJsonAtomic(name, value) {
  const file = path.join(DATA_DIR, name);
  const temporary = file + '.tmp';
  try {
    fs.writeFileSync(temporary, JSON.stringify(value, null, 2) + '\n', 'utf8');
    fs.renameSync(temporary, file);
  } catch {
    try {
      fs.unlinkSync(temporary);
    } catch {}
    fail('não foi possível atualizar o staging validado');
  }
}

const sourceJobs = readJson('vagas.json');
const meta = readJson('meta.json');

if (!Array.isArray(sourceJobs) || sourceJobs.length === 0) fail('vagas.json deve conter ao menos uma vaga');
if (!meta || meta.schemaVersion !== 2) fail('meta.json deve usar schemaVersion 2');
if (meta.totalJobs !== sourceJobs.length) fail('a contagem de vagas não corresponde ao arquivo');
if (!meta.collectedAt || Number.isNaN(Date.parse(meta.collectedAt))) fail('data de atualização ausente');

const forbiddenKeys = new Set([
  'description',
  'descriptionsummary',
  'about',
  'requirements',
  'responsibilities',
  'benefits'
]);
const EMAIL_RE = /\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b/i;
const PHONE_RE = /(?<!\d)(?:\+?55[\s().-]*)?(?:\(?\d{2}\)?[\s.-]*)?(?:9\d{4}|[2-5]\d{3})[\s.-]?\d{4}(?!\d)/;
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?$/;
const requiredStrings = ['id', 'company', 'title', 'category', 'seniority', 'workplaceType', 'location', 'url'];
const allowedWorkplaceTypes = new Set(['Remoto', 'Híbrido', 'Presencial', 'Não informada']);

function safeFieldName(key) {
  const value = String(key || '').toLowerCase();
  return /^[a-z][a-z0-9_]{0,39}$/.test(value) ? value : 'campo';
}

function inspectPublicNode(node, parentKey = '', issues = new Set()) {
  if (Array.isArray(node)) {
    for (const item of node) inspectPublicNode(item, parentKey, issues);
    return issues;
  }
  if (node && typeof node === 'object') {
    for (const [key, value] of Object.entries(node)) {
      if (forbiddenKeys.has(key.toLowerCase())) issues.add('campo_privado:' + key.toLowerCase());
      inspectPublicNode(value, key, issues);
    }
    return issues;
  }
  if (typeof node === 'string') {
    if (EMAIL_RE.test(node)) issues.add('pii_email:' + safeFieldName(parentKey));
    if (
      parentKey !== 'url' &&
      parentKey !== 'id' &&
      !ISO_DATE_RE.test(node.trim()) &&
      PHONE_RE.test(node)
    ) {
      issues.add('pii_telefone:' + safeFieldName(parentKey));
    }
  }
  return issues;
}

function inspectJob(job) {
  const issues = new Set();
  if (!job || typeof job !== 'object' || Array.isArray(job)) {
    return ['registro_invalido'];
  }
  for (const key of requiredStrings) {
    if (typeof job[key] !== 'string' || !job[key].trim()) issues.add('campo_ausente:' + key);
  }
  if (!allowedWorkplaceTypes.has(job.workplaceType)) issues.add('modalidade_invalida');
  if (typeof job.company === 'string' && /^demo$/i.test(job.company.trim())) issues.add('tenant_demo');
  if (typeof job.url !== 'string' || !/^https:\/\/[a-z0-9-]+\.inhire\.app\/vagas\//i.test(job.url)) {
    issues.add('link_invalido');
  }
  if (!Array.isArray(job.contractTypes) || !Array.isArray(job.alerts)) issues.add('contratos_ou_alertas_invalidos');
  inspectPublicNode(job, '', issues);
  return [...issues];
}

function countBy(values) {
  const counts = {};
  for (const value of values) counts[value] = (counts[value] || 0) + 1;
  return Object.fromEntries(Object.entries(counts).sort((a, b) => b[1] - a[1]));
}

const inputCompanies = new Set(sourceJobs.map(job => job && job.company).filter(Boolean)).size;
if (meta.companies !== inputCompanies) fail('a contagem de empresas não corresponde ao arquivo');
const workplaceTotal = Object.values(meta.byWorkplace || {}).reduce((sum, value) => sum + Number(value || 0), 0);
if (workplaceTotal !== sourceJobs.length) fail('a contagem por modalidade não corresponde ao arquivo');

const validCandidates = [];
const quarantineReasons = {};
let quarantinedJobs = 0;
for (const job of sourceJobs) {
  const reasons = inspectJob(job);
  if (reasons.length) {
    quarantinedJobs += 1;
    for (const reason of reasons) quarantineReasons[reason] = (quarantineReasons[reason] || 0) + 1;
  } else {
    validCandidates.push(job);
  }
}

const ids = new Set();
const jobs = [];
for (const job of validCandidates) {
  if (ids.has(job.id)) {
    quarantinedJobs += 1;
    quarantineReasons.id_duplicado = (quarantineReasons.id_duplicado || 0) + 1;
    continue;
  }
  ids.add(job.id);
  jobs.push(job);
}

if (jobs.length === 0) {
  const summary = Object.entries(quarantineReasons).sort((a, b) => a[0].localeCompare(b[0]))
    .map(([reason, count]) => reason + '=' + count).join(', ');
  fail('nenhuma vaga segura após a quarentena (' + (summary || 'sem motivo classificado') + ')');
}

if (quarantinedJobs > 0) {
  meta.totalJobs = jobs.length;
  meta.companies = new Set(jobs.map(job => job.company)).size;
  meta.jobsWithAlerts = jobs.filter(job => job.alerts.length).length;
  meta.byWorkplace = countBy(jobs.map(job => job.workplaceType));
  meta.byCategory = countBy(jobs.map(job => job.category));
  meta.byContract = countBy(jobs.flatMap(job => job.contractTypes.length ? job.contractTypes : ['Não informado']));
  meta.quarantinedJobs = quarantinedJobs;
  meta.quarantineReasons = Object.fromEntries(Object.entries(quarantineReasons).sort((a, b) => a[0].localeCompare(b[0])));
  writeJsonAtomic('vagas.json', jobs);
  writeJsonAtomic('meta.json', meta);
  console.log('Quarentena InHire: ' + quarantinedJobs + ' vaga(s) isolada(s); motivos agregados: ' +
    Object.entries(meta.quarantineReasons).map(([reason, count]) => reason + '=' + count).join(', '));
}

const dataSize = fs.statSync(path.join(DATA_DIR, 'vagas.json')).size;
if (dataSize > 15 * 1024 * 1024) fail('vagas.json excede 15 MB');

console.log('Base validada: ' + jobs.length + ' vagas, ' + meta.companies +
  ' empresas, ' + (dataSize / 1024 / 1024).toFixed(2) + ' MB.');
