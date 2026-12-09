import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const VALIDATOR = path.resolve(__dirname, '..', 'busca_vagas', 'validate_public_inhire.js');

function makeFixture(jobs) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'inhire-val-'));
  const companies = new Set(jobs.map(j => j.company)).size;
  const byWorkplace = {};
  for (const job of jobs) {
    byWorkplace[job.workplaceType] = (byWorkplace[job.workplaceType] || 0) + 1;
  }
  fs.writeFileSync(path.join(dir, 'vagas.json'), JSON.stringify(jobs), 'utf8');
  fs.writeFileSync(
    path.join(dir, 'meta.json'),
    JSON.stringify({
      schemaVersion: 2,
      collectedAt: '2026-12-08T12:00:00Z',
      totalJobs: jobs.length,
      companies,
      byWorkplace
    }),
    'utf8'
  );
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

test('validate_public_inhire aceita base válida sem PII', () => {
  const dir = makeFixture([validJob()]);
  try {
    const out = runValidator(dir);
    assert.match(out, /Base validada:/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('validate_public_inhire rejeita chaves privadas case-insensitive', () => {
  const dir = makeFixture([validJob({ Description: 'texto privado' })]);
  try {
    assert.throws(() => runValidator(dir), /campo privado/i);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('validate_public_inhire rejeita e-mail e telefone em campos públicos', () => {
  for (const job of [
    validJob({ title: 'Dev Python enviar CV para rh@empresa.com.br' }),
    validJob({ location: 'Contato WhatsApp (11) 98765-4321' }),
    validJob({ alerts: ['Fale com pessoa@dominio.com'] })
  ]) {
    const dir = makeFixture([job]);
    try {
      assert.throws(() => runValidator(dir), /PII/i);
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }
});
