# -*- coding: utf-8 -*-
"""Produção da clínica como acréscimo do repasse do RH (tarefa B1).

Decisão D2: as regras da clínica mandam no VARIÁVEL; o RH continua com o
fixo (mensal, turno, benefício) e o fiscal (produto, PJ, retenções). A
produção chega ao `gz.repasse` como UM acréscimo "Produção da clínica",
pelo botão "Trazer produção" (`action_gz_trazer_producao`, §3.4):

* soma as linhas de repasse LIBERADAS do profissional, na empresa do
  repasse, das competências até a dele (a linha liberada depois do
  fechamento do mês entra no repasse seguinte);
* as linhas viram APURADAS apontando para o repasse (`gz_repasse_id`): a
  apuração é o `gz.repasse` (D9).

Voltar o repasse a rascunho, apagá-lo ou apagar o acréscimo SOLTA as
linhas (liberadas de novo, sem repasse) e tira o acréscimo — ele não pode
somar o que já não está preso a ele.

Duas travas no modelo (o botão é só um dos caminhos):

* um repasse com produção por profissional × empresa × competência —
  dois trariam a mesma produção duas vezes;
* produção não soma com "valor por atendimento" (`qtd_atendimentos ×
  valor_consulta`): seriam dois jeitos de pagar o mesmo atendimento.

O RH não lê as linhas (têm paciente e procedimento): o botão confere o
acesso de escrita ao repasse e mexe nelas com `sudo`, no domínio fixado
pelo próprio repasse. O RH vê a soma, a contagem e as competências.
"""
from collections import defaultdict

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command

from odoo.addons.gz_clinica.models.gz_marcas import MARCA, gz_marca
from odoo.addons.gz_clinica_repasse.models.repasse_linha import (
    CAMINHO_APURACAO, CAMINHO_SOLTAR)

#: Tipo do acréscimo que a ponte acrescenta à seleção do RH.
PRODUCAO = "producao_clinica"
#: Marca de fluxo com que a ponte grava o acréscimo de produção. Fora dela, o
#: acréscimo de produção não nasce nem muda de valor. Vale só com a sentinela
#: do servidor (`gz_clinica/models/gz_marcas.py`; o `gz_clinica` vem pelo
#: `gz_clinica_repasse`): até a FH3 (20/10/2026, pacote 2010a — achado H2-B3
#: da auditoria) era `True`, e o analista do RH, mandando a chave no contexto
#: da RPC, digitava uma "Produção da clínica" sem linha nenhuma por trás ou
#: mudava o valor da trazida.
CTX_PRODUCAO = "gz_producao_clinica"
#: Campos do repasse que definem DE QUEM e DE QUANDO é a produção.
CAMPOS_CHAVE = ("employee_id", "company_id", "competencia")


def _fim_da_competencia(competencia):
    """Primeiro dia do mês seguinte (limite exclusivo da competência)."""
    return competencia.replace(day=1) + relativedelta(months=1)


def _chave(repasse):
    """De quem e de quando é a produção: profissional × empresa × mês."""
    return (repasse.employee_id.id, repasse.company_id.id,
            repasse.competencia.replace(day=1))


class GzRepasseClinica(models.Model):
    _inherit = "gz.repasse"

    gz_producao_linhas = fields.Integer(
        string="Linhas da clínica", compute="_compute_gz_producao_linhas",
        help="Quantas linhas de repasse da clínica estão apuradas neste "
             "repasse (botão \"Trazer produção\"). Voltar ao rascunho "
             "solta as linhas.")

    def _compute_gz_producao_linhas(self):
        """Uma consulta para o lote. Com `sudo`: só a contagem sai daqui —
        quem é do RH não lê as linhas."""
        contagem = {}
        origens = self._origin.filtered("id")
        if origens:
            dados = self.env["gz.clinica.repasse.linha"].sudo()._read_group(
                [("gz_repasse_id", "in", origens.ids)], ["gz_repasse_id"],
                ["__count"])
            contagem = {repasse.id: total for repasse, total in dados}
        for rec in self:
            rec.gz_producao_linhas = contagem.get(rec._origin.id, 0)

    # ------------------------------------------------------------------
    # Travas
    # ------------------------------------------------------------------
    def _gz_acrescimos_producao(self):
        return self.acrescimo_ids.filtered(lambda a: a.tipo == PRODUCAO)

    def _gz_conferir_producao(self, passam_a_ter=None):
        """As duas travas da produção (D2).

        :param passam_a_ter: repasses que VÃO receber a produção — o botão
            confere antes de apurar qualquer linha.
        """
        alvo = self.filtered(lambda r: r._gz_acrescimos_producao())
        alvo |= passam_a_ter or self.browse()
        if not alvo:
            return
        # Uma busca para o lote: a produção que já existe na mesma chave
        # (profissional × empresa × mês), em qualquer repasse — com `sudo`,
        # porque a trava vale também contra o repasse que o usuário não lê.
        producoes = self.env["gz.repasse.acrescimo"].sudo().search([
            ("tipo", "=", PRODUCAO),
            ("repasse_id.employee_id", "in", alvo.employee_id.ids),
            ("repasse_id.company_id", "in", alvo.company_id.ids),
            ("repasse_id.competencia", ">=",
             min(alvo.mapped("competencia")).replace(day=1)),
            ("repasse_id.competencia", "<",
             _fim_da_competencia(max(alvo.mapped("competencia"))))])
        existentes = defaultdict(lambda: self.sudo().browse())
        for repasse in producoes.repasse_id:
            existentes[_chave(repasse)] |= repasse
        for rec in alvo:
            if len(rec._gz_acrescimos_producao()) > 1:
                raise ValidationError(self.env._(
                    "O repasse %(repasse)s tem mais de um acréscimo de "
                    "produção da clínica. A produção entra num só, pelo "
                    "botão \"Trazer produção\".", repasse=rec.display_name))
            if rec.valor_atendimentos:
                raise ValidationError(self.env._(
                    "%(repasse)s: a produção da clínica não soma com o valor "
                    "por atendimento (%(qtd)s × %(valor)s). As regras da "
                    "clínica já pagam cada atendimento; zere a quantidade de "
                    "atendimentos — ou marque \"Como contar = Contar no "
                    "módulo clínico\" no cadastro do profissional.",
                    repasse=rec.display_name, qtd=rec.qtd_atendimentos,
                    valor=rec.valor_consulta))
            outro = existentes[_chave(rec)].filtered(
                lambda r: r.id != rec._origin.id)[:1]
            if outro:
                raise ValidationError(self.env._(
                    "%(profissional)s já tem a produção da clínica de "
                    "%(mes)s em %(empresa)s, no repasse %(outro)s. Um "
                    "repasse por competência leva a produção: use aquele, "
                    "ou volte-o ao rascunho e apague-o.",
                    profissional=rec.employee_id.name,
                    mes=rec.competencia.strftime("%m/%Y"),
                    empresa=rec.company_id.name,
                    outro=outro.display_name))

    @api.constrains("employee_id", "company_id", "competencia",
                    "qtd_atendimentos", "valor_consulta", "modelo")
    def _check_gz_producao(self):
        self._gz_conferir_producao()

    # ------------------------------------------------------------------
    # Trazer e soltar
    # ------------------------------------------------------------------
    def _gz_dominio_producao(self):
        """Linhas que este repasse traz: liberadas, sem repasse, do
        profissional, na empresa do repasse, até a competência dele."""
        self.ensure_one()
        return [
            ("profissional_id", "=", self.employee_id.id),
            ("company_id", "=", self.company_id.id),
            ("competencia", "<", _fim_da_competencia(self.competencia)),
            ("estado", "=", "liberado"),
            ("gz_repasse_id", "=", False),
        ]

    def _gz_aviso(self, tipo, mensagem):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": tipo,
                "title": self.env._("Produção da clínica"),
                "message": mensagem,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def action_gz_trazer_producao(self):
        """Botão "Trazer produção" (§3.4): soma as linhas liberadas num
        acréscimo "Produção da clínica" e as apura neste repasse.

        Pode ser clicado de novo: o que foi liberado depois entra no MESMO
        acréscimo, que passa a valer a soma de todas as linhas presas.
        """
        self.ensure_one()
        self.check_access("write")
        if self.state != "rascunho":
            raise UserError(self.env._(
                "A produção da clínica entra com o repasse em rascunho. Volte "
                "o repasse ao rascunho para reapurar: as linhas já trazidas "
                "são soltas e voltam com o próximo \"Trazer produção\"."))
        self._gz_conferir_producao(passam_a_ter=self)
        Linha = self.env["gz.clinica.repasse.linha"].sudo()
        novas = Linha.search(self._gz_dominio_producao(),
                             order="competencia, id")
        if not novas:
            return self._gz_aviso("warning", self.env._(
                "Nenhuma linha de repasse liberada de %(profissional)s em "
                "%(empresa)s até %(mes)s. Linha prevista espera a fatura do "
                "paciente ser paga; sem regra de repasse, não há linha.",
                profissional=self.employee_id.name,
                empresa=self.company_id.name,
                mes=self.competencia.strftime("%m/%Y")))
        novas._gz_pelo_caminho(CAMINHO_APURACAO).write({
            "estado": "apurado",
            "apurado_em": fields.Datetime.now(),
            "apuracao_ref": self.display_name,
            "gz_repasse_id": self.id,
        })
        self.invalidate_recordset(["gz_producao_linhas"])
        presas = Linha.search([("gz_repasse_id", "=", self.id)])
        total = self.currency_id.round(sum(presas.mapped("valor_repasse")))
        competencias = sorted(set(presas.mapped("competencia")))
        descricao = self.env._(
            "%(n)s linha(s) de repasse da clínica, competências %(de)s a "
            "%(ate)s", n=len(presas),
            de=competencias[0].strftime("%m/%Y"),
            ate=competencias[-1].strftime("%m/%Y"))
        producao = self._gz_acrescimos_producao().with_context(
            **{CTX_PRODUCAO: MARCA})
        if producao:
            producao.write({"valor": total, "descricao": descricao})
        else:
            self.env["gz.repasse.acrescimo"].with_context(
                **{CTX_PRODUCAO: MARCA}).create({
                    "repasse_id": self.id, "tipo": PRODUCAO,
                    "valor": total, "descricao": descricao})
        mensagem = self.env._(
            "Produção da clínica: %(n)s linha(s) nova(s) apurada(s); o "
            "acréscimo passa a %(total)s.", n=len(novas),
            total="%.2f" % total)
        self.message_post(body=mensagem)
        return self._gz_aviso("success", mensagem)

    def _gz_soltar_linhas(self):
        """Linhas presas a estes repasses voltam a liberadas, sem repasse.

        A linha normal solta que tinha ajuste pendente é refeita contra o
        procedimento (`_gz_repasse_apos_soltar`, A-14): o ajuste corrigia
        uma apuração que deixou de existir e não pode ser pago sozinho.
        """
        if not self._origin.ids:
            return
        linhas = self.env["gz.clinica.repasse.linha"].sudo().search(
            [("gz_repasse_id", "in", self._origin.ids)])
        if linhas:
            linhas._gz_pelo_caminho(CAMINHO_SOLTAR).write({
                "estado": "liberado", "gz_repasse_id": False,
                "apurado_em": False, "apuracao_ref": False})
            linhas._gz_repasse_apos_soltar()
            self.invalidate_recordset(["gz_producao_linhas"])

    def _gz_soltar_producao(self):
        """Solta as linhas e tira o acréscimo, que não pode somar o que já
        não está preso a ele. `sudo` no acréscimo: o analista do RH não
        exclui acréscimo, e quem volta o repasse ao rascunho é ele."""
        self._gz_soltar_linhas()
        self.sudo()._gz_acrescimos_producao().unlink()

    def action_voltar_rascunho(self):
        """Reabrir para reapurar solta a produção (§4.3)."""
        self.check_access("write")
        self.filtered(lambda r: r.state != "rascunho")._gz_soltar_producao()
        return super().action_voltar_rascunho()

    def write(self, vals):
        """Mudar de quem ou de quando é o repasse solta a produção: as
        linhas presas seriam de outro profissional, empresa ou mês."""
        if any(campo in vals for campo in CAMPOS_CHAVE):
            competencia = fields.Date.to_date(vals.get("competencia"))
            mes = competencia and competencia.replace(day=1)

            def muda(rec):
                return (
                    ("employee_id" in vals
                     and rec.employee_id.id != vals["employee_id"])
                    or ("company_id" in vals
                        and rec.company_id.id != vals["company_id"])
                    or ("competencia" in vals
                        and rec.competencia.replace(day=1) != mes))

            self.filtered(lambda r: r._gz_acrescimos_producao() and muda(r)) \
                ._gz_soltar_producao()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_gz_soltar_producao(self):
        """Apagar o repasse solta as linhas. Os acréscimos vão junto pelo
        banco (`ondelete="cascade"`), sem passar pelo modelo."""
        self._gz_soltar_linhas()

    def copy_data(self, default=None):
        """A cópia não leva a produção: as linhas continuam presas ao
        original."""
        vals_list = super().copy_data(default=default)
        for vals in vals_list:
            if vals.get("acrescimo_ids"):
                vals["acrescimo_ids"] = [
                    comando for comando in vals["acrescimo_ids"]
                    if not (comando[0] == Command.CREATE
                            and comando[2].get("tipo") == PRODUCAO)]
        return vals_list

    def _gz_total_apuravel(self):
        """A produção conta para apurar: quem só recebe pela produção da
        clínica tem o bruto do RH zerado."""
        return super()._gz_total_apuravel() + sum(
            self._gz_acrescimos_producao().mapped("valor"))

    def action_gz_ver_producao(self):
        """As linhas da clínica presas a este repasse (para quem lê as
        linhas de repasse: gestor da clínica)."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Produção da clínica — %(repasse)s",
                               repasse=self.display_name),
            "res_model": "gz.clinica.repasse.linha",
            "view_mode": "list,form",
            "domain": [("gz_repasse_id", "=", self.id)],
            "context": {"create": False},
        }


class GzRepasseAcrescimoClinica(models.Model):
    _inherit = "gz.repasse.acrescimo"

    tipo = fields.Selection(
        selection_add=[("producao_clinica", "Produção da clínica")],
        ondelete={"producao_clinica": "cascade"})

    def _gz_recusar_producao_manual(self):
        raise UserError(self.env._(
            "A produção da clínica entra pelo botão \"Trazer produção\" do "
            "repasse: o valor é a soma das linhas de repasse que ele apura. "
            "Digitado aqui, não teria linha nenhuma por trás."))

    @api.model_create_multi
    def create(self, vals_list):
        if not gz_marca(self.env, CTX_PRODUCAO) and any(
                vals.get("tipo") == PRODUCAO for vals in vals_list):
            self._gz_recusar_producao_manual()
        return super().create(vals_list)

    def write(self, vals):
        if not gz_marca(self.env, CTX_PRODUCAO) and (
                vals.get("tipo") == PRODUCAO
                or (set(vals) - {"descricao"}
                    and any(a.tipo == PRODUCAO for a in self))):
            self._gz_recusar_producao_manual()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_gz_soltar_linhas(self):
        """Apagar o acréscimo de produção solta as linhas do repasse."""
        self.filtered(lambda a: a.tipo == PRODUCAO) \
            .repasse_id._gz_soltar_linhas()

    @api.constrains("tipo", "repasse_id")
    def _check_gz_producao(self):
        self.filtered(lambda a: a.tipo == PRODUCAO) \
            .repasse_id._gz_conferir_producao()
