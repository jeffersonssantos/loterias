# Loterias

Aplicação Flask para conferência de jogos e análise histórica das modalidades da Caixa. As estatísticas são descritivas; não há promessa de previsão ou vantagem de aposta.

## Instalação (Windows / PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python app_web.py
```

Abra http://127.0.0.1:5000. O servidor de desenvolvimento é destinado **somente ao uso local**. Não exponha à internet.

## Fase 1 — Integridade dos dados

A primeira inicialização sobre um banco antigo cria uma cópia íntegra em `backups/` antes da migração. Registros com identificadores inválidos, duplicidades conflitantes ou dados incompletos são preservados em `sorteios_quarentena` e excluídos da base ativa. Os registros antigos da Super Sete também são isolados porque a ordem original das colunas foi perdida; devem ser recuperados a partir da Caixa ou de uma planilha que preserve as posições.

O banco SQLite original versionado não é substituído nesta branch. Para testar sem alterar o arquivo versionado:

```powershell
$dbTeste = Join-Path $env:TEMP ("loterias-teste-" + (Get-Date -Format yyyyMMddHHmmss) + ".db")
Copy-Item .\loterias.db $dbTeste
$env:LOTERIAS_DB_PATH = $dbTeste
python sincronizar.py todas --somente-excel
python app_web.py
```

As planilhas são encontradas na pasta do projeto (ou em `LOTERIAS_DATA_DIR`), inclusive sob os nomes alternativos definidos em `config_loterias.py`. Para usar o banco padrão novamente, encerre o servidor e execute `Remove-Item Env:LOTERIAS_DB_PATH`.

## Atualização por lotes

A sincronização recupera lacunas por número de concurso, prioriza os concursos recentes e registra falhas para tentativas futuras. O modo web executa um lote por atualização; para operações maiores, use o comando local:

```powershell
python sincronizar.py megasena --limite 50 --lotes 3
python sincronizar.py supersete --limite 50 --lotes 2
python sincronizar.py todas --limite 50 --lotes 1
```

Repita até não haver pendências. A CLI retorna código 1 quando uma atualização termina com pendências ou erros; isso não descarta os concursos já armazenados. A API não possui contrato público estável, e seus campos especiais ainda precisam ser confirmados contra respostas reais. Resultados incompletos são rejeitados em vez de preencher dados por suposição. O limite e o número de lotes existem para evitar requisições excessivas.

## Segurança e configuração

- `LOTERIAS_SECRET_KEY`: opcional para uso local; configure uma chave aleatória estável para preservar sessões entre reinícios.
- `LOTERIAS_DATA_DIR`: pasta alternativa para os arquivos Excel.
- `LOTERIAS_DB_PATH`: caminho alternativo para o SQLite.

Os formulários POST utilizam token CSRF. O debug está desativado e o servidor escuta apenas em localhost. Autenticação administrativa, limitação de requisições, segurança para produção e tarefas em segundo plano ficam para etapas posteriores. Não versionar backups ou alterações locais de `loterias.db`.

## Testes automatizados

```powershell
python -m unittest discover -s tests -v
```

Os testes utilizam bancos e planilhas temporários e respostas simuladas da API. Nenhum deles modifica o banco real ou depende de uma chamada à Caixa.

## Limitações conhecidas

- A recuperação integral de cada modalidade depende da disponibilidade e do formato da API ou de planilhas confiáveis.
- A conferência de apostas múltiplas ainda não calcula multiplicidade de prêmios, e Time do Coração, Mês da Sorte e geradores completos de modalidades especiais ainda não estão implementados.
- A calibração do teste qui-quadrado, a referência de lift e o backtesting temporal serão revisados na fase do motor estatístico. Não interprete os indicadores atuais como evidência de viés ou capacidade preditiva.
