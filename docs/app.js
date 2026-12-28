(() => {
  'use strict';

  const PAGE_SIZE = 24;
  const THEME_KEY = 'todas-as-vagas-theme';
  const themePreference = window.matchMedia('(prefers-color-scheme: dark)');
  const collator = new Intl.Collator('pt-BR', { sensitivity: 'base', numeric: true });
  const numberFormatter = new Intl.NumberFormat('pt-BR');
  const ratingFormatter = new Intl.NumberFormat('pt-BR', {
    minimumFractionDigits: 1,
    maximumFractionDigits: 2
  });
  const dateTimeFormatter = new Intl.DateTimeFormat('pt-BR', {
    dateStyle: 'short',
    timeStyle: 'short',
    timeZone: 'America/Fortaleza'
  });
  const dateFormatter = new Intl.DateTimeFormat('pt-BR', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    timeZone: 'America/Fortaleza'
  });
  const timeFormatter = new Intl.DateTimeFormat('pt-BR', {
    timeZone: 'America/Fortaleza',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23'
  });
  const currencyFormatters = new Map();
  function getCurrencyFormatter(currency) {
    const code = currency || 'BRL';
    let formatter = currencyFormatters.get(code);
    if (!formatter) {
      formatter = new Intl.NumberFormat('pt-BR', {
        style: 'currency',
        currency: code,
        maximumFractionDigits: code === 'BRL' ? 2 : 0
      });
      currencyFormatters.set(code, formatter);
    }
    return formatter;
  }
  const SOURCE_LABELS = {
    inhire: 'InHire',
    empregare: 'Empregare',
    gupy: 'Gupy',
    solides: 'Sólides',
    petlove: 'Petlove',
    economart: 'Economart',
    savegnago: 'Grupo Savegnago',
    grupoluck: 'Grupo Luck',
    grupokoch: 'Grupo Koch',
    atakarejo: 'Atakarejo',
    bravante: 'Grupo Bravante',
    supermercadosvianense: 'Supermercados Vianense',
    recibom: 'Recibom',
    vagasdiaadia: 'Atacadão Dia a Dia',
    grupovanguarda: 'Grupo Vanguarda',
    tirol: 'Laticínios Tirol',
    novomateus: 'Novo Mateus',
    insi: 'Insi',
    tagguirh: 'Taggui RH',
    geekhunter: 'GeekHunter',
    stone: 'Stone',
    ifood: 'iFood',
    picpay: 'PicPay',
    bancooriginal: 'Banco Original',
    braskem: 'Braskem',
    gmfinancial: 'GM Financial',
    dell: 'Dell Technologies',
    arcelormittal: 'ArcelorMittal',
    grupomateus: 'Grupo Mateus',
    autozone: 'AutoZone',
    nov: 'NOV',
    arcorbrasil: 'Arcor Brasil',
    magalu: 'Magalu',
    pacaembu: 'Pacaembu',
    grupoedsonqueiroz: 'Grupo Edson Queiroz',
    sherwinwilliams: 'Sherwin-Williams',
    cyncly: 'Cyncly',
    ulsolutions: 'UL Solutions',
    americantowerbrazil: 'American Tower Brazil',
    ihg: 'IHG',
    hoya: 'Hoya',
    convergint: 'Convergint',
    bancobmg: 'Banco Bmg / help! (CB Fácil)',
    elerarenovaveis: 'Elera Renováveis',
    'coca-colafemsa': 'Coca-Cola FEMSA',
    arcadis: 'Arcadis',
    softtek: 'Softtek',
    johndeere: 'John Deere',
    fortive: 'Fortive',
    astrazeneca: 'AstraZeneca',
    eaton: 'Eaton',
    corteva: 'Corteva Agriscience',
    lgcns: 'LG CNS',
    dsm: 'DSM',
    microsoft: 'Microsoft',
    autodesk: 'Autodesk',
    bcg: 'BCG',
    faurecia: 'Faurecia',
    bostonscientific: 'Boston Scientific',
    ericsson: 'Ericsson',
    morganstanley: 'Morgan Stanley',
    paypal: 'PayPal',
    amdocs: 'Amdocs',
    britishcouncil: 'British Council',
    infineon: 'Infineon',
    nvidia: 'NVIDIA',
    'g-mining-services': 'G Mining Services',
    onerpm: 'ONErpm',
    perle: 'Perle',
    quartile: 'Quartile',
    'accommodations-plus-international': 'Accommodations Plus International',
    latitudesh: 'Latitude.sh',
    'eurasia-group': 'Eurasia Group',
    'oneclick-code': 'OneClick Code',
    selfpublishingcom: 'selfpublishing.com',
    terradot: 'Terradot',
    hilbert: 'Hilbert',
    'must-university': 'MUST University',
    commandlink: 'CommandLink',
    onfleet: 'Onfleet',
    'sunco-lighting': 'SUNCO',
    caliza: 'Caliza Financial Technologies',
    wingz: 'Wingz',
    argyle: 'Argyle',
    rallyware: 'Rallyware',
    'well-done-chemical': 'Well Done Chemical',
    'ip-house': 'IP House',
    brcondos: 'BRCondos',
    inevent: 'InEvent',
    cheesecakelabs: 'Cheesecake Labs',
    allianceit: 'AllianceIT',
    zeitview: 'Zeitview',
    'vida-shoes': 'Vida Shoes International',
    edclub: 'EDCLUB',
    pandape: 'Pandapé',
    themuse: 'The Muse',
    remotive: 'Remotive',
    jobicy: 'Jobicy',
    remoteok: 'Remote OK',
    himalayas: 'Himalayas',
    workingnomads: 'Working Nomads',
    arbeitnow: 'Arbeitnow',
    weworkremotely: 'We Work Remotely',
    greenhouse: 'Greenhouse',
    lever: 'Lever',
    ashby: 'Ashby',
    abler: 'Abler',
    precisionrh: 'Precision RH',
    accenture: 'Accenture',
    ey: 'EY',
    sonda: 'SONDA',
    bradesco: 'Bradesco',
    cloudwalk: 'CloudWalk',
    mercadolivre: 'Mercado Livre',
    dbccompany: 'DBC Company',
    digisystem: 'Digisystem',
    docusign: 'DocuSign',
    experian: 'Experian',
    spassu: 'Spassu',
    infovagas: 'InfoVagas',
    fiserv: 'Fiserv',
    github: 'GitHub',
    infojobs: 'InfoJobs',
    inlog: 'Inlog',
    metalfrio: 'Metalfrio',
    nerdin: 'Nerdin',
    nestle: 'Nestlé',
    providerit: 'Provider IT',
    recrutei: 'Recrutei',
    revolut: 'Revolut',
    sankhya: 'Sankhya',
    senior: 'Senior',
    totvs: 'TOTVS',
    esig: 'ESIG Group',
    azify: 'Azify',
    pontotel: 'Pontotel',
    grupolev: 'Grupo Lev',
    fiotec: 'Fiotec',
    pessoaepessoa: 'Pessoa e Pessoa',
    grupokothe: 'Grupo Kothe',
    jb3investimentos: 'JB3 Investimentos',
    osklen: 'Osklen',
    finayatech: 'Finaya Tech',
    yellowipe: 'YellowIpe',
    somosglobal: 'Somos Global',
    revemar: 'Revemar',
    insper: 'Insper',
    guaranamineiro: 'Guaraná Mineiro',
    tivit: 'TIVIT',
    overlabs: 'Overlabs',
    sicoobcocred: 'Sicoob Cocred',
    liquidz: 'Liquidz',
    btcreditos: 'BT Créditos',
    glcapital: 'GL Capital',
    grupoamigao: 'Grupo Amigão',
    true: 'True',
    wise: 'Wise',
    jobii: 'Jobii'
  };

  const state = {
    jobs: [],
    filtered: [],
    recentCompanies: null,
    fitPromise: null,
    portalMode: 'legacy',
    detailChunkSize: 2000,
    detailsDir: 'portal-details',
    portalDictionaries: {},
    jobsByDetailIndex: [],
    loadedDetailChunks: new Set(),
    inflightDetailChunks: new Map(),
    renderToken: 0,
    page: 1,
    showingAllRecentCompanies: false,
    filtersCollapsed: false,
    initialized: false
  };
  const workerState = {
    instance: null,
    ready: false,
    disabled: false,
    nextId: 1,
    latestQueryId: 0,
    pending: new Map()
  };

  function disableWorker(reason) {
    workerState.disabled = true;
    workerState.ready = false;
    if (workerState.instance) {
      try { workerState.instance.terminate(); } catch { /* ignore */ }
      workerState.instance = null;
    }
    const err = reason instanceof Error ? reason : new Error(String(reason || 'Web Worker indisponível.'));
    for (const entry of workerState.pending.values()) entry.reject(err);
    workerState.pending.clear();
  }

  function initWorker() {
    if (workerState.disabled || typeof Worker !== 'function') return null;
    if (workerState.instance) return workerState.instance;
    try {
      const worker = new Worker('./jobs-worker.js?v=2');
      worker.onmessage = event => {
        const message = event?.data || {};
        const pending = workerState.pending.get(message.requestId);
        if (!pending) return;
        workerState.pending.delete(message.requestId);
        if (message.type === 'error') {
          pending.reject(new Error(message.message || 'Erro no Web Worker.'));
        } else {
          pending.resolve(message);
        }
      };
      worker.onerror = error => {
        disableWorker(error?.message || 'Falha no Web Worker.');
      };
      workerState.instance = worker;
      return worker;
    } catch (error) {
      disableWorker(error);
      return null;
    }
  }

  function requestWorker(payload) {
    const worker = initWorker();
    if (!worker) return Promise.reject(new Error('Web Worker indisponível.'));
    const requestId = workerState.nextId++;
    return new Promise((resolve, reject) => {
      workerState.pending.set(requestId, { resolve, reject });
      worker.postMessage({ ...payload, requestId });
    });
  }

  function collectFilterState() {
    return {
      search: elements.searchInput.value,
      excludeTerms: elements.excludeTerms.value,
      source: elements.sourceFilter.value,
      company: elements.companyFilter.value,
      workplace: elements.workplaceFilter.value,
      contract: elements.contractFilter.value,
      city: elements.cityFilter.value,
      market: elements.marketFilter.value,
      category: elements.categoryFilter.value,
      seniority: elements.seniorityFilter.value,
      rating: elements.ratingFilter.value,
      days: elements.periodFilter.value,
      pcdOnly: elements.pcdOnly.checked,
      duplicatesOnly: elements.duplicatesOnly.checked
    };
  }
  const elements = {
    totalJobs: document.querySelector('#totalJobs'),
    totalCompanies: document.querySelector('#totalCompanies'),
    totalSources: document.querySelector('#totalSources'),
    updatedLabel: document.querySelector('#updatedLabel'),
    sourceWarning: document.querySelector('#sourceWarning'),
    sourceWarningSummary: document.querySelector('#sourceWarningSummary'),
    sourceWarningDetails: document.querySelector('#sourceWarningDetails'),
    themeToggle: document.querySelector('#themeToggle'),
    themeIcon: document.querySelector('#themeIcon'),
    themeLabel: document.querySelector('#themeLabel'),
    filtersForm: document.querySelector('#filtersForm'),
    filtersPanel: document.querySelector('.filters'),
    filtersContent: document.querySelector('#filtersContent'),
    filterToggle: document.querySelector('#filterToggle'),
    shareSearch: document.querySelector('#shareSearch'),
    activeFilters: document.querySelector('#activeFilters'),
    searchInput: document.querySelector('#searchInput'),
    excludeTerms: document.querySelector('#excludeTerms'),
    companyFilter: document.querySelector('#companyFilter'),
    companyOptions: document.querySelector('#companyOptions'),
    sourceFilter: document.querySelector('#sourceFilter'),
    workplaceFilter: document.querySelector('#workplaceFilter'),
    contractFilter: document.querySelector('#contractFilter'),
    cityFilter: document.querySelector('#cityFilter'),
    cityOptions: document.querySelector('#cityOptions'),
    marketFilter: document.querySelector('#marketFilter'),
    categoryFilter: document.querySelector('#categoryFilter'),
    ratingFilter: document.querySelector('#ratingFilter'),
    seniorityFilter: document.querySelector('#seniorityFilter'),
    periodFilter: document.querySelector('#periodFilter'),
    pcdOnly: document.querySelector('#pcdOnly'),
    duplicatesOnly: document.querySelector('#duplicatesOnly'),
    sortFilter: document.querySelector('#sortFilter'),
    clearFilters: document.querySelector('#clearFilters'),
    downloadCsv: document.querySelector('#downloadCsv'),
    resultCount: document.querySelector('#resultCount'),
    statusMessage: document.querySelector('#statusMessage'),
    statusText: document.querySelector('#statusText'),
    retryLoad: document.querySelector('#retryLoad'),
    jobList: document.querySelector('#jobList'),
    pagination: document.querySelector('#pagination'),
    previousPage: document.querySelector('#previousPage'),
    nextPage: document.querySelector('#nextPage'),
    pageLabel: document.querySelector('#pageLabel'),
    resultsTitle: document.querySelector('#resultsTitle'),
    recentCompanies: document.querySelector('#recentCompanies'),
    recentCompaniesList: document.querySelector('#recentCompaniesList'),
    recentCompaniesMore: document.querySelector('#recentCompaniesMore'),
  };

  function trackAnalyticsEvent(name, parameters = {}) {
    if (typeof window.gtag !== 'function') return;
    window.gtag('event', name, parameters);
  }

  function activeFilterCount() {
    return activeFilterEntries().length;
  }

  function trackFilterUse(target) {
    const filterName = target?.name || target?.id || 'unknown';
    const inputType = target?.type === 'select-one'
      ? 'select'
      : target?.type === 'checkbox'
        ? 'checkbox'
        : 'text';
    trackAnalyticsEvent('uso_filtro', {
      filter_name: filterName,
      input_type: inputType,
      active_filter_count: activeFilterCount()
    });
  }

  function normalize(value) {
    return String(value || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
  }

  function storedTheme() {
    try {
      const value = localStorage.getItem(THEME_KEY);
      return value === 'dark' || value === 'light' ? value : '';
    } catch {
      return '';
    }
  }

  function applyTheme(theme, persist = false) {
    const selected = theme === 'light' ? 'light' : 'dark';
    const dark = selected === 'dark';
    document.documentElement.dataset.theme = selected;
    if (elements.themeToggle) {
      elements.themeToggle.setAttribute('aria-pressed', String(dark));
      elements.themeToggle.setAttribute('aria-label', dark ? 'Ativar tema claro' : 'Ativar tema escuro');
    }
    if (elements.themeIcon) elements.themeIcon.textContent = dark ? '☾' : '☀';
    if (elements.themeLabel) elements.themeLabel.textContent = 'Mudar Tema';
    const themeColor = document.querySelector('meta[name="theme-color"]');
    if (themeColor) themeColor.content = dark ? '#061317' : '#ffffff';
    if (persist) {
      try {
        localStorage.setItem(THEME_KEY, selected);
      } catch {
        // ignore
      }
    }
  }

  function initTheme() {
    const initial = document.documentElement.dataset.theme || storedTheme() || 'dark';
    applyTheme(initial);
    if (elements.themeToggle) {
      elements.themeToggle.addEventListener('click', () => {
        applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark', true);
      });
    }
    const followSystem = event => {
      if (!storedTheme()) applyTheme(event.matches ? 'dark' : 'light');
    };
    if (typeof themePreference.addEventListener === 'function') {
      themePreference.addEventListener('change', followSystem);
    } else if (typeof themePreference.addListener === 'function') {
      themePreference.addListener(followSystem);
    }
  }

  function sourceLabel(value) {
    const raw = String(value || '').trim();
    return SOURCE_LABELS[raw] || SOURCE_LABELS[normalize(raw)] || raw || 'Portal não informado';
  }

  function sourceWarningSources(data) {
    const generatedAt = Date.parse(String(data.generated_at || ''));
    const thresholdHours = Math.max(1, Number(data.source_warning_after_hours || 24));
    const thresholdMs = thresholdHours * 60 * 60 * 1000;
    const lastSuccessAt = data.source_last_success_at || {};
    const failureStartedAt = data.source_failure_started_at || {};
    const pausedSources = new Set(data.paused_sources || []);
    if (!Number.isFinite(generatedAt)) return [];
    return (data.failed_sources || []).filter(source => {
      if (pausedSources.has(source)) return false;
      const lastSuccess = Date.parse(String(lastSuccessAt[source] || ''));
      const failureStarted = Date.parse(String(failureStartedAt[source] || ''));
      const reference = Number.isFinite(lastSuccess) ? lastSuccess : failureStarted;
      return Number.isFinite(reference) && generatedAt - reference >= thresholdMs;
    });
  }

  function workplaceLabel(value) {
    const key = normalize(value);
    if (key === 'remote' || key === 'remoto') return 'Remoto';
    if (key === 'hybrid' || key === 'hibrido') return 'Híbrido';
    if (key === 'on-site' || key === 'onsite' || key === 'presencial') return 'Presencial';
    return 'Não informada';
  }

  function marketLabel(value) {
    if (value === 'BR') return 'Brasil';
    if (value === 'Global remote') return 'Global remoto';
    return value || 'Não informado';
  }

  function categoryLabel(value) {
    const raw = String(value || '').trim();
    if (!raw) return '';
    const key = normalize(raw)
      .replace(/[_–—-]+/g, ' ')
      .replace(/\s*\/\s*/g, ' / ')
      .replace(/\s+/g, ' ')
      .trim();
    const labels = {
      'sem / midia paga': 'Marketing e Comunicação',
      'midia paga': 'Marketing e Comunicação',
      'social media': 'Marketing e Comunicação',
      'ensino superior': 'Educação',
      ensino: 'Educação',
      educacao: 'Educação',
      financas: 'Financeiro e Contábil',
      contabilidade: 'Financeiro e Contábil',
      'fiscal / tributario': 'Financeiro e Contábil',
      'meios de pagamento': 'Financeiro e Contábil',
      conciliacao: 'Financeiro e Contábil',
      'recursos humanos': 'RH e Pessoas',
      infraestrutura: 'TI e Desenvolvimento',
      'tecnologia da informacao': 'TI e Desenvolvimento',
      logistica: 'Operações e Logística',
      compras: 'Operações e Logística',
      administrativo: 'Operações e Logística',
      operacoes: 'Operações e Logística',
      atendimento: 'Suporte, Atendimento e CS',
      'customer service': 'Suporte, Atendimento e CS',
      vendas: 'Comercial e Vendas',
      comercial: 'Comercial e Vendas'
    };
    return labels[key] || raw;
  }

  function selectedLabel(value, formatter) {
    const raw = String(value || '').trim();
    return raw ? formatter(raw) : '';
  }

  function contractLabel(value) {
    const raw = String(value || '').trim();
    if (!raw) return '';
    const key = normalize(raw)
      .replace(/[_–—-]+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim();
    const labels = {
      pj: 'CNPJ',
      cnpj: 'CNPJ',
      'pessoa juridica': 'CNPJ',
      'autonomous pj': 'CNPJ',
      clt: 'CLT',
      efetivo: 'Efetivo',
      'efetivo clt': 'Efetivo',
      'clt estrategico': 'CLT',
      'full time': 'Tempo integral',
      'full time / contract': 'Tempo integral',
      fulltime: 'Tempo integral',
      'part time': 'Meio período',
      parttime: 'Meio período',
      temp: 'Temporário',
      temporary: 'Temporário',
      temporario: 'Temporário',
      'contrato temporario': 'Temporário',
      intern: 'Estágio',
      internship: 'Estágio',
      estagio: 'Estágio',
      estagiario: 'Estágio',
      aprendiz: 'Jovem Aprendiz',
      aprendice: 'Jovem Aprendiz',
      'jovem aprendiz': 'Jovem Aprendiz',
      associated: 'Associado',
      associado: 'Associado',
      cooperated: 'Cooperado',
      cooperado: 'Cooperado',
      contract: 'Contrato',
      contractor: 'Contrato',
      trainee: 'Trainee',
      'talent pool': 'Banco de talentos'
    };
    return labels[key] || raw;
  }

  function normalizeUrl(value) {
    const raw = String(value || '').trim().replace(/^http:\/\//i, 'https://');
    if (!raw) return '';
    try {
      const parsed = new URL(raw);
      if (parsed.protocol !== 'https:') return '';
      return parsed.href;
    } catch (error) {
      return '';
    }
  }

  function glassdoorUrl(value) {
    const normalized = normalizeUrl(value);
    if (!normalized) return '';
    try {
      const parsed = new URL(normalized, window.location.href);
      if (parsed.protocol !== 'https:') return '';
      if (!/(^|\.)glassdoor\.com(?:\.br)?$/i.test(parsed.hostname)) return '';
      return parsed.href;
    } catch (error) {
      return '';
    }
  }

  // Optional Glassdoor metrics are serialized as null when a company has no
  // approved profile or when the daily provider did not return a value.
  // Number(null) is 0 in JavaScript, which made unavailable ratings appear as
  // a real 0.0/5 score across the catalog.
  function optionalGlassdoorNumber(value) {
    if (value === null || value === undefined || value === '') return null;
    if (typeof value !== 'number' && typeof value !== 'string') return null;
    const numeric = Number(value);
    return Number.isFinite(numeric) ? numeric : null;
  }

  function buildSearchText(job) {
    return normalize([
      job.title, job.company, job.sourceLabel, job.category, job.seniority,
      job.workplaceType, job.market, job.location, job.skills,
      ...(job.keywords || []), ...(job.contractTypes || []),
      ...(job.contractTypes || []).map(contractLabel)
    ].join(' '));
  }

  function isRecentlyPublished(value, days = 1) {
    const time = typeof value === 'number' ? value : toTime(value);
    return Boolean(time && Date.now() - time <= days * 86400000);
  }

  function extractCityNames(value) {
    const genericLocations = new Set(['anywhere', 'br', 'brasil', 'brazil', 'global', 'hybrid', 'hibrido', 'nao informada', 'presencial', 'remote', 'remoto', 'united states', 'usa', 'worldwide']);
    return String(value || '')
      .split(/\s+[·|;]\s+/)
      .map(part => part.trim())
      .filter(Boolean)
      .map(part => part.split(',')[0].trim().replace(/^(?:br|us|usa)\s*-\s*/i, ''))
      .filter(city => city && !genericLocations.has(normalize(city)));
  }

  function toTime(value) {
    if (!value) return 0;
    if (typeof value === 'number') return value;
    const text = /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T12:00:00Z` : value;
    const parsed = Date.parse(text);
    return Number.isNaN(parsed) ? 0 : parsed;
  }

  function activityTime(job) {
    const time = job._activityTimestamp ?? (toTime(job.publishedAt) || toTime(job.lastSeenAt));
    return Math.min(time, Date.now());
  }

  function publicationClock(value) {
    const time = toTime(value);
    if (!time || time > Date.now()) return '';
    return ` às ${timeFormatter.format(time)}`;
  }

  function activityLabel(job) {
    const time = activityTime(job);
    if (!time) return 'Data não informada';
    const today = new Date();
    today.setHours(12, 0, 0, 0);
    const current = new Date(time);
    current.setHours(12, 0, 0, 0);
    const days = Math.round((today - current) / 86400000);
    const prefix = job.publishedAt ? 'Publicada' : 'Vista';
    const clock = job.publishedAt ? publicationClock(job.publishedAt) : '';
    if (days === 0) return `${prefix} hoje${clock}`;
    if (days === 1) return `${prefix} ontem${clock}`;
    if (days > 1 && days < 7) return `${prefix} há ${days} dias`;
    return `${prefix} em ${dateFormatter.format(time)}`;
  }

  function safeDetailsDirName(rawDir) {
    const candidate = String(rawDir || '').trim();
    return /^[A-Za-z0-9_-]+$/.test(candidate) ? candidate : 'portal-details';
  }

  function isValidPortalIndex(candidate) {
    return Boolean(
      candidate
      && candidate.schema_version === 1
      && Number.isInteger(candidate.count)
      && candidate.dict
      && typeof candidate.dict === 'object'
      && candidate.jobs
      && typeof candidate.jobs === 'object'
      && Array.isArray(candidate.jobs.title)
      && Array.isArray(candidate.jobs.src)
      && Array.isArray(candidate.jobs.cmp)
    );
  }

  function decodePortalIndex(data) {
    const dictionaries = data.dict || {};
    const jobs = data.jobs || {};
    state.portalDictionaries = dictionaries;
    state.detailChunkSize = Math.max(1, Number(data.detail_chunk_size) || 2000);
    state.detailsDir = safeDetailsDirName(data.details_dir);
    state.loadedDetailChunks = new Set();
    state.inflightDetailChunks = new Map();

    const pcdSet = new Set(Array.isArray(jobs.pcd) ? jobs.pcd : []);
    const blindSet = new Set(Array.isArray(jobs.blind) ? jobs.blind : []);
    const companyGlassdoor = data.company_glassdoor || {};
    const glassdoorOverrides = data.glassdoor_overrides || {};
    const glassdoorFallback = data.glassdoor_fallback || {};
    const get = (name, code) => (dictionaries[name] || [])[code] || '';
    const output = [];
    state.jobsByDetailIndex = new Array(data.count);

    for (let index = 0; index < data.count; index += 1) {
      const source = get('source', jobs.src[index]);
      const contracts = String(get('ct', jobs.ct[index]) || '').split(' · ').filter(Boolean);
      const rawLocation = get('city', jobs.city[index]) || '';
      const cities = extractCityNames(rawLocation);
      const cmpCode = jobs.cmp[index];
      const companyName = get('company', cmpCode) || 'Empresa não informada';
      const gd = glassdoorOverrides[String(index)] || companyGlassdoor[String(cmpCode)] || null;
      const fb = glassdoorFallback[String(index)] || null;
      const item = {
        title: jobs.title[index] || '',
        source,
        sourceLabel: sourceLabel(source),
        company: companyName,
        category: categoryLabel(get('area', jobs.area[index])) || 'Outros',
        seniority: get('seniority', jobs.sen[index]) || 'Não informado',
        workplaceType: workplaceLabel(get('work_model', jobs.wm[index])),
        market: marketLabel(get('market', jobs.mk[index])),
        country: get('country', jobs.co[index]),
        location: rawLocation || get('country', jobs.co[index]) || 'Local não informado',
        cities,
        publishedAt: get('pub', jobs.pub[index]) || '',
        lastSeenAt: get('seen', jobs.seen[index]) || '',
        expiresAt: '',
        url: '',
        portals: Number(jobs.np[index] || 1),
        skills: '',
        keywords: [],
        fitConfidence: 0,
        salaryMin: null,
        salaryMax: null,
        currency: '',
        pcd: pcdSet.has(index),
        blindSelection: blindSet.has(index),
        contractTypes: contracts,
        glassdoorRating: gd ? (gd[0] ?? null) : null,
        glassdoorReviewCount: gd ? (gd[1] ?? null) : null,
        glassdoorUrl: glassdoorUrl(gd ? gd[2] : ''),
        glassdoorCheckedAt: gd ? (gd[3] || '') : '',
        glassdoorFallbackRating: fb ? (fb[0] ?? null) : null,
        glassdoorFallbackUrl: glassdoorUrl(fb ? fb[1] : ''),
        glassdoorFallbackCheckedAt: fb ? (fb[2] || '') : '',
        _detailIndex: index,
        _detailLoaded: false
      };
      item._activityTimestamp = toTime(item.publishedAt) || toTime(item.lastSeenAt);
      item._company = normalize(companyName);
      item._cities = cities.map(normalize);
      item._contracts = contracts.map(type => normalize(contractLabel(type))).filter(Boolean);
      item._location = normalize(rawLocation);
      item._search = buildSearchText(item);
      state.jobsByDetailIndex[index] = item;
      output.push(item);
    }
    return output;
  }

  function applyMainThreadDetailChunk(chunkData) {
    const start = Number(chunkData?.start || 0);
    const count = Number(chunkData?.count || 0);
    const currencies = state.portalDictionaries.currency || [];
    const urls = Array.isArray(chunkData?.url) ? chunkData.url : [];
    const skills = Array.isArray(chunkData?.sk) ? chunkData.sk : [];
    const expires = Array.isArray(chunkData?.exp) ? chunkData.exp : [];
    const smins = Array.isArray(chunkData?.smin) ? chunkData.smin : [];
    const smaxs = Array.isArray(chunkData?.smax) ? chunkData.smax : [];
    const curs = Array.isArray(chunkData?.cur) ? chunkData.cur : [];

    for (let offset = 0; offset < count; offset += 1) {
      const job = state.jobsByDetailIndex[start + offset];
      if (!job) continue;
      job.url = normalizeUrl(urls[offset] || '');
      job.skills = skills[offset] || '';
      job.expiresAt = expires[offset] || '';
      job.salaryMin = smins[offset] ?? null;
      job.salaryMax = smaxs[offset] ?? null;
      job.currency = currencies[curs[offset]] || '';
      job._detailLoaded = true;
      if (job.skills) {
        job._search = buildSearchText(job);
      }
    }
  }

  function loadMainThreadDetailChunk(chunkIndex) {
    if (state.loadedDetailChunks.has(chunkIndex)) return Promise.resolve();
    const pending = state.inflightDetailChunks.get(chunkIndex);
    if (pending) return pending;

    const padded = String(chunkIndex).padStart(3, '0');
    const promise = fetch(`./data/${state.detailsDir}/chunk-${padded}.json`, { cache: 'no-cache' })
      .then(response => {
        if (!response.ok) throw new Error(`Detalhes indisponíveis (bloco ${padded}).`);
        return response.json();
      })
      .then(chunkData => {
        applyMainThreadDetailChunk(chunkData);
        state.loadedDetailChunks.add(chunkIndex);
      })
      .finally(() => {
        state.inflightDetailChunks.delete(chunkIndex);
      });
    state.inflightDetailChunks.set(chunkIndex, promise);
    return promise;
  }

  async function ensureMainThreadDetailsForJobs(jobsList, concurrency = 6) {
    if (state.portalMode !== 'portal' || !Array.isArray(jobsList) || !jobsList.length) return;
    const needed = new Set();
    for (const job of jobsList) {
      if (!job || job._detailLoaded || !Number.isInteger(job._detailIndex)) continue;
      needed.add(Math.floor(job._detailIndex / state.detailChunkSize));
    }
    if (!needed.size) return;
    const queue = [...needed].sort((a, b) => a - b);
    const workerCount = Math.min(Math.max(1, concurrency), queue.length);
    const workers = Array.from({ length: workerCount }, async () => {
      while (queue.length) {
        const chunkIndex = queue.shift();
        await loadMainThreadDetailChunk(chunkIndex);
      }
    });
    await Promise.all(workers);
  }

  function decode(data) {
    const dictionaries = data.dict || {};
    const jobs = data.jobs || {};
    const glassdoorRatings = Array.isArray(jobs.gdr) ? jobs.gdr : [];
    const glassdoorReviewCounts = Array.isArray(jobs.gdc) ? jobs.gdc : [];
    const glassdoorUrls = Array.isArray(jobs.gdu) ? jobs.gdu : [];
    const glassdoorCheckedAt = Array.isArray(jobs.gdt) ? jobs.gdt : [];
    const glassdoorFallbackRatings = Array.isArray(jobs.gfr) ? jobs.gfr : [];
    const glassdoorFallbackUrls = Array.isArray(jobs.gfu) ? jobs.gfu : [];
    const glassdoorFallbackCheckedAt = Array.isArray(jobs.gft) ? jobs.gft : [];
    const get = (name, code) => (dictionaries[name] || [])[code] || '';
    const output = [];
    for (let index = 0; index < data.count; index += 1) {
      const source = get('source', jobs.src[index]);
      const contracts = String(jobs.ct[index] || '').split(' · ').filter(Boolean);
      const rawLocation = jobs.city[index] || '';
      const cities = extractCityNames(rawLocation);
      const companyName = get('company', jobs.cmp[index]) || 'Empresa não informada';
      const item = {
        title: jobs.title[index] || '',
        source,
        sourceLabel: sourceLabel(source),
        company: companyName,
        category: categoryLabel(get('area', jobs.area[index])) || 'Outros',
        seniority: get('seniority', jobs.sen[index]) || 'Não informado',
        workplaceType: workplaceLabel(get('work_model', jobs.wm[index])),
        market: marketLabel(get('market', jobs.mk[index])),
        country: get('country', jobs.co[index]),
        location: rawLocation || get('country', jobs.co[index]) || 'Local não informado',
        cities,
        publishedAt: jobs.pub[index] || '',
        lastSeenAt: jobs.seen[index] || '',
        expiresAt: jobs.exp[index] || '',
        url: normalizeUrl(jobs.url[index] || ''),
        portals: Number(jobs.np[index] || 1),
        skills: jobs.sk[index] || '',
        keywords: [],
        fitConfidence: 0,
        salaryMin: jobs.smin[index],
        salaryMax: jobs.smax[index],
        currency: get('currency', jobs.cur[index]),
        pcd: Boolean(jobs.pcd[index]),
        blindSelection: Boolean(jobs.blind[index]),
        contractTypes: contracts,
        glassdoorRating: glassdoorRatings[index] ?? null,
        glassdoorReviewCount: glassdoorReviewCounts[index] ?? null,
        glassdoorUrl: glassdoorUrl(glassdoorUrls[index]),
        glassdoorCheckedAt: glassdoorCheckedAt[index] || '',
        glassdoorFallbackRating: glassdoorFallbackRatings[index] ?? null,
        glassdoorFallbackUrl: glassdoorUrl(glassdoorFallbackUrls[index]),
        glassdoorFallbackCheckedAt: glassdoorFallbackCheckedAt[index] || ''
      };
      item._activityTimestamp = toTime(item.publishedAt) || toTime(item.lastSeenAt);
      item._company = normalize(companyName);
      item._cities = cities.map(normalize);
      item._contracts = contracts.map(type => normalize(contractLabel(type))).filter(Boolean);
      item._location = normalize(rawLocation);
      item._search = buildSearchText(item);
      output.push(item);
    }
    return output;
  }

  function decodeFitEntry(entry, terms) {
    if (!entry || !Array.isArray(terms)) return null;
    const read = key => (entry[key] || [])
      .map(index => terms[index])
      .filter(Boolean);
    const keywordGroups = {
      mandatory: read('m'),
      preferred: read('p'),
      context: read('c'),
      manual: read('x')
    };
    const keywords = [...new Set([
      ...keywordGroups.mandatory,
      ...keywordGroups.preferred,
      ...keywordGroups.context,
      ...keywordGroups.manual
    ])];
    return { keywordGroups, keywords, fitConfidence: Number(entry.q || 0) };
  }

  function attachFitData(payload) {
    const terms = Array.isArray(payload?.terms) ? payload.terms : [];
    const entries = payload?.jobs && typeof payload.jobs === 'object' ? payload.jobs : {};
    if (!terms.length || !Object.keys(entries).length) return 0;
    let updated = 0;
    for (const job of state.jobs) {
      if (!job.url) continue;
      const fit = decodeFitEntry(entries[job.url], terms);
      if (!fit) continue;
      Object.assign(job, fit);
      job._search = buildSearchText(job);
      updated += 1;
    }
    return updated;
  }

  function loadFitIndex() {
    if (state.fitPromise) return state.fitPromise;
    if (workerState.ready) {
      state.fitPromise = requestWorker({ type: 'loadFit' })
        .then(result => {
          if (Number(result?.updated || 0) > 0) render();
          return null;
        })
        .catch(error => {
          console.warn(error);
          return null;
        });
      return state.fitPromise;
    }
    state.fitPromise = fetch('./data/fit.json', { cache: 'no-cache' })
      .then(response => {
        if (!response.ok) throw new Error('Índice de palavras-chave indisponível.');
        return response.json();
      })
      .then(async payload => {
        if (payload.schema_version !== 1 || !Array.isArray(payload.terms) || !payload.jobs) {
          throw new Error('Formato do índice de palavras-chave inválido.');
        }
        await ensureMainThreadDetailsForJobs(state.jobs, 6);
        if (attachFitData(payload) > 0) render();
        return null;
      })
      .catch(error => {
        console.warn(error);
        return null;
      });
    return state.fitPromise;
  }

  function appendOptions(select, items) {
    const fragment = document.createDocumentFragment();
    for (const [value, label] of items) {
      const option = document.createElement('option');
      option.value = value;
      option.textContent = label;
      fragment.append(option);
    }
    select.append(fragment);
  }

  function countValues(values) {
    const counts = new Map();
    for (const value of values.filter(Boolean)) counts.set(value, (counts.get(value) || 0) + 1);
    return [...counts.entries()].sort((a, b) => b[1] - a[1] || collator.compare(a[0], b[0]));
  }

  function countCities(jobs) {
    const cities = new Map();
    for (const job of jobs) {
      const seen = new Set();
      for (const city of job.cities) {
        const key = normalize(city);
        if (!key || seen.has(key)) continue;
        seen.add(key);
        const current = cities.get(key);
        if (!current) {
          cities.set(key, { label: city, count: 1 });
          continue;
        }
        current.count += 1;
      }
    }
    return [...cities.values()].sort((a, b) => b.count - a.count || collator.compare(a.label, b.label));
  }

  function countContracts(jobs) {
    const counts = new Map();
    for (const job of jobs) {
      for (const value of job.contractTypes || []) {
        const raw = String(value || '').trim();
        if (!raw) continue;
        const label = contractLabel(raw);
        const key = normalize(label);
        const current = counts.get(key) || { value: label, count: 0 };
        current.count += 1;
        counts.set(key, current);
      }
    }
    return [...counts.values()].sort((a, b) => b.count - a.count || collator.compare(contractLabel(a.value), contractLabel(b.value)));
  }

  function populateFilters(facets = null) {
    const sources = facets
      ? facets.sources
      : countValues(state.jobs.map(job => job.source))
        .filter(([value]) => !['nao informado', 'portal nao informado'].includes(normalize(value)));
    appendOptions(
      elements.sourceFilter,
      sources.map(([value, count]) => [value, `${sourceLabel(value)} (${numberFormatter.format(count)})`])
    );

    const companies = facets
      ? facets.companies
      : countValues(state.jobs.map(job => job.company)).slice(0, 150);
    const companyFragment = document.createDocumentFragment();
    for (const [value, count] of companies) {
      const option = document.createElement('option');
      option.value = value;
      option.label = `${numberFormatter.format(count)} ${count === 1 ? 'vaga' : 'vagas'}`;
      companyFragment.append(option);
    }
    elements.companyOptions.append(companyFragment);

    const workplaces = facets ? facets.workplaces : countValues(state.jobs.map(job => job.workplaceType));
    appendOptions(
      elements.workplaceFilter,
      workplaces.map(([value, count]) => [value, `${value} (${numberFormatter.format(count)})`])
    );

    const contracts = facets ? facets.contracts : countContracts(state.jobs);
    appendOptions(
      elements.contractFilter,
      contracts.map(contract => [contract.value, `${contractLabel(contract.value)} (${numberFormatter.format(contract.count)})`])
    );

    // Free text still accepts every locality; suggestions prioritize the most
    // frequent 120 so the native datalist remains usable on large snapshots.
    const cities = facets ? facets.cities : countCities(state.jobs).slice(0, 120);
    const cityFragment = document.createDocumentFragment();
    for (const city of cities) {
      const option = document.createElement('option');
      option.value = city.label;
      option.label = `${numberFormatter.format(city.count)} ${city.count === 1 ? 'vaga' : 'vagas'}`;
      cityFragment.append(option);
    }
    elements.cityOptions.append(cityFragment);

    const markets = facets
      ? facets.markets
      : countValues(state.jobs.map(job => job.market))
        .filter(([value]) => !['nao informado', 'portal nao informado'].includes(normalize(value)));
    appendOptions(
      elements.marketFilter,
      markets.map(([value, count]) => [value, `${marketLabel(value)} (${numberFormatter.format(count)})`])
    );

    const categories = facets ? facets.categories : countValues(state.jobs.map(job => job.category));
    appendOptions(
      elements.categoryFilter,
      categories.map(([value, count]) => [value, `${value} (${numberFormatter.format(count)})`])
    );

    const seniorities = facets ? facets.seniorities : countValues(state.jobs.map(job => job.seniority));
    appendOptions(
      elements.seniorityFilter,
      seniorities.map(([value, count]) => [value, `${value} (${numberFormatter.format(count)})`])
    );
  }

  function loadParams() {
    const params = new URLSearchParams(window.location.search);
    elements.searchInput.value = params.get('q') || '';
    elements.excludeTerms.value = params.get('excluir') || '';
    elements.companyFilter.value = params.get('empresa') || '';
    elements.sourceFilter.value = params.get('portal') || '';
    elements.workplaceFilter.value = params.get('modalidade') || '';
    const requestedContract = params.get('contratacao') || '';
    const requestedContractLabel = contractLabel(requestedContract);
    elements.contractFilter.value = [...elements.contractFilter.options]
      .some(option => option.value === requestedContractLabel)
      ? requestedContractLabel
      : '';
    elements.cityFilter.value = params.get('cidade') || '';
    elements.marketFilter.value = params.get('mercado') || '';
    elements.categoryFilter.value = params.get('area') || '';
    elements.ratingFilter.value = ['2', '3', '4', 'unrated'].includes(params.get('avaliacao') || '')
      ? params.get('avaliacao')
      : '';
    elements.seniorityFilter.value = params.get('senioridade') || '';
    elements.periodFilter.value = params.get('dias') || '';
    elements.pcdOnly.checked = params.get('pcd') === '1';
    elements.duplicatesOnly.checked = params.get('duplicadas') === '1';
    elements.sortFilter.value = params.get('ordem') || 'recent';
    const requestedPage = Number(params.get('pagina'));
    state.page = Number.isInteger(requestedPage) && requestedPage > 0 ? requestedPage : 1;
  }

  function updateParams() {
    const params = new URLSearchParams();
    const values = {
      q: elements.searchInput.value.trim(),
      excluir: elements.excludeTerms.value.trim(),
      empresa: elements.companyFilter.value.trim(),
      portal: elements.sourceFilter.value,
      modalidade: elements.workplaceFilter.value,
      contratacao: elements.contractFilter.value,
      cidade: elements.cityFilter.value.trim(),
      mercado: elements.marketFilter.value,
      area: elements.categoryFilter.value,
      avaliacao: elements.ratingFilter.value,
      senioridade: elements.seniorityFilter.value,
      dias: elements.periodFilter.value,
      pcd: elements.pcdOnly.checked ? '1' : '',
      duplicadas: elements.duplicatesOnly.checked ? '1' : '',
      ordem: elements.sortFilter.value !== 'recent' ? elements.sortFilter.value : '',
      pagina: state.page > 1 ? String(state.page) : ''
    };
    for (const [key, value] of Object.entries(values)) {
      if (value) params.set(key, value);
    }
    const url = `${window.location.pathname}${params.toString() ? `?${params.toString()}` : ''}`;
    window.history.replaceState({}, '', url);
  }

  function activeFilterEntries() {
    const entries = [];
    const add = (key, label, value) => {
      if (value) entries.push({ key, label, value });
    };
    add('q', 'Busca', elements.searchInput.value.trim());
    add('excluir', 'Não exibir vagas com', elements.excludeTerms.value.trim());
    add('empresa', 'Empresa', elements.companyFilter.value.trim());
    add('cidade', 'Local', elements.cityFilter.value.trim());
    add('modalidade', 'Modalidade', elements.workplaceFilter.value);
    add('contratacao', 'Contrato', contractLabel(elements.contractFilter.value));
    add('area', 'Área', elements.categoryFilter.value);
    const ratingLabels = { '2': '2,0 ou mais', '3': '3,0 ou mais', '4': '4,0 ou mais', unrated: 'Sem avaliação' };
    add('avaliacao', 'Avaliação', ratingLabels[elements.ratingFilter.value] || '');
    add('senioridade', 'Senioridade', elements.seniorityFilter.value);
    add('portal', 'Portal', selectedLabel(elements.sourceFilter.value, sourceLabel));
    add('mercado', 'Mercado', selectedLabel(elements.marketFilter.value, marketLabel));
    if (elements.periodFilter.value) {
      const labels = { '1': 'Últimas 24 horas', '7': 'Últimos 7 dias', '30': 'Últimos 30 dias' };
      add('dias', 'Publicação', labels[elements.periodFilter.value] || elements.periodFilter.value);
    }
    if (elements.pcdOnly.checked) add('pcd', 'Inclusão', 'PcD');
    if (elements.duplicatesOnly.checked) add('duplicadas', 'Duplicidade', 'Mais de um portal');
    return entries;
  }

  function renderActiveFilters() {
    if (!elements.activeFilters) return;
    const entries = activeFilterEntries();
    elements.activeFilters.replaceChildren(...entries.map(entry => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'filter-chip';
      button.dataset.filterKey = entry.key;
      button.setAttribute('aria-label', `Remover filtro ${entry.label}: ${entry.value}`);
      const label = document.createElement('span');
      label.textContent = `${entry.label}: ${entry.value}`;
      const close = document.createElement('span');
      close.className = 'filter-chip-close';
      close.setAttribute('aria-hidden', 'true');
      close.textContent = '×';
      button.append(label, close);
      return button;
    }));
    elements.activeFilters.hidden = entries.length === 0;
  }

  function clearFilter(key) {
    const fields = {
      q: elements.searchInput,
      excluir: elements.excludeTerms,
      empresa: elements.companyFilter,
      cidade: elements.cityFilter,
      modalidade: elements.workplaceFilter,
      contratacao: elements.contractFilter,
      area: elements.categoryFilter,
      avaliacao: elements.ratingFilter,
      senioridade: elements.seniorityFilter,
      portal: elements.sourceFilter,
      mercado: elements.marketFilter,
      dias: elements.periodFilter
    };
    if (fields[key]) fields[key].value = '';
    if (key === 'pcd') elements.pcdOnly.checked = false;
    if (key === 'duplicadas') elements.duplicatesOnly.checked = false;
    state.page = 1;
    render();
  }

  function currentShareUrl() {
    updateParams();
    return window.location.href;
  }

  async function shareSearch() {
    const url = currentShareUrl();
    let copied = false;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(url);
        copied = true;
      }
    } catch {
      copied = false;
    }
    if (!copied) {
      const helper = document.createElement('textarea');
      helper.value = url;
      helper.setAttribute('readonly', '');
      helper.style.position = 'fixed';
      helper.style.opacity = '0';
      document.body.append(helper);
      helper.select();
      try { copied = document.execCommand('copy'); } catch { copied = false; }
      helper.remove();
    }
    if (elements.shareSearch) {
      const previous = elements.shareSearch.textContent;
      elements.shareSearch.textContent = copied ? 'Link copiado!' : 'Copie o link da página';
      window.setTimeout(() => { elements.shareSearch.textContent = previous; }, 1800);
    }
  }

  function setFilterPanelCollapsed(collapsed) {
    state.filtersCollapsed = Boolean(collapsed);
    if (!elements.filtersPanel || !elements.filterToggle) return;
    elements.filtersPanel.classList.toggle('is-collapsed', state.filtersCollapsed);
    elements.filterToggle.setAttribute('aria-expanded', String(!state.filtersCollapsed));
    elements.filterToggle.textContent = state.filtersCollapsed ? 'Mostrar' : 'Ocultar';
  }

  function initFilterPanel() {
    if (!elements.filterToggle) return;
    const mobile = window.matchMedia('(max-width: 960px)').matches;
    setFilterPanelCollapsed(mobile);
    elements.filterToggle.addEventListener('click', () => setFilterPanelCollapsed(!state.filtersCollapsed));
  }

  function officialRating(job) {
    const rating = optionalGlassdoorNumber(job?.glassdoorRating);
    return rating !== null && rating >= 0 && rating <= 5 ? rating : null;
  }

  function compareRatings(a, b) {
    const ratingA = officialRating(a);
    const ratingB = officialRating(b);
    if (ratingA === null && ratingB !== null) return 1;
    if (ratingA !== null && ratingB === null) return -1;
    if (ratingA !== null && ratingB !== null && ratingA !== ratingB) return ratingB - ratingA;
    return activityTime(b) - activityTime(a) || collator.compare(a.title, b.title);
  }

  function filterJobs() {
    const search = normalize(elements.searchInput.value);
    const excludedTerms = window.TodasAsVagasFilterTerms.parseExcludedTerms(elements.excludeTerms.value);
    const source = elements.sourceFilter.value;
    const company = normalize(elements.companyFilter.value);
    const workplace = elements.workplaceFilter.value;
    const contract = elements.contractFilter.value;
    const contractTarget = contract ? normalize(contractLabel(contract)) : '';
    const city = normalize(elements.cityFilter.value);
    const market = elements.marketFilter.value;
    const category = elements.categoryFilter.value;
    const seniority = elements.seniorityFilter.value;
    const rating = elements.ratingFilter.value;
    const minRating = rating && rating !== 'unrated' ? Number(rating) : null;
    // The published snapshot already applies the two-month retention window.
    // An empty period means that default snapshot, not a second rolling filter.
    const days = Number(elements.periodFilter.value || 0);
    const pcdOnly = elements.pcdOnly.checked;
    const duplicatesOnly = elements.duplicatesOnly.checked;
    const now = Date.now();
    const maxAgeMs = days ? days * 86400000 : 0;

    state.filtered = state.jobs.filter(job => {
      if (search && !job._search.includes(search)) return false;
      if (window.TodasAsVagasFilterTerms.matchesNormalizedExcludedTerm(job._search, excludedTerms)) return false;
      if (source && job.source !== source) return false;
      if (company && !job._company.includes(company)) return false;
      if (workplace && job.workplaceType !== workplace) return false;
      if (contractTarget && !job._contracts.includes(contractTarget)) return false;
      if (city) {
        const cityMatch = job._cities.some(item => item.includes(city)) || job._location.includes(city);
        if (!cityMatch) return false;
      }
      if (market && job.market !== market) return false;
      if (category && job.category !== category) return false;
      if (seniority && job.seniority !== seniority) return false;
      if (rating) {
        const jobRating = officialRating(job);
        if (rating === 'unrated' && jobRating !== null) return false;
        if (minRating !== null && (jobRating === null || jobRating < minRating)) return false;
      }
      if (pcdOnly && !job.pcd) return false;
      if (duplicatesOnly && job.portals <= 1) return false;
      if (maxAgeMs) {
        const activity = activityTime(job);
        if (!activity || (now - activity) > maxAgeMs) return false;
      }
      return true;
    });

    const sort = elements.sortFilter.value;
    // The base is sorted once by recency at load time; Array.filter preserves
    // that order and avoids sorting tens of thousands of rows on each keystroke.
    if (sort !== 'recent') state.filtered.sort((a, b) => {
      if (sort === 'company') return collator.compare(a.company, b.company) || activityTime(b) - activityTime(a);
      if (sort === 'title') return collator.compare(a.title, b.title) || activityTime(b) - activityTime(a);
      if (sort === 'rating') return compareRatings(a, b);
      if (sort === 'portals') return (b.portals - a.portals) || activityTime(b) - activityTime(a);
      return activityTime(b) - activityTime(a) || collator.compare(a.title, b.title);
    });
  }

  function formatSalary(job) {
    if (!job.salaryMin && !job.salaryMax) return '';
    const formatter = getCurrencyFormatter(job.currency);
    const low = job.salaryMin ? formatter.format(job.salaryMin) : '';
    const high = job.salaryMax ? formatter.format(job.salaryMax) : '';
    if (low && high) return `${low} a ${high}`;
    return low ? `A partir de ${low}` : `Até ${high}`;
  }

  function shortTimeLabel(job) {
    const time = activityTime(job);
    if (!time) return 'Agora';
    const delta = Math.max(0, Date.now() - time);
    const hours = Math.floor(delta / 3600000);
    if (hours < 1) return 'Há pouco';
    if (hours < 24) return `Há ${hours} hora${hours > 1 ? 's' : ''}`;
    const days = Math.floor(delta / 86400000);
    if (days < 30) return `Há ${days} dia${days > 1 ? 's' : ''}`;
    return `Publicada em ${dateFormatter.format(time)}`;
  }

  function publicationLabel(job) {
    const value = job.publishedAt || job.lastSeenAt;
    const time = toTime(value);
    if (!time) return 'Data não informada';
    if (job.publishedAt) {
      return `Publicada em ${dateFormatter.format(time)}${publicationClock(value)}`;
    }
    return `Vista em ${dateFormatter.format(time)}`;
  }

  function keywordLabel(job) {
    return (job.keywords || []).filter(Boolean).slice(0, 3);
  }

  function initials(company) {
    const parts = String(company || '').split(/\s+/).filter(Boolean);
    return parts.slice(0, 2).map(part => part[0]).join('').toUpperCase() || 'TV';
  }

  function logoClass(company) {
    return `logo-${normalize(company).replace(/[^a-z0-9]+/g, '-')}`;
  }

  function logoText(company) {
    const name = normalize(company);
    if (name === 'ifood') return 'ifood';
    if (name === 'stone') return 'stone';
    if (name === 'nubank') return 'nu';
    if (name === 'c6 bank') return 'C6';
    if (name === 'xp inc.') return 'xp';
    if (name === 'rd station') return '◥◣';
    return initials(company);
  }

  function tag(text, variant = '') {
    const span = document.createElement('span');
    const variantClasses = String(variant || '')
      .trim()
      .split(/\s+/)
      .filter(Boolean)
      .map(token => `tag-${token}`)
      .join(' ');
    span.className = variantClasses ? `tag ${variantClasses}` : 'tag';
    span.textContent = text;
    return span;
  }

  function decorativeGlyph(glyph) {
    const span = document.createElement('span');
    span.setAttribute('aria-hidden', 'true');
    span.textContent = glyph;
    return span;
  }

  function workplaceVariant(value) {
    const normalized = normalize(value);
    if (normalized === 'remoto') return 'remote';
    if (normalized === 'hibrido') return 'hybrid';
    if (normalized === 'presencial') return 'on-site';
    return 'unknown';
  }

  function renderJob(job) {
    const article = document.createElement('article');
    article.className = 'job-card';

    const head = document.createElement('div');
    head.className = 'job-card-head';

    const logo = document.createElement('div');
    const normalizedLogo = logoClass(job.company).replace('logo-', '');
    const knownClass = ['ifood', 'stone', 'nubank', 'c6-bank', 'xp-inc', 'rd-station'].includes(normalizedLogo) ? logoClass(job.company) : 'logo-default';
    logo.className = `company-logo ${knownClass}`;
    logo.setAttribute('aria-hidden', 'true');
    const logoTextEl = document.createElement('span');
    logoTextEl.className = 'company-logo-text';
    logoTextEl.textContent = logoText(job.company);
    logo.append(logoTextEl);

    const body = document.createElement('div');

    const source = document.createElement('p');
    source.className = 'job-source';
    source.textContent = job.sourceLabel;

    const top = document.createElement('div');
    top.className = 'job-topline';
    const title = document.createElement('h3');
    title.textContent = job.title;
    const badge = document.createElement('span');
    badge.className = 'job-badge-new';
    badge.textContent = 'Novo';
    badge.hidden = !isRecentlyPublished(job.publishedAt, 1);
    top.append(title);
    if (!badge.hidden) top.append(badge);

    const company = document.createElement('p');
    company.className = 'company-name';
    company.textContent = job.company;

    const meta = document.createElement('div');
    meta.className = 'company-meta';
    const location = document.createElement('span');
    location.append(decorativeGlyph('⌖'), ` ${job.location || 'Não informado'}`);
    const verified = document.createElement('span');
    verified.className = 'verified';
    verified.textContent = '✦';
    verified.setAttribute('aria-label', `Vaga direcionada ao mercado ${job.market || 'Brasil'}`);
    company.append(' ', verified);
    meta.append(location);
    if (job.market && job.market !== 'Não informado') {
      const market = document.createElement('span');
      market.append(decorativeGlyph('◉'), ` ${job.market}`);
      meta.append(market);
    }

    const glassdoor = document.createElement('div');
    glassdoor.className = 'glassdoor-meta';
    const rating = optionalGlassdoorNumber(job.glassdoorRating);
    if (rating !== null && rating >= 0 && rating <= 5) {
      const ratingLabel = document.createElement('span');
      ratingLabel.className = 'glassdoor-rating';
      ratingLabel.append(decorativeGlyph('★'), ` ${ratingFormatter.format(rating)}/5`);
      glassdoor.append(ratingLabel);
    }
    const reviewCount = optionalGlassdoorNumber(job.glassdoorReviewCount);
    if (reviewCount !== null && Number.isInteger(reviewCount) && reviewCount >= 0) {
      const reviews = document.createElement('span');
      reviews.textContent = `${numberFormatter.format(reviewCount)} avaliações`;
      glassdoor.append(reviews);
    }
    if (job.glassdoorUrl) {
      const glassdoorLink = document.createElement('a');
      glassdoorLink.className = 'glassdoor-link';
      glassdoorLink.href = job.glassdoorUrl;
      glassdoorLink.target = '_blank';
      glassdoorLink.rel = 'noopener noreferrer';
      glassdoorLink.textContent = 'Glassdoor ↗';
      glassdoorLink.setAttribute('aria-label', `Ver avaliações da empresa ${job.company} no Glassdoor`);
      if (job.glassdoorCheckedAt) glassdoorLink.title = `Dados verificados em ${job.glassdoorCheckedAt}`;
      glassdoor.append(glassdoorLink);
    }
    const fallbackRating = optionalGlassdoorNumber(job.glassdoorFallbackRating);
    if (fallbackRating !== null && fallbackRating >= 0 && fallbackRating <= 5) {
      const fallbackLabel = document.createElement('span');
      fallbackLabel.append('Média geral: ', decorativeGlyph('★'), ` ${ratingFormatter.format(fallbackRating)}/5`);
      glassdoor.append(fallbackLabel);
    }
    if (job.glassdoorFallbackUrl) {
      const fallbackLink = document.createElement('a');
      fallbackLink.className = 'glassdoor-link';
      fallbackLink.href = job.glassdoorFallbackUrl;
      fallbackLink.target = '_blank';
      fallbackLink.rel = 'noopener noreferrer';
      fallbackLink.textContent = 'Ver no Glassdoor ↗';
      fallbackLink.setAttribute('aria-label', `Ver a fonte da média geral da empresa ${job.company} no Glassdoor`);
      if (job.glassdoorFallbackCheckedAt) fallbackLink.title = `Média geral verificada em ${job.glassdoorFallbackCheckedAt}`;
      glassdoor.append(fallbackLink);
    }

    const tags = document.createElement('div');
    tags.className = 'tags';
    // Keep the work model as the first, high-contrast tag. It is the quickest
    // way for a visitor to distinguish remote, hybrid and on-site jobs.
    tags.append(tag(job.workplaceType, `workplace ${workplaceVariant(job.workplaceType)}`));
    const tagsToShow = [];
    if (job.category && job.category !== 'Outros') tagsToShow.push(job.category);
    if (job.seniority && job.seniority !== 'Não informado') tagsToShow.push(job.seniority);
    if (job.contractTypes.length) tagsToShow.push(...job.contractTypes.slice(0, 2).map(contractLabel));
    tagsToShow.slice(0, 4).forEach(item => tags.append(tag(item)));
    for (const keyword of keywordLabel(job).slice(0, 2)) {
      tags.append(tag(keyword, 'keyword'));
    }

    body.append(source, top, company, meta);
    if (glassdoor.childNodes.length) body.append(glassdoor);
    body.append(tags);
    head.append(logo, body);

    const footer = document.createElement('div');
    footer.className = 'job-footer';
    const date = document.createElement('span');
    date.className = 'job-date';
    const pubLabel = publicationLabel(job);
    date.textContent = pubLabel;
    date.title = activityLabel(job);
    date.setAttribute('aria-label', pubLabel);
    if (job.url) {
      const link = document.createElement('a');
      link.className = 'primary-link';
      link.href = job.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.textContent = 'Ver vaga original ↗';
      link.setAttribute('aria-label', `Ver vaga ${job.title} no portal ${job.sourceLabel}`);
      link.addEventListener('click', () => {
        trackAnalyticsEvent('clique_vaga_original', {
          portal: job.sourceLabel,
          modalidade: job.workplaceType,
          mercado: job.market,
          area: job.category
        });
      });
      footer.append(date, link);
    } else {
      footer.append(date);
    }

    article.append(head, footer);
    return article;
  }

  function recentCompaniesData() {
    const unique = new Map();
    // state.jobs is already in recency order, so the visible 16 companies can
    // be selected in one short pass instead of sorting and scanning the catalog.
    for (const job of state.jobs) {
      const key = job._company;
      if (!key || unique.has(key)) continue;
      unique.set(key, { company: job.company, activity: activityTime(job) });
      if (unique.size === 16) break;
    }
    return [...unique.values()];
  }

  function renderRecentCompanies() {
    if (!elements.recentCompanies || !elements.recentCompaniesList) return;
    const all = state.recentCompanies || recentCompaniesData();
    if (!all.length) {
      elements.recentCompanies.hidden = true;
      return;
    }
    const visible = state.showingAllRecentCompanies ? all.slice(0, 16) : all.slice(0, 6);
    elements.recentCompaniesList.replaceChildren(...visible.map((item, index) => {
      const li = document.createElement('li');
      li.className = 'recent-company-item';
      const logo = document.createElement('span');
      logo.className = `recent-company-logo company-tone-${index % 8}`;
      logo.setAttribute('aria-hidden', 'true');
      logo.textContent = initials(item.company);
      const name = document.createElement('button');
      name.type = 'button';
      name.className = 'recent-company-button';
      name.textContent = item.company;
      name.setAttribute('aria-label', `Filtrar vagas da empresa ${item.company}`);
      name.addEventListener('click', () => {
        elements.searchInput.value = item.company;
        ensureFitIndexWhenNeeded();
        state.page = 1;
        render();
        elements.searchInput.focus();
        trackAnalyticsEvent('uso_filtro', {
          filter_name: 'empresa_recente',
          input_type: 'shortcut',
          active_filter_count: 1
        });
        trackAnalyticsEvent('pesquisa_realizada', {
          search_scope: 'company_shortcut',
          active_filter_count: 1
        });
        elements.resultsTitle.scrollIntoView({ block: 'start' });
      });
      const badge = document.createElement('span');
      badge.className = 'new-badge';
      if (isRecentlyPublished(item.activity, 1)) badge.textContent = 'Novo';
      else badge.hidden = true;
      li.append(logo, name, badge);
      return li;
    }));
    elements.recentCompanies.hidden = false;
    if (elements.recentCompaniesMore) {
      elements.recentCompaniesMore.hidden = all.length <= 6;
      elements.recentCompaniesMore.textContent = state.showingAllRecentCompanies ? 'Mostrar menos' : 'Ver todas as empresas';
    }
  }


  function setStatus(message, { hidden = false, retry = false, error = false } = {}) {
    if (!elements.statusMessage) return;
    elements.statusMessage.hidden = hidden;
    elements.statusMessage.classList.toggle('status-error', error);
    if (elements.statusText) elements.statusText.textContent = message;
    if (elements.retryLoad) elements.retryLoad.hidden = !retry;
  }

  function renderLoading() {
    if (!elements.jobList) return;
    const cards = Array.from({ length: 6 }, () => {
      const article = document.createElement('article');
      article.className = 'job-card skeleton-card';
      article.setAttribute('aria-hidden', 'true');
      article.innerHTML = '<span class="skeleton skeleton-logo"></span><span class="skeleton skeleton-line skeleton-line-long"></span><span class="skeleton skeleton-line"></span><span class="skeleton skeleton-tags"></span>';
      return article;
    });
    elements.jobList.replaceChildren(...cards);
    elements.jobList.setAttribute('aria-busy', 'true');
  }

  function paintPage({ pageJobs, totalFiltered, page, totalPages }) {
    state.page = page;
    elements.resultCount.textContent = numberFormatter.format(totalFiltered);
    elements.jobList.replaceChildren(...pageJobs.map(renderJob));
    elements.jobList.setAttribute('aria-busy', 'false');
    const empty = totalFiltered === 0;
    setStatus(
      empty ? 'Nenhuma vaga corresponde a esses filtros. Tente remover um ou mais critérios.' : '',
      { hidden: !empty }
    );
    elements.pagination.hidden = empty || totalPages <= 1;
    elements.previousPage.disabled = state.page <= 1;
    elements.nextPage.disabled = state.page >= totalPages;
    elements.pageLabel.textContent = `Página ${numberFormatter.format(state.page)} de ${numberFormatter.format(totalPages)}`;
    updateParams();
    renderActiveFilters();
  }

  function handleChunkLoadError(error) {
    console.warn(error);
    elements.jobList.replaceChildren();
    elements.jobList.setAttribute('aria-busy', 'false');
    setStatus('Não foi possível carregar os detalhes das vagas agora. Tente novamente em alguns instantes.', {
      retry: true,
      error: true
    });
  }

  function renderPage() {
    if (workerState.ready) {
      const token = ++workerState.latestQueryId;
      requestWorker({ type: 'page', page: state.page, pageSize: PAGE_SIZE })
        .then(result => {
          if (token !== workerState.latestQueryId) return;
          paintPage(result);
        })
        .catch(error => {
          if (token !== workerState.latestQueryId) return;
          handleChunkLoadError(error);
        });
      return;
    }
    const token = ++state.renderToken;
    const totalPages = Math.max(1, Math.ceil(state.filtered.length / PAGE_SIZE));
    state.page = Math.min(Math.max(1, state.page), totalPages);
    const start = (state.page - 1) * PAGE_SIZE;
    const pageJobs = state.filtered.slice(start, start + PAGE_SIZE);
    if (state.portalMode === 'portal') {
      ensureMainThreadDetailsForJobs(pageJobs)
        .then(() => {
          if (token !== state.renderToken) return;
          paintPage({ pageJobs, totalFiltered: state.filtered.length, page: state.page, totalPages });
        })
        .catch(error => {
          if (token !== state.renderToken) return;
          handleChunkLoadError(error);
        });
      return;
    }
    paintPage({ pageJobs, totalFiltered: state.filtered.length, page: state.page, totalPages });
  }

  function render() {
    if (workerState.ready) {
      const token = ++workerState.latestQueryId;
      requestWorker({
        type: 'query',
        filters: collectFilterState(),
        sort: elements.sortFilter.value,
        page: state.page,
        pageSize: PAGE_SIZE
      })
        .then(result => {
          if (token !== workerState.latestQueryId) return;
          paintPage(result);
        })
        .catch(error => {
          if (token !== workerState.latestQueryId) return;
          handleChunkLoadError(error);
        });
      return;
    }
    filterJobs();
    renderPage();
  }

  function resetFilters() {
    elements.filtersForm.reset();
    elements.sortFilter.value = 'recent';
    state.page = 1;
    render();
    elements.searchInput.focus();
  }

  function csvCell(value) {
    let text = Array.isArray(value) ? value.join(' | ') : String(value ?? '');
    if (/^[\t\r=+\-@]/.test(text)) text = `'${text}`;
    return `"${text.replace(/"/g, '""')}"`;
  }

  function saveCsvFile(csv) {
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `radar-vagas-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.append(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  async function downloadCsv() {
    try {
      await loadFitIndex();
    } catch (error) {
      console.warn(error);
    }
    if (workerState.ready) {
      requestWorker({ type: 'exportCsv' })
        .then(result => {
          if (result?.content) saveCsvFile(result.content);
        })
        .catch(error => console.warn(error));
      return;
    }
    try {
      await ensureMainThreadDetailsForJobs(state.filtered, 6);
    } catch (error) {
      handleChunkLoadError(error);
      return;
    }
    const headers = ['Cargo', 'Empresa', 'Avaliação Glassdoor', 'Avaliações Glassdoor', 'Portal', 'Área', 'Senioridade', 'Modalidade', 'Mercado', 'Local', 'Contrato', 'Palavras-chave', 'PcD', 'Seleção às cegas', 'Salário', 'Publicada em', 'Vista em', 'Link'];
    const rows = state.filtered.map(job => {
      const rating = officialRating(job);
      return [
        job.title, job.company,
        rating === null ? '' : ratingFormatter.format(rating),
        job.glassdoorReviewCount ?? '', job.sourceLabel, job.category, job.seniority,
        job.workplaceType, job.market, job.location, job.contractTypes, job.keywords,
        job.pcd ? 'Sim' : 'Não',
        job.blindSelection ? 'Sim' : 'Não', formatSalary(job), job.publishedAt,
        job.lastSeenAt, job.url
      ];
    });
    const csv = `\uFEFF${[headers, ...rows].map(row => row.map(csvCell).join(';')).join('\r\n')}`;
    saveCsvFile(csv);
  }

  let searchTimer;
  let searchAnalyticsTimer;
  let lastTrackedSearch = '';
  function trackKeywordSearch() {
    const value = elements.searchInput.value.trim();
    if (!value) {
      lastTrackedSearch = '';
      return;
    }
    if (value === lastTrackedSearch) return;
    lastTrackedSearch = value;
    trackAnalyticsEvent('pesquisa_realizada', {
      search_scope: 'keyword',
      active_filter_count: activeFilterCount()
    });
  }

  function scheduleRender() {
    ensureFitIndexWhenNeeded();
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { state.page = 1; render(); }, 180);
  }

  function bindStaticAnalyticsEvents() {
    document.querySelectorAll('a[href*="whatsapp.com"]').forEach(link => {
      link.addEventListener('click', () => {
        trackAnalyticsEvent('clique_whatsapp', {
          placement: link.closest('.hero-access-grid') ? 'hero' : 'other'
        });
      });
    });
    document.querySelectorAll('a[data-fit-entry]').forEach(link => {
      link.addEventListener('click', () => {
        trackAnalyticsEvent('clique_analise_curriculo', {
          placement: link.closest('.hero-access-grid') ? 'hero' : 'other'
        });
      });
    });
  }

  function needsFitIndexForCurrentFilters() {
    return Boolean(elements.searchInput.value.trim() || elements.excludeTerms.value.trim());
  }

  function ensureFitIndexWhenNeeded() {
    if (!state.fitPromise && needsFitIndexForCurrentFilters()) {
      loadFitIndex();
    }
  }

  function bindEvents() {
    elements.filtersForm.addEventListener('submit', event => {
      event.preventDefault();
      clearTimeout(searchTimer);
      ensureFitIndexWhenNeeded();
      state.page = 1;
      render();
    });
    elements.searchInput.addEventListener('input', () => {
      ensureFitIndexWhenNeeded();
      scheduleRender();
      clearTimeout(searchAnalyticsTimer);
      searchAnalyticsTimer = setTimeout(trackKeywordSearch, 450);
    });
    elements.excludeTerms.addEventListener('input', scheduleRender);
    elements.companyFilter.addEventListener('input', scheduleRender);
    elements.cityFilter.addEventListener('input', scheduleRender);
    elements.filtersForm.addEventListener('change', event => {
      state.page = 1;
      render();
      trackFilterUse(event.target);
    });
    elements.sortFilter.addEventListener('change', () => { state.page = 1; render(); });
    elements.clearFilters.addEventListener('click', resetFilters);
    elements.shareSearch?.addEventListener('click', shareSearch);
    elements.downloadCsv.addEventListener('click', downloadCsv);
    elements.retryLoad?.addEventListener('click', () => loadData(true));
    elements.activeFilters?.addEventListener('click', event => {
      const button = event.target.closest('[data-filter-key]');
      if (button) clearFilter(button.dataset.filterKey);
    });
    elements.previousPage.addEventListener('click', () => {
      state.page -= 1;
      renderPage();
      elements.resultsTitle.scrollIntoView({ block: 'start' });
    });
    elements.nextPage.addEventListener('click', () => {
      state.page += 1;
      renderPage();
      elements.resultsTitle.scrollIntoView({ block: 'start' });
    });
    if (elements.recentCompaniesMore) {
      elements.recentCompaniesMore.addEventListener('click', () => {
        state.showingAllRecentCompanies = !state.showingAllRecentCompanies;
        renderRecentCompanies();
      });
    }
    initFilterPanel();
  }

  function resetFilterOptions() {
    const selects = [
      elements.sourceFilter, elements.workplaceFilter, elements.contractFilter,
      elements.marketFilter, elements.categoryFilter, elements.seniorityFilter
    ];
    for (const select of selects) {
      while (select.options.length > 1) select.remove(1);
    }
    elements.companyOptions.replaceChildren();
    elements.cityOptions.replaceChildren();
  }

  function applyCatalogHeader(data, { companiesCount, sourcesCount }) {
    elements.totalJobs.textContent = numberFormatter.format(data.count);
    elements.totalCompanies.textContent = numberFormatter.format(companiesCount);
    elements.totalSources.textContent = numberFormatter.format(sourcesCount);
    elements.updatedLabel.textContent = data.generated_at
      ? `Atualizado em ${dateTimeFormatter.format(new Date(data.generated_at))}`
      : 'Data da última atualização não informada';
    const warningSources = sourceWarningSources(data);
    if (warningSources.length) {
      elements.sourceWarning.hidden = false;
      // O alerta só aparece para fonte sem sucesso há pelo menos o
      // limiar (24h) -- é acúmulo de falha, não necessariamente "nesta
      // atualização". E a preservação de fonte falha ignora o recorte
      // geral de fresh_days: a vaga fica até sair da janela normal de
      // publicação (storage.export_snapshot).
      const warningHours = Math.max(1, Number(data.source_warning_after_hours || 24));
      // Recolhido por padrão: o resumo mostra a contagem e o clique
      // expande a lista completa com a explicação (details/summary
      // nativo, acessível por teclado).
      elements.sourceWarning.open = false;
      elements.sourceWarningSummary.textContent = `Alguns portais estão sem responder há pelo menos ${warningHours} horas (${warningSources.length}) — ver detalhes`;
      elements.sourceWarningDetails.textContent = `Alguns portais estão sem responder há pelo menos ${warningHours} horas: ${warningSources.map(sourceLabel).join(', ')}. As vagas já vistas desses portais continuam exibidas até saírem da janela normal de publicação.`;
    } else {
      elements.sourceWarning.hidden = true;
      elements.sourceWarning.open = false;
    }
  }

  function finishCatalogBootstrap(facets = null) {
    populateFilters(facets);
    loadParams();
    renderRecentCompanies();
    if (!state.initialized) {
      bindEvents();
      state.initialized = true;
    }
    elements.downloadCsv.disabled = false;
    setStatus('', { hidden: true });
    render();
    ensureFitIndexWhenNeeded();
  }

  async function loadData(force = false) {
    renderLoading();
    setStatus('Carregando vagas…', { hidden: false });
    if (force) {
      state.fitPromise = null;
    }
    if (!workerState.disabled && initWorker()) {
      try {
        const loaded = await requestWorker({ type: 'load', force });
        workerState.ready = true;
        state.jobs = [];
        state.filtered = [];
        state.recentCompanies = loaded.recentCompanies || [];
        resetFilterOptions();
        applyCatalogHeader(loaded.meta, {
          companiesCount: loaded.meta.companies,
          sourcesCount: loaded.meta.sourcesCount
        });
        finishCatalogBootstrap(loaded.facets);
        return;
      } catch (workerError) {
        disableWorker(workerError);
        console.warn('Web Worker indisponível; usando modo compatível na thread principal.', workerError);
      }
    }
    try {
      const suffix = force ? `?retry=${Date.now()}` : '';
      let data = null;
      let usedPortal = false;
      try {
        const portalResponse = await fetch(`./data/portal-index.json${suffix}`, { cache: force ? 'no-store' : 'no-cache' });
        if (portalResponse.ok) {
          const candidate = await portalResponse.json();
          if (isValidPortalIndex(candidate)) {
            data = candidate;
            usedPortal = true;
          }
        }
      } catch {
        // Fallback transparente para vagas.json legado quando portal-index não está publicado.
      }
      if (usedPortal) {
        state.portalMode = 'portal';
        state.jobs = decodePortalIndex(data);
      } else {
        // Keep a stable URL so HTTP validators can reuse unchanged catalog data;
        // manual retry uses a unique URL and bypasses the cache.
        const response = await fetch(`./data/vagas.json${suffix}`, { cache: force ? 'no-store' : 'no-cache' });
        if (!response.ok) throw new Error('A base de vagas não respondeu.');
        data = await response.json();
        if (![3, 4].includes(data.schema_version) || !data.jobs || !Number.isInteger(data.count)) {
          throw new Error('O formato da base de vagas é inválido.');
        }
        state.portalMode = 'legacy';
        state.jobsByDetailIndex = [];
        state.loadedDetailChunks = new Set();
        state.inflightDetailChunks = new Map();
        const now = Date.now();
        state.jobs = decode(data).sort((a, b) =>
          Math.min(b._activityTimestamp, now) - Math.min(a._activityTimestamp, now)
          || collator.compare(a.title, b.title)
        );
      }
      state.recentCompanies = null;
      resetFilterOptions();
      applyCatalogHeader(data, {
        companiesCount: data.companies || new Set(state.jobs.map(job => job.company)).size,
        sourcesCount: new Set(state.jobs.map(job => job.source)).size
      });
      finishCatalogBootstrap();
    } catch (error) {
      elements.jobList.replaceChildren();
      elements.jobList.setAttribute('aria-busy', 'false');
      setStatus('Não foi possível carregar as vagas agora. Tente novamente em alguns instantes.', { retry: true, error: true });
      elements.updatedLabel.textContent = 'A atualização não pôde ser confirmada';
      elements.downloadCsv.disabled = true;
      console.error(error);
    }
  }

  async function init() {
    await loadData();
  }

  initTheme();
  bindStaticAnalyticsEvents();
  init();
})();
