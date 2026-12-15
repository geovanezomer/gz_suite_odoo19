# -*- coding: utf-8 -*-
"""Falecimento, CPF completado e "pode receber mensagem" (obra 0811, lote N1a — PLANO §3.3).

**Falecimento (Q8, O4, SEG-10).** Quem está no balcão REGISTRA (`_gz_registrar_falecimento`): as
mensagens para a PESSOA param na hora (`gz_msg_suspensa_em`) e os responsáveis da unidade recebem a
tarefa "Confirmar falecimento" com prazo de 5 dias úteis. Só o gestor CONFIRMA
(`_gz_confirmar_falecimento`: `falecido` e `data_falecimento`, os campos que já existiam) ou DESFAZ
(`_gz_falecimento_nao_confirmado`); fora desses dois, os campos não mudam (a guarda do `write`, com a
marca `gz_falecimento`), e na ficha ficam só leitura (SEG-10). Sem confirmação no prazo e SEM a
certidão anexada, as mensagens voltam sozinhas e fica registrado (a rotina): um registro falso não
cala um associado vivo, e um novo registro depois disso é só do gestor. COM a certidão anexada
(decisão Q8 — "a família não pode receber cobrança no WhatsApp de quem faleceu"; conselho V3,
ENG-01), a rotina não devolve nada: as mensagens só voltam pelo "Não é falecimento" do gestor. Por PESSOA, nunca por número (Q-B2): o cônjuge com o
mesmo celular continua recebendo.

**Pode receber mensagem (`_gz_recebe_mensagens`).** A pergunta que TODO canal de envio ao associado
faz antes de mandar (BUG-08): falso se falecido ou com as mensagens suspensas.

**CPF completado (Q5, BUG-09).** O dependente sem CPF (a criança que tirou o documento) ganha o CPF
no balcão, com a foto do documento, sem aditivo (`_gz_completar_cpf`): só com o CPF vazio, nunca o
de outro cadastro — nem quando duas completações do mesmo CPF correm juntas (o índice único).
"""
import base64
import binascii

import pytz
from markupsafe import Markup
from psycopg2 import errors as pg_errors

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import plaintext2html

from odoo.addons.gz_base import dias_uteis

from .contato import cpf_formatado, cpf_valido, primeiro_nome, so_digitos
from .contato_troca import _autor_gestor
from .gestor_caixa import TIPO_GESTOR
from .gz_marcas import MARCA, gz_marca

#: a marca do servidor da suspensão por falecimento (`gz_marcas.py`)
MARCA_FALECIMENTO = "gz_falecimento"
CAMPOS_FALECIMENTO = frozenset({"gz_msg_suspensa_em", "gz_msg_suspensa_por_id",
                                "gz_falecimento_informado", "gz_falecimento_certidao_id",
                                "gz_falecimento_unidade_id"})
#: o falecimento confirmado (os campos que já existiam): só mudam com a mesma marca, pelos dois
#: métodos do gestor (SEG-10)
CAMPOS_OBITO = ("falecido", "data_falecimento")
DIAS_UTEIS_CONFIRMAR = 5
RESUMO_CONFIRMAR = "Confirmar falecimento"
RESUMO_NAO_CONFIRMADO = "Falecimento não confirmado: as mensagens voltaram"


#: Q9 (11/11/2026): a função única do gz_base (calendário civil, com os feriados nacionais) — antes,
#: uma cópia "segunda a sexta" que punha o fim do prazo num feriado
somar_dias_uteis = dias_uteis.somar_dias_uteis


class ResPartnerEventos(models.Model):
    _inherit = "res.partner"

    gz_msg_suspensa_em = fields.Datetime(
        "Mensagens suspensas em", readonly=True, copy=False,
        help="Falecimento informado no balcão: nenhuma mensagem vai a esta pessoa até o gestor "
             "decidir. Sem a certidão anexada, as mensagens voltam se o prazo de 5 dias úteis "
             "vencer sem confirmação; com a certidão, só pelo \"Não é falecimento\" do gestor.")
    gz_msg_suspensa_por_id = fields.Many2one("res.users", "Suspensas por", readonly=True,
                                             copy=False, ondelete="set null")
    gz_falecimento_informado = fields.Date(
        "Falecimento informado", readonly=True, copy=False,
        help="A data do falecimento informada no balcão (o gestor confirma).")
    gz_falecimento_unidade_id = fields.Many2one("res.company", "Falecimento informado na unidade",
                                                readonly=True, copy=False, ondelete="set null")
    gz_falecimento_certidao_id = fields.Many2one(
        "ir.attachment", "Certidão de óbito", readonly=True, copy=False, ondelete="set null",
        groups="gz_clinica.group_gestor,base.group_system")
    # SEG-10: o falecimento confirmado só muda pelos botões do gestor (a guarda do `write`); na
    # ficha, só leitura. Fora da cópia: duplicar um contato não duplica o falecimento.
    falecido = fields.Boolean(
        readonly=True, copy=False,
        help="Indica óbito: a idade para de contar na data do falecimento e o nome ganha "
             "(falecido). O prontuário é preservado. Só o gestor marca (\"Confirmar "
             "falecimento\") ou desfaz; o balcão registra o falecimento informado.")
    data_falecimento = fields.Date(readonly=True, copy=False)
    gz_cpf_completado_em = fields.Datetime(
        "CPF completado em", readonly=True, copy=False,
        help="O CPF estava vazio e foi completado no balcão, com a foto do documento.")

    # Duas completações do MESMO CPF ao mesmo tempo: a conferência em Python não enxerga a outra
    # (o Odoo roda em REPEATABLE READ — `odoo/sql_db.py` —, e uma trava não muda a foto do banco
    # que a transação já tirou). O índice único decide no banco: a segunda grava e recebe o erro.
    _gz_cpf_completado_unico = models.UniqueIndex(
        "(regexp_replace(vat, '\\D', '', 'g')) WHERE gz_cpf_completado_em IS NOT NULL",
        "Este CPF já está em outro cadastro. Confira o documento.")

    # ── A suspensão e o falecimento só mudam pelo servidor ───────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        marcado = gz_marca(self.env, MARCA_FALECIMENTO)
        if not marcado:
            if any(CAMPOS_FALECIMENTO & set(vals) for vals in vals_list):
                self._gz_recusar_suspensao_por_fora()
            if any(vals.get(campo) for vals in vals_list for campo in CAMPOS_OBITO):
                self._gz_recusar_obito_por_fora()
        parceiros = super().create(vals_list)
        if not marcado:
            # o que entrou por `default_*` no contexto também conta
            criados = parceiros.sudo()
            if criados.filtered(lambda p: p.gz_msg_suspensa_em or p.gz_falecimento_informado):
                self._gz_recusar_suspensao_por_fora()
            if criados.filtered(lambda p: p.falecido or p.data_falecimento):
                self._gz_recusar_obito_por_fora()
        return parceiros

    def write(self, vals):
        if not gz_marca(self.env, MARCA_FALECIMENTO):
            if CAMPOS_FALECIMENTO & set(vals):
                self._gz_recusar_suspensao_por_fora()
            if self._gz_obito_muda(vals):
                self._gz_recusar_obito_por_fora()
        return super().write(vals)

    def _gz_obito_muda(self, vals):
        """Este `write` MUDA `falecido` ou `data_falecimento` de algum destes contatos? Gravar o
        mesmo valor (uma importação com a coluna "Falecido" em branco) não é mudar."""
        if not any(campo in vals for campo in CAMPOS_OBITO):
            return False
        data = fields.Date.to_date(vals.get("data_falecimento"))
        for pessoa in self.sudo():
            if "falecido" in vals and bool(vals["falecido"]) != pessoa.falecido:
                return True
            if "data_falecimento" in vals and data != (pessoa.data_falecimento or None):
                return True
        return False

    def _gz_recusar_suspensao_por_fora(self):
        raise UserError(self.env._(
            "O falecimento informado e a suspensão das mensagens só mudam pelo registro do "
            "falecimento (e o gestor confirma)."))

    def _gz_recusar_obito_por_fora(self):
        raise UserError(self.env._(
            "O falecimento só é confirmado (ou desfeito) pelo gestor, nos botões do contato. No "
            "balcão, registre o falecimento informado."))

    # ── "Juntar contatos" não apaga o falecimento ─────────────────────────────────────────────
    def _gz_grau_falecimento(self):
        """3: falecimento confirmado; 2: mensagens suspensas agora; 1: só o informado (as
        mensagens já voltaram — 8a); 0: nenhum. Juntar não pode descer o grau."""
        self.ensure_one()
        pessoa = self.sudo()
        if pessoa.falecido or pessoa.data_falecimento:
            return 3
        if pessoa.gz_msg_suspensa_em:
            return 2
        return 1 if pessoa.gz_falecimento_informado else 0

    def _gz_contato_conferir_juncao(self, origens):
        """O "Juntar contatos" do Odoo não leva campo `copy=False` (`_update_values`) e apaga as
        origens: juntar o cadastro do falecimento (confirmado ou informado) num que não tem
        apagaria o falecimento em silêncio — e o destino voltaria a receber mensagens. Recusa
        quando uma origem tem mais falecimento que o destino: junte no cadastro do falecimento."""
        super()._gz_contato_conferir_juncao(origens)
        grau_destino = self._gz_grau_falecimento()
        for origem in origens:
            if origem._gz_grau_falecimento() > grau_destino:
                raise UserError(self.env._(
                    "%s tem falecimento registrado: juntar com um cadastro sem ele apagaria o "
                    "falecimento. Junte no cadastro do falecimento (ele é o que fica).",
                    origem.sudo().name))
        return True

    # ── Pode receber mensagem? ────────────────────────────────────────────────────────────────
    def _gz_recebe_mensagens(self):
        """Esta PESSOA pode receber mensagem (WhatsApp, e-mail, código, lembrete)? Falso se
        falecida ou com as mensagens suspensas por falecimento informado. Todo canal de envio ao
        associado pergunta isto antes de mandar."""
        self.ensure_one()
        pessoa = self.sudo()
        return not (pessoa.falecido or pessoa.gz_msg_suspensa_em)

    # ── Falecimento ───────────────────────────────────────────────────────────────────────────
    def _gz_registrar_falecimento(self, data, autor, unidade, certidao=None, nota=""):
        """O balcão informa o falecimento: suspende na hora as mensagens da PESSOA, guarda a data
        (e a certidão, se veio: um `ir.attachment` ou o arquivo em base64) e abre a tarefa
        "Confirmar falecimento" aos responsáveis da unidade, com prazo de 5 dias úteis. Não mexe
        em `falecido` (é o gestor quem confirma). `nota` (a frase de quem registra) vai só na
        tarefa, escapada. Devolve `{"ok": True, "prazo": date}`."""
        self.ensure_one()
        if not autor or not unidade:
            raise ValueError("autor e unidade são obrigatórios")
        pessoa = self.sudo()
        data = fields.Date.to_date(data) if data else False
        if not data:
            raise UserError(self.env._("Informe a data do falecimento."))
        hoje = unidade._gz_hoje()
        if data > hoje:
            raise UserError(self.env._("A data do falecimento não pode ser depois de hoje."))
        if pessoa.falecido:
            raise UserError(self.env._("O falecimento desta pessoa já está confirmado."))
        if pessoa.gz_falecimento_informado and not _autor_gestor(autor):
            # já informado e sem confirmação (esperando o gestor, ou as mensagens já voltaram
            # sozinhas): registrar de novo recomeçaria o prazo e calaria a pessoa outra vez
            raise UserError(self.env._(
                "Já há um falecimento informado para esta pessoa (data: %s), sem confirmação do "
                "gestor. Um novo registro só pelo gestor da unidade.",
                pessoa.gz_falecimento_informado.strftime("%d/%m/%Y")))
        anexo = pessoa._gz_anexo(certidao, self.env._("Certidão de óbito")) if certidao \
            else self.env["ir.attachment"]
        pessoa.with_context(**{MARCA_FALECIMENTO: MARCA}).write({
            "gz_msg_suspensa_em": fields.Datetime.now(), "gz_msg_suspensa_por_id": autor.id,
            "gz_falecimento_informado": data, "gz_falecimento_unidade_id": unidade.id,
            "gz_falecimento_certidao_id": anexo.id or False,
        })
        prazo = somar_dias_uteis(hoje, DIAS_UTEIS_CONFIRMAR)
        if anexo:
            # com a certidão, a rotina não devolve as mensagens (ENG-01): só o gestor desfaz
            texto = self.env._(
                "Falecimento de %(nome)s informado em %(hoje)s por %(autor)s (data do falecimento: "
                "%(data)s), com a certidão anexada. As mensagens para esta pessoa estão suspensas "
                "e só voltam se você usar \"Não é falecimento\". Confira a certidão e use "
                "\"Confirmar falecimento\" no contato até %(prazo)s.", nome=pessoa.name,
                hoje=hoje.strftime("%d/%m/%Y"), autor=autor.name, data=data.strftime("%d/%m/%Y"),
                prazo=prazo.strftime("%d/%m/%Y"))
        else:
            texto = self.env._(
                "Falecimento de %(nome)s informado em %(hoje)s por %(autor)s (data do falecimento: "
                "%(data)s). As mensagens para esta pessoa estão suspensas. Confira a certidão e use "
                "\"Confirmar falecimento\" no contato; sem confirmação até %(prazo)s, as mensagens "
                "voltam.", nome=pessoa.name, hoje=hoje.strftime("%d/%m/%Y"), autor=autor.name,
                data=data.strftime("%d/%m/%Y"), prazo=prazo.strftime("%d/%m/%Y"))
        corpo = plaintext2html(texto) + (plaintext2html(nota) if nota else Markup(""))
        for responsavel in unidade._gz_contato_responsaveis():
            pessoa.activity_schedule(TIPO_GESTOR, date_deadline=prazo,
                                     summary=self.env._(RESUMO_CONFIRMAR), note=corpo,
                                     user_id=responsavel.id)
        pessoa.with_context(gz_registro_clinico=True).message_post(
            body=Markup("<p>%s</p>") % self.env._(
                "Falecimento informado na unidade %(u)s por %(a)s (data: %(d)s). Mensagens "
                "suspensas até a confirmação do gestor (prazo: %(p)s).",
                u=unidade.name, a=autor.name, d=data.strftime("%d/%m/%Y"),
                p=prazo.strftime("%d/%m/%Y")),
            author_id=autor.partner_id.id, subtype_xmlid="mail.mt_note")
        return {"ok": True, "prazo": prazo}

    def _gz_confirmar_falecimento(self, autor, data=None):
        """O gestor (ou o administrador) confirma: `falecido` e `data_falecimento` (a data
        informada, ou `data`). As tarefas "Confirmar falecimento" se fecham."""
        self.ensure_one()
        if not _autor_gestor(autor):
            raise AccessError(self.env._("Confirmar o falecimento é do gestor da unidade."))
        pessoa = self.sudo()
        if pessoa.falecido:
            return True
        data = fields.Date.to_date(data) if data else pessoa.gz_falecimento_informado
        if not data:
            raise UserError(self.env._("Informe a data do falecimento."))
        pessoa.with_context(**{MARCA_FALECIMENTO: MARCA}).write(
            {"falecido": True, "data_falecimento": data})
        pessoa._gz_fechar_tarefas(self.env._("Falecimento confirmado por %s.", autor.name))
        pessoa.with_context(gz_registro_clinico=True).message_post(
            body=Markup("<p>%s</p>") % self.env._(
                "Falecimento confirmado por %(a)s (data: %(d)s).", a=autor.name,
                d=data.strftime("%d/%m/%Y")),
            author_id=autor.partner_id.id, subtype_xmlid="mail.mt_note")
        return True

    def _gz_registrar_e_confirmar_falecimento(self, data, autor, unidade, certidao=None):
        """O gestor (ou o administrador) registra E confirma de uma vez — sem depender da tela do
        balcão: `falecido`, `data_falecimento`, a unidade e a certidão (opcional: um
        `ir.attachment` solto ou o arquivo em base64), com a marca. As "Confirmar falecimento" que
        houver se fecham. Devolve True."""
        self.ensure_one()
        if not autor or not unidade:
            raise ValueError("autor e unidade são obrigatórios")
        if not _autor_gestor(autor):
            raise AccessError(self.env._("Confirmar o falecimento é do gestor da unidade."))
        pessoa = self.sudo()
        data = fields.Date.to_date(data) if data else False
        if not data:
            raise UserError(self.env._("Informe a data do falecimento."))
        if data > unidade._gz_hoje():
            raise UserError(self.env._("A data do falecimento não pode ser depois de hoje."))
        if pessoa.falecido:
            raise UserError(self.env._("O falecimento desta pessoa já está confirmado."))
        valores = {"falecido": True, "data_falecimento": data,
                   "gz_falecimento_unidade_id": unidade.id}
        if certidao:
            valores["gz_falecimento_certidao_id"] = pessoa._gz_anexo(
                certidao, self.env._("Certidão de óbito")).id
        pessoa.with_context(**{MARCA_FALECIMENTO: MARCA}).write(valores)
        pessoa._gz_fechar_tarefas(self.env._("Falecimento confirmado por %s.", autor.name))
        pessoa.with_context(gz_registro_clinico=True).message_post(
            body=Markup("<p>%s</p>") % self.env._(
                "Falecimento registrado e confirmado por %(a)s na unidade %(u)s (data: %(d)s)%(c)s.",
                a=autor.name, u=unidade.name, d=data.strftime("%d/%m/%Y"),
                c=self.env._(", com a certidão") if certidao else ""),
            author_id=autor.partner_id.id, subtype_xmlid="mail.mt_note")
        return True

    def _gz_falecimento_nao_confirmado(self, autor, motivo=""):
        """O gestor viu que não é falecimento: as mensagens voltam e o informado sai (fica no
        histórico do contato). Desfaz também o falecimento CONFIRMADO por engano — é a única
        saída para desmarcar `falecido` (SEG-10)."""
        self.ensure_one()
        if not _autor_gestor(autor):
            raise AccessError(self.env._("Esta decisão é do gestor da unidade."))
        pessoa = self.sudo()
        confirmado = pessoa.falecido or bool(pessoa.data_falecimento)
        if not (confirmado or pessoa.gz_msg_suspensa_em or pessoa.gz_falecimento_informado):
            return False
        pessoa.with_context(**{MARCA_FALECIMENTO: MARCA}).write({
            "falecido": False, "data_falecimento": False,
            "gz_msg_suspensa_em": False, "gz_msg_suspensa_por_id": False,
            "gz_falecimento_informado": False, "gz_falecimento_unidade_id": False})
        pessoa._gz_fechar_tarefas(self.env._("Não confirmado por %s.", autor.name))
        if confirmado:
            texto = self.env._(
                "Falecimento DESFEITO por %(a)s: o falecimento confirmado não vale mais e as "
                "mensagens voltaram.%(m)s", a=autor.name, m=(" " + motivo) if motivo else "")
        else:
            texto = self.env._(
                "Falecimento informado NÃO confirmado por %(a)s. As mensagens voltaram.%(m)s",
                a=autor.name, m=(" " + motivo) if motivo else "")
        pessoa.with_context(gz_registro_clinico=True).message_post(
            body=Markup("<p>%s</p>") % texto, author_id=autor.partner_id.id,
            subtype_xmlid="mail.mt_note")
        return True

    def _gz_fechar_tarefas(self, retorno):
        self.ensure_one()
        tarefas = self.sudo().activity_ids.filtered(
            lambda a: a.summary == self.env._(RESUMO_CONFIRMAR))
        if tarefas:
            tarefas.action_feedback(feedback=retorno)

    @api.model
    def _gz_cron_falecimento_sem_confirmacao(self):
        """O4: sem confirmação em 5 dias úteis, as mensagens voltam; fica registrado e o gestor
        recebe a tarefa. Só o falecimento informado SEM a certidão anexada: com ela, as mensagens
        não voltam sozinhas (Q8; conselho V3, ENG-01) — só pelo "Não é falecimento" do gestor."""
        pessoas = self.sudo().search([("gz_msg_suspensa_em", "!=", False),
                                      ("falecido", "=", False),
                                      ("gz_falecimento_certidao_id", "=", False)], limit=500)
        voltaram = self.browse()
        for pessoa in pessoas:
            unidade = pessoa.gz_falecimento_unidade_id or pessoa.company_id \
                or self.env.company
            fuso = unidade._gz_fuso()
            suspensa = pytz.UTC.localize(pessoa.gz_msg_suspensa_em).astimezone(fuso).date()
            prazo = somar_dias_uteis(suspensa, DIAS_UTEIS_CONFIRMAR)
            if unidade._gz_hoje() <= prazo:
                continue
            pessoa.with_context(**{MARCA_FALECIMENTO: MARCA}).write(
                {"gz_msg_suspensa_em": False, "gz_msg_suspensa_por_id": False})
            # as "Confirmar falecimento" vencidas saem da lista de quem recebeu: a tarefa nova
            # (abaixo) é a que vale
            pessoa._gz_fechar_tarefas(self.env._(
                "Prazo vencido em %s sem confirmação: as mensagens voltaram.",
                prazo.strftime("%d/%m/%Y")))
            pessoa.with_context(gz_registro_clinico=True).message_post(
                body=Markup("<p>%s</p>") % self.env._(
                    "O falecimento informado não foi confirmado até %s: as mensagens para esta "
                    "pessoa voltaram.", prazo.strftime("%d/%m/%Y")),
                subtype_xmlid="mail.mt_note")
            for responsavel in unidade._gz_contato_responsaveis():
                pessoa.activity_schedule(
                    TIPO_GESTOR, date_deadline=unidade._gz_hoje(),
                    summary=self.env._(RESUMO_NAO_CONFIRMADO),
                    note=plaintext2html(self.env._(
                        "O falecimento de %s foi informado e ninguém confirmou no prazo. Se é "
                        "falecimento, confira a certidão e use \"Confirmar falecimento\".",
                        pessoa.name)),
                    user_id=responsavel.id)
            voltaram |= pessoa
        return len(voltaram)

    # Botões do backend (gestor ou administrador): o contato visível a quem clica (regras
    # multiempresa) ANTES; o papel, no método
    def action_gz_confirmar_falecimento(self):
        self.ensure_one()
        self.check_access("read")
        return self._gz_confirmar_falecimento(self.env.user)

    def action_gz_falecimento_nao_confirmado(self):
        self.ensure_one()
        self.check_access("read")
        return self._gz_falecimento_nao_confirmado(self.env.user)

    def action_gz_registrar_falecimento(self):
        """Abre o "Registrar falecimento" do gestor (a data e, se houver, a certidão): registra e
        confirma de uma vez."""
        self.ensure_one()
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(("admin",),
                                                            "action_gz_registrar_falecimento")
        self.check_access("read")
        return {
            "type": "ir.actions.act_window", "res_model": "gz.clinica.falecimento.wizard",
            "view_mode": "form", "target": "new", "name": self.env._("Registrar falecimento"),
            "context": {"default_partner_id": self.id},
        }

    # ── CPF completado (Q5) ───────────────────────────────────────────────────────────────────
    def _gz_completar_cpf(self, cpf, foto, autor, unidade):
        """Completa o CPF VAZIO (a criança que tirou o documento), com a foto do documento e o
        registro, sem aditivo. Recusa CPF inválido e CPF de qualquer outro cadastro (sem dizer de
        quem). `foto`: um `ir.attachment` ou a imagem em base64. Devolve True."""
        self.ensure_one()
        if not autor or not unidade:
            raise ValueError("autor e unidade são obrigatórios")
        pessoa = self.sudo()
        nome = primeiro_nome(pessoa.name) or self.env._("esta pessoa")
        if so_digitos(pessoa.vat):
            raise UserError(self.env._(
                "O CPF de %s já está preenchido. Para corrigir um CPF, use o Editar contrato.",
                nome))
        digitos = so_digitos(cpf)
        if not cpf_valido(digitos):
            raise UserError(self.env._("CPF inválido. Confira os 11 números."))
        if pessoa._gz_cpf_em_outro_cadastro(digitos):
            raise UserError(self.env._(
                "Este CPF já está em outro cadastro. Confira o documento."))
        if not foto:
            raise UserError(self.env._("Tire ou envie a foto do documento com o CPF."))
        pessoa._gz_anexo(foto, self.env._("Documento com o CPF"))
        try:
            # a gravação vai ao banco aqui, dentro do savepoint: se outra completação do mesmo
            # CPF gravou antes (o índice único), a pessoa lê o mesmo texto da conferência
            with self.env.cr.savepoint():
                pessoa.write({"vat": cpf_formatado(digitos),
                              "gz_cpf_completado_em": fields.Datetime.now()})
                pessoa.flush_recordset(["vat", "gz_cpf_completado_em"])
        except pg_errors.UniqueViolation as erro:
            raise UserError(self.env._(
                "Este CPF já está em outro cadastro. Confira o documento.")) from erro
        pessoa.with_context(gz_registro_clinico=True).message_post(
            body=Markup("<p>%s</p>") % self.env._(
                "CPF completado na unidade %(u)s por %(a)s, com a foto do documento (sem "
                "aditivo: o CPF estava vazio).", u=unidade.name, a=autor.name),
            author_id=autor.partner_id.id, subtype_xmlid="mail.mt_note")
        return True

    def _gz_cpf_em_outro_cadastro(self, digitos):
        """Algum OUTRO cadastro (paciente ou não, arquivado ou não) já tem este CPF? Sem dizer de
        quem. É a conferência de quem está sozinho; a corrida de duas completações ao mesmo tempo
        é do índice único `_gz_cpf_completado_unico`."""
        self.ensure_one()
        self.env["res.partner"].flush_model(["vat"])
        self.env.cr.execute("""
            SELECT 1 FROM res_partner
             WHERE id != %s AND vat IS NOT NULL
               AND regexp_replace(vat, '\\D', '', 'g') = %s
             LIMIT 1""", (self.id, digitos))
        return bool(self.env.cr.fetchone())

    def _gz_anexo(self, arquivo, nome):
        """O `ir.attachment` do contato: o que veio ou criado do base64. O que veio só pode ser um
        anexo SOLTO (recém-enviado) ou já deste contato: religar o anexo de outro registro (o
        prontuário de alguém, por exemplo) o tiraria de lá."""
        self.ensure_one()
        Anexo = self.env["ir.attachment"].sudo()
        if isinstance(arquivo, models.BaseModel):
            if arquivo._name != "ir.attachment" or len(arquivo) != 1:
                raise ValueError("anexo: um ir.attachment")
            anexo = arquivo.sudo()
            solto = not (anexo.res_model or anexo.res_id or anexo.res_field)
            deste = (anexo.res_model == "res.partner" and anexo.res_id == self.id
                     and not anexo.res_field)
            if not (solto or deste):
                raise UserError(self.env._(
                    "Este arquivo já pertence a outro registro. Envie o arquivo de novo."))
            anexo.write({"res_model": "res.partner", "res_id": self.id})
            return anexo
        try:
            base64.b64decode(arquivo, validate=True)
        except (binascii.Error, ValueError, TypeError) as erro:
            raise UserError(self.env._("O arquivo não chegou inteiro. Envie de novo.")) from erro
        return Anexo.create({"name": "%s — %s" % (nome, fields.Date.today().strftime("%d-%m-%Y")),
                             "datas": arquivo, "res_model": "res.partner", "res_id": self.id})
