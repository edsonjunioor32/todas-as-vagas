import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const VALIDATOR = path.resolve(__dirname, '..', 'busca_vagas', 'validate_public_inhire.js');

function makeFixture(jobs) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'inhire-val-'));
  const companies = new Set(jobs.map(j => j.company).filter(Boolean)).size;
  const byWorkplace = {};
  for (const job of jobs) {
    byWorkplace[job.workplaceType] = (byWorkplace[job.workplaceType] || 0) + 1;
  }
  fs.writeFileSync(path.join(dir, 'vagas.json'), JSON.stringify(jobs), 'utf8');
  fs.writeFileSync(path.join(dir, 'meta.json'), JSON.stringify({
    schemaVersion: 2,
    collectedAt: '2026-12-12T12:00:00Z',
    totalJobs: jobs.length,
    companies,
    byWorkplace
  }), 'utf8');
  return dir;
}

function validJob(overrides = {}) {
  return {
    id: 'tenant:job-1',
    company: 'Acme Brasil',
    title: 'Engenheiro de Software',
    category: 'TI e Desenvolvimento',
    seniority: 'Sênior/Especialista',
    workplaceType: 'Remoto',
    location: 'São Paulo - SP',
    contractTypes: ['CLT'],
    alerts: [],
    url: 'https://acme.inhire.app/vagas/12345678-1234-1234-1234-1234567890ab',
    ...overrides
  };
}

function runValidator(dir) {
  return execFileSync(process.execPath, [VALIDATOR], {
    env: { ...process.env, INHIRE_OUTPUT_DIR: dir },
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe']
  });
}

function runValidatorResult(dir) {
  return spawnSync(process.execPath, [VALIDATOR], {
    env: { ...process.env, INHIRE_OUTPUT_DIR: dir },
    encoding: 'utf8'
  });
}

test('validate_public_inhire aceita base válida sem PII', () => {
  const dir = makeFixture([validJob()]);
  try {
    const out = runValidator(dir);
    assert.match(out, /Base validada:/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('validate_public_inhire coloca em quarentena somente o registro com campo privado', () => {
  const unsafe = validJob({ id: 'tenant:job-2', Description: 'conteúdo privado' });
  const dir = makeFixture([validJob(), unsafe]);
  try {
    const result = runValidatorResult(dir);
    assert.equal(result.status, 0, result.stderr);
    const jobs = JSON.parse(fs.readFileSync(path.join(dir, 'vagas.json'), 'utf8'));
    const meta = JSON.parse(fs.readFileSync(path.join(dir, 'meta.json'), 'utf8'));
    assert.equal(jobs.length, 1);
    assert.equal(meta.totalJobs, 1);
    assert.equal(meta.companies, 1);
    assert.equal(meta.byWorkplace.Remoto, 1);
    assert.equal(meta.quarantinedJobs, 1);
    assert.match(result.stdout, /Quarentena InHire: 1 vaga/);
    assert.doesNotMatch(result.stdout + result.stderr, /conteúdo privado/i);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('validate_public_inhire isola PII por vaga e não imprime o conteúdo detectado', () => {
  const cases = [
    { id: 'tenant:job-2', title: 'Dev Python enviar CV para rh@empresa.com.br' },
    { id: 'tenant:job-3', location: 'Contato WhatsApp (11) 98765-4321' },
    { id: 'tenant:job-4', alerts: ['Fale com pessoa@dominio.com'] },
    { id: 'tenant:job-5', location: 'Telefone local 3234-5678' }
  ];
  for (const unsafe of cases) {
    const dir = makeFixture([validJob(), validJob(unsafe)]);
    try {
      const result = runValidatorResult(dir);
      assert.equal(result.status, 0, result.stderr);
      const jobs = JSON.parse(fs.readFileSync(path.join(dir, 'vagas.json'), 'utf8'));
      assert.equal(jobs.length, 1);
      assert.doesNotMatch(result.stdout + result.stderr, /rh@empresa\.com\.br|98765-4321|pessoa@dominio\.com|3234-5678/i);
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }
});

test('validate_public_inhire invalida a fonte inteira quando não sobra vaga segura', () => {
  const dir = makeFixture([validJob({ title: 'Contato rh@empresa.com.br' })]);
  try {
    const result = runValidatorResult(dir);
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /nenhuma vaga segura após a quarentena/i);
    assert.doesNotMatch(result.stdout + result.stderr, /rh@empresa\.com\.br/i);
    assert.equal(fs.existsSync(path.join(dir, 'vagas.json')), false);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
