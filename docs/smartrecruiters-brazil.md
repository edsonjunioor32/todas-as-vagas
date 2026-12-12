# SmartRecruiters Brasil

A fonte smartrecruiters_brazil descobre empresas por 21 keywords (país,
cidades e termos de cargo em português) direto no endpoint JSON público
`https://jobs.smartrecruiters.com/sr-jobs/search`, sem browser. Esse endpoint
retorna no máximo as 100 vagas mais recentes por keyword e não pagina, então
uma keyword única só enxerga uma janela de poucos dias; a união das keywords
amplia a cobertura e os resultados são deduplicados por empresa.

A coleta é a união da descoberta do ciclo com a seed acumulativa
`jobs-dashboard/data/smartrecruiters_br_companies.json`: empresa fora da
janela das keywords continua coletada, e empresa confirmada por varredura completa com vagas
no Brasil entra na seed — gravada pelo pipeline somente depois de as
vagas serem persistidas, nunca durante a coleta, então dry-run e
validação não gravam estado. O workflow inclui essa seed em `index_files` e
tenta registrá-la no `main` junto dos demais índices. Essa tentativa depende
do `publication_guard`, de permissões e de um push bem-sucedido: uma mudança
concorrente, rejeição do guard ou falha de push pode impedir a persistência;
o workflow pode continuar mesmo assim. Confira os avisos e a seed no `main`
após a execução; inclusão em `index_files` não garante publicação. Empresa só
sai da seed com evidência, nunca por ausência
numa janela. `BoschGroup` fica fora desta fonte por ter coletor próprio
(`fetch_boschgroup`), para não duplicar vagas.

Depois da descoberta, a coleta consulta o catálogo público da empresa:

GET https://api.smartrecruiters.com/v1/companies/{empresa}/postings?country=br&limit=100&offset=...

Não há cursor persistente por posição: a cada ciclo o catálogo de cada
empresa é varrido por completo desde o offset 0, e páginas de dias ou
tentativas diferentes nunca são combinadas. A ordem de início das empresas
gira a cada dia UTC para distribuir o orçamento sem cursor persistente.
A paginação avança pelo
número de registros recebidos e pelo campo totalFound. Cada vaga é
filtrada novamente para o Brasil, deduplicada por empresa e
identificador nativo e publicada com a URL canônica:

https://jobs.smartrecruiters.com/{empresa}/{id}-{slug}

## Resiliência e limites

- Timeout de 45 segundos e até três tentativas por requisição da API.
- Uma empresa com erro é registrada no log e não impede as demais; keyword
  de descoberta que falha também é registrada e as demais seguem. Itens
  inválidos em `content` tornam a descoberta parcial, mantendo empresas válidas;
  vagas com país estrangeiro identificável são apenas filtradas.
- Por segurança, a execução considera no máximo 500 empresas e 500
  requisições de catálogo por ciclo, ajustáveis no ambiente com
  SMARTRECRUITERS_MAX_COMPANIES e SMARTRECRUITERS_MAX_REQUESTS, respeitando
  os tetos codificados.
- Todo truncamento (teto de empresas, orçamento de requisições, keyword
  falha) fica registrado em `LAST_TRUNCATIONS` com aviso visível.
- Limitação declarada: varredura por offset não garante conjunto
  coerente. A lista pode mudar entre requisições, inclusive com o mesmo
  total; comparar totais e IDs repetidos detecta parte das trocas, mas
  troca com mesmo total e sem ID repetido é indetectável. "Completa"
  significa apenas que nenhuma inconsistência foi detectada, nunca
  certeza absoluta.
- Inconsistência detectável (total mudou — cresceu ou diminuiu —, ID
  repetido, página curta antes do total anunciado) dispara revarredura
  completa da empresa desde o offset 0, com tentativas limitadas
  (`CATALOG_SCAN_MAX_ATTEMPTS`); se persistir, a empresa é incompleta.
- Item inválido não bloqueia as demais páginas: as vagas válidas são
  registradas, mas o resultado da empresa é sempre parcial quando há
  inválido. Orçamento esgotado no meio de uma empresa, empresa não
  iniciada por orçamento/teto e falha de requisição marcam a empresa
  incompleta, isolada das demais, mantendo as vagas válidas já lidas.
- Parcial/incompleta nunca é publicada como sucesso: a fonte é marcada
  com falha carregando as vagas válidas, e as vagas anteriores das
  empresas afetadas são preservadas conforme a política de fonte com
  falha, com retenção histórica adicional explícita de 30 dias além do
  corte normal de idade (`PARTIAL_CATALOG_HISTORY_EXTRA_RETENTION_DAYS`
  em `storage.py`). O limite de exibição no portal não muda: linha
  retida só no histórico não volta a ser publicada.
- A coleta não escreve a seed nem cursor algum; checkpoints de fontes
  concluídas podem ser gravados antes da persistência das vagas para retomada.
  Resultados parciais não geram checkpoint de sucesso; o pipeline grava as
  empresas confirmadas na seed somente após armazenar as vagas. Dry-run
  não grava seed nem checkpoint.
- Se descoberta e seed vierem vazias, a fonte falha sem apagar o snapshot
  anterior.
- DBC e Bosch continuam usando seus coletores existentes e não são
  redirecionados para esta fonte.
