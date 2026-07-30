# CLAUDE.md

Guia para trabalhar neste projeto com Claude Code.

## O que é

`nfse-nacional-cli` — script Python único (`nfse_download.py`) que baixa em lote PDF (DANFSe) e XML das NFS-e emitidas por uma empresa, direto da API oficial do **Emissor Nacional / ADN (Ambiente de Dados Nacional)**, dado apenas mês e ano.

Não é um pacote instalável nem tem testes automatizados — é um script utilitário pessoal, pensado para rodar localmente uma vez por mês.

## Arquitetura em uma tela

1. `carregar_ambiente()` lê `.env` (certificado, senha, CNPJ da empresa, pasta de saída, pasta de entrada opcional).
2. `criar_sessao_mtls()` carrega o `.pfx`, extrai chave privada + certificado com `cryptography.hazmat.primitives.serialization.pkcs12`, grava ambos como PEM em arquivos temporários (`chmod 600`) e configura `requests.Session.cert` para autenticação **mTLS**. É assim que a API do ADN identifica o contribuinte — não há OAuth nem login gov.br envolvido.
3. `buscar_documentos_novos()` varre `GET https://adn.nfse.gov.br/contribuintes/DFe/{NSU}` a partir do cursor salvo em `nsu_cache.json`. Cada item do lote já traz o XML completo em `ArquivoXml` (gzip + base64) — **não existe um endpoint separado de "consulta por período"**, então o cursor por NSU é a única forma de enumerar documentos, e cada NSU só é retornado uma vez pelo feed. O feed traz tanto notas emitidas quanto recebidas pelo CNPJ do certificado.
4. Cada XML novo é salvo cru em `xml_store/{chave}.xml` e metadados de **ambos os lados** são extraídos por XPath e guardados em `nsu_cache.json`: `tomador`/`cnpj_prestador` (lado saída) e `prestador`/`cnpj_tomador` (lado entrada), além de `data` e `numero`.
5. `main()` processa dois grupos, sempre a partir do mesmo cache:
   - **Saída**: filtra `cnpj_prestador == NFSE_CNPJ_PRESTADOR` (notas emitidas pela empresa) e por mês/ano, nomeando `<número> - NF - <tomador> - <chave>`.
   - **Entrada** (`processar_notas_entrada()`, só roda se `NFSE_OUTPUT_ENTRADA_DIR` estiver definida): filtra `cnpj_tomador == NFSE_CNPJ_PRESTADOR` (notas recebidas pela empresa, ou seja, despesas) e por mês/ano, nomeando `<data ISO> - <fornecedor>` para bater com a convenção de pasta já usada manualmente (ex.: OneDrive).
   - Em ambos, copia o XML de `xml_store/` e baixa o PDF via `GET https://adn.nfse.gov.br/danfse/{chave}` para a pasta final.

## Detalhes da API que não estão bem documentados publicamente (aprendidos na prática)

- **Base URL do feed de distribuição**: `https://adn.nfse.gov.br/contribuintes/DFe/{NSU}` (JSON).
- **Base URL do DANFSe**: `https://adn.nfse.gov.br/danfse/{chave}` — **sem** o prefixo `/contribuintes` (isso não é intuitivo e causou 404 na primeira tentativa).
- Autenticação é 100% via certificado cliente mTLS (A1 `.pfx`); sem certificado, a API responde erro de handshake/certificado antes mesmo de chegar a um 401/403 HTTP normal.
- O feed aplica *rate limiting* agressivo (HTTP 429) e ocasionalmente 502/503/504/timeout — todo o código de rede passa por `requisicao_com_retry()` com backoff exponencial.
- Quando o cursor de NSU passa do último documento disponível, a API responde **HTTP 404** com corpo `{"StatusProcessamento":"NENHUM_DOCUMENTO_LOCALIZADO", ...}` — isso é esperado ao alcançar o fim do histórico, não um erro real.
- O XML da nota tem CNPJ do prestador em `infNFSe/emit/CNPJ` (ou `DPS/infDPS/prest/CNPJ`) e o nome do tomador em `DPS/infDPS/toma/xNome`. Da mesma forma, o CNPJ do tomador está em `toma/CNPJ` e o nome do prestador em `emit/xNome`. **Importante**: não usar `xNome`/`CNPJ` genérico — `emit` e `toma` têm as mesmas subtags, e sem o caminho completo o código pode pegar o lado errado (ver `CNPJ_PRESTADOR_XPATH`, `NOME_TOMADOR_XPATH`, `CNPJ_TOMADOR_XPATH` e `NOME_PRESTADOR_XPATH` em `nfse_download.py`).
- Nomes de tomador vêm exatamente como cadastrados na nota — às vezes sem acentuação, dependendo de como o cliente foi cadastrado na prefeitura de origem. Isso não é bug do script.

## Arquivos de estado (nunca commitar — já no `.gitignore`)

- `.env` — credenciais reais.
- `nsu_cache.json` — cursor do NSU + metadados de todos os documentos já vistos. Apagar/mover para forçar nova varredura completa (ou usar `--reset-cache`).
- `xml_store/` — cópia bruta de todo XML já baixado do feed (permite reconstituir qualquer mês sem rebuscar na API, já que o feed de NSU não permite "rebobinar").
- `debug/` — respostas cruas da API quando rodado com `--debug`, para depuração de mudanças de schema.

## Convenções ao mexer no código

- Nomes de variáveis/funções e comentários em português — o domínio (NFS-e, DANFSe, tomador, prestador, DPS) já é em português, então manter consistência com a nomenclatura oficial da Receita/ADN facilita comparar com a documentação e os XMLs reais.
- Evitar adicionar dependências além de `requests`, `cryptography`, `python-dotenv`, `lxml` sem necessidade clara.
- Qualquer mudança em como os campos são extraídos do XML deve ser validada contra um XML real (tem exemplos em `xml_store/` depois de rodar o script pelo menos uma vez) — a documentação pública da API tem lacunas de schema.
- Ao testar mudanças, rodar com `--debug` primeiro contra um mês pequeno e conferir os PDFs/XMLs gerados antes de assumir que está correto.
