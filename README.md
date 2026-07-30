# nfse-nacional-cli

Baixe em lote os PDFs (DANFSe) e XMLs das suas NFS-e emitidas pelo [Emissor Nacional / ADN](https://www.nfse.gov.br/EmissorNacional/), informando apenas o mês e o ano — sem precisar entrar no portal e baixar nota por nota manualmente.

> ⚠️ Projeto pessoal, não oficial e sem qualquer vínculo com a Receita Federal, ADN, Sefin Nacional ou prefeituras. Use por sua conta e risco — revise o código antes de rodar com seu certificado digital.

## Como funciona

O Ambiente de Dados Nacional (ADN) do NFS-e expõe um feed de distribuição (`/DFe/{NSU}`) que devolve, em lotes sequenciais, todos os documentos fiscais emitidos por/para o contribuinte dono do certificado — já incluindo o XML completo de cada nota. O `nfse-nacional-cli`:

1. Autentica na API via **mTLS** usando seu certificado digital **A1** (`.pfx`).
2. Percorre o feed `/DFe/{NSU}` a partir de onde parou da última vez (cache local), acumulando todos os documentos já emitidos ou recebidos.
3. Separa as notas em dois grupos, pelo CNPJ do emitente/tomador no XML:
   - **Saída** (receita): notas em que **sua empresa é a prestadora**. Sempre processadas.
   - **Entrada** (despesa): notas em que **sua empresa é a tomadora** (fornecedores que emitiram nota pra você). Só processadas se `NFSE_OUTPUT_ENTRADA_DIR` estiver configurado no `.env`.
4. Filtra pelo mês/ano pedido.
5. Baixa o PDF (DANFSe) de cada nota e salva XML + PDF já nomeados e organizados em pastas.

### Padrão de nome de arquivo

Saída (receita):

```
<número da NF> - NF - <cliente/tomador> - <chave de acesso>.<pdf|xml>
```

Exemplo:

```
35 - NF - EMPRESA EXEMPLO LTDA - 12345678000000000000000000000000000000000000000000.pdf
```

Entrada (despesa):

```
<data de emissão, AAAA-MM-DD> - <fornecedor/prestador>.<pdf|xml>
```

Exemplo:

```
2026-05-01 - Salvy.pdf
```

### Estrutura de pastas de saída

```
<NFSE_OUTPUT_BASE_DIR>/
  2026/
    07 - Julho/
      35 - NF - ... .pdf
      35 - NF - ... .xml
```

### Estrutura de pastas de entrada

```
<NFSE_OUTPUT_ENTRADA_DIR>/
  2026/
    07-Julho/
      2026-07-01 - Salvy.pdf
      2026-07-01 - Salvy.xml
```

## Requisitos

- Python 3.10+
- Um certificado digital **A1** (`.pfx`) válido, cadastrado como seu no sistema do NFS-e Nacional
- O CNPJ (ou CPF) da empresa/pessoa que emite as notas

## Instalação

```bash
git clone https://github.com/<seu-usuario>/nfse-nacional-cli.git
cd nfse-nacional-cli
python -m pip install -r requirements.txt
```

## Configuração

Copie `.env.example` para `.env` e preencha:

```bash
cp .env.example .env
```

```dotenv
NFSE_CERT_PATH=C:\caminho\para\seu\certificado.pfx
NFSE_CERT_PASSWORD=sua_senha_aqui
NFSE_CNPJ_PRESTADOR=00000000000000
NFSE_OUTPUT_BASE_DIR=C:\caminho\para\Notas Fiscais
NFSE_OUTPUT_ENTRADA_DIR=C:\caminho\para\Notas Fiscais Entrada
```

`NFSE_OUTPUT_ENTRADA_DIR` é opcional — se não for definida, o script baixa só as notas de saída (receita), como antes.

**Nunca commite o `.env` nem o `.pfx`** — o `.gitignore` já os exclui por padrão, mas confira antes de publicar um fork ou variação.

## Uso

```bash
python nfse_download.py --mes 7 --ano 2026
```

Opções:

| Flag            | Descrição                                                              |
|-----------------|--------------------------------------------------------------------------|
| `--mes`         | Mês (1–12), obrigatório                                                  |
| `--ano`         | Ano (ex: 2026), obrigatório                                               |
| `--debug`       | Salva as respostas cruas da API em `./debug/` para inspeção              |
| `--reset-cache` | Ignora o cache local e varre o feed de NSU inteiro desde o início        |

Na primeira execução, o script varre todo o histórico de notas disponível no feed — pode demorar alguns minutos, dependendo de quantas notas você já emitiu. Nas execuções seguintes, só busca o que é novo desde a última vez.

## Cache local

O script mantém dois artefatos locais (já no `.gitignore`, nunca devem ser commitados):

- `nsu_cache.json` — metadados de cada documento já visto (chave de acesso, data, número, cliente, CNPJ do prestador) e o cursor de onde continuar a próxima varredura.
- `xml_store/` — cópia bruta do XML de cada documento já visto, para nunca precisar rebuscar no feed (que é sequencial e não permite "voltar").

Se algo parecer inconsistente, rode com `--reset-cache` para reconstruir do zero.

## Limitações conhecidas

- A API aplica *rate limiting* (HTTP 429) agressivo; o script já faz retry com backoff exponencial, mas o processo pode ficar mais lento em contas com muitas notas.
- Certificados A3 (token/cartão) não são suportados — a API exige um par chave privada/certificado que possa ser carregado em memória, o que só é possível com A1.
- O nome do cliente/tomador vem exatamente como está cadastrado na nota (incluindo eventuais faltas de acentuação na fonte oficial).

## Segurança

Este script guarda a chave privada do seu certificado em arquivos temporários no disco pelo tempo de execução, com permissão restrita (`600`), e nunca a envia a nenhum servidor além do próprio ADN (`adn.nfse.gov.br`). Ainda assim, trate seu `.pfx` e sua senha com o mesmo cuidado que trataria uma chave de acesso a conta bancária — **quem tiver os dois pode emitir notas fiscais em seu nome**.

## Contribuindo

Veja [CONTRIBUTING.md](CONTRIBUTING.md).

## Licença

[MIT](LICENSE.md)
