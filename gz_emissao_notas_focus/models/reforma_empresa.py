# -*- coding: utf-8 -*-
"""Reforma Tributária 2027 — o botão liga/desliga da EMPRESA (RT27 E8, PLANO §2.1/§13).

Dono: ``res.company._gz_rt_ligar()`` (contas, grupos e impostos, idempotente) e
``res.company._gz_rt_pendencias()`` (o que falta para ligar e para emitir no regime 2027).

Fase 1 (rt27d): ligar tem PRÉVIA. A tela (Configurações → Faturamento → Impostos) abre a ação
"Ligar a reforma nesta empresa" (``gz.rt.ligar.wizard``), que mostra ``_gz_rt_previa()`` — o que
será reaproveitado, criado ou corrigido — e só ao confirmar chama ``_gz_rt_ligar(assinatura)``.
O MCP (``configuracao_definir``) faz o mesmo em duas fases (plano + token). A caixa
``gz_rt_ativo`` é indicador somente leitura na tela. Nada é criado por migração nem por dado de
módulo: só pelo ato de ligar.

Desligar não apaga nem arquiva nada: o regime da nota volta a ser o de 2026
(``account.move._gz_rt_regime_da_nota``) e religar reaproveita os mesmos registros.
"""
import hashlib
import json
import logging

from markupsafe import Markup

from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

_logger = logging.getLogger(__name__)

#: Contas da reforma: campo → (código, nome pt, nome en, tipo), alinhadas ao plano padrão do
#: ``l10n_br`` 19.0 (``data/template/account.account-br.csv`` e ``account.tax-br.csv``; decisão do
#: dono de 17/12 ~21h15): CBS a recolher .17, IBS UF .19, IBS Mun .20 (a .18, "IBS total", fica
#: intocada e sem uso); a recuperar CBS 1.01.02.03.10 e IBS .11. ``account_type`` e ``reconcile``
#: (vazio = False) iguais aos do padrão. Os nomes pt da .20 e da .11 no padrão são tradução de
#: máquina ("Pagável", "para se recuperar"): usa-se a forma do plano aprovado, como na correção
#: da .09/.10. Guarda-se o ID no campo da empresa, nunca o código.
GZ_RT_CONTAS = {
    "gz_rt_conta_cbs_id": ("2.01.01.09.17", "CBS a pagar – corrente", "CBS Payable – Current",
                           "liability_current"),
    "gz_rt_conta_ibs_uf_id": ("2.01.01.09.19", "IBS UF a pagar – corrente",
                              "IBS UF Payable – Current", "liability_current"),
    "gz_rt_conta_ibs_mun_id": ("2.01.01.09.20", "IBS Mun. a pagar – corrente",
                               "IBS Mun. Payable – Current", "liability_current"),
    "gz_rt_conta_cbs_recuperar_id": ("1.01.02.03.10", "CBS a Recuperar",
                                     "CBS to Recover - Credit", "asset_current"),
    "gz_rt_conta_ibs_recuperar_id": ("1.01.02.03.11", "IBS a Recuperar",
                                     "IBS to Recover - Credit", "asset_current"),
}
#: Rótulos pt trocados no padrão 19.0 (o pt da .09 diz "CBS", o da .10 diz "IBS"): corrigidos
#: SÓ pela ação de ligar, com a prévia mostrando, e só se ainda estiverem com o rótulo errado do
#: padrão — uma edição manual vence. Nunca por migração.
GZ_RT_ROTULOS = {
    "1.01.02.03.09": ("CBS a Recuperar", "IS Específico a Recuperar"),
    "1.01.02.03.10": ("IBS a Recuperar", "CBS a Recuperar"),
}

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
        help="Indicador (somente leitura na tela): ligado, as NFS-e com competência a partir da "
             "data de início saem pela regra de 2027. Liga-se pela ação \"Ligar a reforma nesta "
             "empresa\", que mostra antes o que será criado ou reaproveitado. Desligar não apaga "
             "nada.")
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
                    "faltam contas ou impostos da CBS/IBS (%s) — use \"Completar (prévia)\" "
                    "em Configurações → Faturamento → Impostos") % ", ".join(faltam), True))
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

    # ── Gatilho interno ──────────────────────────────────────────────
    def write(self, vals):
        """Caminho INTERNO (código e testes): gravar ``gz_rt_ativo=True`` numa empresa desligada
        chama o dono ``_gz_rt_ligar``. Na tela a caixa é só indicador (a ação "Ligar a reforma
        nesta empresa" abre a prévia) e o MCP genérico não grava o campo
        (``_gz_rt_campos_protegidos``); o ``configuracao_definir`` vai em duas fases."""
        ligando = self.browse()
        if vals.get("gz_rt_ativo") and not self.env.context.get("gz_rt_ligando"):
            ligando = self.filtered(lambda c: not c.sudo().gz_rt_ativo)
        res = super().write(vals)
        if ligando:
            ligando._gz_rt_ligar()
        return res

    def _gz_rt_campos_protegidos(self):
        """Campos que o MCP genérico (`update_record`/`gravar_lote`) não grava: o botão passa
        pelo caminho oficial (`configuracao_definir`, em duas fases com a prévia)."""
        return ("gz_rt_ativo", "gz_rt_data_inicio", "gz_rt_tax_cbs_id", "gz_rt_tax_ibs_uf_id",
                "gz_rt_tax_ibs_mun_id", *GZ_RT_CONTAS)

    def _gz_rt_exigir_administrador(self):
        if not self.env.su and not self.env.user.has_group("base.group_system"):
            raise AccessError(_(
                "Ligar ou desligar a Reforma Tributária 2027 é do administrador (grupo "
                "Configurações)."))

    # ── Ações da tela (Configurações → Faturamento → Impostos) ───────
    def action_gz_rt_ligar_previa(self):
        """Abre a prévia (``gz.rt.ligar.wizard``): nada é gravado até confirmar."""
        self.ensure_one()
        self._gz_rt_exigir_administrador()
        return {
            "type": "ir.actions.act_window", "name": _("Ligar a Reforma Tributária 2027"),
            "res_model": "gz.rt.ligar.wizard", "view_mode": "form", "target": "new",
            "context": {"default_company_id": self.id},
        }

    # ── O dono: a prévia (sem efeito colateral) ──────────────────────
    @api.model
    def _gz_rt_lang_pt(self):
        """``'pt_BR'`` se o idioma está ativo; senão ``None`` (os rótulos pt não existem)."""
        return self.env["res.lang"]._get_code("pt_BR") or None

    def _gz_rt_previa(self):
        """O que ``_gz_rt_ligar`` faria nesta empresa — SEM gravar nada (o mesmo plano que o
        ligar executa: uma fonte só para a tela, o MCP e a execução).

        ``{"bloqueios": [msg], "itens": [dict], "assinatura": str}``. Cada item tem ``tipo``
        (conta / rotulo / grupo / imposto), ``chave``, ``acao`` e ``texto``; a ``assinatura`` é o
        hash do plano: o ligar com assinatura recusa se a situação mudou desde a prévia."""
        self.ensure_one()
        empresa = self.sudo()
        bloqueios = [m for _c, m, impede in empresa._gz_rt_pendencias() if impede]
        itens = []
        for campo, (codigo, nome_pt, nome_en, tipo) in GZ_RT_CONTAS.items():
            rotulo = empresa._fields[campo].string
            atual = empresa[campo]
            if atual:
                itens.append({"tipo": "conta", "chave": campo, "acao": "manter", "id": atual.id,
                              "texto": _("%(r)s: %(c)s — mantida (já escolhida)") % {
                                  "r": rotulo, "c": atual.display_name}})
                continue
            conta, origem = empresa._gz_rt_achar_conta(codigo)
            if not conta:
                acao, texto = "criar", _("%(r)s: %(c)s %(n)s — criar") % {
                    "r": rotulo, "c": codigo, "n": nome_pt}
            elif origem == "empresa":
                acao, texto = "reaproveitar", _("%(r)s: %(c)s %(n)s — reaproveitar") % {
                    "r": rotulo, "c": codigo, "n": conta.name}
            else:
                acao, texto = "estender", _(
                    "%(r)s: %(c)s %(n)s — existe noutra empresa: estender a esta") % {
                    "r": rotulo, "c": codigo, "n": conta.name}
            if conta and not conta.active:
                texto += _(" (reativar)")
            itens.append({"tipo": "conta", "chave": campo, "acao": acao,
                          "id": conta.id or None, "codigo": codigo, "nome_pt": nome_pt,
                          "nome_en": nome_en, "account_type": tipo, "texto": texto})
        lang = self._gz_rt_lang_pt()
        for codigo, (antigo, novo) in GZ_RT_ROTULOS.items():
            conta, _origem = empresa._gz_rt_achar_conta(codigo)
            if lang and conta and conta.with_context(lang=lang).name == antigo:
                itens.append({"tipo": "rotulo", "chave": codigo, "acao": "renomear",
                              "id": conta.id, "lang": lang, "novo": novo, "texto": _(
                                  "%(c)s: corrigir o rótulo \"%(a)s\" → \"%(n)s\" (rótulo pt "
                                  "trocado no padrão do Odoo)") % {
                                  "c": codigo, "a": antigo, "n": novo}})
        if empresa.gz_rt_regime_ibscbs == "regular" and not bloqueios:
            itens += empresa._gz_rt_previa_impostos()
        assinatura = hashlib.sha256(json.dumps(
            [[i["tipo"], i["chave"], i["acao"], i.get("id"), i.get("aliquota")] for i in itens],
            sort_keys=True, default=str).encode()).hexdigest()
        return {"bloqueios": bloqueios, "itens": itens, "assinatura": assinatura}

    def _gz_rt_previa_impostos(self):
        """Grupos e impostos da CBS/IBS (regime regular), com a alíquota da vigência na data de
        início. Parte da prévia; não grava."""
        self.ensure_one()
        empresa = self.sudo()
        Grupo = self.env["account.tax.group"].sudo().with_context(active_test=False)
        aliquotas = empresa.gz_classificacao_tributaria_id.gz_aliquotas(
            empresa.gz_rt_data_inicio, empresa)
        itens = []
        for tributo, (campo, _cc, nome, _seq, posicao) in GZ_RT_IMPOSTOS.items():
            imposto = empresa[campo].with_context(active_test=False)
            grupo = imposto.tax_group_id if imposto else Grupo.search(
                [("company_id", "=", empresa.id), ("name", "=", nome)], limit=1)
            itens.append({"tipo": "grupo", "chave": tributo,
                          "acao": "reaproveitar" if grupo else "criar", "id": grupo.id or None,
                          "texto": _("Grupo de imposto %(n)s — %(a)s") % {
                              "n": nome, "a": _("reaproveitar") if grupo else _("criar")}})
            aliquota = aliquotas[posicao]
            if not imposto:
                acao, texto = "criar", _("Imposto %(n)s — criar com %(a)s%%") % {
                    "n": nome, "a": aliquota}
            elif imposto.amount != aliquota or not imposto.active:
                acao = "atualizar"
                texto = _("Imposto %(n)s — atualizar a alíquota %(de)s%% → %(a)s%%%(r)s") % {
                    "n": imposto.name, "de": imposto.amount, "a": aliquota,
                    "r": "" if imposto.active else _(" e reativar")}
            else:
                acao, texto = "reaproveitar", _("Imposto %(n)s — reaproveitar (%(a)s%%)") % {
                    "n": imposto.name, "a": aliquota}
            itens.append({"tipo": "imposto", "chave": tributo, "acao": acao,
                          "id": imposto.id or None, "aliquota": aliquota, "texto": texto})
        return itens

    def _gz_rt_achar_conta(self, codigo):
        """``(conta, origem)`` sem gravar: ``origem`` = "empresa" (achada nesta), "outra" (o
        código existe noutra empresa: o mesmo registro seria estendido) ou ``None``."""
        self.ensure_one()
        Conta = self.env["account.account"].sudo().with_context(active_test=False)
        achada = Conta.with_company(self).search(
            [*Conta._check_company_domain(self), ("code", "=", codigo)], limit=1)
        if achada:
            return achada, "empresa"
        for outra in self.env["res.company"].sudo().search([("id", "!=", self.id)]):
            achada = Conta.with_company(outra).search(
                [*Conta._check_company_domain(outra), ("code", "=", codigo)], limit=1)
            if achada:
                return achada, "outra"
        return Conta, None

    # ── O dono: ligar ────────────────────────────────────────────────
    def _gz_rt_ligar(self, assinatura=None):
        """Executa a prévia (``_gz_rt_previa``) — idempotente.

        1. Pré-requisitos: faltou algo, ``ValidationError`` com a lista e nada gravado.
        2. ``assinatura`` (a da prévia mostrada): se a situação mudou desde então, recusa.
        3. Contas: reaproveita, estende o MESMO registro de outra empresa, ou cria com o nome e
           o tipo do padrão ``l10n_br``. Campo já preenchido não é sobrescrito. Rótulos pt da
           .09/.10 corrigidos se ainda estiverem trocados.
        4. Regime regular: 3 grupos e 3 impostos por empresa (reativados se arquivados), com a
           alíquota da vigência na data de início. Simples: só contas.
        5. Liga (``gz_rt_ativo``) e registra no chatter o que foi feito.
        """
        self._gz_rt_exigir_administrador()
        if assinatura:
            self.ensure_one()
        for empresa in self:
            previa = empresa._gz_rt_previa()
            if previa["bloqueios"]:
                raise ValidationError(_(
                    "A Reforma Tributária 2027 não foi ligada em %(e)s. Falta:\n%(l)s\n\nNada "
                    "foi gravado.") % {"e": empresa.name, "l": "\n".join(
                        "• %s" % m for m in previa["bloqueios"])})
            if assinatura and assinatura != previa["assinatura"]:
                raise UserError(_(
                    "A situação de %s mudou desde a prévia (alguém criou ou alterou contas, "
                    "impostos ou a vigência). Nada foi gravado: abra a prévia de novo.")
                    % empresa.name)
            empresa._gz_rt_executar(previa["itens"])
        return True

    def _gz_rt_executar(self, itens):
        """Aplica os itens da prévia, na ordem: contas, rótulos, grupos e impostos."""
        self.ensure_one()
        empresa = self.sudo()
        Conta = self.env["account.account"].sudo().with_context(active_test=False)
        lang = self._gz_rt_lang_pt()
        contas = {}
        for item in itens:
            if item["tipo"] == "conta":
                if item["acao"] == "criar":
                    conta = empresa._gz_rt_criar_conta(item, lang)
                else:
                    conta = Conta.browse(item["id"])
                    if item["acao"] == "estender":
                        conta.write({
                            "code_mapping_ids": [Command.create({"company_id": empresa.id,
                                                                 "code": item["codigo"]})],
                            "company_ids": [Command.link(empresa.id)]})
                    if not conta.active:
                        conta.active = True
                contas[item["chave"]] = conta
            elif item["tipo"] == "rotulo":
                Conta.browse(item["id"]).with_context(lang=item["lang"]).name = item["novo"]
        empresa.with_context(gz_rt_ligando=True).write(
            {campo: conta.id for campo, conta in contas.items()})
        impostos = [i for i in itens if i["tipo"] in ("grupo", "imposto")]
        if impostos:
            empresa._gz_rt_garantir_impostos(contas, impostos)
        empresa.with_context(gz_rt_ligando=True).write({"gz_rt_ativo": True})
        feitos = [i["texto"] for i in itens if i["acao"] != "manter"]
        corpo = Markup(_(
            "Reforma Tributária 2027 <b>ligada</b> por %(u)s (regra a partir da competência "
            "%(d)s).")) % {"u": self.env.user.name,
                           "d": empresa.gz_rt_data_inicio.strftime("%m/%Y")}
        if feitos:
            corpo += Markup("<ul>%s</ul>") % Markup("").join(
                Markup("<li>%s</li>") % texto for texto in feitos)
        else:
            corpo += Markup(" ") + _("Contas e impostos já existiam: nada criado.")
        empresa.message_post(body=corpo)
        _logger.info("RT27: reforma ligada em %s por uid %s: %s", empresa.name, self.env.uid,
                     "; ".join(feitos) or "nada criado")

    def _gz_rt_criar_conta(self, item, lang):
        """Cria a conta com o código, o nome e o tipo do padrão ``l10n_br`` (reconcile como no
        padrão: falso). Com o pt ativo: nome en do padrão + rótulo pt; sem ele, só o pt."""
        self.ensure_one()
        Conta = self.env["account.account"].sudo().with_company(self)
        vals = {"code": item["codigo"], "account_type": item["account_type"],
                "reconcile": False, "company_ids": [Command.set([self.id])]}
        if lang:
            conta = Conta.with_context(lang="en_US").create(dict(vals, name=item["nome_en"]))
            conta.with_context(lang=lang).name = item["nome_pt"]
            return conta
        return Conta.create(dict(vals, name=item["nome_pt"]))

    def _gz_rt_garantir_impostos(self, contas, itens):
        """Grupos e impostos da prévia (regime regular)."""
        self.ensure_one()
        empresa = self.sudo()
        Imposto = self.env["account.tax"].sudo().with_context(active_test=False)
        Grupo = self.env["account.tax.group"].sudo().with_context(active_test=False)
        pais = empresa.account_fiscal_country_id or empresa.country_id
        grupos = {i["chave"]: i for i in itens if i["tipo"] == "grupo"}
        campos = {}
        for item in (i for i in itens if i["tipo"] == "imposto"):
            campo, campo_conta, nome, sequencia, _pos = GZ_RT_IMPOSTOS[item["chave"]]
            aliquota = item["aliquota"]
            if item["acao"] != "criar":
                imposto = Imposto.browse(item["id"])
                if item["acao"] == "atualizar":
                    imposto.write({"amount": aliquota, "active": True})
                campos[campo] = imposto.id
                continue
            g = grupos[item["chave"]]
            grupo = Grupo.browse(g["id"]) if g["id"] else Grupo.create({
                "name": nome, "company_id": empresa.id, "country_id": pais.id,
                "sequence": sequencia})
            pernas = [Command.clear(), Command.create({"repartition_type": "base"}),
                      Command.create({"repartition_type": "tax", "factor_percent": 100,
                                      "account_id": contas[campo_conta].id})]
            imposto = Imposto.create({
                "name": "%s %s%%" % (nome, ("%.4f" % aliquota).rstrip("0").rstrip(".")),
                "amount": aliquota, "active": True, "company_id": empresa.id,
                "country_id": pais.id, "type_tax_use": "sale", "amount_type": "percent",
                "price_include_override": "tax_excluded", "include_base_amount": False,
                "is_base_affected": False, "sequence": sequencia, "tax_group_id": grupo.id,
                "gz_nfse_tributo": item["chave"], "invoice_repartition_line_ids": pernas,
                "refund_repartition_line_ids": pernas})
            campos[campo] = imposto.id
        empresa.with_context(gz_rt_ligando=True).write(campos)

    # ── O dono: desligar ─────────────────────────────────────────────
    def _gz_rt_desligar(self):
        """Desliga sem apagar nem arquivar nada: as notas voltam à regra de 2026 e religar
        reaproveita os mesmos registros. Chatter com o autor."""
        self._gz_rt_exigir_administrador()
        for empresa in self.sudo().filtered("gz_rt_ativo"):
            empresa.write({"gz_rt_ativo": False})
            empresa.message_post(body=_(
                "Reforma Tributária 2027 desligada por %s. Nada foi apagado: as notas voltam à "
                "regra de 2026 e religar reaproveita as mesmas contas e impostos.")
                % self.env.user.name)
            _logger.info("RT27: reforma desligada em %s por uid %s", empresa.name, self.env.uid)
        return True
