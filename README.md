# DashAgro — automação de dados via GitHub Actions

Este pacote automatiza a atualização de parte dos dados do DashAgro
(`index.html`), rodando semanalmente na nuvem (grátis) via GitHub Actions,
e publica o resultado como um link público fixo via GitHub Pages.

## O que já está automatizado nesta primeira versão

| Bloco | Fonte | Status |
|---|---|---|
| 1 · Clima | NOAA CPC (ONI) | ✅ Pronto e validado com chamada real — sem chave necessária |
| 1 · Clima (chuva que já caiu, veranico) | INPE/CPTEC, produto MERGE, diário desde 1998 | ✅ Sem chave. Histórico guardado em `dados/chuva_merge/{ano}.csv`; cada rodada só baixa os dias que faltam (`scripts/fetch_chuva_merge.py`) |
| 1 · Clima (previsão de 7 dias e mapas) | Open-Meteo | ✅ Sem chave, uso não comercial |
| 4 · Hedge Funds | CFTC (Legacy COT) | ✅ Pronto e validado com chamada real — sem chave necessária |
| 3 · Oferta & Demanda | USDA/FAS PSD | ✅ Pronto e validado com chamada real — precisa da chave `USDA_PSD_API_KEY` (ver passo 4 do Setup) |
| 5 · Contratos & Câmbio | Yahoo Finance (CBOT soja/milho, ICE algodão) + Banco Central do Brasil (USD/BRL) | ✅ Pronto e validado com chamada real — sem chave necessária |
| 2 · Condições de lavoura (EUA) | USDA/NASS Quick Stats | ✅ Pronto e validado com chamada real — precisa da chave `NASS_API_KEY` (ver passo 4b do Setup) |
| 2 · Condições de lavoura (Brasil/Argentina) | Conab, Bolsa de Cereales | ⚠️ Sem API pública (investigado a fundo — ver nota abaixo); `scripts/update_conab.py` tira o trabalho de editar o HTML na mão |

Ou seja: depois de configurado (e com as chaves dos Blocos 2 e 3
cadastradas), **os Blocos 1, 2 (parte EUA), 3, 4 e 5 se mantêm sempre
atualizados sozinhos**. Conab e Bolsa de Cereales (parte do Bloco 2)
continuam precisando de atualização manual (mesmo processo de hoje: você
exporta a planilha/CSV e me manda). O Bloco 3 atualiza por enquanto só as
safras fechadas (campo `world`); as colunas "correntes" e os recortes por
país/importador/esmagamento ficam para uma próxima iteração.

## Setup (uma vez só)

### 1. Criar o repositório
1. No GitHub, clique em **New repository**
2. Nome sugerido: `dashagro`
3. Marque como **Public** (necessário pro GitHub Pages gratuito)
4. Crie o repositório vazio (sem README, sem .gitignore)

### 2. Subir os arquivos
Suba todo o conteúdo desta pasta para o repositório, **e renomeie o arquivo
`dashagro_completo.html` para `index.html`** na raiz do repositório
(o GitHub Pages serve automaticamente o `index.html` da raiz como página
principal).

Estrutura final esperada no repositório:
```
seu-repo/
├── index.html                          ← o dashboard (renomeado)
├── requirements.txt
├── .github/
│   └── workflows/
│       └── update.yml
└── scripts/
    ├── inject_utils.py
    ├── fetch_clima.py
    ├── fetch_hedge_funds.py
    ├── fetch_oferta_demanda.py
    ├── fetch_prices.py
    ├── fetch_eua_condicoes.py
    ├── update_conab.py
    ├── conab_update.example.json
    └── main.py
```

### 3. Ativar o GitHub Pages
1. No repositório, vá em **Settings → Pages**
2. Em "Source", escolha **Deploy from a branch**
3. Branch: `main`, pasta: `/ (root)`
4. Salve — em alguns minutos o link fica disponível em:
   `https://seu-usuario.github.io/dashagro/`

Esse link **nunca muda** — sempre mostra a versão mais recente do arquivo.

### 4. Chave da API do USDA/PSD (só se for ligar o Bloco 3)
1. Acesse https://apps.fas.usda.gov/opendataweb/home
2. Crie uma conta gratuita e gere uma API key
3. No repositório GitHub: **Settings → Secrets and variables → Actions →
   New repository secret**
4. Nome: `USDA_PSD_API_KEY` · Valor: cole a chave gerada

Sem esse passo, o script do Bloco 3 simplesmente não roda (os outros dois
continuam funcionando normalmente).

### 4b. Chave da API do USDA/NASS (só se for ligar o Bloco 2 · EUA)
1. Acesse https://quickstats.nass.usda.gov/api
2. Preencha o formulário "Request an API Key" (chega por e-mail em minutos)
3. No repositório GitHub, mesmo caminho do passo anterior: **New
   repository secret**
4. Nome: `NASS_API_KEY` · Valor: cole a chave recebida

Sem esse passo, o script `fetch_eua_condicoes.py` simplesmente não roda
(os outros continuam funcionando normalmente).

### 5. Testar
Em **Actions**, escolha o workflow "Atualizar DashAgro" e clique em **Run
workflow** para rodar manualmente uma vez e conferir se está tudo certo,
antes de esperar a próxima sexta-feira.

## Atualização manual do Bloco 2 (Brasil · Conab)

A Conab não publica o progresso semanal de Plantio/Colheita como dado
estruturado (API/CSV/JSON) — só como boletim em PDF (ver investigação
detalhada mais abaixo). Em vez de editar o `index.html` na mão toda
semana, use `scripts/update_conab.py`:

1. Leia os números do boletim mais recente (ou me manda o boletim que eu
   leio pra você).
2. Preencha um JSON no formato de `scripts/conab_update.example.json` —
   um objeto por cultura/estágio que o boletim trouxe, com a semana
   (`"DD/MM"`), o percentual nacional, e opcionalmente os percentuais
   por estado.
3. Rode:
   ```
   python scripts/update_conab.py sua_atualizacao.json index.html
   ```

O script só aceita semanas que já existem no "molde" de `BRA_NATIONAL`
(a lista `labels`, que já cobre toda a janela possível da safra, ex.:
maio–outubro para colheita de algodão) — isso é proposital: a primeira
versão do script anexava semanas novas cegamente no fim da lista, o que
bagunçava a ordem cronológica do eixo do gráfico se a semana informada
não seguisse exatamente o espaçamento semanal já usado. Se a janela
precisar crescer (ex.: colheita atrasou além de outubro), isso é uma
decisão manual — editar `labels` direto — não algo que o script deve
inferir sozinho.

## Agendamento

Roda automaticamente toda **sexta-feira às 22h UTC** (~19h em Brasília) —
horário escolhido porque é depois do relatório semanal do CFTC (que sai
toda sexta por volta das 15h30 no horário de Nova York). Para mudar o
horário, edite a linha `cron` em `.github/workflows/update.yml`.

## Nota para quem for validar/ajustar isto (Claude Code)

Os três scripts em `scripts/fetch_*.py` já foram testados com chamadas
reais (via `workflow_dispatch` no GitHub Actions, que tem internet
plena — sandboxes de desenvolvimento costumam bloquear esses domínios):

- **`fetch_clima.py`** — validado. Fonte é um arquivo texto simples e
  estável do NOAA.
- **`fetch_hedge_funds.py`** — validado, incluindo os parâmetros SoQL
  (`$where`/`$order`/`$limit`) contra a API Socrata do CFTC, que
  funcionam normalmente com `requests` puro.
- **`fetch_oferta_demanda.py`** — validado em 2026-08-10. A API legada
  documentada originalmente (`apps.fas.usda.gov/PSDOnlineDataServices`)
  está **descontinuada** — responde 403 "Bad API Key" mesmo com uma
  chave válida. A API ativa é `https://api.fas.usda.gov/api/psd/...`
  com header `X-Api-Key` (não `API_KEY`). O endpoint
  `/psd/commodity/{code}/world/year/{year}` devolve todos os atributos
  de uma vez, identificados por `attributeId` numérico — os nomes vêm
  de `/psd/commodityAttributes`. IDs confirmados: Beginning Stocks=20,
  Production=28, Domestic Consumption=125, Ending Stocks=176. Os
  códigos de commodity (soja=2222000, milho=0440000 — zero à esquerda
  obrigatório, algodao=2631000) foram confirmados contra dados reais.
- **`fetch_prices.py`** — validado em 2026-08-11. Usa `yfinance` (Yahoo
  Finance) para CBOT soja/milho (`ZS=F`/`ZC=F`) e ICE algodão (`CT=F`), e a
  API do Banco Central (SGS série 1) para USD/BRL. A conversão de unidade
  (ZS=F e ZC=F vêm em centavos de dólar por bushel, por isso o script
  divide por 100; CT=F já vem em ¢/lb, sem conversão) foi conferida contra
  cotações reais do dia (soja ~US$11,68 vs. ~US$11,60 de referência, milho
  ~US$4,61 vs. ~US$4,40, algodão ~83,8¢ vs. ~81-83¢, USD/BRL 5,1285 vs.
  ~5,10-5,11) — dentro da margem esperada por causa do timing exato do
  fechamento semanal.
- **`fetch_eua_condicoes.py`** — validado em 2026-08-11, depois de 4
  bugs reais encontrados e corrigidos contra a API de verdade:
  1. `group_desc: "SOIL"` não existe na taxonomia da API — removido.
  2. `short_desc` com a ordem das palavras errada ("SOIL, MOISTURE,
     SUBSOIL..." em vez de "SOIL, SUBSOIL - MOISTURE...").
  3. `sector_desc: "ENVIRONMENTAL"` errado — umidade de solo do Crop
     Progress fica em `sector_desc: "CROPS"`, mesmo setor da condição
     de lavoura.
  4. O mais sutil: o script rodava sem erro e reportava sucesso, mas
     não atualizava nada. O `week_ending` da API é sempre um domingo;
     o dashboard rotula cada semana pela sexta-feira seguinte (+5
     dias). Sem esse ajuste, a busca por rótulo de semana nunca batia
     — um no-op silencioso, só percebido comparando o diff real do
     `git commit` (nenhuma mudança) contra o esperado. Depois de
     corrigido, os valores batem exatamente com o Crop Progress
     publicado (DTN/Brownfield): milho 61% e soja 63% good-to-excellent
     na semana de 02/08/2026, entre outras semanas conferidas.
- **`update_conab.py`** — não busca nada da internet (ver por quê logo
  abaixo), então "validar" aqui significou testar contra uma cópia do
  `index.html` real: confirma que só `BRA_NATIONAL`/`BRA_STATE_SNAPSHOT`
  mudam (o resto do arquivo fica intacto), que uma falha (semana
  inexistente) não deixa o arquivo pela metade, e que os valores caem
  no índice certo de `labels` sem bagunçar a ordem cronológica.

### Conab e Bolsa de Cereales (Bloco 2 · Brasil/Argentina): investigação de API

Pesquisado a fundo em 2026-08-11, testando contra a internet real (2
rodadas, 4 fontes): **não existe API/CSV pública para automatizar** o
progresso semanal de Plantio/Colheita da Conab.
- A API CKAN de `dados.gov.br` (portal genérico do governo) responde
  403/401 sem uma chave própria, e não há garantia de que o dataset
  exista lá mesmo com chave.
- A URL `conab.gov.br/info-agro/safras/progresso-de-safra` não é uma
  página de dados — redireciona para o portal institucional genérico
  da Conab (confirmado: mesmo HTML, mesmo tamanho em bytes, que a
  página de "dados abertos" da Conab).
- A única fonte oficial real encontrada, o "Boletim da Safra de
  Grãos", é um **PDF mensal**, não um CSV/API semanal.

Conclusão: a Conab publica isso só como boletim em PDF. O fluxo manual
continua sendo o caminho — `update_conab.py` (acima) reduz o trabalho
de "ler o boletim e editar HTML na mão" para "ler o boletim e preencher
um JSON pequeno".

Bolsa de Cereales (Argentina) parou de publicar os relatórios semanais
de "Estado y Condición de Cultivos" (o próprio `index.html` já
documenta isso) — não há o que automatizar até eles retomarem. Achei
um dataset oficial alternativo (MAGyP, `datos.magyp.gob.ar`, com API),
mas ele traz produção/rendimento, não condição semanal de lavoura — não
serve para esse gráfico específico sem redesenhar o bloco.

Todos os scripts usam `scripts/inject_utils.py` para gravar o resultado de
volta no `index.html`, substituindo o `const NOME_DA_VARIAVEL = {...}`
correspondente sem tocar no resto do arquivo. Importante: o arquivo tem
**duas variáveis chamadas `DATA`** (uma no Bloco 4, outra no Bloco 5) — use
o parâmetro `occurrence` (`occurrence=1` para Bloco 4, `occurrence=2` para
Bloco 5) para não confundir uma com a outra.
