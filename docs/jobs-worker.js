/* Web Worker dedicado para decodificação, filtragem, ordenação e CSV do catálogo sem travar a main thread. */
(() => {
  'use strict';

  if (typeof importScripts === 'function') {
    importScripts('./filter-terms.js?v=2');
  }

  const collator = new Intl.Collator('pt-BR', { sensitivity: 'base', numeric: true });
  const ratingFormatter = new Intl.NumberFormat('pt-BR', {
    minimumFractionDigits: 1,
    maximumFractionDigits: 2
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
    inhire: 'InHire', empregare: 'Empregare', gupy: 'Gupy', solides: 'Sólides',
    petlove: 'Petlove', economart: 'Economart', savegnago: 'Grupo Savegnago',
    grupoluck: 'Grupo Luck', grupokoch: 'Grupo Koch', atakarejo: 'Atakarejo',
    bravante: 'Grupo Bravante', supermercadosvianense: 'Supermercados Vianense',
    recibom: 'Recibom', vagasdiaadia: 'Atacadão Dia a Dia', grupovanguarda: 'Grupo Vanguarda',
    tirol: 'Laticínios Tirol', novomateus: 'Novo Mateus', insi: 'Insi', tagguirh: 'Taggui RH',
    geekhunter: 'GeekHunter', stone: 'Stone', ifood: 'iFood', picpay: 'PicPay',
    bancooriginal: 'Banco Original', braskem: 'Braskem', gmfinancial: 'GM Financial',
    dell: 'Dell Technologies', arcelormittal: 'ArcelorMittal', grupomateus: 'Grupo Mateus',
    autozone: 'AutoZone', nov: 'NOV', arcorbrasil: 'Arcor Brasil', magalu: 'Magalu', pacaembu: 'Pacaembu', grupoedsonqueiroz: 'Grupo Edson Queiroz', sherwinwilliams: 'Sherwin-Williams', cyncly: 'Cyncly', ulsolutions: 'UL Solutions', americantowerbrazil: 'American Tower Brazil', ihg: 'IHG', hoya: 'Hoya', convergint: 'Convergint', bancobmg: 'Banco Bmg / help! (CB Fácil)', elerarenovaveis: 'Elera Renováveis', 'coca-colafemsa': 'Coca-Cola FEMSA', arcadis: 'Arcadis', softtek: 'Softtek', johndeere: 'John Deere', fortive: 'Fortive', astrazeneca: 'AstraZeneca', eaton: 'Eaton', corteva: 'Corteva Agriscience', lgcns: 'LG CNS', dsm: 'DSM', microsoft: 'Microsoft', autodesk: 'Autodesk', bcg: 'BCG', faurecia: 'Faurecia', bostonscientific: 'Boston Scientific', ericsson: 'Ericsson', morganstanley: 'Morgan Stanley', paypal: 'PayPal', amdocs: 'Amdocs', britishcouncil: 'British Council', infineon: 'Infineon', nvidia: 'NVIDIA', 'g-mining-services': 'G Mining Services', onerpm: 'ONErpm', perle: 'Perle', quartile: 'Quartile', 'accommodations-plus-international': 'Accommodations Plus International', latitudesh: 'Latitude.sh', 'eurasia-group': 'Eurasia Group', 'oneclick-code': 'OneClick Code', selfpublishingcom: 'selfpublishing.com', terradot: 'Terradot', hilbert: 'Hilbert', 'must-university': 'MUST University', commandlink: 'CommandLink', onfleet: 'Onfleet', 'sunco-lighting': 'SUNCO', caliza: 'Caliza Financial Technologies', wingz: 'Wingz', argyle: 'Argyle', rallyware: 'Rallyware', 'well-done-chemical': 'Well Done Chemical', 'ip-house': 'IP House', brcondos: 'BRCondos', inevent: 'InEvent', cheesecakelabs: 'Cheesecake Labs', allianceit: 'AllianceIT', zeitview: 'Zeitview', 'vida-shoes': 'Vida Shoes International', edclub: 'EDCLUB', pandape: 'Pandapé', themuse: 'The Muse',
    remotive: 'Remotive', jobicy: 'Jobicy', remoteok: 'Remote OK', himalayas: 'Himalayas',
    workingnomads: 'Working Nomads', arbeitnow: 'Arbeitnow', weworkremotely: 'We Work Remotely',
    greenhouse: 'Greenhouse', lever: 'Lever', ashby: 'Ashby', abler: 'Abler',
    precisionrh: 'Precision RH', accenture: 'Accenture', ey: 'EY', sonda: 'SONDA',
    bradesco: 'Bradesco', cloudwalk: 'CloudWalk', mercadolivre: 'Mercado Livre',
    dbccompany: 'DBC Company', digisystem: 'Digisystem', docusign: 'DocuSign',
    experian: 'Experian', spassu: 'Spassu', infovagas: 'InfoVagas', fiserv: 'Fiserv',
    github: 'GitHub', infojobs: 'InfoJobs', inlog: 'Inlog', metalfrio: 'Metalfrio',
    nerdin: 'Nerdin', nestle: 'Nestlé', providerit: 'Provider IT', recrutei: 'Recrutei',
    revolut: 'Revolut', sankhya: 'Sankhya', senior: 'Senior', totvs: 'TOTVS',
    esig: 'ESIG Group', azify: 'Azify', pontotel: 'Pontotel', grupolev: 'Grupo Lev',
    fiotec: 'Fiotec', pessoaepessoa: 'Pessoa e Pessoa', grupokothe: 'Grupo Kothe',
    jb3investimentos: 'JB3 Investimentos', osklen: 'Osklen', finayatech: 'Finaya Tech',
    yellowipe: 'YellowIpe', somosglobal: 'Somos Global', revemar: 'Revemar',
    insper: 'Insper', guaranamineiro: 'Guaraná Mineiro', tivit: 'TIVIT',
    overlabs: 'Overlabs', sicoobcocred: 'Sicoob Cocred', liquidz: 'Liquidz',
    btcreditos: 'BT Créditos', glcapital: 'GL Capital', grupoamigao: 'Grupo Amigão',
    true: 'True', wise: 'Wise', jobii: 'Jobii'
  };

  let allJobs = [];
  let filteredJobs = [];
  let payloadMode = 'legacy';
  let detailChunkSize = 2000;
  let detailsDir = 'portal-details';
  let portalDictionaries = {};
  let jobsByDetailIndex = [];
  let loadedDetailChunks = new Set();
  let inflightDetailChunks = new Map();
  let activeFitPromise = null;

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

  function normalize(value) {
    return String(value || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
  }

  function sourceLabel(value) {
    const raw = String(value || '').trim();
    return SOURCE_LABELS[raw] || SOURCE_LABELS[normalize(raw)] || raw || 'Portal não informado';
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

  function contractLabel(value) {
    const raw = String(value || '').trim();
    if (!raw) return '';
    const key = normalize(raw)
      .replace(/[_–—-]+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim();
    const labels = {
      pj: 'CNPJ', cnpj: 'CNPJ', 'pessoa juridica': 'CNPJ', 'autonomous pj': 'CNPJ',
      clt: 'CLT', efetivo: 'Efetivo', 'efetivo clt': 'Efetivo', 'clt estrategico': 'CLT',
      'full time': 'Tempo integral', 'full time / contract': 'Tempo integral', fulltime: 'Tempo integral',
      'part time': 'Meio período', parttime: 'Meio período',
      temp: 'Temporário', temporary: 'Temporário', temporario: 'Temporário', 'contrato temporario': 'Temporário',
      intern: 'Estágio', internship: 'Estágio', estagio: 'Estágio', estagiario: 'Estágio',
      aprendiz: 'Jovem Aprendiz', aprendice: 'Jovem Aprendiz', 'jovem aprendiz': 'Jovem Aprendiz',
      associated: 'Associado', associado: 'Associado', cooperated: 'Cooperado', cooperado: 'Cooperado',
      contract: 'Contrato', contractor: 'Contrato', trainee: 'Trainee', 'talent pool': 'Banco de talentos'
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
    } catch {
      return '';
    }
  }

  function glassdoorUrl(value) {
    const normalized = normalizeUrl(value);
    if (!normalized) return '';
    try {
      const parsed = new URL(normalized);
      if (parsed.protocol !== 'https:') return '';
      if (!/(^|\.)glassdoor\.com(?:\.br)?$/i.test(parsed.hostname)) return '';
      return parsed.href;
    } catch {
      return '';
    }
  }

  function optionalGlassdoorNumber(value) {
    if (value === null || value === undefined || value === '') return null;
    if (typeof value !== 'number' && typeof value !== 'string') return null;
    const numeric = Number(value);
    return Number.isFinite(numeric) ? numeric : null;
  }

  function officialRating(job) {
    const rating = optionalGlassdoorNumber(job?.glassdoorRating);
    return rating !== null && rating >= 0 && rating <= 5 ? rating : null;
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

  function buildSearchText(job) {
    return normalize([
      job.title, job.company, job.sourceLabel, job.category, job.seniority,
      job.workplaceType, job.market, job.location, job.skills,
      ...(job.keywords || []), ...(job.contractTypes || []),
      ...(job.contractTypes || []).map(contractLabel)
    ].join(' '));
  }

  function decodePortalIndex(data) {
    const dictionaries = data.dict || {};
    const jobs = data.jobs || {};
    portalDictionaries = dictionaries;
    detailChunkSize = Math.max(1, Number(data.detail_chunk_size) || 2000);
    detailsDir = safeDetailsDirName(data.details_dir);
    loadedDetailChunks = new Set();
    inflightDetailChunks = new Map();

    const pcdSet = new Set(Array.isArray(jobs.pcd) ? jobs.pcd : []);
    const blindSet = new Set(Array.isArray(jobs.blind) ? jobs.blind : []);
    const companyGlassdoor = data.company_glassdoor || {};
    const glassdoorOverrides = data.glassdoor_overrides || {};
    const glassdoorFallback = data.glassdoor_fallback || {};
    const get = (name, code) => (dictionaries[name] || [])[code] || '';
    const output = [];
    jobsByDetailIndex = new Array(data.count);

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
      jobsByDetailIndex[index] = item;
      output.push(item);
    }
    return output;
  }

  function applyDetailChunk(chunkData) {
    const start = Number(chunkData?.start || 0);
    const count = Number(chunkData?.count || 0);
    const currencies = portalDictionaries.currency || [];
    const urls = Array.isArray(chunkData?.url) ? chunkData.url : [];
    const skills = Array.isArray(chunkData?.sk) ? chunkData.sk : [];
    const expires = Array.isArray(chunkData?.exp) ? chunkData.exp : [];
    const smins = Array.isArray(chunkData?.smin) ? chunkData.smin : [];
    const smaxs = Array.isArray(chunkData?.smax) ? chunkData.smax : [];
    const curs = Array.isArray(chunkData?.cur) ? chunkData.cur : [];

    for (let offset = 0; offset < count; offset += 1) {
      const job = jobsByDetailIndex[start + offset];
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

  function loadDetailChunk(chunkIndex) {
    if (loadedDetailChunks.has(chunkIndex)) return Promise.resolve();
    const pending = inflightDetailChunks.get(chunkIndex);
    if (pending) return pending;

    const padded = String(chunkIndex).padStart(3, '0');
    const promise = fetch(`./data/${detailsDir}/chunk-${padded}.json`, { cache: 'no-cache' })
      .then(response => {
        if (!response.ok) throw new Error(`Detalhes indisponíveis (bloco ${padded}).`);
        return response.json();
      })
      .then(chunkData => {
        applyDetailChunk(chunkData);
        loadedDetailChunks.add(chunkIndex);
      })
      .finally(() => {
        inflightDetailChunks.delete(chunkIndex);
      });
    inflightDetailChunks.set(chunkIndex, promise);
    return promise;
  }

  async function ensureDetailsForJobs(jobsList, concurrency = 6) {
    if (payloadMode !== 'portal' || !Array.isArray(jobsList) || !jobsList.length) return;
    const needed = new Set();
    for (const job of jobsList) {
      if (!job || job._detailLoaded || !Number.isInteger(job._detailIndex)) continue;
      needed.add(Math.floor(job._detailIndex / detailChunkSize));
    }
    if (!needed.size) return;
    const queue = [...needed].sort((a, b) => a - b);
    const workerCount = Math.min(Math.max(1, concurrency), queue.length);
    const workers = Array.from({ length: workerCount }, async () => {
      while (queue.length) {
        const chunkIndex = queue.shift();
        await loadDetailChunk(chunkIndex);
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

  function countValues(values) {
    const counts = new Map();
    for (const value of values) {
      if (!value) continue;
      counts.set(value, (counts.get(value) || 0) + 1);
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1] || collator.compare(a[0], b[0]));
  }

  function buildFacets(jobs) {
    const sources = countValues(jobs.map(job => job.source))
      .filter(([value]) => !['nao informado', 'portal nao informado'].includes(normalize(value)));
    const companies = countValues(jobs.map(job => job.company)).slice(0, 150);
    const workplaces = countValues(jobs.map(job => job.workplaceType));
    const markets = countValues(jobs.map(job => job.market))
      .filter(([value]) => !['nao informado', 'portal nao informado'].includes(normalize(value)));
    const categories = countValues(jobs.map(job => job.category));
    const seniorities = countValues(jobs.map(job => job.seniority));

    const contractCounts = new Map();
    for (const job of jobs) {
      for (const value of job.contractTypes || []) {
        const raw = String(value || '').trim();
        if (!raw) continue;
        const label = contractLabel(raw);
        const key = normalize(label);
        const current = contractCounts.get(key) || { value: label, count: 0 };
        current.count += 1;
        contractCounts.set(key, current);
      }
    }
    const contracts = [...contractCounts.values()].sort(
      (a, b) => b.count - a.count || collator.compare(contractLabel(a.value), contractLabel(b.value))
    );

    const cityMap = new Map();
    for (const job of jobs) {
      const seen = new Set();
      for (const city of job.cities) {
        const key = normalize(city);
        if (!key || seen.has(key)) continue;
        seen.add(key);
        const current = cityMap.get(key);
        if (!current) cityMap.set(key, { label: city, count: 1 });
        else current.count += 1;
      }
    }
    const cities = [...cityMap.values()]
      .sort((a, b) => b.count - a.count || collator.compare(a.label, b.label))
      .slice(0, 120);

    return { sources, companies, workplaces, contracts, cities, markets, categories, seniorities };
  }

  function buildRecentCompanies(jobs) {
    const unique = new Map();
    for (const job of jobs) {
      const key = job._company;
      if (!key || unique.has(key)) continue;
      unique.set(key, { company: job.company, activity: activityTime(job) });
      if (unique.size === 16) break;
    }
    return [...unique.values()];
  }

  function toPublicJob(job) {
    return {
      title: job.title,
      source: job.source,
      sourceLabel: job.sourceLabel,
      company: job.company,
      category: job.category,
      seniority: job.seniority,
      workplaceType: job.workplaceType,
      market: job.market,
      country: job.country,
      location: job.location,
      publishedAt: job.publishedAt,
      lastSeenAt: job.lastSeenAt,
      url: job.url,
      portals: job.portals,
      keywords: job.keywords,
      salaryMin: job.salaryMin,
      salaryMax: job.salaryMax,
      currency: job.currency,
      pcd: job.pcd,
      blindSelection: job.blindSelection,
      contractTypes: job.contractTypes,
      glassdoorRating: job.glassdoorRating,
      glassdoorReviewCount: job.glassdoorReviewCount,
      glassdoorUrl: job.glassdoorUrl,
      glassdoorCheckedAt: job.glassdoorCheckedAt,
      glassdoorFallbackRating: job.glassdoorFallbackRating,
      glassdoorFallbackUrl: job.glassdoorFallbackUrl,
      glassdoorFallbackCheckedAt: job.glassdoorFallbackCheckedAt
    };
  }

  function compareRatings(a, b) {
    const ratingA = officialRating(a);
    const ratingB = officialRating(b);
    if (ratingA === null && ratingB !== null) return 1;
    if (ratingA !== null && ratingB === null) return -1;
    if (ratingA !== null && ratingB !== null && ratingA !== ratingB) return ratingB - ratingA;
    return activityTime(b) - activityTime(a) || collator.compare(a.title, b.title);
  }

  function runQuery(filters = {}, sort = 'recent') {
    const termsApi = self.TodasAsVagasFilterTerms;
    const search = normalize(filters.search);
    const excludedTerms = termsApi ? termsApi.parseExcludedTerms(filters.excludeTerms || '') : [];
    const source = filters.source || '';
    const company = normalize(filters.company);
    const workplace = filters.workplace || '';
    const contract = filters.contract || '';
    const contractTarget = contract ? normalize(contractLabel(contract)) : '';
    const city = normalize(filters.city);
    const market = filters.market || '';
    const category = filters.category || '';
    const seniority = filters.seniority || '';
    const rating = filters.rating || '';
    const minRating = rating && rating !== 'unrated' ? Number(rating) : null;
    const days = Number(filters.days || 0);
    const pcdOnly = Boolean(filters.pcdOnly);
    const duplicatesOnly = Boolean(filters.duplicatesOnly);
    const now = Date.now();
    const maxAgeMs = days ? days * 86400000 : 0;

    filteredJobs = allJobs.filter(job => {
      if (search && !job._search.includes(search)) return false;
      if (termsApi && termsApi.matchesNormalizedExcludedTerm(job._search, excludedTerms)) return false;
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

    if (sort !== 'recent') {
      filteredJobs.sort((a, b) => {
        if (sort === 'company') return collator.compare(a.company, b.company) || activityTime(b) - activityTime(a);
        if (sort === 'title') return collator.compare(a.title, b.title) || activityTime(b) - activityTime(a);
        if (sort === 'rating') return compareRatings(a, b);
        if (sort === 'portals') return (b.portals - a.portals) || activityTime(b) - activityTime(a);
        return activityTime(b) - activityTime(a) || collator.compare(a.title, b.title);
      });
    }
  }

  function slicePage(requestedPage, pageSize = 24) {
    const safeSize = Math.max(1, Number(pageSize) || 24);
    const totalFiltered = filteredJobs.length;
    const totalPages = Math.max(1, Math.ceil(totalFiltered / safeSize));
    const page = Math.min(Math.max(1, Number(requestedPage) || 1), totalPages);
    const start = (page - 1) * safeSize;
    const rawSlice = filteredJobs.slice(start, start + safeSize);
    return { totalFiltered, page, totalPages, rawSlice };
  }

  function decodeFitEntry(entry, terms) {
    if (!entry || !Array.isArray(terms)) return null;
    const read = key => (entry[key] || []).map(index => terms[index]).filter(Boolean);
    const keywords = [...new Set([...read('m'), ...read('p'), ...read('c'), ...read('x')])];
    return { keywords, fitConfidence: Number(entry.q || 0) };
  }

  function attachFitData(payload) {
    const terms = Array.isArray(payload?.terms) ? payload.terms : [];
    const entries = payload?.jobs && typeof payload.jobs === 'object' ? payload.jobs : {};
    if (!terms.length || !Object.keys(entries).length) return 0;
    let updated = 0;
    for (const job of allJobs) {
      if (!job.url) continue;
      const fit = decodeFitEntry(entries[job.url], terms);
      if (!fit) continue;
      job.keywords = fit.keywords;
      job.fitConfidence = fit.fitConfidence;
      job._search = buildSearchText(job);
      updated += 1;
    }
    return updated;
  }

  function formatSalary(job) {
    if (!job.salaryMin && !job.salaryMax) return '';
    const formatter = getCurrencyFormatter(job.currency);
    const low = job.salaryMin ? formatter.format(job.salaryMin) : '';
    const high = job.salaryMax ? formatter.format(job.salaryMax) : '';
    if (low && high) return `${low} a ${high}`;
    return low ? `A partir de ${low}` : `Até ${high}`;
  }

  function csvCell(value) {
    let text = Array.isArray(value) ? value.join(' | ') : String(value ?? '');
    if (/^[\t\r=+\-@]/.test(text)) text = `'${text}`;
    return `"${text.replace(/"/g, '""')}"`;
  }

  function buildCsv() {
    const headers = ['Cargo', 'Empresa', 'Avaliação Glassdoor', 'Avaliações Glassdoor', 'Portal', 'Área', 'Senioridade', 'Modalidade', 'Mercado', 'Local', 'Contrato', 'Palavras-chave', 'PcD', 'Seleção às cegas', 'Salário', 'Publicada em', 'Vista em', 'Link'];
    const rows = filteredJobs.map(job => {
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
    return `\uFEFF${[headers, ...rows].map(row => row.map(csvCell).join(';')).join('\r\n')}`;
  }

  self.onmessage = async event => {
    const message = event?.data || {};
    const { type, requestId } = message;
    try {
      if (type === 'load') {
        const force = Boolean(message.force);
        const suffix = force ? `?retry=${Date.now()}` : '';
        const fetchOpts = { cache: force ? 'no-store' : 'no-cache' };
        let data = null;
        let usedPortal = false;
        try {
          const portalResponse = await fetch(`./data/portal-index.json${suffix}`, fetchOpts);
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
          payloadMode = 'portal';
          allJobs = decodePortalIndex(data);
        } else {
          const response = await fetch(`./data/vagas.json${suffix}`, fetchOpts);
          if (!response.ok) throw new Error('A base de vagas não respondeu.');
          data = await response.json();
          if (![3, 4].includes(data.schema_version) || !data.jobs || !Number.isInteger(data.count)) {
            throw new Error('O formato da base de vagas é inválido.');
          }
          payloadMode = 'legacy';
          jobsByDetailIndex = [];
          loadedDetailChunks = new Set();
          inflightDetailChunks = new Map();
          activeFitPromise = null;
          const now = Date.now();
          allJobs = decode(data).sort((a, b) =>
            Math.min(b._activityTimestamp, now) - Math.min(a._activityTimestamp, now)
            || collator.compare(a.title, b.title)
          );
        }
        filteredJobs = allJobs;
        const sourcesSet = new Set();
        const companiesSet = new Set();
        for (const job of allJobs) {
          if (job.source) sourcesSet.add(job.source);
          if (job.company) companiesSet.add(job.company);
        }
        const meta = {
          count: data.count,
          companies: data.companies || companiesSet.size,
          sourcesCount: sourcesSet.size,
          generated_at: data.generated_at || '',
          fresh_days: data.fresh_days || 3,
          failed_sources: Array.isArray(data.failed_sources) ? data.failed_sources : [],
          paused_sources: Array.isArray(data.paused_sources) ? data.paused_sources : [],
          source_warning_after_hours: data.source_warning_after_hours || 24,
          source_last_success_at: data.source_last_success_at || {},
          source_failure_started_at: data.source_failure_started_at || {}
        };
        self.postMessage({
          type: 'loaded',
          requestId,
          meta,
          facets: buildFacets(allJobs),
          recentCompanies: buildRecentCompanies(allJobs)
        });
        return;
      }
      if (type === 'query') {
        runQuery(message.filters || {}, message.sort || 'recent');
        const sliced = slicePage(message.page, message.pageSize);
        await ensureDetailsForJobs(sliced.rawSlice);
        self.postMessage({
          type: 'results',
          requestId,
          totalFiltered: sliced.totalFiltered,
          page: sliced.page,
          totalPages: sliced.totalPages,
          pageJobs: sliced.rawSlice.map(toPublicJob)
        });
        return;
      }
      if (type === 'page') {
        const sliced = slicePage(message.page, message.pageSize);
        await ensureDetailsForJobs(sliced.rawSlice);
        self.postMessage({
          type: 'results',
          requestId,
          totalFiltered: sliced.totalFiltered,
          page: sliced.page,
          totalPages: sliced.totalPages,
          pageJobs: sliced.rawSlice.map(toPublicJob)
        });
        return;
      }
      if (type === 'loadFit') {
        const runFit = async () => {
          const response = await fetch('./data/fit.json', { cache: 'no-cache' });
          if (!response.ok) throw new Error('Índice de palavras-chave indisponível.');
          const payload = await response.json();
          if (payload.schema_version !== 1 || !Array.isArray(payload.terms) || !payload.jobs) {
            throw new Error('Formato do índice de palavras-chave inválido.');
          }
          await ensureDetailsForJobs(allJobs, 6);
          return attachFitData(payload);
        };
        activeFitPromise = runFit();
        try {
          const updated = await activeFitPromise;
          self.postMessage({ type: 'fitLoaded', requestId, updated });
        } finally {
          activeFitPromise = null;
        }
        return;
      }
      if (type === 'exportCsv') {
        if (activeFitPromise) {
          try {
            await activeFitPromise;
          } catch {
            // Exporta CSV mesmo se o índice opcional fit.json falhar.
          }
        }
        await ensureDetailsForJobs(filteredJobs, 6);
        self.postMessage({ type: 'csv', requestId, content: buildCsv() });
      }
    } catch (error) {
      self.postMessage({
        type: 'error',
        requestId,
        action: type,
        message: error instanceof Error ? error.message : String(error)
      });
    }
  };
})();
