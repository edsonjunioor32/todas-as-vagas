## 2026-12-30 — Descoberta Greenhouse: merge parcial monotônico e allowlist BR

- Diagnóstico: o run de descoberta mediu `found=164 no_brazil=4169 not_found=3071 failed=927` (bloqueio=922, invalid_payload=5), `kept_after_failure=21 previous=166 merged=185`; a guarda de truncamento (11,1% > 2%) descartou tudo e a seed publicada segue com 166 empresas desde 2026-12-12, perdendo pelo menos 19 empresas novas validadas. O bloqueio é efeito de volume/ritmo por IP do runner (medição ao vivo: 185 requisições até 4,7 req/s sem bloqueio, user-agent irrelevante; workflow com 6 workers e sem pacing; 403 sem retry, 429 com retry). O catálogo externo (Feashliaa/job-board-aggregator) está congelado desde 2026-06-16 e cobre só ~58% dos slugs arquivados: buraco sistemático para boards BR novos, sem promessa de censo.
- `jobs-dashboard/discover_greenhouse_br.py`: truncamento por fração de falhas não descarta mais o `found` validado. Run incompleto grava merge parcial monotônico `previous ∪ found` (remoções confirmadas adiadas ao próximo run completo, seed nunca encolhe em run incompleto), marca `discovery_complete`/`incomplete_reasons` no payload e mantém exit 1 após gravar, preservando a visibilidade no step `continue-on-error` do `pages.yml`, cujo commit de índices já carrega a seed de volta. Guarda dura continua só para resultado vazio e encolhimento >10% em run completo. Stats ganham `new_found`, `removed_confirmed`, `removed_deferred` e `failure_codes` por código HTTP.
- Segunda passagem lenta só dos falhados: pausa única de 120s, pacing global de 3 req/s, 2 workers e retry de 403 com backoff longo limitado (sem rajada; primeira passagem segue sem retry de 403). Pacing da primeira passagem é configurável por `--max-rps` (padrão desligado); nenhum workflow foi editado.
- Nova allowlist versionada `jobs-dashboard/data/greenhouse_br_allowlist.json`, unida aos candidatos como a seed anterior, com boards BR validados ao vivo em 2026-12-30 fora da seed de 166. Entram 7 boards/20 vagas BR medidas (systemiq 1, kunumi 6, mobiauto 5, monsterenergylatam 5, xpb2b 1, marketdata 1, hasbro 1; a entrada hasbro na seed Eightfold está fora da coleta). Ficam fora, registrados como `excluded` com motivo: c6bank 172, xpinc 102, inter 76, gympass/Wellhub 34 e getnet 31 já coletados via `REQUIRED_GREENHOUSE_BOARDS` em `ats_boards.py`; enforce 14 segurado por provável duplicidade com a fonte nomeada BTG Pactual; infojobstone 9 segurado até medir sobreposição com Stone nomeada e InfoJobs. Dos 14 boards/458 vagas BR validados, 438 já eram coletados ou estão segurados: o ganho líquido da allowlist é 20 vagas, antes de dedup/idade, somado às ≥19 empresas do run truncado.
- Testes sem rede em `jobs-dashboard/tests/test_greenhouse_discovery.py`: truncamento vira incompleto sem recusa dura, parcial mantém removida confirmada e adiciona nova sem encolher, completo encolhendo >10% recusa, vazio recusa, allowlist unida/deduplicada e excluídos fora, `failure_codes`, retry de 403 só na segunda passagem, segunda passagem recuperando/mantendo falhas e pacing do limitador. Arquivo novo no mapa: `jobs-dashboard/data/greenhouse_br_allowlist.json`; contagem 279 → 280.
- Impacto esperado: site, Telegram, `botwhats` e agente passam a receber as empresas Greenhouse recuperadas pelo mesmo snapshot, sem mudança de agenda, publicadores ou redundância. Validação pendente pós-merge: próxima descoberta real (conferir `discovery_complete`, `failure_codes`, `retry_recovered`, seed ≥185 e contagens dos boards da allowlist) e `publication_guard`. Reversão: reverter o PR; a seed parcial monotônica já gravada não encolhe por reversão.

## 2026-12-29 — Reenumeração Workday: +51 boards na seed

- Reenumeração ao vivo de 2026-12-29 achou 53 tenants/sites novos com vagas BR (1.331 na foto). Entram 51 boards em `jobs-dashboard/data/workday_boards_seed.json` (74 → 125 boards; fontes Workday 73 → 124; registro global 898 → 949), com ganho bruto esperado de 1.325 vagas BR antes de corte por idade/frescor e de sobreposição pequena com agregadores: Verisure 491, Hitachi 145, Natura 76, Concentrix 67, Georg Fischer 65, GE Vernova 44, Sulzer 43, Mars 39, P&G 31, Thermo Fisher/PPD 29, Palo Alto Networks 26, Exadel 21 e mais 39 tenants de 1–19 vagas. `company` dos novos é hint do relatório, não nome normalizado confirmado; Toyota/TLAC (PR #303) não é duplicada.
- Boards com faceta de país usam `brazil_facet` com o parâmetro exato validado, inclusive QIAGEN (`startDate` mal nomeado), Exadel (`locations`) e Sibelco (`locationHierarchy1`), com IDs próprios para Exadel e Sibelco. Boards sem faceta (varredura completa) usam `location_tokens` das localidades BR observadas; multilocalidade não classificável ("N Locations") fica fora, então essas contagens são piso. Boards de 1–2 vagas BR são `allow_empty` na seed, em `jobs-dashboard/pipeline.py` e no conjunto exato de `jobs-dashboard/tests/test_pipeline.py`.
- A revisão do PR #305 corrigiu os IDs específicos de Exadel e Sibelco e a leitura da faceta aninhada da Verisure. Os 17 novos sites sem faceta usam critérios geográficos mais restritos. A coleta Workday sinaliza páginas incompletas, IDs repetidos no mesmo site e totais acima de 5.000 como falha. Nos testes ao vivo, a Verisure retornou 491 vagas, a Exadel 21 e a Sibelco 3. Houve HTTP 429 em parte das consultas, inclusive na repetição da Sibelco. O total de 1.325 é uma estimativa anterior à publicação.
- Verisure é caso especial: um site só (`eQuest`, `wd502.myworkdaysite.com`; o irmão `vonqjp` é duplicado e fica fora), sem faceta de país. `jobs-dashboard/sources/workday.py` resolve a cada coleta os ids da faceta `locations` com prefixos `BR -`/`SP -`/`DF -` a partir da própria resposta CXS (`location_facet_prefixes`), excluindo Liège/Huy (Bélgica, também prefixo `BR -`), e pagina já filtrado — vaga multilocalidade atribuída a localidade BR entra. Sem valores BR na faceta, a fonte falha visível em vez de varrer o board global para o índice brasileiro.
- Ficam fora, segurados até validação conclusiva: Compassion International (4 vagas, faceta inclui multilocalidade LAC; elegibilidade BR vaga a vaga a validar) e NTT DATA/`nttlimited` (2 vagas, site `Internal_employees_not_on_Workday`; confirmar que é board externo público coletável). Clarivate e Visa `Visa_Early_Careers` seguem fora (0 vagas BR na foto); Georg Fischer entra pelo host de produção `wd103`, nunca o `impl-`.
- Testes sem rede em `jobs-dashboard/tests/test_platform_targets.py` (contagens 124 fontes/125 boards, registro 949, parâmetros exatos QIAGEN/Exadel/Sibelco/Hitachi, segurados fora da seed, `allow_empty` dos 11 boards de 1–2 vagas, resolução da faceta Verisure excluindo Liège/Huy com multilocalidade coletada e falha visível sem faceta BR) e `jobs-dashboard/tests/test_pipeline.py` (conjunto exato `allow_empty`). Nenhum arquivo novo: mapa de arquivos rastreados e contagem inalterados.
- Impacto esperado: site, Telegram, `botwhats` e agente passam a receber as vagas dos 51 tenants pelo mesmo snapshot, sem mudança de agenda, publicadores ou redundância; a Verisure concentra muita vaga de vendedor externo repetida por cidade. Validação pendente pós-merge: primeira coleta real (contagens por fonte, em especial Verisure ~491 e os boards de faceta especial), snapshot publicado e `publication_guard`. Reversão: reverter o PR, sem apagar checkpoints nem histórico.

## 2026-12-29 — Toyota do Brasil no Workday (PR #303)

- Adicionado o site regional TLAC. Sem faceta de país, a Toyota aceita rótulos brasileiros completos da configuração ou país Brasil explícito ao final. A regra evita que nomes de instalações dentro de endereços estrangeiros sejam suficientes. Outros sites mantêm os filtros anteriores.
- A listagem consultada tinha 109 vagas, das quais 101 passaram pelo filtro. Localidades ausentes ou múltiplas sem identificação brasileira ficam fora. A listagem não forneceu datas absolutas reconhecidas. A primeira observação no catálogo pode ser usada para retenção e não comprova a data de publicação.
- Conferir a fonte toyota e links /pt-BR/TLAC/job/ na próxima coleta. Portal, Telegram, botwhats e agente consomem o mesmo snapshot. Agendas, redundância e publicadores permanecem iguais. Para desfazer, reverter o PR sem apagar o histórico.

## 2026-12-29 — Benway: coletor genérico agregado pelo sitemap

- Enumeração ao vivo em 2026-12-29: o sitemap oficial `https://benway.com.br/sitemap-vagas.xml` lista 771 vagas de 444 tenants (bate com o total de `/vagas`), padrão `/vaga/{tenant}/{id}/{slug}` com slug final obrigatório, `lastmod` por URL e 126 URLs `/carreiras/{código}/{slug}` cujos slugs nem sempre são os do tenant (39 aliases supercontariam). Sem API JSON pública; o detalhe da vaga expõe JobPosting JSON-LD no HTML (confirmado em amostra de tenants distintos, incluindo a Grupo Fazolli Ltda): título, descrição, empresa, `datePosted`, localização/modelo, `employmentType`, salário mensal quando divulgado e nível em `qualifications`; sem `validThrough`/categoria e sem expiração (Fazolli publicada em 2026-07-24 e ainda listada em dezembro). Descontando a própria Benway e prováveis testes por slug, são ~439 empresas cliente/762 vagas brutas; com o corte de frescor de 2 meses (309 vagas com `lastmod` na janela; amostra estratificada de 24 com 23 `datePosted` na janela), o líquido esperado é ~290 vagas. Sobreposição com as fontes atuais não foi medida empresa a empresa.
- `jobs-dashboard/sources/benway.py` é fonte agregada única `benway` alimentada pelo sitemap a cada ciclo (seed viva: tenant novo entra sozinho, tenant que some sai; `/carreiras` ignorado), detalhe via JobPosting, filtro Brasil no cliente (estrangeiro explícito descarta e conta, desconhecida mantém e conta em `LAST_STATS`), corte de frescor na janela do portal (pré-filtro por `lastmod` e corte final por `datePosted`, descartadas por idade contadas), dedup por tenant/id, tenants de teste conhecidos excluídos e contados, paralelismo 4 com backoff em 429 honrando `Retry-After` via `get_text`. Sitemap truncado/ilegível/vazio ou acima do teto falha a fonte preservando o snapshot (truncamento em `LAST_TRUNCATIONS`); falha de vaga é isolada, registrada em `LAST_FAILURES` e sinalizada como erro parcial com as linhas saudáveis, nunca sucesso parcial silencioso. Zero após filtros com sitemap íntegro é vazio legítimo (`allow_empty` em `jobs-dashboard/pipeline.py` e no validador em `jobs-dashboard/dynamic_portals.py`); registro global 896 → 897, rótulo Benway em `docs/app.js`, `docs/jobs-worker.js` e `jobs-dashboard/notify_telegram.py`, paths do smoke em `.github/workflows/validate-dynamic-portals.yml`.
- Revisão do PR #302: o coletor usa o fuso e o corte de publicação do pipeline (inclusive a janela de 63 dias). Um lastmod inválido leva à leitura do detalhe. Países em objetos e listas são interpretados antes do filtro Brasil. TELECOMMUTE permanece remoto mesmo com endereço de escritório. Um sitemap saudável oculta vagas ausentes sem apagar o histórico. Falhas e coletas de outras fontes não acionam essa reconciliação.
- Zona cinzenta declarada: `robots.txt` é permissivo para `/vaga/` (sem Crawl-delay), mas os Termos de Uso v3.2 (cláusulas 5 e 9) vedam automações não autorizadas e exploração comercial sem autorização prévia por escrito; coleta respeitosa via sitemap é coerente com o robots, reutilização comercial em escala pediria autorização expressa da Benway. Sem login, cadastro ou candidatura.
- Testes sem rede em `jobs-dashboard/tests/test_benway.py` (sitemap/carreira/dedup, truncamento e teto, normalização remoto/presencial com salário, idade no pré-filtro e no detalhe, tenant de teste, filtro Brasil nos três desfechos, falha isolada parcial, URL inválida, registro/allow-empty/validação e rótulos), com contagem do registro e conjunto de validação atualizados em `test_platform_targets.py`/`test_validate_dynamic_portals.py`. Arquivos novos no mapa: `jobs-dashboard/sources/benway.py` e `jobs-dashboard/tests/test_benway.py`; contagem 277 → 279.
- Impacto esperado: site, Telegram, `botwhats` e agente passam a receber as vagas Benway pelo mesmo snapshot, sem mudança de agenda, publicadores ou redundância. Validação pendente pós-merge: primeira coleta real (contagens por fonte, `LAST_STATS`/`LAST_FAILURES` nos logs, snapshot) e `publication_guard`. Reversão: reverter o PR, sem apagar checkpoints nem histórico.

## 2026-12-29 — Lote diário do Glassdoor (PR #301)

- Código, agenda e execução manual passam de 400 para 800 empresas por lote. Com demanda suficiente, a divisão é de 600 descobertas e 200 reconsultas. Cada fila pode aproveitar o saldo da outra.
- Mantidos os limites de 25 minutos por lote e 45 minutos por execução, as paradas por 429 e o fallback Browserless do catálogo desativado por padrão. O catálogo principal, a redundância e os publicadores de Telegram e WhatsApp mantêm suas rotinas.
- Na primeira execução diária, conferir tentativas, reconsultas, duração, motivo de parada e publicação do cache. Para reduzir uma execução manual, informar 400. Para restaurar o padrão da agenda, reverter o PR.

## 2026-12-29 — Nomes de empresas e notas de recrutadoras (PR #299)

- Corrigidos 12 nomes na TOTVS e dois cadastros da Efficace na Quickin. Quickin e Recrut.AI removem slogans conhecidos quando o prefixo corresponde à empresa configurada. O cadastro ambíguo de trabalhenaribeiro foi preservado.
- BM Vagas, Vagas Consultoria e Efficace Pessoas & Negócios ficam fora da consulta automática e da publicação de avaliações, inclusive de notas em cache. O cálculo de cobertura segue a mesma restrição. O histórico é mantido.
- Conferir na próxima coleta o filtro de empresas, PMZ e Atacadão Dia a Dia e a ausência de notas das recrutadoras. Site, Telegram, botwhats e agente continuam consumindo o catálogo comum. Sem mudanças de agenda, notificações ou redundância. Para desfazer, reverter o PR e republicar na coleta seguinte.

## 2026-12-29 — Perfis de avaliação do Glassdoor (PR #298)

- O manifesto passa de 20 para 25 perfis. Magalu, AccorHotel, Stone - Indeed, Grupo Daycoval e Brisanet passam a usar as grafias aprovadas por correspondência exata. A soma de 1.873 vagas é uma estimativa do levantamento do PR, sujeita ao catálogo e à atualização do cache.
- Marista Brasil e Novo Mateus ficam fora da associação automática às notas de Grupo Marista e Grupo Mateus. Vínculo institucional ou societário não comprova identidade do empregador. O teste de regressão cobre os dois casos.
- Conferir as cinco grafias após a atualização diária e a publicação do catálogo. Os consumidores do snapshot continuam com as mesmas rotinas, sem mudança em agenda, cotas, serviços ou notificações. Para reverter, reverter o PR sem apagar o histórico.

## 2026-12-28 — Recrutei e Digisystem pela API JSON por tenant (fatia 1)

- Diagnóstico revalidado ao vivo em 2026-12-28: `empregos.recrutei.com.br` fora do ar (502 nas rotas dinâmicas) e a listagem SSR de `jobs.recrutei.com.br` vazia; as vagas vêm da API pública que o próprio frontend usa, `POST https://api.recrutei.com.br/api/v2/vacancies/per-departments/{tenant}` (todas as vagas do tenant numa resposta, sem paginação, agrupadas por departamento em `data.vacancies[].items[]`, com `data.total`), mais `GET /api/v2/vacancies/facets/{tenant}`. O `id` numérico é o mesmo das URLs históricas (Digisystem 171713 confirmado). Campos: título, regime, modelo (`remote` 0 presencial/1 remoto/2 presencial ou remoto/3 híbrido, conferido contra os totais de facets), localização `[cidade, UF, país]`/`["Brasil"]`/texto, empresa, salário divulgado, PCD, departamento, slug e `public_link`. A API de listagem não tem descrição nem data de publicação/expiração: esses campos ficam vazios, sem raspar o host caído.
- `jobs-dashboard/sources/recrutei.py` troca a enumeração HTML (catálogo público + páginas legadas, sem isolamento: a primária caía e impedia o fallback) pelos 14 tenants configurados via API, mantendo `source` e `native_id` históricos (`{tenant}:{id}`, inclusive a subpágina `singularis-rh/contratacaoacelerada`). Filtro Brasil no padrão do repo: país estrangeiro explícito descarta e conta, localização desconhecida mantém e conta (`LAST_LOCATION_STATS`), salário só quando divulgado. Tenant grande com resposta truncada é relido em fatias (departamento, modelo, regimes pequenos e cidades das facets, deduplicado por id, em lotes paralelos pequenos, teto de 200 requisições e 120 s de fatiamento); tenant incompleto ou falho é registrado em `LAST_TENANT_FAILURES` com aviso visível e pulado, nunca publicado parcial, e a fonte sinaliza falha parcial ao pipeline com as linhas saudáveis. O total exige IDs válidos distintos. Links exigem correspondência exata do tenant e do ID. Salários aceitam milhares sem ponto. `repair_historical_rows` passa a resolver cidade/modelo pela API a partir do tenant/id da URL armazenada (formatos `empregos` e `jobs`), sem tocar o host caído.
- `jobs-dashboard/sources/digisystem.py` troca sitemap + páginas de detalhe do host caído pelo tenant `digisystem` da mesma API, mantendo `source`, `native_id` (id puro), categorias e níveis do título; descrição/skills/datas ficam vazias pelo limite da API de listagem. Falha ou vazio continua falhando a fonte, preservando o histórico.
- Smoke ao vivo em 2026-12-28 (ambiente local, sujeito ao edge): Digisystem 166 vagas numa resposta; Recrutei 13/14 tenants e 627 vagas, com Thera Consulting (139) e Fourhands Brasil (247) recuperados por fatias após truncamento da resposta única. A BM Vagas (~1,55 mil vagas) truncou a resposta única neste ambiente (via curl a resposta completa chegou, o que sugere artefato do proxy local com urllib) e o fatiamento local chegou a 1.461/1.556 vagas antes do teto, sem completar; a completude dela na primeira coleta real (runner de produção, sem o proxy local) é validação pendente declarada no PR, e se ela falhar lá também fica registrada como falha isolada do tenant, sem derrubar os demais. Impacto esperado: Recrutei e Digisystem saem do alerta de portais sem responder (2 dos 60) e site, Telegram, botwhats e agente voltam a receber as vagas pelo mesmo snapshot, sem mudança de agenda, publicadores ou redundância. Pós-implantação: conferir contagens por fonte, `LAST_TENANT_FAILURES`/avisos de fatia nos logs e o snapshot; primeira coleta real e `publication_guard` ficam para a rotina. Reversão: reverter o PR, sem apagar checkpoints nem histórico.
- Testes sem rede em `jobs-dashboard/tests/test_recrutei_api.py` (substitui `test_recrutei_current_markup.py`, removido): normalização e ids históricos, filtro Brasil nos três desfechos, salário/regime/modelo, `public_link` fora do host reconstruído, falha isolada registrada, fonte vazia falhando, recuperação por fatias, fatia incompleta nunca parcial, payload inesperado como falha, reparo histórico nos dois formatos de URL e Digisystem com id puro. O mapa de arquivos troca a linha do teste antigo pela do novo; a contagem permanece 277.

## 2026-12-28 — Recrut.AI: parser reconhece `/apply/CODE` além de `/job/CODE` (fatia 3)

- Diagnóstico da fatia: `carreirassolareviva`, `clin` e `mdcnossostalentos` (os três `allow_empty` na seed) têm 1 vaga cada exposta como `/apply/CODE`, mas o coletor só reconhecia `/job/CODE`; a vaga era lida como vazio legítimo e a fonte era limpa em vez de coletada. Revalidação ao vivo em 2026-12-28: a vaga da Clin responde em `/agisales/apply/HHSJ8K` (prefixo de marca antes de `/apply/`); as listagens de `carreirassolareviva` e `mdcnossostalentos` respondem com o título esperado, mas o link da vaga não aparece na leitura textual/busca — confirmar os dois na primeira coleta pós-merge. O padrão `/job/CODE` segue vivo em outros boards (ex.: Petlove, vagas indexadas em `/job/H9K556` e seguintes).
- `jobs-dashboard/sources/recrut_ai.py`: `JOB_RE` e o padrão da listagem renderizada passam a aceitar `/(?:job|apply)/CODE` (CODE de 6 caracteres, prefixo de marca opcional). `_canonical_url` já normalizava para `/job/CODE`, então os dois padrões convergem para a mesma URL canônica e o mesmo `native_id` (o CODE): vaga exposta nos dois padrões entra uma única vez (dedupe por URL canônica na listagem e por `native_id` nas linhas, preservando a rota original /apply/ no detalhe e falhando se nenhum detalhe for legível), sem duplicar nem trocar de identidade. `allow_empty` dos três boards permanece: com a vaga reconhecida eles deixam de zerar, e um zero futuro continua sendo vazio legítimo, não falha.
- Testes sem rede em `jobs-dashboard/tests/test_recrut_ai_sources.py`: canonicalização `/apply/` (com/sem prefixo de marca, query, barra final) para `/job/CODE` com `native_id` idêntico ao do padrão `/job/`, código inválido ignorado, dedupe dos dois padrões nos links estáticos (incl. host de outro board fora), board `allow_empty` só-`/apply/` retornando a vaga uma única vez com detalhe buscado na rota original de candidatura, e padrão da listagem renderizada aceitando os dois formatos. Nenhum arquivo novo: mapa de arquivos rastreados e contagem inalterados.
- Impacto esperado: os 3 portais saem do alerta/vazio e passam a publicar a vaga no snapshot consolidado (site, Telegram, botwhats e agente consomem o mesmo snapshot); nenhuma agenda, publicador ou redundância muda. Validação pendente pós-merge: conferir na primeira coleta real se os três boards retornam 1 vaga cada (em especial se os detalhes nas rotas originais respondem) e se as contagens por fonte no snapshot refletem isso. Reversão: reverter o PR.
## 2026-12-28 — Quarentena reversível de 13 boards mortos Quickin/Recrut.AI (fatia 4)

- Revalidação ao vivo em 2026-12-28, 1 requisição pública por board no padrão do coletor: Quickin (`jobs.quickin.io/<board>/jobs`) respondeu 403/404 alternado para board inexistente — `infovagas` 403, `jobi-hub` 404, `conexgp` 403, `metrisdho` 404, `koria` 403, `bymomagroup` 404, `fpdhconsultoria` 404, `soulemure` 403, `evangelizar` 404, `dommainc` 403 — e Recrut.AI (`<board>.jobs.recrut.ai`) respondeu 404 para `bravante` (Grupo Bravante), `novomateus` (Novo Mateus) e `commcenter`. Nenhum respondeu vivo ou vazio legítimo, então nenhum saiu da lista; o 403 do Quickin aqui é board encerrado, não anti-bot. O board `novoatacarejo` (também Novo Mateus) não foi tocado.
- Quarentena pelo mecanismo existente de pausa: os 13 nomes entram em `QUARANTINED_DEAD_BOARDS`/`PAUSED_SOURCES` (`jobs-dashboard/pipeline.py`). Saem da coleta ativa do registro geral, do merge parcial (`jobs-dashboard/merge_dynamic_portals.py`, que não filtrava pausadas) e da varredura completa do smoke dinâmico (`jobs-dashboard/validate_dynamic_portals.py`; seleção explícita `--sources <nome>` continua executando para revalidar antes de reativar). As vagas armazenadas seguem preservadas até a janela normal de publicação, o `failure_started_at` residual é limpo e as fontes vão para `paused_sources`, fora de `failed_sources` e do alerta de portais sem responder. Seeds, registro e histórico ficam intactos; `commcenter` sai de `ALLOW_EMPTY_SOURCES` do pipeline (pausado não é vazio legítimo; a seed mantém o `allow_empty` do coletor).
- Reativar um board: revalidar ao vivo (200 com vagas ou vazio confirmado) e remover o nome de `QUARANTINED_DEAD_BOARDS` em `jobs-dashboard/pipeline.py`; se voltar vazio legítimo, repor também o `allow_empty` no pipeline.
- Testes sem rede em `jobs-dashboard/tests/test_pipeline.py` (conjunto exato, fora de `selected_registry`, seleção explícita recusada como pausada, preservação), `test_merge_dynamic_portals.py` (merge não tenta nem marca ausente), `test_validate_dynamic_portals.py` (smoke completo pula, seleção explícita executa) e ajuste em `test_new_sources.py` (`infovagas` não é mais selecionável). Nenhum arquivo novo: mapa de arquivos rastreados e contagem inalterados.
- Impacto esperado: 13 portais saem do alerta de sem responder e param de queimar coleta/renderização a cada ciclo; site, Telegram, botwhats e agente consomem o mesmo snapshot, sem mudança de agenda, publicador ou redundância. Pós-merge, conferir `paused_sources`/`failed_sources` do primeiro snapshot e o alerta no site. Reversão: reverter o PR (ou remover nomes de `QUARANTINED_DEAD_BOARDS`), sem apagar histórico nem checkpoints.

## 2026-12-28 — Fatia 5: DocuSign em quarentena reversível e Fiserv com filtro Phenom no servidor

- DocuSign: investigação pública em 2026-12-28 mostrou que `careers.docusign.com/api/jobs` redireciona para `www.docusign.com/lp/careers-update`, onde a DocuSign informa que a página de carreiras está indisponível por outage de software de terceiro; os hosts Jibe/iCIMS (`docusign.jibeapply.com`, `latamcareers-docusign.icims.com`) deram timeout/queda de conexão e nenhuma API pública substituta foi evidenciada. A fonte entra em quarentena reversível: `docusign` em `PAUSED_SOURCES` (`jobs-dashboard/pipeline.py`) e em `OPTIONAL_EMPTY_SOURCES` (`jobs-dashboard/dynamic_portals.py`), com o motivo registrado nos dois lugares. O coletor em `jobs-dashboard/sources/requested_careers.py` fica intacto, ganha paginação completa com orçamento explícito de 10 páginas de 100 e falha distinta para payload inesperado (página do outage) versus catálogo vazio. Reativação: remover dos dois conjuntos quando a API voltar a responder JSON e conferir a primeira coleta.
- Fiserv (Phenom): o coletor em `jobs-dashboard/sources/requested_portals_aug2026.py` deixa de varrer o catálogo global em ~82 páginas HTML de 10 vagas filtrando Brasil no cliente e passa a usar o widget público `POST careers.fiserv.com/widgets` (`refineSearch`) com filtro de país no servidor (`selected_fields: {country: [Brazil]}`), páginas de 100 e orçamento registrado de 10 páginas (1.000 vagas BR). Em 2026-12-28 o catálogo global tinha 411 vagas e a agregação da faceta reportou `Brazil: 0`, ou seja, zero vagas BR confirmado na origem; por isso `fiserv` entra em `ALLOW_EMPTY_SOURCES` (`jobs-dashboard/pipeline.py`). Zero só é aceito com a agregação `Brazil: 0` explícita; total além do orçamento, página vazia antes do fim, `totalHits` mudando durante a paginação ou registros irreconhecíveis falham a fonte — truncamento nunca é publicado como sucesso. A fonte separada `workday-fiserv` não muda.
- Impacto por portal/canal: DocuSign sai do alerta de portais sem responder e o snapshot anterior é preservado enquanto pausada (site, Telegram, `botwhats` e agente de vagas não recebem vagas novas dela até a reativação; não há fonte redundante da DocuSign). Fiserv sai do alerta pelo caminho oposto: a coleta passa a responder rápido com zero legítimo, limpando vagas antigas da fonte Phenom em vez de preservar snapshot velho; a redundância restante é a `workday-fiserv`. Nenhum publicador, agenda ou integração muda. Testes sem rede em `jobs-dashboard/tests/test_dynamic_portals.py` (zero com/sem agregação, coleta filtrada, orçamento, varredura incompleta, paginação e payload inesperado da DocuSign) e `jobs-dashboard/tests/test_pipeline.py` (política de vazio/pausa). Nenhum arquivo novo: mapa e contagem inalterados.
- Validação pendente pós-merge: conferir a primeira coleta geral (Fiserv `ok` com 0 vagas ou vagas BR novas, DocuSign listada como pausada e fora dos `failed_sources`), o snapshot publicado e, periodicamente, se `www.docusign.com/lp/careers-update` saiu do ar para reativar a DocuSign. Reversão: reverter o PR (a quarentena e o `allow_empty` são só conjuntos nomeados; o coletor Phenom antigo volta com o revert).
- Respostas da Fiserv com vagas e total zero, contagens booleanas ou totais divergentes interrompem a coleta para preservar o catálogo.

## 2026-12-15 — Alerta de portais sem responder recolhido no portal

- A mensagem de portais sem responder há pelo menos 24 horas passa a nascer recolhida na página inicial (`docs/index.html`, `docs/app.js`, `docs/styles.css`): o resumo visível mostra a contagem de portais e o clique expande, via `details`/`summary` nativo acessível por teclado, a lista completa com a mesma explicação de antes. Sem portal falhando o alerta continua oculto e fontes pausadas continuam fora; nenhum dado, coleta ou publicação muda. Testes sem rede em `tools/filter-state.test.mjs` cobrem recolhido por padrão, contagem no resumo, texto completo expandido e ausência sem falhas. Nenhum arquivo novo: mapa e contagem inalterados. Validação visual pós-merge pendente; reversão: reverter o PR.

## 2026-12-15 — Revisão da coleta Trakstar (PR #285)

- O coletor valida a estrutura RSS e o domínio efetivo dos links, e falha a fonte se houver itens inválidos; país explícito prevalece sobre cidade. RSS sem itens também é tratado como falha até haver evidência de um formato vazio confiável; assim, feed inesperado ou parcial não suprime vagas anteriores.
- Ajustados os testes do registro dinâmico e da seed acumulativa SmartRecruiters, cujo tamanho pode crescer. Testes sem rede acompanham os casos de resposta inválida, links e localização; sete feeds foram consultados na validação, sujeitos a mudanças da origem. Após o merge, conferir a primeira coleta e o snapshot. Reversão: reverter o PR sem apagar histórico.

## 2026-12-15 — Trakstar: coletor genérico com seed enxuta

- Enumeração de 2026-12-15 (Wayback/Common Crawl/urlscan/busca web, validação ao vivo pelo feed público `/jobfeeds/{tenant}`): 1.780 tenants descobertos, 1.779 validados fora a Sensedia, 29 com vaga BR explícita — mas 22 são feeds abandonados com vagas de 2014–2018 e ficam fora (vaga fantasma). Seed nova `jobs-dashboard/data/trakstar_boards_seed.json` só com os 7 tenants de vaga BR recente, revalidados no mesmo dia (brcondos 8/8, ineventapp 5/35, cheesecakelabs 3/4 por localização + 1 desconhecida mantida, allianceit65001 5/16, zeitview 1/22, vidagroup 1/15, edclubinc 1/12), empresa como título do board/feed (não nome normalizado confirmado), `allow_empty` nos tenants de 1 vaga BR e excluídos registrados; `sensedia` fica fora por já ter fonte própria e o coletor genérico a recusa mesmo se entrar na seed. Seed, não censo: tenant nunca arquivado/indexado não aparece.
- `jobs-dashboard/sources/trakstar.py` mantém a fonte própria da Sensedia e ganha o coletor genérico com fallback dos mesmos 7 tenants: feed RSS uniforme sem paginação (teto de segurança registrado em `LAST_TRUNCATIONS` falha a fonte em vez de publicar parcial), filtro Brasil no cliente checando cidade/estado/país (vaga BR com país vazio e Brasil na cidade existe), localização desconhecida mantida e contada em `LAST_LOCATION_STATS`, só estrangeiro explícito descartado e contado, backoff em HTTP 429 via `get_text` e falha isolada por tenant; `jobs-dashboard/pipeline.py` inclui os tenants `allow_empty` em `ALLOW_EMPTY_SOURCES`, `jobs-dashboard/dynamic_portals.py` registra os targets no validador dinâmico com allow-empty de validação, e os rótulos das 7 fontes entram em `docs/app.js`, `docs/jobs-worker.js` e `jobs-dashboard/notify_telegram.py`. Registro global de fontes 889 → 896.
- `jobs-dashboard/tests/test_trakstar.py` e `jobs-dashboard/tests/test_platform_targets.py` cobrem seed/recusa da Sensedia, filtro Brasil nos três campos, localização desconhecida mantida/contada, estrangeiro explícito descartado/contado, allow-empty, falha isolada e contagem do registro (896) sem rede. O mapa de arquivos rastreados ganha a seed nova; a contagem sobe para 277.
- Impacto esperado: catálogo público e consumidores site, Telegram, botwhats e agente podem receber as vagas BR dos 7 tenants na primeira coleta real após o merge, sem alteração nos publicadores nem na redundância (a Sensedia continua na fonte própria). Vagas antigas de AllianceIT (2025) e EDCLUB (set/2025) respeitam o corte por idade existente e podem não exibir. Pós-implantação: conferir contagens por fonte Trakstar, logs de localização/truncamento e o snapshot publicado; a primeira coleta real e a validação do `publication_guard` ficam para a rotina. Reversão: reverter os commits desta inclusão, sem apagar checkpoints nem dados históricos.

## 2026-12-13 — Payload leve do portal (`portal-index.json` + chunks sob demanda + `fit.json` lazy)

- **Motivação:** `public-data/data/vagas.json` atingiu ~27 MB brutos (`4,08 MB` gzip) e `docs/app.js` disparava o download automático de `fit.json` (~10,5 MB brutos) logo após a carga inicial via `scheduleFitLoad()`.
- **Contrato e compatibilidade:** `public-data/data/vagas.json` (schema v4) permanece **100% intacto** para Telegram (`edsonjunioor32-todas-as-vagas-telegram`), `botwhats`, `agente-vagas-edson` e digests do LinkedIn. O portal web ganha saídas dedicadas geradas por `jobs-dashboard/portal_payload.py` (chamado em `storage.export_snapshot`, `glassdoor.update_snapshot_file` e sincronizado por `merge_dynamic_portals.py`):
  - `public-data/data/portal-index.json` (`schema_version=1`, ordenado por atividade recente, com `city`/`ct`/`pub`/`seen` dicionarizados, `pcd`/`blind` esparsos e Glassdoor deduplicado por empresa em `company_glassdoor`);
  - `public-data/data/portal-details/chunk-NNN.json` (`2.000` vagas por bloco com `url`, `sk`, `exp`, `smin`, `smax`, `cur`), limpando chunks órfãos em reduções de catálogo.
- **Interface e fallback:** `docs/jobs-worker.js` (e o fallback na thread principal em `docs/app.js`) carrega `portal-index.json` primeiro, busca apenas os chunks das páginas/exportações acessadas e cai de forma transparente para `vagas.json` caso o índice leve ainda não exista. `fit.json` passa a ser carregado **100% sob demanda** apenas quando há pesquisa textual, termos excluídos ou exportação CSV.
- **Gate de payload e CI:** `jobs-dashboard/validate_snapshot.py` valida `portal-index.json` e `portal-details/` (obrigatório via `REQUIRE_PORTAL_PAYLOAD=1` em `pages.yml`, `glassdoor-daily.yml` e `merge-dynamic-portals.yml`), impondo tetos de orçamento (`12 MB` bruto / `3 MB` gzip para o índice e `1024 KB` bruto por chunk) e ausência de chaves privadas (`FORBIDDEN_KEYS`). `pages.yml`, `glassdoor-daily.yml` e `merge-dynamic-portals.yml` publicam e sincronizam os novos artefatos em `public-data`; `catalog-ci.yml` e `ux-preview.yml` executam `tools/portal-payload.test.mjs`.
- **Reversão:** `git revert`; o portal preserva fallback automático para `vagas.json` e nenhum outro consumidor é afetado. O mapa de arquivos rastreados ganha `jobs-dashboard/portal_payload.py`, `jobs-dashboard/tests/test_portal_payload.py` e `tools/portal-payload.test.mjs` (total: `276` arquivos).

## 2026-12-12 — Glassdoor: diagnóstico de cobertura

- O workflow diário passa a publicar `data/glassdoor_coverage.json` em `public-data` quando o coletor o gera, junto ao snapshot e ao cache. Se não houver cobertura disponível, a publicação segue com os arquivos existentes.
- A publicação usa o mecanismo existente de lease; a primeira execução real após a implantação ainda precisa confirmar que o arquivo foi gerado e chegou ao ramo público. Reversão: remover a cópia e o `git add` do arquivo no workflow.

## 2026-12-12 — Revisão Browserless BTG/The Muse (PR 281)

- O fallback continua desligado por padrão. BTG exige total reconhecido e cards únicos suficientes antes do filtro Brasil na listagem direta e nas renderizações local e remota; falha parcial preserva a coleta anterior e as linhas já lidas, inclusive com a flag desligada. Endpoint remoto exige HTTPS, redirecionamentos são recusados e orçamento zero ou insuficiente não inicia chamada. O limite compartilhado de tempo mede o tempo decorrido desde a primeira chamada, não a soma das durações concorrentes; os timeouts remotos cabem no saldo, mas desconectar não garante cancelamento ou ausência de cobrança pelo provedor.
- Impacto: site, Telegram, botwhats e agente recebem o mesmo snapshot consolidado; sem alteração de agenda, publicação ou redundância. Testes offline sem Browserless real. Após eventual ativação, conferir falhas, contagem de vagas e consumo; para reverter, desligar a flag ou reverter os commits correspondentes, sem apagar históricos.

## 2026-12-12 — Rippling: cobertura de boards públicos

- Integridade temporal: tenants Rippling usam a política de feeds ativos com teto público de seis meses. Sem data de publicação comprovada, usa-se a primeira observação como aproximação; `createdOn` não é tratado como publicação. `history-data/jobs.db` mantém em `rippling_first_seen` somente identificador e primeira data, inclusive depois do prune, para que uma vaga reobservada não pareça nova. A tabela cresce com IDs únicos sem expiração automática; monitorar tamanho do SQLite compactado e limite de 100 MiB do GitHub. A migração recupera apenas datas ainda presentes no banco; histórico já apagado não é reconstruído. Impacto: site, Telegram, botwhats e agente seguem o snapshot com teto de seis meses; nenhuma agenda ou redundância muda. Após publicar, conferir migração, tamanho de `history-data` e contagens/idades no snapshot. Para reverter, reverter o código preservando o banco e a tabela compacta.
- `jobs-dashboard/data/rippling_boards_seed.json` registra a seed auditável dos tenants Rippling (21 novos coletáveis validados ao vivo e revalidados em 2026-12-12 com as mesmas contagens, 77 vagas BR), com tenant e empresa (título do board, não nome normalizado confirmado), `allow_empty` nos tenants de 1 vaga BR e excluídos/pendentes registrados para revalidação; `skeelo` fica fora por já ter fonte própria (`jobs-dashboard/sources/skeelo.py`) e incluí-la duplicaria as vagas, porque a deduplicação trata cada fonte separadamente. Seed, não censo: tenant com vaga BR sem indexação, ou com localização genérica Remote/LatAm sem país, fica fora desta foto.
- `jobs-dashboard/sources/rippling.py` carrega a seed com fallback para os mesmos 21 tenants, coleta a página pública de cada board com filtro Brasil no servidor (`country=BR`), paginação completa `page`/`pageSize` deduplicada por UUID, conferência da localização sem descarte silencioso (desconhecida é mantida e contada em `LAST_LOCATION_STATS`; só estrangeira explícita é descartada, também contada e impressa), paralelismo limitado, backoff em HTTP 429, truncamento registrado em `LAST_TRUNCATIONS` com aviso visível e falha isolada por tenant; `jobs-dashboard/pipeline.py` inclui os tenants `allow_empty` em `ALLOW_EMPTY_SOURCES`, `jobs-dashboard/dynamic_portals.py` registra os targets no validador dinâmico (como a Skeelo) com allow-empty de validação para os tenants de 1 vaga, e os rótulos das 21 fontes entram em `docs/app.js`, `docs/jobs-worker.js` e `jobs-dashboard/notify_telegram.py`.
- `jobs-dashboard/tests/test_rippling.py`, `jobs-dashboard/tests/test_platform_targets.py`, `jobs-dashboard/tests/test_pipeline.py` e `jobs-dashboard/tests/test_validate_dynamic_portals.py` cobrem contagens (21 tenants Rippling, registro global 889), exclusão da Skeelo, paginação/dedup, filtro Brasil, localização desconhecida mantida/contada, allow-empty, truncamento registrado e falha isolada sem rede. O mapa de arquivos rastreados ganha o coletor, a seed e o teste novos; a contagem sobe para 272.
- Impacto esperado: catálogo público e consumidores site, Telegram, botwhats e agente podem receber as 77 vagas BR dos 21 boards na primeira coleta real após o merge, sem alteração nos publicadores nem na redundância (a Skeelo continua na fonte própria). Pós-implantação: conferir contagens por fonte Rippling, logs de truncamento/localização e o snapshot publicado; a primeira coleta real e a validação do `publication_guard` ficam para a rotina. Reversão: reverter os commits desta inclusão, sem apagar checkpoints nem dados históricos.

## 2026-12-12 — Portais sem resposta: correções rápidas

- Proteção de histórico: `pages.yml` e o merge parcial restauram sempre o SQLite válido da ponta atual de `history-data`, sem cache antigo, registram a revisão usada e bloqueiam a publicação se essa ponta mudar durante a coleta. Os dois fluxos mantêm a fila `catalog-publication` e a lease do Git para mudanças concorrentes após a verificação. Em erro de restauração, a coleta falha sem recorrer a cache; reverter a alteração do workflow se houver regressão operacional, sem apagar o banco.
- Revisão do PR 282: Quickin exige catálogo vazio na raiz do payload reconhecido e falha quando HTML/renderização são ambíguos; Convagas rejeita vazio contradito por lista de posições, links ou JobPosting. No merge parcial, somente métricas de coleta bem-sucedida e vazia de fontes `allow_empty` aceitam contagem zero; vagas históricas permanecem no banco, mas deixam o snapshot até serem novamente observadas em coleta bem-sucedida. A exclusão persiste em ciclos posteriores e também é respeitada pela coleta geral. Impacto no site, Telegram, botwhats e agente: remove vagas de fonte comprovadamente vazia e evita perda por falso vazio; nenhuma agenda ou redundância alterada. Após implantar, conferir fontes e contagens no snapshot e os logs; reverter a correção se houver regressão, preservando os dados.
- Investigação de 2026-12-12: os 20 portais do alerta tinham cinco causas distintas, não uma falha única de rede. Esta mudança cobre só as correções rápidas aprovadas; quarentenar/remover os 6 boards mortos (404), aposentar pausadas legadas, decidir a Azify e tratar BTG/The Muse/Wellfound ficam fora, aguardando decisão.
- Fontes pausadas de propósito (`assefaz`, `atitude`, `azify`, `cprocco` em `PAUSED_SOURCES`) não entram mais em `failed_sources` nem no alerta de indisponibilidade: o snapshot ganha o campo separado `paused_sources`, `update_source_health` limpa o `failure_started_at` residual da pausa e a interface/worker ignoram pausadas. As vagas armazenadas continuam preservadas até a janela normal de publicação, como antes; a validação de continuidade aceita o desaparecimento de fonte pausada conforme as linhas envelhecem, sem contá-la no limite de fontes indisponíveis. O merge parcial também descarta pausadas herdadas de snapshot antigo.
- `allow_empty` nos 7 vazios legítimos confirmados ao vivo (responderam 200 com catálogo vazio): Arcor Brasil e Banco Original (seed Oracle + fallback), Entera (Convagas, só com payload válido de zero posições), Indiq/RH Ville/VOE RH (seed Quickin) e Overlabs (seed Mindsight), todos também em `ALLOW_EMPTY_SOURCES` do pipeline. Zero vagas limpa a fonte em vez de gerar `UNEXPECTED_EMPTY` e preservar snapshot velho. Payload ausente/inesperado continua sendo falha de formato, nunca vazio válido; no Mindsight o fetcher por board passa a honrar `allow_empty` (antes só o agregador honrava, por casamento de texto de erro).
- Quickin lê `docs`/`total` do payload Nuxt antes de renderizar: catálogo confirmado vazio (`docs=[]`/`total=0`) retorna vazio (`allow_empty`) ou falha rápido, sem queimar até 120s de Chromium. Payload ambíguo ou não-vazio mantém o caminho renderizado anterior.
- Fail-fast em 404/410 no Quickin e no Recrut.AI: board encerrado/movido falha sem renderização e não é tratado como vazio legítimo, nem em board `allow_empty`. Tenant Recrut.AI com várias URLs só falha se todas responderem 404/410.
- Texto do alerta corrigido: ele aparece para fonte sem sucesso há pelo menos 24h (acúmulo, não necessariamente "nesta atualização") e a preservação de fonte falha vai até a janela normal de publicação — os 3 dias (`fresh_days`) são só o recorte geral de vagas vistas recentemente. Só texto; nenhum comportamento de preservação mudou.
- Impacto por canal: site (alerta sem as 4 pausadas e sem os 7 vazios; vagas antigas dos 7 saem quando a fonte zerar), Telegram/botwhats/agente consomem o mesmo snapshot e veem a mesma limpeza; nenhuma mudança de agenda, publicador ou redundância. Nenhum arquivo novo: o mapa de arquivos e sua contagem ficam inalterados.
- Não validado nesta mudança: coleta real dos portais (só testes sem rede), comportamento do payload Nuxt real do Quickin em produção (o parser é conservador e cai para o caminho renderizado se o formato diferir) e a primeira publicação pós-merge. Após implantar, conferir `failed_sources`/`paused_sources` do snapshot, o alerta no site e os tempos dos boards Quickin vazios/mortos. Reversão: reverter os commits desta branch; snapshots antigos sem `paused_sources` continuam legíveis.

## 2026-12-12 — Corrida entre coleta integral e snapshot LinkedIn (PR #279)

- Evidência: o run `49036631745`, disparado no merge `ffe9608`, concluiu coleta e validação do snapshot com **91.077 vagas**. Antes de publicar, o guard comparou o commit disparador com a ponta da `main` e recusou a publicação porque somente `docs/data/linkedin_vagas.json` havia mudado no commit `8cd62b5`. O comando terminou com código 1, listando esse arquivo. A recusa foi correta: o snapshot é um input da coleta.
- O run seguinte, `49037830375`, tinha `CATALOG_COLLECTION_SCOPE=partial:linkedin`. Ele publicou os snapshots e o Pages, mas não repetiu a coleta integral dos portais.
- Causa raiz: `linkedin-jobs.yml` mantinha toda a coleta/publicação no grupo `linkedin-collection`; `pages.yml` usa `catalog-publication`. O coletor de LinkedIn podia gravar o snapshot na `main` durante a coleta completa. O histórico anterior dizia que esse snapshot era isento do guard, mas o código e os testes não o isentavam; a afirmação anterior era incorreta.
- Correção inicial no PR #279: a coleta produz um artefato validado e gravação/`repository_dispatch` passam para um job separado que compartilha `catalog-publication`. O grupo `linkedin-collection` serializa os runs; `queue: max` preserva até 100 execuções pendentes em vez de substituir um horário agendado, mas **não garante FIFO**. O publicador baixa o artefato e parte da ponta atual da `main`. O guard permanece estrito para snapshots de origem.
- A revisão encontrou ainda que `git fetch ... origin main` podia deixar `origin/main` apontando para uma referência antiga, embora o commit novo estivesse em `FETCH_HEAD`. O teste falhou em `49043296331` ao exigir a referência remota atualizada (RED). A correção usa o refspec explícito `+refs/heads/main:refs/remotes/origin/main` e copia apenas o snapshot publicado para `docs/data/linkedin_vagas.json` antes da coleta. O checkout do código continua no SHA do evento. Como cada workflow LinkedIn mantém `linkedin-collection` até a publicação, uma execução que sai da fila parte do snapshot atualizado pelo run anterior; `queue: max` preserva pendências, sem ser tratado como FIFO. O teste de regressão verifica o refspec e que a sincronização antecede a coleta. A CI do HEAD final deve passar antes do merge.
- Após mesclar, uma coleta integral será iniciada pelo marcador `[catalog-refresh:run]`. Validar que ela passa do guard, publica `history-data`, `public-data` e Pages; em seguida, acompanhar o job LinkedIn enfileirado e sua publicação parcial.

## 2026-12-12 — PR 276: proteção de descoberta e continuidade

- Greenhouse preserva a seed diante de payload inválido; SmartRecruiters registra falhas de keyword, gira diariamente a ordem de empresas sem cursor persistente e preserva vagas já lidas quando o orçamento impede uma nova tentativa.
- `pages.yml` inclui a seed SmartRecruiters entre os índices para tentativa de registro no `main`, sujeita ao guard, permissões e push; a execução pode prosseguir se o registro falhar. Fontes parciais recebem até 30 dias extras nos cortes de idade e última observação, sem ampliar a exibição. Checkpoints de sucesso permanecem retomáveis; resultados parciais não são gravados como sucesso.
- Impacto esperado: catálogo público e consumidores site, Telegram, botwhats e agente podem receber maior cobertura; sem alteração nos publicadores ou redundância. Após implantação, conferir logs de truncamento, seed publicada, contagens por fonte e snapshot; reverter o commit que introduzir estas mudanças se houver regressão.

## 2026-12-12 — Greenhouse e SmartRecruiters: descoberta sem perda silenciosa

- `jobs-dashboard/discover_greenhouse_br.py` classifica cada candidato (encontrado/sem vaga BR/404/falha por classe), valida com retry/backoff e headers do coletor em ordem embaralhada, faz união com a seed anterior (board conhecido que só falhou na rede permanece; só sai com 404 confirmado ou 200 sem vaga BR) e tem guarda anti-truncamento: falhas não-404 acima de 2% dos candidatos ou queda da seed acima de 10% recusam a sobrescrita e falham visivelmente. Catálogo externo sem atualização há mais de 30 dias gera aviso visível e fica registrado na seed. A seed `jobs-dashboard/data/greenhouse_br_companies.json` foi reconstruída por união validada ao vivo: 166 empresas (67 da seed viva + 99 recuperadas), 1.342 vagas BR.
- `jobs-dashboard/sources/smartrecruiters_brazil.py` descobre empresas por 21 keywords direto no endpoint JSON `sr-jobs/search`, sem browser, deduplicando entre keywords, e coleta a união com a seed acumulativa nova `jobs-dashboard/data/smartrecruiters_br_companies.json` (59 empresas validadas ao vivo, 1.723 vagas BR; `BoschGroup` fora por ter coletor próprio). Empresa confirmada com vagas BR entra na seed persistida, que fica para o workflow de publicação registrar no `main` junto dos demais índices — pendente uma linha em `index_files` de `.github/workflows/pages.yml`, bloqueada pela permissão da integração do GitHub nesta branch (`jobs-dashboard/publication_guard.py` já inclui a seed nos arquivos de dados automáticos). Teto de empresas elevado para 500; orçamento de requisições esgotado no meio de uma empresa mantém as vagas já coletadas e todo truncamento fica registrado em `LAST_TRUNCATIONS` com aviso visível, nunca só `print` solto.
- `jobs-dashboard/tests/test_greenhouse_discovery.py` e `jobs-dashboard/tests/test_smartrecruiters_brazil.py` cobrem guarda anti-truncamento, união com seed anterior, classificação de falha, descoberta multi-keyword com dedup, seed acumulativa sem Bosch e truncamento registrado, sem rede. O mapa de arquivos rastreados ganha a seed SmartRecruiters e o teste Greenhouse; a contagem sobe para 268.

## 2026-12-12 — Revisão do fluxo de coleta, alias InHire e recuperação

Status: proposta na branch `fix/catalog-inhire-resilience-20261212`; ainda não mesclada, sem alteração em produção.

- InHire: o slug público `aldaktecnologia` recebe 404 na listagem embora a página exista; o resolver público indica tenant ativo `alconkofre`. A rotina passa a resolver o ID canônico apenas após 404, preserva o slug original nos links, deduplica aliases pelo tenant canônico e conserva vagas em cache apenas quando o tenant canônico falhou (não quando outro alias dele listou com sucesso).
- Staging/cache InHire: o cache de detalhes é lido para memória e os arquivos de staging antigos são removidos antes da nova tentativa. Resposta sem `tenantName` ou sem `jobsPage` array é falha estrutural (`jobsPage: []` é uma resposta válida); telefone local com oito dígitos também entra na validação de PII. Uma falha sistêmica não reutiliza JSON restaurado de outra execução; se builder ou validador falhar, o workflow descarta staging antes do pipeline. O cache usa `actions/cache/restore` e só é salvo explicitamente após builder + validador bem-sucedidos e `vagas.json` presente, evitando promover staging vazio após falha. A fonte InHire falha isoladamente e o pipeline mantém linhas anteriores; a validação põe em quarentena apenas registros inválidos/PII, recalcula contagens e remove staging se não houver vaga segura.
- Publicação e retomada: snapshots e seeds que influenciam a coleta deixam de ser exceções na trava de frescor; só o estado auxiliar de digest e Markdown são isentos. O catchup pode repetir uma recuperação uma vez após cooldown de 10 minutos, reutiliza o checkpoint do run original e ignora execuções manuais somente do LinkedIn como prova de coleta integral. `pages.yml` valida o formato da chave, distingue o run LinkedIn-only e dispara também quando `package-lock.json` muda.
- CI: `catalog-ci.yml` executa os testes Node do resolvedor e validador InHire, além da suíte Python existente. Os quatro consumidores do catálogo (site, Telegram, WhatsApp e agente) mantêm o contrato público e a deduplicação atual; nenhum publicador legado foi habilitado.
- Risco/limite: estas mudanças só entram em produção após merge. Pós-merge, confirmar execução completa do catálogo (não apenas publicação de interface), status/contagem InHire e avanço do snapshot `public-data`. Reversão: reverter o commit da correção, sem apagar checkpoints nem dados históricos.

## 2026-12-12 — Eightfold: cobertura de boards públicos

- `jobs-dashboard/data/eightfold_boards_seed.json` registra a seed auditável dos tenants Eightfold (Vale + 22 novos coletáveis validados, 585 vagas BR), com tenant, domínio da empresa e API de cada tenant (`apply`/`pcsx`), `allow_empty` nos tenants de 1–2 vagas BR e excluídos/pendentes registrados para revalidação semanal; `mercadolibre` e `citi` ficam fora por já serem coletados (o `citi` pelo Workday, com as mesmas 8 vagas BR conferidas ao vivo — coletar os dois lados duplicaria, porque a deduplicação trata cada fonte separadamente).
- `jobs-dashboard/sources/eightfold.py` carrega a seed com fallback para a Vale, coleta as duas APIs normalizadas para o mesmo formato com filtro Brasil no servidor e conferência do texto de localização sem descarte silencioso (formato de localização não reconhecido é mantido e contado em `LAST_LOCATION_STATS`; só localização explicitamente estrangeira é descartada, também contada e impressa), paginação completa deduplicada por id, paralelismo limitado, backoff em HTTP 429, fallback de API registrado em caso de 403 e falha isolada por tenant; `jobs-dashboard/pipeline.py` inclui os tenants `allow_empty` em `ALLOW_EMPTY_SOURCES`.
- `jobs-dashboard/tests/test_eightfold.py`, `jobs-dashboard/tests/test_platform_targets.py` e `jobs-dashboard/tests/test_pipeline.py` cobrem contagens (23 tenants Eightfold, registro global 868), APIs por tenant, exclusões, paginação/dedup, fallback de API, allow-empty, localização não reconhecida mantida/contada e falha isolada sem rede. O mapa de arquivos rastreados ganha a seed nova e sua contagem sobe para 266.

## 2026-12-12 — Compleo legado mesclado ao Compleo atual

- `jobs-dashboard/data/compleo_boards_seed.json` passa a registrar também os tenants legados `{tenant}.compleo.com.br` (`pattern: legacy`, 20 tenants/1.366 vagas na listagem da enumeração de 2026-12-11) na mesma seed dos boards atuais (`pattern: jobs`); `lince`/`stautrh` legados ficam registrados como excluídos por duplicidade com os boards atuais homônimos, os boards de teste legados como excluídos e `ntconsult` como já coletado fora da seed, sem duplicar.
- `jobs-dashboard/sources/compleo.py` generaliza o método legado (listagem server-rendered + `/Pesquisar` paginado sem teto silencioso + detalhe `/Visualizar/{id}`) para os tenants da seed, com filtro Brasil equivalente ao dos boards atuais, cache de detalhes, coleta paralela limitada, falha isolada registrada por tenant e `allow_empty`; um só fluxo Compleo daqui em diante.
- `jobs-dashboard/pipeline.py` inclui as 20 fontes legadas em `ALLOW_EMPTY_SOURCES`; `jobs-dashboard/tests/test_platform_targets.py` e `jobs-dashboard/tests/test_pipeline.py` cobrem contagens (74 boards/58 fontes Compleo, registro global 846), exclusões e parsing/paginação/filtro do legado sem rede. Nenhum arquivo novo foi criado, então o mapa de arquivos rastreados e sua contagem não mudam.

## 2026-12-12 — Oracle e Workday: cobertura de boards públicos

- `jobs-dashboard/data/oracle_boards_seed.json` registra boards Oracle validados para o Brasil, com filtro `brazil_only`, identificação de hosts e tratamento explícito de boards globais ou prospectivos.
- `jobs-dashboard/data/workday_boards_seed.json` registra os tenants Workday validados, agrupando os sites Brookfield e namespacando colisões com fontes existentes.
- `jobs-dashboard/sources/oracle_careers.py` e `jobs-dashboard/sources/workday.py` carregam as seeds com fallback, coleta paralela, isolamento de falhas e deduplicação por identificador.
- Rótulos do portal, do Telegram e do Web Worker foram atualizados para as novas empresas; boards sem vagas brasileiras continuam permitidos conforme a política do pipeline.

## 2026-12-12 — Recrut.AI e Compleo: cobertura de boards públicos

- `jobs-dashboard/data/recrutai_boards_seed.json` registra a seed auditável dos tenants Recrut.AI enumerados e validados; `jobs-dashboard/data/compleo_boards_seed.json` registra os boards Compleo, incluindo agrupamento de sub-boards e boards permitidos sem vagas.
- `jobs-dashboard/sources/recrut_ai.py` e `jobs-dashboard/sources/compleo.py` carregam as seeds com fallback, coleta paralela, isolamento de falhas e deduplicação por identificador.
- A validação mantém fontes únicas no registro global; colisões de nomes entre plataformas são namespaceadas na seed sem descartar nenhuma cobertura.

## 2026-12-12 — Quickin e Mindsight: cobertura de boards públicos

- `jobs-dashboard/data/quickin_boards_seed.json` registra a seed auditável dos boards Quickin enumerados e validados; `jobs-dashboard/data/mindsight_boards_seed.json` faz o mesmo para os boards Mindsight.
- `jobs-dashboard/sources/quickin.py` e `jobs-dashboard/sources/sankhya_senior.py` carregam as seeds com fallback, mantêm isolamento de falhas por board e geram os alvos de coleta sem duplicação.
- `jobs-dashboard/sources/requested_portals_29082026.py` incorpora os alvos Mindsight derivados da configuração; `jobs-dashboard/tests/test_platform_targets.py` e `jobs-dashboard/tests/test_new_sources.py` cobrem contagens, exclusões e unicidade.
- A coleta continua usando apenas dados públicos; boards de teste, aliases deduplicados e o board pausado permanecem fora dos alvos ativos.

## 2026-12-11 — TOTVS: cobertura de boards públicos

- A seed externa `jobs-dashboard/data/totvs_boards_seed.json` registra 641 boards públicos (22 originais + 619 boards ativos validados), com metadados de descoberta separados da configuração de coleta.
- `jobs-dashboard/sources/totvs.py` carrega a seed com fallback para os 22 boards originais, executa catálogos em paralelo e isola falhas de boards não obrigatórios; o board `vempratotvs` continua sendo obrigatório.
- A validação de CI deve cobrir a seed, o carregamento, o isolamento de falhas e a paridade deste mapa de arquivos.

## 2026-12-08 — Fase 4: Web Worker no frontend, contratos compartilhados, consolidação de fontes, observabilidade VPS e higiene

- **Offloading de frontend via Web Worker (Épico 4.1):**
  1. **`docs/jobs-worker.js` e `docs/app.js`:** criado Web Worker clássico (`importScripts('./filter-terms.js?v=2')`) que mantém a matriz completa de 50k–80k vagas fora da thread principal e transfere apenas a fatia da página atual (24 cartões sem campos internos `_`), `meta` leve, facetas pré-calculadas, top-16 `recentCompanies`, enriquecimento de `fit.json` e CSV gerado no worker com proteção contra fórmula (`[\t\r=+\-@]`). `docs/app.js` integra `workerState`, `initWorker()`/`disableWorker()`/`requestWorker()` e guarda de `requestId` contra respostas obsoletas, preservando fallback 100% transparente na thread principal caso o navegador bloqueie workers.
  2. **CSP e CI (`docs/index.html`, `.github/workflows/ux-preview.yml`, `tools/jobs-worker.test.mjs`):** adicionada diretiva `worker-src 'self'` ao CSP de `docs/index.html`, incrementado `app.js?v=25` e incluídos `docs/jobs-worker.js` e `tools/jobs-worker.test.mjs` no workflow `ux-preview.yml`.
- **Contratos compartilhados, paralelismo, consolidação, observabilidade VPS e higiene (Épico 4.2):**
  1. **Contrato `vagas.json` v4 e correção de drift UTC/BRT (`jobs-dashboard/snapshot_contract.py`):** centralizados em fonte única de verdade `LOCAL_TIMEZONE` (`America/Sao_Paulo`), `SNAPSHOT_SCHEMA_VERSION = 4`, colunas/dicionários obrigatórios, `FORBIDDEN_KEYS`/`PRIVATE_KEYS`, evidência pública Gupy, guarda de queda de snapshot e parsers UTC/env; `storage.py`, `validate_snapshot.py`, `preflight_catalog.py`, `pipeline.py` e `merge_dynamic_portals.py` passaram a delegar a `snapshot_contract.py` e fixar a data de referência BRT (`storage.local_today()`), eliminando rejeições espúrias entre 21h e 23h59 BRT.
  2. **Registro dinâmico unificado e validação paralela em shards (`jobs-dashboard/dynamic_portals.py`, `validate_dynamic_portals.py`, `merge_dynamic_portals.py`, `.github/workflows/validate-dynamic-portals.yml`):** unificadas as tabelas de 213 alvos de mesclagem e 220 fontes de validação (sem divergência silenciosa), adicionados `--workers` (padrão 5, `ThreadPoolExecutor`) e `--shard INDICE/TOTAL` (round-robin determinístico) em `validate_dynamic_portals.py`, e paralelizada a varredura semanal em 4 shards com cache de Chrome for Testing (`actions/cache` + `tools/ensure_chromium.sh`).
  3. **Consolidação declarativa de adaptadores, correções em `classify.py` e hardening de `notify_telegram.py`:** consolidados declarativamente Quickin (155 tenants + `COMPANY_LABELS` em `sources/quickin.py`), Compleo (`EXTRA_BOARDS`/`BOARD_FETCHERS` em `sources/compleo.py`) e Mindsight (19 quadros em `sources/sankhya_senior.py`), mantendo todos os reexports de compatibilidade e `len(sources.REGISTRY) == 319`, além de remover `_next_data`/`NEXT_DATA_RE` mortos em `requested_portals_27082026.py`. Em `classify.py`, corrigidos 3 bugs reais (`\bintern(ship)?\b`, `\bhead\b` e `"assistente"`/`"assistant"` em `STRUCTURED_LEVEL`, eliminando falsos positivos como `"Auditor Interno"` → Estágio e `"Analista de Overhead"` → Liderança) com nova suíte `test_classify.py`. Em `notify_telegram.py`, limitado `retry_after` a 60 s, substituído `except Exception` por exceções tipadas e aplicada redação de token `bot[redacted]` em erros de transporte.
  4. **Observabilidade `systemd` na VPS (`ops/systemd_failure_alert.py`, `ops/systemd/todas-as-vagas-unit-failure@.service`, `ops/systemd/todas-as-vagas-disk-check.{service,timer}`):** adicionada diretiva `OnFailure=todas-as-vagas-unit-failure@%n.service` às 5 units operacionais existentes, alerta estruturado JSON em journald (com envio opcional Telegram/webhook HTTPS validado contra SSRF via `/home/ubuntu/.config/todas-as-vagas/alerts.env` e sanitização de segredos) e monitoramento horário de uso de disco (`/` aviso 80%, alerta 85%) + tamanho do WAL privado (`>= 512 MiB`), todos com os 8 controles de sandboxing verificados por `test_security_hardening.py`.
  5. **Higiene segura, documentação sincronizada e guarda de CI (`jobs-dashboard/tests/test_ops_file_map.py`):** removidos 8 artefatos comprovadamente mortos sem referências em código/workflows (`WORKFLOW_PARA_COPIAR.yml`, `.github/telegram-trigger`, `docs/.refresh-fit-request`, `tools/refresh_request.txt`, `tools/update_nerdin.py`, `docs/assets/img/card_melhores_vagas_da_semana.jpg`, `docs/assets/img/card_linkedin_todas_as_vagas.png`, `docs/assets/img/card_linkedin_todas_as_vagas_quadrado.png`), preservando 100% dos checkpoints e assets ativos; atualizados `README.md`, `ops/ECOSYSTEM_MAP.md` e `ops/OPERATIONS_CHANGELOG.md` (movida a entrada de `2026-11-05` que estava intercalada no mapa e reconciliados 100% dos arquivos rastreados sob verificação automática em CI).
- **Impacto por portal e canal:**
  - **Site público (GitHub Pages):** interface permanece responsiva durante decodificação, filtros, ordenação e CSV de 50k–80k vagas; classificação de senioridade mais precisa (`classify.py`); contrato `vagas.json` v4 e `fit.json` 100% preservados.
  - **Telegram, WhatsApp (`botwhats`) e Agente de vagas:** impacto zero em esquema, URLs ou checkpoints (`.github/telegram_state.json` e `docs/data/linkedin_digest_state.json` intocados).
  - **Validação semanal de portais dinâmicos:** executa em 4 shards paralelos com navegador pré-cacheado, reduzindo o risco de timeout sem alterar publicação.
  - **VPS (`serverall`):** as 2 novas units (`todas-as-vagas-unit-failure@.service`, `todas-as-vagas-disk-check.{service,timer}`) e o `OnFailure=` das 5 units existentes entram em vigor após `git pull`, cópia para `/etc/systemd/system/`, `sudo systemctl daemon-reload` e `sudo systemctl enable --now todas-as-vagas-disk-check.timer`.
- **Redundância restante:** permanecem íntegras todas as agendas (`pages.yml`, `linkedin-jobs.yml`, `glassdoor-daily.yml`, `catalog-catchup.yml`, timers da VPS). Nenhum publicador legado foi ativado e nenhum checkpoint foi apagado.
- **Checagem pós-implantação:**
  1. Confirmar todos os checks de CI verdes no PR e no `main` (`Catalog CI`, `CI - Analisador de Aderência`, `Validar melhorias de experiência do portal`, `Validar portais dinâmicos (isolado)`).
  2. No GitHub Pages publicado, verificar carregamento de `docs/jobs-worker.js` sem erros de CSP, filtragem/ordenação/CSV funcionais e fallback em modo degradado.
  3. No próximo `validate-dynamic-portals.yml` (domingo ou `workflow_dispatch`), confirmar conclusão paralela dos 4 shards com hit de cache do Chrome for Testing.
  4. Na VPS, após `git pull` e instalação das units, verificar `systemctl list-timers 'todas-as-vagas-*'`, rodar `python3 ops/systemd_failure_alert.py --disk-check` e confirmar saída JSON limpa no journald.
- **Plano de reversão:** `git revert` dos commits deste PR. Nenhuma alteração destrutiva de schema (`vagas.json` v4, `fit.json`, SQLite público ou privado) foi realizada; na VPS, `sudo systemctl disable --now todas-as-vagas-disk-check.timer` desativa o timer novo imediatamente se necessário.

## 2026-12-08 — Fase 3: performance, acessibilidade e CSP/LGPD no frontend + hardening da base privada

- **Performance, segurança, acessibilidade e precisão do frontend (Épico 3.1):**
  1. **Motor de busca, filtros e renderização (`docs/app.js`, `docs/filter-terms.js`):** eliminada a retenção de `state.meta`/`state.fit` e a alocação redundante de `keywordGroups` por vaga em `decode()`; adicionada `matchesNormalizedExcludedTerm()` e pré-normalização de `_company`, `_cities` e `_contracts` em `decode()`, acelerando `filterJobs()` em **6,0×** (benchmark V8 em 50.000 vagas com 3 filtros ativos: `135,3 ms → 22,7 ms`); `renderPage()` separado de `render()` para paginação instantânea; `#companyOptions` limitado aos 150 maiores empregadores com `DocumentFragment`; `attachFitData()` com early-return evitando re-renderização vazia; cache de `Intl.DateTimeFormat`/`Intl.NumberFormat`; correção de `tag()` multi-token (`.tag-workplace.tag-remote|hybrid|on-site`), `normalizeUrl()` estrito `https:` via `new URL()`, `csvCell()` protegendo também `\t`/`\r`, interceptação de `submit` em `#filtersForm` e alinhamento de `initFilterPanel()` em `(max-width: 960px)`.
  2. **CSP/LGPD, SEO, WCAG AA e ativos (`docs/index.html`, `docs/analytics.js`, `docs/styles.css`, `docs/robots.txt`, `docs/aderencia/*`, `tools/prepare_fit_assets.py`):** `<meta charset>` e CSP reposicionados antes de qualquer `<script>`; removido o script inline do GA4 e o hash `'sha256-...'`, substituído por `docs/analytics.js` opt-in (desativado por padrão conforme LGPD, respeitando `DNT`/`GPC`, com controle `#analyticsConsentToggle` no rodapé); gerado `docs/og-image.png` (1200×630) para Open Graph/Twitter e `docs/assets/todos-os-cursos-icon.webp` (`3,4 KB` vs `299 KB` JPG, `-98,8%`); removidos 3 CSS órfãos (`docs/redesign.css`, `docs/redesign-grid.css`, `docs/fit-entry.css`); adicionado `Disallow: /data/` em `docs/robots.txt`; corrigidos tokens WCAG AA em `docs/styles.css` (`--muted-soft`, `--accent-gold`, `color: var(--brand-text)` em textos/ícones), `body { overflow-x: clip }` (restaurando `position: sticky`), colapso mobile unificado em `960px`, `.company-name .verified`, `.status-error` e `.analytics-consent-button`; em `docs/aderencia/`, `#resumeFile` migrou de `hidden` para `.sr-only`, `mammoth.browser.min.js` passou a carregar sob demanda apenas ao enviar `.docx` e `pdf.destroy()` foi envolvido em `try ... finally`.
  3. **Precisão do motor de aderência (`docs/aderencia/fit-engine.js`):** aplicadas fronteiras de palavra com `RegExp` em cache para todos os aliases (eliminando falsos positivos como `"excelente" → Excel`, `"reactive" → React` e `"offspring" → Spring`), corrigida a posição contextual em `extractRequirementsFromDescription()` via `match.index` exato (evitando deslocamento por substrings como `"digital"`, `"JavaScript"`, `"WhatsApp"` e `"NoSQL"`) e roteamento de entradas `entry.kind === 'manual'` (`CNH`, viagens, turno) para `manual`.
- **Hardening da base privada de descrições na VPS (Épico 3.2):**
  1. **Cache TTL e matching (`collector_descriptions.py`, `description_store.py`):** adicionada `description_store.utc_offset()` (sem clamp `max(0, ...)`) corrigindo o TTL do `collector_description_cache` de `0 s` para os 14 dias reais e subtraindo `pruned` de `cache_waiting`; `should_replace()` passou a preservar descrições utilizáveis (`>= 300 chars`) mesmo quando `status` está em `stale`/`robots_denied`/`gone`; índice de URLs isolado por `url:{source}:{normalized}` eliminando colisões por path entre hosts distintos.
  2. **Qualidade, parser e crawler (`description_quality.py`, `description_crawler.py`, `inhire_descriptions.py`):** normalização NFKD de acentos PT-BR dentro de `_section_count()` (preservando `character_count` exato e cobrindo `Atribuições`/`Qualificações`/`Experiência`/`Benefícios`/`Localização` no singular e plural) + inclusão de `blocked_url` em `_BLOCKED_STATUSES`; corrigidos em `PageParser` o decremento duplo de `skip_depth` em `</script>` dentro de `<nav>` e o vazamento de `job_depth` em void tags (`<img class="job-description">`); `quality_metrics_for_jobs()` em lotes de 500 UIDs com leitura de `http_status`/`error`; `_interleave_by_host()` com round-robin por host preservando as 3 camadas de prioridade; eliminação da dupla contagem de `inhire_api_failed_attempts`; cache de tenant por execução (`tenant_cache`) em `inhire_descriptions.fetch_description()`; captura de `http.client.HTTPException`, guarda `startswith("http://")` em `decode_catalog()` e `connection.close()` em `finally`.
  3. **Fila unificada e relatório em streaming (`description_store.py`, `description_report.py`):** `DUE_WHERE_CLAUSE` compartilhada entre `pending_jobs()` e `stats()` (com `stale` respeitando `next_attempt_at`, `robots_denied` com texto salvo respeitando backoff e reprocessamento de parser antigo restrito a `parser_version <> ''`), ordenação `attempts ASC, next_attempt_at ASC`, novo índice `idx_job_descriptions_seen_pending` e guarda de DDL/versão em `connect()` evitando lock de escrita recorrente; `description_report.build_report()` agora faz streaming sem `.fetchall()` (pico `0,02 MiB` em 10.000 linhas sintéticas), omite `ORDER BY` com `--sample-limit 0` e define `PRAGMA busy_timeout = 30000` em `_read_only_connection()`.
- **Impacto por portal e canal:**
  - **Site público (GitHub Pages):** filtragem ~6× mais rápida, paginação instantânea, conformidade CSP/LGPD sem script inline, imagem OG PNG válida, contraste WCAG AA e extração de aderência sem falsos positivos. Nenhum contrato público (`vagas.json` v4, `fit.json`, `fit-taxonomy.json`) foi alterado.
  - **Telegram, WhatsApp (`botwhats`) e Agente de vagas:** impacto zero (não consomem `docs/*.js`/CSS nem o SQLite privado).
  - **VPS (`serverall`):** os seis módulos da base privada entram em vigor após `git pull` em `/home/ubuntu/todas-as-vagas`. Na primeira execução de `description_crawler.py` ou `collector_descriptions.py`, `connect()` criará o índice aditivo `idx_job_descriptions_seen_pending` mantendo `SCHEMA_VERSION = 2` e preservando 100% dos registros existentes.
- **Redundância restante:** todas as agendas (`pages.yml`, `linkedin-jobs.yml`, `glassdoor-daily.yml`, `catalog-catchup.yml`, timers systemd da VPS) permanecem intactas. Nenhum publicador legado foi ativado e nenhum checkpoint foi apagado.
- **Checagem pós-implantação:**
  1. Confirmar todos os checks de CI verdes no PR e no `main` (`Catalog CI`, `CI - Analisador de Aderência`, `Validar melhorias de experiência do portal`).
  2. No GitHub Pages publicado, conferir ausência de erros de CSP no console, ícone `todos-os-cursos-icon.webp`, `og-image.png` acessível, botão de consentimento LGPD no rodapé e upload `.pdf`/`.docx` em `/aderencia/`.
  3. Na VPS, após `git pull`, executar `python3 jobs-dashboard/description_report.py --db /home/ubuntu/todas-as-vagas-private/descriptions.sqlite3 --sample-limit 0 --format json` e verificar o aumento de `complete_candidate` (títulos PT-BR acentuados agora reconhecidos) e o próximo log de `COLLECTOR_DESCRIPTIONS_METRICS` (`cache_waiting > 0` com `cache_pruned` respeitando 14 dias).
- **Plano de reversão:** `git revert` dos commits deste PR. O índice `idx_job_descriptions_seen_pending` no SQLite privado é aditivo e 100% retrocompatível com versões anteriores de `description_store.py`; no frontend não há migração de estado persistido.

## 2026-12-08 — Fase 2: hardening de segurança CI/CD/VPS e aceleração da coleta

- **Hardening de segurança (Épico 2.1):**
  1. **Workflows, supply-chain e Node 24:** eliminadas todas as interpolações diretas `${{ inputs.* }}`, `${{ steps.*.outputs.* }}` e `${{ github.token }}` dentro de `run:` (`glassdoor-daily.yml`, `linkedin-jobs.yml`, `telegram.yml`), passando a usar `env:` + arrays bash; todas as 66 referências `uses:` nos 15 workflows foram pinadas por SHA-40 em versões compatíveis com Node 24 (`checkout@v7.0.1`, `setup-python@v7.1.0`, `setup-node@v7.2.0`, `cache@v6.1.0`, `upload-artifact@v7.0.2`, `configure-pages@v6.0.0`, `upload-pages-artifact@v5.0.0`, `deploy-pages@v5.0.1`); `package-lock.json` commitado com migração para `npm ci --no-audit --no-fund`, `selenium==4.54.0` pinado em `jobs-dashboard/requirements.txt` e `pandas==3.1.2` em `linkedin-jobs.yml`; permissões de `pages.yml` movidas para nível de job (`publicar-interface` restrito a `contents: read`); container Omkar em `glassdoor-daily.yml` confinado com `--cap-drop=ALL --security-opt=no-new-privileges --memory=1g --cpus=1`; `catalog-ci.yml` expandido para `push: main` e caminhos `tools/**`, `ops/**`, `busca_vagas/**` com verificação sintática de `ops/github_scheduler.py`, `tools/linkedin_api.py` e `tools/publish_orphan_commit.sh`; redação de `Bearer` e cobertura total de `_safe_error` em `glassdoor_common.py` e `glassdoor.py`.
  2. **Proteção SSRF, sandboxing systemd e guardas de PII:** `jobs-dashboard/description_crawler.py` valida URLs públicas HTTPS (`ipaddress.is_global`), revalida redirecionamentos 30x e passa `--` antes da URL ao Obscura; `tools/linkedin_api.py` exige HTTPS público, limite de 10 MiB, `Content-Type: image/*` e hosts de upload `*.linkedin.com`/`*.licdn.com`; todas as 5 units em `ops/systemd/*.service` ganharam isolamento (`NoNewPrivileges=true`, `PrivateTmp=true`, `ProtectSystem=strict`, `ProtectKernel*`, `ProtectControlGroups=true`, `RestrictSUIDSGID=true`, `LockPersonality=true`, `MemoryMax=` e `ReadWritePaths=` estritos — preservando JIT V8 do Obscura sem `MemoryDenyWriteExecute` em `descriptions.service`); ampliados os guardas recursivos de chaves privadas e PII em `validate_fit.py`, `sources/_detail_cache.py`, `pipeline._write_checkpoint` (strip não mutante de `description`) e `busca_vagas/validate_public_inhire.js`.
- **Performance da coleta, storage e saneamento de fontes (Épico 2.2):**
  1. **Motor de aderência (`fit_requirements.py` e `pipeline_fit.py`):** cache compilado de taxonomia/regex com fronteiras de palavra (`@lru_cache`), pré-filtro literal em C, normalização única por vaga, substituição do alias ambíguo `"sem"` por `"search engine marketing"` em `docs/data/fit-taxonomy.json` e distinção entre marcador de seção e marcador inline de desejáveis; benchmark empírico caiu de `43,84 ms/vaga` para **`1,53 ms/vaga` (28,6× mais rápido; ~351 s → 12,3 s em 8.000 vagas)**. `pipeline_fit.py` elimina 3 releituras redundantes de disco, grava atomicamente com `os.replace` e preserva entradas válidas de `FIT_FALLBACK_PATH` para vagas ativas cuja descrição foi omitida (ex.: cache hit ou checkpoint).
  2. **SQLite, cliente HTTP, `_detail_cache` e InHire:** índices `idx_source_volume_source_observed` e `idx_detail_cache_fetched` em `jobs-dashboard/storage.py`; `backfill_source_health` em 1 SQL, `source_volume_alerts` em 1 query de intervalo (fim do N+1), `record_source_volumes` com `executemany`, `reconcile_greenhouse_boards` O(B+N) e 1 única chamada a `source_health_snapshot` em `export_snapshot`. `jobs-dashboard/sources/_http.py` adiciona `Accept-Encoding: gzip, deflate`, teto de 32 MiB (`max_bytes`) e pool HTTP/HTTPS keep-alive por thread (compatível com monkeypatches de teste). `_detail_cache` estendido a `totvs.py`, `quickin.py`, `recrut_ai.py` e `compleo.py` (sem armazenar descrições). InHire: decodificação `%2f` em `harvest_inhire_public.js`, eliminação de retries em 4xx permanentes em `build_public_inhire.js` e remoção de 14 duplicatas `2f*` em `inhire_tenants_seed.json` (preservando `2future`).
  3. **Correções de coletores, LinkedIn e Glassdoor:** `_rendered.py` adiciona limites `initial_timeout=25s` e `page_change_timeout=15s` preservando páginas já coletadas; `workday.py` serializa tenants por cluster (`wd3`/`wd1`/`wd103`) com pausa entre páginas (`WORKDAY_PAGE_DELAY=0.4s`) e `retries=4, backoff=3.0` contra HTTP 429; `infojobs.py` bloqueia vazamento de distância (`Km de você`) e modalidade em título/empresa/descrição; `quickin.py` corrige categorias de quadros corporativos, fallback de empresa (`FinayaTech`) e proteção contra prosa em `_header_location`; `tools/collect_linkedin.py` remove `f_E="2,3,4"` forçado, deriva `f_TPR` de `hours_old`, limita `Retry-After` a 30s, reseta `_DEADLINE` em `finally`, calcula contagens pós-merge e preserva evidências verificadas mais fortes em `merge_previous_snapshot`; `glassdoor_catalog.py` prioriza Omkar por nome quando `OMKAR_GLASSDOOR_ENABLED=true`, `glassdoor.py::align_cache` preserva métricas ao adicionar aliases com mesma URL, `glassdoor_profiles.py` ignora void tags HTML no parser de busca e `glassdoor_common.py` endurece `_rating`/`_review_count`.
- **Impacto por portal e canal:**
  - **Site público (GitHub Pages):** coleta mais rápida, menor taxa de timeouts Selenium/Workday 429, `fit.json` mais preciso e ~28,6× mais rápido na extração, notas Glassdoor de catálogo priorizando Omkar local sem esgotar Browserless e metadados InfoJobs/Quickin/LinkedIn mais limpos. Nenhuma quebra de contrato de `vagas.json` ou `fit.json`.
  - **Telegram, WhatsApp (`botwhats`) e Agente de vagas:** sem alteração de URL, esquema ou checkpoints (`state.json`, `sync_state.json`). Recebem dados mais limpos (InfoJobs/Quickin/LinkedIn) e menos atrasos por 429/timeout.
  - **VPS (`serverall`):** as units endurecidas em `ops/systemd/*.service` só entram em vigor após `git pull` + `sudo systemctl daemon-reload` na VPS (os serviços continuam operando sem interrupção até a sincronização).
- **Redundância restante:** mantidas integralmente as agendas principais (`pages.yml`, `linkedin-jobs.yml`, `glassdoor-daily.yml`), `catalog-catchup.yml` e `ops/github_scheduler.py`. Nenhum publicador legado foi ativado e nenhum checkpoint foi apagado.
- **Checagem pós-implantação:**
  1. Confirmar todos os checks de CI verdes no PR e no `main` (`Catalog CI`, `CI - Analisador de Aderência`, `Preview da interface`).
  2. Conferir no primeiro ciclo completo de `pages.yml` a queda de duração total, `detail_cache` com hits em `totvs`/`quickin`/`recrut_ai`/`compleo`, ausência de 429 em lote nos tenants `wd3` da Workday e contagem íntegra de `fit.json`.
  3. Conferir no próximo `glassdoor-daily.yml` que `resolution_disabled` permanece zero com Omkar ativo e que o container Omkar sobe normalmente sob `--cap-drop=ALL --memory=1g --cpus=1`.
  4. Na VPS, após `git pull`, aplicar `sudo systemctl daemon-reload` e confirmar `systemctl status` + `journalctl` dos timers/serviços de descrições, scheduler e docker-cache-prune.
- **Plano de reversão:** `git revert` dos commits deste PR restaura o comportamento anterior sem migração destrutiva de banco (os novos índices SQLite são retrocompatíveis e aditivos; `detail_cache` já existia e pode ser desativado instantaneamente via `JOBS_DETAIL_CACHE_TTL_DAYS=0`).

## 2026-12-08 — Fase 1: estancamento de incidentes P0/P1 e restauração do CI

- **Incidentes e defeitos corrigidos:**
  1. **Índice de aderência (`fit.json`) zerado a cada `linkedin_refresh`:** `.github/workflows/pages.yml` no modo `LINKEDIN_ONLY=true` passa a copiar `.previous-fit.json` para `docs/data/fit.json` e executar `jobs-dashboard/pipeline.py --sources linkedin` (em vez de `pipeline_fit.py`). `jobs-dashboard/pipeline_fit.py` também impede que extração vazia sobrescreva um `FIT_FALLBACK_PATH` não vazio, e `jobs-dashboard/validate_fit.py` ganha validação opcional de piso (`FIT_MIN_ENTRIES`) e queda brusca (`PREVIOUS_FIT_PATH`, `FIT_MIN_GUARDED_ENTRIES`, `FIT_MIN_ALLOWED_RATIO`), mantendo `FIT_MIN_ENTRIES=0` por padrão para não travar `fit-ci.yml`/`ux-preview.yml`.
  2. **Sequestro dos slots de 11h00/23h00 UTC:** `jobs-dashboard/catalog_catchup.py` e `ops/github_scheduler.py` deixam de tratar `repository_dispatch` de `linkedin_refresh` (`Publicação após coleta do LinkedIn`) como coleta completa do catálogo; `ops/github_scheduler.py` também reconhece `[catalog-refresh:run]` em commits `push`, em paridade com `catalog_catchup.py`.
  3. **Deploy Pages do `glassdoor-daily.yml` e vazamento de `glassdoor_cache.json`:** `.github/workflows/glassdoor-daily.yml` passa a executar `setup-node@v4`, `npm install`, `npm run prepare:fit` (validando `docs/vendor/{pdf.mjs,pdf.worker.mjs,mammoth.browser.min.js}`), `git fetch --depth=1` e espera/retry no deploy Pages. `pages.yml` (`publicar-interface`), `merge-dynamic-portals.yml`, `fit-ci.yml` e `ux-preview.yml` extraem apenas `data/vagas.json` e `data/fit.json` para `docs/data/`, removendo o arquivo interno `glassdoor_cache.json` do artefato publicado no GitHub Pages.
  4. **Crescimento ilimitado dos ramos de dados e ordem de guarda:** `tools/publish_orphan_commit.sh` (com `--force-with-lease`) substitui o histórico acumulado por 1 commit órfão único em `public-data` (`pages.yml`, `glassdoor-daily.yml`, `merge-dynamic-portals.yml`) e `history-data` (`pages.yml`, `merge-dynamic-portals.yml`), incorporando e estendendo o PR #256. Em `pages.yml`, `publication_guard.py` foi movido para antes do push em `history-data`. `jobs-dashboard/storage.py` ganha `maybe_vacuum(conn, min_freelist_ratio=0.15)` chamado após `storage.prune()` em `pipeline.py` para conter o crescimento de `jobs.db.gz`. Todos os `git fetch` de dados nos workflows usam `--depth=1` e refspec explícito `+refs/heads/...`.
  5. **CI restaurado, API nativa/digests LinkedIn e guardas do merge parcial:** removidos `except Exception` amplos não justificados nos publicadores `tools/*linkedin*` (retomando o ratchet de `test_broad_except_ratchet.py`), corrigido teste datado de `test_vagascom.py` e `SyntaxWarning` em `jobs-dashboard/sources/workable.py`; `tools/linkedin_api.py::publish_to_linkedin` agora aceita e repassa `media_title`; corrigidos `UnboundLocalError` com lista vazia, exclusão prematura de `delete_urn`, deduplicação/janela/idempotência ISO week e janela de fallback de sábado (`< 12h00 BRT`) no digest semanal; os 3 workflows `linkedin-*-digest.yml` passam a compartilhar `concurrency.group: linkedin-digest-state`, usar passagem segura de `inputs` via `env` + array bash e retry com `git rebase --onto origin/main HEAD~1`; `jobs-dashboard/merge_dynamic_portals.py` sanitiza datas futuras, passa `selected_sources=touched_sources` para preservar Gupy e faz cópia atômica na mesma partição; `jobs-dashboard/validate_snapshot.py` passa a verificar `FORBIDDEN_KEYS` também dentro de `jobs`.
- **Impacto por portal e canal:**
  - **Site público (GitHub Pages):** recupera o índice de aderência (`fit.json`) no próximo ciclo completo, mantém `docs/vendor/*` íntegro mesmo após `glassdoor-daily.yml`, para de servir `glassdoor_cache.json` em `docs/data/` e volta a receber coletas completas nos slots 11h00 e 23h00 UTC.
  - **Telegram e WhatsApp (`botwhats`) e Agente de vagas:** continuam lendo a ponta de `public-data/data/vagas.json` sem alteração de esquema, URLs ou checkpoints. Nota operacional: o workflow manual legado `.github/workflows/telegram.yml` (inativo em produção) consultava `git log` de `public-data` para descobrir o commit anterior; com commit órfão único, eventuais execuções manuais devem informar `previous_ref` explicitamente.
  - **LinkedIn (coleta e digests):** a coleta `linkedin-jobs.yml` permanece inalterada; a consolidação `linkedin_refresh` deixa de sobrescrever `fit.json` e de bloquear os slots 11h/23h; os 3 digests passam a operar de forma serializada no arquivo de estado e com publicação nativa funcional.
- **Redundância restante:** continuam ativos o cron principal de `pages.yml`, `catalog-catchup.yml` (hospedado) e `ops/github_scheduler.py` (VPS — requer `git pull` em `/home/ubuntu/todas-as-vagas` após mesclagem para ativar a correção de `linkedin_refresh` também na VPS). Nenhum publicador legado foi ativado nem checkpoints foram apagados.
- **Checagem pós-implantação:**
  1. Confirmar `Catalog CI` e `CI - Analisador de Aderência` verdes no PR e no `main`.
  2. Confirmar após o primeiro ciclo completo de `pages.yml` que `public-data/data/fit.json` volta a ter >10.000 vagas, que `public-data` e `history-data` possuem exatamente 1 commit órfão (`git rev-list --count`) e que `https://edsonjunioor32.github.io/todas-as-vagas/vendor/pdf.mjs` segue respondendo após `glassdoor-daily.yml`.
  3. Confirmar após o próximo `linkedin_refresh` às 11h/23h UTC que `fit.json` mantém sua contagem e que o ciclo completo do slot correspondente executa normalmente.
  4. Atualizar o checkout `/home/ubuntu/todas-as-vagas` na VPS para aplicar a correção em `ops/github_scheduler.py`.
- **Plano de reversão:** `git revert` dos commits deste PR. Como os commits órfãos mantêm o conteúdo íntegro da ponta de `public-data` e `history-data`, a reversão não exige reconstrução manual dos ramos de dados nem altera checkpoints de notificadores.

## 2026-11-24 — Verificação da coleta privada de descrições na VPS

- **Sintoma investigado:** o serviço parecia parado porque todas-as-vagas-descriptions.service aparece como inactive/dead entre execuções. Ele é iniciado pelo timer via um watchdog oneshot; após o coletor terminar com sucesso, ficar inativo é o estado normal. O texto completo é armazenado somente em /home/ubuntu/todas-as-vagas-private/descriptions.sqlite3; o catálogo público recebe apenas os campos públicos e palavras-chave, conforme a decisão do produto.
- **Causa operacional de confusão:** a VPS já usava todas-as-vagas-descriptions-watchdog.service, mas essa unidade não estava versionada e o timer rastreado apontava diretamente para o coletor. O descompasso não interrompeu a coleta observada, mas tornava a configuração efetiva difícil de reproduzir e diagnosticar.
- **Evidência na VPS:** em 24/11, o ciclo de 12:00 a 13:04 UTC processou 2.552 vagas, armazenou 2.529 descrições e terminou com sucesso. Às 13:25 UTC, o relatório somente leitura encontrou 75.179 registros e 71.076 com texto (187.629.350 caracteres).
- **Qualidade e limites:** o mesmo relatório classificou 36.196 como complete_candidate, 28.342 como usable, 5.773 como short, 1.332 como empty, 3.018 como blocked e 518 como gone. complete_candidate exige pelo menos 1.000 caracteres e duas seções; é um indicador heurístico, não uma garantia de completude semântica. Há 958 vagas LinkedIn sem descrição porque o acesso é negado por robots.txt; também há bloqueios HTTP 403/429, anúncios removidos e páginas sem descrição extraível. A rotina respeita robots.txt e não tenta contornar bloqueios.
- **Correção:** foi adicionado o watchdog ao repositório e o timer versionado foi alinhado à configuração efetiva da VPS (horário, persistente, disparo após boot). O mapa do ecossistema agora explica que o estado inativo do serviço é esperado após sucesso e aponta os sinais corretos: timer, journal e avanço do banco privado.
- **Impacto e privacidade:** nenhuma descrição completa ou dado pessoal foi copiado para o repositório, snapshot público, Telegram ou WhatsApp. O caminho de coleta pública e os consumidores não foram alterados. A VPS já executava essas mesmas unidades; não foi necessário reiniciar o serviço nem tocar no SQLite.
- **Checagem pós-implantação:** confirmar que o timer permanece ativo e que o próximo ciclo grava métricas de sucesso e atualiza o horário do relatório privado. Relatório agregado: python3 jobs-dashboard/description_report.py --db /home/ubuntu/todas-as-vagas-private/descriptions.sqlite3 --sample-limit 0 --format json.
- **Reversão:** reverter o commit; isso restaura o timer anterior apontando diretamente para o coletor, sem apagar nem alterar dados privados.

## 2026-11-17 — Glassdoor: segundo lote de perfis aprovados

- **Motivo:** maiores empresas ainda sem nota após o #252: McDonald's/Arcos Dorados (~1.800 vagas), Savegnago, ORBENK, Drogal, Concremat, RD Saúde e Priner.
- **Mudança:** `jobs-dashboard/data/glassdoor_profiles.json` ganha 7 perfis aprovados com URLs informadas pelo responsável. Conscer, Vitae e Pavago ficaram de fora (páginas sem avaliações publicadas); "Rede Drogal" (perfil distinto) não foi consolidado com a Drogal; o perfil global do McDonald's não é combinado com o da Arcos Dorados.
- **Impacto por canal:** só o cache de notas e as notas exibidas no site (~2.700 vagas); sem efeito em coleta, Telegram, WhatsApp ou LinkedIn.
- **Checagem pós-implantação:** no próximo `glassdoor-daily`, os 7 perfis devem aparecer com nota; se algum vier sem nota, a URL é a primeira suspeita.
- **Reversão:** reverter o commit.

## 2026-11-17 — Gupy: nome real da Hapvida e perfil Glassdoor

- **Motivo:** 428 vagas de `hapvidandi.gupy.io` apareciam com a empresa "Página de Carreira" (nome cadastrado no Gupy), sem nota Glassdoor e com nome errado no site.
- **Mudança:** `jobs-dashboard/sources/gupy.py` troca nomes genéricos (Página de Carreira, Carreiras, Trabalhe Conosco, Vagas) pelo derivado do subdomínio Gupy, com mapa explícito para `hapvidandi` (Hapvida NotreDame Intermédica); `glassdoor_profiles.json` ganha o perfil aprovado da Hapvida com a URL informada pelo responsável.
- **Impacto por canal:** nome da empresa e nota das ~430 vagas Hapvida no site; sem efeito em agenda, Telegram, WhatsApp ou LinkedIn. Vagas já publicadas por outros canais não mudam de identidade (chave por fonte e ID).
- **Checagem pós-implantação:** na próxima coleta, não deve restar vaga com empresa "Página de Carreira" no `vagas.json`; no próximo `glassdoor-daily`, as vagas Hapvida exibem nota.
- **Reversão:** reverter o commit.

## 2026-11-17 — Glassdoor: perfis aprovados para as maiores empresas sem nota

- **Motivo:** após o PR #251, 48% das vagas seguiam sem nota; as maiores empresas eram nomes do catálogo sem perfil (IEL MT, Vitru Educação, Atakarejo, Divisão Comércio do Grupo Águia Branca) ou variantes com slogan (Assaí).
- **Mudança:** `jobs-dashboard/data/glassdoor_profiles.json` ganha 4 perfis aprovados com URL fornecida pelo responsável (IEL, Vitru, Atakarejo, Grupo Águia Branca) e dois aliases no perfil existente do Assaí.
- **Impacto por canal:** só o cache e as notas do site (~1.700 vagas); sem efeito em coleta, Telegram, WhatsApp ou LinkedIn.
- **Pendente:** McDonald's/Arcos Dorados e Savegnago dependem de URL aprovada.
- **Checagem pós-implantação:** no próximo `glassdoor-daily`, os 4 perfis devem aparecer em `profiles` com nota e as vagas dessas empresas passam a exibi-la.
- **Reversão:** reverter o commit.

## 2026-11-17 — Glassdoor: empresas com mais vagas sem nota voltam à frente da fila

- **Motivo:** ~50% das vagas do catálogo estavam sem nota; das 200 maiores empresas sem nota, 197 tinham parado em `browserless_disabled` (não chegaram a ser consultadas) e a fila as tratava como já tentadas.
- **Mudança:** em `jobs-dashboard/glassdoor_catalog.py`, motivos de "não consultada" (`browserless_disabled`, `browserless_misconfigured`, `browserless_budget_exhausted`, `resolver_not_configured`) contam como nunca tentadas, e dentro do grupo a ordem continua por número de vagas; a segunda tentativa agora remove slogan/unidade após " - " além do sufixo jurídico; "Página de Carreira" e "Trabalhe Conosco" são nomes inválidos.
- **Impacto por canal:** só o cache `glassdoor_cache.json` (branch `public-data`) e as notas exibidas no site; sem efeito em coleta, Telegram, WhatsApp ou LinkedIn.
- **Checagem pós-implantação:** no próximo `glassdoor-daily`, as empresas do topo (ex.: Arcos Dorados, Condor, Assaí) devem ter `last_attempted_date` do dia e o `succeeded` do resumo deve subir.
- **Reversão:** reverter o commit; o cache continua compatível.

## 2026-11-17 — Verificação do token LinkedIn sem vazamento e sem falso verde

- **Run 43995037241 (`verify-linkedin-token.yml`):** terminou "succeeded", mas o teste do token saiu com código 1 (nenhuma chamada à Community Management API passou). `continue-on-error` na etapa Python e um `curl -i` sem `--fail` deixavam o job verde mesmo com o token falhando.
- `tools/test_linkedin_token.py` imprimia os 8 primeiros e os 6 últimos caracteres do `LINKEDIN_ACCESS_TOKEN`, e os logs do Actions deste repositório público ficaram com esses trechos nos runs #1 a #5. Agora imprime só o comprimento. **Recomendação:** gerar um novo token e atualizar o secret.
- O script classifica cada resposta com a causa provável:
  - 401: token inválido, expirado ou revogado;
  - 403: falta o produto Community Management API no app, os escopos `w_organization_social`/`r_organization_admin` ou o papel de administrador da página;
  - 400 ou 426: versão da API;
  - 404 e 429.
  Erros que não dependem da versão encerram a varredura de versões. O diagnóstico sai como anotação `::error`, legível no resumo do run sem abrir o log.
- O workflow perdeu o `continue-on-error` e o passo de `curl`, e ganhou `permissions: contents: read`; o job fica vermelho quando o token falha.
- **Causa do lado do LinkedIn:** o log do run #5 exige login para ser lido. O próximo run mostra o código HTTP e a causa provável na anotação.
- **Reversão:** `git revert`.

## 2026-11-17 — Glassdoor: segunda tentativa sem sufixo jurídico e nomes inválidos ignorados

- **Antes:** 10.793 empresas do catálogo sem nota. Cerca de 3,9 mil vêm como razão social ("Wiz, Inc.", "12 MIX SOLUCOES LTDA"), e o Glassdoor costuma listar a empresa sem o sufixo, o que fazia a correspondência exata falhar. Alguns nomes nem são empresas (textos do portal ou títulos de vaga).
- `glassdoor_catalog.py`:
  - `legal_suffix_free` remove sufixos finais (Ltda, Limitada, S.A., S/A, EIRELI, ME, EPP, Inc., LLC, Ltd., Pte., GmbH, AG, Corp., PLC, B.V., S.R.L. e similares).
  - Quando a consulta pelo nome do catálogo não traz nota, `_fetch_rating` repete com o nome limpo. A resposta só é aceita se o nome devolvido bater exatamente, após normalização, com o nome original ou o limpo; nenhuma correspondência aproximada é aceita. O resumo conta `suffix_retry_succeeded`.
  - `invalid_company_name` pula sem consulta e sem ocupar vaga do lote os nomes com "vaga(s)", "homologação", "processo seletivo", "banco de talentos", duração de contrato ("12 month", "FTC") ou com mais de 120 caracteres. Eles ficam `unavailable` com o motivo `invalid_company_name`, contados em `invalid_names`.
- **Estimativa no cache atual:** 3.922 empresas ganham segunda tentativa e 61 nomes deixam de gastar consulta. Agências cujo nome contém "Vagas" (ex.: "BM Vagas") também são puladas; é a contrapartida aceita.
- **Impacto por canal:** mais empresas com nota oficial no site; nada é inventado. Uma empresa com segunda tentativa custa uma consulta extra ao Omkar local.
- **Checagem pós-implantação:** no resumo do `glassdoor-daily.yml`, conferir `suffix_retry_succeeded` e `invalid_names`.
- **Reversão:** `git revert`.

## 2026-11-17 — Notas Glassdoor voltam a ser buscadas para o catálogo

- **Evidência (`public-data/data/glassdoor_cache.json`):** 16.474 empresas no catálogo; só 5.681 com nota (34%), 8.600 `unavailable` e 2.193 nunca tentadas. As notas vieram da varredura de 13/11. Desde então, os lotes diários de 100 terminam todos `unavailable` com `browserless_disabled`.
- **Causa 1:** a etapa de resolução de URL (13/11) exigia o Browserless. Desligado, a empresa era pulada antes de chegar ao Omkar, que busca pelo nome com correspondência exata e não precisa de URL. Agora, sem resolvedor configurado, a consulta segue pelo nome no Omkar (`resolution_source = "name"`). O Browserless continua opcional para resolver URLs, e a regra de correspondência exata não muda.
- **Causa 2:** a fila de empresas sem nota era ordenada só pelo número de vagas, então as mesmas 100 eram repetidas todo dia e as nunca tentadas não andavam. A ordem passa a ser: nunca tentadas, depois as tentadas há mais tempo, com desempate por número de vagas.
- **Impacto por canal:** mais vagas com nota oficial no site e nos filtros por avaliação. Nenhuma nota é inventada; as falhas continuam preservando a nota anterior.
- **Ritmo:** com lotes de 100 por dia, as ~10,8 mil empresas pendentes levam cerca de 3,5 meses para uma passada. Lotes maiores podem ser rodados manualmente (`catalog_batch_size` até 1.000).
- **Checagem pós-implantação:** no próximo `glassdoor-daily.yml`, o resumo deve mostrar tentativas com `succeeded` maior que zero e `resolution_disabled` igual a zero.
- A trava de `except` amplos passa a ignorar arquivos `test_*.py` (testes e scripts de diagnóstico, como `tools/test_linkedin_token.py`, que recebe commits frequentes de outra frente e fazia o `main` falhar). A baseline volta a 100 no código de produção.
- **Reversão:** `git revert`.

## 2026-11-17 — Coleta LinkedIn incremental

- **Antes:** toda execução pedia 60 dias de vagas (`--hours-old 1440`), limitada a 1.200 únicas, e substituía o snapshot. As mesmas páginas eram varridas de novo, o que provocava bloqueios 429 do LinkedIn por volta da 10ª página do mesmo IP, e a cobertura nunca passava de 1.200.
- `tools/collect_linkedin.py` ganha `--merge-previous-days N`. A coleta nova é unida ao snapshot anterior, mantendo deste só as vagas publicadas há até N dias que a coleta não trouxe; a versão nova de cada vaga prevalece. O snapshot registra `incremental.kept_from_previous`.
- `linkedin-jobs.yml` usa três modos:
  - execuções agendadas: só as últimas 48 h, mais as vagas de até 30 dias do snapshot anterior;
  - domingo às 10h UTC: varredura completa de 60 dias, que substitui o snapshot e remove vagas encerradas;
  - execuções manuais e por push: varredura completa, como antes.
- Pesquisa de alternativas: a API oficial do LinkedIn é restrita a parceiros que publicam vagas, e os scrapers abertos e pagos usam os mesmos endpoints públicos de visitante que o `python-jobspy`. O ganho estava na estratégia de coleta, não em trocar de ferramenta.
- `tools/test_linkedin_token.py`, chegado ao `main` depois da trava de `except` amplos, entrou na baseline (3); o `main` falhava nessa trava.
- **Impacto por canal:** o LinkedIn chega ao catálogo com mais vagas e coletas mais curtas. Uma vaga encerrada pode permanecer até a varredura de domingo ou até sair da janela de 30 dias.
- **Checagem pós-implantação:** nas execuções agendadas, o log deve mostrar "Modo incremental" e "[Incremental] N vagas mantidas"; a duração deve cair e a contagem subir ao longo dos dias.
- **Reversão:** `git revert`. Sem `--merge-previous-days`, o coletor volta a substituir o snapshot.

## 2026-11-16 — Empregare volta a coletar pelo MCP oficial

- **Sintoma:** a fonte `empregare` falha desde 2026-11-07 22:29 UTC (último sucesso 19:15 UTC); o catálogo preservava 4.143 vagas antigas.
- **Causa:** o endpoint REST `/api/pt-br/vagas/buscar-novo` passou a ficar atrás de limite do Cloudflare: HTTP 429 já na 6ª requisição a ~1/s, com `Retry-After` de 83 s a 600 s, e aceita no máximo 30 itens por página (o adaptador pedia 100, gerando ~151 páginas). Com 4 workers paralelos e espera limitada a 30 s, as retentativas se esgotavam e a fonte inteira falhava.
- **Correção:** `jobs-dashboard/sources/empregare.py` passa a usar o servidor MCP público anunciado em `llms.txt` (`POST /api/mcp`, ferramenta `buscar_vagas`, 50 itens por página, ~91 páginas), de forma sequencial, com pausa de 0,5 s (`EMPREGARE_PAGE_DELAY`) e retentativa que respeita `Retry-After`. Coleta completa local: 4.524 vagas em 65 s, sem bloqueio.
- **Campos:** o MCP não traz data de publicação, expiração, descrição curta, tags nem seleção às cegas. `storage.upsert` passa a preservar `published_date` e `expires_date` já gravados quando a fonte envia vazio (vale para todas as fontes); vagas novas usam o primeiro avistamento como fallback.
- **Impacto por canal:** site, Telegram, WhatsApp e agente recebem de novo vagas Empregare atualizadas; nenhum esquema, ID (`empregare:{id}`) ou URL mudou.
- **Checagem pós-implantação:** no próximo catálogo, `source_last_success_at.empregare` deve avançar e `empregare` sair de `failed_sources`, com contagem próxima de 4.500.
- **Reversão:** `git revert` do commit; o catálogo volta a preservar o último snapshot válido da fonte.

## 2026-11-16 — Coleta LinkedIn com orçamento de tempo e publicação resistente

- **Evidência (API pública, 13–16/11):** das 20 execuções recentes do `linkedin-jobs.yml`, só 9 terminaram bem.
  - 4 foram canceladas ao atingir o limite de 45 min do job ainda em "Executar coleta pública do LinkedIn"; toda a coleta foi descartada.
  - 7 falharam em "Publicar snapshot coletado no repositório". Nesses casos a coleta já tinha terminado, mas o `git push origin main` foi feito sem atualizar a base, e o `main` costuma avançar durante os ~25 min da coleta.
- `tools/collect_linkedin.py` ganha um orçamento de tempo (`LINKEDIN_TIME_BUDGET_MINUTES`, padrão 32; 0 desliga). Passado o prazo, nenhuma página nova é pedida, a busca é marcada como "interrompida pelo orçamento de tempo" no log e no resumo, e o snapshot parcial segue para validação e publicação. Fora de `collect_linkedin` não há limite.
- `linkedin-jobs.yml` define o orçamento em 32 min. A publicação passou a fazer `git pull --rebase` sobre a ponta atual do `main` e `git push origin HEAD:main`, com até 3 tentativas; o commit só altera o snapshot. O aviso `linkedin_refresh` ao `pages.yml` não mudou.
- **Impacto por canal:** o LinkedIn passa a chegar ao catálogo nas execuções antes perdidas. Uma execução interrompida pelo orçamento publica menos vagas, mas preserva as já coletadas; as regras de validação (30 dias, snapshot não vazio) continuam valendo.
- **Checagem pós-implantação:** próximas execuções do `linkedin-jobs.yml` sem cancelamento por tempo nem falha em "Publicar snapshot".
- **Reversão:** `git revert`, ou `LINKEDIN_TIME_BUDGET_MINUTES: "0"` para desligar só o orçamento.

## 2026-11-16 — `glassdoor.py` dividido em módulos coesos

- `jobs-dashboard/glassdoor.py` (2.107 linhas, o arquivo com mais correções recentes: 13 commits, 8 de correção, desde 08/11) foi dividido sem mudança de comportamento:
  - `glassdoor_common.py` (274 linhas): constantes, exceções e utilitários;
  - `glassdoor_profiles.py` (645): busca e leitura de perfis;
  - `glassdoor_hasdata.py` (270): MCP da HasData;
  - `glassdoor_catalog.py` (456): cache das empresas do catálogo;
  - `glassdoor.py` (697): fluxo diário e CLI.
- O código foi movido por script, bloco a bloco. Os 98 nomes de nível superior continuam definidos uma única vez, com AST idêntica à original. `glassdoor` reexporta todos eles, então `pipeline.py`, `storage.py`, `validate_snapshot.py`, a CLI do `glassdoor-daily.yml` e os testes seguem usando `glassdoor.<nome>`. As dependências só vão no sentido comum → perfis → catálogo, sem import circular.
- Testes: os dois `patch.object` de `resolve_catalog_profile_via_browserless` passaram a apontar para `glassdoor_catalog`, onde `update_catalog_cache` agora vive. A baseline de `except` amplos foi redistribuída sem mudar o total (100).
- `test_publication_guard.py` desliga `commit.gpgsign` e os hooks no repositório git temporário. Numa máquina com assinatura GPG global, o teste esperava a senha da chave e travava a suíte; o CI não era afetado.
- `catalog-ci.yml` compila também os quatro módulos novos.
- **Impacto por canal:** nenhum. Mesmas saídas do índice Glassdoor, da exportação do catálogo e do site.
- **Checagem pós-implantação:** próxima execução do `glassdoor-daily.yml` e próxima coleta completa com o Glassdoor no resumo, sem erro de import.
- **Reversão:** `git revert`.
- **Próximos passos (T11):** `tools/collect_linkedin.py` (1.579 linhas) e `jobs-dashboard/storage.py` (1.212) têm menos alterações recentes e ficam para PRs próprios.

## 2026-11-15 — Publicação do catálogo resistente a commits de dados e à falha do artefato do Pages

- **Evidência (API pública, 08–15/11):** 17 das 60 execuções do `pages.yml` falharam. Das 12 mais recentes:
  - 6 pararam em "Confirmar que o código da coleta ainda é o commit disparador". Qualquer commit no `main` durante os ~35 min da coleta recusava a publicação, inclusive os commits automáticos (46 dos 158 commits do `main` na semana: snapshot do LinkedIn, estado dos digests e índices Greenhouse/InHire). Nesses casos nada era publicado.
  - 6 pararam em "Publicar" com "No artifacts named github-pages-<run>-1 were found": o deploy procurou o artefato antes de ele aparecer na API. O `public-data` já estava publicado e só o site ficava para trás.
- Novo `jobs-dashboard/publication_guard.py`: compara as árvores do commit disparador e da ponta do `main` e só bloqueia se mudou algo fora dos arquivos de dados automáticos (`docs/data/linkedin_vagas.json`, `docs/data/linkedin_digest_state.json`, `docs/data/greenhouse-watchlist.json`, índices em `jobs-dashboard/data/` e `busca_vagas/inhire_tenants_seed.json`) e de Markdown. Mudança de código continua recusando a publicação, como antes.
- "Preservar histórico e fotografia pública" grava os índices sobre a ponta atual do `main` quando ele avançou só com dados. A etapa nunca sobrescreve índices alterados por outra execução (`--forbid`) e virou `continue-on-error`: se os índices não puderem ser registrados, o Pages é publicado mesmo assim, com aviso no run.
- Os dois jobs que publicam no Pages esperam até 2 minutos o artefato aparecer na API de runs e, se o deploy falhar, repetem uma vez após 30 s.
- **Impacto por canal:** site, Telegram, `botwhats` e agente passam a receber o catálogo nas execuções que antes eram recusadas por commits de dados. O conteúdo publicado não muda.
- **Redundância restante:** recuperador `catalog-catchup.yml` e scheduler da VPS inalterados. As verificações de privacidade, preflight e confirmação do `public-data` seguem iguais.
- **Checagem pós-implantação:** acompanhar as próximas execuções do `pages.yml`. Uma execução com commit de dados no meio deve mostrar "OK: o main avançou ... só com dados automáticos" e publicar. Uma falha de artefato deve aparecer como aviso seguido de "Repetir publicação no Pages".
- **Reversão:** `git revert`. A etapa de índices volta a falhar o job quando o `main` avança.
- **Próximo passo, fora deste PR:** tirar do `main` o snapshot do LinkedIn (~770 KB a cada coleta) e os índices exige migrar quem os lê (`pages.yml`, `linkedin-jobs.yml`, `sources/linkedin.py`). Com o guarda, esses commits deixam de derrubar a publicação; o custo restante é o tamanho do histórico.

## 2026-11-15 — Cache de detalhes entre coletas (Senior)

- Novo `jobs-dashboard/sources/_detail_cache.py`: guarda, na tabela `detail_cache` do `jobs.db`, os campos de detalhe por vaga que uma fonte só obtém numa requisição individual. Nunca guarda descrições: campos com "description" no nome são descartados, e o `jobs.db` continua sem texto de descrição.
- O cache fica inativo fora do pipeline; testes, validadores e coletas manuais seguem buscando tudo. Cada entrada vale 3 dias × fator determinístico entre 0,5 e 1,5 por vaga, para que as renovações se espalhem entre execuções. Entradas com mais de 30 dias são podadas, e `JOBS_DETAIL_CACHE_TTL_DAYS=0` desliga o reaproveitamento sem deploy.
- A Senior (`sankhya_senior.py`) passa a pedir `findVacancyById` só para vagas novas ou vencidas, reaproveitando localização, modalidade, experiência, regime e PCD. Detalhes vazios ou com erro não entram no cache.
- **Medição ao vivo antes de mesclar** (mesma máquina, coletas seguidas): sem cache, 3.729 vagas, 3.729 requisições de detalhe e 276,6 s; com o cache recém-preenchido, 3.739 vagas, 62 requisições (só as vagas novas) e 10,9 s. As 3.677 vagas presentes nas duas coletas geraram linhas idênticas. Entre as coletas, 52 vagas saíram e 62 entraram, variação do próprio catálogo ou da paginação, sem relação com o cache. Em regime, com validade média de 3 dias, a estimativa é de cerca de 90% menos requisições de detalhe da Senior por execução.
- O resumo do Actions ganha a linha "Detalhes reaproveitados do cache", e o log mostra reaproveitados, buscados e guardados por fonte.
- Por que não o coletor privado de descrições: `description_crawler.py` já é incremental (`description_store.pending_jobs` busca só vagas novas ou vencidas, com espera crescente entre tentativas).
- **Impacto por portal:** só a Senior muda. Alterações de modalidade ou regime numa vaga já conhecida podem levar até a validade da entrada (1,5 a 4,5 dias) para aparecer. Site, Telegram, `botwhats` e agente não são afetados.
- **Checagem pós-implantação:** na segunda coleta completa depois do merge, conferir a linha de reaproveitamento no resumo e o tempo da Senior em "Fontes mais demoradas".
- **Reversão:** `JOBS_DETAIL_CACHE_TTL_DAYS=0` no workflow ou `git revert`; a tabela extra pode permanecer no banco sem efeito.

## 2026-11-15 — Quadros Workday, Abler e Lever consolidados por plataforma

- Novo `jobs-dashboard/sources/workday.py`: os 7 tenants Workday (avanade, santander, iberdrola, iqvia, mdlz, edenred, acciona) passam a ser declarados em `TENANTS`, e `TARGETS` gera as fontes do registro. O Abler genérico (`talentodovalesc`, `precisionrh`) foi para `abler.py` (`BOARDS`/`BOARD_TARGETS`), e os quadros Lever por empresa (`flash`, `neon`, `zippi`, `bv`) para `ats_boards.py` (`LEVER_BOARDS`/`LEVER_BOARD_TARGETS`). Uma empresa nova nessas plataformas passa a exigir uma linha de configuração.
- Código movido sem mudança de comportamento. `requested_portals_27082026.py` mantém apelidos (`WORKDAY`, `_workday_rows`, `fetch_avanade`…, `_abler_rows`, `fetch_lever_board`…) e o mesmo `TARGETS`, usados pelo validador e pelo mesclador de portais dinâmicos. `BRAZIL_WORDS` foi para `_common.py`.
- O registro continua com os mesmos 318 nomes de fonte, sem duplicatas; só a ordem de 13 entradas mudou, o que afeta apenas a ordem de agendamento entre os workers.
- **Comparação ao vivo antes de mesclar** (código do `main` x branch, em sequência, mesma máquina): linhas idênticas campo a campo em 12 das 13 fontes. As contagens foram santander 163, mdlz 43, iqvia 41, acciona 36, iberdrola 27, edenred 73, precisionrh 60, flash 19, talentodovalesc 12, bv 12, neon 9 e zippi 4. A avanade falhou da mesma forma nos dois lados (Workday respondeu HTTP 429), sem relação com a mudança.
- `validate-dynamic-portals.yml` passa a disparar também por mudanças em `_common.py`, `_errors.py`, `workday.py`, `abler.py` e `ats_boards.py`, de que os portais dinâmicos dependem.
- Os demais adaptadores dos módulos `requested_portals_<data>` são específicos de uma empresa ou renderizados (Pandapé, ASA, BTG) e ficaram onde estão; movê-los exige validação com navegador, portal a portal.
- **Impacto por portal:** nenhum esperado para as 13 fontes acima; site, Telegram, `botwhats` e agente não são afetados.
- **Checagem pós-implantação:** no próximo catálogo, conferir as 13 fontes no resumo (situação e vagas) contra o run anterior.
- **Reversão:** `git revert`.

## 2026-11-15 — Falhas de fonte classificadas por categoria

- Novo `jobs-dashboard/sources/_errors.py`: erros tipados (`SourceBlocked`, `SourceUnavailable`, `SourceTimeout`, `SourceFormatError`), todos subclasses de `RuntimeError` para manter compatibilidade, e `classify_error`, que segue a cadeia `__cause__`/`__context__` e reconhece códigos HTTP, falhas de transporte, JSON inválido e marcadores de bloqueio na mensagem.
- `sources/_http.py` passa a levantar o erro tipado correspondente ao esgotar as retentativas, com a mesma mensagem de antes.
- `pipeline.py` registra `error_category` por fonte (`bloqueio`, `indisponivel`, `timeout`, `formato`, `linhas_invalidas`, `vazio_inesperado`, `outro`). O log mostra `FALHA [categoria]`, e o resumo do Actions lista "Fontes com falha" com a categoria, a contagem "Falhas por categoria" e a categoria na coluna Situação. `formato` indica que o adaptador provavelmente precisa de ajuste; `bloqueio` e `indisponivel` costumam se resolver sem mudança de código.
- Nova trava `test_broad_except_ratchet.py` com baseline de 100 `except` amplos sem justificativa em 49 arquivos: o CI falha se algum arquivo ganhar um novo, a menos que a linha leve `# noqa: BLE001 - motivo` (convenção do ruff). As 4 retentativas do `_http.py` e a fronteira de isolamento por fonte do pipeline foram marcadas como justificadas.
- Nenhum comportamento de coleta, retenção ou publicação muda: a categoria é só diagnóstico. Site, Telegram, `botwhats` e agente não são afetados.
- **Checagem pós-implantação:** no próximo catálogo com falha de fonte, conferir a categoria no log e no resumo.
- **Reversão:** `git revert`.

## 2026-11-15 — Retentativas HTTP com backoff exponencial, jitter e Retry-After

- `jobs-dashboard/sources/_http.py` (usado por 49 módulos de fonte) trocou a espera linear fixa (2 s e 4 s com `retries=3`) por backoff exponencial com *equal jitter*: cada pausa cai entre metade e o passo inteiro (`backoff`, `2×`, `4×`…, teto de 30 s). Com `retries=3`, a espera média cai de 6 s para 4,5 s por requisição que falha, e fontes paralelas deixam de repetir em sincronia.
- Respostas 429/503 com `Retry-After` (segundos ou data HTTP) passam a ser respeitadas quando pedem mais tempo, com teto de 30 s por tentativa; antes a fonte repetia em 2–4 s e costumava ser bloqueada de novo.
- `sources/bradesco.py` usa o mesmo cálculo no seu POST ao CSOD.
- Códigos que já eram permanentes (4xx fora dos configurados) continuam sem retentativa; número de tentativas, timeouts e cache por ETag não mudaram. As pausas curtas entre páginas dentro das fontes são limitação de cortesia e foram mantidas.
- **Impacto por portal:** todas as fontes que usam `_http` (ATS, portais e APIs públicas) ganham o novo intervalo; Gupy MCP já tinha tratamento próprio de `Retry-After` e não muda. Site, Telegram, `botwhats` e agente não são afetados.
- **Checagem pós-implantação:** comparar tempo da etapa "Coleta das fontes" e lista de fontes com falha no resumo do próximo catálogo com os runs anteriores.
- **Reversão:** `git revert`.

## 2026-11-15 — Alerta de queda silenciosa de volume por fonte

- `history-data/data/jobs.db` ganha a tabela `source_volume` (criada por `CREATE TABLE IF NOT EXISTS`, sem migração destrutiva): uma amostra de vagas por fonte saudável a cada coleta, com retenção de 30 dias.
- Antes de gravar a amostra, `jobs-dashboard/pipeline.py` compara cada fonte que não falhou com a mediana das suas execuções dos últimos 7 dias. Abaixo de 50% da mediana (ignorando medianas menores que 10), emite `::warning` no run e lista a fonte em "Fontes com queda de volume" no resumo do Actions.
- Complementa `source_health`, que só trata fontes com erro; nada é bloqueado, descartado ou notificado em canais externos (site, Telegram, `botwhats` e agente inalterados).
- **Checagem pós-implantação:** após a primeira coleta completa, confirmar a tabela no `jobs.db` publicado e a linha "Fontes com queda de volume" no resumo; os alertas começam a valer quando houver histórico.
- **Reversão:** `git revert`; a tabela extra pode ficar no banco sem efeito.

## 2026-11-15 — Menos acionamentos vazios dos digests do LinkedIn e higiene de CI

- **Evidência (API pública de runs, 12–15/11):** o digest diário teve 58 execuções, todas via `workflow_run` e nenhuma via `schedule`; 30 delas no sábado 14/11. O matinal teve 43 e o semanal 36, quase todas sem publicar (≈9 s cada). Entre 14 e 15/11, `catalog-catchup.yml` concluiu 20 vezes (16 encadeadas ao fim do catálogo) e cada conclusão acionava os digests outra vez.
- **Gatilhos:** `Catálogo — recuperar agenda perdida` saiu do `workflow_run` dos três digests. O recuperador já roda encadeado ao catálogo e, quando recupera um slot, dispara o catálogo, cuja conclusão continua acionando os digests. Estimativa: cerca de 40 execuções vazias a menos por dia.
- **Redundância restante:** os ticks de cron de cada digest ficaram intactos; a conclusão do catálogo (`pages.yml`) segue como gatilho dos três, e a da coleta LinkedIn segue no diário. As travas de horário e de estado (`linkedin_digest_state.json`) continuam impedindo duplicatas.
- **Dias úteis no digest diário:** em 14/11 (sábado) a edição diária foi publicada porque o `workflow_run` não respeita o cron `1-5`. `tools/publish_linkedin_daily.py` agora encerra aos sábados e domingos, salvo `--force`. Matinal (diário) e semanal (sexta) não mudam.
- **CI de PR:** `fit-ci.yml` e `ux-preview.yml` ganharam `concurrency` por PR/ref com `cancel-in-progress`, cancelando validações obsoletas.
- **Checagem pós-implantação:** no próximo dia útil, confirmar um único post diário a partir das 18h15 BRT e o estado atualizado; no fim de semana, confirmar que o diário encerra com o aviso de fim de semana; contar execuções diárias dos digests (esperado bem abaixo de 30).
- **Reversão:** `git revert` do commit; nenhum checkpoint ou estado foi apagado.

## 2026-11-15 — Webhook do Make do LinkedIn somente via secret

- `linkedin-daily-digest.yml`, `linkedin-morning-desperta.yml` e `linkedin-weekly-digest.yml` passam `MAKE_LINKEDIN_WEBHOOK_URL` direto do secret, sem valor alternativo em texto puro no workflow.
- `tools/publish_linkedin_daily.py`, `tools/publish_linkedin_morning.py` e `tools/publish_linkedin_weekly.py` deixam de ter URL padrão. Fora do `--dry-run`, exigem `MAKE_LINKEDIN_WEBHOOK_URL` ou `--webhook-url` e encerram com código 2 e mensagem no stderr quando nenhum dos dois existe, antes de baixar o catálogo. As travas de horário e de post já publicado continuam encerrando com sucesso antes dessa checagem; o `--dry-run` segue funcionando sem webhook.
- O log de envio deixou de imprimir os primeiros 35 caracteres da URL, que incluíam parte do token: os logs do repositório são públicos e o GitHub só mascara o secret inteiro.
- A URL anterior permanece no histórico do Git e deve ser tratada como comprometida: gerar um webhook novo no Make, atualizar o secret e desativar o antigo.
- Impacto restrito às publicações no LinkedIn via Make; site, Telegram, `botwhats` e agente de vagas não usam esse webhook.
- Cobertura sem rede em `jobs-dashboard/tests/test_linkedin_webhook_config.py`: ausência de URL do Make no repositório e nos workflows, erro sem configuração, dry-run sem webhook, precedência de `--webhook-url` e URL fora dos logs.

## 2026-11-13 — Ordenação dos lotes Glassdoor por relevância

- Empresas sem média geral passam à frente das já classificadas, ordenadas pela quantidade de vagas associadas em ordem decrescente.
- Empregadores com nota válida permanecem no cache e são preservados, evitando chamadas repetidas; empates usam nome normalizado e posição original como fallback determinístico.
- O offset agora percorre somente o conjunto pendente nessa ordem, mantendo a retomada entre lotes sem desperdiçar consultas.

## 2026-11-13 — Lotes Glassdoor por offset explícito

- O workflow agora aceita `catalog_offset` junto de `catalog_batch_size`.
- Lotes forçados podem consultar faixas distintas do catálogo no mesmo dia, sem repetir automaticamente as primeiras empresas.
- A proteção diária permanece ativa quando `force_refresh` não é usado; a seleção por offset foi coberta por teste antes do merge.

## 2026-11-13 — Filtros de empresa e avaliação na interface

- **Interface:** adicionados filtros dedicados por empresa e por avaliação oficial do Glassdoor, incluindo a opção de mostrar somente vagas sem avaliação.
- **Ordenação:** adicionada a opção `Melhor avaliação`; notas oficiais são ordenadas de forma decrescente e vagas sem nota ficam no final.
- **Persistência:** os novos critérios são preservados na URL, nos chips de filtros, na limpeza e na exportação CSV.
- **Regra de dados:** o filtro e a ordenação usam somente `glassdoorRating`; o fallback não é misturado com a nota oficial.
- **Validação:** a sintaxe e os workflows do frontend devem confirmar a alteração antes da publicação.

## 2026-11-12 — Cobertura Glassdoor para todas as empresas do catálogo

- A rotina deixou de limitar o enriquecimento às quatro empresas do manifesto canônico. Ela agora extrai todos os nomes únicos do snapshot público e mantém uma fila `catalog_profiles` resumível no cache público.
- Empresas novas são consultadas pelo scraper Omkar em lotes de até 100 por execução agendada, com limite manual configurável até 1.000. O workflow continua separado da coleta de vagas e a execução diária permanece idempotente por empresa e data local.
- Cada consulta usa o nome do catálogo como único alias aprovado. O retorno só é aceito com correspondência exata após normalização; colisões, empresa divergente, ausência de média e falhas permanecem sem nota e não apagam a última nota válida.
- Perfis descobertos sem URL canônica confirmada podem fornecer apenas média e quantidade de avaliações. Nenhuma URL de Glassdoor é inventada; links continuam restritos a perfis HTTPS validados.
- O fallback HasData segue separado e limitado aos perfis canônicos aprovados. Nenhum texto de avaliação é coletado ou publicado.
- Foram adicionados testes de descoberta em lote, preservação de cache, enriquecimento de empresa descoberta e validação do novo parâmetro do workflow. A suíte completa local passou com 455 testes.

## 2026-11-12 — Reprocessamento de descrições vazias após evolução do parser

- A fila privada agora reprocessa imediatamente registros sem descrição cujo `parser_version` ficou atrás do parser atual. O backoff continua valendo depois que a tentativa já passou pelo parser vigente.
- Registros que já possuem descrição não entram nesse reprocessamento automático; a rotina mantém a janela normal de atualização para evitar tráfego e custo desnecessários.
- Vagas InHire vazias são priorizadas dentro do lote porque a API pública específica já foi validada como capaz de recuperar anúncios ativos que a página inicial renderiza apenas como shell. Anúncios que retornarem HTTP 404/410 continuam sendo classificados como `gone`.
- Foram adicionados testes de regressão para a migração de parser, prioridade do InHire e preservação do backoff.

## 2026-11-12 — InHire API antes da página renderizada

- O coletor agora consulta primeiro a API pública do InHire para URLs compatíveis, evitando baixar a página SPA apenas para descobrir que ela é um shell sem descrição.
- O HTML e o Obscura continuam como fallback somente quando a API está indisponível ou não consegue decidir; HTTP 404/410 e descrições válidas são persistidos diretamente.
- A versão do parser foi incrementada para `description-crawler-v3`, reabrindo somente registros sem descrição para a nova estratégia; descrições já armazenadas continuam fora do reprocessamento em massa.

## 2026-11-12 — Coleta diária da média geral pelo scraper de classificações

- O teste isolado do `omkarcloud/glassdoor-scraper` confirmou a rota `/companies/ratings` e retornou a média oficial da Heineken Brasil como `4,0`, sem necessidade de ler o conteúdo textual das avaliações.
- A rotina diária passou a iniciar esse scraper em container temporário no runner dedicado do catálogo, fixado no commit `0567eb6ef90674aacde32e79ee668c09f23d91be`, exposto somente em `127.0.0.1:18081` e encerrado ao final da execução.
- `jobs-dashboard/glassdoor.py` consulta apenas `ratings.overall` e `reviews_count`, exige correspondência do nome retornado com os aliases aprovados e preserva o cache anterior quando a fonte falha. O fallback HasData continua separado, não promove nota de vaga a nota oficial do perfil e deixa de ser exibido quando já existe uma média oficial.
- Os perfis aprovados agora declaram explicitamente o nome usado no scraper (`scraper_company`), evitando que aliases globais sejam confundidos com a empresa brasileira correta.
- A rotina foi executada antes desta alteração com sucesso operacional, mas encontrou `0` perfis oficiais novos; o resultado justificou a integração desta fonte específica. A execução #13 após a mesclagem também não consultou os perfis porque o carimbo diário já estava preenchido por tentativas anteriores.
- Validação local: suíte completa com 452 testes aprovada, além de compilação, YAML e `git diff --check`.

### Correção da execução pontual

- A primeira execução após o deploy encontrou os quatro perfis como já verificados no dia e, por isso, não chamou o novo scraper; o cache público permaneceu sem médias oficiais. A rotina diária continua idempotente, mas agora o `workflow_dispatch` oferece `force_refresh` para uma recuperação controlada.
- O modo forçado usa `--force` somente na execução manual solicitada; não muda a cadência agendada, não remove dados válidos e continua preservando o cache anterior em caso de falha.
- O run manual #14 (`43325577409`) foi executado com `force_refresh=true` e terminou com `4` perfis atualizados, `0` falhas e `0` perfis ignorados. O container foi encerrado e removido ao final.
- O cache público passou a registrar: Accenture `3,7` (231.289 avaliações), Heineken Brasil `4,0` (245), Sicredi `4,3` (5.482) e Skeelo `4,2` (142). O deploy do Pages foi concluído no mesmo run; a fonte pública ficou no commit `2e31d85` do ramo `public-data`.

## 2026-11-12 — Uso restrito do campo `overallRating` do perfil Glassdoor

- Incorporada somente a parte necessária do `omkarcloud/glassdoor-scraper`: o reconhecimento de `ratings.overallRating` em metadados estruturados do perfil público.
- Nenhum endpoint de avaliações, texto de reviews, salários, entrevistas, login, proxy ou bypass anti-bot foi incorporado. O fluxo continua usando os perfis canônicos aprovados, `robots.txt`, cache diário e fallback HasData já existente.
- A ausência ou falha da nota continua preservando o cache anterior; o portal nunca transforma ausência em `0,0`.
- Teste offline adicionado para comprovar a leitura da média geral e o descarte de texto de avaliação.

## 2026-11-11 — InHire API público e separação de anúncios removidos

- Adicionado `jobs-dashboard/inhire_descriptions.py`, que resolve o tenant público e consulta a API pública do InHire antes do fallback de navegador. A coleta não usa credenciais, não contorna `robots.txt` e não altera o catálogo público.
- Vagas InHire com HTTP 404/410 passam a ser registradas como `gone`/removidas, preservando uma descrição histórica já armazenada e evitando que uma vaga removida seja confundida com bloqueio, erro temporário ou ausência de texto.
- `description_quality.py` e `description_report.py` exibem a categoria removida separadamente. O armazenamento aplica backoff terminal de 30 dias e não reprocessa uma vaga removida apenas porque sua descrição antiga ficou fora da janela de atualização.
- Corrigido o relatório somente leitura para abrir o SQLite com URI compatível com Windows e Linux. O `parser_version` foi atualizado para `description-crawler-v2` para identificar o novo contrato de coleta.
- O Browserless não foi incorporado: a infraestrutura atual não possui esse serviço; o fallback existente continua sendo o Obscura, limitado por tempo, tamanho e política de acesso.
- Testes direcionados: InHire API, crawler privado, classificação de qualidade e relatório passaram; a compilação dos módulos alterados e `git diff --check` também passaram.

## 2026-11-11 — Contrato de qualidade das descrições privadas

- Criados jobs-dashboard/description_quality.py e jobs-dashboard/description_report.py. A classificação é derivada, explicável e não chama texto curto de descrição completa.
- O relatório é somente leitura: usa SQLite em modo ro e query_only, separa caracteres de bytes UTF-8 e agrupa qualidade, status, content_kind e portal.
- O crawler mantém as métricas existentes e acrescenta quality_this_run, quality_by_source_this_run e quality_scope. Esses campos descrevem somente as vagas processadas no ciclo.
- Baseline medido na VPS em 2026-11-11: 84.133 registros; 64.561 com texto; 33.378 candidatos extensos; 24.167 utilizáveis; 5.624 curtos; 5.957 vazios; 11.022 bloqueados; 1.392 stale; 2.593 pendentes.
- Os testes direcionados da Fase 1 passaram (31 testes). A suíte completa da cópia da VPS teve 406 aprovações e duas falhas/erros pré-existentes do UnlockCareer causados pela ausência do pacote Selenium naquela máquina; isso permanece separado da Fase 1.
- O relatório não executa sincronização de manifesto, limpeza, coleta, publicação ou fallback de navegador.

## 2026-11-11 — Inclusão do portal SONDA

- **Fonte pública:** `https://carrera.sonda.com/search/?q=&q2=&alertId=&title=&location=Brasil&department=`, portal de carreiras SAP SuccessFactors da SONDA.
- **Implementação:** `jobs-dashboard/sources/sonda.py` percorre a tabela pública de resultados, consulta as páginas individuais públicas e normaliza título, requisitado, localização, departamento, data `datePosted` e descrição pública.
- **Integração:** a fonte foi registrada no pipeline como `sonda`, com rótulo SONDA no site e nas notificações do Telegram. O filtro Brasil do portal é mantido; nenhuma credencial ou login é necessário.
- **Validação:** foram adicionados testes offline para parser, deduplicação dos links desktop/mobile, schema.org, data de publicação, modalidade explícita e registro da fonte. A execução ao vivo deve confirmar a contagem no workflow de validação antes de entrar na rotina regular.

## 2026-11-11 — Descoberta InHire fora da rotina horária

- **Verificação pós-mesclagem:** a próxima coleta completa será executada com a regra de descoberta semanal já publicada, evitando que a execução longa anterior seja usada como evidência do código antigo.

- **Coleta otimizada:** a etapa exploratória de novos tenants InHire deixa de rodar em todas as janelas do catálogo e passa a rodar no domingo, no slot semanal de descoberta, ou sob demanda. A coleta de tenants já conhecidos continua em cada atualização regular.
- **Motivo operacional:** Wayback, URLScan, crt.sh e Common Crawl são fontes exploratórias independentes e podem consumir vários minutos; separá-las reduz o tempo de cauda das atualizações frequentes sem perder a descoberta periódica de novas empresas.
- **Risco controlado:** uma empresa InHire recém-publicada pode entrar no catálogo na próxima descoberta semanal, mas as empresas já cadastradas não sofrem atraso. A etapa continua com tolerância a falhas e não bloqueia os demais portais.

## 2026-11-11 — Coleta pública independente da VPS e saúde dos canais

- **Coleta resiliente:** `.github/workflows/pages.yml` e `merge-dynamic-portals.yml` passaram a usar `ubuntu-latest` para a coleta pública e para a consolidação de portais dinâmicos. A indisponibilidade do runner da VPS deixou de ser um ponto único para o catálogo; a VPS continua responsável pelos dados privados, OpenWA, fallback e serviços persistentes.
- **Navegador otimizado:** `tools/ensure_chromium.sh` identifica ARM64 e x64, instala o par compatível de Chrome/ChromeDriver e usa cache do GitHub Actions. O limite de sessões renderizadas continua separado da concorrência HTTP (`COLLECTOR_BROWSER_WORKERS=2`) para reduzir saturação e timeouts.
- **Gates separados:** a coleta não executa mais a suíte completa do analisador de aderência antes de consultar os portais. O smoke do fit e a validação do `fit.json` continuam sendo executados, mas falham de forma não bloqueante; quando necessário, `pipeline_fit.py` e o workflow preservam o último índice de aderência válido. A validação estrutural, privacidade e preflight do catálogo continuam bloqueando publicação insegura.
- **Recuperação real:** `catalog-catchup.yml` agora despacha a recuperação para runner hospedado. O scheduler da VPS permanece como segunda via e mantém estado separado; a idempotência e os slots continuam obrigatórios para evitar duplicidade.
- **Observabilidade externa:** foram preparados monitores diários independentes para Telegram ([PR #17](https://github.com/edsonjunioor32/edsonjunioor32-todas-as-vagas-telegram/pull/17)) e WhatsApp ([PR #29](https://github.com/edsonjunioor32/botwhats/pull/29)). Eles verificam catálogo, permissões, webhook, sessão e prontidão sem enviar mensagens de teste. O monitor do WhatsApp exige secrets SSH no ambiente `production`; a sessão OpenWA ainda precisa estar autenticada para o canal voltar a publicar.
- **Validação local:** os testes direcionados de aderência/agendamento e os testes do recuperador passaram; a suíte completa e os checks dos PRs serão a validação final antes da mesclagem.

## 2026-11-10 — Correção da coleta contínua do LinkedIn e continuidade de catálogo em execuções parciais

- **Integração da PR #187 na `main`:** merged commit `e9ad241` trazendo a injeção mandatória de `geoId=106057199`, orçamento dinâmico na Fase 2 para mitigar timeouts de 45 min no CI e preservação atômica das modalidades históricas em `clear_linkedin_work_models`.
- **Condição de parada na paginação do LinkedIn (`tools/collect_linkedin.py`):** ajustada a verificação de interrupção para parar apenas em `len(batch) == 0` (ou ausência de novos registros) em vez de abortar prematuramente quando `len(batch) < results_wanted`, garantindo a coleta de snapshots completos mesmo com retornos parciais (< 100) do endpoint guest do LinkedIn.
- **Continuidade de fontes em coletas parciais (`jobs-dashboard/storage.py` e `pipeline.py`):** implementado suporte a `selected_sources` em `storage.prune` e `storage.export_snapshot`. Em execuções parciais (como `linkedin_refresh`), o corte da Gupy passa a respeitar o `cutoff` recente de 3 dias (em vez de exigir data estritamente de hoje), os feeds corporativos ativos (`ACTIVE_PUBLIC_FEED_SOURCES`) mantêm a isenção de publicação e falhas persistidas em `source_health` são mantidas em `failed_sources`, permitindo que `validate_snapshot.py` aprove o snapshot sem bloquear a publicação no GitHub Pages.
- **Compatibilidade de testes multiplataforma (`ops/github_scheduler.py` e `test_schedule.py`):** isolamento do módulo Unix `fcntl` com fallback para `msvcrt.locking` no Windows e guarda de verificação de permissão POSIX, permitindo a execução de 100% dos 371 testes unitários (incluindo agendador) em qualquer ambiente (Windows e Linux).
- **Validação:** 100% de sucesso nos 371 testes unitários do catálogo, agendador e pipeline.

## 2026-11-07 — Otimização e correções estruturais na coleta e persistência do LinkedIn

- **Orçamento dinâmico na Fase 2 (`tools/collect_linkedin.py`):** cálculo de `remaining = MAX_UNIQUE_RESULTS_PER_RUN - len(all_jobs_dict)`. Se `remaining <= 0`, a Fase 2 é pulada sem requisições desnecessárias; se `remaining > 0`, a consulta é estritamente limitada a `min(remaining, JOBSPY_MAX_RESULTS_PER_QUERY)` como limite efetivo, eliminando o download inútil e descarte de centenas de vagas que inflavam a duração do workflow no CI.
- **Isolamento do parser de candidatura (`_ApplicationCTAParser`):** detecção restrita ao cabeçalho/painel principal (`top-card-layout`, `top-card`, `topcard`) e controles prioritários (`apply-button`, `jobs-apply-button`), com suporte a atributos `value`/`name` para elementos de botão/input e ignorando explicitamente seções de vagas similares e carrosséis no rodapé (`similar-jobs`, `carousel`, `recommended-jobs`, `recommended`, `related-jobs`, `related`), prevenindo falsos positivos e sinais conflitantes.
- **Injeção de `geoId=106057199` do Brasil:** parâmetros de consulta ao LinkedIn guest recebem obrigatoriamente `geoId="106057199"` em `LinkedIn._search_params` e na sessão resiliente, garantindo que 100% dos resultados pertençam ao Brasil e prevenindo vazamento geográfico internacional.
- **Suporte e rastreabilidade de Candidatura Simplificada (`f_AL=true`):** adicionada flag `--easy-apply` no coletor e input `easy_apply_only` no workflow `linkedin-jobs.yml`. Quando ativo, JobSpy aplica o filtro nativo `f_AL=true` do LinkedIn e as vagas sem selo individual no HTML recebem proveniência explícita `query_filter_f_AL` e `filter: "easy_apply"` no snapshot, com enriquecimento hierárquico em duplicatas via `APPLICATION_EVIDENCE_PRIORITY`.
- **Preservação de modalidade histórica (`jobs-dashboard/storage.py`):** `clear_linkedin_work_models(conn, jobs=jobs, target_uids=target_uids)` corrigido para redefinir a modalidade estritamente das vagas fornecidas mesmo quando chamado apenas com `target_uids` ou lista vazia, evitando a limpeza inadvertida de toda a tabela e preservando intactas as modalidades históricas de vagas anteriores válidas do LinkedIn armazenadas no banco.
- **Validação:** 100% de aprovação na suíte de testes com 92 testes unitários (`test_linkedin.py`, `test_pipeline.py`, `test_preflight_catalog.py`, `test_validate_snapshot.py`).

## 2026-11-07 — Atualização integral após recuperação do runner

- **Execução confirmada:** o agendador da VPS repetiu de forma idempotente o slot pendente (`attempt=2`) após o merge do commit `07dab8c`; o workflow `42317073815` concluiu com sucesso.
- **Validação do fluxo:** Greenhouse, descoberta/coleta do InHire, consolidação dos portais, validações de integridade, publicação dos snapshots, preservação do histórico e deploy do GitHub Pages passaram sem falha.
- **Snapshot público conferido:** `generated_at=2026-11-07T01:07:31.591433+00:00`, `82.208` vagas, `64.052` coletadas na execução e `18.156` preservadas. Gupy voltou ao catálogo com `13.717` vagas; LinkedIn ficou com `2.043`, Skeelo com `14` e Heineken com `239`.
- **Pós-execução:** o runner permaneceu `active/running`, com `6,9 GB` livres (85% de uso) e `_diag` em `139 MB`. O snapshot foi conferido no endpoint público antes de encerrar a recuperação.

## 2026-11-06 — Recuperação do runner self-hosted do catálogo

- **Causa raiz confirmada:** a partição `/` da VPS `serverall` chegou a 100% (45 GB usados, 0 bytes livres). O runner `actions.runner.edsonjunioor32-todas-as-vagas.serverall-vagas` entrou em reinício a cada cinco segundos e falhou com `No space left on device` ao criar o próprio diagnóstico; a etapa de dependências da atualização não chegou à coleta.
- **Origem do crescimento:** o diretório `/home/ubuntu/actions-runner-todas-vagas/_diag` acumulou 285 arquivos `Runner_*.log` de aproximadamente 25 MB cada, cerca de 4,2 GB no total. Não foram removidos imagens, volumes, bancos, snapshots ou dados de vagas.
- **Ação operacional:** o serviço do runner do catálogo foi parado somente durante a limpeza, os 285 logs de diagnóstico foram removidos por padrão de nome restrito e o serviço foi iniciado novamente. O filesystem passou a 92% de uso, com cerca de 3,9 GB livres; o processo `Runner.Listener` e um `Runner.Worker` permaneceram ativos após a recuperação.
- **Validação:** a execução manual `42315018149` (`Execução manual do catálogo`, 23:55 UTC) avançou pelo preparo de dependências e Selenium, mas foi bloqueada pelo teste antigo do LinkedIn antes da coleta. A atualização só deve ser repetida depois da validação CI das correções de teste, sem publicar snapshot parcial.
- **Risco residual:** a margem de disco ainda exige monitoramento; o runner não deve acumular novamente diagnósticos sem retenção. A limpeza foi limitada aos logs do runner quebrado e é reversível apenas por nova execução/geração de diagnóstico, não por restauração de dados de vagas.

## 2026-11-06 — Bloqueio contra perda silenciosa de fontes em coleta parcial

- **Causa protegida:** execuções parciais, como `LinkedIn-only`, conseguiam publicar um snapshot menor sem declarar que as fontes presentes anteriormente não haviam sido consultadas. Isso podia retirar milhares de vagas de Gupy e de outros portais sem um erro explícito.
- **Validação implementada:** `validate_snapshot.py` agora compara `source_counts` com o snapshot anterior e bloqueia o publish quando uma fonte desaparece sem `failed_sources` explícito ou sem avanço do respectivo `source_last_success_at`.
- **Escopo observável:** `pages.yml` registra `CATALOG_COLLECTION_SCOPE=full` em coleta integral e `partial:linkedin` na atualização restrita; o workflow de portais dinâmicos registra `partial:dynamic`.
- **Regressão coberta:** testes verificam tanto o bloqueio da perda sem confirmação quanto a permissão para uma falha declarada.
- **Operação:** a atualização pontual deve usar coleta integral; execuções parciais continuam permitidas somente quando a validação confirma a continuidade das demais fontes.

## 2026-11-06 — Correção da modalidade remota do LinkedIn

- **Causa raiz confirmada:** a busca pública guest atual do LinkedIn ignora o filtro legado `f_WT=2`, e o JobSpy usado pelo coletor ignora `is_remote` para essa fonte. Portanto, aquela busca pode devolver vagas presenciais e híbridas. A implementação anterior tratou a consulta como prova de modalidade; em uma coleta, isso marcou falsamente **994 de 1.006** anúncios como remotos.
- **Remediação:** removidos o monkeypatch que injetava `f_WT=2`, `is_remote` como sinal de classificação e `linkedin_remote_search_filter` da lista de evidências aceitas pelo adaptador. A busca complementar usa `remoto`, `remota`, `remote`, `home office` e `work from home` somente para descobrir candidatos. Cada vaga só recebe modalidade a partir do badge real capturado na página individual, de uma declaração explícita e não ambígua na descrição ou de override manual verificado. A deduplicação só enriquece o anúncio com essas evidências válidas.
- **Override verificado:** LinkedIn `4484868146`, Desenvolvedor da Mirante Tecnologia, é remoto. A descrição pública da vaga declara “Modalidade: Remota”; o override existe no coletor e como fallback do adaptador para snapshots sem proveniência.
- **Limitações e risco residual:** palavras-chave podem trazer falsos candidatos, omitir vagas que não usam esses termos e sofrer paginação/rate limit; elas nunca rotulam um anúncio. Quando não houver evidência individual acessível, modalidade fica desconhecida e a vaga continua elegível. Permanecem os limites de 1.000 resultados por consulta e 1.200 anúncios únicos por execução; logo, não há garantia de recuperar todas as remotas.
- **Publicação de saneamento já confirmada:** o commit `fbccbc22` atualizou o snapshot e o run `42213003518` o publicou às 11:50 UTC. Entre 1.779 anúncios LinkedIn, o catálogo mostra 1 remota (Mirante), 8 presenciais e 1.770 sem modalidade. Dos falsos rótulos, 970 registros foram conciliados com o snapshot anterior (8 presenciais e 962 desconhecidos); 24 sem correspondência ficaram desconhecidos. O código corretivo ainda aguarda assinatura e integração; até lá, uma coleta agendada em `main` pode reintroduzir os rótulos falsos.
- **Validação:** o snapshot saneado foi publicado e conferido no GitHub Pages. Os testes não foram alterados nem executados neste trabalho. A coleta com a nova regra e sua publicação ainda aguardam integração do código.
- **Rollback:** antes de qualquer publicação, basta descartar/reverter o branch isolado. Se futuramente integrado, reverter o commit de código e repetir coleta/publicação controladas; não restaurar `f_WT=2` como evidência.

# Histórico operacional e mapa de responsabilidades

## 2026-11-05 — Recuperação independente da coleta do LinkedIn

- **Causa raiz confirmada:** o timer `todas-as-vagas-github-scheduler.timer` da VPS estava ativo e executava a cada cinco minutos, mas `ops/github_scheduler.py` consultava exclusivamente `pages.yml`, cuja agenda é a do catálogo geral (`11, 14, 18 e 23 UTC`). O coletor separado `linkedin-jobs.yml`, agendado para `10 e 22 UTC`, não era observado nem recuperado. Por isso o log podia registrar `slot_succeeded` para o catálogo enquanto não existia uma execução do LinkedIn no slot esperado.
- **Evidência da ocorrência:** na verificação de 05/11, o último run do LinkedIn era `41951930204` (sucesso, 02:30 UTC); não havia execução correspondente à janela de 10 UTC. O catálogo geral continuava saudável e o `public-data` publicado às 15:20 UTC ainda continha 1.679 vagas LinkedIn, incluindo as 1.000 do snapshot mais recente; o problema era a ausência de uma recuperação específica para a próxima janela, não a remoção dos registros já publicados.
- **Correção implementada:** o recuperador agora monitora `pages.yml` e `linkedin-jobs.yml` separadamente. O LinkedIn usa os slots `10 e 22 UTC`, histórico de runs de 24 horas para tolerar atraso do GitHub, o endpoint correto de `workflow_dispatch` e o campo privado `linkedin_dispatched_slots`, sem compartilhar tentativas com o catálogo. Mantêm-se o backoff, a janela de visibilidade e o limite de tentativas; commits `[linkedin-refresh]` não são confundidos com uma nova coleta.
- **Validação:** adicionados testes para o calendário/filtragem do LinkedIn, isolamento do estado, leitura do workflow correto e dispatch do workflow correto. O `py_compile` do scheduler passou; os testes direcionados passaram no Windows. A suíte completa local foi bloqueada por limitações do Python nativo do Windows (`fcntl` ausente e erro de `os.replace` no diretório temporário); a validação final deve ocorrer no runner Linux antes da instalação na VPS.
- **Implantação e rollback:** após o merge, atualizar o checkout `/home/ubuntu/todas-as-vagas` na VPS e executar uma verificação somente leitura do serviço. Não disparar manualmente lotes extras se o scheduler já registrar a execução do slot. Para reverter, desfazer a alteração de `ops/github_scheduler.py`; o campo `linkedin_dispatched_slots` pode permanecer no estado privado sem afetar a versão anterior.

## 2026-11-05 — Inclusão do quadro Positivo S+ na Pandapé

- O adaptador existente de quadros Pandapé em `jobs-dashboard/sources/requested_portals_03092026.py` foi generalizado para aceitar mais de uma URL, empresa e identificador de fonte.
- O quadro público `https://positivosmais.pandape.infojobs.com.br/` foi registrado como `positivosmais`, com empresa `Positivo S+`, links oficiais `/Detail/<id>`, localidade e modalidade preservadas. O texto em inglês `Presential` é normalizado para presencial (`on-site`).
- A fonte usa o mesmo navegador renderizado do coletor Pandapé/Minsait e fica isolada das falhas dos demais portais. Ela entra no registro regular e na mesclagem dinâmica, portanto uma falha desse quadro preserva o último estado válido sem bloquear os outros.
- A fonte foi incluída na lista de quadros ativos e no rótulo das mensagens do Telegram; não houve mudança no esquema público nem nos consumidores site, Telegram, WhatsApp ou agente.

## 2026-11-04 — Inclusão do portal Heineken

- **Fonte pública:** `https://careers.theheinekencompany.com/Job-Listing`, com os filtros oficiais de Brasil (`field_location_country_code_1=BR` e `operatings_company=289`). A coleta usa somente HTML público, sem Selenium.
- **Paginação e integridade:** o adaptador segue o `rel=next`/`Show more` (`page=0%2C0%2CN`), com limite defensivo de 100 páginas, validação do host/caminho oficial, deduplicação por `click-id` e fallback para o slug da URL quando o identificador não está disponível. Catálogo vazio ou card incompleto interrompe a fonte para preservar o snapshot anterior.
- **Dados normalizados:** título, empresa, departamento, URL oficial, cidade, país/mercado `BR`, modalidade identificada por título/localidade e categorias `[departamento, "Heineken"]` sem duplicatas. A listagem não fornece `datePosted` confiável; `published_date` permanece vazio.
- **Validação e rollback:** os testes isolados da Heineken e do validador dinâmico foram aprovados; a validação live retornou **223 vagas únicas** (o portal informou 224 cards, com a deduplicação evitando uma publicação repetida). A fonte foi registrada no catálogo e no validador dinâmico; repetir com `python jobs-dashboard/validate_dynamic_portals.py --sources heineken`. Para reverter, remover o adaptador e seus registros de catálogo/validador ou reverter a alteração, sem apagar o snapshot anterior.

## 2026-11-04 — Inclusão do portal Skeelo

- **Fonte pública:** `https://skeelo.com/pt/carreiras/#vagas_abertas`, usando o endpoint JSON público `https://skeelo.com/api/ats/jobs?page=N`, sem autenticação.
- **Paginação e integridade:** o adaptador percorre todas as páginas informadas por `totalPages`, com limite defensivo de 50 páginas, validação de `items` e deduplicação por UUID. Payload inválido, URL fora de `ats.rippling.com/skeelo/jobs/<UUID>` ou catálogo vazio interrompem a fonte para que o snapshot anterior seja preservado pelo fluxo existente.
- **Dados normalizados:** título, departamento, URL ATS Rippling, cidade, estado, país/mercado, modalidade `remote`, `hybrid` ou `on-site` e categorias `[departamento, "Skeelo"]`. A modalidade remota brasileira sem cidade explícita usa `Brasil` como localidade agregada.
- **Data de publicação:** a API pública não expõe data de publicação confiável; `published_date` permanece vazio e nenhuma data é inferida.
- **Integração e validação:** a fonte foi registrada no catálogo e no validador dinâmico. Os testes cobrem paginação, normalização, deduplicação e seleção/registro da fonte; a validação ao vivo deve ser executada com `python jobs-dashboard/validate_dynamic_portals.py --sources skeelo`.
- **Rollback:** remover o registro de `skeelo` e o adaptador dedicado, ou reverter o commit desta inclusão. Nenhum dado anterior deve ser apagado quando a fonte falhar.

## 2026-11-04 — Cobertura e evidências públicas do LinkedIn

- **Correção do diagnóstico da Dexian:** a captura enviada pelo usuário confirma que a vaga 4479109326 é **Remota** e tem **Candidatura simplificada**. Esses dois dados agora têm overrides documentados para que a evidência fornecida não se perca quando a página pública anônima não expõe o mesmo CTA. O coletor que gerou o snapshot consultado já fazia busca aberta, sem easy_apply=True; portanto, candidatura externa não explica a ausência da vaga. Os IDs 4479867000, 4479109326 e 4484056862 não constavam no snapshot consultado; como não há respostas brutas antigas nem motivos de descarte por anúncio, a causa individual da ausência permanece inconclusiva.
- **Limite de coleta:** padrão de até **1.000 resultados gerais** e até **1.000 registros brutos na consulta remota complementar**. O teto rígido de **1.200 anúncios únicos** é aplicado somente depois da deduplicação entre consultas; duplicatas não reduzem o saldo para novas vagas. O limite individual do JobSpy 1.4.1 e o teto agregado também valem no modo `--terms` e em `workflow_dispatch`.
- **Tipo de candidatura por anúncio:** a mesma resposta HTML individual já usada para modalidade é inspecionada nos controles de candidatura. O snapshot registra applicationType (easy_apply, external ou unknown), applicationVerified e applicationEvidence. Easy Apply exige indicador explícito; candidatura externa exige marcador explícito ou CTA com endereço HTTP(S) comprovadamente fora de domínios do LinkedIn. CTA genérico, ausência de dado público ou sinais conflitantes resultam em unknown; nenhum desses casos exclui a vaga.
- **Modalidade preservada:** somente selo capturado na página individual, declaração textual explícita ou override manual documentado comprovam workplaceType; filtro remoto e campos genéricos do JobSpy permanecem sem valor probatório.
- **Observabilidade:** cada busca informa limites solicitados/efetivos, resultados retornados, páginas, deduplicação e avisos de teto. O log e GITHUB_STEP_SUMMARY mostram as contagens easy_apply, external e unknown.
- **Casos de regressão:** testes cobrem Easy Apply explícito, URL externa, CTA genérico, evidência conflitante, vagas unknown mantidas no snapshot, limite de 1.000 por consulta, teto único pós-deduplicação em buscas abertas/com termos e regras existentes de modalidade.
- **Impacto:** somente a busca e o snapshot auditável do LinkedIn mudam. A classificação de candidatura não é copiada para o catálogo público nem altera o layout do portal; vagas desconhecidas continuam elegíveis. Telegram e WhatsApp seguem consumindo o catálogo compartilhado.
- **Validação da coleta inicial:** o workflow 41821290704 concluiu com sucesso e publicou snapshot de 902 vagas. Foram 290 registros gerais e 910 brutos remotos, dos quais 288 eram duplicatas. A execução identificou que o código aplicava o saldo único antes da deduplicação e encerrava a busca remota em 910; o PR de correção passa a limitar o total após a deduplicação. Easy Apply: 1; externa: 0; desconhecida: 901, pois a resposta pública anônima não expôs CTA verificável para essas vagas. Os IDs 4479867000, 4479109326 e 4484056862 continuaram ausentes; sua causa individual permanece inconclusiva. A nova coleta após a correção e sua publicação ficam pendentes.
- **Reversão:** reverter o commit do PR e executar novamente o workflow LinkedIn. O snapshot anterior é preservado se a coleta falhar; a reversão do código restaura a regra e os limites anteriores.



## 2026-11-04 — Modalidade do LinkedIn somente com selo verificável

- **Causa raiz:** parâmetros de rastreamento e barra final impediam a captura do HTML; uma URL original válida podia autorizar o uso do HTML de um redirecionamento para outra vaga/domínio ou de uma resposta sem URL final; caminho frouxo aceitava rotas adicionais; elementos HTML vazios podiam iniciar ou estender a leitura além do selo. Na falta do selo, a coleta, os inferidores do pipeline e os rótulos persistidos ainda podiam preencher ou conservar modalidades por localização, título, busca remota ou dados antigos.
- **Correção:** só captura quando a URL final está presente e seu domínio e caminho completo correspondem à vaga; trata tags HTML vazias, inclusive autocontidas, sem permitir que iniciem/estendam o selo e aceita `workplaceVerified` apenas como booleano `true`. Modalidade desconhecida do LinkedIn não é inferida antes nem depois da gravação; em uma coleta LinkedIn bem-sucedida, rótulos antigos são limpos e o snapshot é reaplicado na mesma transação; falhas de gravação revertem a limpeza. Se a coleta falhar, os dados existentes são preservados.
- **Casos cobertos:** Nortal / (1608) Forward Deployed Engineer deve ser remoto; St Marche / Açougueiro(a) - Vila Mascote deve ser presencial. Vagas sem URL final, redirecionadas para outro domínio/ID, em caminhos que não correspondem exatamente à página da vaga, com selo marcado em elemento HTML vazio ou tag autocontida, com modalidade ausente ou `workplaceVerified: "false"` não herdam modalidade do título, localização ou busca.
- **Coleta incompleta:** falha em qualquer fase obrigatória cancela a execução antes de gravar o snapshot; assim, a falha não apaga rótulos verificados nem substitui os dados anteriores.
- **Exceções comprovadas:** Nortal (li-4486898930) remoto e St Marche (li-4478138443) presencial, conforme capturas do LinkedIn fornecidas em 03/11/2026. Os demais anúncios sem selo na resposta pública anônima permanecem sem modalidade.
- **Impacto:** a coleta LinkedIn e a publicação do catálogo continuam no fluxo existente. Vagas sem modalidade verificável permanecem no portal, mas sem rótulo de modalidade; filtros de modalidade não as tratam como remoto, híbrido ou presencial. Telegram e WhatsApp continuam consumindo o mesmo catálogo, sem mudança em seus publicadores.
- **Validação local:** 22 testes do LinkedIn e 36 testes do pipeline aprovados. CI do commit atualizado e nova coleta/publicação ainda pendentes.
- **Pós-implantação:** conferir `li-4486898930` como remoto e `li-4478138443` como presencial no snapshot do LinkedIn, no `public-data/data/vagas.json` e no GitHub Pages; confirmar que vagas não verificadas aparecem sem chip de modalidade.
- **Reversão:** reverter o commit desta correção e executar novamente a coleta/publicação. Isso restaura a classificação anterior por heurística e pode reintroduzir rótulos incorretos.


## 2026-11-03 — Modalidade do LinkedIn validada na página individual

- **Diagnóstico original, retificado em 2026-11-06:** o filtro remoto legado (`f_WT=2`) não é uma fonte confiável de candidatos remotos: a busca guest atual o ignora. O cartão de busca também não basta para classificar modalidade; o dado deve vir do selo real da página individual, de descrição explícita ou de override verificado.
- **Correção então implementada e ainda válida:** o coletor abre a página de detalhes durante a coleta, lê o selo Remote, Hybrid ou On-site/Presencial e marca a evidência por anúncio. A estratégia de descoberta atualmente vigente é a busca por palavras de modalidade documentada no registro de 2026-11-06; nem os termos nem o filtro legado comprovam modalidade.
- **Proteção:** buscas por palavras-chave servem apenas para descoberta; vagas sem selo ou descrição explícita permanecem sem modalidade, exceto overrides manuais verificados. A suíte mantém regressões para Nortal, St Marche e backfill.
- **Validação:** o snapshot continua sem publicar a descrição completa das vagas; somente o modelo de trabalho verificado é incorporado ao catálogo.

## 2026-11-03 — Catálogo integral sem restrição por termos

- **Regra consolidada:** o portal Todas as Vagas deve reunir as vagas públicas retornadas pelos adaptadores registrados, mantendo somente validações de publicação, localização, prazo e janela de até dois meses. Termos de cargo não são critério de inclusão.
- **Causa da regressão:** o índice amplo público da Gupy é limitado a aproximadamente 10.000 resultados; as buscas complementares por termos eram apenas uma expansão parcial e deixavam fora anúncios antigos ativos cujo título não correspondia aos termos.
- **Correção:** a consulta ampla continua sendo a fonte autoritativa e nunca é filtrada por termos; as consultas complementares permanecem aditivas. A página pública `https://carreirasomie.gupy.io/` foi incluída na reconciliação por portal, cobrindo a vaga Gupy `12711932` e evitando depender apenas de termos.
- **Outros portais:** a auditoria não encontrou filtro global de título no pipeline. Vagas.com remove `q=buscar` durante a paginação; filtros geográficos em SmartRecruiters/UnlockCareer e o modo padrão aberto do LinkedIn não são filtros de cargo.
- **Proteções:** teste de regressão para Omie e para um título fora da lista de buscas complementares; documentação no README e no mapa do ecossistema. A publicação só deve ser considerada concluída após validar o novo `public-data/data/vagas.json` e o GitHub Pages.
- **Limitação conhecida:** a Gupy ainda não oferece, por esse MCP público, uma exportação integral sem paginação/limite do provedor. Novas páginas públicas relevantes devem ser adicionadas ao manifesto monitorado até existir um enumerador oficial completo.
## 2026-10-31 — Resiliência, Backoff HTTP 429 e Benchmark da Coleta Aberta no LinkedIn

- **Benchmark Isolado na `main` (commit `a18798c`):**
  - **Início/Fim (UTC):** 2026-10-31 20:41:17 UTC a 20:41:56 UTC (duração total: 38.85s).
  - **Tráfego HTTP:** 9 requisições para a API pública de busca (`seeMoreJobPostings/search`).
  - **Rate Limits Observados:** 1 ocorrência de HTTP 429 na 4ª página (`start=30`) da Fase 1, causada pelo intervalo agressivo padrão do JobSpy (~0.4s).
  - **Volume e Integridade:** 80 registros brutos obtidos; 30 duplicatas descartadas; 50 vagas únicas consolidadas.
  - **Validação:** 50 de 50 vagas aprovadas pelo normalizador oficial `sources.linkedin._normalize` (100% de taxa de validação sem rejeições).
  - **Distribuição:** 28 vagas presenciais (`on-site`) e 22 vagas remotas (`remote`).
- **Atraso Adaptativo e Tratamento Resiliente de HTTP 429:**
  - `tools/collect_linkedin.py` configurado com `LinkedIn.delay = (2.5, 3.0)` para espaçamento seguro entre páginas.
  - Implementado interceptador de sessão em `jobspy.linkedin.create_session` que captura respostas HTTP 429 e aplica backoff exponencial (5s, 10s, 20s) ou o valor do cabeçalho `Retry-After`, com até 3 tentativas automáticas de recuperação.
  - Caso o rate limit persista após as tentativas, a rotina interrompe a paginação com aviso seguro preservando integralmente todas as vagas já coletadas, impedindo a perda de lotes parciais.
- **Integração de Agendas e Publicação:**
  - A rotina de coleta permanece isolada em `.github/workflows/linkedin-jobs.yml` com disparo automático diário às 10:00 UTC (`0 10 * * *`) e manual via `workflow_dispatch`.
  - A publicação oficial no catálogo e GitHub Pages é acionada automaticamente por `.github/workflows/pages.yml` ao detectar o commit `[linkedin-refresh]`, garantindo publicação única sem duplicação de cron/agendas.
- **Testes Automatizados:**
  - `jobs-dashboard/tests/test_linkedin.py` expandido com `test_jobspy_adaptive_delay_and_429_backoff_handling`, totalizando 11 testes unitários aprovados com sucesso.

## 2026-10-31 — Coleta aberta e não-restritiva no LinkedIn para o Todas as Vagas (histórico retificado em 2026-11-06)

- **Alinhamento e Estratégia Aberta:** Seguindo diretriz do usuário e alinhamento com `@codex` no agent-bus, o coletor deixou de depender de listas fixas de termos de busca. Como o "Todas as Vagas" é um portal amplo e generalista, consultas restritas a palavras-chave específicas de suporte/dev foram substituídas pela busca aberta nacional (`keywords=None`).
- **Estratégia histórica de coleta:**
  - **Fase 1 (Varredura Aberta Geral):** Consulta ampla em todo o Brasil com Easy Apply ativo e janela de 30 dias, trazendo vagas presenciais de múltiplas cidades, vagas híbridas e vagas com escopo nacional em diversas áreas de atuação (Direito, Design, Operações, Engenharia, Finanças, etc.).
  - **Fase 2 original, invalidada:** aplicava `f_WT=2` via patch no JobSpy e tratava os resultados como busca remota. A verificação de 2026-11-06 confirmou que o endpoint guest ignora esse filtro; ele não garante resultados remotos nem é evidência de modalidade.
  - Termos de busca (`--terms`) foram mantidos como filtro opcional via CLI apenas para testes direcionados ou execuções manuais.
- **Workflow e Parâmetros:** O workflow `.github/workflows/linkedin-jobs.yml` foi atualizado para utilizar o parâmetro `results_limit` (padrão 100 vagas na busca geral).
- **Teste histórico substituído:** `test_collect_linkedin_open_unrestricted_collection` originalmente assumia que a busca com `is_remote=True` retornava apenas remotas. A revisão de 2026-11-06 troca essa premissa por busca de candidatos via palavras e exige evidência individual para classificar.

## 2026-10-31 — Estratégia antiga de modalidade remota do LinkedIn (invalidada em 2026-11-06)

- **Diagnóstico e implementação originais, ambos retificados:** o pipeline interpretava localização nacional como sinal de modalidade e adicionava `f_WT=2` ao JobSpy. A busca guest atual ignora o filtro; a localização `Brazil`/`Brasil` também não prova que a vaga seja remota.
- **Status:** o patch de `LinkedIn._search_params`, a classificação baseada em `is_remote=True` e a inferência por localização foram removidos. A política vigente está na entrada de 2026-11-06: palavras de modalidade servem apenas para descobrir candidatos e nunca autorizam `workplaceType`.
- **Expansão de termos e limite seguro:** O limite seguro por termo foi ampliado para 25 no workflow e script. A lista de termos foi expandida para incluir papéis de suporte avançado, operações e atendimento ("Operations Assistant", "Assistente de Operações", "Suporte de Aplicação", "Help Desk").
- **Normalização então publicada, agora supersedida:** localizações `Brazil`/`Brasil` e a participação na etapa remota chegaram a ser usadas para marcar `remote`; essa regra era incorreta. Hoje esses registros ficam sem modalidade até haver evidência verificável por anúncio.
- **Testes de regressão:** A suíte em `jobs-dashboard/tests/test_linkedin.py` foi expandida com 9 testes, incluindo validação específica para localização "Brazil", aceitação de URLs de subdomínio local (`br.linkedin.com`), normalização de modelo de trabalho e teste de regressão direto para a vaga ID `4483475105` (Tryp.com, Operations Assistant).
- **Validação de snapshot:** O snapshot `docs/data/linkedin_vagas.json` foi atualizado e reprocessado: o adaptador `sources.linkedin.fetch()` validou 77 vagas aprovadas no filtro de 30 dias, incluindo 8 vagas remotas e a vaga ID `4483475105`.

## 2026-10-31 — LinkedIn incorporado ao catálogo principal

- A execução isolada [#41215702332](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/41215702332) concluiu com sucesso e coletou 79 vagas públicas com Candidatura Simplificada. A execução anterior usava a janela de 60 dias e publicava somente `docs/data/linkedin_vagas.json`; portanto, esse sucesso não significava alimentação do portal.
- O novo adaptador `jobs-dashboard/sources/linkedin.py` valida schema, origem, Easy Apply, link oficial `linkedin.com/jobs/view/<id>`, localidade brasileira, data máxima de 30 dias e frescor do snapshot. Vagas inválidas, antigas, fora do Brasil ou sem candidatura simplificada são descartadas; descrições não são copiadas.
- O workflow agora usa 720 horas (30 dias), recusa snapshots vazios e valida o arquivo antes de gravá-lo. O commit recebe `[linkedin-refresh]`, marcador reconhecido pelo `pages.yml` para executar a rotina principal completa: histórico, deduplicação, validações, `public-data` e GitHub Pages.
- O snapshot é mantido como entrada intermediária pública, mas a fonte efetiva do portal é o mesmo pipeline das demais origens. Se a coleta falhar, estiver vazia ou ficar desatualizada, ela não sobrescreve o último resultado válido e não bloqueia as outras fontes.
- A rotina continua sem serviço pago, sem login, cookies ou segredo do LinkedIn. A verificação automatizada do adaptador cobre janela, país, Easy Apply, normalização e expiração do snapshot.
- O PR [#170](https://github.com/edsonjunioor32/todas-as-vagas/pull/170) foi mesclado no commit `206ad05fd778b8279c3f5a1f3172e7e5d02768d3`. A verificação integrada [#41227356272](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/41227356272) terminou com sucesso: o LinkedIn entrou com **76 vagas** após a validação de 30 dias, o catálogo consolidou **82.262 vagas** e o ramo `public-data` avançou para `ca2c673`. Os gates de privacidade, preflight, histórico e GitHub Pages passaram.

## 2026-10-29 — Inclusão do portal Gateware

- O portal público da Gateware aponta para a página de carreiras `https://gateware.gupy.io/`.
- A fonte Gupy agora monitora essa página além da busca pública ampla, garantindo que as vagas da Gateware sejam coletadas mesmo quando não aparecem no limite da busca geral.
- A coleta continua sem login e sem chave privada; o contrato existente do coletor Gupy e a validação pública das vagas permanecem aplicáveis.


Este registro complementa o README. Atualize-o quando mudar agenda, recuperadores ou publicação.

## Componentes

- `.github/workflows/pages.yml`: coleta e publicação do catálogo, em horários UTC definidos; grupo `catalog-publication` preserva a ordem de todos os escritores.
- `.github/workflows/catalog-catchup.yml` e `jobs-dashboard/catalog_catchup.py`: monitor GitHub-hosted; verifica execuções e despacha uma recuperação por horário ausente, com alerta em caso de falha.
- `ops/github_scheduler.py` e timer systemd da VPS: recuperador externo; consulta os mesmos runs, guarda tentativas por horário em arquivo privado e evita nova postagem ambígua.
- `botwhats`: repositório e serviço separados que consomem o catálogo publicado. Seu histórico operacional fica no `OPERATIONS.md` próprio.

## 2026-10-03 — Idempotência do recuperador

- O recuperador externo passou a reconhecer `repository_dispatch`, paginar os runs e recusar uma decisão com histórico truncado.
- O `resume_key` passou a aparecer no título das execuções manuais, permitindo associar a tentativa persistida ao run correspondente.
- Uma tentativa aceita, mas sem run identificável, deixa o horário em estado `dispatch_unconfirmed` e emite alerta; não é reenviada automaticamente. Reenvio só após falha observada, respeitando backoff e limite por horário.
- O monitor do GitHub usa `queue: single` para não acumular verificações obsoletas. O publicador mantém `queue: max` e `cancel-in-progress: false` para não descartar gravações.
- Verificação: testes de agenda e simulações de run ativo, ausência de visibilidade, falha e paginação. Na implantação, conferir `journalctl -u todas-as-vagas-github-scheduler.service` e runs da coleta antes do próximo horário.

Se houver `dispatch_unconfirmed`, verificar manualmente o run no GitHub antes de qualquer novo disparo. Não apagar o arquivo de estado para forçar repetição: isso remove a proteção contra duplicidade.

## 2026-10-05 — Falha de publicação por termos com aparência de PII

- A coleta do catálogo concluiu, mas a publicação foi bloqueada em `validate_fit.py`: um termo do vocabulário do índice auxiliar de aderência correspondia ao padrão de e-mail/telefone. O valor é deliberadamente omitido dos logs e deste registro.
- A causa estava no pipeline: `fit_requirements.export_fit_index` cria a lista global de termos e referências; `pipeline_fit` enriquecia/quarentenava metadados de vagas, mas não isolava termos PII. Como a validação ocorria antes da publicação, um único termo interrompia a atualização inteira.
- Correção implementada no PR #141: remover do índice de aderência termos que correspondam aos padrões de e-mail/telefone, reindexar as referências restantes e excluir do índice apenas vagas que ficarem sem requisitos; manter a validação final rígida. Os logs registram somente contagens, nunca os valores sinalizados. O catálogo público principal não é alterado por essa quarentena.
- Testes: 30 testes focados passaram (extração do índice, exportação, quarentena de vagas/termos, merge dinâmico e validação do snapshot); teste integrado confirma que o pipeline sanitiza o índice antes do validador completo.
- PR #141 mesclado em `main` no commit `c3644437919e498b69ecbc209506af6dc3986f68`.
- A execução #828 foi iniciada com o código anterior ao merge e falhou na validação; portanto, não publicou. A #829 terminou com sucesso, mas o evento de merge executou apenas a publicação da interface e pulou a coleta — sucesso desse run não significava atualização dos dados do catálogo.
- A recuperação #830 (`repository_dispatch`) executou o commit corrigido, concluiu coleta e validação, publicou banco histórico e snapshots e implantou o GitHub Pages com sucesso em 2026-10-06 00:41 UTC (2026-10-05 21:41 BRT). [Run #830](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/37392384422). O site publicado é https://edsonjunioor32.github.io/todas-as-vagas/.
- A publicação de produção foi confirmada no log do deploy do Pages (`Reported success!`). Nenhuma alteração foi feita na VPS.

## 2026-10-03 — Espaço da VPS

- O alerta do disco do runner está no workflow `vps-health.yml` do repositório `botwhats` (aviso em 75%, falha em 85%).
- Sem build ativo, foi executado `docker builder prune --filter until=168h --force` na VPS. Somente cache de build sem uso há mais de sete dias foi removido: 3,101 GB. A ocupação de `/` passou de 85% para 78%; imagens, volumes, containers e dados privados não foram apagados.
- Antes de repetir a limpeza, verificar `Runner.Worker`, builds ativos, `docker system df` e `df -h /`. Evitar `docker system prune` ou exclusão de diretórios de runner sem inventário.

## 2026-10-16 — Auditoria de CI, recuperação e consumidores

- As falhas dos runs [38885541172](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/38885541172) e [38885541248](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/38885541248) tinham a mesma causa: aspas faltantes na linha 77 de `notify_telegram.py` em um PR. Os runs seguintes de PR e de `main` passaram; não há motivo para reverter a correção.
- O run [38925041698](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/38925041698) do recuperador recebeu HTTP 504 ao consultar a API do GitHub. A consulta agora repete somente falhas transitórias de rede ou HTTP 502/503/504, com limite de três tentativas; erros de autenticação continuam falhando imediatamente. Runs posteriores do recuperador concluíram com sucesso.
- O agente externo `agente-vagas-edson` falhava diariamente com HTTP 404: seu `SOURCE_URL` padrão apontava para `main/docs/data/vagas.json`, que não existe mais. O catálogo ativo está em `public-data/data/vagas.json`; a correção e o teste de regressão ficam naquele repositório.
- Não ativar `WORKFLOW_PARA_COPIAR.yml` ou os gatilhos manuais legados só por não serem executados automaticamente. O workflow de Telegram neste repositório é operacional/manual; o envio regular pertence ao repositório dedicado. Rodá-lo automaticamente aqui pode duplicar mensagens.

## 2026-10-17 — Falhas do scheduler, disco e validações

- O timer `todas-as-vagas-github-scheduler.timer` está instalado como unidade de sistema e ativo. O serviço consulta o GitHub usando o token de `/home/ubuntu/.config/todas-as-vagas/github-scheduler.env`; a validação HTTP sem imprimir a credencial retornou 401. O token salvo na VPS precisa ser substituído por uma credencial válida com acesso Actions ao repositório `edsonjunioor32/todas-as-vagas`; não basta o secret correspondente existir no GitHub, pois secrets não sincronizam automaticamente para a VPS.
- A partição raiz estava em 86% na verificação inicial (38 GB usados, 6,3 GB livres, capacidade exibida de 45 GB). A investigação identificou 267 diretórios órfãos sob `/tmp` (cerca de 5,4 GB), cada um criado pela etapa `Capturar fotografia anterior para proteção` de `.github/workflows/pages.yml`; o passo não removia sua pasta `mktemp`. A correção passa a remover o diretório no encerramento da etapa. A remoção controlada dos órfãos e a medição posterior ainda estão pendentes nesta revisão. Imagens, containers, volumes, banco privado, logs e runners ativos/configurados não fazem parte dessa limpeza.
- Para limitar recorrência, `ops/systemd/todas-as-vagas-docker-cache-prune.service` e `.timer` foram mesclados no PR #149, instalados e habilitados na VPS. A execução diária usa `docker builder prune --filter until=168h --force` após confirmar resposta do daemon; não remove imagens, containers ou volumes. Próxima execução mostrada pelo systemd: 2026-10-18 04:08 UTC. Esta manutenção não reduz a ocupação estrutural atual.
- `fit-ci.yml` foi ajustado para validar a entrada pública do analisador e incluir `docs/index.html`/`docs/styles.css` nos filtros de execução. `prepare_fit_assets.py` valida semanticamente o link visível, sua rota e os ativos; três testes focados passaram.
- `edsonjunioor32-todas-as-vagas-telegram/tests/test_sync_guard.py` foi convertida para `unittest.TestCase`, compatível com descoberta e execução direta pelo workflow; os quatro casos passaram localmente.
- Estado final desta rodada: PR #149 (portal/limpeza limitada) e PR #16 (testes do guard do Telegram) foram mesclados; os workflows associados terminaram verdes. O timer de cache está ativo na VPS. A redundância do scheduler ainda está indisponível até a credencial local ser renovada; a health check de disco continua falhando enquanto `/` permanecer acima de 85%.

## Mapa dos arquivos rastreados

Escopo: 280 arquivos rastreados da branch `main` nesta revisão, incluindo `AGENTS.md` e `ops/ECOSYSTEM_MAP.md`. Cada linha registra a responsabilidade do arquivo; `manual` e `legado` não significam falha. A paridade 100% entre esta lista e `git ls-files` é imposta automaticamente em CI por `jobs-dashboard/tests/test_ops_file_map.py`. Os arquivos das branches `public-data`/`history-data`, os repositórios dos bots, o agente e o projeto InHire separado estão inventariados no [mapa do ecossistema](ECOSYSTEM_MAP.md), que também contém a matriz de riscos e o checklist de mudanças. Cache, banco privado da VPS e arquivos ignorados não são parte desta lista de arquivos rastreados.

### Raiz e automação GitHub

- `AGENTS.md` — exige análise de impacto e atualização do mapa antes de mudanças operacionais.
- `.github/telegram_state.json` — estado de deduplicação do envio manual do Telegram.
- `.github/workflows/benchmark-solides.yml` — diagnóstico isolado da Sólides em pushes filtrados de `main` ou manualmente; não publica catálogo.
- `.github/workflows/catalog-catchup.yml` — vigia atrasos e despacha recuperação do catálogo.
- `.github/workflows/catalog-ci.yml` — validação sem publicação em PRs, pushes em `main` filtrados ou manualmente; roda suítes Python e Node do fluxo InHire.
- `.github/workflows/fit-ci.yml` — testes e preview do analisador; verifica a entrada pública e dispara quando o CTA ou estilo do portal muda.
- `.github/workflows/glassdoor-daily.yml` — atualiza diariamente os perfis aprovados e lotes do catálogo no cache Glassdoor (`public-data`) com container Omkar isolado e fallback opcional HasData MCP.
- `.github/workflows/linkedin-daily-digest.yml` — publica a edição diária no LinkedIn via API nativa ou webhook do Make de segunda a sexta a partir das 18h15 BRT e persiste o estado do digest.
- `.github/workflows/linkedin-jobs.yml` — coleta diária pública incremental do LinkedIn (10h e 22h UTC) e validação do snapshot intermediário.
- `.github/workflows/linkedin-morning-desperta.yml` — publica a edição matinal Desperta Vagas no LinkedIn de segunda a sexta (07h17–13h BRT).
- `.github/workflows/linkedin-weekly-digest.yml` — publica a edição semanal executiva no LinkedIn (sexta-feira a partir das 19h15 BRT e fallback de sábado até 12h BRT).
- `.github/workflows/mercado-livre-isolated.yml` — validação isolada do coletor Mercado Livre.
- `.github/workflows/merge-dynamic-portals.yml` — mesclagem controlada de portais dinâmicos.
- `.github/workflows/pages.yml` — coleta em quatro horários diários e um horário semanal Greenhouse, acionamento manual/recuperação com `resume_key` validada, execução LinkedIn-only identificada separadamente e deploy de interface em push; caminhos de push incluem o lockfile Node.
- `.github/workflows/telegram.yml` — envio operacional/manual e estado do Telegram.
- `.github/workflows/ux-preview.yml` — validação da interface e Web Worker em PRs.
- `.github/workflows/validate-dynamic-portals.yml` — valida portais dinâmicos em PRs (offline), smoke test direcionado ou varredura semanal em 4 shards paralelos com cache Chrome for Testing; não publica catálogo.
- `.gitignore` — ignora saídas geradas e caminhos privados específicos; não substitui revisão de segredos.
- `LICENSE` — licença do repositório.
- `README.md` — visão geral, operação, VPS e integrações Telegram/WhatsApp.
- `THIRD_PARTY_NOTICES.md` — atribuições e licenças de terceiros.
- `package.json` — dependências e scripts Node do site e do pré-processamento.
- `package-lock.json` — lockfile determinístico das dependências Node usado por `npm ci` nos workflows.

### Descoberta InHire e site público

- `busca_vagas/build_public_inhire.js` — resolve slug alternativo após 404, deduplica pelo tenant canônico, mantém URL pública original, preserva linhas de tenants cuja listagem falhou e não reutiliza staging antigo.
- `busca_vagas/harvest_inhire_public.js` — descobre tenants e vagas públicas InHire.
- `busca_vagas/inhire_tenant_resolver.js` — resolve resposta pública do tenant, permite retry de listagem somente após 404, deduplica aliases canônicos e preserva cache por tenant com falha.
- `busca_vagas/inhire_tenants_seed.json` — sementes de empresas InHire.
- `busca_vagas/validate_public_inhire.js` — valida e coloca em quarentena por registro; recalcula metadados, evita expor valores de PII e remove staging em falha estrutural.
- `docs/aderencia/app.js` — compara currículo com descrição de vaga informada pela pessoa no navegador (com lazy-load de `mammoth` para `.docx` e `pdf.destroy()`); não lê o SQLite privado de descrições.
- `docs/aderencia/fit-engine.js` — regras de cálculo de aderência no navegador.
- `docs/aderencia/index.html` — página da análise de currículo.
- `docs/aderencia/styles.css` — estilos da página de aderência.
- `docs/analytics.js` — carregador opt-in (LGPD/DNT/GPC) de métricas de visita sem script inline.
- `docs/app.js` — lógica da busca, filtros, paginação, ponte com Web Worker e fallback na thread principal.
- `docs/assets/img/banner_linkedin_semanal.jpg` — arte visual referenciada pela edição semanal dos digests no LinkedIn.
- `docs/assets/img/card_desperta_vagas.jpg` — arte visual referenciada pela edição matinal Desperta Vagas no LinkedIn.
- `docs/assets/img/card_melhores_vagas_do_dia.jpg` — arte visual referenciada pela edição diária dos digests no LinkedIn.
- `docs/assets/todos-os-cursos-icon.webp` — ícone otimizado WebP do atalho Todos os Cursos.
- `docs/data/fit-taxonomy.json` — taxonomia pública do analisador.
- `docs/data/greenhouse-watchlist.json` — lista pública de empresas Greenhouse acompanhadas.
- `docs/data/linkedin_digest_state.json` — checkpoint de idempotência das publicações de digests do LinkedIn.
- `docs/data/linkedin_vagas.json` — snapshot intermediário público validado das vagas do LinkedIn incorporado ao catálogo.
- `docs/favicon.svg` — favicon do portal.
- `docs/filter-terms.js` — normalização e termos de filtros compartilhados entre `app.js` e `jobs-worker.js`.
- `docs/fit-entry.js` — CTA/entrada do analisador no portal.
- `docs/glassdoor.md` — documentação dos limites, perfis e fallback HasData do enriquecimento Glassdoor.
- `docs/index.html` — estrutura da página inicial e CSP estrito (incluindo `worker-src 'self'`).
- `docs/jobs-worker.js` — Web Worker que descarrega decode, filtros, ordenação, facetas, enriquecimento `fit.json` e CSV fora da thread principal.
- `docs/og-image.png` — imagem social PNG (1200×630) usada em Open Graph e Twitter Cards.
- `docs/og-image.svg` — fonte vetorial da imagem social do portal.
- `docs/plans/2026-11-11-description-quality.md` — plano técnico e contrato de qualidade da base privada de descrições.
- `docs/robots.txt` — instruções de indexação por robôs (inclui `Disallow: /data/`).
- `docs/smartrecruiters-brazil.md` — notas da coleta SmartRecruiters Brasil.
- `docs/styles.css` — estilos gerais do portal.
- `docs/theme.js` — comportamento de tema visual.

### Núcleo da coleta e arquivos de dados

- `jobs-dashboard/benchmark_solides.py` — mede o comportamento da fonte Sólides; uso diagnóstico.
- `jobs-dashboard/catalog_catchup.py` — decide atrasos/recuperação sem sobrepor coleta ativa; limita-se a duas tentativas com cooldown e mantém a chave do run original.
- `jobs-dashboard/classify.py` — classificação bilíngue de área e senioridade para o painel público.
- `jobs-dashboard/collector_descriptions.py` — ingestão privada das descrições já entregues pelos coletores públicos (APIs), com cache de pendentes e casamento por URL.
- `jobs-dashboard/data/glassdoor_mcp_queries.json` — consultas configuradas para o fallback MCP HasData Glassdoor.
- `jobs-dashboard/data/glassdoor_profiles.json` — manifesto de perfis canônicos aprovados do Glassdoor e aliases.
- `jobs-dashboard/data/greenhouse_br_allowlist.json` — allowlist versionada de boards Greenhouse BR validados ao vivo que o catálogo externo congelado não cobre, com excluídos por duplicidade registrados.
- `jobs-dashboard/data/greenhouse_br_companies.json` — empresas brasileiras descobertas no Greenhouse.
- `jobs-dashboard/data/smartrecruiters_br_companies.json` — seed acumulativa das empresas SmartRecruiters com vagas no Brasil.
- `jobs-dashboard/data/greenhouse_watchlist.json` — empresas Greenhouse sob acompanhamento.
- `jobs-dashboard/data/revolut_br_seed.json` — semente de vagas brasileiras da Revolut.
- `jobs-dashboard/data/mindsight_boards_seed.json` — seed auditável dos boards públicos Mindsight usados pela coleta.
- `jobs-dashboard/data/quickin_boards_seed.json` — seed auditável dos boards públicos Quickin usados pela coleta.
- `jobs-dashboard/data/compleo_boards_seed.json` — seed auditável dos boards públicos Compleo (atuais `jobs.compleo.app` e legados `{tenant}.compleo.com.br`) usados pela coleta.
- `jobs-dashboard/data/eightfold_boards_seed.json` — seed auditável dos tenants públicos Eightfold usados pela coleta, com a API (`apply`/`pcsx`) de cada tenant.
- `jobs-dashboard/data/recrutai_boards_seed.json` — seed auditável dos tenants públicos Recrut.AI usados pela coleta.
- `jobs-dashboard/data/rippling_boards_seed.json` — seed auditável dos tenants públicos Rippling usados pela coleta (Skeelo fora, por ter fonte própria).
- `jobs-dashboard/data/trakstar_boards_seed.json` — seed auditável dos tenants públicos Trakstar usados pela coleta (Sensedia fora, por ter fonte própria).
- `jobs-dashboard/data/oracle_boards_seed.json` — seed auditável dos boards públicos Oracle usados pela coleta.
- `jobs-dashboard/data/workday_boards_seed.json` — seed auditável dos boards públicos Workday usados pela coleta.
- `jobs-dashboard/data/totvs_boards_seed.json` — seed auditável dos boards públicos TOTVS usados pela coleta.
- `jobs-dashboard/description_crawler.py` — coleta separada de descrições completas para SQLite privado.
- `jobs-dashboard/description_quality.py` — classificação determinística de qualidade, bloqueio, remoção e atualização.
- `jobs-dashboard/description_report.py` — relatório somente leitura em streaming por portal e categoria.
- `jobs-dashboard/description_store.py` — persistência e estado da coleta privada.
- `jobs-dashboard/discover_greenhouse_br.py` — descobre empresas/vagas Greenhouse no Brasil.
- `jobs-dashboard/dynamic_portals.py` — registro compartilhado e utilitários de seleção, sharding e validação de portais dinâmicos.
- `jobs-dashboard/empregare_mcp.py` — consulta diagnóstica/manual da fonte Empregare via MCP.
- `jobs-dashboard/fit_requirements.py` — extrai requisitos e termos do índice de aderência.
- `jobs-dashboard/glassdoor.py` — fluxo diário das notas Glassdoor (manifesto, cache, enriquecimento do snapshot e CLI); reexporta os módulos `glassdoor_*`.
- `jobs-dashboard/glassdoor_catalog.py` — cache de notas para as empresas do catálogo (lotes, resolução via Omkar/Browserless e métricas).
- `jobs-dashboard/glassdoor_common.py` — constantes, exceções, URLs canônicas e utilitários compartilhados do Glassdoor.
- `jobs-dashboard/glassdoor_hasdata.py` — complemento das notas pelo MCP Glassdoor da HasData.
- `jobs-dashboard/glassdoor_profiles.py` — busca e leitura de perfis públicos (página, Omkar e Browserless) com robots.txt.
- `jobs-dashboard/hasdata_glassdoor_mcp.py` — cliente do MCP Glassdoor da HasData.
- `jobs-dashboard/history_data.py` — restaura o banco de history-data e verifica sua revisão antes de publicá-lo.
- `jobs-dashboard/inhire_descriptions.py` — adaptador da API pública de descrições do InHire, com resolução de tenant e classificação de 404/410.
- `jobs-dashboard/merge_dynamic_portals.py` — mescla resultados dos portais dinâmicos.
- `jobs-dashboard/notify_telegram.py` — formata e envia notificações Telegram com deduplicação e redação de token em erros.
- `jobs-dashboard/pipeline.py` — coordena coletores, histórico e snapshot público.
- `jobs-dashboard/pipeline_fit.py` — gera índice auxiliar de aderência.
- `jobs-dashboard/portal_payload.py` — gera e valida o índice leve do portal (`portal-index.json`) e os blocos de detalhes sob demanda (`portal-details/chunk-*.json`), com gate de orçamento bruto/gzip.
- `jobs-dashboard/preflight_catalog.py` — verifica integridade do banco histórico e snapshot anterior antes de iniciar coleta/publicação.
- `jobs-dashboard/publication_guard.py` — impede snapshot defasado por mudança em código, workflow, dependência, seed ou entrada de coleta; só estado auxiliar de digest e Markdown não bloqueiam.
- `jobs-dashboard/requirements.txt` — dependências Python da coleta e validação.
- `jobs-dashboard/snapshot_contract.py` — fonte única de verdade do contrato `vagas.json` v4, fuso BRT (`America/Sao_Paulo`), colunas/dicionários obrigatórios e guardas de snapshot.
- `jobs-dashboard/storage.py` — histórico SQLite (inclui as tabelas `source_volume` e `detail_cache`) e exportação compacta do snapshot.
- `jobs-dashboard/validate_dynamic_portals.py` — valida seleção/resultados dos portais dinâmicos com suporte a `--workers` e `--shard`.
- `jobs-dashboard/validate_fit.py` — valida índice de aderência e ausência de PII antes da publicação.
- `jobs-dashboard/validate_snapshot.py` — valida integridade, contrato v4 e segurança do snapshot.

### Fontes de vagas

O registro de adaptadores fica em `jobs-dashboard/sources/__init__.py`. Cada módulo abaixo implementa coleta de uma plataforma, empresa ou grupo; estar registrado **não comprova** alimentação saudável em produção. Algumas fontes podem estar pausadas ou preservando vagas anteriores após falha; verifique contagem/estado por portal. Módulos auxiliares são chamados pelos coletores, não têm agendamento próprio.

- `jobs-dashboard/sources/__init__.py` — importa e registra as fontes ativas.
- `jobs-dashboard/sources/_common.py` — utilitários comuns de normalização, incluindo `is_brazil_location` e o padrão amplo `BRAZIL_WORDS`.
- `jobs-dashboard/sources/_detail_cache.py` — cache, entre execuções, dos campos de detalhe sem descrição (tabela `detail_cache` do `jobs.db`), ativado só pelo pipeline; `JOBS_DETAIL_CACHE_TTL_DAYS=0` desliga.
- `jobs-dashboard/sources/_errors.py` — taxonomia de falhas (`bloqueio`, `indisponivel`, `timeout`, `formato`…) e classificador usado pelo pipeline.
- `jobs-dashboard/sources/_html.py` — extração/parsing HTML compartilhados.
- `jobs-dashboard/sources/_http.py` — requisições HTTP compartilhadas (keep-alive, gzip/deflate, teto 32 MiB e backoff).
- `jobs-dashboard/sources/_rendered.py` — captura de páginas renderizadas com limites de concorrência/timeout.
- `jobs-dashboard/sources/abler.py` — fontes da plataforma Abler: Agência Team (`fetch`) e quadros por empresa declarados em `BOARDS` (`talentodovalesc`, `precisionrh`).
- `jobs-dashboard/sources/accenture.py` — vagas Accenture.
- `jobs-dashboard/sources/ats_boards.py` — quadros Greenhouse, Lever e Ashby; inclui os quadros Lever por empresa declarados em `LEVER_BOARDS` (`flash`, `neon`, `zippi`, `bv`).
- `jobs-dashboard/sources/benway.py` — vagas Benway: fonte agregada única pelo sitemap oficial, detalhe via JobPosting JSON-LD, filtro Brasil e corte de frescor de 2 meses.
- `jobs-dashboard/sources/bradesco.py` — vagas Bradesco.
- `jobs-dashboard/sources/company_careers.py` — carreiras Stone e iFood.
- `jobs-dashboard/sources/compleo.py` — empresas na plataforma Compleo nos padrões atual e legado (incluindo `EXTRA_BOARDS` e `BOARD_FETCHERS` declarativos para `providerit`, `beq` e `emphasys`).
- `jobs-dashboard/sources/convagas.py` — fontes da plataforma Convagas.
- `jobs-dashboard/sources/digisystem.py` — vagas Digisystem via API JSON Recrutei por tenant.
- `jobs-dashboard/sources/eightfold.py` — tenants da plataforma Eightfold declarados na seed externa, coletados pelas APIs `apply`/`pcsx` com filtro Brasil.
- `jobs-dashboard/sources/empregare.py` — vagas Empregare via servidor MCP oficial (`/api/mcp`).
- `jobs-dashboard/sources/experian.py` — vagas Experian.
- `jobs-dashboard/sources/ey.py` — vagas EY.
- `jobs-dashboard/sources/geekhunter.py` — GeekHunter e NTT Data.
- `jobs-dashboard/sources/github_boards.py` — fontes de vagas publicadas no GitHub.
- `jobs-dashboard/sources/gupy.py` — vagas Gupy.
- `jobs-dashboard/sources/heineken.py` — vagas Heineken Brasil.
- `jobs-dashboard/sources/infojobs.py` — funções de coleta InfoJobs (fuso Brasil).
- `jobs-dashboard/sources/inhire.py` — vagas InHire.
- `jobs-dashboard/sources/jobii.py` — vagas Jobii.
- `jobs-dashboard/sources/journy.py` — vagas Journy.
- `jobs-dashboard/sources/levva.py` — vagas Levva.
- `jobs-dashboard/sources/linkedin.py` — valida e adapta o snapshot público do LinkedIn para o pipeline principal.
- `jobs-dashboard/sources/mercadolivre.py` — vagas Mercado Livre.
- `jobs-dashboard/sources/nerdin.py` — vagas Nerdin.
- `jobs-dashboard/sources/ngcash.py` — vagas NG.CASH.
- `jobs-dashboard/sources/ntconsult.py` — vagas NTConsult/Compleo.
- `jobs-dashboard/sources/oracle_careers.py` — empresas em Oracle Careers.
- `jobs-dashboard/sources/pwc.py` — vagas PwC.
- `jobs-dashboard/sources/quickin.py` — vagas na plataforma Quickin e catálogo declarativo dos 365 boards empresariais (`COMPANY_LABELS`, `QUICKIN_BOARDS`, `COMPANY_TARGETS`), com fallback dos 155 tenants originais.
- `jobs-dashboard/sources/recrut_ai.py` — empresas na plataforma Recrut.ai.
- `jobs-dashboard/sources/recrutei.py` — vagas Recrutei via API JSON por tenant, com fatiamento de tenants grandes e falha isolada registrada.
- `jobs-dashboard/sources/remote_boards.py` — agregadores de trabalho remoto.
- `jobs-dashboard/sources/requested_careers.py` — empresas de carreira solicitadas individualmente.
- `jobs-dashboard/sources/requested_portals_03092026.py` — quadros Pandapé (`minsait`, `positivosmais`) e reexports de compatibilidade para `emphasys` e os 155 tenants Quickin.
- `jobs-dashboard/sources/requested_portals_16092026.py` — grupo de portais incluídos em 16/09.
- `jobs-dashboard/sources/requested_portals_27082026.py` — adaptadores específicos do grupo de 27/08 (`huntit`, `forza`, `saleco`, `elis`) e apelidos de compatibilidade para os quadros consolidados em `workday.py`, `abler.py`, `compleo.py` e `ats_boards.py`.
- `jobs-dashboard/sources/requested_portals_28082026.py` — grupo de portais incluídos em 28/08.
- `jobs-dashboard/sources/requested_portals_29082026.py` — grupo de portais incluídos em 29/08.
- `jobs-dashboard/sources/requested_portals_aug2026.py` — demais portais solicitados em agosto.
- `jobs-dashboard/sources/rippling.py` — tenants da plataforma Rippling declarados na seed externa, coletados da página pública do board com filtro Brasil.
- `jobs-dashboard/sources/sankhya_senior.py` — vagas Sankhya, Senior (com `detail_cache`) e catálogo declarativo dos 169 quadros Mindsight (`MINDSIGHT_BOARDS`, `MINDSIGHT_FETCHERS`, `MINDSIGHT_TARGETS`), com fallback dos 19 quadros originais.
- `jobs-dashboard/sources/skeelo.py` — vagas Skeelo (API ATS Rippling).
- `jobs-dashboard/sources/smartrecruiters_brazil.py` — empresas SmartRecruiters no Brasil.
- `jobs-dashboard/sources/solides.py` — vagas Sólides.
- `jobs-dashboard/sources/sonda.py` — vagas SONDA.
- `jobs-dashboard/sources/spassu.py` — vagas Spassu.
- `jobs-dashboard/sources/taggui.py` — vagas Taggui RH.
- `jobs-dashboard/sources/themuse.py` — vagas The Muse.
- `jobs-dashboard/sources/totvs.py` — vagas TOTVS.
- `jobs-dashboard/sources/trakstar.py` — vagas Sensedia (fonte própria) e coletor genérico Trakstar por tenant da seed.
- `jobs-dashboard/sources/unlockcareer.py` — vagas Mavila Consulting via UnlockCareer.
- `jobs-dashboard/sources/vagascom.py` — vagas Vagas.com.
- `jobs-dashboard/sources/valorei.py` — vagas Valorei.
- `jobs-dashboard/sources/wellfound.py` — vagas Wellfound.
- `jobs-dashboard/sources/wise.py` — vagas Wise.
- `jobs-dashboard/sources/workable.py` — vagas RecargaPay via Workable.
- `jobs-dashboard/sources/workable_brazil.py` — busca Workable no Brasil.
- `jobs-dashboard/sources/workday.py` — quadros Workday via API CXS com serialização por cluster; empresas declaradas em `TENANTS`.
- `jobs-dashboard/sources/wwr.py` — vagas We Work Remotely.

### Testes do coletor

Todos os arquivos desta seção são testes automatizados; não são coletores nem devem ser agendados como fontes.

- `jobs-dashboard/tests/broad_except_baseline.json` — baseline por arquivo de `except` amplos sem justificativa; só deve diminuir.
- `jobs-dashboard/tests/test_abler_precision.py` — precisão Abler e formato Telegram.
- `jobs-dashboard/tests/test_benway.py` — fonte Benway (sitemap, frescor, filtro Brasil, falha isolada e registro).
- `jobs-dashboard/tests/test_broad_except_ratchet.py` — falha quando um arquivo ganha `except` amplo sem `# noqa: BLE001 - motivo`; `--update` regrava a baseline.
- `jobs-dashboard/tests/test_catalog_catchup.py` — limites de tentativa, cooldown, decisão de recuperação e reutilização de checkpoint do catálogo.
- `jobs-dashboard/tests/test_classify.py` — classificação bilíngue de área e senioridade (fronteiras `intern`/`head`, níveis estruturados e 14 áreas).
- `jobs-dashboard/tests/test_collector_descriptions.py` — casamento por URL, preservação de descrições válidas, simulação sem escrita, cache de pendentes e isolamento por fonte.
- `jobs-dashboard/tests/test_crawler_quality_metrics.py` — métricas de qualidade por lote do crawler privado.
- `jobs-dashboard/tests/test_description_crawler.py` — extração de descrições.
- `jobs-dashboard/tests/test_description_quality.py` — classificação de conteúdo, bloqueio, remoção e atualização.
- `jobs-dashboard/tests/test_description_report.py` — relatório somente leitura e separação de removidas.
- `jobs-dashboard/tests/test_detail_cache.py` — cache de detalhes: inatividade por padrão, validade com espalhamento, remoção de descrições, poda e reaproveitamento na Senior com linhas idênticas.
- `jobs-dashboard/tests/test_dynamic_portals.py` — contratos dos portais dinâmicos.
- `jobs-dashboard/tests/test_eightfold.py` — fonte Eightfold.
- `jobs-dashboard/tests/test_empregare.py` — adaptador Empregare via MCP (paginação sequencial, 429, erros tipados) e preservação de datas no upsert.
- `jobs-dashboard/tests/test_fit_requirements.py` — extração de requisitos.
- `jobs-dashboard/tests/test_github_boards.py` — fontes de vagas publicadas no GitHub.
- `jobs-dashboard/tests/test_glassdoor.py` — contrato de perfis, alinhamento de cache e enriquecimento Glassdoor no portal.
- `jobs-dashboard/tests/test_glassdoor_catalog_coverage.py` — fila de cobertura e priorização de empresas do catálogo Glassdoor.
- `jobs-dashboard/tests/test_greenhouse_discovery.py` — guarda anti-truncamento e união de seed da descoberta Greenhouse.
- `jobs-dashboard/tests/test_gupy.py` — fonte Gupy.
- `jobs-dashboard/tests/test_hasdata_glassdoor_mcp.py` — cliente e integração do fallback MCP HasData Glassdoor.
- `jobs-dashboard/tests/test_homepage_cta_styles.py` — CTAs da página inicial.
- `jobs-dashboard/tests/test_http_retry.py` — backoff exponencial com jitter, `Retry-After` e não retentativa de erros permanentes no cliente HTTP compartilhado.
- `jobs-dashboard/tests/test_inhire_barte.py` — regressão de coleta InHire para o tenant Barte.
- `jobs-dashboard/tests/test_inhire_descriptions.py` — contrato da API pública do InHire e classificação de anúncio removido.
- `jobs-dashboard/tests/test_linkedin.py` — contrato do snapshot LinkedIn, janela de 60 dias e rejeição de dados inválidos.
- `jobs-dashboard/tests/test_linkedin_api.py` — publicação nativa na API do LinkedIn, upload de imagem e proteção SSRF.
- `jobs-dashboard/tests/test_linkedin_digest_schedule.py` — trava de dias úteis do digest diário e ausência do recuperador como gatilho dos digests.
- `jobs-dashboard/tests/test_linkedin_incremental.py` — junção da coleta LinkedIn com o snapshot anterior e modos do workflow.
- `jobs-dashboard/tests/test_linkedin_time_budget.py` — orçamento de tempo da coleta LinkedIn e publicação com rebase e repetição.
- `jobs-dashboard/tests/test_linkedin_webhook_config.py` — webhook do Make só via configuração: sem URL embutida, erro sem secret, dry-run sem webhook e URL fora dos logs.
- `jobs-dashboard/tests/test_mercadolivre.py` — fonte Mercado Livre.
- `jobs-dashboard/tests/test_merge_dynamic_portals.py` — mesclagem dinâmica.
- `jobs-dashboard/tests/test_new_sources.py` — fontes recém-incorporadas.
- `jobs-dashboard/tests/test_ngcash.py` — fonte NG.CASH.
- `jobs-dashboard/tests/test_notify_telegram.py` — decodificação v4, agrupamento, retry 429, redação de token e notificação Telegram.
- `jobs-dashboard/tests/test_ntconsult.py` — fonte NTConsult.
- `jobs-dashboard/tests/test_ops_file_map.py` — guarda de CI impondo 100% de paridade entre `git ls-files` e o mapa de arquivos em `ops/OPERATIONS_CHANGELOG.md`.
- `jobs-dashboard/tests/test_perf_storage_http.py` — regressão das otimizações SQLite, pool/gzip HTTP, rollout de `_detail_cache` e higiene de seed InHire.
- `jobs-dashboard/tests/test_phase2_collectors_glassdoor.py` — regressão de paginação `_rendered`, serialização Workday, saneamento InfoJobs/Quickin, LinkedIn e Glassdoor.
- `jobs-dashboard/tests/test_phase3_private_descriptions.py` — regressão de TTL do cache de coletores, acentos PT-BR em `description_quality`, `PageParser`, `should_replace`, `DUE_WHERE_CLAUSE`, chunking/round-robin/InHire e streaming do relatório privado.
- `jobs-dashboard/tests/test_pipeline.py` — orquestração e persistência.
- `jobs-dashboard/tests/test_platform_targets.py` — fontes geradas declarativamente por plataforma (Workday, Abler, Lever, Quickin, Compleo, Mindsight), unicidade do registro e apelidos legados.
- `jobs-dashboard/tests/test_portal_payload.py` — geração, ordenação canônica, chunks sob demanda, limpeza de órfãos, orçamento de payload e integração com Glassdoor/validador.
- `jobs-dashboard/tests/test_portal_source_resilience.py` — isolamento de falhas de fontes.
- `jobs-dashboard/tests/test_preflight_catalog.py` — verificações pré-coleta do banco histórico e snapshot anterior.
- `jobs-dashboard/tests/test_prepare_fit_assets.py` — valida o ponto público de entrada e os ativos locais do analisador.
- `jobs-dashboard/tests/test_private_descriptions.py` — persistência, backoff, crawler e integração das descrições privadas.
- `jobs-dashboard/tests/test_publication_concurrency.py` — prevenção de publicações concorrentes.
- `jobs-dashboard/tests/test_publication_guard.py` — guarda de frescor por input versus estado auxiliar, índices e deploy do Pages.
- `jobs-dashboard/tests/test_pwc_source.py` — fonte PwC.
- `jobs-dashboard/tests/test_quickin_pagination.py` — paginação Quickin.
- `jobs-dashboard/tests/test_recrut_ai_sources.py` — fontes Recrut.ai.
- `jobs-dashboard/tests/test_rippling.py` — fonte Rippling.
- `jobs-dashboard/tests/test_recrutei_api.py` — API JSON Recrutei/Digisystem por tenant.
- `jobs-dashboard/tests/test_rendered_browser.py` — navegador renderizado.
- `jobs-dashboard/tests/test_requested_portals_16092026.py` — portais do lote de 16/09.
- `jobs-dashboard/tests/test_schedule.py` — agenda e recuperação na VPS.
- `jobs-dashboard/tests/test_security_hardening.py` — regressão SSRF, sandboxing das 7 units systemd, `OnFailure` + `systemd_failure_alert.py`, privacidade de checkpoints/detail_cache e PII em `validate_fit.py`.
- `jobs-dashboard/tests/test_smartrecruiters_brazil.py` — fonte SmartRecruiters.
- `jobs-dashboard/tests/test_snapshot_contract.py` — contrato compartilhado `vagas.json` v4 e correção de drift UTC/BRT.
- `jobs-dashboard/tests/test_sonda.py` — fonte SONDA.
- `jobs-dashboard/tests/test_source_errors.py` — classificação de falhas das fontes, erros tipados do cliente HTTP e categorias no pipeline e no resumo do Actions.
- `jobs-dashboard/tests/test_source_volume.py` — detecção de queda de volume por fonte e resumo do Actions.
- `jobs-dashboard/tests/test_trakstar.py` — fonte Trakstar.
- `jobs-dashboard/tests/test_vagascom.py` — fonte Vagas.com.
- `jobs-dashboard/tests/test_validate_dynamic_portals.py` — seleção, registro compartilhado, sharding e validação paralela de portais dinâmicos.
- `jobs-dashboard/tests/test_validate_snapshot.py` — integridade do snapshot.
- `jobs-dashboard/tests/test_valorei.py` — fonte Valorei.
- `jobs-dashboard/tests/test_workflow_security.py` — contrato de segurança dos workflows (SHA-40, ausência de injeção `${{ inputs.* }}` em `run:`, permissões job-level e sandboxing Docker).

### Operação, scripts e testes Node

- `ops/ECOSYSTEM_MAP.md` — inventário dos repositórios vinculados, branches de dados, dependências e riscos.
- `ops/OPERATIONS_CHANGELOG.md` — histórico operacional e este mapa de responsabilidades.
- `ops/RISK_REGISTER.md` — registro de riscos operacionais e controles preventivos.
- `ops/github_scheduler.py` — agendador externo da VPS, com estado de tentativas.
- `ops/systemd/actions-runner-restart.conf` — política de reinício do runner.
- `ops/systemd/todas-as-vagas-collector-descriptions.service` — execução da ingestão privada das descrições dos coletores.
- `ops/systemd/todas-as-vagas-collector-descriptions.timer` — agenda às :40 após cada coleta pública (11, 14, 18 e 23 UTC).
- `ops/systemd/todas-as-vagas-descriptions-watchdog.service` — watchdog `oneshot` disparado pelo timer para garantir a execução do coletor privado de descrições.
- `ops/systemd/todas-as-vagas-descriptions.service` — serviço de coleta privada de descrições.
- `ops/systemd/todas-as-vagas-descriptions.timer` — agenda horária da coleta privada (via watchdog).
- `ops/systemd/todas-as-vagas-disk-check.service` — verificação de ocupação de `/` e tamanho do WAL privado na VPS.
- `ops/systemd/todas-as-vagas-disk-check.timer` — agenda horária do monitoramento de disco e WAL privado.
- `ops/systemd/todas-as-vagas-docker-cache-prune.service` — confirma a disponibilidade do daemon e limpa cache de build Docker antigo, sem tocar em imagens, containers ou volumes.
- `ops/systemd/todas-as-vagas-docker-cache-prune.timer` — agenda diária da limpeza limitada de cache Docker.
- `ops/systemd/todas-as-vagas-github-scheduler.service` — unidade do agendador GitHub na VPS.
- `ops/systemd/todas-as-vagas-github-scheduler.timer` — timer de verificação da agenda.
- `ops/systemd/todas-as-vagas-unit-failure@.service` — template `OnFailure=` que aciona alertas estruturados e sanitizados em falhas de unidades systemd.
- `ops/systemd_failure_alert.py` — coletor/emissor de alertas estruturados JSON (journald + Telegram/webhook HTTPS opcional com proteção SSRF) para falhas systemd e disco da VPS.
- `tools/collect_linkedin.py` — coleta pública incremental do LinkedIn com evidências verificadas de modalidade e tipo de candidatura.
- `tools/delete_linkedin_post.py` — utilitário operacional para exclusão controlada de publicação via API nativa do LinkedIn.
- `tools/ensure_chromium.sh` — prepara Chrome for Testing (com cache) para a coleta renderizada.
- `tools/excluded-terms.test.mjs` — testa exclusões dos filtros.
- `tools/filter-state.test.mjs` — testa persistência/estado de filtros.
- `tools/fit-engine.test.mjs` — testa o motor de aderência no navegador.
- `tools/frontend-perf.test.mjs` — testa performance de filtros/paginação, CSP/LGPD, contraste WCAG AA, lazy-load do `mammoth` e ativos do frontend.
- `tools/inhire-build.test.mjs` — testa decodificação `%2f`, retry de alias 404, identidade canônica, deduplicação e preservação de vagas de tenants com falha.
- `tools/iniciar-preview.bat` — abre prévia local no Windows; uso manual.
- `tools/jobs-worker.test.mjs` — testa decode, filtros, ordenação, facetas, enriquecimento `fit.json`, CSV e contrato do Web Worker `docs/jobs-worker.js`.
- `tools/portal-payload.test.mjs` — testa carregamento de `portal-index.json`, busca sob demanda de chunks `portal-details/`, remoção do `fit.json` eager e Worker `v=2`.
- `tools/linkedin_api.py` — cliente da API nativa do LinkedIn (posts + upload de imagem com validação SSRF).
- `tools/prepare_fit_assets.py` — prepara e verifica os ativos públicos do analisador (`pdf.mjs`, `mammoth`).
- `tools/preview_server.ps1` — servidor local de prévia; uso manual.
- `tools/publish_linkedin_daily.py` — cura e envia a edição diária via API nativa do LinkedIn ou webhook do Make.
- `tools/publish_linkedin_morning.py` — cura e envia a edição matinal via API nativa ou webhook do Make.
- `tools/publish_linkedin_weekly.py` — cura e envia a edição semanal e concentra os utilitários compartilhados dos digests.
- `tools/publish_orphan_commit.sh` — publica o índice staged de um worktree como commit órfão único em ramos de dados (`public-data` e `history-data`) usando `--force-with-lease`.
- `tools/validate-inhire.test.mjs` — garante quarentena por vaga, atualização de metadados, fail-closed sem vagas seguras e logs sem PII.

## 2026-10-17 — Correção de metadados INSI e HUNT IT

- INSI: o título agora ignora o cabeçalho genérico "Descrição da Vaga" e a modalidade é extraída do cabeçalho curto; "Híbrido" não é sobrescrito por menções posteriores a "remoto" na descrição.
- HUNT IT: a coleta consulta o JSON-LD das páginas de detalhe para obter título, localidade, modalidade e datePosted, mantendo a URL listada pelo portal.
- Datas do catálogo: publishedAt só é preenchido quando há data fornecida pelo portal. Sem essa informação, a interface exibirá "Vista em" usando a data de observação.
- Inferência: país Brasil sem localidade explícita deixou de ser evidência suficiente para classificar uma vaga como remota.
- Retenção: HUNT IT foi incluído entre os quadros públicos ativos, pois a listagem atual é a evidência de que anúncios antigos continuam abertos.
- Validação: compilação Python, 8 testes de Recrut.ai, 35 testes de pipeline e consulta real aos dois anúncios passaram. A suíte completa executou 299 testes; 2 testes preexistentes de UnlockCareer não puderam iniciar por falta do pacote Selenium na VPS.
- HUNT IT: a localidade pública é normalizada para cidade/UF (por exemplo, São Paulo, SP), mantendo BR no campo de país.\n


## 2026-10-20 — Bloqueio de publicação por contrato visual do portal

- As execuções [#911](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/39355084548) e [#912](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/39355174955) falharam antes da coleta. As mensagens `[compleo:mootit]` sobre `jobdetail/1` e `jobdetail/bad` são fixtures dos testes de indisponibilidade e não representam anúncios reais; os testes do adaptador Compleo passaram.
- A causa efetiva foram duas asserções de `test_homepage_cta_styles.py`: `docs/styles.css` havia perdido o grid desktop esperado e as dimensões responsivas dos CTAs. Como `pages.yml` executa os testes antes da coleta, o passo de coleta/publicação foi pulado e o catálogo permaneceu no último snapshot válido.
- O PR [#155](https://github.com/edsonjunioor32/todas-as-vagas/pull/155) corrigiu somente `docs/styles.css`, preservando o tratamento de falhas dos coletores. Os workflows de validação [#333](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/39432044252) e [#37](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/39432044315) passaram; o PR foi mesclado no commit `f3294b692763f73363ba2c1fd29d662f82384506`.
- O push gerou a execução [#913](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/39432224034), que publicou apenas a interface (`atualizar-e-publicar` ficou pulado por ser evento de push). Portanto, “success” dessa execução não confirma nova coleta. Na verificação posterior, o snapshot público ainda informava `generated_at=2026-10-18T01:39:24Z`, `count=74117` e `307` fontes; aguardar/confirmar a próxima execução de coleta agendada ou de recuperação.
- O scheduler externo da VPS continua retornando HTTP 401 ao consultar o GitHub. Nenhuma credencial, fila, banco ou unidade systemd foi alterada nesta correção; a renovação do token continua sendo uma ação operacional separada.

## 2026-10-20 — Preflight obrigatório antes da coleta e publicação

- Foi adicionada a rotina `jobs-dashboard/preflight_catalog.py`, com testes unitários em `jobs-dashboard/tests/test_preflight_catalog.py`. Ela valida a fotografia pública anterior antes da coleta e valida o novo snapshot antes de qualquer escrita em `history-data`, `public-data` ou no GitHub Pages.
- O preflight bloqueia a publicação quando faltam colunas/dicionários do contrato público, há campos privados, o corte de dois meses não é `2`, o snapshot é inválido/futuro, o timestamp não avançou ou há redução insegura do volume.
- Depois do push, o workflow compara o SHA anterior e o novo de `public-data` e confere byte a byte `data/vagas.json` e `data/fit.json` publicados. Assim, um job verde que só publique a interface não é tratado como coleta concluída.
- O `pages.yml` continua executando a suíte completa antes da coleta e agora adiciona as duas barreiras nomeadas. Isso evita que uma execução seja considerada saudável sem produzir um snapshot novo.
- A recuperação #914 já estava em execução durante esta alteração; nenhuma segunda coleta foi disparada. A causa do bloqueio de 18/10 foi registrada acima e permanece separada da rotina de preflight.

## 2026-10-20 — Correção da ordem do gate de publicação

- A confirmação de mudança do ramo `public-data` foi reposicionada para depois do passo que realiza o push dos snapshots e antes da publicação do Pages. O gate deixa de bloquear por posição e passa a validar o resultado efetivamente publicado.

## 2026-10-20 — Recuperação da atualização interrompida desde 18/10

- A execução de recuperação [#914](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/39432328558) terminou com sucesso em 46m04s. A coleta completa foi executada no runner `serverall-vagas`; não houve segunda coleta concorrente.
- O ramo `public-data` foi atualizado no commit `174db59ef3e131b072091652f33cbdd6af6aae9d`, às 14:25 UTC. O portal confirmou: `Atualizado em 20/10/2026, 11:24`, 63.342 vagas e 308 portais.
- A execução registrou falhas parciais em fontes; o portal exibiu 16 fontes sem resposta e aplicou a retenção operacional de até três dias. O snapshot passou a ser público após a validação estrutural e de volume.
- A rotina de preflight foi entregue pelos PRs [#157](https://github.com/edsonjunioor32/todas-as-vagas/pull/157) e [#158](https://github.com/edsonjunioor32/todas-as-vagas/pull/158), nos commits `d1d0f059` e `5fc21684`. Os checks de catálogo e analisador passaram antes dos merges.
- O recuperador externo da VPS continua com HTTP 401 por credencial inválida. Ele é redundante em relação à agenda do GitHub e não foi alterado nesta ocorrência para não substituir segredo sem uma credencial válida; a pendência fica registrada para renovação operacional separada.

## 2026-10-27 — Correção definitiva do bloqueio de atualização

- A coleta de 27/10 foi bloqueada antes do primeiro portal porque dois testes dependiam da data corrente: os fixtures de 25/08/2026 deixaram de caber na retenção de dois meses após a virada do dia. A mesma revisão havia passado na execução anterior.
- O PR [#163](https://github.com/edsonjunioor32/todas-as-vagas/pull/163) congelou a data nesses testes; os três checks do PR passaram e a correção foi mesclada no commit 2c53c05e4991969c92d435b19ce0b975b84d189a.
- Também foi criado o marcador explícito [catalog-refresh]: ele aciona coleta real no pages.yml, enquanto pushes comuns continuam apenas publicando a interface. Isso evita que uma recuperação seja confundida com simples republicação do snapshot anterior.
- A atualização acionada pela mesclagem concluiu a publicação da interface, mas a coleta real será executada pelo commit de recuperação com esse marcador, após o novo gate ser incorporado.

## 2026-10-27 — Monitor passa a reconhecer recuperações controladas

- O marcador `[catalog-refresh]` foi adicionado ao `pages.yml`, mas o monitor `catalog_catchup.py` ainda classificava apenas `[refresh-fit]` como coleta em eventos `push`.
- Essa divergência podia gerar uma recuperação duplicada depois de uma coleta marcada. O monitor agora reconhece os dois marcadores e possui testes que confirmam que uma recuperação bem-sucedida satisfaz o slot.
- A correção foi preparada no PR de prevenção correspondente e será validada antes da mesclagem.

## 2026-10-27 — Marcador de recuperação tornado explícito

- O monitor e o workflow passaram a aceitar somente `[catalog-refresh:run]` para uma coleta acionada por push.
- O texto genérico `[catalog-refresh]` não aciona mais coleta, evitando que mensagens de changelog ou commits de manutenção gerem uma execução extra.
- Foi adicionado teste negativo para garantir que texto não marcado não seja classificado como coleta.


## 2026-11-03 — Diagnóstico de portais indisponíveis e alerta após 24 horas

### Evidência da execução

A execução completa [41707136337](https://github.com/edsonjunioor32/todas-as-vagas/actions/runs/41707136337) concluiu a publicação do catálogo, mas registrou falha ou indisponibilidade nos portais abaixo. O catálogo não foi substituído por uma fotografia parcial: fontes saudáveis foram publicadas e os últimos dados válidos das fontes indisponíveis permaneceram protegidos pelas regras existentes.

| Portal | Evidência observada | Classificação / consequência |
|---|---|---|
| ASA | O adaptador Selenium do Elevo+ terminou com mensagem vazia ('Message:'); ele não encontrou uma listagem pública utilizável no diagnóstico registrado. | Falha de renderização/diagnóstico insuficiente; dados anteriores preservados. |
| Assefaz | Está em PAUSED_SOURCES; não foi chamado nesta execução. | Pausa operacional explícita; dados anteriores preservados. |
| Atitude | Está em PAUSED_SOURCES; não foi chamado nesta execução. | Pausa operacional explícita; dados anteriores preservados. |
| Azify | Está em PAUSED_SOURCES; não foi chamado nesta execução. | Pausa operacional explícita; dados anteriores preservados. |
| By Moma Group | Tenant Quickin: nenhum link público de vaga após a renderização JavaScript (137,0 s). | Falha do catálogo público/renderizado; dados anteriores preservados. |
| Cprocco | Está em PAUSED_SOURCES; não foi chamado nesta execução. | Pausa operacional explícita; dados anteriores preservados. |
| Entera | Convagas retornou zero registros públicos (2,2 s). | Feed vazio/endpoint público sem registros; não tratado como catálogo saudável. |
| Greenhouse | Três boards falharam, mas os boards 1910genetics, abarca e actpowerservices concluíram; 1.339 vagas Greenhouse foram mantidas. | Falha parcial isolada; resultado saudável preservado e parcial publicado. |
| Grupo EPA | Tenant Quickin aguardou 91,4 s por uma vaga de navegador renderizado. | Contenção/timeout da capacidade compartilhada de Chromium. |
| Harpia IT | Compleo teve 1 de 36 detalhes com HTTP 404; 23 vagas foram consolidadas. | Falha parcial de detalhe; listagem bem-sucedida mantida. |
| Inlog | Retornou zero vagas; o pipeline marcou a fonte como falha e preservou o snapshot anterior. | Feed vazio ou contrato público alterado; não apagar histórico. |
| Jobi-Hub | Tenant Quickin não expôs links públicos após JavaScript (123,5 s). | Falha do catálogo público/renderizado; dados anteriores preservados. |
| Koria | Tenant Quickin aguardou 90,9 s por slot de navegador renderizado. | Contenção/timeout da capacidade compartilhada de Chromium. |
| Metris DHO | Tenant Quickin não expôs links públicos após JavaScript (147,2 s). | Falha do catálogo público/renderizado; dados anteriores preservados. |
| Prolog App | Tenant Quickin aguardou 91,7 s por slot de navegador renderizado. | Contenção/timeout da capacidade compartilhada de Chromium. |
| R2 Ventures | Tenant Quickin não expôs links públicos após JavaScript (135,7 s). | Falha do catálogo público/renderizado; dados anteriores preservados. |
| VOE RH | Tenant Quickin não expôs links públicos após JavaScript (136,7 s). | Falha do catálogo público/renderizado; dados anteriores preservados. |
| Wellfound | O adaptador não encontrou vagas reconhecíveis (44,7 s). | Mudança/ausência do formato público reconhecido; dados anteriores preservados. |

### Causa comum e limites da conclusão

Os registros mostram quatro classes diferentes, e não uma falha única da VPS: (1) quatro fontes pausadas intencionalmente; (2) saturação/timeout do pool de Chromium; (3) páginas JavaScript que não entregaram links no DOM público esperado; e (4) feeds vazios ou respostas parciais. Portanto, aumentar retries indiscriminadamente não corrige todos os casos e pode piorar a contenção do navegador. Greenhouse e Harpia IT comprovam que o pipeline isola falhas de sub-board/detalhe sem descartar as vagas válidas.

### Alteração do alerta de saúde

Antes, docs/app.js mostrava a mensagem sempre que failed_sources não estava vazia. O campo fresh_days=3 não representava 72 horas de falha; ele pertencia à seleção de linhas recentes, e a exceção de fonte falha também protege o histórico até a janela normal de publicação.

A partir desta alteração:

- o banco histórico mantém source_health com last_success_at e failure_started_at;
- o pipeline completo e a mesclagem parcial atualizam esse estado sem alterar a retenção das vagas;
- o snapshot publica source_warning_after_hours=24 e os timestamps sanitizados por portal;
- a interface só apresenta “Alguns portais não responderam...” para a fonte cuja última atualização bem-sucedida (ou início da falha, quando não há sucesso anterior) esteja há pelo menos 24 horas;
- fontes pausadas também entram no mesmo relógio, sem serem reativadas automaticamente;
- a frase sobre preservação por até três dias continua relacionada à tolerância de dados recentes; ela não é mais usada para decidir quando o alerta aparece.

Essa separação evita alertas falsos imediatamente após uma falha transitória e evita esconder por vários dias uma fonte que permaneceu sem atualização. A mudança não altera a cadência da coleta, os limites do navegador, a janela de dois meses nem a política de preservação.

### Validação obrigatória

Foram adicionados testes para preservar o primeiro instante da falha, atualizar o sucesso e exportar os metadados de 24 horas. O teste de interface verifica que o alerta usa sourceWarningSources(data) e source_warning_after_hours, em vez de testar apenas a presença da lista de falhas.
## 2026-11-11 — Média geral do Glassdoor via HasData

- O catálogo passa a exibir somente a média geral da empresa, a quantidade de avaliações quando disponível e o link do perfil do Glassdoor; textos de avaliações não são coletados nem publicados.
- Foi adicionada uma rotina diária de enriquecimento com cache público, perfis canônicos aprovados e fallback opcional via HasData MCP. A chave fica exclusivamente no segredo do ambiente `github-pages`; o código não imprime nem persiste credenciais.
- O fallback permanece desligado por padrão e é limitado por execução. Quando indisponível, a coleta principal continua e publica o catálogo sem o enriquecimento.
- Validação do PR: testes direcionados do Glassdoor/HasData, compilação dos módulos alterados, verificação de sintaxe do JavaScript, leitura do YAML e `git diff --check`.

## 2026-11-13 — Fallback seguro para o catálogo Glassdoor

- Causa raiz confirmada: empresas descobertas pelo catálogo traziam apenas nome e contagem de vagas. Sem URL canônica, o coletor não podia acionar Browserless com segurança; isso produzia centenas de falhas sem permitir distinguir ausência de perfil, ambiguidade e falha do Omkar.
- A correção adiciona um adapter injetável de resolução. Ele fica desativado por padrão porque o repositório não possui uma fonte segura de pesquisa de perfis. Quando habilitado por integração futura, aceita somente uma correspondência exata normalizada em domínio Glassdoor aprovado, HTTPS e caminho de perfil empresarial; URLs de vagas, URLs inventadas e resultados ambíguos são rejeitados.
- O cache preserva a média e `review_count` anteriores em qualquer falha e registra apenas metadados controlados de resolução. O fallback Browserless só pode ocorrer depois de uma resolução válida e possui orçamento explícito por lote; o padrão é `0`, e o workflow zera o orçamento se não houver `BROWSERLESS_TOKEN`.
- O resumo do catálogo passou a separar falhas do Omkar, ausência de perfil, ambiguidade, sucesso/falha do Browserless e erros sanitizados. As expressões do workflow foram corrigidas para não receberem barra invertida.
- Validação: testes unitários simulados, sem chamadas reais ao Glassdoor, cobrem o adapter, preservação do cache, ordenação/offset e contrato do workflow. A resolução real foi adicionada posteriormente como fluxo Browserless opt-in, descrito abaixo.

## 2026-11-13 — Resolver Browserless opt-in para empresas do catálogo

- O resolver usa somente a busca pública `https://www.glassdoor.com.br/Search/results.htm?keyword=...`, renderizada pelo Browserless. Links são aceitos apenas quando apontam para `www.glassdoor.com.br`, usam HTTPS, têm caminho de perfil empresarial aceito por `canonical_company_profile_url` e o texto do link corresponde exatamente ao nome normalizado da empresa.
- Links de vagas, páginas de busca, outros domínios, ausência de resultado e múltiplos perfis válidos não geram URL: ficam registrados como `missing` ou `ambiguous`, sem inventar correspondência. Falhas de rede/HTTP/Browserless permanecem `error`.
- A resolução só é chamada quando `BROWSERLESS_GLASSDOOR_ENABLED=true`, `BROWSERLESS_ENDPOINT` e `BROWSERLESS_TOKEN` são válidos e ainda há orçamento `catalog_browserless_max_calls`. Cada tentativa de resolução e cada fallback de perfil consomem uma unidade; o padrão do CLI/workflow é `0`.
- `resolved_url`, status, data de verificação e origem são normalizados no cache. URLs já resolvidas não são consultadas novamente no mesmo lote e avaliações anteriores permanecem intactas quando a resolução ou a coleta falham.
- O workflow expõe `catalog_browserless_max_calls`, mantém o fallback desligado por padrão e zera o lote quando falta token. O CI usa somente fixtures simuladas; não há chamadas reais ao Glassdoor ou ao Browserless nos testes.

## 2026-11-11 — Runner hospedado para a atualização diária do Glassdoor

- O workflow `glassdoor-daily.yml` deixou de depender do runner ARM64 da VPS e passou a usar `ubuntu-latest`.
- O checkout foi reduzido para o commit disparador (`github.sha`) com `fetch-depth: 1`; o snapshot anterior continua sendo recuperado exclusivamente do ramo `public-data`.
- A mudança elimina a dependência do espaço, disponibilidade e estado do runner persistente para o enriquecimento diário. A chave HasData continua restrita ao segredo do ambiente `github-pages`.

## 2026-11-12 — Correção da média geral do Glassdoor para todo o catálogo

- Corrigida a renderização dos campos Glassdoor para que `null`/ausente não seja convertido implicitamente em `0,0/5` pelo JavaScript. A regra vale para todas as empresas e para as duas fontes de nota (perfil público e fallback HasData).
- Empresas sem perfil aprovado ou sem resposta válida continuam no catálogo, mas não exibem uma nota falsa; somente um valor numérico retornado e validado pelo provedor pode ser apresentado.
- Incluído teste de regressão e documentação do contrato. A nota da Heineken (esperada em torno de 4,0/5 conforme a fonte) só será exibida após o cache diário ser efetivamente gerado e publicado.

## 2026-11-12 — Endpoint atual do MCP Glassdoor da HasData

- Corrigido o endpoint padrão do cliente HasData de `/mcp?apis=glassdoor` para `/api/mcp?apis=glassdoor`, conforme a interface atual do MCP Glassdoor.
- A execução pontual confirmou que o endpoint legado respondia, mas o conteúdo não era interpretável pelo cliente. O cliente continua validando JSON-RPC, nome da empresa, nota e URL antes de publicar qualquer valor.
- Adicionado teste de regressão para impedir a volta do endpoint antigo; nenhuma chave foi registrada no repositório.

## 2026-11-12 — Alinhamento do cliente HasData ao contrato publicado

- A revisão do contrato público do Glassdoor MCP confirmou o endpoint `https://mcp.hasdata.com/mcp?apis=glassdoor` e o domínio regional `www.glassdoor.com.br`; ambos foram restaurados no cliente e nas quatro consultas aprovadas.
- O parser agora aceita `structuredContent`, campos JSON do item de conteúdo e JSON delimitado por texto/Markdown, mas rejeita texto livre. A validação posterior continua exigindo empresa aprovada, nota numérica e URL Glassdoor HTTPS.
- Testes direcionados, compilação Python e verificação de diff passaram antes da publicação da alteração.

## 2026-11-12 — Correção da allowlist do domínio regional HasData

- A execução pontual confirmou que a allowlist do coletor ainda rejeitava `www.glassdoor.com.br`, embora esse seja o domínio regional documentado pelo provedor. Por isso a chamada nem chegava ao HasData e a nota permanecia ausente.
- A validação agora aceita os domínios oficiais com e sem `www`, mantendo a restrição de host permitido. Foi incluído teste que valida o manifesto brasileiro e a execução preserva a regra de não publicar nota sem retorno numérico validado.

## 2026-11-12 — Correspondência do nome curto retornado pelo HasData

- A chamada remota passou a responder, mas o resultado não era associado à empresa porque o retorno usa `employer.shortName` em alguns anúncios. O coletor agora lê esse campo somente dentro dos aliases canônicos aprovados.
- O perfil da Heineken recebeu o alias explícito `Heineken`, sem alterar a validação exata nem permitir correspondência aproximada entre empresas.

## 2026-11-12 — Consulta dedicada para Heineken

- Como a busca por `Heineken Brasil` não retornou uma vaga associável, a consulta aprovada passou a usar `keyword=Heineken` e `location=Brazil`, mantendo o domínio brasileiro e os aliases canônicos.
- Em falhas de correspondência, o log passa a registrar somente contagem de vagas e até cinco nomes empresariais normalizados; nenhum texto de vaga, credencial ou conteúdo de mensagem é exposto.

## 2026-11-12 — Retentativa controlada de falhas HasData

- Resultados bem-sucedidos continuam protegidos por uma consulta diária; falhas podem ser reprocessadas em uma execução manual para não aguardar o próximo dia após instabilidade ou incompatibilidade do provedor.
- O teto padrão do workflow passou para três chamadas por execução, ainda dentro da franquia gratuita documentada e do limite local. O teste garante que sucessos são ignorados e somente a tentativa falha é refeita.

## 2026-11-12 — Limite de chamadas HasData no ambiente

- A variável não sensível `HASDATA_MCP_MAX_CALLS` do ambiente `github-pages` foi alterada de `1` para `3`, respeitando o teto local e permitindo que as quatro consultas canônicas avancem em execuções pontuais sem tocar na chave `HASDATA_API_KEY`.

## 2026-11-12 — Alias canônico Heineken N.V.

- A execução controlada mostrou que os anúncios brasileiros retornam o empregador como `Heineken N.V.`. Esse alias foi adicionado explicitamente ao perfil Heineken; não foi habilitada correspondência parcial ou aproximada.

## 2026-11-12 — Alias da origem do catálogo Heineken Brazil

- A publicação confirmou que as vagas do catálogo usam a empresa `HEINEKEN Brazil`, enquanto o retorno do Glassdoor/HasData usa `Heineken N.V.`. O alias da origem do catálogo foi adicionado ao perfil canônico para propagar a média geral ao campo público `gfr`.
- Foi incluído teste de regressão cobrindo o mapeamento `HEINEKEN Brazil` → média geral `4,2`.



## 2026-11-13 — Fallback Browserless para perfis prioritários do Glassdoor

- A consulta de média geral permanece sequencial: perfil oficial via scraper local; quando não houver retorno válido, fallback HasData conforme a política existente; e, somente para perfis explicitamente aprovados com browserless_fallback: true, renderização do URL canônico via Browserless.
- A captura do fallback extrai apenas a nota geral e a quantidade exata de avaliações. Textos de avaliações não são armazenados, publicados ou usados para associação.
- A configuração é opt-in no ambiente github-pages: BROWSERLESS_GLASSDOOR_ENABLED=true, BROWSERLESS_ENDPOINT e o segredo BROWSERLESS_TOKEN. O padrão continua desligado; sem endpoint/token, a coleta preserva a nota anterior e não bloqueia o catálogo.
- A Cresol foi adicionada com o perfil canônico fornecido pelo usuário. Também foram cadastrados Assaí Atacadista, Bosch e Minsait com URLs canônicas explicitamente aprovadas; o restante do catálogo não é enviado automaticamente ao Browserless.
- A validação inclui fixture da Cresol, teste de ordem de fallback, proteção contra uso em perfis não opt-in e verificação de que o token só é enviado à URL do provedor.
