# Mapa operacional do ecossistema Todas as Vagas

Revisão: 2026-12-13. Este documento complementa o inventário **arquivo a arquivo dos arquivos rastreados de `todas-as-vagas/main`** em [OPERATIONS_CHANGELOG.md](OPERATIONS_CHANGELOG.md#mapa-dos-arquivos-rastreados). As listas abaixo incluem todos os arquivos rastreados na branch padrão dos demais repositórios vinculados, não apenas os executáveis. A classificação descreve a função observada; não autoriza ativar, desativar ou excluir nada. Antes de mudar um componente, confira também o código e os runs atuais: o mapa é uma fotografia, não um substituto para validação em produção.

## Fronteiras e fluxo de dados

1. `todas-as-vagas/main`: `jobs-dashboard/` e `busca_vagas/` descobrem/normalizam vagas; `.github/workflows/pages.yml` coordena coleta, validação, publicação e site (com todas as Actions pinadas por SHA-40 em Node 24 e `package-lock.json` via `npm ci`). A coleta pública e a publicação dinâmica agora usam `ubuntu-latest`; a VPS permanece necessária para o armazenamento privado, OpenWA, fallback e serviços persistentes, mas não é mais o único executor do catálogo público. Os quadros individuais, como o Positivo S+ na Pandapé, entram no mesmo snapshot por fontes próprias e não são confundidos com a busca geral do InfoJobs. `history-data/data/jobs.db.gz` preserva o banco histórico (incluindo `detail_cache` reaproveitado por Senior, TOTVS, Quickin, Recrut.AI e Compleo sem descrições); `public-data/data/vagas.json` e `data/fit.json` alimentam consumidores/analisador, enquanto `public-data/data/portal-index.json` e `public-data/data/portal-details/chunk-*.json` otimizam a carga inicial do site (com fallback automático para `vagas.json`). Os artefatos gerados pertencem às branches de dados (`public-data`/`history-data`), **não** à árvore de `main`. A validação de publicação compara `source_counts` com o snapshot anterior para impedir perda silenciosa causada por uma coleta parcial. A InHire resolve um slug alternativo pelo endpoint público somente quando a listagem retorna 404, preservando o slug da URL pública e deduplicando pelo tenant canônico. A descoberta exploratória de novos tenants ocorre no slot semanal de domingo ou sob demanda; os tenants conhecidos continuam nas janelas regulares. Falhas de tenant preservam suas linhas anteriores em cache somente quando o ID canônico também não teve listagem bem-sucedida por outro alias; resposta sem `tenantName` ou sem `jobsPage` array é falha estrutural (`jobsPage: []` continua válida); staging antigo é descartado quando o builder ou o validador falha, inclusive antes da limpeza interna. O cache de detalhes usa restore separado e só é salvo quando builder e validador concluem com sucesso e `vagas.json` existe, impedindo que uma execução falha promova staging vazio a cache mais recente; a fonte InHire falha isoladamente e mantém registros anteriores no banco.
2. `edsonjunioor32-todas-as-vagas-telegram`: lê o catálogo publicado; `sync_snapshot.py` sincroniza o Worker/D1 e `notifier.py` filtra/envia ao canal. Estados de deduplicação e progresso ficam no próprio repositório. O fluxo regular não depende de `.github/workflows/telegram.yml` do repositório central, que é manual.
3. `botwhats`: consome o snapshot público, guarda cópia/estado em volume Docker e usa OpenWA para consulta interativa e publicação no canal. Seu `production.yml` é o publicador ativo; o timer `botwhats-catalog-fallback` na VPS é a redundância.
4. `todas-as-vagas-whats`: publicador **legado**; seu único workflow de envio é manual e executa simulação sem envio. Não é uma segunda redundância autorizada.
5. `agente-vagas-edson`: consome `public-data/data/vagas.json` para ranqueamento personalizado e gera saídas próprias; não publica vagas no catálogo.
6. `vagas-remotas-inhire`: projeto independente de descoberta InHire. Os arquivos `busca_vagas/` do repositório central são cópias/implementações próprias; não há dependência de execução entre os dois repositórios. Desativar este projeto não equivale a desligar InHire no catálogo central.
7. `todos-os-cursos-free` aparece como link de navegação do site, mas não participa da coleta/publicação de vagas. N8n, Postiz, Temporal e outros containers presentes na VPS não são classificados como dependências da rotina de vagas sem evidência de chamada nos fluxos acima.

## Branches de dados do repositório central — 5 artefatos públicos/históricos

| Branch / arquivo | Responsabilidade; impacto de perda ou mudança de contrato |
| --- | --- |
| `public-data/data/vagas.json` | Snapshot v4 completo das vagas consumido por Telegram, WhatsApp (`botwhats`), agente e digests do LinkedIn; mantido 100% compatível e usado também como fallback legado do site. |
| `public-data/data/portal-index.json` | Índice leve dedicado ao portal web (`schema_version=1`), dicionarizando `city`/`ct`/`pub`/`seen`, deduplicando Glassdoor por empresa e omitindo URLs/skills/salários; fallback automático para `vagas.json`. |
| `public-data/data/portal-details/chunk-*.json` | Blocos sob demanda (`2.000` vagas por arquivo) com `url`, `sk`, `exp`, `smin`, `smax`, `cur` carregados pelo Web Worker / interface apenas para páginas visíveis, CSV ou busca de aderência. |
| `public-data/data/fit.json` | Índice auxiliar de aderência carregado de forma lazy no site (apenas com busca textual, exclusão ou exportação CSV); mudança de esquema afeta a análise de currículo, não a origem das vagas. |
| `history-data/data/jobs.db.gz` | Banco histórico usado pela coleta incremental; perda/arquivo inválido compromete deduplicação, continuidade e recuperação do catálogo. |

## Telegram — 26 arquivos rastreados

| Arquivo | Responsabilidade |
| --- | --- |
| `.github/workflows/notify.yml` | Agenda e execução do filtro/envio ao Telegram; grava `state.json`. |
| `.github/workflows/telegram-poll.yml` | Polling desativado inclusive quando acionado manualmente (`if: false`); coexistir com webhook pode duplicar processamento. |
| `.github/workflows/telegram-sync-catchup.yml` | Recuperação **manual** de sincronização perdida do Worker. |
| `.github/workflows/telegram-sync.yml` | Agenda e sincronização do catálogo público com Worker/D1; grava `sync_state.json`. |
| `.github/workflows/telegram-webhook.yml` | Operação do webhook do bot, fora do notificador agendado. |
| `.github/workflows/telegram-worker-deploy.yml` | Publica o Worker que atende consultas interativas. |
| `.github/workflows/validate-button-ui.yml` | Valida interface/botões e contrato da interação. |
| `README.md` | Uso, configuração e operação do bot. |
| `notifier.py` | Filtra novas vagas e envia mensagens; mantém estado de envio. Também fornece funções de leitura usadas por `sync_snapshot.py`. |
| `state.json` | Checkpoint de deduplicação do notificador; não apagar para forçar reenvio. |
| `sync_guard.py` | Verifica se a coleta de origem terminou antes de sincronizar. |
| `sync_snapshot.py` | Baixa e envia o snapshot ao Worker com controle de progresso. |
| `sync_state.json` | Checkpoint de sincronização; evita repetir snapshot idêntico. |
| `tests/test_d1_write_guard.py` | Regressão contra escrita insegura no D1. |
| `tests/test_message_layout.py` | Regressão do layout das mensagens. |
| `tests/test_sync_guard.py` | Testes `unittest` da barreira de atualização; são executados pela descoberta e pela chamada direta do workflow. |
| `tests/test_sync_snapshot_progress.py` | Regressão do avanço/reinício do sync. |
| `tests/test_ui_buttons.py` | Regressão dos botões de interação. |
| `tests/test_worker_message_layout.py` | Regressão do layout produzido pelo Worker. |
| `worker/README.md` | Implantação/operação do Worker. |
| `worker/migrations/0002_drop_unhelpful_job_indexes.sql` | Migração de índices D1; executar sem revisão pode afetar consultas. |
| `worker/package.json` | Scripts e dependências do Worker. |
| `worker/schema.sql` | Esquema D1 da base de vagas/filtros. |
| `worker/src/index.ts` | Webhook, busca, filtros e respostas do bot no Worker. |
| `worker/tsconfig.json` | Compilação TypeScript do Worker. |
| `worker/wrangler.jsonc` | Bindings/implantação Cloudflare do Worker e D1. |

## WhatsApp legado — 8 arquivos rastreados

| Arquivo | Responsabilidade |
| --- | --- |
| `.env.example` | Exemplo de configuração, sem credenciais reais. |
| `.github/workflows/pull-request.yml` | Validação em PR. |
| `.github/workflows/whatsapp-sync.yml` | Simulação manual do publicador antigo; não envia mensagens na configuração atual. |
| `.gitignore` | Exclusão de saídas/segredos locais. |
| `README.md` | Histórico e operação manual legada. |
| `state.json` | Estado do publicador antigo; **não** é o estado do `botwhats`. |
| `tests/test_whatsapp_notifier.py` | Testes do notificador antigo. |
| `whatsapp_notifier.py` | Implementação do notificador antigo, atualmente só invocada em dry-run. |

## botwhats — 39 arquivos rastreados

| Arquivo | Responsabilidade |
| --- | --- |
| `.dockerignore` | Exclui arquivos do contexto da imagem. |
| `.env.example` | Exemplo de variáveis; valores reais ficam em secrets/ambiente. |
| `.github/workflows/openwa-recovery.yml` | Recuperação **manual** da sessão OpenWA. |
| `.github/workflows/production.yml` | Implantação, registro de webhook, sincronização e publicação agendada no canal. |
| `.github/workflows/pull-request.yml` | Testes/validação de mudanças antes de produção. |
| `.github/workflows/vps-health.yml` | Verifica bot, rede, sessão, fila e disco; alerta, não publica vagas. |
| `.gitignore` | Exclui dados/segredos locais do Git. |
| `Dockerfile` | Imagem do serviço do bot. |
| `OPERATIONS.md` | Runbook específico do bot/OpenWA. |
| `README.md` | Arquitetura, uso e configuração. |
| `bot/__init__.py` | Declara o pacote Python. |
| `bot/app.py` | Constrói a aplicação e suas dependências. |
| `bot/catalog_source.py` | Obtém o snapshot `public-data/data/vagas.json`. |
| `bot/filters.py` | Aplica critérios de busca de vagas. |
| `bot/formatting.py` | Formata respostas e mensagens do canal. |
| `bot/http_server.py` | HTTP de webhook e saúde. |
| `bot/menus.py` | Menus/comandos da conversa. |
| `bot/models.py` | Modelos de vagas e dados do bot. |
| `bot/notifications.py` | Seleção/envio e controle de notificações do canal. |
| `bot/openwa.py` | Cliente da API OpenWA, sessão e mensagens. |
| `bot/register_webhook.py` | Registra callback de mensagens recebidas no OpenWA. |
| `bot/runtime.py` | Processamento assíncrono de mensagens e ciclo do bot. |
| `bot/service.py` | Orquestra comandos e pesquisa do usuário. |
| `bot/storage.py` | SQLite persistente: filtros, catálogo, fila e envios. |
| `bot/sync_catalog.py` | Valida/importa snapshot e dispara notificações pendentes. |
| `docker-compose.yml` | Serviço, volumes, rede Docker e healthcheck. |
| `ops/botwhats-cycle.sh` | Lock e marcação de tentativa compartilhados por workflow e fallback; impede corrida/reenvio rápido. |
| `ops/systemd/botwhats-catalog-fallback.service` | Serviço de recuperação na VPS. |
| `ops/systemd/botwhats-catalog-fallback.timer` | Agenda da recuperação na VPS. |
| `renovate.json` | Política de atualização de dependências. |
| `tests/test_bot.py` | Regressão de filtros/comandos. |
| `tests/test_catalog_source.py` | Regressão de leitura do catálogo. |
| `tests/test_channel_notifications.py` | Regressão de fila/envio do canal. |
| `tests/test_cycle_script.py` | Regressão do lock/redundância do ciclo. |
| `tests/test_durable_hardening.py` | Regressão de persistência e recuperação. |
| `tests/test_hardening.py` | Regressão de limites/validação defensiva. |
| `tests/test_openwa_session.py` | Regressão de conexão/sessão OpenWA. |
| `tests/test_runtime.py` | Regressão do processamento em execução. |
| `tests/test_workflows.py` | Regressão dos contratos de workflow. |

## Agente de vagas — 17 arquivos rastreados

| Arquivo | Responsabilidade |
| --- | --- |
| `.github/workflows/vagas.yml` | Agenda diária, testes, ranqueamento e publicação das saídas próprias. |
| `.gitignore` | Exclui dados locais não versionados. |
| `README.md` | Uso e limites do agente. |
| `docs/app.js` | Interface dos resultados ranqueados. |
| `docs/index.html` | Entrada da interface do agente. |
| `docs/styles.css` | Aparência da interface. |
| `output/resumo.md` | Resumo publicado da execução. |
| `output/vagas_ranqueadas.csv` | Exportação tabular publicada. |
| `output/vagas_ranqueadas.json` | Dados ranqueados publicados; contrato do site do agente. |
| `perfil.json` | Perfil usado no ranqueamento; tratar como dado pessoal. |
| `src/enrichment.py` | Enriquecimento limitado dos dados das vagas. |
| `src/pipeline.py` | Fonte, normalização e utilitários de coleta/ranking. |
| `src/pipeline_v2.py` | Pipeline atual de seleção e ranqueamento. |
| `src/scoring_v2.py` | Cálculo da aderência/filtragem remota. |
| `tests/test_enrichment.py` | Regressão do enriquecimento. |
| `tests/test_pipeline.py` | Regressão do pipeline. |
| `tests/test_scoring_v2.py` | Regressão da pontuação. |

## Projeto InHire independente — 14 arquivos rastreados

| Arquivo | Responsabilidade |
| --- | --- |
| `.github/workflows/pages.yml` | Coleta/publicação do **projeto separado**. |
| `README_GITHUB_PAGES.md` | Operação do projeto separado. |
| `busca_vagas/build_public_inhire.js` | Monta lote público InHire local. |
| `busca_vagas/harvest_inhire_public.js` | Descobre vagas InHire localmente. |
| `busca_vagas/inhire_tenants_seed.json` | Sementes de empresas. |
| `busca_vagas/validate_public_inhire.js` | Valida a exportação local. |
| `docs/app.js` | Interface do projeto separado. |
| `docs/data/meta.json` | Metadados gerados da coleta própria. |
| `docs/data/vagas.json` | Snapshot gerado da coleta própria. |
| `docs/favicon.svg` | Ícone do site separado. |
| `docs/index.html` | Entrada do site separado. |
| `docs/robots.txt` | Diretrizes de indexação do site separado. |
| `docs/styles.css` | Estilo do site separado. |
| `package.json` | Scripts/dependências Node locais. |

## Estado fora do Git e limites do inventário

- VPS: `/home/ubuntu/todas-as-vagas` (checkout do coletor), `/home/ubuntu/todas-as-vagas-private/descriptions.sqlite3` (descrições completas privadas), `-wal`/`-shm` transitórios e cópias de recuperação. O arquivo SQLite não integra o catálogo público. `jobs-dashboard/description_crawler.py` e `ops/systemd/todas-as-vagas-descriptions.{service,timer}` são os arquivos versionados correspondentes. O timer instalado é horário, persistente e dispara `todas-as-vagas-descriptions-watchdog.service` (unidade `oneshot` agora versionada), que executa `systemctl start --no-block todas-as-vagas-descriptions.service`; depois de um ciclo bem-sucedido, o coletor pode aparecer `inactive/dead`. Conferir timer, watchdog, journal e avanço do SQLite antes de alterar o agendamento.
- VPS: `todas-as-vagas-github-scheduler.{service,timer}` instalado sob systemd, `ops/github_scheduler.py` versionado, ambiente privado em `/home/ubuntu/.config/todas-as-vagas/github-scheduler.env` e estado de tentativas privado. Nunca copiar token/estado para o Git. A unidade do scheduler usa o checkout em `/home/ubuntu/todas-as-vagas`; mudanças em `main` não chegam automaticamente se a cópia local ficar atrasada. O recuperador agora observa separadamente `pages.yml` e `linkedin-jobs.yml`, com slots e estado privados distintos; a VPS e `catalog-catchup.yml` **não compartilham o registro de tentativas**, embora consultem o histórico de runs de seus respectivos workflows.
- `todas-as-vagas-docker-cache-prune.{service,timer}` foi mesclado no PR #149 e instalado/habilitado como timer de sistema na VPS. Execução diária, com próxima ativação observada em 2026-10-18 04:08 UTC; remove somente cache de build Docker com mais de sete dias e não executa se o daemon estiver indisponível. Não remove imagens, containers ou volumes.
- VPS: `openwa` (imagem `rmyndharis/openwa:0.24.0`, dados em `/opt/openwa/data`), `botwhats` e seu volume/SQLite, rede `openwa_net`, runner ARM64 e timer de fallback de usuário. A configuração efetiva, secrets e dados persistentes não são arquivos rastreados desses repositórios. Não expor credenciais no mapa.
- Cloudflare Worker/D1 do Telegram e APIs externas dos portais são serviços fora do Git; `worker/` documenta código e esquema, mas o estado remoto deve ser verificado separadamente. Pacotes, camadas Docker, internals do runner e caches não são arquivos de projeto e ficam fora da promessa de inventário de arquivos rastreados.

## Matriz de impacto e risco antes de desativar ou alterar

| Componente / mudança | O que deixa de funcionar ou pode degradar | Verificação e decisão segura |
| --- | --- | --- |
| `todas-as-vagas/.github/workflows/pages.yml` (agenda/coleta) | Uma falha do runner hospedado, dos limites de tempo ou da validação ainda pode deixar site e bots no snapshot anterior; a indisponibilidade da VPS, isoladamente, não deve mais interromper a coleta pública. Uma execução de interface em push **não prova** atualização de vagas. | Conferir run agendado completo, horário UTC, contagem/data do snapshot `public-data` e publicação `history-data`. Validar também o recuperador hospedado e o estado do fallback da VPS; nunca desativar sem substituto e recuperação testada. |
| Deploy só da interface em push de `main` | O site pode mudar sem nova coleta; em falha de deploy, consumidores diretos do JSON podem estar atualizados enquanto o Pages continua antigo. | Distinguir o job `publicar-interface` do job de coleta; conferir a cópia `docs/data/` publicada e o snapshot bruto. |
| Escritas sequenciais de `pages.yml` | Histórico, snapshot público e Pages podem ficar em revisões diferentes se uma etapa intermediária falhar. | Comparar separadamente os heads `history-data`/`public-data`, o run completo e o deploy Pages; não confiar apenas no status agregado. |
| Adaptador de portal, lista/seed ou filtro em `jobs-dashboard/` / `busca_vagas/` | Somente os portais afetados deixam de atualizar; vagas antigas podem permanecer até expirar. | Identificar fonte e consumidores, comparar contagem/IDs/links antes e depois, testar amostra da origem e regra de retenção. Não usar sucesso global do workflow como prova por portal. |
| Alias, listagem parcial ou staging da InHire | Um slug alternativo pode receber 404 mesmo com página pública ativa; falha isolada sem isolamento de staging pode mascarar cache antigo ou remover vagas do tenant que falhou. | Resolver apenas o 404, confirmar tenant ativo e ID canônico; usar URL pública original; testar deduplicação. Se o builder ou o validador falhar, descartar staging restaurado antes do pipeline e preservar a fonte anterior; preservar cache apenas dos tenants canônicos cuja listagem falhou, ignorando falhas de alias quando outro alias do mesmo ID teve sucesso, e colocar em quarentena somente a linha inválida. |
| `catalog-catchup.yml` ou scheduler da VPS | Perda da redundância: uma execução perdida pode não ser recuperada; o catchup hospedado é a primeira recuperação e o scheduler da VPS é uma segunda via, mas nenhum dos dois substitui a agenda principal. | Confirmar estado dos **dois** recuperadores, token do scheduler, última decisão/dispatch e idempotência; não executar resgate manual sem verificar `resume_key`/runs. O catchup hospedado permite até duas tentativas por horário, com cooldown de 10 minutos, a chave do run original e não confunde uma execução manual somente do LinkedIn com coleta completa. |
| `merge-dynamic-portals.yml` manual | Perde-se a via de reparo/publicação parcial de portais dinâmicos; coleta integral regular permanece. | Testar snapshot, índice de aderência e publicação das três saídas antes de usar como contingência. |
| Validação/PII/snapshot (`catalog-ci`, `fit-ci`, validadores) | A validação estrutural/PII do catálogo ainda bloqueia publicação insegura; uma falha isolada do índice de aderência não deve mais descartar a atualização das vagas, mas pode manter o `fit.json` anterior. | Manter a validação final do catálogo, executar o fit separadamente e aceitar somente o último índice válido como fallback; registrar o alerta para correção posterior. |
| `history-data/data/jobs.db.gz` | Coleta incremental, histórico e deduplicação podem perder continuidade. O ramo é publicado como commit órfão único (sem cadeia histórica acumulada) via `tools/publish_orphan_commit.sh`. | Validar integridade e backup antes de substituir; não limpar para “reiniciar” coleta. |
| `public-data/data/vagas.json` (URL/esquema/IDs) | Site, Telegram, WhatsApp e agente podem parar ou duplicar notificações; o site usa `portal-index.json` + `portal-details/` como índice leve primário e cai para `vagas.json` se ausente. O ramo é publicado como commit órfão único via `tools/publish_orphan_commit.sh`; o `telegram.yml` manual (inativo em produção) exige `previous_ref` explícito caso seja acionado. | Testes de contrato dos quatro consumidores, validação de `portal-index.json` + `portal-details/`, amostra de IDs estáveis e publicação coordenada em `pages.yml`, `glassdoor-daily.yml` e `merge-dynamic-portals.yml`. |
| `public-data/data/fit.json` ou `jobs-dashboard/fit_*` | Aderência de currículo pode falhar embora a listagem de vagas continue; no site principal é carregado de forma lazy apenas com busca textual, exclusão ou CSV. Execuções `LINKEDIN_ONLY` preservam o último `fit.json` válido em vez de reescrevê-lo. | Testar interface e validação do índice (`FIT_MIN_ENTRIES` / `PREVIOUS_FIT_PATH`); não confundir com queda do catálogo principal. |
| Telegram `telegram-sync.yml`, catchup, `sync_state.json`, Worker/D1 | Consulta interativa pode ficar desatualizada; notificações podem sair fora de sincronia com o catálogo. | Comparar hash/progresso e execução de sync com data do catálogo; confirmar Worker/D1 antes de tocar no checkpoint. |
| Telegram `notify.yml`, `notifier.py`, `state.json` | Canal deixa de receber novas vagas ou, se resetar estado, pode reenviar lote antigo. | Conferir último envio, fila e checkpoint; `telegram.yml` central não é substituição automática segura. |
| Dois caminhos de envio do Telegram (Worker/D1 e `notifier.py`) | Um chat cadastrado em ambos pode receber duplicatas: `sent_jobs` no D1 e `state.json` não compartilham deduplicação. | Conferir destinatários e ledgers reais antes de alterar agendamento ou migrar usuários; não desligar um caminho sem validar quem depende dele. |
| `botwhats/production.yml` ou runner ARM64 | Implantação/sync/envio ao canal deixam de ser garantidos; fallback da VPS pode manter sync, mas precisa comprovação. | Conferir timer fallback, último sync, fila e último envio; não presumir que o container “healthy” prova publicação. |
| `botwhats` fallback, `ops/botwhats-cycle.sh` ou SQLite/volume | Sem redundância, ou risco de corrida/reenvio/estado perdido. | Verificar lock, marcador de tentativa, timer, volume, filas e contagem enviada antes de modificar. |
| OpenWA, rede `openwa_net`, webhook, sessão ou credenciais | Canal e consultas interativas param embora catálogo siga atualizando. | Verificar sessão `ready`, `engineLoaded`, webhook, rede, fila e último envio; não exigir navegador aberto. |
| `todas-as-vagas-whats/whatsapp-sync.yml` legado | Desativá-lo não deve afetar produção atual; **reativá-lo para envio** pode duplicar mensagens/usar estado errado. | Manter manual/dry-run até migração formal e teste de exclusão mútua. |
| Agente `.github/workflows/vagas.yml` | Somente recomendações pessoais ficam desatualizadas; catálogo e bots não dependem dele. | Verificar data do `output/` e URL da fonte `public-data`; não tratar falha do agente como falha da coleta. |
| Coletor privado de descrições / timer da VPS | Descrições completas deixam de enriquecer a base privada; vagas públicas continuam chegando. | Conferir timer, watchdog instalado, último avanço do SQLite e taxa de falhas; não inferir saúde pela contagem do site. |
| `vagas-remotas-inhire` independente | Seu site/snapshot separado envelhece; não há evidência de dependência da coleta InHire central. | Confirmar referências reais no código antes de remover; testar os dois projetos separadamente. |

### Riscos e correções em acompanhamento (atualizado em 2026-12-12)

- **InHire / integridade por tenant (correção proposta em 2026-12-12, branch `fix/catalog-inhire-resilience-20261212`):** o tenant `aldaktecnologia` existe como página, mas o endpoint de listagem responde 404 para o slug público; o resolver retorna ID canônico `alconkofre` e status ativo. O coletor tenta o resolver somente após 404 e repete a listagem com esse ID. Antes, uma linha cujo texto acionava a regra de PII derrubava a validação inteira e `continue-on-error` deixava o staging restaurado disponível para o pipeline. A proposta remove o staging anterior antes de reconstruí-lo; se o builder falhar antes dessa limpeza ou a validação falhar, o workflow remove o staging restaurado antes do pipeline. Preserva em memória o cache de detalhes, mantém vagas antigas apenas para tenants canônicos cuja listagem falhou sem sucesso por outro alias, põe em quarentena linhas individualmente inseguras e recalcula metadados. Sem tenants confirmados ou com staging estruturalmente inválido, a fonte falha e o pipeline conserva suas linhas anteriores. URLs e contrato público continuam iguais; ainda depende de PR e coleta completa após merge.
- **Trava de publicação e frescor do LinkedIn (correção no PR #279 — 2026-12-12):** `docs/data/linkedin_vagas.json` é input; o guard bloqueia quando ele muda durante a coleta integral. A coleta LinkedIn valida um artefato; o job publicador espera o grupo `catalog-publication` antes de gravar. O grupo `linkedin-collection` serializa cada workflow até essa publicação. `queue: max` preserva execuções pendentes, mas não garante FIFO; por isso, após sair da fila, o coletor atualiza explicitamente `origin/main` com `+refs/heads/main:refs/remotes/origin/main` e copia apenas o snapshot atual para o workspace, antes de coletar. O código permanece no SHA do evento, e toda execução incremental usa a versão publicada mais recente no início da coleta. O teste exige o refspec exato e a ordem da etapa. Validar CI do HEAD final antes do merge; a execução completa posterior ao merge confirma a publicação integral.
- **Recuperador da VPS e endurecimento systemd (verificação 2026-12-08):** o incidente de HTTP 401 observado em 2026-10-17 foi resolvido e o agendador da VPS voltou a despachar execuções `workflow_dispatch` com sucesso no GitHub Actions. Após a mesclagem das Fases 1–4 (`ops/github_scheduler.py`, endurecimento de sandboxing das 7 units em `ops/systemd/*.service`, alerta `OnFailure=todas-as-vagas-unit-failure@%n.service` e monitoramento horário `todas-as-vagas-disk-check.{service,timer}`), sincronizar `/home/ubuntu/todas-as-vagas` na VPS, instalar as units novas e executar `sudo systemctl daemon-reload` + `sudo systemctl enable --now todas-as-vagas-disk-check.timer`.
- **Hardening CI/CD e performance de coleta (Fase 2 — 2026-12-08):** todos os 15 workflows têm Actions pinadas por SHA-40 (Node 24), `package-lock.json` via `npm ci`, eliminação de injeção `${{ inputs.* }}` em `run:` e bloqueio SSRF em `description_crawler.py` e `tools/linkedin_api.py`. `fit_requirements.py` (~28,6× mais rápido), índices/consultas O(N) em `storage.py`, keep-alive/gzip em `_http.py`, `_detail_cache` em 4 novas fontes (`totvs`, `quickin`, `recrut_ai`, `compleo`) e serialização por cluster Workday entram automaticamente no próximo ciclo do Actions.
- **Performance/CSP/LGPD no frontend e hardening da base privada (Fase 3 — 2026-12-08):** `docs/app.js` recebeu pré-normalização de filtros (~6× mais rápido em 50k vagas), paginação isolada (`renderPage`) e remoção de retenção de heap (`state.meta`/`state.fit`); `docs/index.html` removeu o script inline do GA4 em favor de `docs/analytics.js` opt-in (LGPD/DNT/GPC), gerou `docs/og-image.png` e `todos-os-cursos-icon.webp`, corrigiu contraste WCAG AA em `docs/styles.css` e `docs/aderencia/` (com lazy-load de `mammoth`, `pdf.destroy()` e fronteira de palavra em todos os aliases de `fit-engine.js`). Na base privada da VPS, foram corrigidos o TTL do `collector_description_cache` (0 s → 14 dias), reconhecimento de seções PT-BR acentuadas em `description_quality.py`, `PageParser`, `should_replace`, `DUE_WHERE_CLAUSE` unificada, chunking/round-robin/cache de tenant no crawler e streaming com `busy_timeout` em `description_report.py` (ativos na VPS após `git pull`).
- **Arquitetura, Web Worker, observabilidade VPS e higiene (Fase 4 — 2026-12-08):** `docs/jobs-worker.js` descarrega decode, filtros, ordenação, facetas e CSV da thread principal (com `worker-src 'self'` no CSP e fallback transparente em `docs/app.js`); `jobs-dashboard/snapshot_contract.py` unifica o contrato `vagas.json` v4 e elimina o drift UTC/BRT entre `pipeline.py`, `storage.py`, `validate_snapshot.py`, `preflight_catalog.py` e `merge_dynamic_portals.py`; `jobs-dashboard/dynamic_portals.py` unifica o registro de portais dinâmicos e paraleliza `validate-dynamic-portals.yml` em 4 shards × 5 workers com cache Chrome for Testing; Quickin (155 tenants), Compleo e Mindsight (19 quadros) foram consolidados declarativamente; `classify.py` corrigiu falsos positivos em `intern`/`head` e mapeou `assistente`/`assistant`; `notify_telegram.py` limitou `retry_after` e redigiu tokens em erros; `ops/systemd_failure_alert.py` + `todas-as-vagas-unit-failure@.service` + `todas-as-vagas-disk-check.{service,timer}` adicionam alerta de falha e monitoramento horário de disco/WAL na VPS; 8 artefatos obsoletos (incluindo `WORKFLOW_PARA_COPIAR.yml`) foram removidos e `jobs-dashboard/tests/test_ops_file_map.py` garante em CI 100% de paridade entre `git ls-files` e `ops/OPERATIONS_CHANGELOG.md`.
- **Alta prioridade — disco da VPS:** em 2026-10-17 foi identificada uma causa de crescimento em `/tmp`: a etapa `Capturar fotografia anterior para proteção` de `.github/workflows/pages.yml` criava `mktemp` com `data/vagas.json` sem removê-lo ao terminar. O PR #151 corrigiu a etapa com limpeza automática mesmo em caso de falha. Depois de confirmar que não havia runner ativo e que todas as pastas continham apenas a cópia esperada, foram removidas 267 pastas órfãs (5.693.364.531 bytes). A ocupação da raiz caiu de 86% para 74% (33 GB usados de 45 GB; 12 GB livres), abaixo do limite de falha de 85% de `botwhats/vps-health.yml`; não restaram diretórios `/tmp/tmp.*`. A limpeza preservou imagens, containers, volumes, banco privado, logs e runners ativos/configurados. O timer diário também limita novo acúmulo de cache de build, e na Fase 4 foi adicionado o timer horário `todas-as-vagas-disk-check.timer` para monitorar `/` (aviso 80%, alerta 85%) e o tamanho do WAL privado.
- **Média prioridade — coleta privada de descrições (verificação 2026-11-24):** timer e watchdog agora estão versionados e alinhados com as unidades instaladas. O timer ativo dispara o watchdog horário; ele inicia o coletor assíncrono, que fica inactive/dead depois de encerrar com sucesso. Em 24/11, a execução 12:00–13:04 UTC processou 2.552 vagas e gravou 2.529 descrições. O relatório privado às 13:25 UTC contou 75.179 linhas e 71.076 com texto. complete_candidate é uma heurística (≥1.000 caracteres e ≥2 seções), não garantia semântica; parte das vagas permanece sem texto por robots.txt, HTTP 403/429, anúncio removido ou ausência de descrição. Consultar description_report.py com --sample-limit 0 em modo somente leitura; não avaliar saúde apenas pelo estado inactive do serviço ou pela contagem do portal público.
- **Média prioridade — teste de guard do Telegram:** corrigido e mesclado no PR #16 do repositório `edsonjunioor32-todas-as-vagas-telegram`; os quatro casos passaram localmente e no workflow `Validar menus guiados do Telegram` (run 39047242932). Alteração limitada aos testes.
- **Média prioridade — CI de aderência:** corrigido e mesclado no PR #149; o workflow valida o CTA público, acompanha mudanças em `docs/index.html`/`docs/styles.css` e passou no run 39047220637. A validação de catálogo também passou (run 39047220595).
- **Resolvido (Fase 4 — 2026-12-08) — instrução antiga de instalação:** `WORKFLOW_PARA_COPIAR.yml` foi removido definitivamente do repositório e do `README.md`; `.github/workflows/pages.yml` permanece como única definição canônica do fluxo principal.
- **Observação:** o último workflow de produção do `botwhats` e os de Telegram consultados estavam bem-sucedidos; isso não elimina os riscos de disco/scheduler nem comprova que cada portal individual foi atualizado.

## Checklist obrigatório de impacto para mudanças futuras

1. Identificar arquivo, workflow, branch, serviço instalado e todos os consumidores na matriz; buscar referências no código **e na configuração de produção**.
2. Separar “coleta”, “publicação”, “recuperação”, “notificação”, “consulta” e “observabilidade”: um run verde em uma etapa não atesta as demais.
3. Verificar última execução, próximo horário UTC, fila/checkpoint, data do snapshot e contagem por portal antes e depois. Para alterações de IDs/URLs/esquema, testar site, Telegram, WhatsApp e agente.
4. Para desativar agenda ou fonte, demonstrar substituto ativo e definir rollback; não ativar publicadores legados em paralelo.
5. Atualizar este arquivo e o inventário central quando árvores/contratos mudarem; comparar todas as árvores Git (`main` dos seis repositórios mais `public-data`/`history-data`) com as linhas do mapa. Não registrar secrets, dados pessoais nem conteúdo das descrições privadas.

## Regra do catálogo público (2026-11-03)

- O catálogo Todas as Vagas não usa termos de cargo como filtro global de inclusão. Cada adaptador deve retornar as vagas públicas elegíveis do próprio portal; a consolidação aplica apenas validação de publicação, localização, prazo, deduplicação e janela de até dois meses.
- Consultas com termos, quando impostas por um provedor, são somente estratégias aditivas de cobertura e não podem descartar uma vaga retornada pela consulta ampla. Filtros geográficos, de modalidade e de tipo de anúncio devem permanecer explícitos e documentados.
- LinkedIn: `.github/workflows/linkedin-jobs.yml` mantém o código no SHA do evento e serializa cada execução até a publicação. Ao sair da fila, sincroniza `origin/main` pelo refspec explícito `+refs/heads/main:refs/remotes/origin/main` e substitui somente `docs/data/linkedin_vagas.json` antes da coleta incremental; assim, usa o snapshot publicado mais recente sem depender de FIFO. O publicador separado grava sob `catalog-publication` e dispara a consolidação parcial do catálogo. `queue: max` preserva gatilhos pendentes sem prometer ordem. A consulta ampla é complementada por uma busca com `remoto`, `remota`, `remote`, `home office` e `work from home` somente para descobrir candidatos. Nem esses termos, nem `f_WT=2`, nem campos genéricos `is_remote`/JobSpy classificam uma vaga. O coletor só registra modalidade comprovada por selo da página individual, descrição explícita e não ambígua ou override manual verificado; `jobs-dashboard/sources/linkedin.py` rejeita evidência antiga `linkedin_remote_search_filter`, e registros sem evidência permanecem sem modalidade, mas elegíveis. Overrides verificados incluem Nortal `4486898930` (remota), St Marche `4478138443` (presencial), Dexian `4479109326` (remota) e Mirante Tecnologia `4484868146` (remota, descrição pública declara “Modalidade: Remota”). Consultas por palavras têm limite de cobertura e não garantem localizar todas as vagas remotas; o limite de candidatos não é uma contagem de remotas classificadas.
- Uma atualização é considerada publicada somente quando o snapshot novo de `public-data` e o GitHub Pages forem confirmados, não apenas quando o workflow terminar verde.

## Private description enrichment — 2026-11-11

The private enrichment path is auxiliary and must never be a prerequisite for the public snapshot, Telegram, WhatsApp or the resume-fit index.

| File / resource | Responsibility and impact |
| --- | --- |
| jobs-dashboard/description_crawler.py | Reads the validated public catalogue, interleaves due jobs by host within priority tiers, fetches descriptions (with per-run InHire tenant cache and SSRF guard), applies robots/rate/timeout policy, checkpoints every attempt, computes chunked quality metrics and emits execution metrics. It can fail without invalidating the public catalogue. |
| jobs-dashboard/description_store.py | Private SQLite persistence, manifest checkpoint, unified `DUE_WHERE_CLAUSE` retry/backoff, `idx_job_descriptions_seen_pending`, FTS optimization and search. Its stats API remains backward-compatible. |
| jobs-dashboard/inhire_descriptions.py | Resolves the public InHire tenant (with optional per-run cache) and fetches the public job description API before browser fallback. It uses no credentials and classifies HTTP 404/410 as removed candidates. |
| jobs-dashboard/description_quality.py | Pure, network-free classifier with accent-folded PT-BR section matching. It distinguishes complete_candidate, usable, short, empty, blocked (including `blocked_url`), gone, stale and pending from stored evidence. complete_candidate is a quality candidate, not a semantic guarantee. |
| jobs-dashboard/description_report.py | Streaming read-only report over all rows (without `.fetchall()`, skipping `ORDER BY` when `--sample-limit 0`), grouped by portal, quality, status and content kind. It opens SQLite with `mode=ro`, `busy_timeout=30000` and `query_only`; it must not call connect(), sync_manifest() or prune_missing(). |
| jobs-dashboard/collector_descriptions.py | Reruns the same public source collectors from `pipeline.py` on the VPS (default: solides, arbeitnow, himalayas, vagascom, themuse) and stores the descriptions they already return in the private SQLite store, before the page crawler needs to download the job page. It only updates existing rows, never replaces a usable description (>=300 chars) regardless of status, matches by `source:native_id` or source-scoped normalized URL (host+path), keeps unmatched API descriptions in the private table `collector_description_cache` for 14 days (`utc_offset`) and logs counts only (`COLLECTOR_DESCRIPTIONS_METRICS`). Scheduled by `ops/systemd/todas-as-vagas-collector-descriptions.{service,timer}` at :40 after each public collection slot. |
| /home/ubuntu/todas-as-vagas-private/descriptions.sqlite3 | Private database on the VPS. It must not enter the public repository or public snapshot. |
| Obscura fallback | Optional rendered-page fallback, bounded by timeout and response limits. It is not a universal bypass for robots, authentication, CAPTCHA or rate limits. InHire API extraction runs first for supported public job URLs because the initial InHire HTML is an SPA shell. |

### Quality contract

The report classifies every selected row exactly once. A successful HTTP request is not enough for complete_candidate. The report keeps these concepts separate:

- content quality: complete_candidate, usable, short or empty;
- access state: blocked or gone (a confirmed HTTP 404/410 or terminal removed status);
- freshness: stale;
- processing state: pending.

The crawler metrics ending in _this_run describe only rows processed in that execution. The full database view is produced by description_report.py. The existing DESCRIPTION_CRAWLER_METRICS fields remain compatible. A confirmed `gone` row keeps any historical description, receives a long retry backoff and is excluded from ordinary stale refreshes; it is not treated as a robots block or a temporary network failure.

### Current private-store evidence

The 2026-11-11 read-only measurement found 84,133 rows, 64,561 with non-empty text, 33,378 complete candidates, 24,167 usable, 5,624 short, 5,957 empty, 11,022 blocked, 1,392 stale and 2,593 pending. This is a baseline for comparison, not a promise that all source pages are accessible.
