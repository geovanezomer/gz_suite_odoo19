# -*- coding: utf-8 -*-
"""
Cliente HTTP para a API Focus NFe v2.
Documentação: https://doc.focusnfe.com.br/reference/introducao

Autenticação: HTTP Basic (token como usuário, senha vazia).
NFS-e é processada de forma assíncrona: emissão retorna status
"processando_autorizacao" e requer consulta posterior.
"""
import json
import time
import logging

from urllib.parse import urlsplit

import requests

from odoo import _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

API_TIMEOUT = 30

# Timeout POR OPERAÇÃO, não um valor único.
#
# A doc da Focus diz que a pré-validação do POST é síncrona — 30s é
# razoável para ela. Mas a CONSULTA roda em cron a cada 5 minutos: se
# travar 30s por nota, um lote de pendentes segura o worker. E o
# DOWNLOAD de PDF/XML pode legitimamente passar de 30s em nota grande.
TIMEOUTS = {
    "GET": 15,      # consulta e listagem: falhar rápido, o cron repete
    "POST": 30,     # emissão: a pré-validação é síncrona
    "DELETE": 30,   # cancelamento
}

# Quantas vezes uma requisição IDEMPOTENTE é tentada. Ver `_request`
# para por que isto não vale para POST.
TENTATIVAS_GET = 3

# Download de PDF/XML: mais generoso que a consulta.
TIMEOUT_DOWNLOAD = 60
#: Teto de um download (PDF/XML de NFS-e tem dezenas de KB). Acima disto a resposta não é o
#: documento, e ler tudo na memória do worker é o risco (SEG-6/FOCUS-9).
TETO_DOWNLOAD = 20 * 1024 * 1024
USER_AGENT = "Odoo19-FiscalEmission/1.0"

ENVIRONMENTS = {
    "sandbox": "https://homologacao.focusnfe.com.br/v2",
    "production": "https://api.focusnfe.com.br/v2",
}


class FocusNFeClient:
    """Wrapper da API Focus NFe v2 para NFS-e."""

    def __init__(self, api_token, environment="sandbox", nacional=True):
        if not api_token:
            raise UserError(_("Token da API Focus NFe não configurado."))
        self.api_token = api_token
        self.environment = environment
        self.nacional = nacional
        self.base_url = ENVIRONMENTS.get(environment, ENVIRONMENTS["sandbox"])
        # Endpoint muda conforme o ambiente:
        # /nfsen = NFS-e Nacional (Ambiente Nacional / DPS)
        # /nfse  = NFS-e municipal tradicional
        self.endpoint = "/nfsen" if nacional else "/nfse"

    # ------------------------------------------------------------------
    # Core HTTP
    # ------------------------------------------------------------------

    def _auth(self):
        """Focus NFe usa HTTP Basic: token como user, senha vazia."""
        return (self.api_token, "")

    def _headers(self):
        return {
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        }

    def _request(self, method, path, params=None, payload=None, timeout=None):
        """Chamada HTTP à Focus, com retentativa SELETIVA.

        **Por que só GET é retentado.** Uma instabilidade de dois
        segundos não deveria virar erro na tela do operador — ele
        reemite, e aí nasce documento fiscal duplicado. Mas a solução
        NÃO é retentar tudo: repetir um POST de emissão é exatamente o
        que duplica a nota, porque a primeira tentativa pode ter chegado
        e só a RESPOSTA ter se perdido.

        GET é idempotente por definição: consultar duas vezes devolve o
        mesmo estado. DELETE de cancelamento também não é retentado —
        a Focus pode ter processado o primeiro.

        A espera é curta e fixa (1s, 2s). Backoff exponencial faria
        sentido num processo de fundo; aqui o operador está olhando a
        tela, e três segundos já é o limite do tolerável.
        """
        url = f"{self.base_url}{path}"
        if timeout is None:
            timeout = TIMEOUTS.get(method.upper(), API_TIMEOUT)

        tentativas = TENTATIVAS_GET if method.upper() == "GET" else 1
        ultimo_erro = None

        for tentativa in range(tentativas):
            try:
                resp = requests.request(
                    method=method,
                    url=url,
                    auth=self._auth(),
                    headers=self._headers(),
                    params=params,
                    data=json.dumps(payload) if payload is not None else None,
                    timeout=timeout,
                )
                break
            except requests.exceptions.RequestException as exc:
                ultimo_erro = exc
                if tentativa + 1 < tentativas:
                    _logger.warning(
                        "FocusNFe: %s %s falhou (tentativa %s/%s): %s",
                        method, url, tentativa + 1, tentativas, exc)
                    time.sleep(tentativa + 1)
                    continue
                _logger.exception(
                    "FocusNFe: erro de rede em %s %s", method, url)
                raise UserError(
                    _("Erro de comunicação com Focus NFe: %s") % exc)
        else:  # pragma: no cover - o laço sempre sai por break ou raise
            raise UserError(
                _("Erro de comunicação com Focus NFe: %s") % ultimo_erro)

        # 401 tem mensagem própria porque é o erro MAIS PROVÁVEL na
        # virada para produção — e o genérico ("Focus NFe (401): ...")
        # não diz o que fazer. Três causas, todas de cadastro:
        # token de homologação usado em produção, token de outra
        # empresa, ou empresa sem o ambiente habilitado no painel da
        # Focus (`habilita_nfsen_producao`).
        if resp.status_code == 401:
            _logger.error(
                "FocusNFe: 401 em %s %s — token recusado", method, url)
            raise UserError(_(
                "A Focus NFe recusou o token desta empresa (401).\n\n"
                "Confira, no painel da Focus:\n"
                "• o token é do ambiente certo (produção × homologação);\n"
                "• o token pertence a ESTA empresa (é um por CNPJ);\n"
                "• a empresa tem a NFS-e Nacional habilitada "
                "(habilita_nfsen_producao)."))

        # 404 na consulta = nota não encontrada (retornar sem erro)
        if resp.status_code == 404:
            return {"status": "nao_encontrado", "raw_status": 404}

        # 403 é um erro DIFERENTE de 401, e a diferença é a chave do
        # diagnóstico: o 401 diz que o token foi recusado; o 403 diz que
        # o token foi ACEITO e o que a Focus rejeitou foi o CNPJ que veio
        # no corpo. Credencial boa, emitente errado.
        #
        # Numa base com cinco CNPJs, "CNPJ do emitente não autorizado"
        # sem dizer QUAL CNPJ manda o operador conferir os cinco. A
        # mensagem passa a nomear o que foi enviado, em que ambiente e
        # com que token — o suficiente para achar a linha errada no
        # painel da Focus sem abrir o log.
        if resp.status_code == 403:
            cnpj = ""
            if isinstance(payload, dict):
                cnpj = str(payload.get("cnpj_prestador")
                           or payload.get("cnpj") or "")
            fim_token = (self.api_token or "")[-4:]
            _logger.error(
                "FocusNFe: 403 em %s %s — CNPJ %s não autorizado para o "
                "token ...%s no ambiente %s",
                method, url, cnpj or "(não informado no corpo)",
                fim_token, self.environment)
            raise UserError(_(
                "A Focus NFe aceitou o token, mas recusou o emitente (403).\n\n"
                "Enviado:\n"
                "• CNPJ do prestador: %(cnpj)s\n"
                "• Ambiente: %(ambiente)s\n"
                "• Token terminado em: ...%(token)s\n\n"
                "O token não é da conta toda — é UM POR CNPJ. Reaproveitar "
                "o token da matriz numa filial produz exatamente este "
                "erro.\n\n"
                "Confira, no painel da Focus:\n"
                "• este CNPJ está cadastrado e tem token PRÓPRIO;\n"
                "• o token acima é o dele, e não o de outra empresa;\n"
                "• a NFS-e Nacional está habilitada para ele NESTE "
                "ambiente (habilita_nfsen_producao / _homologacao);\n"
                "• o certificado digital do CNPJ está válido e enviado."
            ) % {
                "cnpj": cnpj or "não informado",
                "ambiente": self.environment,
                "token": fim_token or "????",
            })

        try:
            data = resp.json()
        except ValueError:
            data = {"raw": resp.text}

        if resp.status_code >= 400:
            erros = data.get("erros") if isinstance(data, dict) else None
            if erros and isinstance(erros, list):
                msg = "; ".join(
                    e.get("mensagem", str(e)) for e in erros
                )
            else:
                msg = data.get("mensagem") or resp.text

            # "Referência já utilizada" NÃO é erro — é a deduplicação
            # da Focus funcionando. Acontece num cenário concreto: o
            # envio anterior foi (timeout na resposta), o Odoo fez
            # rollback, e a retentativa chega com a mesma ref que a
            # Focus já conhece. Estourar aqui transformaria a proteção
            # em beco: a fatura ficaria eternamente incapaz de emitir,
            # com uma nota órfã do outro lado.
            #
            # Devolve-se um status próprio e quem emite decide (o
            # `gz_emitir_nota` consulta a ref e adota a nota existente).
            # A detecção é por código E por texto porque a Focus varia o
            # formato entre NFS-e municipal e nacional — e um falso
            # negativo aqui só recoloca o erro antigo, não cria risco.
            codigos = {
                str(e.get("codigo", "")).lower()
                for e in (erros or []) if isinstance(e, dict)
            }
            codigos.add(str(data.get("codigo", "")).lower()
                        if isinstance(data, dict) else "")
            texto = (msg or "").lower()
            ja_utilizada = (
                "referencia_ja_utilizada" in codigos
                or "requisicao_ja_processada" in codigos
                or ("refer" in texto and (
                    "utilizada" in texto or "já existe" in texto
                    or "ja existe" in texto or "em processamento" in texto))
            )
            if ja_utilizada:
                _logger.warning(
                    "FocusNFe: ref já conhecida pela API (%s %s) — "
                    "tratando como emissão anterior a adotar: %s",
                    method, url, msg)
                return {"status": "ref_ja_utilizada",
                        "raw_status": resp.status_code,
                        "mensagem": msg}
            _logger.error(
                "FocusNFe API erro [%s] %s %s -> %s",
                resp.status_code, method, url, msg,
            )
            raise UserError(_("Focus NFe (%s): %s") % (resp.status_code, msg))

        return data

    def _e_pdf(self, conteudo):
        """O que veio é PDF de verdade?

        Verifica a assinatura nos bytes: PDF começa com ``%PDF-`` e
        termina com ``%%EOF``.

        Sem isto, resposta HTTP 200 com página de erro em HTML era gravada
        como DANFSe — e o defeito só aparecia quando alguém tentava abrir
        o anexo, dias depois. Técnica trazida do l10n_br_nfse_focus da OCA.

        A verificação do fim é tolerante a espaço em branco final, que
        alguns geradores acrescentam.
        """
        if not conteudo or len(conteudo) < 32:
            return False
        return (conteudo.startswith(b"%PDF-")
                and conteudo.rstrip().endswith(b"%%EOF"))

    def _e_xml(self, conteudo):
        """O que veio é XML de verdade?

        Mesmo raciocínio da verificação de PDF, e aqui o risco é maior: o
        XML é o documento que precisa ser guardado cinco anos. Gravar uma
        página de erro no lugar dele só apareceria numa fiscalização.

        Verificação deliberadamente frouxa — começa com "<" depois de
        aparar espaço. Validar contra o schema exigiria conhecer o padrão
        do município, que varia; o que se quer aqui é separar XML de
        página HTML de erro, e para isso basta.
        """
        if not conteudo or len(conteudo) < 32:
            return False
        inicio = conteudo.lstrip()[:200].lower()
        if not inicio.startswith(b"<"):
            return False
        # Página de erro costuma abrir com <!doctype html> ou <html>.
        return not (inicio.startswith(b"<!doctype html")
                    or inicio.startswith(b"<html"))

    def _credencial_para(self, url):
        """A credencial da Focus vai para esta URL? Só HTTPS e só para o MESMO host da API.

        A regra antiga — ``url.startswith(self.base_url) or "focusnfe.com.br" in url`` — mandava
        o token para ``https://evil.example/x?focusnfe.com.br`` e para
        ``https://focusnfe.com.br.evil.example`` (SEG-6): a URL do DANFSe vem da resposta da
        API, e um valor adulterado bastava para vazar o token. O DANFSe vem de URL assinada do
        S3, que não leva credencial (a Amazon responde 400 com Authorization)."""
        alvo, base = urlsplit(url or ""), urlsplit(self.base_url)
        return (alvo.scheme == "https" and bool(alvo.hostname)
                and alvo.hostname.lower() == (base.hostname or "").lower())

    def _download(self, url):
        """Baixa arquivo (PDF/XML) da URL fornecida pela API.

        A credencial só vai para o host da própria API, por HTTPS (`_credencial_para`). A
        leitura é em blocos, com teto (`TETO_DOWNLOAD`): resposta maior que isso é recusada.
        """
        try:
            with requests.get(
                url,
                auth=self._auth() if self._credencial_para(url) else None,
                # Download tem timeout PRÓPRIO e maior: PDF de nota com
                # muitos itens leva mais que a pré-validação de um POST,
                # e falhar aqui significa anexo faltando num documento
                # que precisa ser guardado cinco anos.
                timeout=TIMEOUT_DOWNLOAD,
                allow_redirects=True,
                stream=True,
            ) as resp:
                resp.raise_for_status()
                partes, total = [], 0
                for bloco in resp.iter_content(chunk_size=64 * 1024):
                    total += len(bloco or b"")
                    if total > TETO_DOWNLOAD:
                        raise UserError(_(
                            "O arquivo da Focus NFe passou de %s MB e foi recusado.")
                            % (TETO_DOWNLOAD // (1024 * 1024)))
                    partes.append(bloco)
                return b"".join(partes)
        except requests.exceptions.RequestException as exc:
            _logger.exception("FocusNFe: erro ao baixar %s", url)
            raise UserError(_("Erro ao baixar arquivo da Focus NFe: %s") % exc)

    # ------------------------------------------------------------------
    # NFS-e
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Gatilhos (webhooks) — cadastrados pela API, não pelo painel
    # ------------------------------------------------------------------

    def listar_gatilhos(self):
        """Gatilhos cadastrados para este token (GET /hooks).

        GET: pode ser repetido pela retentativa. Lista vazia quando a
        Focus responde sem lista (ex.: nenhum cadastrado)."""
        res = self._request("GET", "/hooks")
        return [g for g in res if isinstance(g, dict)] \
            if isinstance(res, list) else []

    def criar_gatilho(self, cnpj, evento, url):
        """Cadastra um gatilho (POST /hooks). POST NÃO é retentado:
        repetir poderia duplicar o gatilho do lado da Focus."""
        return self._request("POST", "/hooks", payload={
            "cnpj": cnpj, "event": evento, "url": url})

    def excluir_gatilho(self, gatilho_id):
        return self._request("DELETE", "/hooks/%s" % gatilho_id)

    def emit_nfse(self, ref, payload):
        """
        Emite NFS-e (nacional via /nfsen ou municipal via /nfse).

        :param ref: referência única (ex: "odoo-INV2025-00001")
        :param payload: dict com campos da NFS-e
        :returns: dict com status "processando_autorizacao" ou erro
        """
        return self._request("POST", self.endpoint, params={"ref": ref}, payload=payload)

    def consult_nfse(self, ref):
        """
        Consulta status de NFS-e.

        :returns: dict com status (processando_autorizacao | autorizado |
                  erro_autorizacao | cancelado) e dados como numero,
                  url_danfse, caminho_xml_nota_fiscal.
        """
        return self._request("GET", f"{self.endpoint}/{ref}")

    def cancel_nfse(self, ref, justificativa=None):
        """
        Cancela NFS-e autorizada.

        :param justificativa: motivo do cancelamento (obrigatório em
                              alguns municípios).
        :returns: dict com status "cancelado"
        """
        payload = {}
        if justificativa:
            payload["justificativa"] = justificativa
        return self._request("DELETE", f"{self.endpoint}/{ref}", payload=payload or None)

    def download_pdf(self, url_danfse, url_alternativa=None):
        """Baixa o DANFSe, tentando mais de uma fonte.

        A Focus devolve o PDF em ``url_danfse``, mas o formato varia entre
        municípios — em alguns a URL utilizável vem em ``url``. Tentar a
        segunda quando a primeira falha ou devolve algo que não é PDF cobre
        essa variação sem custo.

        Devolve ``None`` quando nenhuma fonte serve, em vez de levantar: o
        chamador tem o DANFSe gerado pelo Odoo como alternativa, e travar a
        emissão porque o PDF da prefeitura não veio seria desproporcional
        — a nota já está autorizada nesse ponto.
        """
        for url in (url_danfse, url_alternativa):
            if not url:
                continue
            try:
                conteudo = self._download(url)
            except UserError as exc:
                _logger.info(
                    "FocusNFe: PDF indisponível em %s (%s)", url, exc)
                continue
            if self._e_pdf(conteudo):
                return conteudo
            _logger.info(
                "FocusNFe: %s devolveu %s bytes que não são PDF — "
                "provavelmente página de erro.", url, len(conteudo or b""))
        return None

    def download_xml(self, caminho_xml):
        """Baixa o XML da NFS-e.

        Devolve ``None`` quando o conteúdo não parece XML — ver
        ``_e_xml``. É o documento de guarda obrigatória, e gravar página
        de erro no lugar dele só seria descoberto numa fiscalização.
        """
        if not caminho_xml:
            return None
        # O caminho devolvido pela API é relativo à RAIZ do host, não à
        # base da API. Concatenar com self.base_url produz
        # ".../v2/arquivos/..." e a Focus responde 404 — o correto é
        # ".../arquivos/...".
        if caminho_xml.startswith("http"):
            url = caminho_xml
        else:
            raiz = self.base_url.rsplit("/v2", 1)[0]
            url = f"{raiz}{caminho_xml}"
        conteudo = self._download(url)
        if not self._e_xml(conteudo):
            _logger.info(
                "FocusNFe: %s devolveu %s bytes que não são XML — "
                "provavelmente página de erro.", url, len(conteudo or b""))
            return None
        return conteudo

    # ------------------------------------------------------------------
    # Documentos recebidos (NF-e emitidas CONTRA o CNPJ)
    #
    # Diferente da emissão, aqui a Focus é apenas um intermediário do que
    # a Receita disponibiliza. Duas consequências importantes:
    #
    # 1. Sem manifestação, a API entrega apenas um RESUMO da nota — sem
    #    itens e sem o bloco <cobr> das duplicatas. O XML completo só fica
    #    disponível depois de registrada a ciência.
    # 2. Cada documento tem um campo "versao" único e crescente por CNPJ,
    #    que serve de cursor: guarda-se um número por empresa e consulta-se
    #    apenas o que for maior. Se a nota depois receber carta de correção
    #    ou for cancelada, a versão sobe e ela reaparece na consulta.
    # ------------------------------------------------------------------

    def _request_com_cabecalhos(self, method, path, params=None, timeout=None):
        """Como _request, mas devolve (dados, cabeçalhos).

        A listagem de recebidas pagina por cabeçalho HTTP (X-Total-Count e
        X-Max-Version), e o _request original descarta a resposta crua.
        """
        url = f"{self.base_url}{path}"
        try:
            resp = requests.request(
                method=method,
                url=url,
                auth=self._auth(),
                headers=self._headers(),
                params=params,
                timeout=timeout or API_TIMEOUT,
            )
        except requests.exceptions.RequestException as exc:
            _logger.exception("FocusNFe: erro de rede em %s %s", method, url)
            raise UserError(_("Erro de comunicação com Focus NFe: %s") % exc)

        try:
            data = resp.json()
        except ValueError:
            data = {"raw": resp.text}

        if resp.status_code >= 400:
            msg = data.get("mensagem") if isinstance(data, dict) else None
            raise UserError(
                _("Focus NFe (%s): %s") % (resp.status_code, msg or resp.text)
            )
        return data, resp.headers

    def listar_nfes_recebidas(self, cnpj, versao=None, pendente=None,
                              pendente_ciencia=None):
        """Lista NF-es emitidas contra o CNPJ.

        :param cnpj: CNPJ da empresa recebedora (só dígitos).
        :param versao: traz apenas documentos com versão MAIOR que esta.
        :param pendente: 1 para listar só as sem manifestação final.
        :param pendente_ciencia: 1 para listar só as sem ciência registrada.
        :returns: (lista, total, versao_maxima)

        A API devolve no máximo 100 registros por chamada. Use a
        versao_maxima devolvida como cursor da chamada seguinte.
        """
        params = {"cnpj": cnpj}
        if versao:
            params["versao"] = versao
        if pendente:
            params["pendente"] = 1
        if pendente_ciencia:
            params["pendente_ciencia"] = 1

        dados, cabecalhos = self._request_com_cabecalhos(
            "GET", "/nfes_recebidas", params=params
        )
        if not isinstance(dados, list):
            dados = []

        def _inteiro(valor):
            try:
                return int(valor)
            except (TypeError, ValueError):
                return 0

        # X-Max-Version vem VAZIO quando não há registros — daí o cuidado.
        return (dados,
                _inteiro(cabecalhos.get("X-Total-Count")),
                _inteiro(cabecalhos.get("X-Max-Version")))

    def baixar_xml_nfe_recebida(self, chave):
        """XML completo da NF-e recebida.

        Só está disponível depois de manifestada a ciência; antes disso a
        Receita fornece apenas o resumo.
        """
        return self._download(f"{self.base_url}/nfes_recebidas/{chave}.xml")

    def baixar_danfe_recebida(self, chave):
        """DANFE em PDF da NF-e recebida."""
        return self._download(f"{self.base_url}/nfes_recebidas/{chave}.pdf")

    # ------------------------------------------------------------------
    # NFS-e Nacional recebidas (serviços tomados)
    #
    # Endpoint separado do de NF-e: /nfsens_recebidas, não
    # /nfes_recebidas. São documentos diferentes — modelo 55 é mercadoria,
    # competência estadual; NFS-e é serviço, competência municipal.
    #
    # Só traz notas de municípios que aderiram ao Ambiente Nacional. Para
    # os demais, cada prefeitura tem seu padrão e a Focus não unifica.
    #
    # Não há manifestação do destinatário: é instituto do modelo 55, e o
    # XML completo vem direto.
    # ------------------------------------------------------------------
    def listar_nfse_recebidas(self, versao_minima=0, limite=200, cnpj=None):
        """Lista as NFS-e emitidas contra o CNPJ.

        Mesmo cursor ``versao`` das NF-e, e o formato do retorno foi
        conferido contra a resposta real da API — o que evitou tratar
        ``valor_total`` como número quando ele vem como string.

        **O `cnpj` é opcional e deveria ser passado sempre.** A irmã
        ``listar_nfes_recebidas`` o exige; esta nasceu sem, apostando que
        a Focus inferiria a empresa pelo token. A aposta é razoável — o
        token é por CNPJ — mas não está documentada, e o custo de estar
        errado é alto: numa conta com vários CNPJs, a resposta viria
        vazia ou, pior, com notas de outra empresa.

        Mandar o parâmetro é inofensivo se a API o ignorar, e decisivo
        se ela o respeitar. Assimetria entre duas funções que fazem a
        mesma coisa é sempre sinal de descuido, não de intenção.
        """
        parametros = {}
        if versao_minima:
            parametros["versao"] = versao_minima
        if limite:
            parametros["limite"] = limite
        if cnpj:
            parametros["cnpj"] = cnpj
        resposta = self._request(
            "GET", "/nfsens_recebidas", params=parametros or None)
        if isinstance(resposta, dict):
            # Algumas rotas devolvem envelope; a de listagem devolve lista
            # crua, mas tratar os dois evita quebrar se mudar.
            return resposta.get("nfsens") or resposta.get("dados") or []
        return resposta or []

    def consultar_nfse_recebida(self, chave):
        """Detalhe completo da NFS-e, em JSON.

        Traz o que a listagem não tem: descrição do serviço, ISS,
        retenções federais discriminadas (IRRF, CSLL, PIS, COFINS) e o
        ``codigo_opcao_simples_nacional`` do prestador — que é o dado que
        decide se há retenção a fazer.
        """
        return self._request(
            "GET", "/nfsens_recebidas/%s.json" % chave)

    def baixar_xml_nfse_recebida(self, chave):
        """XML da NFS-e recebida."""
        conteudo = self._download(
            f"{self.base_url}/nfsens_recebidas/{chave}.xml")
        if not self._e_xml(conteudo):
            _logger.info(
                "FocusNFe: XML da NFS-e %s não é XML válido (%s bytes).",
                chave, len(conteudo or b""))
            return None
        return conteudo

    def baixar_danfse_recebida(self, chave):
        """DANFSe em PDF.

        O endpoint REDIRECIONA para onde o arquivo está salvo. ``requests``
        segue redirecionamento por padrão; se um dia não seguir, a URL vem
        no cabeçalho ``Location``.
        """
        conteudo = self._download(
            f"{self.base_url}/nfsens_recebidas/{chave}.pdf")
        if not self._e_pdf(conteudo):
            _logger.info(
                "FocusNFe: DANFSe da chave %s não é PDF válido.", chave)
            return None
        return conteudo

    def manifestar_nfe(self, chave, tipo, justificativa=None):
        """Registra manifestação do destinatário na Receita.

        ATENÇÃO: é declaração com efeito jurídico, não uma marcação
        interna. "ciencia" é inócua e serve para liberar o XML completo;
        as demais afirmam algo à Receita sobre a operação.

        :param tipo: ciencia | confirmacao | desconhecimento |
                     nao_realizada
        :param justificativa: obrigatória para nao_realizada.
        """
        tipos = ("ciencia", "confirmacao", "desconhecimento", "nao_realizada")
        if tipo not in tipos:
            raise UserError(
                _("Tipo de manifestação inválido: %s. Use um de: %s")
                % (tipo, ", ".join(tipos))
            )
        if tipo == "nao_realizada" and not justificativa:
            raise UserError(
                _("A manifestação 'operação não realizada' exige justificativa.")
            )
        payload = {"tipo": tipo}
        if justificativa:
            payload["justificativa"] = justificativa
        return self._request("POST", f"/nfes_recebidas/{chave}/manifesto",
                             payload=payload)
