# -*- coding: utf-8 -*-
"""Carimbo do tempo do selo, com o FreeTSA como primeira opção (20/11/2026).

Pedido do dono: "vamos implementar o FREETSA e configurar o módulo, para que na aba certificado
digital da empresa, ele fique como primeira opcao".

**O que o carimbo prova.** O selo PAdES (`ResCompanyCertificado._gz_selar`) diz QUEM selou e que o
PDF não mudou; a data dele é a do relógio do nosso servidor. O carimbo do tempo (RFC 3161) é um
terceiro dizendo "este documento já existia neste instante". Ele também é o que permite, no futuro,
mostrar o selo como válido depois que o e-CNPJ A1 vencer (a validação de longo prazo, LTV, ainda
não está aqui — é o item 7 de `claude/gz_sign_licoes_signudoc_20nov2026.md`).

**Por que o FreeTSA** (pesquisa de 20/11/2026, conferida com um carimbo real):
* gratuito, sem cadastro, uso comercial permitido ("Timestamps issued by FreeTSA may be used for
  commercial purposes"); grava só o IP de quem pede (contra abuso), não guarda o hash carimbado;
* `https://freetsa.org/tsr`, RFC 3161; certificado da TSA em ECC P-384, válido até 02/02/2040,
  emitido pela raiz própria "Free TSA Root CA" (2016–2041) — SHA-256 dos arquivos publicados:
  tsa.crt 8bfb0305…3467, cacert.pem 2151b611…4438 (os mesmos que o servidor devolve);
* limites: 1 pedido por segundo por IP; sem garantia de disponibilidade ("best-effort", sem SLA).

Daí o desenho:
* **Nunca segura a assinatura.** Se o servidor não responder, o documento sai selado SEM o carimbo
  e uma nota no pedido diz por quê — como já era com o endereço livre de antes.
* **Ritmo** de no mínimo 1,1 s entre pedidos ao mesmo servidor (a política do FreeTSA) e **uma
  segunda tentativa** 1,2 s depois da primeira falha (cobre o "1 por segundo" estourado por outro
  processo do Odoo e a falha passageira).
* **Disjuntor:** duas falhas seguidas e o servidor fica sem ser chamado por 10 minutos — sem ele,
  com o FreeTSA fora do ar, cada assinatura esperaria dois prazos de resposta.
* **Não é ICP-Brasil.** A raiz do FreeTSA não está na cadeia ICP-Brasil; o Adobe e o validar.iti
  podem mostrar o carimbo como "não confiável / validade desconhecida" até a raiz ser marcada como
  confiável. O selo da empresa continua sendo o e-CNPJ ICP-Brasil. "Outro servidor" aceita uma ACT
  ICP-Brasil paga, se um dia for preciso.
* **Em teste automatizado, nenhum servidor é chamado.** O Odoo bloqueia `requests` externo nos
  testes, mas o pyHanko novo usa `aiohttp`, que o bloqueio não alcança: os testes injetam um
  carimbador local (`_gz_tsa_carimbador`).
"""
import datetime
import hashlib
import io
import logging
import secrets
import threading
import time
from urllib.parse import urlsplit

import requests

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.modules import module as odoo_module

from .gz_sign_request import GzSignRequest

_logger = logging.getLogger(__name__)

FREETSA_URL = "https://freetsa.org/tsr"
#: Nome mostrado nas notas e na tela, por serviço.
TSA_NOMES = {"freetsa": "FreeTSA (freetsa.org)"}
#: Prazo de resposta de cada pedido (s). O FreeTSA respondeu em 0,6 s nos testes de 20/11/2026.
TSA_TIMEOUT_S = 8
#: Intervalo mínimo entre pedidos ao mesmo servidor (s): a política do FreeTSA é 1 por segundo.
TSA_INTERVALO_S = 1.1
#: Espera antes da segunda tentativa (s).
TSA_ESPERA_REPETIR_S = 1.2
#: Disjuntor: falhas seguidas que abrem, e por quanto tempo fica aberto (s).
TSA_FALHAS_ABREM = 2
TSA_DISJUNTOR_S = 600

# Estado por processo do Odoo (cada worker tem o seu). Basta: o volume é de dezenas de documentos
# por dia, e o ritmo entre processos é coberto pela segunda tentativa.
_trava = threading.Lock()
_ultimo_pedido = {}       # endereço -> time.monotonic() do último pedido
_falhas = {}              # endereço -> (falhas seguidas, time.monotonic() da última)


def _gz_tsa_zerar_estado():
    """Para os testes: ritmo e disjuntor do zero."""
    with _trava:
        _ultimo_pedido.clear()
        _falhas.clear()


def _gz_tsa_esperar_vez(endereco):
    """Respeita o intervalo mínimo entre pedidos ao mesmo servidor (dorme o que faltar)."""
    with _trava:
        agora = time.monotonic()
        falta = _ultimo_pedido.get(endereco, 0) + TSA_INTERVALO_S - agora
        if falta > 0:
            time.sleep(falta)
        _ultimo_pedido[endereco] = time.monotonic()


def _gz_tsa_registrar(endereco, funcionou):
    with _trava:
        if funcionou:
            _falhas.pop(endereco, None)
        else:
            seguidas = _falhas.get(endereco, (0, 0))[0] + 1
            _falhas[endereco] = (seguidas, time.monotonic())


def _gz_tsa_disjuntor_aberto(endereco):
    with _trava:
        seguidas, quando = _falhas.get(endereco, (0, 0))
        return seguidas >= TSA_FALHAS_ABREM and time.monotonic() - quando < TSA_DISJUNTOR_S


def _gz_tsa_nome_do_certificado(nome):
    """"Free TSA (www.freetsa.org)" a partir do nome (asn1crypto `Name`) do certificado da TSA."""
    dados = nome.native if nome is not None else {}
    organizacao = dados.get("organization_name") or ""
    comum = dados.get("common_name") or ""
    if organizacao and comum and organizacao != comum:
        return "%s (%s)" % (organizacao, comum)
    return organizacao or comum or ""


def gz_sign_tsa_certificado_do_token(signed_data):
    """O certificado (asn1crypto) que assinou o carimbo: o do `sid` do signatário; senão o 1º."""
    certificados = [c.chosen for c in (signed_data["certificates"] or [])
                    if c.name == "certificate"]
    sid = signed_data["signer_infos"][0]["sid"]
    if sid.name == "issuer_and_serial_number":
        emissor, serie = sid.chosen["issuer"], sid.chosen["serial_number"].native
        for cert in certificados:
            if cert.issuer == emissor and cert.serial_number == serie:
                return cert
    return certificados[0] if certificados else None


def gz_sign_tsa_conferir_resposta(conteudo, digest, nonce):
    """Confere a resposta RFC 3161 de um pedido nosso: `{"momento", "tsa", "valido_ate"}`.

    Confere o que um carimbo precisa para valer: o servidor concedeu; o carimbo é do NOSSO pedido
    (o mesmo hash e o mesmo número único); o conteúdo assinado é o que diz; e a assinatura do
    servidor confere com o certificado que veio junto. Não confere a cadeia até uma raiz confiável
    (o FreeTSA tem raiz própria — ver o cabeçalho). Levanta `ValueError` com o motivo legível."""
    from asn1crypto import cms, core, tsp
    from cryptography import x509
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

    class RespostaTsa(core.Sequence):
        # O `tsp.TimeStampResp` do asn1crypto exige o carimbo, mas a RFC 3161 (2.4.2) o deixa
        # OPCIONAL: a recusa vem só com a situação, e virava "não é um carimbo do tempo".
        _fields = [("status", tsp.PKIStatusInfo),
                   ("time_stamp_token", cms.ContentInfo, {"optional": True})]

    try:
        resposta = RespostaTsa.load(conteudo)
        situacao = resposta["status"]["status"].native
    except Exception as erro:  # noqa: BLE001 — qualquer lixo que não seja RFC 3161
        raise ValueError(_("a resposta não é um carimbo do tempo (RFC 3161)")) from erro
    if situacao not in ("granted", "granted_with_mods"):
        textos = resposta["status"]["status_string"].native or []
        raise ValueError(_("o servidor recusou o pedido (%s)") % (
            "; ".join(textos) if textos else situacao))
    if not resposta["time_stamp_token"]:
        raise ValueError(_("o servidor não mandou o carimbo"))
    dados_assinados = resposta["time_stamp_token"]["content"]
    encapsulado = dados_assinados["encap_content_info"]
    if encapsulado["content_type"].native != "tst_info":
        raise ValueError(_("a resposta não traz as informações do carimbo"))
    info = encapsulado["content"].parsed
    if info["message_imprint"]["hashed_message"].native != digest:
        raise ValueError(_("o carimbo devolvido é de outro documento"))
    if info["nonce"].native != nonce:
        raise ValueError(_("o carimbo devolvido é de outro pedido (número único diferente)"))
    assinante = dados_assinados["signer_infos"][0]
    algoritmo = assinante["digest_algorithm"]["algorithm"].native
    resumos = {"sha256": hashes.SHA256(), "sha384": hashes.SHA384(), "sha512": hashes.SHA512()}
    if algoritmo not in resumos:
        raise ValueError(_("algoritmo do carimbo não aceito (%s)") % algoritmo)
    atributos = {a["type"].native: a["values"][0].native
                 for a in (assinante["signed_attrs"] or [])}
    if atributos.get("message_digest") != hashlib.new(
            algoritmo, encapsulado["content"].contents).digest():
        raise ValueError(_("o conteúdo do carimbo não confere com a assinatura dele"))
    certificado = gz_sign_tsa_certificado_do_token(dados_assinados)
    if certificado is None:
        raise ValueError(_("o servidor não mandou o próprio certificado"))
    chave = x509.load_der_x509_certificate(certificado.dump()).public_key()
    # A assinatura do CMS é sobre os atributos assinados codificados como SET (tag 0x31), não
    # como o [0] IMPLICIT em que viajam (RFC 5652, 5.4).
    assinado = assinante["signed_attrs"].dump()
    assinado = b"\x31" + assinado[1:]
    try:
        if isinstance(chave, ec.EllipticCurvePublicKey):
            chave.verify(assinante["signature"].native, assinado, ec.ECDSA(resumos[algoritmo]))
        elif isinstance(chave, rsa.RSAPublicKey):
            chave.verify(assinante["signature"].native, assinado, padding.PKCS1v15(),
                         resumos[algoritmo])
        else:
            raise ValueError(_("tipo de chave do servidor não aceito"))
    except InvalidSignature as erro:
        raise ValueError(_("a assinatura do carimbo não confere com o certificado do "
                           "servidor")) from erro
    return {
        "momento": _gz_utc_sem_fuso(info["gen_time"].native),
        "tsa": _gz_tsa_nome_do_certificado(certificado.subject),
        "valido_ate": _gz_utc_sem_fuso(
            certificado["tbs_certificate"]["validity"]["not_after"].native),
    }


def _gz_utc_sem_fuso(momento):
    """Instante com fuso (asn1crypto) → UTC sem fuso e sem fração de segundo, como todo `Datetime`
    do Odoo (o FreeTSA já responde em segundos; outra TSA pode mandar a fração)."""
    return momento.astimezone(datetime.timezone.utc).replace(tzinfo=None, microsecond=0)


def gz_sign_carimbo_do_pdf(pdf):
    """`(instante UTC sem fuso, nome da TSA)` do carimbo do tempo da ÚLTIMA assinatura do PDF, ou
    `(False, "")` sem carimbo. Só leitura: nunca levanta (o documento já está assinado)."""
    try:
        from pyhanko.pdf_utils.reader import PdfFileReader
        assinaturas = PdfFileReader(io.BytesIO(pdf)).embedded_signatures
        if not assinaturas:
            return False, ""
        atributos = assinaturas[-1].signer_info["unsigned_attrs"]
        for atributo in (atributos or []):
            if atributo["type"].native != "signature_time_stamp_token":
                continue
            token = atributo["values"][0]["content"]
            info = token["encap_content_info"]["content"].parsed
            certificado = gz_sign_tsa_certificado_do_token(token)
            nome = _gz_tsa_nome_do_certificado(certificado.subject) if certificado else ""
            return _gz_utc_sem_fuso(info["gen_time"].native), nome
    except Exception:  # noqa: BLE001 — leitura de informação; o PDF assinado já vale
        _logger.warning("GZ Sign: não consegui ler o carimbo do tempo do PDF selado.",
                        exc_info=True)
    return False, ""


class ResCompanyCarimbo(models.Model):
    _inherit = "res.company"

    gz_tsa_servico = fields.Selection([
        ("freetsa", "FreeTSA — gratuito (recomendado)"),
        ("outro", "Outro servidor (endereço abaixo)"),
        ("nenhum", "Sem carimbo do tempo"),
    ], string="Carimbo do tempo", default="freetsa", required=True,
        help="Quem atesta a data do selo. FreeTSA: gratuito, sem cadastro, sem garantia de "
             "disponibilidade — se não responder, o documento sai selado sem o carimbo, com uma "
             "nota no pedido. \"Outro servidor\": qualquer autoridade de carimbo do tempo "
             "RFC 3161 (por exemplo, uma ACT ICP-Brasil contratada).")
    gz_tsa_url = fields.Char(
        string="Endereço do servidor",
        help="Só para \"Outro servidor\": o endereço RFC 3161 (https://…) da autoridade de "
             "carimbo do tempo.")
    gz_tsa_mensagem = fields.Char(
        string="Último teste", readonly=True, copy=False,
        help="Resultado do último \"Testar carimbo do tempo\".")

    @api.constrains("gz_tsa_servico", "gz_tsa_url")
    def _gz_tsa_conferir_endereco(self):
        for empresa in self:
            if empresa.gz_tsa_servico != "outro":
                continue
            partes = urlsplit((empresa.gz_tsa_url or "").strip())
            if partes.scheme not in ("http", "https") or not partes.hostname:
                raise ValidationError(_(
                    "%s: em \"Outro servidor\", informe o endereço completo da autoridade de "
                    "carimbo do tempo (http:// ou https://).") % empresa.name)

    def _gz_tsa_endereco(self):
        """O endereço RFC 3161 a usar, ou "" (sem carimbo)."""
        self.ensure_one()
        empresa = self.sudo()
        if empresa.gz_tsa_servico == "freetsa":
            return FREETSA_URL
        if empresa.gz_tsa_servico == "outro":
            return (empresa.gz_tsa_url or "").strip()
        return ""

    def _gz_tsa_nome(self):
        self.ensure_one()
        empresa = self.sudo()
        return TSA_NOMES.get(empresa.gz_tsa_servico) or \
            urlsplit(empresa._gz_tsa_endereco()).hostname or ""

    @api.model
    def _gz_tsa_rede_permitida(self):
        """Fora dos testes automatizados (ver o cabeçalho)."""
        return not odoo_module.current_test

    def _gz_tsa_carimbador(self, endereco):
        """O carimbador do pyHanko para o endereço (os testes trocam por um local)."""
        from pyhanko.sign import timestamps
        return timestamps.HTTPTimeStamper(endereco, timeout=TSA_TIMEOUT_S)

    def _gz_tsa_assinar(self, assinar):
        """`(saída, aviso)`: chama `assinar(carimbador)` com o carimbo desta empresa — até duas
        tentativas, com ritmo e disjuntor — e, se não der, `assinar(None)` com o aviso para a nota
        do pedido ("" quando carimbou ou quando a empresa não usa carimbo)."""
        self.ensure_one()
        endereco = self._gz_tsa_endereco()
        if not endereco or not self._gz_tsa_rede_permitida():
            return assinar(None), ""
        nome = self._gz_tsa_nome()
        if _gz_tsa_disjuntor_aberto(endereco):
            return assinar(None), _(
                "Selado sem carimbo do tempo: o servidor %s falhou nos últimos minutos e não foi "
                "chamado de novo agora. O documento está selado e vale; a data é a do nosso "
                "servidor.") % nome
        for tentativa in (1, 2):
            _gz_tsa_esperar_vez(endereco)
            try:
                saida = assinar(self._gz_tsa_carimbador(endereco))
            except Exception:  # noqa: BLE001 — servidor fora, lento ou recusando: sela sem ele
                _logger.warning("GZ Sign: carimbo do tempo de %s falhou (tentativa %s).",
                                endereco, tentativa, exc_info=True)
                _gz_tsa_registrar(endereco, False)
                if tentativa == 1:
                    time.sleep(TSA_ESPERA_REPETIR_S)
                continue
            _gz_tsa_registrar(endereco, True)
            return saida, ""
        return assinar(None), _(
            "Selado sem carimbo do tempo: o servidor %s não respondeu (2 tentativas). O "
            "documento está selado e vale; a data é a do nosso servidor.") % nome

    def action_gz_testar_carimbo(self):
        """Pede um carimbo de teste ao servidor configurado e grava o resultado em "Último teste".

        Mesma régua do "Validar certificado": só o administrador (a aba é dele), conferido antes
        do `sudo`. O pedido é um hash de um texto fixo — nenhum documento sai do servidor."""
        if not self.env.su and not self.env.user.has_group("base.group_system"):
            raise AccessError(_("Só o administrador testa o carimbo do tempo da empresa."))
        self.check_access("write")
        for empresa in self.sudo():
            endereco = empresa._gz_tsa_endereco()
            if not endereco:
                raise UserError(_("%s está sem carimbo do tempo: escolha um servidor antes de "
                                  "testar.") % empresa.name)
            empresa.gz_tsa_mensagem = empresa._gz_tsa_testar(endereco)
        return True

    def _gz_tsa_pedido_de_teste(self):
        """`(hash SHA-256, número único)` do pedido de teste (os testes fixam os dois)."""
        momento = fields.Datetime.to_string(fields.Datetime.now())
        digest = hashlib.sha256(("gz_sign: teste do carimbo do tempo %s" % momento).encode())
        return digest.digest(), int.from_bytes(secrets.token_bytes(8), "big")

    def _gz_tsa_testar(self, endereco):
        from asn1crypto import tsp
        self.ensure_one()
        digest, nonce = self._gz_tsa_pedido_de_teste()
        pedido = tsp.TimeStampReq({
            "version": 1, "nonce": nonce, "cert_req": True,
            "message_imprint": {"hash_algorithm": {"algorithm": "sha256"},
                                "hashed_message": digest}})
        agora = self._gz_sign_data_local(fields.Datetime.now()).strftime("%d/%m/%Y %H:%M")
        _gz_tsa_esperar_vez(endereco)
        try:
            resposta = requests.post(
                endereco, data=pedido.dump(), timeout=TSA_TIMEOUT_S,
                headers={"Content-Type": "application/timestamp-query"})
            resposta.raise_for_status()
            resultado = gz_sign_tsa_conferir_resposta(resposta.content, digest, nonce)
        except (requests.RequestException, ValueError) as erro:
            _gz_tsa_registrar(endereco, False)
            motivo = str(erro) if isinstance(erro, ValueError) else _(
                "o servidor não respondeu (%s)") % type(erro).__name__
            return _("Falhou em %(a)s: %(m)s.") % {"a": agora, "m": motivo}
        _gz_tsa_registrar(endereco, True)
        return _("Funcionou em %(a)s: carimbo de %(t)s com o horário %(h)s (certificado do "
                 "servidor válido até %(v)s).") % {
            "a": agora, "t": resultado["tsa"] or self._gz_tsa_nome(),
            "h": self._gz_sign_data_local(resultado["momento"]).strftime("%d/%m/%Y %H:%M:%S"),
            "v": self._gz_sign_data_local(resultado["valido_ate"]).strftime("%d/%m/%Y")}


class GzSignRequestCarimbo(models.Model):
    _inherit = "gz.sign.request"

    # A verificação pública mostra o carimbo como prova: só o fluxo interno grava (como o selo).
    _GZ_PROVA_FINAL = GzSignRequest._GZ_PROVA_FINAL | {
        "carimbo_tempo_em", "carimbo_tempo_servidor"}

    carimbo_tempo_em = fields.Datetime(
        string="Carimbo do tempo", readonly=True, copy=False,
        help="Instante atestado pela autoridade de carimbo do tempo no selo do PDF final.")
    carimbo_tempo_servidor = fields.Char(
        string="Atestado por", readonly=True, copy=False,
        help="A autoridade de carimbo do tempo, como está no certificado dela.")
