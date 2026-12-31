# Loterias

Aplicação Flask para conferência e análise histórica das modalidades da Caixa.
Os novos resultados vêm exclusivamente da API pública da Caixa e são
persistidos localmente em SQLite. As estatísticas são descritivas; não há
promessa de previsão ou vantagem de aposta.

## Instalação (Windows / PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe app_web.py
```

Abra http://127.0.0.1:5000. O servidor de desenvolvimento é destinado **somente
ao uso local**. Não exponha à internet.

## Banco de dados

- `data/loterias.db`: banco de trabalho, ignorado pelo Git. Contém os resultados,
  a origem, as falhas de sincronização e registros em quarentena.
- `loterias.db` na raiz: base histórica versionada, usada como fonte de
  inicialização somente quando não existe banco de trabalho. A criação utiliza
  backup SQLite e não altera o original. Em Windows, use uma pasta local em
  volume NTFS, que permite a publicação atômica da cópia.
- `LOTERIAS_DB_PATH`: caminho alternativo (opcional). Quando aponta para outro
  arquivo, ele é utilizado diretamente; não se faz uma cópia da base histórica.
- `data/backups/`: cópias realizadas antes de migrar um esquema antigo.

A migração preserva registros inválidos ou conflitantes em
`sorteios_quarentena`. Os registros antigos da Super Sete cuja ordem das
colunas não pode ser verificada são isolados para recuperação pela API.
Resultados válidos anteriores são preservados, marcados com sua origem real
e progressivamente confirmados pela Caixa; não são tratados como confirmados
sem consulta. Dados divergentes são corrigidos pela API, preservando a
versão anterior em quarentena.

Se já houver um banco de teste mais atualizado, encerre o servidor e as
sincronizações antes de copiá-lo para `data/loterias.db` (antes da primeira
inicialização, ou faça backup do banco de trabalho existente antes de
substituí-lo). Nunca sobrescreva um banco sem verificar seu conteúdo.
Para voltar ao caminho padrão, remova a variável `LOTERIAS_DB_PATH` do terminal:

```powershell
Remove-Item Env:LOTERIAS_DB_PATH -ErrorAction SilentlyContinue
```

## Sincronização

Consulte o estado local das nove modalidades sem acessar a internet:

```powershell
.\.venv\Scripts\python.exe sincronizar.py todas --status
```

Atualize um lote de uma modalidade ou de todas elas:

```powershell
.\.venv\Scripts\python.exe sincronizar.py megasena --limite 50 --lotes 1
.\.venv\Scripts\python.exe sincronizar.py todas --limite 50 --lotes 1
```

Para recuperar todas as lacunas e confirmar os resultados históricos:

```powershell
.\.venv\Scripts\python.exe sincronizar.py todas --completo --limite 50 --intervalo 0.5
```

O modo completo prioriza lacunas e depois confirma o histórico. Cada concurso
é gravado em uma transação própria; na Dupla-Sena, os dois sorteios são
gravados juntos. O terminal mostra o progresso por lote. É possível interromper
com Ctrl+C e retomar executando o mesmo comando. A aplicação web consulta
somente o banco para as análises; seu botão de atualização executa um lote.
Para operações demoradas, use o terminal.

- O limite controla concursos processados por lote (1 a 200); o último
  concurso disponível é consultado no início de cada lote.
- O intervalo reduz a frequência das requisições (padrão: 0,5 segundo).
  Há tentativas limitadas com backoff no cliente HTTP.
- Falhas são registradas e podem ser recuperadas em novas execuções. Um lote
  pausa após três falhas consecutivas. Se não houver progresso, ou a consulta
  inicial falhar, a modalidade é pausada; as demais continuam.
- A coluna `lacunas` indica concursos ausentes até o último número conhecido
  na API; `a confirmar` indica concursos completos ainda sem confirmação pela
  API. O último número conhecido pode estar desatualizado se o serviço falhar.
- A sincronização retorna 0 quando o histórico solicitado está completo, 1
  quando restam pendências ou falhas e 130 quando interrompida. O modo
  `--status` retorna 0 quando a consulta local é bem-sucedida.

## Segurança e configuração

- `LOTERIAS_SECRET_KEY`: opcional para uso local; configure uma chave aleatória
  estável para preservar sessões entre reinícios.
- `LOTERIAS_DB_PATH`: caminho alternativo do banco, conforme descrito acima.

Os formulários POST utilizam token CSRF. O debug está desativado e o servidor
escuta apenas em localhost. Autenticação administrativa, limitação de
requisições de usuários e configuração de produção ficam para etapas posteriores.

## Testes automatizados

```powershell
.\.venv\Scripts\python.exe -W error::ResourceWarning -m unittest discover -s tests -v
```

Os testes utilizam bancos temporários e respostas simuladas da API; não
modificam o banco de trabalho nem dependem de chamadas externas.

## Limitações conhecidas

- A cobertura depende da disponibilidade e do formato da API pública da
  Caixa, que não oferece contrato estável. Na validação realizada pelo
  mantenedor, oito modalidades responderam, mas a Super Sete retornou HTTP
  500. Não são inventados resultados nem usados provedores não verificados.
- A conferência de apostas múltiplas ainda não calcula multiplicidade de
  prêmios, e Time do Coração, Mês da Sorte e geradores completos de modalidades
  especiais ainda não estão implementados.
- A calibração do teste qui-quadrado, a referência de lift e o backtesting
  temporal serão revisados na fase do motor estatístico. Não interprete os
  indicadores atuais como evidência de viés ou capacidade preditiva.
