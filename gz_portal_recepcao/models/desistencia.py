# -*- coding: utf-8 -*-
"""O **pedido de desistência ou de cancelamento** registrado pela recepção (A3; F6; parecer 08,
POP-11 e POP-12).

A área **não cancela nada** (F6: o cancelamento é presencial, com o gestor, no Odoo). O que ela faz
é a PROVA de quando o associado pediu: data e hora do pedido, o canal (balcão, telefone, WhatsApp),
quem atendeu e se o pedido está dentro dos 7 dias da assinatura (CDC art. 49: a desistência nos 7
dias é sem multa). O registro vira:

* uma **atividade** para cada responsável do autoatendimento da unidade (no próprio registro, que o
  gestor abre no Odoo), com o prazo de 1 dia útil na desistência e de 2 dias úteis no cancelamento
  (o gestor conclui no Odoo: "Cancelar contrato" com a data do pedido; dentro dos 7 dias, sem
  multa);
* uma **nota** no registro, no contato do titular e, havendo, no pedido em andamento.

O registro é IMUTÁVEL (nasce só pelo servidor; a única gravação depois é a do próprio Odoo nas
mensagens e atividades) e não se apaga: é o que prova a data do pedido.

**Os 7 dias** contam do dia seguinte à assinatura do contrato de adesão (o termo assinado no sistema
novo); se a aprovação (a data de adesão do vínculo) foi depois, contam dela — a regra mais
favorável ao associado (POP-12; DECISÃO A VALIDAR com o jurídico). Sem assinatura digital no
sistema (contrato em papel, de antes do autoatendimento): contam da adesão, e a nota diz que o
gestor confere.
"""
from datetime import datetime, time, timedelta

import pytz

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_clinica.models.gz_marcas import gz_marca
from odoo.addons.gz_clinica.models.gestor_caixa import TIPO_GESTOR
from odoo.addons.gz_clinica_adesao.models.adesao import so_digitos
from odoo.addons.gz_clinica_adesao.models.edicao import ESTADOS_ABERTOS
from odoo.addons.gz_clinica_adesao.models.higiene import primeiro_nome_seguro, sem_invisiveis

CANAIS = [("balcao", "No balcão"), ("telefone", "Por telefone"), ("whatsapp", "Pelo WhatsApp"),
          ("outro", "Outro (e-mail, carta)")]
TIPOS = [("desistencia", "Desistência (até 7 dias da assinatura)"),
         ("cancelamento", "Cancelamento")]
DIAS_DESISTENCIA = 7
#: o pedido registrado pode ser de antes (a ligação de manhã, registrada à tarde), não do futuro
DIAS_PARA_TRAS = 7
#: SEG-2 (obra 2011, onda 1, tarefa D; D7 do dono: "isenção de multa só o gestor"): a data do pedido
#: é DECLARADA pela recepção. A isenção que depender de uma data anterior a "agora − 1 h" não vale
#: sozinha (dono, 24/11 15:34): o termo de cancelamento traz as duas situações (confirmada, sem
#: multa; não confirmada, a multa) e a multa espera a decisão do gestor (V4, `saida.py` `_gz_multa`).
#: A data de agora segue livre.
TOLERANCIA_RETROATIVO = timedelta(hours=1)
ATENDEU_MAX = 80
#: campos que o Odoo grava sozinho num registro com mensagens e atividades
CAMPOS_DO_ODOO = ("message_main_attachment_id", "activity_ids", "message_ids",
                  "message_follower_ids", "website_message_ids", "message_partner_ids")
#: FR8: a reversão da retenção (gravada só pelo servidor, com a marca)
CAMPOS_RETENCAO = ("retencao_resultado", "revertido_em", "revertido_por_id")
MARCA_RETENCAO = "gz_rc_retencao"
TEXTO_CONCLUSAO = ("O cancelamento é concluído na unidade, com o termo assinado pelo titular "
                   "(\"Alterar dependentes ou editar contrato\"); dentro dos 7 dias da assinatura, sem multa.")



def _cpf_inteiro(cpf):
    """FR6 (dono, 24/10): a área mostra o CPF inteiro."""
    from .consultas import cpf_formatado
    return cpf_formatado(cpf)

class GzRecepcaoDesistencia(models.Model):
    _name = "gz.recepcao.desistencia"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _description = "Gestão de Contratos: pedido de desistência ou cancelamento (registro)"
    _order = "id desc"

    name = fields.Char("Número", readonly=True, copy=False, default="/")
    empresa_id = fields.Many2one("res.company", "Unidade", required=True, readonly=True,
                                 index=True)
    tipo = fields.Selection(TIPOS, "O que foi pedido", required=True, readonly=True)
    data_pedido = fields.Datetime("Quando o associado pediu", required=True, readonly=True,
                                  index=True)
    canal = fields.Selection(CANAIS, "Canal", required=True, readonly=True)
    atendeu_nome = fields.Char("Quem atendeu", readonly=True)
    usuario_id = fields.Many2one("res.users", "Registrado por", readonly=True,
                                 ondelete="restrict")
    usuario_nome = fields.Char("Registrado por (nome na hora)", readonly=True)
    vinculo_id = fields.Many2one("gz.clinica.paciente.convenio", "Contrato (titular)",
                                 readonly=True, index=True, ondelete="restrict")
    pedido_id = fields.Many2one("gz.clinica.adesao", "Pedido em andamento", readonly=True,
                                index=True, ondelete="set null")
    titular_id = fields.Many2one("res.partner", "Titular", readonly=True, ondelete="restrict")
    titular_nome = fields.Char("Titular (nome na hora)", readonly=True)
    assinatura_em = fields.Datetime("Contrato assinado em", readonly=True,
                                    help="A assinatura do contrato de adesão no sistema novo.")
    adesao_em = fields.Date("Adesão (aprovação) em", readonly=True)
    prazo_7_dias = fields.Date("Os 7 dias vão até", readonly=True)
    dentro_7_dias = fields.Boolean("Dentro dos 7 dias", readonly=True)

    # ── imutável ────────────────────────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise UserError(_("O pedido de cancelamento é registrado só pela Gestão de Contratos."))
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = self.env["ir.sequence"].sudo().next_by_code(
                    "gz.recepcao.desistencia") or "/"
        return super().create(vals_list)

    # FR8 (conselho, 24/10): a ligação de retenção é feita DEPOIS do registro; "Manteve o contrato"
    # grava a reversão aqui (só pelo servidor, com a marca, uma vez) — a data do pedido não muda.
    retencao_resultado = fields.Selection([("manteve", "Manteve o contrato")],
                                          "Retenção", readonly=True)
    revertido_em = fields.Datetime("Manteve o contrato em", readonly=True)
    revertido_por_id = fields.Many2one("res.users", "Reversão registrada por", readonly=True,
                                       ondelete="restrict")

    def write(self, vals):
        livres = set(CAMPOS_DO_ODOO)
        if gz_marca(self.env, MARCA_RETENCAO) and not any(self.mapped("retencao_resultado")):
            livres |= set(CAMPOS_RETENCAO)
        if set(vals) - livres:
            raise UserError(_("O pedido de cancelamento registrado não muda: é a prova da data em "
                              "que o associado pediu."))
        return super().write(vals)

    def unlink(self):
        raise UserError(_("O pedido de cancelamento registrado não se apaga."))

    # ── quem pede ──────────────────────────────────────────────────────
    @api.model
    def _gz_achar(self, unidade, cpf):
        """{"vinculo", "pedido", "erro"} — o CONTRATO ativo (vínculo de titular de um convênio da
        unidade) ou o PEDIDO em andamento da unidade com este CPF. Dependente: o cancelamento é do
        titular."""
        digitos = so_digitos(cpf if isinstance(cpf, str) else "")
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        Adesao = self.env["gz.clinica.adesao"]
        vazio = {"vinculo": Vinculo.browse(), "pedido": Adesao.browse(), "erro": ""}
        if len(digitos) != 11:
            return dict(vazio, erro=_("Digite o CPF completo do titular."))
        formas = [digitos, "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:])]
        convenios = self.env["gz.recepcao.contrato"]._gz_convenios(unidade)
        vinculos = Vinculo.sudo().search([("paciente_id.vat", "in", formas),
                                          ("convenio_id", "in", convenios.ids),
                                          ("ativo", "=", True)], order="id desc")
        titular = vinculos.filtered(lambda v: v.tipo_titularidade == "titular")[:1]
        pedido = Adesao.sudo().search([("cpf", "=", digitos), ("company_id", "=", unidade.id),
                                       ("estado", "in", ESTADOS_ABERTOS)], order="id desc",
                                      limit=1)
        if not titular and vinculos:
            return dict(vazio, erro=_("Este CPF é de um dependente. O cancelamento é pedido pelo "
                                      "titular; para tirar um dependente, use \"Editar "
                                      "contrato\" do titular."))
        if not titular and not pedido:
            return dict(vazio, erro=_("Não encontramos contrato ativo nem pedido em andamento com "
                                      "este CPF em %s.") % unidade._gz_adesao_nome_unidade())
        return dict(vazio, vinculo=titular, pedido=pedido)

    @api.model
    def _gz_assinatura(self, vinculo, pedido):
        """(quando o contrato de adesão foi assinado, data da adesão) — o que conta os 7 dias."""
        if vinculo and vinculo.sudo()._gz_recebeu_por_transferencia():
            # O2B (SEG-4): o novo titular de uma transferência não ganha os 7 dias de um contrato
            # novo (a adesão dele como dependente pode ser de ontem): conta o início da família
            return False, vinculo.sudo().data_inicio_contrato
        assinado = self.env["gz.contrato"]
        if vinculo:
            assinado = self.env["gz.recepcao.editar"]._gz_contrato_assinado(vinculo)
        if not assinado and pedido:
            assinado = pedido._gz_termos_todos().filtered(
                lambda c: c.estado == "assinado" and c._gz_eh_adesao()).sorted("id")[-1:]
        quando = assinado.data_assinatura or (assinado.request_id.data_conclusao
                                              if assinado else False)
        return quando or False, (vinculo.data_adesao if vinculo else False)

    @api.model
    def _gz_prazo(self, unidade, assinatura_em, adesao_em):
        """O último dia dos 7 (na data da unidade), ou False sem base nenhuma."""
        fuso = pytz.timezone(unidade.partner_id.tz or "America/Sao_Paulo")
        bases = []
        if assinatura_em:
            bases.append(pytz.utc.localize(assinatura_em).astimezone(fuso).date())
        if adesao_em:
            bases.append(adesao_em)
        return (max(bases) + timedelta(days=DIAS_DESISTENCIA)) if bases else False

    @api.model
    def _gz_quando(self, unidade, data, hora):
        """O momento do pedido (UTC, sem fuso) a partir da data e hora DA UNIDADE digitadas; vazio
        = agora. Nem no futuro, nem mais de 7 dias para trás."""
        fuso = pytz.timezone(unidade.partner_id.tz or "America/Sao_Paulo")
        agora = fields.Datetime.now()
        if not data and not hora:
            return agora
        try:
            dia = fields.Date.to_date(data)
            hh, mm = (int(x) for x in (hora or "00:00").split(":")[:2])
            local = fuso.localize(datetime.combine(dia, time(hh, mm)))
        except (TypeError, ValueError):
            raise UserError(_("Confira a data e a hora do pedido.")) from None
        momento = local.astimezone(pytz.utc).replace(tzinfo=None)
        if momento > agora + timedelta(minutes=5):
            raise UserError(_("A data e a hora do pedido não podem ser no futuro."))
        if momento < agora - timedelta(days=DIAS_PARA_TRAS):
            raise UserError(_("Pedido de mais de 7 dias atrás: registre com o gestor."))
        return momento

    @api.model
    def _gz_retroativo(self, momento, agora=None):
        """SEG-2: o momento do pedido é anterior a "agora − 1 h" (a data foi declarada para trás)?"""
        agora = agora or fields.Datetime.now()
        return bool(momento and momento < agora - TOLERANCIA_RETROATIVO)

    @api.model
    def _gz_previa(self, unidade, cpf, data=None, hora=None, canal=None, atendeu=None):
        """O que a confirmação mostra (nada gravado): {"titular", "cpf", "assinado", "prazo",
        "dentro", "tipo", "quando", "erro", ...}."""
        achado = self._gz_achar(unidade, cpf)
        if achado["erro"]:
            return {"erro": achado["erro"]}
        try:
            momento = self._gz_quando(unidade, data, hora)
        except UserError as erro:
            return {"erro": str(erro.args[0])}
        if canal not in dict(CANAIS):
            return {"erro": _("Escolha por onde o associado pediu.")}
        vinculo, pedido = achado["vinculo"], achado["pedido"]
        assinatura_em, adesao_em = self._gz_assinatura(vinculo, pedido)
        prazo = self._gz_prazo(unidade, assinatura_em, adesao_em)
        fuso = pytz.timezone(unidade.partner_id.tz or "America/Sao_Paulo")
        dia_pedido = pytz.utc.localize(momento).astimezone(fuso)
        dentro = bool(prazo and dia_pedido.date() <= prazo) or (bool(pedido) and not vinculo)
        pessoa = vinculo.paciente_id if vinculo else pedido.titular_id
        nome = (vinculo.paciente_id.name if vinculo else (pedido.t_nome or pedido.titular_id.name)) \
            or ""
        return {"erro": "", "vinculo": vinculo, "pedido": pedido, "titular": pessoa,
                "nome": nome, "primeiro": primeiro_nome_seguro(nome),
                "cpf": _cpf_inteiro(so_digitos(cpf)), "momento": momento,
                "quando": dia_pedido.strftime("%d/%m/%Y às %H:%M"),
                "assinatura_em": assinatura_em, "adesao_em": adesao_em, "prazo": prazo,
                "prazo_texto": prazo.strftime("%d/%m/%Y") if prazo else "",
                "dentro": dentro, "tipo": "desistencia" if dentro else "cancelamento",
                "retroativo": self._gz_retroativo(momento),
                "sem_assinatura": not assinatura_em, "canal": canal,
                "canal_texto": dict(CANAIS)[canal],
                "atendeu": self._gz_atendeu(atendeu),
                "em_andamento": bool(pedido) and not vinculo}

    @api.model
    def _gz_atendeu(self, texto):
        texto = " ".join(sem_invisiveis(texto if isinstance(texto, str) else "").split())
        return texto[:ATENDEU_MAX] or (self.env.user.sudo().name or "")

    # ── registrar (o ato) ──────────────────────────────────────────────
    @api.model
    def _gz_registrar(self, ator, cpf, data, hora, canal, atendeu, codigo):
        """{"ok", "repetido", "erro", "registro"} — com o código de ato, num savepoint."""
        Ato = self.env["gz.recepcao.ato"]
        Log = self.env["gz.recepcao.log"]
        if not Ato._gz_valido(codigo):
            return {"ok": False, "repetido": False, "erro": "Recarregue a página e tente de novo."}
        unidade = ator.unidade
        try:
            with self.env.cr.savepoint():
                if not Ato._gz_marcar(codigo, "registrou_cancelamento"):
                    return {"ok": True, "repetido": True, "erro": "", "registro": self.browse()}
                previa = self._gz_previa(unidade, cpf, data, hora, canal, atendeu)
                if previa["erro"]:
                    raise UserError(previa["erro"])
                registro = self._gz_criar(unidade, previa)
                Log._gz_registrar("registrou_cancelamento", empresa=unidade,
                                  pedido=previa["pedido"] or None, campo=registro.name)
        except UserError as erro:
            from .acoes import texto_do_erro
            return {"ok": False, "repetido": False, "erro": texto_do_erro(erro)}
        return {"ok": True, "repetido": False, "erro": "", "registro": registro}

    @api.model
    def _gz_criar(self, unidade, previa):
        usuario = self.env.user
        registro = self.sudo().create({
            "empresa_id": unidade.id, "tipo": previa["tipo"], "data_pedido": previa["momento"],
            "canal": previa["canal"], "atendeu_nome": previa["atendeu"],
            "usuario_id": usuario.id, "usuario_nome": usuario.sudo().name,
            "vinculo_id": previa["vinculo"].id or False, "pedido_id": previa["pedido"].id or False,
            "titular_id": previa["titular"].id or False, "titular_nome": previa["nome"],
            "assinatura_em": previa["assinatura_em"], "adesao_em": previa["adesao_em"],
            "prazo_7_dias": previa["prazo"], "dentro_7_dias": previa["dentro"]})
        frase = registro._gz_frase(previa)
        registro.message_post(body=frase, subtype_xmlid="mail.mt_note",
                              author_id=usuario.partner_id.id)
        if previa["titular"]:
            previa["titular"].sudo().with_context(gz_registro_clinico=True).message_post(
                body=frase, subtype_xmlid="mail.mt_note", author_id=usuario.partner_id.id)
        if previa["pedido"]:
            previa["pedido"].sudo()._message_log(body=frase, message_type="comment")
        prazo_dias = 1 if previa["dentro"] else 2
        # obra 0811 (CD-14): o dia DA UNIDADE — o `context_today` usava o fuso de quem registra (sem
        # fuso, UTC): das 21h às 24h de Brasília o prazo saía um dia depois
        limite = unidade._gz_hoje() + timedelta(days=prazo_dias)
        resumo = (_("Desistência nos 7 dias — %s (sem multa)") if previa["dentro"]
                  else _("Pedido de cancelamento — %s")) % (previa["primeiro"] or previa["nome"])
        for responsavel in unidade._gz_adesao_responsaveis():
            registro.activity_schedule(TIPO_GESTOR, summary=resumo,
                                       note=frase, user_id=responsavel.id,
                                       date_deadline=limite)
        return registro

    def _gz_quando_local(self):
        self.ensure_one()
        fuso = pytz.timezone(self.empresa_id.partner_id.tz or "America/Sao_Paulo")
        return pytz.utc.localize(self.data_pedido).astimezone(fuso).strftime("%d/%m/%Y às %H:%M")

    def _gz_frase(self, previa):
        """A nota do registro (e do contato e do pedido): o que foi pedido, quando, por onde, quem
        atendeu, os 7 dias — e que nada foi cancelado."""
        self.ensure_one()
        if previa["em_andamento"]:
            sete = _("O pedido %s ainda está em andamento (não aprovado): o gestor encerra com o "
                     "motivo \"arrependimento\".") % previa["pedido"].name
        elif previa["dentro"]:
            sete = _("Dentro dos 7 dias da assinatura (até %s): sem multa.") % previa["prazo_texto"]
        elif previa["prazo"]:
            sete = _("Fora dos 7 dias da assinatura (terminaram em %s).") % previa["prazo_texto"]
        else:
            sete = _("Sem data de assinatura no sistema: o gestor confere o prazo.")
        if previa.get("retroativo") and previa["dentro"] and not previa["em_andamento"]:
            # SEG-2: a data para trás é declarada; a isenção que depender dela é do gestor
            sete += " " + _("(Data anterior a agora: se só ela deixar o pedido dentro dos 7 dias, "
                            "o termo de cancelamento traz as duas situações — confirmada a data, "
                            "sem multa; não confirmada, a multa — e o gestor decide antes de "
                            "qualquer cobrança.)")
            if previa.get("canal") == "whatsapp":
                sete += " " + _("Guarde o print da mensagem: ele vai junto com o termo assinado.")
        if previa["sem_assinatura"] and previa["prazo"] and not previa["em_andamento"]:
            sete += " " + _("(Contrato sem assinatura digital no sistema: os 7 dias contam da "
                            "adesão; o gestor confere.)")
        return Markup(_("<b>%(tipo)s registrado na Gestão de Contratos</b> (%(n)s): o associado "
                        "pediu em %(q)s, %(c)s; atendeu %(a)s; registrado por %(u)s. %(s)s "
                        "<b>Nada foi cancelado:</b> %(conclusao)s")) % {
            "tipo": escape(_("Pedido de desistência") if previa["dentro"]
                           else _("Pedido de cancelamento")),
            "n": escape(self.name), "q": escape(previa["quando"]),
            "c": escape(previa["canal_texto"].lower()), "a": escape(previa["atendeu"]),
            "u": escape(self.env.user.sudo().name or ""), "s": escape(sete),
            "conclusao": escape(TEXTO_CONCLUSAO)}


class GzClinicaVinculoJanelaDoTermo(models.Model):
    """CLI-5 (pacote 0811p, Q7): a janela dos 7 dias do backend (`gz_clinica`,
    `_gz_janela_desistencia`, dentro de `gz_calcular_multa`) é a DESTA área — a assinatura do termo
    de adesão (`_gz_assinatura`) ou a adesão, pelo mesmo `_gz_prazo` do pedido de desistência e do
    termo de saída. Uma regra só: o backend e a Gestão de Contratos não discordam sobre quem está
    dentro dos 7 dias."""
    _inherit = "gz.clinica.paciente.convenio"

    def _gz_assinatura_da_adesao(self):
        self.ensure_one()
        assinatura_em, _adesao = self.env["gz.recepcao.desistencia"].sudo()._gz_assinatura(
            self.sudo(), self.env["gz.clinica.adesao"])
        return assinatura_em or super()._gz_assinatura_da_adesao()

    def _gz_janela_desistencia(self, dia):
        self.ensure_one()
        vinculo = self.sudo()
        # O2B (SEG-4): quem recebeu a família por transferência não ganha os 7 dias de um contrato
        # novo — a regra do núcleo (`gz_clinica`, `vinculo_transferencia.py`) conta da família
        if vinculo._gz_recebeu_por_transferencia():
            return super()._gz_janela_desistencia(dia)
        unidade = vinculo.convenio_id.convenio_company_id or self.env.company
        prazo = self.env["gz.recepcao.desistencia"].sudo()._gz_prazo(
            unidade, vinculo._gz_assinatura_da_adesao(), vinculo.data_adesao)
        dia = fields.Date.to_date(dia) if dia else False
        return {"prazo": prazo, "dentro": bool(prazo and dia and dia <= prazo)}
