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
  /paused_sources/,
  'Fontes pausadas de propósito não entram no alerta de indisponibilidade.'
);
assert.match(
  app,
  /sem responder há pelo menos/,
  'O alerta deve dizer que a falha acumulou o limiar de horas, não que foi nesta atualização.'
);
assert.match(
  app,
  /janela normal de publicação/,
  'A preservação de fonte falha vai até a janela de publicação, não até fresh_days.'
);
assert.doesNotMatch(
  app,
  /preservados por até/,
  'A frase imprecisa de preservação por até 3 dias deve sair.'
);
assert.match(
  fs.readFileSync(path.join(root, 'docs', 'index.html'), 'utf8'),
  /<details class="source-warning" id="sourceWarning" hidden>/,
  'O alerta de portais deve ser um details recolhido por padrão, sem atributo open.'
);
assert.doesNotMatch(
  fs.readFileSync(path.join(root, 'docs', 'index.html'), 'utf8'),
  /id="sourceWarning"[^>]*\bopen\b/,
  'O alerta de portais não deve nascer expandido.'
);
assert.match(
  app,
  /elements\.sourceWarning\.open = false;/,
  'Cada renderização deve manter o alerta recolhido até o clique do usuário.'
);
assert.match(
  app,
  /sourceWarningSummary\.textContent = `Alguns portais estão sem responder há pelo menos \$\{warningHours\} horas \(\$\{warningSources\.length\}\) — ver detalhes`/,
  'O estado recolhido deve mostrar a contagem de portais sem responder.'
);
assert.match(
  app,
  /sourceWarningDetails\.textContent = `Alguns portais estão sem responder há pelo menos \$\{warningHours\} horas: \$\{warningSources\.map\(sourceLabel\)\.join\(', '\)\}\. As vagas já vistas desses portais continuam exibidas até saírem da janela normal de publicação\.`/,
  'O estado expandido deve manter a lista completa e a explicação idênticas.'
);
assert.match(
  app,
  /elements\.sourceWarning\.hidden = true;/,
  'Sem portal falhando, o alerta continua oculto.'
);

console.log('Filtro sem seleção não gera chips fantasma.');

const html = fs.readFileSync(path.join(root, 'docs', 'index.html'), 'utf8');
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
// Analytics: coleta por padrão, recusa salva e DNT/GPC bloqueiam.
{
  const vm = await import('node:vm');
  const code = fs.readFileSync(path.join(root, 'docs', 'analytics.js'), 'utf8');
  const { test } = await import('node:test');
  const runAnalytics = ({ stored = '', dnt, gpc, failRead, failWrite } = {}) => {
    const scripts = [];
    const events = new EventTarget();
    let click;
    const button = {
      setAttribute() {},
      addEventListener: (event, fn) => { click = fn; },
      textContent: '',
      disabled: false,
    };
    const status = { textContent: '' };
    const store = { value: stored };
    const sandbox = {
      navigator: { doNotTrack: dnt, globalPrivacyControl: gpc },
      addEventListener: events.addEventListener.bind(events),
      localStorage: {
        getItem() {
          if (failRead) throw new Error('Leitura bloqueada');
          return store.value || null;
        },
        setItem(key, value) {
          if (failWrite) throw new Error('Gravação bloqueada');
          store.value = value;
        },
      },
      document: {
        readyState: 'complete',
        querySelector: (selector) => (selector.includes('Toggle') ? button : status),
        createElement: () => ({}),
        head: { append: (script) => scripts.push(script.src) },
        addEventListener() {},
      },
      Date,
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    vm.runInContext(code, sandbox);
    const changeInOtherTab = (newValue) => {
      const oldValue = store.value || null;
      store.value = newValue;
      events.dispatchEvent(Object.assign(new Event('storage'), {
        key: 'todas-as-vagas-analytics-consent',
        storageArea: sandbox.localStorage,
        oldValue, newValue,
      }));
    };
    return { scripts, button, status, store, sandbox, click: () => click(), changeInOtherTab };
  };

  const padrao = runAnalytics();
  assert.equal(padrao.scripts.length, 1, 'Sem escolha salva, a coleta é o padrão.');
  assert.match(padrao.scripts[0], /G-BZS6WQQHDB/);
  assert.equal(padrao.button.textContent, 'Desativar métricas');

  const recusado = runAnalytics({ stored: 'denied' });
  assert.equal(recusado.scripts.length, 0, 'Recusa salva bloqueia a coleta.');
  assert.equal(recusado.button.textContent, 'Permitir métricas');
  recusado.click();
  assert.equal(recusado.scripts.length, 1, 'Permitir volta a coletar.');
  assert.equal(recusado.store.value, 'granted');

  const dnt = runAnalytics({ dnt: '1' });
  assert.equal(dnt.scripts.length, 0, 'DNT do navegador bloqueia a coleta.');
  assert.equal(dnt.button.disabled, true);

  const desativado = runAnalytics();
  desativado.click();
  assert.equal(desativado.store.value, 'denied', 'Desativar salva a recusa.');
  assert.equal(desativado.sandbox['ga-disable-G-BZS6WQQHDB'], true);

  const assertGtagBlocked = ({ sandbox }) => {
    const before = sandbox.dataLayer.length;
    sandbox.gtag('event', 'teste');
    assert.equal(sandbox.dataLayer.length, before, 'gtag deve ignorar o evento.');
  };

  test('GPC prevalece sobre permissão salva', () => {
    const page = runAnalytics({ stored: 'granted', gpc: true });
    assert.equal(page.scripts.length, 0);
    assert.equal(page.button.disabled, true);
    assertGtagBlocked(page);
  });

  test('Falha de leitura bloqueia a coleta por padrão', () => {
    const page = runAnalytics({ failRead: true });
    assert.equal(page.scripts.length, 0);
    assertGtagBlocked(page);
  });

  test('Falha de gravação preserva a recusa na página e atualiza o botão', () => {
    const page = runAnalytics({ stored: 'granted', failWrite: true });
    assert.equal(page.scripts.length, 1);
    page.click();
    assert.equal(page.store.value, 'granted');
    assert.equal(page.sandbox['ga-disable-G-BZS6WQQHDB'], true);
    assertGtagBlocked(page);
    assert.equal(page.button.textContent, 'Permitir métricas');
  });

  test('Reativar libera eventos sem duplicar o script', () => {
    const page = runAnalytics();
    assert.equal(page.scripts.length, 1);
    page.click();
    assertGtagBlocked(page);
    page.click();
    assert.equal(page.scripts.length, 1);
    assert.equal(page.sandbox['ga-disable-G-BZS6WQQHDB'], false);
    const before = page.sandbox.dataLayer.length;
    page.sandbox.gtag('event', 'teste');
    assert.equal(page.sandbox.dataLayer.length, before + 1);
  });

  test('Evento storage de recusa em outra aba desativa a coleta nesta aba', () => {
    const page = runAnalytics({ stored: 'granted' });
    assert.equal(page.scripts.length, 1);
    page.changeInOtherTab('denied');
    assert.equal(page.sandbox['ga-disable-G-BZS6WQQHDB'], true);
    assert.equal(page.button.textContent, 'Permitir métricas');
    assertGtagBlocked(page);
  });
}
