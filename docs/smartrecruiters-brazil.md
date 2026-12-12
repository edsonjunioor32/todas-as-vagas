# SmartRecruiters Brasil

A fonte smartrecruiters_brazil descobre empresas por 21 keywords (país,
cidades e termos de cargo em português) direto no endpoint JSON público
`https://jobs.smartrecruiters.com/sr-jobs/search`, sem browser. Esse endpoint
retorna no máximo as 100 vagas mais recentes por keyword e não pagina, então
uma keyword única só enxerga uma janela de poucos dias; a união das keywords
amplia a cobertura e os resultados são deduplicados por empresa.

A coleta é a união da descoberta do ciclo com a seed acumulativa
`jobs-dashboard/data/smartrecruiters_br_companies.json`: empresa fora da
janela das keywords continua coletada, e empresa confirmada com vagas no
Brasil entra na seed gravada pela coleta; registrar essa seed no `main`
junto dos demais índices depende de uma linha em `index_files` de
`.github/workflows/pages.yml` (pendente: a integração do GitHub não tem
permissão para alterar workflow nesta branch). Empresa só sai da seed com evidência, nunca por ausência
numa janela. `BoschGroup` fica fora desta fonte por ter coletor próprio
(`fetch_boschgroup`), para não duplicar vagas.

Depois da descoberta, a coleta consulta o catálogo público da empresa:

GET https://api.smartrecruiters.com/v1/companies/{empresa}/postings?country=br&limit=100&offset=...

A paginação avança pelo número de registros recebidos e pelo campo totalFound.
Cada vaga é filtrada novamente para o Brasil, deduplicada por empresa e
identificador nativo e publicada com a URL canônica:

https://jobs.smartrecruiters.com/{empresa}/{id}-{slug}

## Resiliência e limites

- Timeout de 45 segundos e até três tentativas por requisição da API.
- Uma empresa com erro é registrada no log e não impede as demais; keyword
  de descoberta que falha também é registrada e as demais seguem.
- Por segurança, a execução considera no máximo 500 empresas e 500
  requisições de catálogo por ciclo, ajustáveis no ambiente com
  SMARTRECRUITERS_MAX_COMPANIES e SMARTRECRUITERS_MAX_REQUESTS, respeitando
  os tetos codificados.
- Todo truncamento (teto de empresas, orçamento de requisições, keyword
  falha) fica registrado em `LAST_TRUNCATIONS` com aviso visível. Orçamento
  esgotado no meio de uma empresa mantém as vagas já coletadas dela.
- Se descoberta e seed vierem vazias, a fonte falha sem apagar o snapshot
  anterior.
- DBC e Bosch continuam usando seus coletores existentes e não são
  redirecionados para esta fonte.
