# -*- coding: utf-8 -*-
"""Autoatendimento: a página /adesao e as chamadas dela ao servidor.

Rotas públicas, então desconfiadas:
* o CPF nunca revela se a pessoa é associada — a resposta é a mesma;
* limites por sessão, por CPF e por conexão (quem dispara códigos a esmo
  gasta o teto de WhatsApp da clínica inteira);
* o formulário só abre com o token que a confirmação do código deixou na
  sessão, guardado no banco só como hash;
* páginas com token no endereço (`/adesao/k/`, `/adesao/r/`, `/adesao/documentos/`) saem com
  `Referrer-Policy: no-referrer`: o endereço não vai como `Referer` a ninguém (AD2W, 15/10/2026);
* toda rota que mexe na sessão HTTP grava no banco tudo o que tinha a gravar ANTES de responder
  (`gravar_antes_da_sessao`, FN7 2110b): o Odoo grava a sessão logo depois da resposta e só então
  confirma a transação — uma recusa de concorrência ali repetia a requisição com a sessão já sem a
  chave do pedido ("Esta página não está mais com o seu pedido");
* telas de um pedido mostram a recepção DA UNIDADE DO PEDIDO (`_gz_adesao_recepcao`), nunca o
  WhatsApp de outra (A8). Também a tela do código e toda tela depois que o convênio é escolhido
  (achado 5 da auditoria de 16/10/2026): a recepção da unidade do convênio, e sem número nela,
  nenhum botão. O "Prefiro fazer com ajuda" de 02/10 (`_gz_adesao_link_suporte`, que vale o
  número de qualquer unidade) fica só na primeira tela, quando ainda não há convênio escolhido
  (FM2, 21/10/2026: a página pergunta o convênio, não a cidade).
"""
import base64
import functools
import logging
import time
from datetime import timedelta

from odoo import _, fields, http
from odoo.exceptions import UserError
from odoo.http import content_disposition, request

from odoo.addons.gz_sign.controllers.main import GzSignPortal

from ..models.adesao import celular_do_cadastro, cpf_valido, so_digitos
from ..models.cadastro import CANAL_PAGINA, EMAIL_MAX, EMAIL_RE, TIPOS_DOCUMENTO
from ..models.edicao import ESTADOS_ABERTOS
from ..models.funil_curto import CONTEXTO_REVISAR, ETAPAS_DA_PAGINA

_logger = logging.getLogger(__name__)
SESSAO = "gz_adesao"
#: FM2 (2110a): o segredo da confirmação do celular NESTE navegador (`_gz_autenticar_navegador`):
#: com ele, a assinatura não pede outro código por 30 minutos (condição jurídica 1)
SESSAO_AUT = "gz_adesao_aut"
#: FM2: o pedido que acabou de ser enviado (ou liberado pelo código/link) e espera a assinatura, e o
#: pedido assinado agora que espera as fotos — só neste navegador, por um tempo
SESSAO_ASSINAR = "gz_adesao_assinar"
SESSAO_FOTOS = "gz_adesao_fotos"
FOTOS_SEGUNDOS = 3600
# Limites contra abuso (padrões). Configuráveis em Definições → Contratos → Autoatendimento do
# convênio — site inteiro → Limites contra abuso (ir.config_parameter "gz_adesao.limite_*",
# 02/10/2026; o caminho é o da tela de 15/10/2026).
LIMITE_SESSAO = 8          # CPFs DIFERENTES por navegador, por hora
LIMITE_CPF_HORA = 4        # solicitações por CPF por hora
LIMITE_CPF_DIA = 6         # CÓDIGOS por CPF em 24 h (somando os reenvios)
LIMITE_IP_HORA = 15        # solicitações por conexão por hora
JANELA_SESSAO = 3600       # segundos
#: Páginas com token no endereço: o navegador não manda o endereço como `Referer` (o mesmo das
#: páginas do gz_sign e da página de termos assinados).
SEM_REFERER = ("Referrer-Policy", "no-referrer")
#: obra 0811 (N2b; revisão, Importante 5): a página da cópia que não abre — a MESMA para token
#: inválido, vencido, termo sem o documento e pré-visualização de link (não diz se o link existiu)
COPIA_NEUTRA = ("<!DOCTYPE html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
                "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                "<meta name=\"robots\" content=\"noindex\"><title>Cópia do termo</title></head>"
                "<body><main><h1>Este link não abre a cópia</h1><p>O link da cópia de um termo "
                "vale por 30 dias. Para receber outra cópia, fale com a recepção da sua "
                "unidade.</p></main></body></html>")
COPIA_CABECALHOS = [("Cache-Control", "no-store, max-age=0"), ("Pragma", "no-cache"),
                    ("X-Content-Type-Options", "nosniff"), SEM_REFERER]


def _limite(chave, padrao):
    """O limite configurado (mínimo 1); inválido ou vazio, o padrão."""
    try:
        valor = int(request.env["ir.config_parameter"].sudo().get_param(
            "gz_adesao.limite_" + chave, padrao))
    except (TypeError, ValueError):
        valor = padrao
    return max(valor, 1)


def janela_cpfs(tentados, cpf, agora, limite, janela=JANELA_SESSAO):
    """O limite por navegador (02/10/2026): conta só CPFs DIFERENTES na
    última hora. O MESMO CPF repetido não consome tentativa, e o contador
    zera com o tempo — antes eram 8 cliques para sempre, inclusive repetindo
    o próprio CPF, e a recepção ficava presa no computador do balcão.

    Devolve (permitido, tentados atualizados, minutos até liberar)."""
    vivos = {c: t for c, t in (tentados or {}).items() if agora - t < janela}
    if cpf in vivos or len(vivos) < limite:
        vivos.setdefault(cpf, agora)
        return True, vivos, 0
    mais_antigo = min(vivos.values())
    minutos = max(1, int((janela - (agora - mais_antigo)) // 60) + 1)
    return False, vivos, minutos
MAX_DEPENDENTES = 10


def gravar_antes_da_sessao(rota):
    """FN7 (2110b): a rota manda ao banco TUDO o que gravou antes de responder.

    Conferido em `odoo/http.py` e `odoo/service/model.py` (Odoo 19): a sessão HTTP vai para o disco
    logo depois de a rota responder, ainda DENTRO da tentativa (`_serve_ir_http` →
    `ir.http._post_dispatch` → `Dispatcher.post_dispatch` → `Request._save_session`); só depois o
    `retrying` manda ao banco o que ficou pendente (`env.cr.flush()`) e confirma. Se o PostgreSQL
    recusa nesse último envio ("could not serialize": a rotina da fila gravou a mesma linha), o Odoo
    repete a requisição relendo a sessão do disco (`request._get_session_and_dbname()`) — já sem a
    chave que a primeira tentativa tirou, ou vazia, se o `session_id` foi trocado
    (`should_rotate`) — e a repetição não acha mais o pedido, embora o banco tenha voltado atrás.

    Gravando tudo aqui, a recusa (se vier) vem DENTRO da rota, antes de a sessão ser gravada: a
    repetição relê a sessão intacta e refaz o fato uma vez só; depois daqui não sobra nada a gravar
    (nem repetição). Vale para toda rota que mexe em `request.session` (põe, tira ou troca uma
    chave, ou pede `should_rotate`)."""
    @functools.wraps(rota)
    def rota_que_grava_antes(self, *args, **kwargs):
        resposta = rota(self, *args, **kwargs)
        request.env.cr.flush()
        return resposta
    return rota_que_grava_antes


class GzAdesaoController(http.Controller):

    # ── Página ────────────────────────────────────────────────────────
    @http.route(["/adesao", "/adesao/<string:referencia>"], type="http",
                auth="public", website=True, sitemap=False)
    def pagina(self, referencia=None, **_kw):
        fixo = request.env["res.partner"]._gz_adesao_resolver(referencia) if referencia else None
        if referencia and not fixo:
            raise request.not_found()
        return request.render("gz_clinica_adesao.pagina_adesao",
                              {"gz_convenio_fixo": fixo.gz_adesao_slug or fixo.id if fixo else ""})

    # ── Link pessoal (convite) ────────────────────────────────────────
    @http.route("/adesao/k/<string:token>", type="http", auth="public", website=True,
                sitemap=False)
    @gravar_antes_da_sessao
    def convite(self, token, **_kw):
        """Abre o formulário JÁ IDENTIFICADO. Vencido ou usado: fluxo normal."""
        self._sem_referer()
        # Robô de pré-visualização (AD2W decisão 1; INTA2, 16/10/2026): a prévia do link na Meta
        # (`preview_url`) e os antivírus abrem o convite antes da pessoa. Abrir cria o pedido
        # "identificada", marca `aberto_em` e troca o acesso — tudo isso em nome de quem não
        # tocou no link. O robô vai à página, sem consultar o token e sem efeito nenhum.
        if self._robo():
            return request.redirect("/adesao")
        convite = request.env["gz.clinica.adesao.convite"]._gz_achar(token)
        if not convite:
            return request.redirect("/adesao?convite=invalido")
        adesao, acesso = request.env["gz.clinica.adesao"]._gz_abrir_por_convite(
            convite, website=request.website, ip=self._ip())
        if not acesso:
            # O CPF tem pedido aberto de outro titular (1710c, N4): a situação dele, como para
            # quem digita o CPF — nunca um formulário que o envio recusaria.
            request.session[SESSAO] = {"id": adesao.id, "em_curso": True}
            return request.redirect("/adesao")
        request.session[SESSAO] = {"id": adesao.id, "token": acesso}
        return request.redirect("/adesao")

    # ── Retomada do cadastro (link do lembrete) ───────────────────────
    @http.route("/adesao/r/<int:adesao_id>/<string:token>", type="http", auth="public",
                website=True, sitemap=False)
    @gravar_antes_da_sessao
    def retomar(self, adesao_id, token, **_kw):
        """Volta à MESMA solicitação, no ponto em que a pessoa parou. O link
        é de uso único; vencido ou usado, cai no fluxo normal."""
        self._sem_referer()
        adesao = request.env["gz.clinica.adesao"].sudo().browse(adesao_id).exists()
        # Pedido JÁ ENVIADO (10/10/2026): o mesmo endereço é o link pessoal
        # de acompanhar — vale várias vezes enquanto o pedido existir, e só
        # mostra o pedido; alterar pede o código no celular.
        if adesao and adesao.estado not in ("identificando", "identificada"):
            if not adesao._gz_acompanhar_ok(token):
                return request.redirect("/adesao?convite=invalido")
            request.session[SESSAO] = {"id": adesao.id, "ver": token}
            return request.redirect("/adesao")
        # Robô de pré-visualização (R9, AD2W): a Meta abre o link para montar a prévia da
        # mensagem (`preview_url`), e antivírus de e-mail abrem tudo. A retomada é de USO ÚNICO:
        # o robô gastava o link antes de a pessoa tocar nele. Ele vai à página, sem consumir nada.
        if self._robo():
            return request.redirect("/adesao")
        try:
            if not adesao or adesao.tipo != "cadastro":
                raise UserError(_("Link inválido."))
            acesso = adesao._gz_retomar(token)
        except UserError:
            return request.redirect("/adesao?convite=invalido")
        request.session[SESSAO] = {"id": adesao.id, "token": acesso}
        return request.redirect("/adesao")

    # ── Assinar agora ─────────────────────────────────────────────────
    @http.route("/adesao/assinar", type="http", auth="public", website=True, sitemap=False)
    @gravar_antes_da_sessao
    def assinar(self, **_kw):
        """Da tela final direto para a assinatura, sem ir ao WhatsApp.

        O link de assinatura é gerado NO CLIQUE: o gz_sign guarda um token
        por signatário, e gerar antes invalidaria o que foi pelo WhatsApp."""
        # 30 minutos e UMA vez (auditoria de 28/09/2026): num computador
        # compartilhado, a próxima pessoa no mesmo navegador abriria o
        # termo (com os dados da família) de quem saiu.
        dados = request.session.pop("gz_adesao_assinar", None) or {}
        if float(dados.get("ate") or 0) < time.time():
            return request.redirect("/adesao")
        adesao = request.env["gz.clinica.adesao"].sudo().browse(int(dados.get("id") or 0)).exists()
        # Pedido alterado pode ter mais de um termo: o que espera a assinatura.
        contrato = (adesao._gz_termo_para_assinar() or adesao.contrato_id) if adesao else None
        if not contrato or not contrato.request_id or contrato.request_id.state != "enviado":
            return request.redirect("/adesao")
        assinante = contrato.request_id.signatario_ids.filtered(
            lambda s: s.partner_id == adesao.titular_id and s.funcao != "copia")[:1] \
            or contrato.request_id.signatario_ids.filtered(lambda s: s.funcao != "copia")[:1]
        if not assinante:
            return request.redirect("/adesao")
        return request.redirect("/gz/sign/%s" % assinante.sudo()._gz_gerar_token())

    # ── 0. Cidade e convênio ──────────────────────────────────────────
    @http.route("/adesao/api/opcoes", type="jsonrpc", auth="public", website=True)
    def opcoes(self, pagina=None, convenio=None, **_kw):
        """Os convênios com o autoatendimento (FM2, 21/10/2026: a página pergunta o CONVÊNIO, não
        a cidade) — ou o convênio FIXO desta página, já marcado."""
        # FM2: o pedido assinado agora, esperando as fotos, ou o enviado esperando a assinatura —
        # quem recarregou a página volta à tela em que estava (só neste navegador, por um tempo).
        fotos = self._pedido_da_chave(SESSAO_FOTOS)
        if fotos:
            tela_fotos = fotos._gz_fotos_da_tela()
            if tela_fotos["faltam"] and not fotos.docs_escolha:
                return {"fixo": None, "fotos": tela_fotos, "tela": fotos._gz_tela_final(),
                        "suporte": self._recepcao(fotos)}
        assinar = self._pedido_da_chave(SESSAO_ASSINAR)
        if assinar and assinar._gz_termos_para_assinar_agora():
            return {"fixo": None, "revisar": self._revisar_info(assinar),
                    "suporte": self._recepcao(assinar)}
        # Solicitação já identificada nesta sessão (link pessoal, ou quem
        # recarregou a página): vai direto aos dependentes.
        dados = request.session.get(SESSAO) or {}
        adesao = request.env["gz.clinica.adesao"].sudo().browse(int(dados.get("id") or 0)).exists()
        if adesao and dados.get("token") and adesao._gz_acesso_ok(dados["token"]):
            if adesao.estado == "identificada":
                return {"fixo": None, "sessao": adesao._gz_info_formulario(),
                        "suporte": self._recepcao(adesao)}
            if adesao.estado in ESTADOS_ABERTOS:             # alterando o pedido
                return {"fixo": None, "sessao": adesao._gz_info_edicao(),
                        "suporte": self._recepcao(adesao)}
        if adesao and dados.get("ver") and adesao._gz_acompanhar_ok(dados["ver"]):
            return {"fixo": None, "pedido": adesao._gz_situacao_publica(detalhe=True),
                    "final": so_digitos(adesao._gz_celular_do_pedido())[-4:],
                    "suporte": self._recepcao(adesao)}
        if adesao and dados.get("em_curso") and adesao.estado in ESTADOS_ABERTOS:
            # O convite de um CPF com pedido aberto de outro titular (N4): só a situação. Sem o
            # link pessoal, nada de assinar nem de pedir termo novo por aqui (o pedido pede o
            # código no celular dele, como para quem digita o CPF).
            publico = self._em_curso_publico(adesao)
            publico["pedido"].update(assinar=False, novo_termo=False)
            return {"fixo": None, "pedido": publico["pedido"], "final": publico["final"],
                    "em_curso": True, "suporte": publico["contato"]}
        Partner = request.env["res.partner"]
        fixo = Partner._gz_adesao_resolver(convenio, pagina)
        if fixo:
            unidade = self._unidade_do_convenio(fixo)
            return {"fixo": {"id": fixo.id, "nome": fixo._gz_adesao_nome_publico(),
                             "contato": self._contato_da_unidade(unidade),
                             "cartao": self._cartao(unidade, fixo),
                             # 14/11: o preço por dependente para a landing (data-gz-preco-*)
                             "valor_dependente": fixo.valor_dependente or 0.0,
                             "chamada": fixo.gz_adesao_chamada or ""},
                    "suporte": self._contato_da_unidade(unidade)}
        convenios = []
        for conv in Partner._gz_adesao_convenios():
            # Escolhido o convênio, a tela mostra a recepção da unidade DELE.
            unidade = self._unidade_do_convenio(conv)
            convenios.append({
                "id": conv.id, "nome": conv._gz_adesao_nome_publico(),
                "contato": self._contato_da_unidade(unidade),
                # FM2: o cartão de preço da unidade do convênio (Definições, por unidade)
                "cartao": self._cartao(unidade, conv),
                # 14/11: o preço por dependente para a landing (data-gz-preco-*)
                "valor_dependente": conv.valor_dependente or 0.0,
                "chamada": conv.gz_adesao_chamada or ""})
        # Só a primeira tela, sem convênio ainda, leva o suporte de 02/10.
        return {"fixo": None, "suporte": self._suporte(),
                "convenios": sorted(convenios, key=lambda c: (c["nome"] or "").lower())}

    @http.route("/adesao/api/interesse", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def interesse(self, nome=None, telefone=None, cidade=None, **_kw):
        """Cidade ainda não atendida: guarda o interesse — é a medida de
        demanda para quando a Convsul pensar em expandir."""
        nome, cidade = " ".join((nome or "").split())[:80], " ".join((cidade or "").split())[:80]
        fone = so_digitos(telefone)
        if len(nome) < 3 or len(cidade) < 3 or not 10 <= len(fone) <= 13:
            return {"ok": False, "erro": _("Preencha nome, cidade e WhatsApp com DDD.")}
        enviados = int(request.session.get("gz_adesao_interesse") or 0)
        if enviados >= 3:
            return {"ok": True}
        request.session["gz_adesao_interesse"] = enviados + 1
        request.env["gz.clinica.adesao.interesse"].sudo().create({
            "nome": nome, "telefone": fone, "cidade": cidade,
            "website_id": request.website.id, "ip": self._ip()})
        return {"ok": True}

    # ── Apoio ─────────────────────────────────────────────────────────
    def _ip(self):
        return request.httprequest.remote_addr or ""

    @staticmethod
    def _sem_referer():
        """Toda resposta desta requisição — a página, o redirecionamento — sai com
        `Referrer-Policy: no-referrer` (cabeçalho futuro: o Odoo o põe na resposta devolvida)."""
        request.future_response.headers.set(*SEM_REFERER)

    def _robo(self):
        """Pré-visualização de link (WhatsApp/Meta, e-mail, antivírus): o MESMO critério do
        gz_sign (`GzSignPortal.ROBOS`; HEAD ou sem navegador também contam)."""
        pedido_http = request.httprequest
        if pedido_http.method == "HEAD":
            return True
        agente = pedido_http.headers.get("User-Agent") or ""
        return not agente or bool(GzSignPortal.ROBOS.search(agente))

    @staticmethod
    def _contato_da_unidade(empresa):
        """O WhatsApp (wa.me) da recepção DESTA unidade (`res.company._gz_adesao_recepcao`: o da
        recepção, o de suporte e o telefone dela) — nunca o de outra (A8; achado 5 da auditoria
        de 16/10/2026). Sem número nenhum: False, e a tela fica sem o botão."""
        return empresa.sudo()._gz_adesao_recepcao()["wa_link"] if empresa else False

    @staticmethod
    def _unidade_do_convenio(convenio):
        """A unidade do convênio escolhido: a do pedido que nasce dele (`identificar`)."""
        return convenio.sudo().convenio_company_id or request.website.company_id

    @classmethod
    def _recepcao(cls, adesao):
        """O WhatsApp da recepção DA UNIDADE DO PEDIDO (A8). Sem número nenhum: False."""
        return cls._contato_da_unidade(adesao.sudo()._gz_empresa())

    @staticmethod
    def _cartao(unidade, convenio):
        """O texto do cartão de preço da unidade para o convênio (FM2)."""
        return unidade.sudo()._gz_adesao_cartao(convenio) if unidade else ""

    @staticmethod
    def _agente():
        return (request.httprequest.headers.get("User-Agent") or "")[:255]

    def _pedido_da_chave(self, chave):
        """O pedido aberto que a chave `chave` desta sessão aponta, no prazo dela, ou vazio."""
        dados = request.session.get(chave) or {}
        if not isinstance(dados, dict) or float(dados.get("ate") or 0) < time.time():
            return request.env["gz.clinica.adesao"].sudo().browse()
        try:
            pedido_id = int(dados.get("id") or 0)
        except (TypeError, ValueError):
            pedido_id = 0
        adesao = request.env["gz.clinica.adesao"].sudo().browse(pedido_id).exists()
        if not adesao or adesao.estado not in ESTADOS_ABERTOS:
            return request.env["gz.clinica.adesao"].sudo().browse()
        return adesao

    def _sessao_assinatura_valida(self, adesao):
        """A confirmação do celular feita NESTE navegador vale para assinar este pedido agora?"""
        dados = request.session.get(SESSAO_AUT) or {}
        if not isinstance(dados, dict) or str(dados.get("id")) != str(adesao.id):
            return False
        return adesao._gz_autenticacao_valida(dados.get("s"), self._agente())

    def _autenticar_navegador(self, adesao):
        """O código acabou de ser confirmado neste navegador (FM2): a sessão guarda o segredo."""
        segredo = adesao._gz_autenticar_navegador(self._agente())
        request.session[SESSAO_AUT] = {"id": adesao.id, "s": segredo}
        # M2P-B1 (prévia de segurança da FM2): sessão nova a cada código confirmado — o Odoo troca
        # o `session_id` no fim da requisição (`odoo/http.py`, `should_rotate`), com o mesmo
        # conteúdo; um `session_id` plantado antes do código não herda a confirmação.
        request.session.should_rotate = True

    def _revisar_info(self, adesao):
        info = adesao._gz_resumo_para_assinar(sessao_valida=self._sessao_assinatura_valida(adesao))
        info["recepcao"] = self._recepcao(adesao)
        return info

    def _adesao_da_sessao(self, exigir_token=True):
        dados = request.session.get(SESSAO) or {}
        adesao = request.env["gz.clinica.adesao"].sudo().browse(int(dados.get("id") or 0)).exists()
        if not adesao:
            raise UserError(_("Sua sessão expirou. Comece de novo."))
        if exigir_token and not adesao._gz_acesso_ok(dados.get("token")):
            raise UserError(_("Confirme o código antes de continuar."))
        return adesao

    def _erro(self, erro):
        return {"ok": False, "erro": str(erro.args[0] if erro.args else erro)}

    @staticmethod
    def _com_recepcao(empresa, texto):
        """A frase de um limite com a saída (M4, onda c1): "… ou fale com a recepção: <número da
        unidade>." (sem número nela, só "… ou fale com a recepção.")."""
        numero = empresa.sudo()._gz_adesao_recepcao()["numero"] if empresa else ""
        if numero:
            return _("%(t)s ou fale com a recepção: %(n)s.") % {"t": texto, "n": numero}
        return _("%s ou fale com a recepção.") % texto

    # ── 1. CPF ────────────────────────────────────────────────────────
    @http.route("/adesao/api/identificar", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def identificar(self, cpf=None, convenio_id=None, desde_t1=None, **_kw):
        resposta = self._identificar(cpf, convenio_id)
        # FM2: a medição do funil — a entrada (T1, há `desde_t1` segundos, no máximo 3 h) e o CPF
        # (T2) do pedido que nasceu agora. Sem dado pessoal: só o horário.
        dados = request.session.get(SESSAO) or {}
        if resposta.get("ok") and dados.get("id") and not resposta.get("em_curso"):
            adesao = request.env["gz.clinica.adesao"].sudo().browse(int(dados["id"])).exists()
            if adesao:
                try:
                    segundos = min(max(int(desde_t1 or 0), 0), 3 * 3600)
                except (TypeError, ValueError):
                    segundos = 0
                adesao._gz_funil_marcar("t1", fields.Datetime.now() - timedelta(seconds=segundos))
                adesao._gz_funil_marcar("t2")
        return resposta

    def _identificar(self, cpf, convenio_id):
        cpf = so_digitos(cpf)
        if not cpf_valido(cpf):
            return {"ok": False, "erro": _("CPF inválido. Confira os números.")}
        # O convênio é conferido AQUI, não só na tela: só os com o autoatendimento ligado (FM2:
        # sem filtro de cidade).
        convenio = request.env["res.partner"]._gz_adesao_convenios().filtered(
            lambda c: str(c.id) == str(convenio_id or ""))
        if not convenio:
            return {"ok": False, "erro": _("Escolha o seu convênio.")}
        empresa = self._unidade_do_convenio(convenio)
        # Conhecido o convênio, a recepção da unidade dele — em toda resposta daqui em diante
        # (a tela do código: "Não chegou? Fale com a recepção"). Nunca o suporte de 02/10, que
        # cai no número de outra unidade (achado 5 da auditoria de 16/10/2026).
        contato = self._contato_da_unidade(empresa)
        # Limites contra abuso (M4, onda c1): a equipe LOGADA (balcão, mutirão) não entra nos
        # limites do navegador e da conexão; os do CPF valem para todos (protegem o celular do
        # dono). A conexão conta só pedidos que NÃO confirmaram o código: na clínica, todas as
        # recepções e o Wi-Fi saem pelo mesmo IP, e quem confirmou provou um celular.
        balcao = request.env.user._is_internal()
        if not balcao:
            permitido, tentados, minutos = janela_cpfs(
                request.session.get("gz_adesao_cpfs"), cpf, time.time(),
                _limite("sessao_hora", LIMITE_SESSAO))
            request.session["gz_adesao_cpfs"] = tentados
            if not permitido:
                return {"ok": False, "contato": contato, "erro": self._com_recepcao(empresa, _(
                    "Muitos CPFs diferentes tentados neste aparelho. Tente de novo em %s "
                    "minuto(s)") % minutos)}
        Adesao = request.env["gz.clinica.adesao"].sudo()
        uma_hora = fields.Datetime.now() - timedelta(hours=1)
        if not balcao and Adesao.search_count([
                ("ip", "=", self._ip()), ("create_date", ">=", uma_hora),
                ("estado", "=", "identificando")]) >= _limite("ip_hora", LIMITE_IP_HORA):
            return {"ok": False, "contato": contato, "erro": self._com_recepcao(empresa, _(
                "Muitas tentativas desta conexão na última hora. Tente de novo mais tarde"))}
        # A página REVELA se o CPF tem cadastro (decisão de 02/10/2026, com o
        # link fora do menu e os limites de tentativa): sem associado, ela
        # oferece o cadastro. Nenhum DADO aparece antes do código no celular.
        #
        # Pedido em andamento (10/10/2026): em vez de travar o CPF até a
        # recepção abrir, a página mostra a situação (sem dados pessoais) e
        # oferece alterar o MESMO pedido, com o código no celular confirmado.
        # Sem janela de tempo: pedido parado não deixa entrar um segundo.
        em_curso = Adesao._gz_em_curso(cpf=cpf)
        cadastro_cpf = self._paciente_por_cpf(cpf)
        if em_curso and Adesao._gz_trocas_a_superar(cpf, cadastro_cpf.phone) & em_curso:
            # O pedido aberto foi feito com OUTRO celular, sem a troca confirmada, e o CPF tem
            # cadastro com celular (1710c, C1-4): quem está aqui pode provar o celular do
            # cadastro — segue o caminho normal; confirmado o código, aquele pedido se encerra.
            em_curso = Adesao.browse()
        if em_curso:
            request.session[SESSAO] = {"id": em_curso.id}
            # A recepção da unidade DO PEDIDO (A8); sem número nela, nenhum (nunca o de outra).
            return dict(self._em_curso_publico(em_curso), ok=True, em_curso=True)
        um_dia = fields.Datetime.now() - timedelta(hours=24)
        recentes = Adesao.search([("cpf", "=", cpf), ("create_date", ">=", um_dia)])
        if sum(recentes.mapped("codigo_envios")) >= _limite("cpf_dia", LIMITE_CPF_DIA):
            return {"ok": False, "contato": contato,
                    "erro": _("Muitos códigos enviados para este CPF hoje. Tente amanhã ou fale "
                              "com a recepção.")}
        if len(recentes.filtered(lambda a: a.create_date >= uma_hora)) >= \
                _limite("cpf_hora", LIMITE_CPF_HORA):
            return {"ok": False, "contato": contato,
                    "erro": _("Muitas tentativas com este CPF. Tente de novo em 1 hora ou fale "
                              "com a recepção.")}
        # FP1 (gancho H2): a decisão "cadastro novo ou inclusão" pelo CPF é do modelo
        # (`gz.clinica.adesao._gz_pedido_novo`); a rota fica com os limites, a sessão e a resposta.
        criado = Adesao._gz_pedido_novo(cpf, convenio, empresa, valores={
            "ip": self._ip(), "website_id": request.website.id,
            "pagina": (request.httprequest.headers.get("Referer") or "")[:250]})
        if criado["erro"]:
            return {"ok": False, "contato": contato, "erro": criado["erro"]}
        request.session[SESSAO] = {"id": criado["adesao"].id}
        if criado["encontrado"]:
            return {"ok": True, "encontrado": True, "contato": contato, "final": criado["final"]}
        return {"ok": True, "encontrado": False, "contato": contato, "aviso": criado["aviso"]}

    def _em_curso_publico(self, em_curso):
        """O que a página mostra do pedido em andamento a quem só digitou o CPF (ou abriu um
        convite que não pode abrir o pedido): a situação, sem dado pessoal, a recepção DA unidade
        do pedido e o final do celular dele — menos no pedido feito com troca de celular (1710c,
        C1-4): ali o celular é o de quem fez o pedido, não necessariamente o do dono do CPF."""
        troca = em_curso.sudo().troca_celular
        situacao = em_curso._gz_situacao_publica()
        if troca:
            situacao["alterar"] = False
        return {"contato": self._recepcao(em_curso), "pedido": situacao,
                "final": "" if troca else so_digitos(em_curso._gz_celular_do_pedido())[-4:]}

    def _paciente_por_cpf(self, cpf):
        """O contato ativo com o CPF (FP1: a consulta é do modelo, `_gz_paciente_por_cpf`)."""
        return request.env["gz.clinica.adesao"].sudo()._gz_paciente_por_cpf(cpf)

    def _suporte(self):
        """O WhatsApp do botão "Prefiro fazer com ajuda" (02/10/2026) ANTES de haver unidade: a
        primeira tela (antes do convênio) e a página de link vencido (que não diz de que unidade é o pedido). O do
        site; configurado numa unidade só, vale para todas (`_gz_adesao_link_suporte`). Depois do
        convênio escolhido, nunca este: `_contato_da_unidade`."""
        empresa = request.website.company_id
        return empresa.sudo()._gz_adesao_link_suporte() if empresa else False

    def _vinculo_titular(self, cpf, convenio):
        """O vínculo de titular ativo do CPF no convênio (FP1: do modelo,
        `_gz_vinculo_titular_do_cpf`)."""
        return request.env["gz.clinica.adesao"].sudo()._gz_vinculo_titular_do_cpf(cpf, convenio)

    # ── 2. Código ─────────────────────────────────────────────────────
    @http.route("/adesao/api/codigo", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def codigo(self, codigo=None, **_kw):
        try:
            adesao = self._adesao_da_sessao(exigir_token=False)
            # Quem recomeçou no mesmo celular continua o pedido que já tinha (A5, onda c1).
            adesao, token = adesao._gz_confirmar_codigo(codigo)
        except UserError as erro:
            return self._erro(erro)
        request.session[SESSAO] = {"id": adesao.id, "token": token}
        self._autenticar_navegador(adesao)            # FM2: um código só (30 min, este navegador)
        return dict(adesao._gz_info_formulario(), ok=True)

    @http.route("/adesao/api/reiniciar", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def reiniciar(self, **_kw):
        """"Recomeçar" (02/10/2026): ESTE navegador esquece a solicitação —
        num computador compartilhado, o próximo não cai no cadastro de outra
        pessoa. A solicitação NÃO é cancelada: o dono continua pelo link do
        WhatsApp, no celular. O contador de tentativas fica (apagá-lo seria
        um jeito de burlar o limite)."""
        request.session.pop(SESSAO, None)
        request.session.pop("gz_adesao_assinar", None)
        # FM2: a confirmação do celular e a tela das fotos também saem deste navegador.
        request.session.pop(SESSAO_AUT, None)
        request.session.pop(SESSAO_FOTOS, None)
        return {"ok": True}

    @staticmethod
    def _email_da_tela(email):
        """FW2: o e-mail da tela do celular — obrigatório e no formato (ex.: nome@gmail.com)."""
        email = " ".join(email.split()) if isinstance(email, str) else ""
        if not email:
            raise UserError(_("Informe o seu e-mail (ex.: nome@gmail.com)."))
        if len(email) > EMAIL_MAX or not EMAIL_RE.fullmatch(email):
            raise UserError(_("Confira o e-mail: ele precisa ter o @ e o final (ex.: "
                              "nome@gmail.com)."))
        return email

    @staticmethod
    def _resposta_codigo(adesao, final):
        """O que a tela do código mostra depois de um envio (FW2): o final do celular, o aviso
        conforme o resultado de cada canal e se o celular recebeu (para o texto da tela)."""
        registro = adesao.sudo()
        return {"ok": True, "final": final, "aviso": registro.codigo_aviso or "",
                "situacao": registro.codigo_situacao or "",
                "whatsapp": bool(registro.codigo_whatsapp_ok),
                "email": bool(registro.codigo_email_ok)}

    @http.route("/adesao/api/celular", type="jsonrpc", auth="public", website=True)
    def celular(self, celular=None, email=None, **_kw):
        """Envia o código: ao celular do cadastro ("sim, é o meu") ou ao
        número informado (cadastro novo, ou "não tenho mais esse número").

        FW2 (22/10/2026): a mesma tela pede o celular E o e-mail (os dois obrigatórios); o e-mail
        informado é o do titular (`t_email`, não é pedido de novo nos dados) e o código vai aos
        dois canais (`_gz_enviar_codigo`)."""
        try:
            adesao = self._adesao_da_sessao(exigir_token=False)
            if adesao.estado != "identificando":
                raise UserError(_("Esta solicitação já foi confirmada."))
            Adesao = request.env["gz.clinica.adesao"].sudo()
            registro = adesao.sudo()
            email = self._email_da_tela(email)
            # Obra 0811 (revisão do N2b, Importante 4): o e-mail de alguém da equipe, recusado com
            # a frase neutra — antes de gravar qualquer coisa (o erro não desfaz o que já foi).
            registro._gz_conferir_email_digitado(email)
            # O cadastro que já existia com este CPF (A1) ou o titular da inclusão: o celular
            # DELE é a prova de quem é o dono do CPF.
            cadastro = registro.titular_vinculo_id.paciente_id if registro.tipo == "inclusao" \
                else registro.cadastro_existente_id
            fone = Adesao._gz_celular_valido(celular) if celular else False
            if fone and celular_do_cadastro(cadastro.phone) and \
                    so_digitos(cadastro.phone)[-11:] == fone:
                fone = False                     # digitou o próprio número do cadastro: é o "sim"
            if fone and (registro.tipo == "inclusao" or cadastro):
                # Troca de celular com outro pedido do mesmo CPF em andamento (1710c, C1-4): o
                # envio recusaria ("Já recebemos um pedido deste CPF"); só o celular do cadastro
                # passa por cima daquele pedido.
                aberto = registro._gz_outros_do_cpf(ESTADOS_ABERTOS)[:1]
                if aberto:
                    if celular_do_cadastro(cadastro.phone):
                        raise UserError(_(
                            "Já recebemos um pedido deste CPF (%(p)s), feito com outro celular. "
                            "Para seguir por aqui, use o celular do cadastro (final %(f)s), ou "
                            "fale com a recepção.") % {"p": aberto.name,
                                                       "f": so_digitos(cadastro.phone)[-4:]})
                    raise UserError(_("Já recebemos um pedido deste CPF (%s). Fale com a "
                                      "recepção.") % aberto.name)
            if fone:
                # Obra 0811 (Q3): a regra única do núcleo — celular de alguém da equipe, recusado;
                # de outro contato, segue com o aviso só para a conferência.
                registro._gz_conferir_celular_digitado(fone)
                vals = {"celular_novo_pendente": fone,
                        "troca_celular": registro.tipo == "inclusao" or bool(cadastro)}
                if registro.tipo == "cadastro":
                    # Outro celular não prova o dono do CPF (A1): até a aprovação, o pedido não
                    # usa o cadastro existente — nem no termo.
                    vals["titular_id"] = False
                registro.write(vals)
            elif not celular_do_cadastro(cadastro.phone):
                # Cadastro novo, ou o cadastro sem celular (ou com fixo, A6): o celular é digitado.
                raise UserError(_("Informe o seu celular com DDD."))
            else:
                # "Sim, é o meu" DEPOIS de "não tenho mais esse número"
                # (auditoria de 02/10/2026): o número novo e a marca de
                # troca ficavam valendo, e o código ia para o número errado.
                vals = {"celular_novo_pendente": False, "troca_celular": False}
                if registro.tipo == "cadastro":
                    vals["titular_id"] = cadastro.id      # provado pelo celular dele (A1)
                registro.write(vals)
            registro.write({"t_email": email})
            adesao._gz_enviar_codigo(ip=self._ip())
        except UserError as erro:
            return self._erro(erro)
        return self._resposta_codigo(adesao, so_digitos(adesao._gz_celular_destino())[-4:])

    @http.route("/adesao/api/celular_atualizar", type="jsonrpc", auth="public", website=True)
    def celular_atualizar(self, celular=None, **_kw):
        """Depois de identificado: o celular novo recebe um código antes de
        valer — ele é o canal da assinatura."""
        try:
            adesao = self._adesao_da_sessao()
            fone = request.env["gz.clinica.adesao"].sudo()._gz_celular_valido(celular)
            adesao.sudo()._gz_conferir_celular_digitado(fone)     # obra 0811 (Q3)
            adesao.sudo().write({"celular_novo_pendente": fone})   # o limite de códigos vale
            adesao._gz_enviar_codigo(ip=self._ip())
        except UserError as erro:
            return self._erro(erro)
        return self._resposta_codigo(adesao, fone[-4:])

    @http.route("/adesao/api/celular_confirmar", type="jsonrpc", auth="public", website=True)
    def celular_confirmar(self, codigo=None, **_kw):
        try:
            adesao = self._adesao_da_sessao()
            adesao._gz_confirmar_novo_celular(codigo)
        except UserError as erro:
            return self._erro(erro)
        fone = adesao.celular or ""
        return {"ok": True, "celular": "(%s) %s-%s" % (fone[:2], fone[2:7], fone[7:])}

    @http.route("/adesao/api/titular_parcial", type="jsonrpc", auth="public", website=True)
    def titular_parcial(self, dados=None, **_kw):
        """Salvar a cada "Continuar" (02/10/2026): a retomada volta com os
        dados e na etapa em que a pessoa parou."""
        try:
            adesao = self._adesao_da_sessao()
            adesao._gz_salvar_parcial(dados if isinstance(dados, dict) else {})
        except UserError as erro:
            return self._erro(erro)
        return {"ok": True}

    # ── Documentos pedidos pela equipe (02/10/2026) ───────────────────
    @http.route("/adesao/documentos/<int:adesao_id>/<string:token>", type="http",
                auth="public", website=True, sitemap=False, methods=["GET", "POST"])
    def documentos(self, adesao_id, token, **post):
        """Página simples (formulário comum, funciona em qualquer celular)
        para enviar SÓ os documentos que a equipe pediu.

        Com o link válido, a recepção DA UNIDADE DO PEDIDO (A8). Link vencido ou inválido não
        diz de que unidade é o pedido: só o "Prefiro fazer com ajuda" do site."""
        self._sem_referer()
        Adesao = request.env["gz.clinica.adesao"].sudo()
        adesao = Adesao.browse(adesao_id).exists()
        valido = bool(adesao) and adesao._gz_docs_token_ok(token)
        recepcao = adesao._gz_empresa()._gz_adesao_recepcao() if valido else False
        valores = {"valido": valido, "erro": False, "concluido": False, "pedidos": [],
                   "recepcao": recepcao, "suporte": False if recepcao else self._suporte()}
        if valido and request.httprequest.method == "POST":
            try:
                valores["concluido"] = adesao._gz_receber_documentos(
                    token, self._arquivos_da_pagina(Adesao), post.get("tipo_documento"))
                if not valores["concluido"]:
                    valores["erro"] = _("Recebemos parte dos documentos. Envie o que falta.")
            except UserError as erro:
                valores["erro"] = str(erro.args[0] if erro.args else erro)
            valido = adesao._gz_docs_token_ok(token)
            valores["valido"] = valido
        if adesao and valido:
            pedidos = adesao._gz_docs_pedidos_lista()
            valores["pedidos"] = adesao._gz_itens_da_pagina(pedidos)
            valores["nome"] = (adesao.t_nome or adesao.titular_id.name or "").split(" ")[0]
            valores.update(self._tipos_documento(adesao, post))
        return request.render("gz_clinica_adesao.pagina_documentos", valores)

    @staticmethod
    def _tipos_documento(adesao, post):
        """O seletor do tipo do documento da página (2010c): as opções e a marcada (a que veio no
        envio, senão a do pedido)."""
        escolhido = adesao._gz_tipo_documento_valido(post.get("tipo_documento")) \
            or adesao.tipo_documento or ""
        return {"tipos_documento": [(c, _(r)) for c, r in TIPOS_DOCUMENTO],
                "tipo_documento": escolhido}

    @staticmethod
    def _arquivos_da_pagina(Adesao):
        """As fotos escolhidas no formulário da página de documentos: {campo: base64}."""
        arquivos = {}
        for campo, _rotulo in Adesao.FOTOS:
            arquivo = request.httprequest.files.get(campo)
            if arquivo and arquivo.filename:
                arquivos[campo] = base64.b64encode(arquivo.read()).decode()
        return arquivos

    @http.route("/adesao/documentos/agora/<int:adesao_id>/<string:bilhete>", type="http",
                auth="public", website=True, sitemap=False, methods=["GET", "POST"])
    def documentos_agora(self, adesao_id, bilhete, **post):
        """O botão "Enviar os documentos agora" da tela final: a página de documentos abre pelo
        PRÓPRIO bilhete da tela (`_gz_tela_bilhete_documentos`: 60 min; o envio tem a folga de
        `BILHETE_DOCS_FOLGA_MIN`), e nenhum link de documentos nasce — o clique não ocupa vaga de
        `docs_tokens` nem tira da lista o link que foi pelo WhatsApp (achado 9 da auditoria de
        16/10/2026: cada clique criava um link de 7 dias, e o 11º derrubava o da mensagem). Pede o
        que falta no pedido (o "Ainda falta" da tela). Robô: à página, sem efeito. Bilhete
        inválido, vencido, de outro pedido ou com o pedido encerrado: a página de link vencido."""
        self._sem_referer()
        if self._robo():
            return request.redirect("/adesao")
        Adesao = request.env["gz.clinica.adesao"].sudo()
        adesao = Adesao.browse(adesao_id).exists()
        envio = request.httprequest.method == "POST"
        valido = bool(adesao) and adesao._gz_tela_bilhete_ok(bilhete, envio=envio)
        # `bilhete`: vencido, o caminho é voltar à página do pedido (a tela final gera outro), não
        # pedir link à equipe (INTA4, 16/10/2026, item A.7).
        valores = {"valido": valido, "erro": False, "concluido": False, "pedidos": [],
                   "bilhete": True}
        if valido and envio:
            try:
                valores["concluido"] = adesao._gz_tela_receber_documentos(
                    bilhete, self._arquivos_da_pagina(Adesao), post.get("tipo_documento"))
                if not valores["concluido"]:
                    valores["erro"] = _("Recebemos parte dos documentos. Envie o que falta.")
            except UserError as erro:
                valores["erro"] = str(erro.args[0] if erro.args else erro)
        if valido and not valores["concluido"]:
            pedidos = adesao._gz_tela_documentos_pedidos()
            valores["concluido"] = not pedidos              # nada falta: "Recebemos…"
            valores["pedidos"] = adesao._gz_itens_da_pagina(pedidos)
            valores["nome"] = (adesao.t_nome or adesao.titular_id.name or "").split(" ")[0]
            valores.update(self._tipos_documento(adesao, post))
        recepcao = adesao._gz_empresa()._gz_adesao_recepcao() if valido else False
        valores.update(recepcao=recepcao, suporte=False if recepcao else self._suporte())
        return request.render("gz_clinica_adesao.pagina_documentos", valores)

    @http.route("/adesao/api/titular", type="jsonrpc", auth="public", website=True)
    def titular(self, dados=None, documentos_depois=False, **_kw):
        try:
            adesao = self._adesao_da_sessao()
            adesao._gz_salvar_titular(dados if isinstance(dados, dict) else {},
                                      documentos_depois=bool(documentos_depois),
                                      canal=CANAL_PAGINA)
        except UserError as erro:
            return self._erro(erro)
        return {"ok": True}

    @http.route("/adesao/api/reenviar", type="jsonrpc", auth="public", website=True)
    def reenviar(self, **_kw):
        try:
            adesao = self._adesao_da_sessao(exigir_token=False)
            if adesao.estado != "identificando":
                raise UserError(_("Esta solicitação já foi confirmada."))
            adesao._gz_enviar_codigo(ip=self._ip())
        except UserError as erro:
            return self._erro(erro)
        return self._resposta_codigo(adesao, so_digitos(adesao._gz_celular_destino())[-4:])

    # ── 3. Dependentes ────────────────────────────────────────────────
    @http.route("/adesao/api/enviar", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def enviar(self, dependentes=None, aceite=False, revisar=False, **_kw):
        """Envia o pedido e gera o termo. `revisar` (FM2, funil curto): a declaração e o "Li e
        concordo" ficam para a tela de assinar (T5), que mostra o contrato completo antes; o aceite
        é gravado na assinatura."""
        revisar_agora = bool(revisar)
        try:
            adesao = self._adesao_da_sessao()
            if not aceite and not revisar:
                raise UserError(_("É preciso aceitar os termos para continuar."))
            dependentes = dependentes or []
            # A lista vem da página; outra coisa (número, verdadeiro, texto, dicionário) dava erro
            # 500 no `len()` ou virava "dependentes" letra a letra (FF3, F2-B4 da confirmação de
            # segurança da f2): recusa amigável, como a alteração do pedido já fazia.
            if not isinstance(dependentes, list):
                raise UserError(_("Não foi possível ler a lista de dependentes. Recarregue a "
                                  "página e tente de novo."))
            # No cadastro novo, dependentes são OPCIONAIS (02/10/2026).
            minimo = 0 if adesao.tipo == "cadastro" else 1
            if not minimo <= len(dependentes) <= MAX_DEPENDENTES:
                raise UserError(_("Informe de 1 a %s dependentes.") % MAX_DEPENDENTES)
            if adesao.tipo == "cadastro" and not adesao.t_nome:
                raise UserError(_("Complete os seus dados antes de enviar."))
            # FN4 (N-B1): os dados do titular já salvos passam pela MESMA regra da T3 (e-mail).
            adesao._gz_conferir_titular_salvo()
            # FN1 (2110b): a regra do site para a lista (a mesma da alteração): o CPF de cada
            # dependente é obrigatório, válido, diferente do titular e sem repetir no pedido.
            pessoas = [vals for _dados, vals in adesao._gz_validar_dependentes_do_site(dependentes)]
            # FN5 (2110b): indo para "Revise e assine", a marca `t5` vai antes do "recebido".
            adesao.with_context(**{CONTEXTO_REVISAR: revisar_agora})._gz_incluir(pessoas)
        except UserError as erro:
            return self._erro(erro)
        request.session.pop(SESSAO, None)
        # Para o botão "Assinar agora" da tela final, nesta sessão.
        request.session["gz_adesao_assinar"] = {"id": adesao.id, "ate": time.time() + 1800}
        linhas = adesao.dependente_ids
        titular = adesao.titular_id.sudo()
        # A troca de celular ainda não confirmada (1710c, C1-1) não leva o link de indicação: a
        # página dele diz o nome de quem indica — o do titular, que esta pessoa não provou ser.
        indicar = not adesao.sudo()._gz_troca_a_confirmar()
        if indicar and not titular.gz_referral_codigo:
            titular.action_gz_gerar_codigo()
        base = request.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        revisar = self._revisar_info(adesao)
        if revisar.get("assinar") and revisar_agora:
            adesao._gz_funil_marcar("t5")             # FM2: a página vai para "Revise e assine"
        return {
            "ok": True, "estado": adesao.estado, "cadastro": adesao.tipo == "cadastro",
            "assinar": bool(adesao.contrato_id and adesao.contrato_id.request_id.state == "enviado"),
            "indicacao": "%s/indique/%s" % (base, titular.gz_referral_codigo)
            if indicar and titular.gz_referral_codigo else None,
            "convenio": adesao.convenio_id._gz_adesao_nome_publico() if adesao.convenio_id else "",
            # "Recebidos": aguardam a assinatura e a aprovação da equipe.
            "incluidos": [(l.nome or "").split()[0] for l in linhas
                          if l.situacao in ("aguardando", "incluido")],
            "conferencia": [(l.nome or "").split()[0] for l in linhas if l.situacao == "conferencia"],
            # A tela final, montada no servidor (AD2W): o script só a desenha.
            "tela": adesao._gz_tela_final(),
            # FM2: a tela "Revise e assine" (resumo, contrato e "Assinar como …").
            "revisar": revisar,
        }

    # ── FM2: revisar e assinar com a confirmação da página, fotos depois ─────
    def _pedido_para_assinar(self):
        adesao = self._pedido_da_chave(SESSAO_ASSINAR)
        if not adesao:
            raise UserError(_("Esta página não está mais com o seu pedido. Abra pelo link que "
                              "chegou no seu WhatsApp."))
        return adesao

    @http.route("/adesao/api/revisar", type="jsonrpc", auth="public", website=True)
    def revisar(self, **_kw):
        """A tela "Revise e assine": o resumo do que vai ser assinado e se a confirmação do
        celular deste navegador ainda vale (assina sem outro código)."""
        try:
            adesao = self._pedido_para_assinar()
        except UserError as erro:
            return self._erro(erro)
        adesao._gz_funil_marcar("t5")
        return dict(self._revisar_info(adesao), ok=True)

    @http.route("/adesao/termo", type="http", auth="public", website=True, sitemap=False)
    def termo(self, **_kw):
        """O contrato completo, ANTES de assinar (condição jurídica 2): o PDF do termo que espera
        a assinatura do pedido deste navegador. Fica na trilha do gz_sign ("baixado")."""
        self._sem_referer()
        adesao = self._pedido_da_chave(SESSAO_ASSINAR)
        conteudo, nome = adesao._gz_termo_pdf_para_ler() if adesao else (False, False)
        if not conteudo:
            raise request.not_found()
        termo = adesao._gz_termos_para_assinar_agora()[-1:]
        signatario = adesao._gz_signatario_do_titular(termo) if termo else False
        if signatario:
            termo.sudo().request_id._gz_log(
                "baixado", signatario=signatario, ip=self._ip(),
                notas=_("Contrato completo aberto na página do autoatendimento, antes de assinar"))
        return request.make_response(base64.b64decode(conteudo), headers=[
            ("Content-Type", "application/pdf"),
            ("Content-Disposition", content_disposition(nome, "inline")), SEM_REFERER,
            ("Cache-Control", "no-store")])

    @http.route("/adesao/copia/<string:token>", type="http", auth="public", methods=["GET"],
                sitemap=False)
    def copia(self, token, **_kw):
        """A 2ª via de um termo (obra 0811, N2b; revisão, Importante 5): o documento que prova a
        assinatura — o PDF final ou o termo em papel — pelo link PRÓPRIO da cópia (30 dias a
        partir do envio). `no-store` e `no-referrer`; cada abertura fica registrada. Token
        inválido ou vencido, termo sem o documento, ou pré-visualização de link (robô): a MESMA
        página neutra, sem documento (e o robô sem registro)."""
        copia = request.env["gz.clinica.adesao.copia"].sudo()._gz_por_token(token)
        documento = {}
        if copia and not self._robo():
            documento = copia._gz_abrir(ip=self._ip(), navegador=self._agente())
        if not documento:
            return request.make_response(COPIA_NEUTRA, status=404, headers=[
                ("Content-Type", "text/html; charset=utf-8")] + COPIA_CABECALHOS)
        return request.make_response(base64.b64decode(documento["conteudo"]), headers=[
            ("Content-Type", documento.get("mimetype") or "application/pdf"),
            ("Content-Disposition", content_disposition(documento.get("nome") or "termo.pdf",
                                                        "inline"))] + COPIA_CABECALHOS)

    @http.route("/adesao/api/assinar_sessao", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def assinar_sessao(self, aceite=False, **_kw):
        """O "Assinar como <nome>": com a confirmação do celular feita NESTE navegador há até 30
        minutos, assina sem outro código (a API do gz_sign confere tudo de novo e grava a
        trilha). Sem ela (outro aparelho, link do WhatsApp, janela vencida): {"codigo": True} — a
        página pede o código, uma vez, no celular do pedido."""
        try:
            adesao = self._pedido_para_assinar()
            if not aceite:
                raise UserError(_("Marque \"Li e concordo\" para assinar."))
            if not self._sessao_assinatura_valida(adesao):
                return {"ok": False, "codigo": True,
                        "final": so_digitos(adesao._gz_celular_do_pedido())[-4:]}
            segredo = (request.session.get(SESSAO_AUT) or {}).get("s")
            assinados = adesao._gz_assinar_com_sessao(segredo, self._ip(), self._agente())
            if not assinados:
                raise UserError(_("Esta assinatura já foi registrada."))
        except UserError as erro:
            return self._erro(erro)
        request.session.pop(SESSAO_ASSINAR, None)
        fotos = adesao._gz_fotos_da_tela()
        if fotos["faltam"]:
            request.session[SESSAO_FOTOS] = {"id": adesao.id, "ate": time.time() + FOTOS_SEGUNDOS}
            adesao._gz_funil_marcar("t6")
        return {"ok": True, "assinado": True, "fotos": fotos if fotos["faltam"] else None,
                "tela": adesao._gz_tela_final()}

    @http.route("/adesao/api/assinar_codigo_enviar", type="jsonrpc", auth="public", website=True)
    def assinar_codigo_enviar(self, **_kw):
        """O código para assinar (outro aparelho, link do WhatsApp ou janela vencida): o de ver ou
        alterar o pedido, no celular DO PEDIDO — o mesmo canal."""
        try:
            adesao = self._pedido_para_assinar()
            final = adesao._gz_enviar_codigo_edicao(ip=self._ip())
        except UserError as erro:
            return self._erro(erro)
        return self._resposta_codigo(adesao, final)

    @http.route("/adesao/api/assinar_codigo", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def assinar_codigo(self, codigo=None, **_kw):
        try:
            adesao = self._pedido_para_assinar()
            token = adesao._gz_conferir_codigo_edicao(codigo)
        except UserError as erro:
            return self._erro(erro)
        request.session[SESSAO] = {"id": adesao.id, "token": token}
        self._autenticar_navegador(adesao)
        return dict(self._revisar_info(adesao), ok=True)

    def _pedido_das_fotos(self):
        adesao = self._pedido_da_chave(SESSAO_FOTOS)
        if not adesao:
            raise UserError(_("Esta página não está mais com o seu pedido. Envie os documentos pelo "
                              "link que chega no seu WhatsApp, ou leve à recepção."))
        return adesao

    @http.route("/adesao/api/fotos", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def fotos(self, dados=None, concluir=False, **_kw):
        """As fotos depois da assinatura: cada uma salva na hora; "Enviar agora" (`concluir`)
        avisa a equipe."""
        try:
            adesao = self._pedido_das_fotos()
            faltam = adesao._gz_fotos_receber(dados if isinstance(dados, dict) else {},
                                              concluir=bool(concluir))
        except UserError as erro:
            return self._erro(erro)
        resposta = {"ok": True, "faltam": faltam}
        if concluir:
            request.session.pop(SESSAO_FOTOS, None)
            resposta["tela"] = adesao._gz_tela_final()
        return resposta

    @http.route("/adesao/api/fotos_escolha", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def fotos_escolha(self, escolha=None, **_kw):
        """[Enviar depois] ou [Levo na recepção]."""
        try:
            adesao = self._pedido_das_fotos()
            if escolha not in ("depois", "recepcao"):
                raise UserError(_("Escolha não reconhecida."))
            aviso = adesao._gz_docs_escolher(escolha)
        except UserError as erro:
            return self._erro(erro)
        request.session.pop(SESSAO_FOTOS, None)
        return {"ok": True, "tela": adesao._gz_tela_final(),
                "aviso": aviso if isinstance(aviso, str) else ""}

    @http.route("/adesao/api/etapa", type="jsonrpc", auth="public", website=True)
    def etapa(self, etapa=None, **_kw):
        """A medição do funil: a página avisa a tela em que a pessoa chegou (só as telas, sem
        dado nenhum). Sem pedido nesta sessão, nada."""
        if etapa not in ETAPAS_DA_PAGINA:
            return {"ok": False}
        adesao = None
        for chave in (SESSAO_FOTOS, SESSAO_ASSINAR):
            adesao = self._pedido_da_chave(chave) or None
            if adesao:
                break
        if not adesao:
            dados = request.session.get(SESSAO) or {}
            adesao = request.env["gz.clinica.adesao"].sudo().browse(
                int(dados.get("id") or 0)).exists()
            if not adesao or not adesao._gz_acesso_ok(dados.get("token")):
                return {"ok": False}
        adesao._gz_funil_marcar(etapa)
        return {"ok": True}
