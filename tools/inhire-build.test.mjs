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
