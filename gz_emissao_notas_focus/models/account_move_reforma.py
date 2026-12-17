# -*- coding: utf-8 -*-
"""Reforma Tributária 2027 na FATURA — o que só age com o botão ligado (RT27 grupo B, E9–E10).

Donos (PLANO RT27 §3):

* ``_gz_rt_regime_da_nota()`` — a nota sai pela regra de 2026 ou de 2027 (E9);
* ``_gz_rt_cbs_na_fatura()`` — a fatura leva linhas de CBS/IBS (regra 2027 + regime regular);
* ``_gz_rt_pendencias_nota()`` — o que a reforma acrescenta às pendências da emissão (lida por
  ``_gz_pendencias_emissao``, o dono da lista);
* ``_gz_rt_preparar_fatura()`` — o embutido: vServ a partir do total contratado, impostos e o
  centavo (E10), em ordem fixa, idempotente;
* ``_gz_rt_acertar_centavo()`` — o ÚNICO uso do inverse de ``tax_totals`` (fatura e estorno).

A conferência com o XML autorizado (E11) está em ``account_move_conferencia.py``.

A aritmética é da função pura (``reforma_calculo``); o cálculo das linhas é o motor nativo do
19.0 (CBS/IBS fora do preço, depois do ISS, ``is_base_affected=False`` → base = serviço − ISS,
ODO-1). O módulo só confere e corrige o centavo do ``round_globally`` (ODO-3).
"""
import logging
from datetime import timedelta

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import date_utils, formatLang

from odoo.addons.gz_base.dias_uteis import dia_util
from odoo.addons.gz_base.hoje import hoje as gz_hoje

from .reforma_calculo import ZERO, arredondar, calcular_embutido, dec, decompor
from .reforma_empresa import GZ_RT_IMPOSTOS, GZ_RT_INICIO_MINIMO

_logger = logging.getLogger(__name__)

#: Os tributos da reforma, pelo campo técnico do imposto.
GZ_RT_TRIBUTOS = ("cbs", "ibs_uf", "ibs_mun")
#: Centavo que o módulo corrige sozinho por tributo (round_globally, ODO-3). Acima: configuração.
GZ_RT_CENTAVO = dec("0.01")


class AccountMoveReforma(models.Model):
    _inherit = "account.move"

    # ── E9: regime ───────────────────────────────────────────────────
    gz_rt_regime_aplicado = fields.Selection(
        [("2026", "Regra 2026"), ("2027", "Regra 2027")], string="Regra da reforma aplicada",
        readonly=True, copy=False,
        help="Gravada ao lançar a fatura. Se a regra calculada mudar depois (o botão foi "
             "desligado, a data de início mudou), a emissão é recusada até a fatura ser "
             "relançada.")

    # ── E10: embutido ────────────────────────────────────────────────
    gz_rt_total_contratado = fields.Monetary(
        string="Valor do contrato (total)", currency_field="currency_id",
        help="O total que o cliente paga pelo contrato. Na regra de 2027 com CBS/IBS embutidos "
             "(cliente sem aditivo de CBS/IBS por fora), o valor do serviço da nota é calculado "
             "a partir dele: serviço + CBS + IBS = este total (ou até R$ 0,02 abaixo, nunca "
             "acima).")
    gz_rt_embutida = fields.Boolean(
        string="CBS/IBS embutidos", compute="_compute_gz_rt_faixa",
        help="A regra 2027 se aplica e o cliente não assinou o aditivo de CBS/IBS por fora.")
    gz_rt_faixa = fields.Char(string="Regra da nota", compute="_compute_gz_rt_faixa")
    gz_rt_composicao = fields.Html(
        string="Composição da NFS-e", compute="_compute_gz_rt_composicao", sanitize=True)

    # ==================================================================
    # E9 — regime, critério e pendências
    # ==================================================================
    def _gz_rt_regime_da_nota(self):
        """'2027' se é NFS-e (`_gz_rt_aplica`), a empresa ligou a reforma e a competência é a
        partir da data de início; senão '2026'. A nota de crédito segue a origem."""
        self.ensure_one()
        if self.move_type == "out_refund":
            origem = self.reversed_entry_id
            if not origem:
                return "2026"
            return origem.gz_rt_regime_aplicado or origem._gz_rt_regime_da_nota()
        if not self._gz_rt_aplica():
            return "2026"
        empresa = self.company_id.sudo()
        if empresa.gz_rt_ativo and self._gz_competencia() >= (
                empresa.gz_rt_data_inicio or GZ_RT_INICIO_MINIMO):
            return "2027"
        return "2026"

    def _gz_rt_cbs_na_fatura(self):
        """A fatura leva linhas de CBS/IBS: regra 2027 e empresa do regime regular."""
        self.ensure_one()
        return (self._gz_rt_regime_da_nota() == "2027"
                and self.company_id.gz_rt_regime_ibscbs == "regular")

    def _gz_rt_impostos_empresa(self):
        empresa = self.company_id.sudo()
        return (empresa.gz_rt_tax_cbs_id | empresa.gz_rt_tax_ibs_uf_id
                | empresa.gz_rt_tax_ibs_mun_id).with_env(self.env)

    def _gz_rt_embutida_da_nota(self):
        """CBS/IBS embutidos no total: regra 2027 regular e o cliente SEM o aditivo de CBS/IBS
        por fora (campo por empresa no cliente; não marcado = embutido, §11/§13)."""
        self.ensure_one()
        if not self._gz_rt_cbs_na_fatura():
            return False
        cliente = self.partner_id.commercial_partner_id.with_company(self.company_id)
        return not cliente.gz_rt_cbs_por_fora

    def _gz_rt_bloqueio_desligado(self):
        """Q2: empresa regular, competência ≥ início da regra 2027 e botão desligado — a Sefin
        cobraria CBS sobre o preço cheio e o Odoo não lançaria passivo."""
        self.ensure_one()
        empresa = self.company_id.sudo()
        if (self.move_type != "out_invoice" or empresa.gz_rt_ativo
                or empresa.gz_rt_regime_ibscbs != "regular" or not self._gz_rt_aplica()):
            return ""
        inicio = empresa.gz_rt_data_inicio or GZ_RT_INICIO_MINIMO
        if self._gz_competencia() < inicio:
            return ""
        return _("Ligue a Reforma Tributária 2027: a competência %(c)s de %(e)s já é da regra "
                 "de 2027, e a empresa está com a reforma desligada. Emitida assim, a NFS-e "
                 "sairia com CBS/IBS calculados pela Receita sobre o preço cheio, sem o "
                 "lançamento no Odoo. Peça ao administrador para ligar em Configurações → "
                 "Impostos → Reforma Tributária (IBS/CBS). Nada foi emitido.") % {
            "c": self._gz_competencia().strftime("%m/%Y"), "e": empresa.name}

    def _gz_rt_aliquotas_da_nota(self):
        """O ÚNICO ponto que converte pontos percentuais em fração (§2.3): ISS da linha e
        CBS/IBS dos impostos da empresa. ``{iss, cbs, ibs_uf, ibs_mun}`` em ``Decimal``."""
        self.ensure_one()
        produtos = self.invoice_line_ids.filtered(lambda l: l.display_type == "product")
        iss = produtos.tax_ids.filtered(lambda t: t.gz_nfse_tributo == "iss")[:1]
        empresa = self.company_id.sudo()
        resultado = {"iss": dec(iss.amount) / 100 if iss else ZERO}
        for tributo, (campo, *_r) in GZ_RT_IMPOSTOS.items():
            resultado[tributo] = dec(empresa[campo].amount) / 100
        return resultado

    def _gz_rt_bloqueios_fatura(self):
        """O que impede a fatura de sair pela regra de 2027 com CBS/IBS na fatura — o DONO dos
        bloqueios do embutido (lido pela lista de pendências e pelo `_post`). ``[(codigo, msg)]``.
        """
        self.ensure_one()
        if not self._gz_rt_cbs_na_fatura():
            return []
        bloqueios = []
        impostos = self._gz_rt_impostos_empresa()
        classificacao = self._gz_classificacao_da_nota()
        aliquotas = classificacao.gz_aliquotas(self._gz_competencia(), self.company_id) \
            if classificacao else None
        if len(impostos) == 3 and aliquotas:
            esperado = dict(zip(("ibs_uf", "ibs_mun", "cbs"), aliquotas))
            erradas = [i for i in impostos
                       if round(i.amount, 4) != round(esperado[i.gz_nfse_tributo], 4)]
            if erradas:
                bloqueios.append(("rt.aliquota", _(
                    "A alíquota dos impostos da reforma não é a da vigência na competência %(c)s "
                    "(%(l)s). Ligue a reforma de novo para atualizar, ou confira a vigência.") % {
                    "c": self._gz_competencia().strftime("%m/%Y"),
                    "l": "; ".join("%s %s%% ≠ %s%%" % (i.name, i.amount,
                                                       esperado[i.gz_nfse_tributo])
                                   for i in erradas)}))
        if not self._gz_rt_embutida_da_nota():
            return bloqueios
        produtos = self.invoice_line_ids.filtered(
            lambda l: l.display_type == "product" and l.price_unit)
        if not self.gz_rt_total_contratado:
            bloqueios.append(("rt.total", _(
                "Informe o \"Valor do contrato (total)\": com CBS/IBS embutidos, o valor do "
                "serviço da nota é calculado a partir dele.")))
        if len(produtos) > 1:
            bloqueios.append(("rt.linhas", _(
                "Com CBS/IBS embutidos a fatura leva uma só linha de serviço com valor (há %s). "
                "Junte as linhas ou separe em faturas.") % len(produtos)))
        if any(l.quantity != 1 or l.discount for l in produtos):
            bloqueios.append(("rt.quantidade", _(
                "Com CBS/IBS embutidos a linha de serviço precisa de quantidade 1 e sem desconto: "
                "o valor do serviço é calculado a partir do total do contrato.")))
        return bloqueios

    def _gz_rt_pendencias_nota(self):
        """O que a reforma acrescenta às pendências da emissão (`_gz_pendencias_emissao`).
        ``[(codigo, mensagem)]``."""
        self.ensure_one()
        if self.move_type != "out_invoice" or not self._gz_rt_aplica():
            return []
        pendencias = []
        desligado = self._gz_rt_bloqueio_desligado()
        if desligado:
            pendencias.append(("rt.desligado", desligado))
        regime = self._gz_rt_regime_da_nota()
        if (self.state == "posted" and self.gz_rt_regime_aplicado
                and self.gz_rt_regime_aplicado != regime):
            pendencias.append(("rt.regime_mudou", _(
                "A fatura foi lançada pela %(a)s, mas hoje a nota sairia pela %(h)s (a reforma "
                "foi ligada/desligada ou a data de início mudou). Volte a fatura para rascunho e "
                "lance de novo.") % {"a": dict(self._fields["gz_rt_regime_aplicado"].selection)[
                    self.gz_rt_regime_aplicado], "h": _("Regra %s") % regime}))
        if regime != "2027":
            return pendencias
        empresa = self.company_id
        for _codigo, msg, impede in empresa._gz_rt_pendencias(ligada=True):
            if impede and _codigo != "rt.vigencia":
                pendencias.append(("rt.empresa", _("Reforma 2027 em %(e)s: %(m)s.") % {
                    "e": empresa.name, "m": msg}))
        # 6 — vigência ativa NA COMPETÊNCIA.
        if not self.env["gz.aliquota.ibscbs"].sudo().gz_vigente(self._gz_competencia(), empresa):
            pendencias.append(("rt.vigencia", _(
                "Não há vigência de alíquotas de IBS/CBS ativa na competência %s (Contabilidade "
                "→ Configuração → Alíquotas de IBS/CBS).")
                % self._gz_competencia().strftime("%m/%Y")))
        # 7 — o modelo de descrição do perfil (só no regime 2027, §2.11).
        perfil = self.l10n_br_fiscal_profile_id
        if perfil and not (perfil.description_template or "").strip():
            pendencias.append(("rt.descricao", _(
                "O perfil fiscal \"%s\" não tem modelo de descrição: na regra de 2027 a "
                "discriminação da nota sai do modelo (marcadores {cooperativa}, {competencia}, "
                "{valor}).") % perfil.name))
        pendencias.extend(self._gz_rt_bloqueios_fatura())
        return pendencias

    # ==================================================================
    # E10 — o embutido
    # ==================================================================
    def _gz_rt_preparar_fatura(self):
        """Deixa a fatura pronta para lançar pela regra da nota — ordem FIXA (BUG-03), idempotente:

        1. retira as linhas de produto de valor zero (chatter);
        2. impostos: os 3 da empresa em cada linha de serviço, e nenhum outro de CBS/IBS;
        3. embutido: ``price_unit = vServ`` a partir do total contratado (função pura);
        4–5. confere CBS/IBS e a base contra a função pura; até 0,01 por tributo acerta pelo
           inverse de ``tax_totals``; acima, ``UserError`` (configuração errada do ISS/impostos);
        6. assertiva: ``vServ + CBS + IBS == total − resíduo`` (resíduo > 0: aviso no chatter).

        Fora da regra 2027 regular (desligado, 2026, Simples): só tira os impostos da reforma da
        empresa que tenham ficado numa fatura em rascunho (botão desligado depois), com chatter.
        """
        self.ensure_one()
        impostos_rt = self._gz_rt_impostos_empresa()
        produtos = self.invoice_line_ids.filtered(lambda l: l.display_type == "product")
        if not self._gz_rt_cbs_na_fatura():
            com_rt = produtos.filtered(lambda l: l.tax_ids & impostos_rt) if impostos_rt else []
            if com_rt:
                for linha in com_rt:
                    linha.tax_ids = [(3, i.id) for i in linha.tax_ids & impostos_rt]
                self.message_post(body=_(
                    "Regra 2026 nesta nota: os impostos da reforma (CBS/IBS) foram retirados da "
                    "fatura."))
            return
        bloqueios = self._gz_rt_bloqueios_fatura()
        if bloqueios:
            raise UserError(_("A fatura não pode ser lançada pela regra de 2027:\n%s")
                            % "\n".join("• %s" % m for _c, m in bloqueios))
        # 1 — linhas zero
        zeradas = produtos.filtered(lambda l: not l.price_unit)
        if zeradas:
            nomes = ", ".join(zeradas.mapped(lambda l: l.product_id.name or l.name or "?"))
            self.invoice_line_ids = [(2, l.id) for l in zeradas]
            self.message_post(body=_("Linhas de valor zero retiradas da fatura (não vão para a "
                                     "NFS-e): %s.") % nomes)
            produtos -= zeradas
        # 2 — impostos
        for linha in produtos:
            outros = linha.tax_ids.filtered(lambda t: t.gz_nfse_tributo in GZ_RT_TRIBUTOS)
            if outros != impostos_rt:
                linha.tax_ids = [(3, t.id) for t in outros - impostos_rt] + [
                    (4, t.id) for t in impostos_rt - outros]
        aliquotas = self._gz_rt_aliquotas_da_nota()
        args = (aliquotas["iss"], aliquotas["cbs"], aliquotas["ibs_uf"], aliquotas["ibs_mun"])
        # 3 — vServ
        embutida = self._gz_rt_embutida_da_nota()
        if embutida:
            calculo = calcular_embutido(self.gz_rt_total_contratado, *args)
            if arredondar(produtos.price_unit) != calculo["vserv"]:
                produtos.price_unit = float(calculo["vserv"])
            alvo = calculo
        else:
            alvo = decompor(self._gz_valores_fiscais()["valor_servico"], *args)
        # 4 — a receita é BRUTA (= vServ): com o ISS na ordem depois das retenções, o motor o
        # trata como incluído no preço sem a perna negativa, e a receita sai líquida do ISS.
        subtotal = arredondar(sum(produtos.mapped("price_subtotal")))
        if subtotal != arredondar(alvo["vserv"]):
            raise UserError(_(
                "Configuração dos impostos: a receita da linha saiu %(r)s, e o valor do serviço é "
                "%(s)s. O imposto de ISS precisa vir ANTES das retenções (sequência menor) e ter "
                "as duas pernas (+100%% a recolher, −100%% dedução). Nada foi lançado.") % {
                "r": subtotal, "s": arredondar(alvo["vserv"])})
        # 4–5 — conferência e centavo
        self._gz_rt_acertar_centavo(alvo, estrito=True)
        # 6 — assertiva
        if embutida:
            v = self._gz_valores_fiscais()
            soma = sum(dec(v["soma"][t]) for t in GZ_RT_TRIBUTOS) + dec(v["valor_servico"])
            total = arredondar(self.gz_rt_total_contratado)
            if soma != total - calculo["residuo"]:
                raise UserError(_(
                    "O embutido não fechou: serviço + CBS + IBS = %(s)s, e o contrato é %(t)s "
                    "(sobra esperada %(r)s). Nada foi lançado; avise o suporte.") % {
                    "s": soma, "t": total, "r": calculo["residuo"]})
            if calculo["residuo"]:
                self.message_post(body=_(
                    "Contrato de R$ %(t)s: não existe valor de serviço que, somado à CBS e ao IBS "
                    "arredondados, dê exatamente o total. A nota sai R$ %(r)s abaixo do contrato "
                    "(serviço %(s)s), nunca acima (decisão Q3). Na conciliação, a sobra vai para "
                    "a conta de arredondamentos.") % {
                    "t": total, "r": calculo["residuo"], "s": calculo["vserv"]})

    def _gz_rt_valores_rt(self):
        """``{tributo: Decimal}`` e a base, das linhas de imposto de CBS/IBS desta fatura."""
        self.ensure_one()
        valores = dict.fromkeys(GZ_RT_TRIBUTOS, ZERO)
        base = None
        for linha in self.line_ids.filtered(
                lambda l: l.tax_line_id.gz_nfse_tributo in GZ_RT_TRIBUTOS):
            valores[linha.tax_line_id.gz_nfse_tributo] += arredondar(abs(linha.amount_currency))
            if base is None:
                base = arredondar(abs(linha.tax_base_amount))
        return valores, base

    def _gz_rt_acertar_centavo(self, alvo, estrito=True):
        """Leva cada linha de CBS/IBS ao valor de ``alvo`` (``{cbs, ibs_uf, ibs_mun[, base]}``)
        pelo inverse de ``tax_totals`` — o ÚNICO uso dele (ODO-2: só sobrevive se for o último
        passo). Diferença acima de 0,01 num tributo (ou na base): com ``estrito``, ``UserError`` de
        configuração (ODO-1/T63); sem, nada é feito (estorno parcial). Devolve o que acertou."""
        self.ensure_one()
        atual, base = self._gz_rt_valores_rt()
        if "base" in alvo and base is not None and abs(base - dec(alvo["base"])) > GZ_RT_CENTAVO:
            if estrito:
                raise UserError(_(
                    "Configuração dos impostos: a base da CBS/IBS na fatura é %(b)s, e a regra de "
                    "2027 manda serviço − ISS = %(e)s. Confira o imposto de ISS (incluído no "
                    "preço, \"afeta a base dos seguintes\") e os impostos da reforma (depois do "
                    "ISS, sem \"base afetada\"). Nada foi lançado.") % {
                    "b": base, "e": dec(alvo["base"])})
            return {}
        diferencas = {t: dec(alvo[t]) - atual[t] for t in GZ_RT_TRIBUTOS if t in alvo}
        grandes = {t: d for t, d in diferencas.items() if abs(d) > GZ_RT_CENTAVO}
        if grandes:
            if estrito:
                raise UserError(_(
                    "Configuração dos impostos: a fatura calcula %(l)s, longe do esperado pela "
                    "regra de 2027. Confira o ISS e os impostos da reforma. Nada foi lançado.") % {
                    "l": "; ".join("%s %s (esperado %s)" % (t, atual[t], dec(alvo[t]))
                                   for t in grandes)})
            return {}
        acertar = {t: d for t, d in diferencas.items() if d}
        if not acertar:
            return {}
        # O grupo de imposto de cada tributo, das PRÓPRIAS linhas (vale também para o estorno e
        # para impostos de CBS/IBS que não sejam os da empresa). O inverse acerta o grupo inteiro:
        # só se usa se o grupo tiver um tributo só.
        grupos = {}
        for tributo in acertar:
            grupo = self.line_ids.filtered(
                lambda l: l.tax_line_id.gz_nfse_tributo == tributo).tax_line_id.tax_group_id
            no_grupo = self.line_ids.filtered(lambda l: l.tax_line_id and l.tax_group_id == grupo)
            if len(grupo) != 1 or set(no_grupo.tax_line_id.mapped("gz_nfse_tributo")) != {tributo}:
                if estrito:
                    raise UserError(_(
                        "Configuração dos impostos: o %s precisa de um grupo de imposto só dele "
                        "para o acerto do centavo.") % tributo)
                return {}
            grupos[grupo.id] = tributo
        totais = self.tax_totals
        for subtotal in totais.get("subtotals", []):
            for grupo in subtotal.get("tax_groups", []):
                tributo = grupos.get(grupo.get("id"))
                if tributo:
                    grupo["tax_amount_currency"] = float(dec(alvo[tributo]))
        self.tax_totals = totais
        depois, _base = self._gz_rt_valores_rt()
        if any(depois[t] != dec(alvo[t]) for t in acertar):
            raise UserError(_("O acerto do centavo da CBS/IBS não pegou (%s). Avise o suporte.")
                            % ", ".join("%s %s" % (t, depois[t]) for t in acertar))
        return acertar

    def _gz_rt_espelhar_estorno(self):
        """Nota de crédito de fatura com CBS/IBS: as linhas de CBS/IBS espelham a ORIGEM (BUG-02),
        sem recalcular — o centavo acertado na origem não se perde. Só no estorno integral
        (diferença de até 0,01 por tributo); um estorno parcial fica com o cálculo nativo."""
        self.ensure_one()
        origem = self.reversed_entry_id
        if not origem:
            return
        alvo, _base = origem._gz_rt_valores_rt()
        if not any(alvo.values()):
            return
        acertou = self._gz_rt_acertar_centavo(alvo, estrito=False)
        if acertou:
            self.message_post(body=_("CBS/IBS do estorno espelhados da fatura de origem %(o)s "
                                     "(%(l)s).") % {
                "o": origem.name, "l": ", ".join("%s %s" % (t, alvo[t]) for t in acertou)})

    @api.onchange("gz_rt_total_contratado")
    def _onchange_gz_rt_total_contratado(self):
        """Prévia na tela: o valor do serviço a partir do total. O cálculo que vale é o do
        `_post` (`_gz_rt_preparar_fatura`)."""
        for move in self:
            if not (move.gz_rt_total_contratado and move._gz_rt_embutida_da_nota()):
                continue
            produtos = move.invoice_line_ids.filtered(
                lambda l: l.display_type == "product" and l.price_unit)
            if len(produtos) != 1:
                continue
            aliquotas = move._gz_rt_aliquotas_da_nota()
            try:
                calculo = calcular_embutido(move.gz_rt_total_contratado, aliquotas["iss"],
                                            aliquotas["cbs"], aliquotas["ibs_uf"],
                                            aliquotas["ibs_mun"])
            except ValueError:
                continue
            produtos.price_unit = float(calculo["vserv"])

    @api.depends("move_type", "company_id", "partner_id", "journal_id", "invoice_date",
                 "taxable_supply_date", "l10n_br_fiscal_profile_id", "l10n_br_service_code")
    def _compute_gz_rt_faixa(self):
        for move in self:
            move.gz_rt_embutida = False
            move.gz_rt_faixa = False
            if move.move_type not in ("out_invoice", "out_refund") or not move._gz_rt_aplica():
                continue
            if move.company_id.gz_rt_regime_ibscbs in ("simples_das", "simples_regular"):
                move.gz_rt_faixa = _("Simples Nacional: sem CBS/IBS na fatura")
            elif move._gz_rt_regime_da_nota() == "2027":
                move.gz_rt_embutida = move._gz_rt_embutida_da_nota()
                move.gz_rt_faixa = (_("Regra 2027 aplicada: CBS/IBS embutidos no valor do "
                                      "contrato") if move.gz_rt_embutida
                                    else _("Regra 2027 aplicada: CBS/IBS por fora"))
            else:
                move.gz_rt_faixa = _("Regra 2026")

    @api.depends("gz_rt_total_contratado", "line_ids.balance", "gz_rt_conferencia",
                 "taxable_supply_date", "invoice_date")
    def _compute_gz_rt_composicao(self):
        """O painel só leitura da tela (UX §2.2): sai de `_gz_valores_fiscais` e da função pura,
        sem conta na view."""
        for move in self:
            move.gz_rt_composicao = False
            if move.move_type != "out_invoice" or not move._gz_rt_aplica() \
                    or not move._gz_rt_cbs_na_fatura():
                continue
            v = move._gz_valores_fiscais()
            moeda = lambda x: formatLang(move.env, float(x), currency_obj=move.currency_id)
            linhas = [(_("Valor do serviço (vServ)"), v["valor_servico"]),
                      (_("ISS"), v["soma"]["iss"]),
                      (_("Base do IBS/CBS (serviço − ISS)"), v["base_ibs_cbs"]),
                      (_("CBS"), v["soma"]["cbs"]),
                      (_("IBS estadual"), v["soma"]["ibs_uf"]),
                      (_("IBS municipal"), v["soma"]["ibs_mun"]),
                      (_("(−) Retenções federais"), v["retencoes_federais"]),
                      (_("Total da nota (a receber)"), v["total_nf"])]
            if move.gz_rt_total_contratado:
                sobra = dec(move.gz_rt_total_contratado) - dec(v["valor_servico"]) - sum(
                    dec(v["soma"][t]) for t in GZ_RT_TRIBUTOS)
                linhas += [(_("Valor do contrato"), move.gz_rt_total_contratado),
                           (_("Sobra abaixo do contrato"), arredondar(sobra))]
            corpo = Markup("").join(
                Markup("<tr><td>%s</td><td class='text-end'>%s</td></tr>") % (rotulo, moeda(valor))
                for rotulo, valor in linhas)
            rodape = Markup("")
            if move.gz_rt_conferencia:
                rodape = Markup("<p class='text-muted small mb-0'>%s</p>") % move.gz_rt_conferencia
            move.gz_rt_composicao = Markup(
                "<table class='table table-sm mb-1'><tbody>%s</tbody></table>%s") % (corpo, rodape)

    @api.depends("gz_rt_total_contratado", "company_id.gz_rt_regime_ibscbs",
                 "company_id.gz_rt_ativo", "company_id.gz_rt_data_inicio",
                 "invoice_line_ids.quantity",
                 "invoice_line_ids.discount", "invoice_line_ids.tax_ids")
    def _compute_fiscal_pendencias(self):
        # Só acrescenta as dependências da reforma às da lista (UX-7).
        return super()._compute_fiscal_pendencias()

    # ==================================================================
    # Estorno 2027: a data
    # ==================================================================
    def _gz_rt_vencimento_cbs(self):
        """Vencimento da CBS da competência desta nota — o DONO: o último dia útil (calendário
        civil, `gz_base.dias_uteis`) do mês seguinte à competência. Lido por `_gz_rt_data_estorno`
        (até quando a apuração está aberta) e por `_gz_rt_avisos` (texto do aviso)."""
        self.ensure_one()
        limite = date_utils.end_of(self._gz_competencia() + timedelta(days=1), "month")
        while not dia_util(limite):
            limite -= timedelta(days=1)
        return limite

    def _gz_rt_data_estorno(self):
        """Data do estorno desta fatura (veredito 5 do conselho fiscal, §13): na regra de 2027, a
        competência da origem enquanto a apuração dela estiver aberta (hoje ≤ último dia útil do
        mês seguinte e o período não bloqueado); senão, e na regra de 2026, o hoje da unidade.
        Nunca data futura: no próprio mês da competência é hoje."""
        self.ensure_one()
        hoje = gz_hoje(self.env, self.company_id)
        if self.gz_rt_regime_aplicado != "2027":
            return hoje
        competencia = self._gz_competencia()
        if hoje <= competencia:
            return hoje
        limite = self._gz_rt_vencimento_cbs()
        if hoje <= limite and not self._get_violated_lock_dates(competencia, True):
            return competencia
        return hoje

    def _gz_rt_campos_protegidos(self):
        """Campos que o MCP genérico não grava (`update_record`/`gravar_lote`): são resultado da
        regra e da conferência, não dado digitado."""
        return ("gz_rt_regime_aplicado", "gz_rt_divergencia_xml", "gz_rt_conferencia",
                "gz_rt_ajuste_move_id", "gz_rt_xml_hash")
