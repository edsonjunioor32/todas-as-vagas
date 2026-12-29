# Contrato e limitações do Glassdoor

## Fonte de configuração

`jobs-dashboard/data/glassdoor_profiles.json` continua sendo o manifesto explícito de perfis canônicos aprovados. Cada entrada ativa precisa de `approved: true`, um `id`, uma lista manual de `company_names` e uma URL HTTPS pública do Glassdoor. Ele mantém os perfis com link canônico revisado, como Skeelo, Heineken Brasil, Sicredi e Accenture.

O cache gerado em `jobs-dashboard/data/glassdoor_cache.json` é publicado junto do snapshot no ramo `public-data`. Ele retém `rating`, `review_count`, `checked_at` e o marcador interno da última tentativa do dia. Os perfis canônicos continuam sendo filtrados pelo manifesto; as empresas descobertas no catálogo são mantidas separadamente em `catalog_profiles`, com chave derivada do nome normalizado.

Exemplo de entrada aprovada (substitua a URL pelo perfil público correto e valide o nome antes de habilitar):

```json
{
  "schema_version": 1,
  "profiles": [
    {
      "id": "empresa-exemplo",
      "approved": true,
      "enabled": true,
      "company_names": ["Empresa Exemplo", "Empresa Exemplo S.A."],
      "url": "https://www.glassdoor.com.br/Visao-geral/Trabalhar-na-Empresa-Exemplo-EI_IE123.htm"
    }
  ]
}
```

## Cobertura de todas as empresas do catálogo

Além dos perfis canônicos, o workflow consulta as empresas presentes em
`public-data/data/vagas.json` por meio do scraper local fixado no commit
aprovado. Somente nomes com a mesma chave normalizada exata são agrupados,
com suas vagas somadas. Sufixos jurídicos, slogans ou unidades distintos não
são considerados prova de identidade e permanecem em entradas separadas;
aliases legados com chave diferente são removidos do cache automático. A descoberta é resumível e limitada por execução
(`800` empresas por padrão no código, ajustável manualmente até `1000`, com
orçamento de tempo de 25 minutos por lote; a agenda diária só usa 800 depois
que os padrões fixados em `.github/workflows/glassdoor-daily.yml` forem
atualizados de `400` para `800`), para não transformar uma execução diária
em uma rajada de chamadas ou exceder o tempo do runner. Em HTTP 429 o lote
para. Ao atingir cinco falhas sistêmicas consecutivas, o lote pausa com
backoff crescente (30s, 60s, 120s) e sonda a via com a próxima empresa da
fila; só encerra se as três sondagens também falharem. As empresas atingidas
durante a indisponibilidade confirmada (ou transitória, com recuperação após
a pausa) são marcadas `provider_unavailable` com TTL 0 e voltam à fila na
próxima execução, sem o TTL de 3 dias do erro de rede isolado. Erro genérico
de parsing/configuração é `unexpected_error` (TTL de 7 dias) e não alimenta
essa trava; `network_error` é só timeout, conexão comprovada ou HTTP 5xx.
Ausências normais de perfil ou nota também não contam para a parada.

A fila é priorizada por número de vagas mais envelhecimento (dias de espera,
com teto), respeitando o TTL do cache negativo por causa: ausência
definitiva ou ambígua revisita em 60 dias, erro de rede em 3 dias, 429 ou
via fora do ar em 1 dia e nome genérico/inválido (por exemplo "Página de
Carreira" ou "Trabalhe Conosco") nunca consome consulta. A causa e a
próxima data de tentativa ficam gravadas no cache. Nota já capturada é
reconsultada após 30 dias (até 1/4 do lote — 200/dia no lote de 800, com
600 vagas do lote para descoberta), para não congelar, e entradas
de empresas fora do snapshot há mais de 90 dias são podadas.

Cada execução publica métricas de cobertura no log, no resumo do workflow
e no campo `coverage` do cache: empresas e vagas com/sem nota, percentuais,
ausências por causa, fila elegível, aguardando TTL, reconsultas vencidas e
podadas. O resumo também publica o diagnóstico do lote — lote
pedido/efetivo, motivo de parada, pausas/sondagens/recuperações, espera
sistêmica, empresas marcadas por indisponibilidade, falhas consecutivas
finais com causa, duração do laço e flags de parada — e a mesma métrica é
gravada em `glassdoor_coverage.json` ao lado do cache, para acompanhamento
sem abrir o cache inteiro; publicar esse arquivo em `public-data` depende de
o workflow copiá-lo junto do cache.

A resposta só é aceita quando o nome retornado pelo Glassdoor coincide
exatamente com um alias permitido, após a normalização de acentos, caixa e
pontuação. Quando a fonte expõe país, ID do perfil ou URL, divergência
rejeita a nota; nota sem avaliações publicadas também não é aceita. Não há
fuzzy match publicando nota. Uma segunda busca pode usar nome reduzido, mas
a nota só é aceita com o nome original confirmado ou um ID previamente
conhecido correspondente; o nome reduzido não se torna alias autorizado. O resultado de outra empresa, uma resposta
ambígua ou uma ausência de média fica como indisponível e não é publicado.
A rotina preserva a última nota válida quando uma nova tentativa falha. A
via principal tem retry limitado com backoff em erro transitório e, para
perfis canônicos com URL aprovada, cai para a leitura direta da página
pública se o scraper local não responder.

Empresas descobertas sem URL canônica validada podem exibir a média e a
quantidade de avaliações, mas não recebem um link inventado. O link só é
publicado quando vem de um perfil HTTPS canônico aprovado. Essa separação
permite cobrir todas as empresas sem transformar uma busca aproximada em uma
associação incorreta.

## Fallback opcional HasData Glassdoor MCP

`jobs-dashboard/data/glassdoor_mcp_queries.json` é uma allowlist separada para o
fallback remoto HasData. Cada query precisa apontar para um `profile_id` já
aprovado no manifesto principal, declarar os nomes aceitos da empresa, cargo,
localidade e domínio. Queries desabilitadas ficam no arquivo como referência,
mas não geram chamadas.

O repositório da HasData fornece um launcher npm/PyPI que apenas encaminha a
sessão para o serviço remoto; ele não faz a coleta localmente. Para o workflow
Python, o projeto usa diretamente o endpoint remoto com a biblioteca padrão,
sem instalar o launcher nem expor a chave na linha de comando. A sessão usa
`https://mcp.hasdata.com/mcp?apis=glassdoor` e faz `initialize`,
`notifications/initialized`, `tools/list` e somente `tools/call` da busca de
vagas. A rotina diária não chama `getJobDetails`. O resultado é aceito tanto
como JSON quanto como SSE; `result.structuredContent`, campos JSON do item de
conteúdo ou texto contendo JSON são interpretados, enquanto texto livre continua
sendo rejeitado.

Para habilitar no GitHub Actions:

1. Cadastre `HASDATA_API_KEY` como secret do repositório ou do environment
   usado pelo workflow. Nunca coloque a chave em arquivo, log ou argumento de
   comando.
2. Defina a variável de repositório `HASDATA_MCP_ENABLED` como `true`.
3. Habilite somente as queries desejadas no manifesto MCP e mantenha
   `HASDATA_MCP_MAX_CALLS` em um limite compatível com o orçamento da conta.

O padrão é desabilitado (`false`), concorrência efetiva de uma chamada por vez,
timeout de 15 segundos, no máximo duas novas tentativas para HTTP 429/5xx e
até três chamadas por execução por padrão. O limite pode ser ajustado por
`HASDATA_MCP_TIMEOUT`, `HASDATA_MCP_RETRIES`, `HASDATA_MCP_BACKOFF` e
`HASDATA_MCP_MAX_CALLS`, respeitando o teto local de três chamadas. Esse teto
mantém o uso diário compatível com a franquia gratuita documentada pela
HasData mesmo em meses de 31 dias. Um resultado bem-sucedido continua sendo
consultado no máximo uma vez por dia; tentativas que falharam podem ser
reprocessadas em execução manual, sempre dentro do teto de três chamadas.

O MCP fornece somente a avaliação agregada associada a uma vaga do Glassdoor;
ele não fornece `review_count` nem substitui os perfis canônicos. O fallback
exige correspondência exata do nome normalizado da empresa e uma URL HTTPS
Glassdoor válida. A avaliação e a URL de referência são gravadas em campos
separados (`gfr`, `gfu`, `gft`); uma falha, resposta vazia, divergência de
empresa, falta de chave, timeout, 401, 429, 5xx ou JSON inválido preserva o
cache anterior e não interrompe a coleta principal.

## Snapshot compartilhado

As propriedades opcionais ficam em `jobs` e têm exatamente `count` posições quando presentes:

| Campo | Modelo do portal | Conteúdo |
|---|---|---|
| `gdr` | `glassdoor_rating` | número entre 0 e 5 ou `null` |
| `gdc` | `glassdoor_review_count` | quantidade inteira exata ou `null` |
| `gdu` | `glassdoor_url` | URL HTTPS canônica pública ou `null` |
| `gdt` | `glassdoor_checked_at` | data ISO da última verificação bem-sucedida ou `null` |

A associação é feita somente por nomes exatos normalizados: aliases do
manifesto canônico ou nomes confirmados na fila do catálogo. Empresas ainda
não confirmadas ficam sem avaliação. A interface mostra nota, quantidade e
link somente quando o respectivo valor existe e nunca converte `null` em
`0,0/5`; portanto, uma nota zero só pode aparecer quando o provedor realmente
retornar o valor numérico zero.

## Limitações operacionais

- A rotina diária é independente da coleta principal: perfis canônicos são consultados sequencialmente e empresas novas entram em lotes resumíveis, com no máximo uma tentativa lógica por empresa em cada data local.
- `workflow_dispatch` aceita `catalog_batch_size` para acelerar uma recuperação controlada; o padrão do código é `800` empresas, mas a agenda diária continua em `400`
enquanto o workflow fixar esse valor explicitamente; orçamento de tempo do
lote de 25 minutos.
- `robots.txt` é consultado antes da página; bloqueio, timeout, HTTP não permitido ou falha de parser não removem vagas nem apagam o último valor válido.
- Mesmo quando a leitura é bloqueada, o link canônico aprovado pode continuar sendo exibido; a nota só aparece depois de uma leitura estruturada bem-sucedida.
- Uma verificação visual pelo navegador automatizado também pode encontrar a proteção "Humans only"/Cloudflare; esse desafio não deve ser contornado automaticamente.
- A leitura aceita apenas metadados estruturados públicos, como JSON-LD e `itemprop`; texto visível ambíguo não é transformado em nota.
- Não há login, cookies, bypass de bloqueio, automação de navegador, endpoint privado ou API de terceiros.
- Uma verificação parcial atualiza somente o campo que trouxe valor; campos válidos anteriores não são apagados por ausência momentânea de marcação.
- O fallback HasData nunca grava a URL de uma vaga no campo do perfil canônico e nunca inventa quantidade de avaliações. A referência é validada e mantida separadamente.
