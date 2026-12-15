# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""API do aplicativo do paciente.

Superfície mínima
-----------------
Todo endpoint aqui atende uma tela do app. Nenhum existe "por
completude" — API que expõe o modelo inteiro vira contrato que ninguém
consegue mudar depois, porque não se sabe o que o app usa.

O que NÃO está aqui, e por quê
------------------------------
**Dado clínico.** Diagnóstico, evolução, anamnese e odontograma ficam
fora por decisão de produto: são registros escritos por profissional
para profissional, e lê-los sem contexto assusta mais que informa. O
paciente vê agenda, receitas e atestados — o que foi escrito PARA ele.

**Cancelamento livre.** O app pede o cancelamento; a clínica confirma. A
vaga que abre precisa ser reoferecida, e isso é trabalho de recepção.

**Cadastro completo.** O app cria uma pré-inscrição; o cadastro efetivo
é da recepção, com documento na mão. Prontuário aberto por formulário de
internet é convite a duplicata e a dado falso.

Formato das respostas
---------------------
Sempre ``{"ok": bool, ...}``. Nunca traceback do Odoo: mensagem de erro
interna vazando para o app expõe estrutura de modelo e nome de campo.

Datas
-----
Vão em ISO com hora local da clínica, junto do UTC. O app não deveria
precisar saber o fuso para desenhar uma tela — converter no cliente é
onde o erro de fuso nasce. "Local da clínica" é o fuso da FILIAL
(`res.company._gz_fuso`), nunca o do usuário: aqui o usuário é o público.

Canal (upgrade clínico, tarefa A2)
----------------------------------
A consulta criada aqui sai com o canal "app" e o pedido de cancelamento
é a confirmação "avisou que não vem" pelo canal "app" — pelos mesmos
caminhos da REST (`api_v1.gz_consultas_app`).
"""
import logging
from datetime import datetime

import pytz
from markupsafe import Markup

from odoo import _, fields, http
from odoo.exceptions import AccessDenied, UserError
from odoo.http import request

from .api_v1 import CANAL_APP, gz_consultas_app, gz_profissional_agendavel

_logger = logging.getLogger(__name__)

# Quantas consultas o app recebe por vez. Paciente não rola histórico
# infinito no celular, e limite generoso vira consulta pesada no
# servidor a cada abertura de tela.
LIMITE_HISTORICO = 50


def _erro(mensagem, codigo="erro"):
    return {"ok": False, "erro": codigo, "mensagem": mensagem}


def _paciente(token):
    """Resolve o token. None quando inválido ou expirado."""
    return request.env["gz.clinica.paciente.acesso"].sudo(
    ).gz_paciente_do_token(token)


def _consulta_json(consulta):
    """Serializa uma consulta para o app — só o que a tela mostra."""
    # Fuso da filial da consulta, o mesmo da REST (`api_v1._consulta_json`).
    local = consulta._gz_local(consulta.data_hora)
    return {
        "id": consulta.id,
        "referencia": consulta.name,
        "data": fields.Datetime.to_string(consulta.data_hora),
        "data_local": local.strftime("%d/%m/%Y %H:%M") if local else "",
        "profissional": consulta.profissional_id.name or "",
        # A especialidade vem do PROFISSIONAL: gz.clinica.consulta não
        # tem campo próprio — conferido no modelo antes de escrever.
        "especialidade": consulta.profissional_id.especialidade_id.name or "",
        "consultorio": consulta.consultorio_id.name or "",
        "estado": consulta.estado,
        "estado_rotulo": dict(
            consulta._fields["estado"].selection).get(consulta.estado, ""),
        "pode_cancelar": consulta.estado == "agendada",
        "confirmada": consulta.gz_confirmada or "",
    }


# `type="jsonrpc"`, não `type="json"`.
#
# O alias antigo ainda funciona na v19 e emite DeprecationWarning a cada
# carga — nove por vez, neste arquivo. Alias depreciado some numa versão
# futura, e aí as nove rotas param de existir de uma vez.
#
# A troca é puramente interna: o protocolo na rede é o mesmo, e nenhum
# cliente precisa mudar. É o tipo de dívida que custa nada hoje e uma
# manhã de indisponibilidade no dia do upgrade.


class GzClinicaAppController(http.Controller):

    # ------------------------------------------------------------------
    # Autenticação
    # ------------------------------------------------------------------
    @http.route("/api/clinica/acesso/solicitar", type="jsonrpc", auth="public",
                methods=["POST"], csrf=False)
    def solicitar_acesso(self, cpf=None, data_nascimento=None, **kw):
        """Etapa 1: envia código para o telefone cadastrado.

        Resposta idêntica em sucesso e falha. Diferenciar transformaria
        o endpoint num verificador de cadastro: quem quisesse saber se
        alguém é paciente da clínica descobriria testando CPFs — e isso
        é dado de saúde.
        """
        Acesso = request.env["gz.clinica.paciente.acesso"].sudo()
        # RATE LIMIT também aqui.
        #
        # Esta rota não tinha nenhum, enquanto a REST equivalente tinha —
        # e a superfície mais fraca é a que define o teto real. Sem isto,
        # bastava chamar o jsonrpc para disparar WhatsApp em massa contra
        # o telefone de terceiros.
        #
        # Resposta NEUTRA no bloqueio, e não 429: dizer "limite excedido"
        # confirmaria que o CPF existe, que é justamente o que a resposta
        # vaga desta rota evita.
        neutra = {
            "ok": True,
            "mensagem": _("Se os dados conferirem, você receberá um "
                          "código no telefone cadastrado."),
        }
        if not Acesso.gz_dentro_do_limite(cpf):
            _logger.info("GZ app: limite de pedidos de código atingido.")
            return neutra
        try:
            return Acesso.gz_solicitar_codigo(cpf, data_nascimento)
        except Exception:  # noqa: BLE001
            _logger.warning("GZ app: falha ao solicitar acesso.",
                            exc_info=True)
            return {
                "ok": True,
                "mensagem": _("Se os dados conferirem, você receberá um "
                              "código no telefone cadastrado."),
            }

    @http.route("/api/clinica/acesso/validar", type="jsonrpc", auth="public",
                methods=["POST"], csrf=False)
    def validar_acesso(self, cpf=None, data_nascimento=None, codigo=None,
                       **kw):
        """Etapa 2: troca o código pelo token."""
        try:
            dados = request.env["gz.clinica.paciente.acesso"].sudo(
            ).gz_validar_codigo(cpf, data_nascimento, codigo)
            return {"ok": True, **dados}
        except AccessDenied:
            return _erro(_("Código inválido."), "codigo_invalido")
        except UserError as exc:
            return _erro(str(exc), "codigo_expirado")

    # ------------------------------------------------------------------
    # Agenda
    # ------------------------------------------------------------------
    @http.route("/api/clinica/consultas", type="jsonrpc", auth="public",
                methods=["POST"], csrf=False)
    def minhas_consultas(self, token=None, futuras=True, **kw):
        paciente = _paciente(token)
        if not paciente:
            return _erro(_("Sessão expirada."), "token_invalido")

        dominio = [("paciente_id", "=", paciente.id)]
        if futuras:
            dominio += [("data_hora", ">=", fields.Datetime.now()),
                        ("estado", "not in", ("cancelada", "falta"))]
        consultas = request.env["gz.clinica.consulta"].sudo().search(
            dominio, order="data_hora asc" if futuras else "data_hora desc",
            limit=LIMITE_HISTORICO)
        return {"ok": True,
                "consultas": [_consulta_json(c) for c in consultas]}

    @http.route("/api/clinica/horarios", type="jsonrpc", auth="public",
                methods=["POST"], csrf=False)
    def horarios_disponiveis(self, token=None, profissional_id=None,
                             dias=14, **kw):
        """Grade de vagas — o coração da tela de agendamento.

        Usa o mesmo motor das validações de salvamento. Se divergisse, o
        paciente escolheria um horário para receber erro em seguida.
        """
        if not _paciente(token):
            return _erro(_("Sessão expirada."), "token_invalido")
        if not profissional_id:
            return _erro(_("Escolha o profissional."), "sem_profissional")
        dias_livres = request.env["gz.clinica.consulta"].sudo(
        ).gz_proximos_horarios(int(profissional_id), dias=int(dias),
                               limite=40)
        return {"ok": True, "dias": dias_livres}

    @http.route("/api/clinica/profissionais", type="jsonrpc", auth="public",
                methods=["POST"], csrf=False)
    def profissionais(self, token=None, **kw):
        if not _paciente(token):
            return _erro(_("Sessão expirada."), "token_invalido")
        equipe = request.env["hr.employee"].sudo().search(
            [("is_profissional_saude", "=", True)])
        return {"ok": True, "profissionais": [{
            "id": p.id,
            "nome": p.name,
            "especialidade": p.especialidade_id.name or "",
            "tipo": p.tipo_profissional or "",
        } for p in equipe]}

    @http.route("/api/clinica/agendar", type="jsonrpc", auth="public",
                methods=["POST"], csrf=False)
    def agendar(self, token=None, profissional_id=None, data_hora=None,
                tipo_consulta_id=None, **kw):
        """Cria a consulta.

        Sem sudo na criação da consulta em si? Não — usa sudo, mas passa
        pelas MESMAS constraints do agendamento pela recepção:
        disponibilidade, ausência, conflito de sala. O app não tem
        caminho privilegiado; ele tem os mesmos limites.

        Canal "app", empresa do profissional e, sem serviço informado, o
        serviço padrão DELE (o modelo decide, `_gz_servico_padrao`). Antes
        ia o primeiro serviço da tabela: a consulta saía com a duração de
        outro serviço, diferente da vaga que a grade mostrou.

        Profissional inexistente ou que não é de saúde (fora de
        `/profissionais`) → erro "nao_encontrada", o mesmo código da
        consulta não encontrada. Antes, qualquer funcionário era aceito.
        """
        paciente = _paciente(token)
        if not paciente:
            return _erro(_("Sessão expirada."), "token_invalido")
        if not (profissional_id and data_hora):
            return _erro(_("Dados incompletos."), "dados_incompletos")
        profissional = gz_profissional_agendavel(profissional_id)
        if not profissional:
            return _erro(_("Profissional não encontrado."), "nao_encontrada")

        vals = {
            "paciente_id": paciente.id,
            "profissional_id": profissional.id,
            "company_id": profissional.company_id.id,
            "data_hora": data_hora,
            "estado": "agendada",
        }
        if tipo_consulta_id:
            vals["tipo_consulta_id"] = int(tipo_consulta_id)

        # Savepoint: a constraint recusa DEPOIS do INSERT, e esta rota não
        # tem portão que desfaça. Sem ele, o paciente recebia "horário
        # indisponível" e a consulta recusada era gravada no commit.
        try:
            with request.env.cr.savepoint():
                consulta = gz_consultas_app().create(vals)
        except UserError as exc:
            # Mensagem do Odoo é escrita para a recepção e cita regra
            # interna. Para o paciente, o que importa é: não deu, tente
            # outro horário.
            _logger.info("GZ app: agendamento recusado — %s", exc)
            return _erro(
                _("Este horário não está mais disponível. Escolha outro."),
                "horario_indisponivel")

        consulta.message_post(body=_("📱 Agendado pelo paciente no aplicativo."))
        return {"ok": True, "consulta": _consulta_json(consulta)}

    @http.route("/api/clinica/cancelar", type="jsonrpc", auth="public",
                methods=["POST"], csrf=False)
    def solicitar_cancelamento(self, token=None, consulta_id=None,
                               motivo="", **kw):
        """Registra o PEDIDO de cancelamento — não cancela.

        A vaga que abre precisa ser reoferecida, e isso é trabalho de
        recepção. Cancelamento silencioso pelo app deixaria o horário
        vago sem ninguém saber.
        """
        paciente = _paciente(token)
        if not paciente:
            return _erro(_("Sessão expirada."), "token_invalido")

        consulta = gz_consultas_app().browse(int(consulta_id or 0)).exists()
        if not consulta or consulta.paciente_id != paciente:
            return _erro(_("Consulta não encontrada."), "nao_encontrada")
        if consulta.estado != "agendada":
            return _erro(_("Esta consulta não pode mais ser cancelada pelo "
                           "aplicativo. Ligue para a clínica."),
                         "estado_invalido")

        # O pedido É a resposta "avisou que não vem", pelo canal do app:
        # o método único grava situação, canal e hora (antes, o campo
        # direto e sem canal).
        consulta.gz_marcar_confirmacao("desmarcou", CANAL_APP)
        # `Markup(...) % x` escapa o argumento e preserva a tag
        # nossa (09/09/2026). Mensagem quebrada no chatter NÃO dá
        # erro: some, e o registro fica sem o resumo.
        consulta.message_post(body=Markup(_(
            "📱 <b>Paciente pediu cancelamento pelo aplicativo.</b><br/>"
            "Motivo: %s<br/>A vaga pode ser reoferecida."))
            % (motivo or _("não informado")))
        consulta.activity_schedule(
            "mail.mail_activity_data_todo",
            summary=_("Cancelamento pedido pelo app"),
            note=_("O paciente %s pediu para cancelar. Confirme e "
                   "reofereça a vaga.") % paciente.name,
            user_id=consulta.profissional_id.user_id.id or request.env.uid)
        return {"ok": True,
                "mensagem": _("Pedido registrado. A clínica vai confirmar.")}

    # ------------------------------------------------------------------
    # Documentos
    # ------------------------------------------------------------------
    @http.route("/api/clinica/receitas", type="jsonrpc", auth="public",
                methods=["POST"], csrf=False)
    def receitas(self, token=None, **kw):
        """Receitas e atestados — o que foi escrito PARA o paciente."""
        paciente = _paciente(token)
        if not paciente:
            return _erro(_("Sessão expirada."), "token_invalido")

        prescricoes = request.env["gz.clinica.prescricao"].sudo().search(
            [("paciente_id", "=", paciente.id)],
            order="data desc", limit=LIMITE_HISTORICO)
        atestados = request.env["gz.clinica.atestado"].sudo().search(
            [("paciente_id", "=", paciente.id)],
            order="data_emissao desc", limit=LIMITE_HISTORICO)

        return {
            "ok": True,
            "receitas": [{
                "id": p.id,
                "referencia": p.name,
                "data": fields.Date.to_string(
                    p.data.date() if p.data else False),
                "profissional": p.profissional_id.name or "",
                "itens": [{
                    "medicamento": i.medicamento,
                    "dosagem": i.dosagem or "",
                    "posologia": i.posologia or "",
                    "duracao_dias": i.duracao_dias or 0,
                    "via": i.via_administracao or "",
                } for i in p.item_ids],
            } for p in prescricoes],
            "atestados": [{
                "id": a.id,
                "referencia": a.name,
                "data": fields.Date.to_string(a.data_emissao),
                "dias": a.dias_afastamento,
                "profissional": a.profissional_id.name or "",
            } for a in atestados],
        }

    # ------------------------------------------------------------------
    # Avaliação
    # ------------------------------------------------------------------
    @http.route("/api/clinica/precos", type="jsonrpc", auth="public",
                methods=["POST"], csrf=False)
    def precos(self, token=None, procedimento_id=None, **kw):
        """Quanto ESTE paciente paga por cada procedimento.

        **O momento em que o preço importa** não é o agendamento — é a
        indicação. A coparticipação nasce do procedimento, e o
        procedimento nasce depois da consulta, quando o profissional
        indica e o paciente decide se faz.

        O app consulta daqui para mostrar o valor nessa hora. Sem isso,
        a pessoa só descobre na recepção, e é lá que a discussão
        acontece.

        Chama `gz_preco_para` — a MESMA função do backend, do portal e
        da API REST. Uma quarta implementação divergiria, e a
        divergência apareceria como o app prometendo R$ 35 e a recepção
        cobrando R$ 40.
        """
        paciente = _paciente(token)
        if not paciente:
            return _erro(_("Sessão expirada."), "token_invalido")

        Copart = request.env["gz.clinica.convenio.coparticipacao"].sudo()
        Proc = request.env["gz.clinica.procedimento"].sudo()

        if procedimento_id:
            try:
                procedimentos = Proc.browse(int(procedimento_id)).exists()
            except (TypeError, ValueError):
                return _erro(_("Procedimento não encontrado."),
                             "procedimento_invalido")
        else:
            procedimentos = Proc.search(
                [("active", "=", True)], limit=LIMITE_HISTORICO)

        if not procedimentos:
            return _erro(_("Procedimento não encontrado."),
                         "procedimento_invalido")

        return {"ok": True,
                "precos": [Copart.gz_preco_para(paciente, p)
                           for p in procedimentos]}

    @http.route("/api/clinica/cobrancas", type="jsonrpc", auth="public",
                methods=["POST"], csrf=False)
    def cobrancas(self, token=None, **kw):
        """O que foi cobrado, o que o convênio cobriu, e o que está aberto.

        **`beneficio_ano` vai junto de propósito.** O associado paga a
        mensalidade todo mês e vê cada cobrança; o que ele não vê é o
        outro lado da conta. Sem esse número o app mostra só despesa, e
        o programa parece cobrança em vez de benefício — é o argumento
        que sustenta a renovação.

        Titular vê as dos dependentes: a fatura sai no nome dele, e uma
        lista que mostrasse só as próprias esconderia justamente o que
        ele precisa pagar.
        """
        paciente = _paciente(token)
        if not paciente:
            return _erro(_("Sessão expirada."), "token_invalido")

        env = request.env
        familia = [paciente.id] + paciente.gz_dependente_ids.ids
        # Hoje e o começo do ano no fuso da FILIAL (a do cadastro do
        # paciente; sem ela, a da requisição) — `context_today` usava o do
        # usuário público. O corte do ano é a meia-noite LOCAL de 01/01: o
        # 01/01 00:00 UTC de antes é 21h da véspera em Brasília, e o
        # atendimento da noite de 31/12 entrava no benefício do ano novo.
        # `sudo()`: o fuso mora no parceiro da empresa, que o usuário
        # público não lê.
        empresa = (paciente.company_id or env.company).sudo()
        hoje = empresa._gz_hoje()
        inicio_ano = empresa._gz_fuso().localize(
            datetime(hoje.year, 1, 1)).astimezone(pytz.UTC).replace(
            tzinfo=None)

        faturas = env["account.move"].sudo().search([
            ("partner_id", "in", familia),
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
        ], order="invoice_date desc", limit=LIMITE_HISTORICO)

        consultas = env["gz.clinica.consulta"].sudo().search([
            ("paciente_id", "in", familia),
            ("procedimento_ids", "!=", False),
        ], order="data_hora desc", limit=LIMITE_HISTORICO)

        # `_read_group` e não laço somando: a família pode ter centenas
        # de atendimentos no ano, e carregar todos para exibir um total
        # seria consulta por registro na tela que o app abre primeiro.
        agregado = env["gz.clinica.consulta"].sudo()._read_group(
            [("paciente_id", "in", familia),
             ("data_hora", ">=", inicio_ano),
             ("valor_beneficio_total", ">", 0)],
            groupby=[],
            aggregates=["valor_beneficio_total:sum", "__count"])
        beneficio_ano, atendimentos_ano = (
            agregado[0] if agregado else (0.0, 0))

        return {
            "ok": True,
            "resumo": {
                "ano": hoje.year,
                "beneficio_ano": beneficio_ano or 0.0,
                "atendimentos_ano": atendimentos_ano or 0,
                "em_aberto": sum(faturas.mapped("amount_residual")),
            },
            "faturas": [{
                "id": f.id,
                "numero": f.name,
                "data": str(f.invoice_date) if f.invoice_date else None,
                "vencimento": (str(f.invoice_date_due)
                               if f.invoice_date_due else None),
                "total": f.amount_total,
                "em_aberto": f.amount_residual,
                "situacao": f.payment_state,
                "vencida": bool(f.invoice_date_due
                                and f.invoice_date_due < hoje
                                and f.amount_residual),
                "de": f.partner_id.name,
            } for f in faturas],
            "atendimentos": [{
                "id": c.id,
                "data": str(c.data_hora) if c.data_hora else None,
                "paciente": c.paciente_id.name,
                "profissional": c.profissional_id.name,
                "total": c.valor_total,
                "beneficio": c.valor_beneficio_total,
                "faturado": bool(c.fatura_id),
                "procedimentos": [{
                    "procedimento": p.procedimento_id.name,
                    "quantidade": p.quantidade,
                    "valor_particular": p.valor_particular,
                    "valor_associado": p.valor_associado,
                    "valor_beneficio": p.valor_beneficio,
                    "tipo": p.tipo_valor,
                } for p in c.procedimento_ids],
            } for c in consultas],
        }

    @http.route("/api/clinica/avaliar", type="jsonrpc", auth="public",
                methods=["POST"], csrf=False)
    def avaliar(self, token=None, consulta_id=None, nota=None,
                comentario="", **kw):
        paciente = _paciente(token)
        if not paciente:
            return _erro(_("Sessão expirada."), "token_invalido")

        consulta = request.env["gz.clinica.consulta"].sudo().browse(
            int(consulta_id or 0)).exists()
        if not consulta or consulta.paciente_id != paciente:
            return _erro(_("Consulta não encontrada."), "nao_encontrada")
        if consulta.estado != "finalizada":
            return _erro(_("Só é possível avaliar atendimento concluído."),
                         "estado_invalido")

        try:
            valor = int(nota)
        except (TypeError, ValueError):
            return _erro(_("Nota inválida."), "nota_invalida")
        if not 0 <= valor <= 10:
            return _erro(_("A nota vai de 0 a 10."), "nota_invalida")

        # Delega ao modelo: o app, o WhatsApp e a recepção usam o mesmo
        # caminho, e é ele que trata faixa, chatter e alerta de detrator.
        # Escrever no campo direto pularia tudo isso.
        if not consulta.gz_registrar_avaliacao(valor, comentario):
            return _erro(_("Não foi possível registrar a avaliação."),
                         "erro_interno")
        return {"ok": True, "mensagem": _("Obrigado pela avaliação!")}
