# -*- coding: utf-8 -*-
"""Reforma Tributária 2027 — o botão liga/desliga da EMPRESA (RT27 E8, PLANO §2.1/§13).

Dono: ``res.company._gz_rt_ligar()`` (contas, grupos e impostos, idempotente) e
``res.company._gz_rt_pendencias()`` (o que falta para ligar e para emitir no regime 2027).

O gatilho é o ``write`` da empresa na passagem de desligado para ligado: a tela de configuração
(``execute()`` grava na empresa ATIVA) e o MCP (``configuracao_definir``) passam por ali — testado
pelo ODO no 19.0. Nada é criado por migração nem por dado de módulo: só pelo ato de ligar.

Desligar não apaga nem arquiva nada: o regime da nota volta a ser o de 2026
(``account.move._gz_rt_regime_da_nota``) e religar reaproveita os mesmos registros.
"""
import logging

from markupsafe import Markup

from odoo import Command, _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

#: Contas da reforma: campo → (código, nome se for criada, tipo). Os códigos são do plano de
#: contas da Convsul (decisão do dono 16:1x e do conselho fiscal, 17/12): a recolher .17/.18/.19;
#: a recuperar 1.01.02.03.09/.10, que já existem nas cinco empresas (ids 60/61 na produção).
#: Guarda-se o ID no campo da empresa, nunca o código.
GZ_RT_CONTAS = {
    "gz_rt_conta_cbs_id": ("2.01.01.09.17", "CBS a recolher", "liability_current"),
    "gz_rt_conta_ibs_uf_id": ("2.01.01.09.18", "IBS estadual a recolher", "liability_current"),
    "gz_rt_conta_ibs_mun_id": ("2.01.01.09.19", "IBS municipal a recolher", "liability_current"),
    "gz_rt_conta_cbs_recuperar_id": ("1.01.02.03.09", "CBS a recuperar", "asset_current"),
    "gz_rt_conta_ibs_recuperar_id": ("1.01.02.03.10", "IBS a recuperar", "asset_current"),
}
#: A .18 nasceu "IBS a pagar – corrente" (id 521, compartilhada pelas 5 empresas). Só é
#: renomeada se ainda tiver o nome antigo: uma edição manual vence.
GZ_RT_RENOMEAR = {"2.01.01.09.18": ("IBS a pagar – corrente", "IBS estadual a recolher")}

#: Impostos da reforma: tributo → (campo do imposto na empresa, campo da conta, nome, sequência,
#: posição da alíquota em ``gz_aliquotas`` = (ibs_uf, ibs_mun, cbs)). Sequência > a do ISS (1):
#: com ``is_base_affected=False``, o motor do 19.0 calcula sobre serviço − ISS (ODO-1).
GZ_RT_IMPOSTOS = {
    "cbs": ("gz_rt_tax_cbs_id", "gz_rt_conta_cbs_id", "CBS", 10, 2),
    "ibs_uf": ("gz_rt_tax_ibs_uf_id", "gz_rt_conta_ibs_uf_id", "IBS UF", 11, 0),
    "ibs_mun": ("gz_rt_tax_ibs_mun_id", "gz_rt_conta_ibs_mun_id", "IBS Mun", 12, 1),
}

#: Primeiro dia possível da regra 2027.
GZ_RT_INICIO_MINIMO = fields.Date.to_date("2027-01-01")


class ResCompanyReforma(models.Model):
    _inherit = "res.company"

    # ── O botão (só o dono liga: base.group_system, Q8) ──────────────
    gz_rt_ativo = fields.Boolean(
        string="Reforma Tributária 2027", groups="base.group_system", copy=False,
        help="Ligado: as NFS-e com competência a partir da data de início saem pela regra de "
             "2027 (CBS/IBS na fatura, embutidos no valor contratado ou por fora, conforme o "
             "cliente). Ao ligar, as contas e os impostos da CBS/IBS desta empresa são criados ou "
             "reaproveitados. Desligar não apaga nada.")
    gz_rt_data_inicio = fields.Date(
        string="Regra 2027 a partir da competência", groups="base.group_system",
        default=lambda self: GZ_RT_INICIO_MINIMO,
        help="Primeiro mês de competência que sai pela regra de 2027. Sempre dia 1, a partir de "
             "01/01/2027.")
    gz_rt_simples_regular = fields.Boolean(
        string="Simples com IBS/CBS pelo regime regular",
        help="Optante do Simples que escolheu recolher IBS/CBS por fora do DAS. A NFS-e ainda não "
             "tem como declarar essa opção (regApIBSCBSSN, DPS 1.02): com isto marcado a emissão "
             "fica bloqueada.")
    gz_rt_regime_ibscbs = fields.Selection(
        [("regular", "Regime regular (CBS/IBS na fatura)"),
         ("simples_das", "Simples Nacional (CBS/IBS no DAS)"),
         ("simples_regular", "Simples com IBS/CBS regular (não suportado)")],
        string="Tratamento da CBS/IBS", compute="_compute_gz_rt_regime_ibscbs", store=True,
        help="Sai do regime tributário da empresa: lucro real e presumido = regular.")

    # ── Contas (o botão preenche; a escolha manual vence) ────────────
    gz_rt_conta_cbs_id = fields.Many2one(
        "account.account", string="CBS a recolher", check_company=True,
        groups="account.group_account_manager")
    gz_rt_conta_ibs_uf_id = fields.Many2one(
        "account.account", string="IBS estadual a recolher", check_company=True,
        groups="account.group_account_manager")
    gz_rt_conta_ibs_mun_id = fields.Many2one(
        "account.account", string="IBS municipal a recolher", check_company=True,
        groups="account.group_account_manager")
    gz_rt_conta_cbs_recuperar_id = fields.Many2one(
        "account.account", string="CBS a recuperar", check_company=True,
        groups="account.group_account_manager")
    gz_rt_conta_ibs_recuperar_id = fields.Many2one(
        "account.account", string="IBS a recuperar", check_company=True,
        groups="account.group_account_manager")
    gz_rt_conta_arredondamento_id = fields.Many2one(
        "account.account", string="Arredondamentos (sobra do embutido)", check_company=True,
        groups="account.group_account_manager",
        help="\"Outras receitas operacionais – arredondamentos\": recebe na conciliação a sobra de "
             "R$ 0,01–0,02 quando a nota fica abaixo do contrato (veredito 9 do conselho "
             "fiscal). O botão não cria esta conta: o código é do dono.")

    # ── Impostos (criados pelo botão no regime regular) ──────────────
    gz_rt_tax_cbs_id = fields.Many2one(
        "account.tax", string="Imposto CBS", check_company=True, copy=False,
        groups="account.group_account_manager")
    gz_rt_tax_ibs_uf_id = fields.Many2one(
        "account.tax", string="Imposto IBS UF", check_company=True, copy=False,
        groups="account.group_account_manager")
    gz_rt_tax_ibs_mun_id = fields.Many2one(
        "account.tax", string="Imposto IBS Mun", check_company=True, copy=False,
        groups="account.group_account_manager")

    gz_rt_situacao = fields.Text(
        string="Situação da reforma", compute="_compute_gz_rt_situacao",
        help="O que falta para ligar ou para emitir pela regra de 2027 nesta empresa.")

    @api.depends("l10n_br_tax_regime", "gz_rt_simples_regular")
    def _compute_gz_rt_regime_ibscbs(self):
        for empresa in self:
            if empresa.l10n_br_tax_regime in ("simples", "mei"):
                empresa.gz_rt_regime_ibscbs = (
                    "simples_regular" if empresa.gz_rt_simples_regular else "simples_das")
            elif empresa.l10n_br_tax_regime in ("presumido", "real"):
                empresa.gz_rt_regime_ibscbs = "regular"
            else:
                empresa.gz_rt_regime_ibscbs = False

    @api.constrains("gz_rt_data_inicio")
    def _check_gz_rt_data_inicio(self):
        for empresa in self.sudo():
            data = empresa.gz_rt_data_inicio
            if data and (data.day != 1 or data < GZ_RT_INICIO_MINIMO):
                raise ValidationError(_(
                    "A regra de 2027 começa num mês inteiro: informe o dia 1 de um mês a partir de "
                    "01/01/2027 (recebido: %s).") % data.strftime("%d/%m/%Y"))

    def _compute_gz_rt_situacao(self):
        for empresa in self:
            itens = empresa._gz_rt_pendencias(ligada=empresa.sudo().gz_rt_ativo)
            sigla = empresa.name or ""
            if not itens:
                estado = _("ligada") if empresa.sudo().gz_rt_ativo else _("pronta para ligar")
                empresa.gz_rt_situacao = _("%(e)s: %(s)s.") % {"e": sigla, "s": estado}
            else:
                empresa.gz_rt_situacao = "\n".join(
                    "%s: %s" % (sigla, msg) for _cod, msg, _impede in itens)

    # ── O que falta (dono único: a tela, o botão e a emissão leem daqui) ──
    def _gz_rt_pendencias(self, ligada=False):
        """``[(codigo, mensagem, impede)]``. Sem ``ligada``: os pré-requisitos para LIGAR
        (vigência ativa na data de início, regime, ISS e classificação no regular). Com
        ``ligada``: também as contas e os impostos que o botão deveria ter deixado, e a conta de
        arredondamento (só aviso)."""
        self.ensure_one()
        empresa = self.sudo()
        itens = []
        regime = empresa.gz_rt_regime_ibscbs
        inicio = empresa.gz_rt_data_inicio or GZ_RT_INICIO_MINIMO
        if not regime:
            itens.append(("rt.regime", _(
                "o regime tributário da empresa não está preenchido"), True))
        if regime == "simples_regular":
            itens.append(("rt.simples_regular", _(
                "Simples com IBS/CBS pelo regime regular ainda não é suportado pela NFS-e "
                "(regApIBSCBSSN) — desmarque a opção"), True))
        if not self.env["gz.aliquota.ibscbs"].sudo().gz_vigente(inicio, empresa):
            itens.append(("rt.vigencia", _(
                "não há vigência de alíquotas de IBS/CBS ativa em %s (Contabilidade → "
                "Configuração → Alíquotas de IBS/CBS)") % inicio.strftime("%d/%m/%Y"), True))
        if regime == "regular":
            if not empresa._gz_rt_iss():
                itens.append(("rt.iss", _(
                    "a empresa não tem imposto de ISS ativo (\"Tributo na NFS-e\" = ISS)"), True))
            if not empresa.gz_classificacao_tributaria_id:
                itens.append(("rt.classificacao", _(
                    "a empresa não tem classificação tributária padrão (cClassTrib)"), True))
        if ligada:
            faltam = [empresa._fields[c].string for c in GZ_RT_CONTAS if not empresa[c]]
            if regime == "regular":
                faltam += [empresa._fields[campo].string
                           for campo, *_r in GZ_RT_IMPOSTOS.values()
                           if not empresa[campo] or not empresa[campo].active]
            if faltam:
                itens.append(("rt.contas", _(
                    "faltam contas ou impostos da CBS/IBS (%s) — desligue e ligue a reforma "
                    "de novo") % ", ".join(faltam), True))
            if regime == "regular" and not empresa.gz_rt_conta_arredondamento_id:
                itens.append(("rt.arredondamento", _(
                    "sugestão: crie a conta \"Outras receitas operacionais – arredondamentos\" e "
                    "informe-a aqui (recebe na conciliação a sobra de até R$ 0,02 do "
                    "embutido)"), False))
        return itens

    def _gz_rt_iss(self):
        """O imposto de ISS ativo da empresa (o primeiro)."""
        self.ensure_one()
        return self.env["account.tax"].sudo().search([
            ("company_id", "=", self.id), ("gz_nfse_tributo", "=", "iss"),
            ("type_tax_use", "=", "sale")], limit=1)

    # ── Gatilho ──────────────────────────────────────────────────────
    def write(self, vals):
        ligando = self.browse()
        if vals.get("gz_rt_ativo"):
            ligando = self.filtered(lambda c: not c.sudo().gz_rt_ativo)
        res = super().write(vals)
        if ligando:
            ligando._gz_rt_ligar()
        return res

    def _gz_rt_campos_protegidos(self):
        """Campos que o MCP genérico (`update_record`/`gravar_lote`) não grava: o botão passa
        pelo caminho oficial (`configuracao_definir`), com a confirmação do dono (Q8)."""
        return ("gz_rt_ativo", "gz_rt_data_inicio", "gz_rt_tax_cbs_id", "gz_rt_tax_ibs_uf_id",
                "gz_rt_tax_ibs_mun_id", *GZ_RT_CONTAS)

    # ── O dono: ligar ────────────────────────────────────────────────
    def _gz_rt_ligar(self):
        """Cria ou reaproveita as contas, os grupos e os impostos da CBS/IBS — idempotente.

        1. Pré-requisitos (`_gz_rt_pendencias`): faltou algo, ``ValidationError`` com a lista e
           nada gravado (a transação inteira volta).
        2. Contas: acha pelo código na empresa; se o código existe noutra empresa, estende o MESMO
           registro; senão cria. Campo já preenchido não é sobrescrito.
        3. Regime regular: 3 grupos e 3 impostos por empresa (reativados se arquivados), com a
           alíquota da vigência na data de início e a classificação padrão. Simples: só contas.
        4. Chatter na empresa: quem ligou, quando e o que foi criado ou reaproveitado.
        """
        for empresa in self:
            bloqueios = [m for _c, m, impede in empresa._gz_rt_pendencias() if impede]
            if bloqueios:
                raise ValidationError(_(
                    "A Reforma Tributária 2027 não foi ligada em %(e)s. Falta:\n%(l)s\n\nNada "
                    "foi gravado.") % {"e": empresa.name,
                                       "l": "\n".join("• %s" % m for m in bloqueios)})
            relato = []
            contas = {}
            for campo, (codigo, nome, tipo) in GZ_RT_CONTAS.items():
                atual = empresa.sudo()[campo]
                if atual:
                    contas[campo] = atual
                    continue
                conta, como = empresa._gz_rt_conta(codigo, nome, tipo)
                contas[campo] = conta
                relato.append("%s %s (%s)" % (codigo, conta.name, como))
            empresa.sudo().with_context(gz_rt_ligando=True).write(
                {campo: conta.id for campo, conta in contas.items()})
            if empresa.gz_rt_regime_ibscbs == "regular":
                relato += empresa._gz_rt_garantir_impostos(contas)
            corpo = Markup(_(
                "Reforma Tributária 2027 <b>ligada</b> por %(u)s (regra a partir da competência "
                "%(d)s).")) % {"u": self.env.user.name,
                               "d": empresa.sudo().gz_rt_data_inicio.strftime("%m/%Y")}
            if relato:
                corpo += Markup("<ul>%s</ul>") % Markup("").join(
                    Markup("<li>%s</li>") % item for item in relato)
            else:
                corpo += Markup(" ") + _("Contas e impostos já existiam: nada criado.")
            empresa.message_post(body=corpo)
            _logger.info("RT27: reforma ligada em %s por uid %s: %s", empresa.name,
                         self.env.uid, "; ".join(relato) or "nada criado")
        return True

    def _gz_rt_conta(self, codigo, nome, tipo):
        """``(conta, como)``: achada nesta empresa, estendida de outra ou criada."""
        self.ensure_one()
        Conta = self.env["account.account"].with_context(active_test=False)
        achada = Conta.with_company(self).search(
            [*Conta._check_company_domain(self), ("code", "=", codigo)], limit=1)
        como = _("reaproveitada")
        if not achada:
            for outra in self.env["res.company"].sudo().search([("id", "!=", self.id)]):
                achada = Conta.sudo().with_company(outra).search(
                    [*Conta._check_company_domain(outra), ("code", "=", codigo)], limit=1)
                if achada:
                    achada.write({
                        "code_mapping_ids": [Command.create({"company_id": self.id,
                                                             "code": codigo})],
                        "company_ids": [Command.link(self.id)]})
                    achada = Conta.browse(achada.id)
                    como = _("estendida a esta empresa")
                    break
        if not achada:
            return Conta.with_company(self).create({
                "code": codigo, "name": nome, "account_type": tipo, "reconcile": True,
                "company_ids": [Command.set([self.id])]}), _("criada")
        if not achada.active:
            achada.active = True
        antigo_novo = GZ_RT_RENOMEAR.get(codigo)
        if antigo_novo and achada.name == antigo_novo[0]:
            achada.name = antigo_novo[1]
            como += _(", renomeada")
        return achada, como

    def _gz_rt_garantir_impostos(self, contas):
        """Os 3 grupos e os 3 impostos da empresa (regime regular). Devolve o relato."""
        self.ensure_one()
        empresa = self.sudo()
        Imposto = self.env["account.tax"].with_context(active_test=False)
        Grupo = self.env["account.tax.group"].with_context(active_test=False)
        pais = empresa.account_fiscal_country_id or empresa.country_id
        aliquotas = empresa.gz_classificacao_tributaria_id.gz_aliquotas(
            empresa.gz_rt_data_inicio, empresa)
        relato, campos = [], {}
        for tributo, (campo, campo_conta, nome, sequencia, posicao) in GZ_RT_IMPOSTOS.items():
            imposto = empresa[campo].with_context(active_test=False)
            grupo = imposto.tax_group_id if imposto else Grupo.search(
                [("company_id", "=", empresa.id), ("name", "=", nome)], limit=1)
            if not grupo:
                grupo = Grupo.create({"name": nome, "company_id": empresa.id,
                                      "country_id": pais.id, "sequence": sequencia})
                relato.append(_("grupo de imposto %s criado") % nome)
            conta = contas[campo_conta]
            pernas = [Command.clear(), Command.create({"repartition_type": "base"}),
                      Command.create({"repartition_type": "tax", "factor_percent": 100,
                                      "account_id": conta.id})]
            vals = {"amount": aliquotas[posicao], "active": True}
            if not imposto:
                imposto = Imposto.create(dict(
                    vals, name="%s %s%%" % (nome, ("%.4f" % aliquotas[posicao]).rstrip("0")
                                            .rstrip(".")),
                    company_id=empresa.id, country_id=pais.id, type_tax_use="sale",
                    amount_type="percent", price_include_override="tax_excluded",
                    include_base_amount=False, is_base_affected=False, sequence=sequencia,
                    tax_group_id=grupo.id, gz_nfse_tributo=tributo,
                    invoice_repartition_line_ids=pernas, refund_repartition_line_ids=pernas))
                relato.append(_("imposto %(n)s criado (%(a)s%%)") % {
                    "n": imposto.name, "a": aliquotas[posicao]})
            else:
                mudou = imposto.amount != aliquotas[posicao] or not imposto.active
                imposto.write(vals)
                relato.append(_("imposto %(n)s %(c)s") % {
                    "n": imposto.name, "c": _("atualizado/reativado") if mudou
                    else _("reaproveitado")})
            campos[campo] = imposto.id
        empresa.with_context(gz_rt_ligando=True).write(campos)
        return relato
