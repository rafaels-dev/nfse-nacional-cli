#!/usr/bin/env python3
"""
Baixa PDF (DANFSe) e XML das NFS-e emitidas em um mês/ano, a partir da API
nacional do NFS-e (ADN - Ambiente de Dados Nacional), usando autenticação
mTLS com certificado digital A1 (.pfx).

Uso:
    python nfse_download.py --mes 6 --ano 2026
    python nfse_download.py --mes 6 --ano 2026 --debug

Configuração via .env (veja .env.example):
    NFSE_CERT_PATH          caminho do certificado .pfx
    NFSE_CERT_PASSWORD      senha do certificado
    NFSE_CNPJ_PRESTADOR     CNPJ da própria empresa (só dígitos)
    NFSE_OUTPUT_BASE_DIR    pasta base onde salvar as notas de saída (receita)
    NFSE_OUTPUT_ENTRADA_DIR pasta base onde salvar as notas de entrada (despesa) — opcional;
                            se ausente, notas de entrada não são baixadas

Como funciona:
    O feed /DFe/{NSU} da ADN devolve, em lotes, todos os documentos emitidos
    a partir de um NSU (número sequencial), já incluindo o XML completo
    (compactado em gzip + base64) em cada item. O feed é sequencial e cada
    documento só aparece uma vez, então guardamos localmente (nsu_cache.json
    + pasta xml_store/) tudo que já foi visto, para não perder histórico e
    não precisar rebaixar o mesmo período repetidas vezes.
"""

import argparse
import base64
import gzip
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

import requests
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    pkcs12,
)
from dotenv import load_dotenv
from lxml import etree

ADN_BASE = "https://adn.nfse.gov.br/contribuintes"

MESES_PT = {
    1: "01 - Janeiro", 2: "02 - Fevereiro", 3: "03 - Março", 4: "04 - Abril",
    5: "05 - Maio", 6: "06 - Junho", 7: "07 - Julho", 8: "08 - Agosto",
    9: "09 - Setembro", 10: "10 - Outubro", 11: "11 - Novembro", 12: "12 - Dezembro",
}

CACHE_PATH = Path(__file__).parent / "nsu_cache.json"
XML_STORE_DIR = Path(__file__).parent / "xml_store"

DATE_TAGS = ["dhProc", "dhProcessamento", "dCompet", "dhEmi", "dEmi"]
NUMERO_TAGS = ["nNFSe"]
# Caminhos específicos (não apenas nome da tag) para não confundir emitente com tomador.
CNPJ_PRESTADOR_XPATH = './/*[local-name()="emit"]/*[local-name()="CNPJ"]'
NOME_TOMADOR_XPATH = './/*[local-name()="toma"]/*[local-name()="xNome"]'
# Lado tomador (usado para notas ONDE A EMPRESA É QUEM RECEBE, ou seja, despesas).
CNPJ_TOMADOR_XPATH = './/*[local-name()="toma"]/*[local-name()="CNPJ"]'
NOME_PRESTADOR_XPATH = './/*[local-name()="emit"]/*[local-name()="xNome"]'


def log(msg):
    print(msg, flush=True)


def carregar_ambiente():
    load_dotenv()
    cert_path = os.environ.get("NFSE_CERT_PATH")
    cert_password = os.environ.get("NFSE_CERT_PASSWORD")
    output_base = os.environ.get("NFSE_OUTPUT_BASE_DIR")
    output_entrada = os.environ.get("NFSE_OUTPUT_ENTRADA_DIR")  # opcional
    cnpj_prestador = os.environ.get("NFSE_CNPJ_PRESTADOR")
    faltando = [
        nome for nome, val in [
            ("NFSE_CERT_PATH", cert_path),
            ("NFSE_CERT_PASSWORD", cert_password),
            ("NFSE_OUTPUT_BASE_DIR", output_base),
            ("NFSE_CNPJ_PRESTADOR", cnpj_prestador),
        ] if not val
    ]
    if faltando:
        log(f"Erro: defina no .env as variáveis: {', '.join(faltando)}")
        sys.exit(1)
    if not Path(cert_path).is_file():
        log(f"Erro: certificado não encontrado em: {cert_path}")
        sys.exit(1)
    cnpj_prestador = re.sub(r"\D", "", cnpj_prestador)
    return cert_path, cert_password, output_base, output_entrada, cnpj_prestador


def criar_sessao_mtls(cert_path, cert_password):
    with open(cert_path, "rb") as f:
        pfx_bytes = f.read()
    private_key, cert, _ = pkcs12.load_key_and_certificates(
        pfx_bytes, cert_password.encode()
    )
    pem_key = private_key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    pem_cert = cert.public_bytes(Encoding.PEM)

    tmp_dir = Path(tempfile.mkdtemp(prefix="nfse_mtls_"))
    cert_file = tmp_dir / "cert.pem"
    key_file = tmp_dir / "key.pem"
    cert_file.write_bytes(pem_cert)
    key_file.write_bytes(pem_key)
    os.chmod(cert_file, 0o600)
    os.chmod(key_file, 0o600)

    session = requests.Session()
    session.cert = (str(cert_file), str(key_file))
    return session


def requisicao_com_retry(session, method, url, max_tentativas=8, **kwargs):
    espera = 2
    for tentativa in range(1, max_tentativas + 1):
        try:
            resp = session.request(method, url, timeout=60, **kwargs)
        except requests.exceptions.RequestException as exc:
            if tentativa == max_tentativas:
                raise
            log(f"    (erro de conexão ({exc.__class__.__name__}) - aguardando {espera}s antes de tentar novamente...)")
            time.sleep(espera)
            espera = min(espera * 2, 60)
            continue
        if resp.status_code not in (429, 502, 503, 504):
            return resp
        if tentativa == max_tentativas:
            return resp
        log(f"    (HTTP {resp.status_code} - aguardando {espera}s antes de tentar novamente...)")
        time.sleep(espera)
        espera = min(espera * 2, 60)
    return resp


def carregar_cache():
    if CACHE_PATH.is_file():
        return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    return {"proximo_nsu": 0, "documentos": {}}


def salvar_cache(cache):
    CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def obter_texto_xpath(root, nomes_tags):
    for tag in nomes_tags:
        for el in root.xpath(f'.//*[local-name()="{tag}"]'):
            if el.text and el.text.strip():
                return el.text.strip()
    return None


def obter_texto_xpath_expr(root, xpath_expr):
    elems = root.xpath(xpath_expr)
    for el in elems:
        if el.text and el.text.strip():
            return el.text.strip()
    return None


def extrair_metadados_xml(xml_bytes):
    try:
        root = etree.fromstring(xml_bytes)
    except etree.XMLSyntaxError:
        return {"data": None, "numero": None, "tomador": None, "cnpj_prestador": None}
    return {
        "data": obter_texto_xpath(root, DATE_TAGS),
        "numero": obter_texto_xpath(root, NUMERO_TAGS),
        "tomador": obter_texto_xpath_expr(root, NOME_TOMADOR_XPATH),
        "cnpj_prestador": obter_texto_xpath_expr(root, CNPJ_PRESTADOR_XPATH),
        "prestador": obter_texto_xpath_expr(root, NOME_PRESTADOR_XPATH),
        "cnpj_tomador": obter_texto_xpath_expr(root, CNPJ_TOMADOR_XPATH),
    }


def buscar_documentos_novos(session, cache, debug):
    """Varre o feed /DFe/{NSU} a partir do cursor salvo em cache, até não haver mais novidade.
    O XML de cada documento já vem embutido (gzip+base64) no próprio item, então
    salvamos localmente em xml_store/ sem precisar de chamadas extras."""
    XML_STORE_DIR.mkdir(exist_ok=True)
    cursor = cache["proximo_nsu"]
    tentativas_vazias = 0
    limite_tentativas_vazias = 5

    while tentativas_vazias < limite_tentativas_vazias:
        url = f"{ADN_BASE}/DFe/{cursor}"
        resp = requisicao_com_retry(session, "GET", url, headers={"Accept": "application/json"})
        if resp.status_code != 200:
            log(f"Aviso: /DFe/{cursor} retornou HTTP {resp.status_code}: {resp.text[:300]}")
            break
        try:
            payload = resp.json()
        except ValueError:
            log(f"Aviso: resposta de /DFe/{cursor} não é JSON válido.")
            break

        if debug:
            debug_dir = Path(__file__).parent / "debug"
            debug_dir.mkdir(exist_ok=True)
            (debug_dir / f"dfe_{cursor}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        lista = payload.get("LoteDFe") or []

        novos = 0
        maior_nsu_visto = cursor
        for item in lista:
            nsu_item = item.get("NSU")
            if isinstance(nsu_item, int):
                maior_nsu_visto = max(maior_nsu_visto, nsu_item)

            if str(item.get("TipoDocumento", "")).upper() != "NFSE":
                continue
            if item.get("TipoEvento"):
                continue  # eventos (cancelamento etc.) não são a nota em si

            chave = item.get("ChaveAcesso")
            arquivo_xml_b64 = item.get("ArquivoXml")
            if not chave or chave in cache["documentos"] or not arquivo_xml_b64:
                continue

            xml_bytes = gzip.decompress(base64.b64decode(arquivo_xml_b64))
            (XML_STORE_DIR / f"{chave}.xml").write_bytes(xml_bytes)

            metadados = extrair_metadados_xml(xml_bytes)
            cache["documentos"][chave] = {"nsu": nsu_item, **metadados}
            novos += 1

        cursor = maior_nsu_visto + 1
        cache["proximo_nsu"] = cursor

        if novos == 0:
            tentativas_vazias += 1
        else:
            tentativas_vazias = 0
            log(f"  ... {novos} documento(s) novo(s) encontrado(s) (cursor NSU agora em {cursor})")

        salvar_cache(cache)


def baixar_pdf(session, chave):
    url = f"https://adn.nfse.gov.br/danfse/{chave}"
    resp = requisicao_com_retry(session, "GET", url, headers={"Accept": "application/pdf"})
    if resp.status_code != 200:
        log(f"  Aviso: falha ao baixar DANFSe da NFS-e {chave}: HTTP {resp.status_code}")
        return None
    return resp.content


def sanitizar_nome_arquivo(nome):
    return re.sub(r'[<>:"/\\|?*]', "_", nome).strip()


def data_pertence_ao_periodo(data_texto, mes, ano):
    if not data_texto:
        return False
    m = re.match(r"(\d{4})-(\d{2})", data_texto)
    if not m:
        return False
    ano_doc, mes_doc = int(m.group(1)), int(m.group(2))
    return ano_doc == ano and mes_doc == mes


def extrair_data_iso(data_texto):
    """Extrai só a parte YYYY-MM-DD de um campo de data/data-hora do XML."""
    if not data_texto:
        return None
    m = re.match(r"(\d{4}-\d{2}-\d{2})", data_texto)
    return m.group(1) if m else None


def processar_notas_entrada(session, cache, output_entrada, cnpj_empresa, mes, ano):
    """Salva as notas em que a empresa é TOMADORA (despesa/nota de fornecedor).
    Segue a convenção de pasta/nome já usada manualmente (ex.: OneDrive):
      <output_entrada>/<ano>/<NN-Mes>/<data ISO> - <fornecedor>.pdf
    Diferente da pasta de saída (que usa "NN - Mes" com espaços), aqui usamos
    "NN-Mes" sem espaços, para bater com a estrutura de pastas já existente."""
    pasta_mes_nome = MESES_PT[mes].replace(" - ", "-")
    pasta_mes = Path(output_entrada) / str(ano) / pasta_mes_nome
    pasta_mes.mkdir(parents=True, exist_ok=True)

    log(f"Verificando quais notas de ENTRADA pertencem a {mes:02d}/{ano}...")
    baixadas = 0
    for chave, info in cache["documentos"].items():
        if info.get("cnpj_tomador") != cnpj_empresa:
            continue
        if info.get("cnpj_prestador") == cnpj_empresa:
            continue  # nota emitida pela própria empresa para si mesma (não deveria ocorrer)
        if not data_pertence_ao_periodo(info.get("data"), mes, ano):
            continue

        data_iso = extrair_data_iso(info.get("data")) or "SEMDATA"
        fornecedor = sanitizar_nome_arquivo(info.get("prestador") or "FORNECEDOR_DESCONHECIDO")
        nome_base = f"{data_iso} - {fornecedor}"

        xml_path = pasta_mes / f"{nome_base}.xml"
        pdf_path = pasta_mes / f"{nome_base}.pdf"

        if not xml_path.is_file():
            origem_xml = XML_STORE_DIR / f"{chave}.xml"
            if origem_xml.is_file():
                xml_path.write_bytes(origem_xml.read_bytes())
                log(f"  XML salvo: {xml_path.name}")

        if not pdf_path.is_file():
            pdf_bytes = baixar_pdf(session, chave)
            if pdf_bytes:
                pdf_path.write_bytes(pdf_bytes)
                log(f"  PDF salvo: {pdf_path.name}")

        baixadas += 1

    return baixadas


def main():
    parser = argparse.ArgumentParser(description="Baixa NFS-e (PDF + XML) de um mês/ano.")
    parser.add_argument("--mes", type=int, required=True, choices=range(1, 13), metavar="1-12")
    parser.add_argument("--ano", type=int, required=True)
    parser.add_argument("--debug", action="store_true", help="Salva respostas cruas da API em ./debug para inspeção.")
    parser.add_argument("--reset-cache", action="store_true", help="Ignora o cache e varre o feed de NSU desde o início.")
    args = parser.parse_args()

    cert_path, cert_password, output_base, output_entrada, cnpj_prestador = carregar_ambiente()

    log("Autenticando com certificado A1 (mTLS)...")
    session = criar_sessao_mtls(cert_path, cert_password)

    cache = {"proximo_nsu": 0, "documentos": {}} if args.reset_cache else carregar_cache()

    log("Buscando novos documentos no feed da ADN (isso pode demorar na primeira execução)...")
    buscar_documentos_novos(session, cache, args.debug)

    pasta_mes = Path(output_base) / str(args.ano) / MESES_PT[args.mes]
    pasta_mes.mkdir(parents=True, exist_ok=True)

    log(f"Verificando quais notas pertencem a {args.mes:02d}/{args.ano}...")
    baixadas = 0
    for chave, info in cache["documentos"].items():
        if info.get("cnpj_prestador") != cnpj_prestador:
            continue
        if not data_pertence_ao_periodo(info.get("data"), args.mes, args.ano):
            continue

        numero = info.get("numero") or "SEMNUMERO"
        tomador = sanitizar_nome_arquivo(info.get("tomador") or "CLIENTE_DESCONHECIDO")
        nome_base = f"{numero} - NF - {tomador} - {chave}"

        xml_path = pasta_mes / f"{nome_base}.xml"
        pdf_path = pasta_mes / f"{nome_base}.pdf"

        if not xml_path.is_file():
            origem_xml = XML_STORE_DIR / f"{chave}.xml"
            if origem_xml.is_file():
                xml_path.write_bytes(origem_xml.read_bytes())
                log(f"  XML salvo: {xml_path.name}")

        if not pdf_path.is_file():
            pdf_bytes = baixar_pdf(session, chave)
            if pdf_bytes:
                pdf_path.write_bytes(pdf_bytes)
                log(f"  PDF salvo: {pdf_path.name}")

        baixadas += 1

    log(f"Concluído. {baixadas} nota(s) de saída (receita) processada(s) para {args.mes:02d}/{args.ano}.")
    log(f"Pasta: {pasta_mes}")

    if output_entrada:
        baixadas_entrada = processar_notas_entrada(session, cache, output_entrada, cnpj_prestador, args.mes, args.ano)
        log(f"Concluído. {baixadas_entrada} nota(s) de entrada (despesa) processada(s) para {args.mes:02d}/{args.ano}.")
    else:
        log("NFSE_OUTPUT_ENTRADA_DIR não configurado — pulando notas de entrada (despesa).")


if __name__ == "__main__":
    main()
