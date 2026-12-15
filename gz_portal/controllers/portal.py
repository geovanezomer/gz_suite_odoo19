# -*- coding: utf-8 -*-
"""Portal do associado — a casca com lateral e as seções.

**Arquitetura, e a decisão que a governa.** Uma tentação real era sair
do framework do portal para ter liberdade visual. Não saímos, e a razão
está documentada no `api_v1.py` do gz_clinica: `auth="user"`, record
rules, CSRF, sessão e recuperação de senha são coisas que o framework
faz e que custariam mais para reescrever do que a liberdade vale.

O que fizemos foi outra coisa: manter tudo isso e trocar **só o corpo
da página**. O `website.layout` continua por baixo — é ele que traz os
assets, o CSRF token e a sessão —, mas com `no_header` e `no_footer`, e
dentro dele a casca própria: lateral, barra superior, conteúdo.

**Cada seção é uma rota**, e não uma aba trocada por JS. URL que muda
com a seção significa que o botão "voltar" funciona, que dá para
mandar o link de "Financeiro" por WhatsApp, e que o Odoo aplica
`auth="user"` em cada uma separadamente — o que é o certo.

**O que é REAL e o que é MOCKUP** está marcado por seção, no contexto
que cada rota devolve (`mockup=True`) e no template, com um selo
visível. Portal que mistura dado real com inventado sem dizer qual é
qual engana quem testa — e, pior, quem usa.

**Reaproveita as rotas de ação do gz_clinica.** Confirmar presença,
reagendar, cancelar, salvar dados, resgatar pontos: tudo isso já existe
em `portal_paciente.py`, com as guardas de propriedade certas
(`_gz_consulta_do_paciente` põe o `sudo()` DEPOIS do domínio). Este
módulo desenha a tela e aponta para elas. Duas implementações do mesmo
ato divergiriam na primeira alteração.
"""
import logging
from datetime import timedelta
from urllib.parse import quote, quote_plus

from odoo import fields, http, _
from odoo.exceptions import AccessError, UserError
from odoo.http import request
from odoo.addons.portal.controllers.portal import CustomerPortal
from odoo.addons.gz_clinica.controllers.portal_paciente import GzClinicaPortal

_logger = logging.getLogger(__name__)


def _gz_rotas_do_home():
    """Os caminhos que o `home` da classe base registra.

    Lido do próprio `CustomerPortal` em vez de escrito à mão: a lista
    pertence ao módulo `portal`, e copiá-la aqui a congelaria na versão
    de hoje. No `_generate_routing_rules` do Odoo o `routes` da classe
    derivada SUBSTITUI o da base — declarar só `/my` fazia `/my/home`
    sumir, e é para lá que o menu do site aponta.
    """
    reserva = ["/my", "/my/home"]
    try:
        base = getattr(CustomerPortal, "home", None)
        rotas = getattr(base, "original_routing", {}).get("routes")
        if not rotas:
            rotas = getattr(base, "routing", {}).get("routes")
        if rotas:
            return list(rotas)
    except Exception:  # noqa: BLE001 — import não pode falhar
        _logger.warning("GZ portal: usando rotas de reserva %s.", reserva)
    return reserva


_GZ_ROTAS_HOME = _gz_rotas_do_home()

#: As seções da lateral, na ordem em que aparecem. `externo` abre em
#: outra aba e não é rota nossa; `grupo` é o rótulo acima.
SECOES = [
    {"chave": "inicio", "rota": "/my", "rotulo": "Início", "icone": "fa-home", "grupo": "Atendimento"},
    {"chave": "consultas", "rota": "/my/consultas", "rotulo": "Consultas", "icone": "fa-calendar"},
    {"chave": "documentos", "rota": "/my/documentos", "rotulo": "Documentos", "icone": "fa-file-text-o"},
    {"chave": "plano", "rota": "/my/plano", "rotulo": "Meu plano", "icone": "fa-id-card-o", "grupo": "Associado"},
    {"chave": "financeiro", "rota": "/my/financeiro", "rotulo": "Financeiro", "icone": "fa-file-text"},
    {"chave": "descontos", "rota": "/my/descontos", "rotulo": "Descontos", "icone": "fa-tag"},
    {"chave": "indicacoes", "rota": "/my/pontos", "rotulo": "Indicações", "icone": "fa-users"},
    {"chave": "suporte", "rota": "/my/suporte", "rotulo": "Suporte", "icone": "fa-life-ring", "grupo": "Ajuda"},
    {"chave": "avaliacao", "rota": None, "rotulo": "Avaliação", "icone": "fa-star-o", "externo": True},
]

_DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
_MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
          "agosto", "setembro", "outubro", "novembro", "dezembro"]


class GzPortalEntrada(http.Controller):
    """A porta de entrada do portal, com nome que a pessoa entende.

    **Por que existe.** `/my` é o caminho do framework, e não significa
    nada para um paciente. `convsul.com.br/painel_clinica` é o que se
    manda no WhatsApp, se imprime na ficha e se fala no telefone.

    **Por que é redirecionamento e não uma segunda implementação.** Todo
    o portal vive em `/my` e nas suas seções. Duplicar aqui criaria duas
    telas para a mesma coisa, que divergem na primeira alteração — e a
    URL bonita passaria a mostrar a versão velha.

    **Por que NÃO mexemos no destino do login.** A tentação era mandar
    todo não-administrador para o portal. Mas "não administrador"
    inclui recepcionista, médico e financeiro — internos que precisam
    do backend para trabalhar. O Odoo já separa por GRUPO, que é o
    critério certo: portal vai para `/my`, interno vai para o backend.

    `_login_redirect` é do módulo `web` e vale para todo mundo que loga,
    inclusive suporte remoto e integrações. Sobrescrevê-lo por uma
    conveniência de portal quebraria de um jeito difícil de diagnosticar:
    alguém não entra, e ninguém liga isso ao módulo da clínica.
    """

    #: Apelidos aceitos. `portal` porque é o que as pessoas tentam
    #: primeiro; `painel_clinica` porque é o que vai nos materiais.
    _ROTAS = ["/painel_clinica", "/portal", "/paciente"]

    @http.route(_ROTAS, type="http", auth="public", website=True, sitemap=False)
    def entrada(self, **kw):
        """Leva ao portal, passando pelo login quando preciso.

        `auth="public"` de propósito: quem chega por um link do WhatsApp
        normalmente não tem sessão, e a rota precisa poder respondê-lo
        para mandá-lo ao login — com `redirect` de volta, para que ele
        caia no portal e não numa página em branco.

        `sitemap=False` porque é apelido, não conteúdo: indexar as três
        URLs criaria páginas duplicadas para o buscador.
        """
        if request.env.user._is_public():
            # `quote` da stdlib, e não `werkzeug.urls.url_quote`: este
            # foi REMOVIDO nas versões recentes do werkzeug, e importá-lo
            # derrubaria o módulo inteiro no carregamento — não só esta
            # rota. Conferido antes de gravar.
            return request.redirect("/web/login?redirect=%s" % quote("/my"))
        return request.redirect("/my")


class GzPortalAssociado(GzClinicaPortal):
    """Herda do controller da clínica para reaproveitar os helpers.

    `_gz_parceiro`, `_gz_dominio_consultas` e `_gz_consulta_do_paciente`
    já resolvem "de quem é o quê" com as guardas certas. Reescrevê-los
    aqui seria duplicar justamente a parte que mais custa acertar.
    """

    # ------------------------------------------------------------------
    # Contexto comum a toda página
    # ------------------------------------------------------------------
    def _gz_contexto(self, secao, **extra):
        """O que a casca precisa, mais o que a seção passar.

        `contadores` alimenta as bolhas da lateral — só onde há ação
        represada. Se toda seção tivesse número, nenhum significaria
        nada.
        """
        parceiro = self._gz_parceiro()
        icp = request.env["ir.config_parameter"].sudo()
        vals = {
            "secao": secao,
            "secoes": SECOES,
            "parceiro": parceiro,
            "unidade": self._gz_unidade_do(parceiro),
            "empresa": request.env.company,
            "contadores": self._gz_contadores(parceiro),
            "url_avaliacao": icp.get_param("gz_portal.url_avaliacao", ""),
            "whatsapp_recepcao": icp.get_param("gz_portal.whatsapp_recepcao", ""),
            "telefone_recepcao": icp.get_param("gz_portal.telefone_recepcao", ""),
            "horario_atendimento": icp.get_param(
                "gz_portal.horario_atendimento", "Seg a sex, 7h30 às 18h"),
            "iniciais": self._gz_iniciais(parceiro.name),
            "nao_lidas": request.env["gz.clinica.notificacao"].sudo(
            ).gz_contar_nao_lidas(parceiro),
            "ultimas_notif": request.env["gz.clinica.notificacao"].sudo(
            ).gz_do_associado(parceiro, limite=5),
            "mockup": False,
            "page_name": secao,
        }
        vals.update(extra)
        return vals

    def _gz_unidade_do(self, parceiro):
        """A empresa (unidade) da próxima consulta, ou a da sessão.

        Se o associado tem consulta marcada em outra unidade, é ELA que
        a lateral mostra — o endereço da ficha precisa ser o do lugar
        aonde ele vai.
        """
        proxima = self._gz_proxima(parceiro)
        if proxima and proxima.company_id:
            return proxima.company_id
        return request.env.company

    @staticmethod
    def _gz_iniciais(nome):
        partes = [p for p in (nome or "").split() if p]
        if not partes:
            return "?"
        return (partes[0][0] + (partes[-1][0] if len(partes) > 1 else "")).upper()

    def _gz_ids_familia(self, parceiro):
        return [parceiro.id] + parceiro.gz_dependente_ids.ids

    def _gz_contadores(self, parceiro):
        """Bolhas da lateral: só ação represada."""
        Move = request.env["account.move"].sudo()
        hoje = fields.Date.context_today(request.env.user)
        vencidas = Move.search_count([
            ("partner_id", "in", self._gz_ids_familia(parceiro)),
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("invoice_date_due", "<", hoje),
        ])
        return {"inicio": len(self._gz_avisos(parceiro)), "financeiro": vencidas}

    # ------------------------------------------------------------------
    # Dados da clínica
    # ------------------------------------------------------------------
    def _gz_proxima(self, parceiro):
        """A próxima consulta marcada, do titular ou de dependente."""
        Consulta = request.env["gz.clinica.consulta"].sudo()
        return Consulta.search(
            self._gz_dominio_consultas(parceiro) + [
                ("estado", "in", ("agendada", "sala_espera")),
                ("data_hora", ">=", fields.Datetime.now() - timedelta(hours=2)),
            ], order="data_hora asc", limit=1)

    def _gz_quando(self, dt):
        """'Quinta, 3 de setembro' e '14:30', na hora de quem vê."""
        if not dt:
            return "", ""
        local = fields.Datetime.context_timestamp(request.env.user, dt)
        return ("%s, %d de %s" % (_DIAS[local.weekday()], local.day,
                                   _MESES[local.month - 1]),
                local.strftime("%H:%M"))

    def _gz_endereco(self, empresa):
        """Rua e link do Maps da unidade. Vazio se a empresa não tem endereço."""
        # `sudo()`: o usuário portal não lê o `res.partner` da empresa
        # — record rule nativa. Mesma causa dos 403 corrigidos em
        # 30/08/2026.
        p = empresa.sudo().partner_id if empresa else None
        if not p or not p.street:
            return "", ""
        rua = ", ".join(filter(None, [p.street, p.street2]))
        destino = ", ".join(filter(None, [rua, p.city, p.state_id.code]))
        return rua, ("https://www.google.com/maps/dir/?api=1&destination="
                     + quote_plus(destino))

    def _gz_avisos(self, parceiro):
        """O bloco 'Precisa de você'. Só o que é REAL entra aqui.

        Cada item diz o que aconteceu e o que fazer.

        **Correção de 30/08/2026.** A versão anterior deste docstring
        afirmava que "não há modelo de avaliação na base" e usava isso
        para justificar a ausência do item. Era falso:
        `gz.clinica.consulta.gz_registrar_avaliacao` existe desde
        sempre, com NPS por faixa, alerta automático de detrator e
        `test_avaliacao.py` com onze casos.

        O erro não foi deixar de fora — foi JUSTIFICAR a ausência com
        uma afirmação falsa, que ficou gravada no código como se fosse
        decisão pensada. Quem lesse depois acreditaria e não iria
        procurar.
        """
        avisos = []
        hoje = fields.Date.context_today(request.env.user)
        ids = self._gz_ids_familia(parceiro)

        Move = request.env["account.move"].sudo()
        vencidas = Move.search([
            ("partner_id", "in", ids),
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("invoice_date_due", "<", hoje),
        ], order="invoice_date_due asc", limit=3)
        for f in vencidas:
            dias = (hoje - f.invoice_date_due).days
            avisos.append({
                "gravidade": "tijolo",
                "titulo": _("Fatura %s venceu") % (f.name or ""),
                "detalhe": _("Vencimento em %s. Pague para manter o plano em dia.")
                % f.invoice_date_due.strftime("%d/%m"),
                "valor": f.amount_residual,
                "prazo": _("venceu há %s dia(s)") % dias,
                "prazo_classe": "vencido",
                "url": "/my/invoices/%s" % f.id,
            })

        Conv = request.env["gz.clinica.paciente.convenio"].sudo()
        limite = hoje + timedelta(days=30)
        for c in Conv.search([("paciente_id", "in", ids), ("ativo", "=", True),
                              ("data_validade", "!=", False),
                              ("data_validade", "<=", limite)], limit=3):
            dias = (c.data_validade - hoje).days
            avisos.append({
                "gravidade": "ambar",
                "titulo": _("Carteirinha %s vence em breve") % (c.convenio_id.name or ""),
                "detalhe": _("Atualize os dados para não perder o desconto na próxima consulta."),
                "prazo": _("%s dias") % dias if dias >= 0 else _("vencida"),
                "prazo_classe": "urgente" if dias >= 0 else "vencido",
                "url": "/my/dados",
            })

        proxima = self._gz_proxima(parceiro)
        if proxima and proxima.estado == "agendada" and \
                (proxima.data_hora - fields.Datetime.now()).days <= 3:
            quando, hora = self._gz_quando(proxima.data_hora)
            avisos.append({
                "gravidade": "verde",
                "titulo": _("Confirme sua presença em %s") % quando.lower(),
                "detalhe": _("%s com %s.") % (hora, proxima.profissional_id.name or ""),
                "prazo": _("Confirmar"),
                "prazo_classe": "",
                "url": "/my/consulta/%s" % proxima.id,
            })
        # Atendimento concluído e ainda sem nota.
        #
        # Vem por ÚLTIMO de propósito: é o único aviso que não é
        # obrigação do associado. Pôr acima de uma fatura vencida
        # trocaria a ordem do que importa.
        pendente = self._gz_avaliacao_pendente(parceiro)
        if pendente:
            quando, _hora = self._gz_quando(pendente.data_hora)
            avisos.append({
                "gravidade": "verde",
                "titulo": _("Como foi seu atendimento de %s?") % quando.lower(),
                "detalhe": _("Leva menos de um minuto e ajuda a clínica a "
                             "melhorar."),
                "prazo": _("Avaliar"),
                "prazo_classe": "",
                "url": "/my/consulta/%s/avaliar" % pendente.id,
            })
        return avisos

    def _gz_avaliacao_pendente(self, parceiro):
        """A consulta concluída mais recente que ainda não foi avaliada.

        UMA por vez, e a mais recente. Listar todas as pendentes
        transformaria o bloco numa fila de tarefas — e quem tem seis
        avaliações pendentes não responde nenhuma.

        Janela de 30 dias: avaliar atendimento de três meses atrás não
        produz informação útil, e pedir isso desgasta a única chance de
        perguntar sobre o próximo.
        """
        Consulta = request.env["gz.clinica.consulta"].sudo()
        if "gz_nps" not in Consulta._fields:
            # O NPS mora no gz_clinica, mas conferir evita quebrar numa
            # base onde o módulo esteja numa versão anterior.
            return Consulta.browse()
        limite = fields.Datetime.now() - timedelta(days=30)
        return Consulta.search(
            self._gz_dominio_consultas(parceiro) + [
                ("estado", "=", "finalizada"),
                ("data_hora", ">=", limite),
                ("gz_nps", "=", 0),
            ], order="data_hora desc", limit=1)

    def _gz_dom_docs(self, parceiro):
        return [("paciente_id", "in", self._gz_ids_familia(parceiro))]

    def _gz_convenio(self, parceiro):
        return request.env["gz.clinica.paciente.convenio"].sudo().search(
            [("paciente_id", "=", parceiro.id), ("ativo", "=", True)], limit=1)

    # ------------------------------------------------------------------
    # INÍCIO
    # ------------------------------------------------------------------
    @http.route(_GZ_ROTAS_HOME, type="http", auth="user", website=True)
    def home(self, **kw):
        parceiro = self._gz_parceiro()
        proxima = self._gz_proxima(parceiro)
        quando, hora = self._gz_quando(proxima.data_hora) if proxima else ("", "")
        rua, maps = self._gz_endereco(proxima.company_id) if proxima else ("", "")
        hora_local = fields.Datetime.context_timestamp(
            request.env.user, fields.Datetime.now()).hour
        saudacao = _("Bom dia") if hora_local < 12 else (
            _("Boa tarde") if hora_local < 18 else _("Boa noite"))
        # **Posição na fila foi REMOVIDA em 30/08/2026**, no mesmo dia
        # em que a implementei. A decisão de quem opera:
        #
        # > "Não precisa mostrar nada. Apenas as informações básicas de
        # > agendamento que já temos."
        #
        # E é a leitura certa. Posição cria expectativa que a operação
        # não controla: a fila anda fora de ordem por preferência
        # legal, e o associado veria o número SUBIR sem entender.
        # Informação que gera pergunta é pior que ausência de
        # informação.
        #
        # `gz_posicao_na_fila` continua existindo no modelo — serve ao
        # backend e a um eventual app, onde o contexto é outro.
        return request.render("gz_portal.casca", self._gz_contexto(
            "inicio",
            proxima=proxima, quando=quando, hora=hora, rua=rua, maps=maps,
            saudacao=saudacao,
            primeiro_nome=(parceiro.name or "").split(" ")[0],
            avisos=self._gz_avisos(parceiro),
        ))

    # ------------------------------------------------------------------
    # CONSULTAS — sobrescreve a rota do gz_clinica só para trocar a tela
    # ------------------------------------------------------------------
    @http.route(["/my/consultas"], type="http", auth="user", website=True)
    def portal_consultas(self, **kw):
        parceiro = self._gz_parceiro()
        Consulta = request.env["gz.clinica.consulta"].sudo()
        dom = self._gz_dominio_consultas(parceiro)
        agora = fields.Datetime.now()
        marcadas = Consulta.search(
            dom + [("estado", "in", ("agendada", "sala_espera")),
                   ("data_hora", ">=", agora - timedelta(hours=2))],
            order="data_hora asc", limit=20)
        historico = Consulta.search(
            dom + [("id", "not in", marcadas.ids)],
            order="data_hora desc", limit=20)
        return request.render("gz_portal.casca", self._gz_contexto(
            "consultas", marcadas=marcadas, historico=historico,
            fmt=self._gz_quando))

    # ------------------------------------------------------------------
    # DOCUMENTOS
    # ------------------------------------------------------------------
    @http.route(["/my/consulta/<int:consulta_id>/checkin"], type="http",
                auth="user", website=True, methods=["POST"])
    def portal_checkin(self, consulta_id, **kw):
        """O associado avisa que chegou, pelo celular.

        **A função que mais tira fila do balcão.** O totem existe, mas
        exige o associado estar no equipamento; quem já está no
        estacionamento resolvia nada.

        A guarda de propriedade é a mesma das outras rotas —
        `_gz_consulta_do_paciente` filtra pela família antes de
        qualquer `sudo()`. A validação de janela vive no MODELO, para o
        portal e um eventual app usarem a mesma regra.
        """
        consulta = self._gz_consulta_do_paciente(consulta_id)
        if not consulta:
            return request.redirect("/my/consultas")
        try:
            consulta.gz_portal_fazer_checkin()
        except UserError as erro:
            return request.redirect(
                "/my/consulta/%s?erro=%s" % (
                    consulta_id, quote(str(erro))))
        return request.redirect("/my/consulta/%s?checkin=1" % consulta_id)

    @http.route(["/my/tratamentos"], type="http", auth="user", website=True)
    def portal_tratamentos(self, **kw):
        """Os planos de tratamento — SÓ PARA VER.

        **Decidido em 30/08/2026:** o paciente aprova na cadeira, junto
        com o dentista, no momento em que decidem o que fazer. Não há
        botão de aprovar aqui, e isso é deliberado — aprovar à
        distância um plano que não foi explicado é pior que não
        aprovar.

        O que o portal resolve é o depois: o orçamento de R$ 800 era
        visto numa tela que o dentista virava, e o paciente saía sem
        como conferir em casa ou falar com a família.

        E desde a Fase 1 o plano mostra **quanto o convênio absorve** —
        o argumento mais forte do programa, que existia só naqueles
        trinta segundos.

        Rascunho fica de fora: é trabalho em andamento do profissional.
        """
        parceiro = self._gz_parceiro()
        Plano = request.env["gz.clinica.plano.tratamento"].sudo()
        planos = Plano.search([
            ("paciente_id", "in", self._gz_ids_familia(parceiro)),
            ("estado", "in", ("apresentado", "aprovado", "em_execucao",
                              "concluido")),
        ], order="data desc", limit=20)
        return request.render("gz_portal.casca", self._gz_contexto(
            "tratamentos", planos=planos, parceiro=parceiro))

    @http.route(["/my/saude"], type="http", auth="user", website=True)
    def portal_saude(self, **kw):
        """Peso, altura e IMC ao longo do tempo — decisão de 30/08/2026.

        **Só o que o associado já sabe sobre si.** Peso e altura ele
        conhece; ver a série ajuda a acompanhar. Pressão, saturação e
        frequência ficam FORA: são leitura clínica, e sem contexto
        assustam mais que informam — o mesmo raciocínio que o endpoint
        `/documentos` documenta para diagnóstico e evolução.

        Do titular E dos dependentes: quem acompanha o peso do filho é
        o pai, e obrigá-lo a pedir na recepção anula o motivo de o
        portal existir.
        """
        parceiro = self._gz_parceiro()
        Partner = request.env["res.partner"].sudo()
        pessoas = []
        for pessoa in [parceiro] + list(parceiro.gz_dependente_ids):
            serie = Partner.gz_serie_sinais_vitais(pessoa.id, limite=24)
            # Só quem tem alguma aferição de peso ou altura entra: uma
            # linha vazia por dependente que nunca passou por triagem
            # seria ruído.
            serie = [a for a in serie if a["peso"] or a["altura"]]
            if serie:
                pessoas.append({"nome": pessoa.name, "serie": serie})
        return request.render("gz_portal.casca", self._gz_contexto(
            "saude", pessoas=pessoas))

    @http.route(["/my/documentos"], type="http", auth="user", website=True)
    def portal_documentos(self, **kw):
        parceiro = self._gz_parceiro()
        dom = self._gz_dom_docs(parceiro)
        env = request.env
        return request.render("gz_portal.casca", self._gz_contexto(
            "documentos",
            receitas=env["gz.clinica.prescricao"].sudo().search(dom, order="data desc", limit=20),
            atestados=env["gz.clinica.atestado"].sudo().search(dom, order="data_emissao desc", limit=20),
            exames=env["gz.clinica.exame"].sudo().search(dom, order="data_solicitacao desc", limit=20),
        ))

    @http.route(["/my/documento/<string:tipo>/<int:doc_id>"], type="http",
                auth="user", website=True)
    def portal_documento_pdf(self, tipo, doc_id, **kw):
        """Baixa o PDF de um documento do próprio associado.

        A guarda é o DOMÍNIO, aplicado antes do `sudo()`: trocar o id na
        URL não alcança documento de outro paciente. É o mesmo padrão de
        `_gz_consulta_do_paciente`.
        """
        mapa = {
            "receita": ("gz.clinica.prescricao", "gz_clinica.action_report_receita_medica"),
            "atestado": ("gz.clinica.atestado", "gz_clinica.action_report_atestado"),
            "exame": ("gz.clinica.exame", "gz_clinica.action_report_solicitacao_exame"),
        }
        if tipo not in mapa:
            return request.not_found()
        modelo, relatorio = mapa[tipo]
        doc = request.env[modelo].sudo().search(
            self._gz_dom_docs(self._gz_parceiro()) + [("id", "=", doc_id)], limit=1)
        if not doc:
            raise AccessError(_("Documento não encontrado."))
        report = request.env.ref(relatorio).sudo()
        pdf, _fmt = report._render_qweb_pdf(relatorio, [doc.id])
        return request.make_response(pdf, headers=[
            ("Content-Type", "application/pdf"),
            ("Content-Disposition", 'inline; filename="%s-%s.pdf"' % (tipo, doc.name or doc.id)),
        ])

    # ------------------------------------------------------------------
    # MEU PLANO — MOCKUP: não há modelo de plano na base
    # ------------------------------------------------------------------
    @http.route(["/my/plano"], type="http", auth="user", website=True)
    def portal_plano(self, **kw):
        """Deixou de ser mockup em 30/08/2026.

        Lê o convênio do associado e os OUTROS convênios ativos para a
        comparação. "Convsul" e "ConvMais" são dois registros de
        `res.partner` com `is_convenio`, não duas classes — e o dia em
        que a clínica criar um terceiro, ninguém precisa de programador.
        """
        parceiro = self._gz_parceiro()
        vinculo = self._gz_convenio(parceiro)
        atual = vinculo.convenio_id if vinculo else False

        # Os convênios que a clínica oferece, para comparar. Só os que
        # têm mensalidade: convênio de terceiro (Unimed) não é produto
        # nosso e não entra no comparativo.
        outros = request.env["res.partner"].sudo().search([
            ("is_convenio", "=", True),
            ("active", "=", True),
            ("valor_mensalidade", ">", 0),
        ], order="valor_mensalidade asc")
        if atual and atual not in outros:
            outros |= atual

        # A família vem do VÍNCULO DE CONVÊNIO, não de `child_ids`.
        #
        # Corrigido em 30/08/2026: a versão anterior contava
        # `parceiro.gz_dependente_ids`, e um dependente cadastrado como linha de
        # convênio não aparecia. O portal mostrava R$ 36 quando havia
        # dois na UC — e o associado veria a fatura com outro valor.
        #
        # Quem define a família aqui é a UC: filho no `res.partner` sem
        # vínculo ativo não paga mensalidade.
        Vinculo = request.env["gz.clinica.paciente.convenio"].sudo()
        familia = Vinculo.gz_mensalidade_da_familia(parceiro)
        dependentes = sum(1 for p in familia["pessoas"]
                          if p["titularidade"] == "dependente")

        return request.render("gz_portal.casca", self._gz_contexto(
            "plano",
            vinculo=vinculo,
            atual=atual,
            convenios=outros,
            convenio=vinculo,
            dependentes=dependentes,
            familia=familia["pessoas"],
            # Quanto ele paga HOJE. Mostrar mesmo quando o número
            # desfavorece a troca: quem descobre o valor só no
            # checkout não volta.
            custo_atual=familia["total"],
            desde=(vinculo.data_adesao.year if vinculo and vinculo.data_adesao
                   else (parceiro.create_date.year
                         if parceiro.create_date else "")),
        ))

    # ------------------------------------------------------------------
    # FINANCEIRO — real: faturas do titular e dependentes
    # ------------------------------------------------------------------
    @http.route(["/my/financeiro"], type="http", auth="user", website=True)
    def portal_financeiro(self, **kw):
        parceiro = self._gz_parceiro()
        Move = request.env["account.move"].sudo()
        base = [("partner_id", "in", self._gz_ids_familia(parceiro)),
                ("move_type", "=", "out_invoice"), ("state", "=", "posted")]
        # Quanto o convênio cobriu no ano.
        #
        # O associado paga a mensalidade todo mês e vê a cobrança de
        # cada procedimento; o que ele NÃO vê é o outro lado da conta.
        # Este número é o que sustenta a renovação — e já estava
        # gravado, linha por linha, desde a Fase 1.
        #
        # `_read_group` e não um laço somando: a família pode ter
        # centenas de atendimentos ao longo do ano, e carregar todos
        # para exibir um total seria consulta por registro na tela mais
        # aberta do portal.
        hoje = fields.Date.context_today(request.env.user)
        inicio_ano = hoje.replace(month=1, day=1)
        Consulta = request.env["gz.clinica.consulta"].sudo()
        # `groupby=[]` explícito: sem ele o `_read_group` do Odoo 19
        # agrupa pelo padrão do modelo em vez de devolver o total.
        # Confirmado contra o uso em `clube_sorteio` e `frequencia`,
        # que são o padrão desta base.
        agregado = Consulta._read_group(
            [("paciente_id", "in", self._gz_ids_familia(parceiro)),
             ("data_hora", ">=", fields.Datetime.to_datetime(inicio_ano)),
             ("valor_beneficio_total", ">", 0)],
            groupby=[],
            aggregates=["valor_beneficio_total:sum", "__count"])
        beneficio_ano, atendimentos_ano = (
            agregado[0] if agregado else (0.0, 0))

        return request.render("gz_portal.casca", self._gz_contexto(
            "financeiro",
            abertas=Move.search(base + [("payment_state", "in", ("not_paid", "partial"))],
                                order="invoice_date_due asc", limit=20),
            pagas=Move.search(base + [("payment_state", "in", ("paid", "in_payment"))],
                              order="invoice_date desc", limit=20),
            hoje=hoje,
            beneficio_ano=beneficio_ano or 0.0,
            atendimentos_ano=atendimentos_ano or 0,
            ano=hoje.year,
        ))

    # ------------------------------------------------------------------
    # DESCONTOS — MOCKUP: não há modelo de parceiro do clube
    # ------------------------------------------------------------------
    @http.route(["/my/descontos"], type="http", auth="user", website=True)
    def portal_descontos(self, **kw):
        """Deixou de ser mockup em 30/08/2026.

        **A clínica NÃO intermedeia.** Mostra o parceiro, o endereço, o
        telefone e o benefício; o associado vai lá e apresenta a
        carteirinha. Não há reserva, cupom nem agendamento — e essa
        ausência é o que mantém o produto longe da promessa de entrega,
        que é o que caracteriza assunção de risco.
        """
        parceiro = self._gz_parceiro()
        vinculo = self._gz_convenio(parceiro)
        Desconto = request.env["gz.clinica.parceiro.desconto"].sudo()
        return request.render("gz_portal.casca", self._gz_contexto(
            "descontos",
            convenio=vinculo,
            parceiros=Desconto.gz_vigentes(
                convenio=vinculo.convenio_id if vinculo else None,
                company=self._gz_unidade_do(parceiro)),
        ))

    # ------------------------------------------------------------------
    # INDICAÇÕES — real, exceto o sorteio
    # ------------------------------------------------------------------
    @http.route(["/my/pontos"], type="http", auth="user", website=True)
    def portal_pontos(self, **kw):
        parceiro = self._gz_parceiro()
        return request.render("gz_portal.casca", self._gz_contexto(
            "indicacoes",
            saldo=parceiro.gz_pontos_saldo,
            a_expirar=parceiro.gz_pontos_a_expirar,
            indicacoes=parceiro.gz_indicacao_ids[:20],
            link=self._gz_link_indicacao(parceiro),
            referral_ativo=request.env.company.gz_referral_ativo,
            # Sorteio deixou de ser mockup: número de seis dígitos do
            # sorteio aberto, e o histórico dos apurados.
            meu_numero=request.env["gz.clinica.sorteio"].sudo()
            .gz_numero_do_associado(parceiro),
            sorteios=request.env["gz.clinica.sorteio"].sudo()
            .gz_do_associado(parceiro),
        ))

    # ------------------------------------------------------------------
    # SUPORTE — o formulário grava no chatter; a lista é mockup
    # ------------------------------------------------------------------
    @http.route(["/my/suporte"], type="http", auth="user", website=True)
    def portal_suporte(self, **kw):
        parceiro = self._gz_parceiro()
        return request.render("gz_portal.casca", self._gz_contexto(
            "suporte",
            pessoas=[parceiro] + list(parceiro.gz_dependente_ids),
            enviado=kw.get("enviado") == "1",
            erro=kw.get("erro") or "",
        ))

    @http.route(["/my/suporte/abrir"], type="http", auth="user",
                website=True, methods=["POST"])
    def portal_suporte_abrir(self, assunto=None, para=None, texto=None,
                             **kw):
        """Envia um e-mail para o endereço configurado. Só isso.

        **Por que NÃO um sistema de chamados.** Chegamos a desenhar
        `gz.clinica.chamado` com `mail.thread`, `portal.mixin`,
        responsável e atividade — conversa completa dentro do portal.
        Foi descartado em 30/08/2026, e a razão é de operação, não de
        código:

        chamado com conversa exige alguém com a atribuição de responder.
        Numa clínica de cinco funcionários essa pessoa não existe, e
        caixa de entrada que ninguém lê é pior que não ter caixa —
        o associado escreve, espera, e a confiança no portal cai junto.

        **E-mail vai para onde alguém JÁ responde.** A recepção lê
        e-mail todo dia; não precisa aprender tela nova, nem lembrar de
        abrir um menu.

        O que se perde, e é honesto dizer: o associado não vê histórico
        nem responde pelo portal. A conversa continua por e-mail ou
        WhatsApp, que é onde ela já acontecia. O portal deixa de fingir
        que é um canal de atendimento e passa a ser o formulário que
        leva ao canal de verdade.

        O chatter do paciente continua recebendo cópia: numa dúvida
        sobre o que foi pedido, o registro está no prontuário e não
        numa caixa de e-mail de alguém.
        """
        parceiro = self._gz_parceiro()
        texto = (texto or "").strip()
        if not texto:
            return request.redirect("/my/suporte?erro=vazio")

        # O e-mail vem da FILIAL que atende o convênio — decisão de
        # 30/08/2026. São cinco unidades em cidades diferentes, e o
        # parâmetro global mandava a mensagem do associado de Içara
        # para a caixa de Forquilhinha.
        contatos = request.env["res.users"].sudo()._gz_contatos_da_unidade(
            parceiro)
        destino = (contatos.get("suporte_email") or "").strip()
        if not destino:
            # Sem destino configurado a mensagem se perderia em
            # silêncio — e o associado veria "enviado" achando que
            # alguém vai ler. Recusar e avisar é menos ruim.
            _logger.error(
                "gz_portal: `gz_portal.suporte_email` não configurado. "
                "A mensagem de %s NÃO foi enviada.", parceiro.display_name)
            return request.redirect("/my/suporte?erro=config")

        assunto = (assunto or "").strip() or _("Outro assunto")
        sobre = (para or "").strip() or parceiro.name

        corpo = _(
            "<p><b>Mensagem pelo portal do associado</b></p>"
            "<table style='border-collapse:collapse'>"
            "<tr><td><b>De:</b></td><td>%(nome)s</td></tr>"
            "<tr><td><b>Sobre:</b></td><td>%(sobre)s</td></tr>"
            "<tr><td><b>Assunto:</b></td><td>%(assunto)s</td></tr>"
            "<tr><td><b>Telefone:</b></td><td>%(fone)s</td></tr>"
            "<tr><td><b>E-mail:</b></td><td>%(email)s</td></tr>"
            "</table><hr/><p>%(texto)s</p>"
        ) % {
            "nome": parceiro.name or "",
            "sobre": sobre,
            "assunto": assunto,
            "fone": parceiro.phone or "—",
            "email": parceiro.email or "—",
            "texto": texto.replace("\n", "<br/>"),
        }

        try:
            request.env["mail.mail"].sudo().create({
                "subject": _("Portal — %s (%s)") % (assunto, parceiro.name),
                "body_html": corpo,
                "email_to": destino,
                # `reply_to` no associado: a recepção responde no próprio
                # cliente de e-mail e a resposta chega nele. Sem isso, ela
                # teria que copiar o endereço à mão — e é aí que a
                # resposta deixa de acontecer.
                "reply_to": parceiro.email or destino,
            }).send()
        except Exception:  # noqa: BLE001
            _logger.exception(
                "gz_portal: falha ao enviar a mensagem de %s para %s.",
                parceiro.display_name, destino)
            return request.redirect("/my/suporte?erro=envio")

        # Cópia no chatter do paciente. O e-mail vive na caixa de
        # alguém; o prontuário é onde a clínica procura depois.
        try:
            parceiro.sudo().with_context(
                gz_registro_clinico=True).message_post(
                    body=corpo, message_type="comment",
                    subtype_xmlid="mail.mt_note")
        except Exception:  # noqa: BLE001
            _logger.exception(
                "gz_portal: mensagem enviada, mas não registrada no "
                "chatter de %s.", parceiro.display_name)

        return request.redirect("/my/suporte?enviado=1")

    # ------------------------------------------------------------------
    # NOTIFICAÇÕES
    # ------------------------------------------------------------------
    @http.route(["/my/notificacoes"], type="http", auth="user", website=True)
    def portal_notificacoes(self, **kw):
        """A lista completa. Marca como lida ao ABRIR a página.

        Marcar na abertura, e não ao clicar em cada uma: o associado que
        rola a lista já viu. Exigir clique para "dar baixa" faria o
        contador ficar alto para sempre e perder o sentido.
        """
        parceiro = self._gz_parceiro()
        Notif = request.env["gz.clinica.notificacao"].sudo()
        # Dez, e não cem: a lista existe para ver o que se perdeu, não
        # para consultar histórico. Quem quer mais tem a conversa do
        # WhatsApp, onde a mensagem chegou primeiro.
        notificacoes = Notif.gz_do_associado(parceiro, limite=10)
        contexto = self._gz_contexto(
            "notificacoes",
            notificacoes=notificacoes,
            # Contados ANTES de marcar como lida, senão o cabeçalho
            # diria "0 novas" na própria página em que elas aparecem.
            qtd_novas=len(notificacoes.filtered(
                lambda n: n.estado == "nao_lida")),
            qtd_total=len(notificacoes),
        )
        # DEPOIS de montar o contexto: senão o contador da barra já
        # apareceria zerado nesta mesma página, e o associado não veria
        # quantas estavam esperando por ele.
        notificacoes.gz_marcar_lida()
        return request.render("gz_portal.casca", contexto)

    @http.route(["/my/notificacao/<int:notif_id>"], type="http",
                auth="user", website=True)
    def portal_notificacao_abrir(self, notif_id, **kw):
        """Marca como lida e leva para onde a notificação aponta.

        A guarda é o DOMÍNIO da família, aplicado antes do `sudo()` —
        trocar o id na URL não alcança notificação de outro associado.
        """
        parceiro = self._gz_parceiro()
        notif = request.env["gz.clinica.notificacao"].sudo().search([
            ("id", "=", notif_id),
            ("paciente_id", "in",
             [parceiro.id] + parceiro.gz_dependente_ids.ids),
        ], limit=1)
        if not notif:
            return request.not_found()
        notif.gz_marcar_lida()
        return request.redirect(notif.url or "/my")

    # ------------------------------------------------------------------
    # AVALIAÇÃO — usa o gz_registrar_avaliacao que já existe
    # ------------------------------------------------------------------
    @http.route(["/my/consulta/<int:consulta_id>/avaliar"], type="http",
                auth="user", website=True)
    def portal_avaliar(self, consulta_id, **kw):
        """A tela de avaliação. A guarda de propriedade é a do gz_clinica.

        `_gz_consulta_do_paciente` põe o `sudo()` DEPOIS do domínio —
        trocar o id na URL não alcança consulta de outro paciente.
        """
        consulta = self._gz_consulta_do_paciente(consulta_id)
        return request.render("gz_portal.casca", self._gz_contexto(
            "consultas",
            consulta=consulta,
            quando=self._gz_quando(consulta.data_hora)[0],
            pode=consulta.estado == "finalizada",
            ja_avaliou=bool(consulta.gz_nps),
            url_avaliacao_externa=request.env["ir.config_parameter"].sudo()
            .get_param("gz_portal.url_avaliacao", ""),
            secao_template="avaliar",
        ))

    @http.route(["/my/consulta/<int:consulta_id>/avaliar/enviar"],
                type="http", auth="user", website=True, methods=["POST"])
    def portal_avaliar_enviar(self, consulta_id, nota=None, comentario=None,
                              **kw):
        """Grava pelo método do gz_clinica — nada é reimplementado aqui.

        `gz_registrar_avaliacao` valida a faixa 0–10, calcula a faixa
        NPS e dispara o alerta de detrator. Repetir qualquer parte disso
        aqui criaria duas regras que divergem na primeira alteração.

        Devolve False quando a nota é inválida; o redirect leva de volta
        à tela com o aviso, em vez de estourar.
        """
        consulta = self._gz_consulta_do_paciente(consulta_id)
        try:
            valor = int(nota)
        except (TypeError, ValueError):
            return request.redirect(
                "/my/consulta/%s/avaliar?erro=nota" % consulta_id)
        if not consulta.sudo().gz_registrar_avaliacao(
                valor, (comentario or "").strip()):
            return request.redirect(
                "/my/consulta/%s/avaliar?erro=nota" % consulta_id)

        # PROMOTOR vai para o Google; DETRATOR vai para o suporte.
        #
        # Não é truque: é atender antes de expor. Quem teve problema
        # precisa que alguém resolva, e mandá-lo avaliar publicamente
        # nesse momento serve à clínica, não a ele. O alerta de detrator
        # do gz_clinica já criou a tarefa de retorno.
        consulta.invalidate_recordset(["gz_nps_faixa"])
        if consulta.gz_nps_faixa == "promotor":
            return request.redirect(
                "/my/consulta/%s/avaliar?obrigado=1" % consulta_id)
        if consulta.gz_nps_faixa == "detrator":
            return request.redirect("/my/suporte?de=avaliacao")
        return request.redirect(
            "/my/consulta/%s/avaliar?obrigado=1" % consulta_id)

    # ------------------------------------------------------------------
    # MEU PERFIL — sobrescreve a tela; o salvar continua o do gz_clinica
    # ------------------------------------------------------------------
    @http.route(["/my/dados"], type="http", auth="user", website=True)
    def portal_dados(self, **kw):
        # `empresas` saiu: o template não o usa, e carregar TODAS as
        # empresas com `sudo()` numa rota de portal é dado que não
        # deveria sair do backend — mesmo sem ser exibido, ele vai para
        # o contexto do QWeb.
        #
        # Sobra de quando a tela tinha um seletor de unidade preferida,
        # que nunca chegou a existir.
        return request.render("gz_portal.casca", self._gz_contexto(
            "perfil",
            # `ok` e `erro` são os parâmetros que o `/my/dados/salvar` do
            # gz_clinica devolve no redirect — conferido, não suposto.
            salvo=kw.get("ok") == "1",
            erro=kw.get("erro") or "",
        ))
