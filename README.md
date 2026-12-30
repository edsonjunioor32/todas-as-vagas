> 🟢 **OPEN TO WORK:** Sou Analista de Suporte N2 Sênior / Sustentação de Sistemas com vasta experiência em Meios de Pagamentos e APIs. Estou em busca de recolocação. [Conecte-se comigo no LinkedIn](https://www.linkedin.com/in/edson-paiva-jr/)

# Todas as vagas — índice multiportal no GitHub Pages

Este projeto consulta fontes públicas de vagas, converte os formatos diferentes para uma base única e publica um painel pesquisável no GitHub Pages. A atualização ocorre quatro vezes por dia e continua mesmo quando um portal isolado fica temporariamente indisponível.

O painel publica somente vagas anunciadas nos **últimos dois meses**. Quando um portal não fornece uma data de publicação confiável, o sistema usa a primeira data em que encontrou o anúncio e o remove após dois meses.

## Contexto atual e integrações

O `todas-as-vagas` é o repositório central do catálogo: coleta vagas em fontes públicas, normaliza os formatos, elimina duplicidades, aplica as regras de qualidade e publica o painel no GitHub Pages.

O projeto não é apenas uma página estática. Ele mantém a fotografia pública do catálogo para que os canais de distribuição consultem a mesma base, sem duplicar a coleta nem expor credenciais.

Para localizar a função de cada arquivo rastreado e o histórico de incidentes, consulte o [mapa operacional do repositório](ops/OPERATIONS_CHANGELOG.md#mapa-dos-arquivos-rastreados). O [mapa do ecossistema](ops/ECOSYSTEM_MAP.md) cobre as branches de dados, os repositórios dos bots, o agente, a VPS e os riscos de mudanças nos workflows.

### Site e dados publicados

- **Portal público:** [Todas as Vagas](https://edsonjunioor32.github.io/todas-as-vagas/).
- **Código e interface:** a branch `main` contém os adaptadores, o pipeline, os testes e o diretório `docs` publicado no GitHub Pages.
- **Snapshot para consumo:** a branch `public-data` mantém `data/vagas.json` e `data/fit.json`. O snapshot de vagas pode ser lido por integrações pelo endereço [raw do catálogo](https://raw.githubusercontent.com/edsonjunioor32/todas-as-vagas/public-data/data/vagas.json).
- **Histórico:** a branch `history-data` armazena o banco SQLite compactado usado para preservar o histórico entre atualizações.

### Integração com Telegram

O canal do Telegram é uma saída de notificações do catálogo. O workflow [`telegram.yml`](.github/workflows/telegram.yml) deste repositório fica disponível para execução manual, testes pontuais, reenvios e operação controlada. Ele compara o snapshot atual com um snapshot anterior e mantém o estado das notificações para evitar reenvios desnecessários.

A distribuição automática regular do canal é mantida no repositório dedicado do Telegram. Quando este workflow é executado, ele usa somente os secrets `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`; os valores nunca devem ser gravados no código ou no README.

### Integração com WhatsApp

O bot do WhatsApp fica no repositório separado [`botwhats`](https://github.com/edsonjunioor32/botwhats). Ele consulta o snapshot público da branch `public-data` e usa o OpenWA como gateway para receber e enviar mensagens.

Na arquitetura atual:

1. este repositório coleta e publica `data/vagas.json`;
2. o `botwhats` baixa esse snapshot e mantém uma cópia local em seu volume Docker;
3. o OpenWA, executado na VPS Oracle, entrega as mensagens ao WhatsApp;
4. o bot responde às consultas e encaminha a pessoa candidata ao portal oficial.

O bot e o OpenWA não dependem de uma aba do navegador para o catálogo ser atualizado. A comunicação interna entre os containers usa a rede Docker `openwa_net`, com o OpenWA acessível ao bot por `http://openwa:2785`. As chaves do OpenWA, do webhook e demais credenciais pertencem ao ambiente do `botwhats`/VPS e não devem ser adicionadas a este repositório.

### Fluxo completo

```text
Fontes públicas
      ↓
Coleta, normalização, deduplicação e validação
      ↓
Snapshot público (public-data/data/vagas.json)
      ├── GitHub Pages: portal pesquisável
      ├── Telegram: notificações de novas vagas
      └── WhatsApp: consulta interativa pelo botwhats/OpenWA
```

Assim, o catálogo permanece em um único ponto de verdade: uma atualização bem-sucedida alimenta o site e deixa os dados disponíveis para os dois canais, enquanto cada canal mantém sua própria camada de entrega e suas próprias credenciais.

## Portais incluídos

- Brasil: **InHire, Empregare, Gupy, Sólides, Recrut.AI, Taggui RH, GeekHunter, Nerdin e InfoJobs**;
- globais: **The Muse, Remotive, Jobicy, Remote OK, Himalayas, Working Nomads, Arbeitnow e We Work Remotely**;
- busca pública especializada: **LinkedIn**, incluindo vagas com todos os tipos públicos de candidatura;
- páginas públicas de empresas: **Stone, iFood, PicPay, Banco Original, Braskem, GM Financial, Dell Technologies, ArcelorMittal, Grupo Mateus, AutoZone, NOV, Arcor Brasil, Greenhouse Brasil, Lever e Ashby**.

O painel permite combinar pesquisa livre com filtros de cidade, portal, modalidade, mercado, área, senioridade, data, vagas afirmativas para PcD e oportunidades encontradas em mais de um portal. A decodificação, filtragem, ordenação, contagem de facetas e exportação CSV rodam em segundo plano via Web Worker (`docs/jobs-worker.js`, com fallback transparente na thread principal). O campo de cidade oferece sugestões a partir das localidades presentes na base e também aceita digitação livre. O botão de tema no cabeçalho alterna entre os modos claro e escuro, salva a escolha no navegador e, na primeira visita, respeita a preferência do sistema. O Google Analytics (`docs/analytics.js`) mede visitas e interações por padrão. O botão no rodapé permite desativar as métricas. A recusa salva, DNT, GPC e falhas de leitura da preferência bloqueiam a coleta. Se o navegador impedir a gravação, a recusa vale para a página atual e o rodapé avisa que a escolha não foi salva.

## LinkedIn — vagas públicas

O workflow [`linkedin-jobs.yml`](.github/workflows/linkedin-jobs.yml) consulta duas vezes ao dia (10h e 22h UTC) as listagens públicas do LinkedIn, sem login, cookies ou credenciais de uma conta, em modo incremental mesclado ao snapshot anterior. A coleta busca vagas públicas no Brasil sem restringir o tipo de candidatura e aplica uma janela de **60 dias**. O padrão solicita até **1.000 resultados gerais** e permite que a busca remota complementar consulte até **1.000 anúncios brutos**. Depois da deduplicação entre as consultas, a execução guarda no máximo **1.200 anúncios únicos**; duplicatas não consomem esse teto. O mesmo limite individual vale para cada consulta no modo com termos. A quantidade final pode ficar abaixo de 1.200 quando a fonte retornar menos vagas únicas, e o resumo informa resultados, duplicatas e os limites aplicados.

A modalidade é marcada somente quando há selo capturado na página individual do LinkedIn, uma declaração explícita e inequívoca na descrição ou um dos casos manuais documentados. Se não houver evidência suficiente, o portal mantém a vaga e mostra a modalidade como não informada. O filtro remoto serve apenas para ampliar a descoberta e não determina a modalidade. Para cada anúncio, o snapshot registra `applicationType` (`easy_apply`, `external` ou `unknown`), `applicationVerified` e `applicationEvidence`: candidatura simplificada exige CTA explícito; candidatura externa exige marcador explícito ou CTA com link externo verificável. Texto genérico “Candidatar-se/Apply”, sinais conflitantes ou ausência de evidência ficam como `unknown`, sem excluir a vaga. A captura enviada pelo usuário registra a vaga Dexian 4479109326 como Easy Apply e remota. Esses campos servem para auditoria e não mudam o layout do portal.

O resultado é gravado em `docs/data/linkedin_vagas.json`, validado antes do commit e incorporado ao catálogo via `repository_dispatch` (`linkedin_refresh`). No `pages.yml`, esse evento executa em modo `LINKEDIN_ONLY=true` (`jobs-dashboard/pipeline.py --sources linkedin`), atualizando somente o segmento LinkedIn no histórico e no snapshot `public-data`, preservando integralmente o `fit.json` anterior e sem bloquear os slots agendados de coleta completa do catálogo.

A fonte publica somente metadados e o link oficial da vaga. Descrições completas não entram no snapshot. Se o LinkedIn estiver indisponível, o snapshot estiver vazio ou ficar desatualizado, a etapa é interrompida sem substituir os dados válidos anteriores; as demais fontes continuam seguindo a agenda normal.
## Gupy via MCP público de candidatos

A coleta da Gupy usa o servidor MCP público de candidatos (`search_jobs` e, nas páginas monitoradas, `get_job_by_id`), sem credencial de recrutador. A consulta ampla percorre até 10.000 resultados por execução; buscas complementares por termos de diferentes áreas podem acrescentar até cinco páginas de 100 resultados por termo. Isso respeita o limite de paginação do MCP, mas não representa uma exportação integral das aproximadamente 82 mil oportunidades que o índice reporta. A coleta remove bancos de talentos e páginas confidenciais, exige data de publicação dentro de dois meses e descarta prazos já expirados. Como o MCP pode informar o total apenas como o tamanho da página, o coletor continua a paginação enquanto as páginas vierem completas. Em caso de rate limit ou indisponibilidade, somente a Gupy é marcada como falha e seu cache antigo não é exibido como atual; as outras fontes seguem normalmente.

## Sólides, Recrut.AI, Taggui RH, GeekHunter e InfoJobs

A Sólides é consultada pelo catálogo público utilizado pelo próprio portal. A interface pública é percorrida em páginas de **20 registros** e cada atualização cobre até as **12.000 vagas mais recentes** (`SOLIDES_MAX_PAGES=600`). Aumentar muito esse valor também aumenta o tempo, a carga da coleta e a possibilidade de limitação temporária pelo portal. A deduplicação pode reduzir a quantidade efetivamente incorporada.

A Recrut.AI é consultada pelas páginas públicas de empresas hospedadas na plataforma: Petlove, Economart, Grupo Savegnago (incluindo a sublistagem do Paulistão Atacadista), Grupo Luck, Grupo Koch, Atakarejo, Grupo Bravante, Supermercados Vianense, Recibom, Atacadão Dia a Dia, Grupo Vanguarda, Laticínios Tirol, Novo Mateus e Insi. As rotas individuais `/job/XXXXXX` são apenas detalhes das vagas e não são registradas como portais separados. O coletor usa o código nativo da vaga, remove parâmetros de rastreamento e consolida a sublistagem do Paulistão com o tenant Savegnago.

A página geral da Taggui RH é coletada separadamente. Links incompletos terminados apenas em `/job/` e detalhes que já não estão disponíveis são ignorados; se uma fonte não expuser vagas válidas, a falha fica isolada das demais.

A GeekHunter é consultada pelas páginas públicas de vagas, que já entregam dados estruturados no HTML. O adaptador percorre todas as páginas disponíveis, normaliza modalidade, localização, senioridade, remuneração e tecnologias e não publica a descrição integral.

O InfoJobs é consultado pela busca pública geral, ordenada pelas mais recentes. A integração percorre a paginação pública até o limite configurado, preserva as modalidades indicadas em cada anúncio e deixa o filtro global de dois meses remover vagas antigas. Como o portal exige JavaScript e protege requisições HTTP simples com WAF, a atualização usa o Chrome já disponível no executor do GitHub Actions, sem login e sem acessar dados de candidatos. Os limites podem ser ajustados por `INFOJOBS_MAX_JOBS` e `INFOJOBS_MAX_SCROLLS`.

O quadro **Positivo S+** é coletado separadamente pelo board público da Pandapé (`positivosmais.pandape.infojobs.com.br`). Como a listagem é carregada por JavaScript, o adaptador usa o navegador renderizado do executor, percorre as vagas públicas exibidas pelo quadro e mantém a empresa como o portal `positivosmais`, sem misturá-la à busca geral do InfoJobs.

## Stone e iFood

As páginas de carreiras da **Stone** e do **iFood** utilizam o Greenhouse. O pipeline consulta a API pública dos dois quadros e mantém cada empresa como uma origem própria no filtro de portal. São importados cargo, localidade, modalidade, data original de publicação, área, tipo de contrato quando informado e o link oficial da candidatura. A descrição é usada somente em memória para classificação e não é publicada no painel.

## Greenhouse com vagas brasileiras

O Greenhouse não oferece um endpoint público que enumere todas as empresas. A API oficial exige conhecer previamente o identificador de cada página. Para ampliar a cobertura sem tornar as atualizações diárias pesadas, o projeto usa duas rotinas separadas:

- a coleta normal consulta somente o catálogo já validado de empresas que possuem vagas localizadas explicitamente no Brasil;
- aos domingos, uma descoberta independente verifica um catálogo amplo de identificadores públicos e atualiza a lista brasileira.

O catálogo inicial inclui RD Station, AB InBev, Capco, ClassPass, Coinbase, Delivery Associates, EBANX, Figma, GitLab, Miro, Newsela, Parse Biosciences, Pie Insurance, Pinterest, Ripple, Roofr, Smartly, SumUp, VTEX, Wildlife Studios e Wiz. Stone e iFood continuam como fontes próprias, evitando duplicidades.

Somente anúncios cuja localidade mencione Brasil, Brazil, uma cidade brasileira reconhecida ou uma UF válida entram no painel. Vagas descritas apenas como “Global”, “Worldwide” ou “LATAM” não são importadas. O corte geral de dois meses continua sendo aplicado depois dessa seleção.

A descoberta semanal faz parte do workflow `.github/workflows/pages.yml` e também pode ser executada em uma operação manual pelo **Actions**. A lista resultante fica em `jobs-dashboard/data/greenhouse_br_companies.json`; recuperações automáticas de uma coleta não repetem essa descoberta ampla.

## Empresas no Oracle Recruiting Cloud

O painel consulta páginas públicas no Oracle Recruiting Cloud de **PicPay, Banco Original, Braskem, GM Financial, Dell Technologies, ArcelorMittal, Grupo Mateus, AutoZone, NOV e Arcor Brasil**. Cada empresa permanece como uma origem própria no filtro de portal. O adaptador importa cargo, localidade, modalidade quando informada, data de publicação, categorias estruturadas e o link oficial da candidatura. Como a AutoZone utiliza uma página global, somente anúncios cujo país é confirmado como Brasil são publicados no painel.

A consulta usa páginas de até 200 registros ordenadas da publicação mais recente para a mais antiga. Até quatro páginas são consultadas em paralelo e, ao alcançar uma vaga anterior ao corte de dois meses, a paginação daquela empresa é encerrada imediatamente. Isso reduz o tempo da atualização sem retirar vagas que ainda estejam dentro do período solicitado. O paralelismo pode ser ajustado por `ORACLE_WORKERS` entre 1 e 6. Descrições e outros textos integrais não são gravados na fotografia pública.

## Empregare: MCP oficial

A coleta automática da Empregare usa o servidor MCP público oficial (Streamable HTTP, sem login, ferramenta `buscar_vagas`):

```text
https://www.empregare.com/api/mcp
```

O adaptador principal está em `jobs-dashboard/sources/empregare.py`, com paginação sequencial, respeito a rate limit (HTTP 429) e classificação de erros tipados. Para consultas interativas ou diagnósticas:

```powershell
python jobs-dashboard\empregare_mcp.py --query "suporte" --localidade "João Pessoa" --itens 20
python jobs-dashboard\empregare_mcp.py --list-tools
```

## Publicação no GitHub Pages

O workflow canônico de coleta e publicação vive em `.github/workflows/pages.yml` na branch `main`:

1. Em **Settings → Pages → Build and deployment → Source**, mantenha **GitHub Actions**.
2. Em **Actions**, selecione **Atualizar vagas multiportal e publicar GitHub Pages** para acionar uma execução manual (`workflow_dispatch`) quando necessário.
3. Revise sempre o [mapa de riscos](ops/ECOSYSTEM_MAP.md) e o [histórico operacional](ops/OPERATIONS_CHANGELOG.md) antes de alterar agendas, branches de dados ou notificadores.

Mantendo o nome atual do repositório, o endereço publicado permanece:

```text
https://edsonjunioor32.github.io/todas-as-vagas/
```

## Atualização automática

O workflow `.github/workflows/pages.yml` é executado diariamente às **08h07**, **11h07**, **15h07** e **20h07**, no horário de Brasília/Fortaleza (`11h07`, `14h07`, `18h07` e `23h07` UTC), além de permitir execução manual. A rotina:

1. usa os catálogos já validados da InHire e do Greenhouse, atualizando as descobertas pesadas semanalmente (domingo) ou sob acionamento manual;
2. coleta portais independentes com concorrência limitada, cache de detalhes (`detail_cache`) e isolamento de falhas;
3. normaliza área, senioridade, modalidade, localização, salário e indicadores PcD com data de referência unificada em BRT (`America/Sao_Paulo`, via `snapshot_contract.py`);
4. elimina duplicidades nativas e identifica anúncios equivalentes entre portais;
5. descarta anúncios publicados há mais de dois meses e atualiza o histórico SQLite (com `VACUUM` automático quando o freelist excede 15%);
6. gera o snapshot `vagas.json` (esquema v4) e o índice público de aderência `fit.json`;
7. valida estrutura, contrato, links, contagens e PII (`validate_snapshot.py` e `validate_fit.py`);
8. publica `history-data` e `public-data` como commits órfãos únicos (`tools/publish_orphan_commit.sh`, evitando crescimento ilimitado do histórico Git) e implanta o diretório `docs` no GitHub Pages.

Se um portal falhar, os demais continuam. Resultados vistos recentemente podem permanecer no painel por até três dias, evitando que uma indisponibilidade momentânea esvazie uma fonte inteira.

O monitor `.github/workflows/catalog-catchup.yml` roda em GitHub-hosted Ubuntu cerca de 38 minutos depois de cada horário principal e também verifica a conclusão da coleta. Se não houver execução ativa ou sucesso no horário, ele solicita uma única recuperação automática para aquele horário, reaproveitando checkpoints. Essa recuperação aparece como `repository_dispatch` com o nome **Recuperação automática do catálogo**; se ela também falhar, o monitor abre ou atualiza um alerta em vez de iniciar um ciclo de novas execuções. A tentativa seguinte fica para o próximo horário normal.

O agendador externo da VPS (`ops/github_scheduler.py`) consulta o histórico paginado de execuções e mantém estado privado por horário. Ele reconhece a recuperação do monitor como coleta, ignora atualizações parciais `[linkedin-refresh]` nos slots de catálogo completo, limita tentativas e só repete um disparo próprio após identificar uma execução correspondente que terminou com falha. Se o GitHub aceitar um POST mas não expuser a execução correspondente, o agendador **não tenta novamente às cegas**: registra `SCHEDULER_ALERT=dispatch_unconfirmed` para investigação. A fila do monitor conserva somente a verificação pendente mais recente; a fila de publicação continua serializando todas as publicações, sem cancelar uma coleta ativa.

As publicações do catálogo principal (`pages.yml`), dos portais dinâmicos (`merge-dynamic-portals.yml`) e do estado do Telegram (`telegram.yml`) compartilham o grupo `catalog-publication`: somente um escritor publica por vez e uma nova execução não cancela a que já está em andamento. Recuperações automáticas não repetem a descoberta semanal de empresas Greenhouse nem a descoberta de novas empresas InHire.

O workflow `.github/workflows/telegram.yml` deste repositório é acionado manualmente (`workflow_dispatch`) para testes, reenvios e operação controlada. Ele compara snapshots e registra o estado das notificações. O envio automático regular do canal é mantido no repositório dedicado do Telegram. O bot do WhatsApp consulta o snapshot público da branch `public-data` por meio do repositório `botwhats`.

### Enriquecimento opcional do Glassdoor

O workflow separado [`glassdoor-daily.yml`](.github/workflows/glassdoor-daily.yml) atualiza, no máximo uma vez por dia, os perfis canônicos aprovados em `jobs-dashboard/data/glassdoor_profiles.json` e descobre, em lotes resumíveis, as demais empresas únicas do catálogo público (priorizando o container Omkar isolado quando habilitado). O cache público é mantido no ramo `public-data`; falhas, timeouts ou ausência de dados preservam a última avaliação válida sem interromper a coleta de vagas.

Quando houver perfil ou empresa do catálogo confirmada, o snapshot pode conter arrays opcionais alinhados às vagas: `jobs.gdr` (média geral de 0 a 5), `jobs.gdc` (quantidade exata de avaliações), `jobs.gdu` (URL HTTPS canônica, quando validada) e `jobs.gdt` (data da última verificação). A associação exige correspondência exata do nome normalizado; a interface não captura nem exibe textos de avaliações. Empresas novas são processadas em até 100 por execução agendada, com `catalog_batch_size` ajustável em execução manual.

O fallback opcional usa o [HasData Glassdoor MCP](https://github.com/HasData/glassdoor-mcp). O workflow usa diretamente o endpoint remoto com a biblioteca padrão, sem instalar um crawler local. Para habilitar, cadastre `HASDATA_API_KEY` como secret e defina a variável de repositório `HASDATA_MCP_ENABLED=true`; a chave nunca deve ser gravada neste repositório. O limite padrão é uma busca por execução, com rotação dos perfis aprovados e no máximo três chamadas locais por execução. O MCP fornece somente a média geral associada a uma vaga; os campos `jobs.gfr`, `jobs.gfu` e `jobs.gft` mantêm essa referência separada do perfil canônico. Consulte [`docs/glassdoor.md`](docs/glassdoor.md) para detalhes e limites.

### Otimizações do pipeline

- até cinco fontes independentes são consultadas em paralelo, sem alterar a ordem determinística da consolidação;
- a validação semanal dos portais dinâmicos (`.github/workflows/validate-dynamic-portals.yml`) executa em 4 shards paralelos × 5 workers com cache do Chrome for Testing;
- a Sólides mantém a cobertura de até 12.000 vagas mais recentes (600 páginas de 20 registros) e usa até oito requisições simultâneas;
- o Journy participa das quatro coletas programadas do catálogo, em vez de uma publicação noturna isolada;
- detalhes da InHire são reutilizados por até 24 horas por meio do cache do GitHub Actions, e `Senior`, `TOTVS`, `Quickin`, `Recrut.AI` e `Compleo` reaproveitam `detail_cache` no SQLite histórico (sem armazenar descrições);
- o cliente HTTP compartilhado (`jobs-dashboard/sources/_http.py`) usa pool keep-alive por thread, compressão `gzip`/`deflate`, teto de 32 MiB e backoff exponencial com jitter;
- o Nerdin participa da coleta geral e, por isso, usa a mesma transação SQLite e a mesma exportação JSON das demais fontes;
- todos os publicadores compartilham uma trava de concorrência (`catalog-publication`): uma execução ativa por vez, sem cancelar uma coleta em andamento;
- a política de reinício do runner self-hosted na VPS é mantida em `ops/systemd/actions-runner-restart.conf` e reinicia o serviço após falha inesperada;
- cada execução mostra no resumo do GitHub Actions o tempo por etapa, a duração de cada fonte, suas contagens e eventuais falhas categorizadas.

## Índice privado de descrições e observabilidade (VPS)

O catálogo público continua sem descrições integrais. Para viabilizar a busca privada por aderência, o projeto inclui coletores que leem o snapshot público, aproveitam descrições já devolvidas pelas APIs públicas (`collector_descriptions.py`) e acessam os links oficiais em baixa velocidade (`description_crawler.py`), gravando somente em um SQLite privado na VPS.

- O arquivo fica fora do checkout por padrão, em `~/todas-as-vagas-private/descriptions.sqlite3`, e possui índice FTS5 quando disponível.
- Cada vaga é processada com checkpoint, hash, data da última tentativa, status, código HTTP e próxima tentativa. Uma falha não interrompe a fila nem apaga uma descrição já armazenada.
- O coletor respeita `robots.txt`, valida URLs HTTPS públicas contra SSRF, intercala hosts por round-robin, processa com intervalo mínimo configurado de 1 segundo e grava checkpoints.
- Para anúncios públicos do InHire, o coletor resolve o tenant (com cache por execução) e consulta a API pública da plataforma antes de tentar renderizar a página. Respostas 404/410 são separadas como anúncio removido; uma descrição histórica, se existir, é preservada e não é tratada como bloqueio.
- A carga inicial na VPS é acionada pelo timer horário (`todas-as-vagas-descriptions.timer` → `todas-as-vagas-descriptions-watchdog.service` → `todas-as-vagas-descriptions.service`), com lock impedindo execuções simultâneas; após concluir um ciclo, o serviço voltar a `inactive/dead` é esperado.
- Todas as 5 unidades operacionais em `ops/systemd/*.service` declaram sandboxing estrito e `OnFailure=todas-as-vagas-unit-failure@%n.service` (`ops/systemd_failure_alert.py`). O timer horário `todas-as-vagas-disk-check.timer` monitora a ocupação de `/` (aviso ≥ 80%, alerta ≥ 85%) e o tamanho do WAL privado (alerta ≥ 512 MiB). Opcionalmente, credenciais de alerta (Telegram/webhook HTTPS) podem ser colocadas em `/home/ubuntu/.config/todas-as-vagas/alerts.env` (chmod 600, fora do Git).
- O conteúdo bruto não é enviado para GitHub Pages, `public-data`, `history-data`, logs, Telegram ou WhatsApp.

Instalação/atualização no VPS (após `git pull` em `/home/ubuntu/todas-as-vagas`):

```bash
sudo install -d -o ubuntu -g ubuntu -m 700 /home/ubuntu/todas-as-vagas-private
sudo install -m 644 ops/systemd/todas-as-vagas-*.service /etc/systemd/system/
sudo install -m 644 ops/systemd/todas-as-vagas-*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now \
  todas-as-vagas-descriptions.timer \
  todas-as-vagas-collector-descriptions.timer \
  todas-as-vagas-github-scheduler.timer \
  todas-as-vagas-docker-cache-prune.timer \
  todas-as-vagas-disk-check.timer
systemctl list-timers 'todas-as-vagas-*' --no-pager
```

Para uma execução controlada ou relatório somente leitura:

```bash
cd /home/ubuntu/todas-as-vagas
python3 jobs-dashboard/description_crawler.py --limit 10 --max-seconds 120 --min-interval 1
python3 jobs-dashboard/description_report.py --db /home/ubuntu/todas-as-vagas-private/descriptions.sqlite3 --sample-limit 0 --format json
```

## Privacidade e conteúdo

O site publica apenas metadados: cargo, empresa, portal, modalidade, localização, classificação, datas, salário quando disponível e link original. Descrições completas não são gravadas no JSON público nem no banco versionado.

O painel é um índice independente e não possui vínculo com os portais ou empresas. A pessoa candidata deve confirmar disponibilidade e requisitos no anúncio original.

## Teste local

Para executar as validações locais (Python + Node):

```powershell
node busca_vagas\build_public_inhire.js
node busca_vagas\validate_public_inhire.js
python jobs-dashboard\pipeline_fit.py --max-age-months 2
python jobs-dashboard\validate_snapshot.py
python jobs-dashboard\validate_fit.py
python -m unittest discover -s jobs-dashboard\tests -v
node --test tools/*.test.mjs
```

Para abrir o painel:

```powershell
python -m http.server 8000 --directory docs
```

Depois acesse `http://localhost:8000`. O arquivo `index.html` não deve ser aberto diretamente por duplo clique, pois o navegador bloqueia a leitura local do JSON e do Web Worker.
