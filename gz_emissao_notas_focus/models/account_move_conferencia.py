# -*- coding: utf-8 -*-
"""Reforma Tributária 2027 — conferência da fatura com o XML AUTORIZADO (RT27 E11, PLANO §2.9).

Dono: ``account.move._gz_rt_conferir_xml()``. O leitor é ``nfse_xml.ler_ibs_cbs`` (puro, E6).

* Gancho em ``_process_fiscal_authorized``: só na PRIMEIRA autorização (SEG-3), em savepoint, e
  nunca levanta (ODO-8/SEG-4) — ``_gz_rt_conferir_xml_seguro``.
* Portão: regra 2027 aplicada e empresa regular (BUG-11).
* Tributo a tributo (BUG-11/T72), mais o ISS e a base; soma das diferenças até R$ 0,05 sem
  diferença de ISS: complemento no diário GERAL (ODO-8); acima: divergência + atividade.
* Idempotente (BUG-10); hash do XML contra adulteração (SEG-2); NFS-e cancelada estorna o
  complemento.
"""
import hashlib
import logging

from markupsafe import Markup

from odoo import SUPERUSER_ID, _, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_base.hoje import hoje as gz_hoje

from . import nfse_xml
from .account_move_reforma import GZ_RT_CENTAVO, GZ_RT_TRIBUTOS
from .reforma_calculo import arredondar, dec
from .reforma_empresa import GZ_RT_IMPOSTOS

_logger = logging.getLogger(__name__)

#: Teto da soma das diferenças (fatura × XML) que vira lançamento complementar (§4.7 do dono).
GZ_RT_TETO_COMPLEMENTO = dec("0.05")


class AccountMoveConferenciaXml(models.Model):
    _inherit = "account.move"

    # ── E11: conferência com o XML ───────────────────────────────────
    gz_rt_divergencia_xml = fields.Boolean(
        string="Divergência de CBS/IBS com o XML", readonly=True, copy=False, index=True)
    gz_rt_conferencia = fields.Text(
        string="Conferência com o XML", readonly=True, copy=False)
    gz_rt_ajuste_move_id = fields.Many2one(
        "account.move", string="Complemento de CBS/IBS", readonly=True, copy=False,
        help="Lançamento no diário geral que alinha a fatura com o XML autorizado (diferença "
             "até R$ 0,05).")
    gz_rt_xml_hash = fields.Char(string="Hash do XML conferido", readonly=True, copy=False)

    # ==================================================================
    # E11 — conferência com o XML autorizado
    # ==================================================================
    def _gz_rt_conferir_xml_seguro(self, xml_bytes):
        """O gancho da autorização: savepoint + try, NUNCA levanta (ODO-8/SEG-4) — a nota já foi
        autorizada e esse fato não pode ser desfeito por uma conferência. Falhou: divergência."""
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                self._gz_rt_conferir_xml(xml_bytes)
        except Exception:  # noqa: BLE001 — a conferência nunca derruba a autorização
            _logger.exception("RT27: conferência do XML falhou na fatura %s", self.name)
            try:
                with self.env.cr.savepoint():
                    self._gz_rt_marcar_divergencia(_(
                        "A conferência automática com o XML falhou (erro interno, detalhe no log "
                        "do servidor). Confira a CBS/IBS à mão e use \"Reconferir XML\"."))
            except Exception:  # noqa: BLE001
                _logger.exception("RT27: nem a divergência pôde ser marcada em %s", self.name)

    def _gz_rt_conferir_xml(self, xml_bytes=None, reconferir=False):
        """Compara a fatura com o XML autorizado, tributo a tributo — o DONO (PLANO §2.9).

        Portão: regra 2027 aplicada e regime regular (na regra de 2026 e no Simples os valores do
        XML são informativos: nada a fazer, BUG-11). Idempotente: com complemento ou divergência
        já registrados, só reescreve o texto. Diferença total até R$ 0,05 sem diferença de ISS:
        complemento no diário GERAL; acima, ou com ISS diferente: divergência + atividade."""
        self.ensure_one()
        if not (self.gz_rt_regime_aplicado == "2027"
                and self.company_id.gz_rt_regime_ibscbs == "regular"):
            return False
        if xml_bytes is None:
            xml_bytes = self.l10n_br_fiscal_xml_id.sudo().raw
        if not xml_bytes:
            return False
        hash_xml = hashlib.sha256(xml_bytes).hexdigest()
        if self.gz_rt_xml_hash and self.gz_rt_xml_hash != hash_xml:
            if reconferir:
                raise UserError(_(
                    "O XML anexado à fatura %s não é o que foi conferido (o arquivo mudou). A "
                    "reconferência foi recusada: confira o XML na Receita.") % self.name)
            return False
        lido = nfse_xml.ler_ibs_cbs(xml_bytes)
        v = self._gz_valores_fiscais()
        if lido is None:
            return self._gz_rt_marcar_divergencia(_(
                "O XML autorizado não traz o grupo de IBS/CBS (ou não pôde ser lido), e esta nota "
                "é da regra de 2027. Confira na Receita."), hash_xml)
        odoo = {"cbs": dec(v["soma"]["cbs"]), "ibs_uf": dec(v["soma"]["ibs_uf"]),
                "ibs_mun": dec(v["soma"]["ibs_mun"])}
        xml = {"cbs": lido["vCBS"], "ibs_uf": lido["vIBSUF"], "ibs_mun": lido["vIBSMun"]}
        diferencas = {t: xml[t] - odoo[t] for t in GZ_RT_TRIBUTOS}
        iss_odoo = dec(v["soma"]["iss"])
        aliq_iss = dec(v["aliquota"].get("iss", 0.0))
        problemas = []
        if lido["vISSQN"] != arredondar(iss_odoo):
            problemas.append(_("ISS: XML %(x)s, fatura %(o)s") % {
                "x": lido["vISSQN"], "o": arredondar(iss_odoo)})
        if arredondar(lido["pAliqAplic"]) != arredondar(aliq_iss):
            problemas.append(_("alíquota do ISS: XML %(x)s%%, fatura %(o)s%%") % {
                "x": lido["pAliqAplic"], "o": arredondar(aliq_iss)})
        if abs(lido["vBC"] - dec(v["base_ibs_cbs"])) > GZ_RT_CENTAVO:
            problemas.append(_("base: XML %(x)s, fatura %(o)s") % {
                "x": lido["vBC"], "o": dec(v["base_ibs_cbs"])})
        soma = sum(abs(d) for d in diferencas.values())
        if soma > GZ_RT_TETO_COMPLEMENTO:
            problemas.append(_("CBS/IBS diferem em R$ %s no total (teto do complemento: R$ "
                               "0,05)") % soma)
        texto = self._gz_rt_texto_conferencia(lido, odoo, diferencas, v)
        if problemas:
            return self._gz_rt_marcar_divergencia(
                texto + "\n" + _("DIVERGÊNCIA: %s.") % "; ".join(problemas), hash_xml)
        if self.gz_rt_ajuste_move_id or self.gz_rt_divergencia_xml:
            self.sudo().write({"gz_rt_conferencia": texto, "gz_rt_xml_hash": hash_xml})
            return True
        if not soma:
            self.sudo().write({"gz_rt_conferencia": texto + "\n" + _("Conferida: igual ao XML."),
                               "gz_rt_xml_hash": hash_xml})
            return True
        if self._get_violated_lock_dates(self.date, True):
            return self._gz_rt_marcar_divergencia(
                texto + "\n" + _("A diferença de R$ %s caberia num complemento, mas o período de "
                                 "%s está bloqueado. Lance à mão ou reabra o período.")
                % (soma, self.date.strftime("%m/%Y")), hash_xml)
        ajuste = self._gz_rt_lancar_complemento(diferencas)
        self.sudo().write({
            "gz_rt_ajuste_move_id": ajuste.id, "gz_rt_xml_hash": hash_xml,
            "gz_rt_conferencia": texto + "\n" + _("Complemento %(m)s lançado (R$ %(s)s).") % {
                "m": ajuste.name, "s": soma}})
        self.message_post(body=_("CBS/IBS alinhados com o XML autorizado: complemento %(m)s no "
                                 "diário geral (diferença total R$ %(s)s).") % {
            "m": ajuste.name, "s": soma})
        return True

    def _gz_rt_texto_conferencia(self, lido, odoo, diferencas, v):
        """Texto montado pelo código, sem texto bruto do XML."""
        rotulos = {"cbs": "CBS", "ibs_uf": "IBS UF", "ibs_mun": "IBS Mun"}
        partes = ["%s: XML %s × fatura %s (dif. %s)" % (rotulos[t], {
            "cbs": lido["vCBS"], "ibs_uf": lido["vIBSUF"], "ibs_mun": lido["vIBSMun"]}[t],
            odoo[t], diferencas[t]) for t in GZ_RT_TRIBUTOS]
        partes.append(_("base XML %(x)s × fatura %(o)s") % {"x": lido["vBC"],
                                                              "o": dec(v["base_ibs_cbs"])})
        # vTotNF: informativo até a homologação (risco §9: em 2026 ele é o líquido).
        partes.append(_("vTotNF %(x)s × total da fatura %(o)s (informativo)") % {
            "x": lido["vTotNF"], "o": arredondar(self.amount_total)})
        return _("Conferência com o XML em %s: ") % gz_hoje(
            self.env, self.company_id).strftime("%d/%m/%Y") + "; ".join(partes) + "."

    def _gz_rt_marcar_divergencia(self, texto, hash_xml=None):
        self.ensure_one()
        vals = {"gz_rt_divergencia_xml": True, "gz_rt_conferencia": texto}
        if hash_xml:
            vals["gz_rt_xml_hash"] = hash_xml
        self.sudo().write(vals)
        self._gz_atividade_por_resumo(
            _("Conferir CBS/IBS com o XML: %s") % (self.name or ""),
            Markup("<p>%s</p><p>%s</p>") % (texto, _(
                "Nada foi lançado. Confira a nota na Receita e acerte à mão; depois use "
                "\"Reconferir XML\".")))
        return False

    def _gz_rt_lancar_complemento(self, diferencas):
        """Lançamento complementar receita ↔ CBS/IBS a recolher, no diário GERAL da empresa
        (ODO-8: no diário da fatura consumiria o próximo número FAT), na `date` da fatura, sem
        `reversed_entry_id` e sem linha de cliente (o título fica intacto)."""
        self.ensure_one()
        empresa = self.company_id
        Move = self.env["account.move"].with_company(empresa).with_user(SUPERUSER_ID)
        diario = self.env["account.journal"].with_user(SUPERUSER_ID).search([
            *self.env["account.journal"]._check_company_domain(empresa),
            ("type", "=", "general")], limit=1)
        if not diario:
            raise UserError(_("A empresa %s não tem diário geral para o complemento.")
                            % empresa.name)
        receita = self.invoice_line_ids.filtered(
            lambda l: l.display_type == "product")[:1].account_id
        linhas = []
        for tributo, diferenca in diferencas.items():
            if not diferenca:
                continue
            conta = self.line_ids.filtered(
                lambda l: l.tax_line_id.gz_nfse_tributo == tributo)[:1].account_id \
                or empresa.sudo()[GZ_RT_IMPOSTOS[tributo][1]]
            valor = float(abs(diferenca))
            # XML maior: mais tributo a recolher (C passivo), menos receita (D receita).
            debito, credito = (receita, conta) if diferenca > 0 else (conta, receita)
            nome = _("Complemento %(t)s — %(f)s") % {"t": tributo.upper(), "f": self.name}
            linhas += [(0, 0, {"account_id": debito.id, "debit": valor, "credit": 0.0,
                               "name": nome, "partner_id": self.partner_id.id}),
                       (0, 0, {"account_id": credito.id, "debit": 0.0, "credit": valor,
                               "name": nome, "partner_id": self.partner_id.id})]
        ajuste = Move.create({
            "move_type": "entry", "journal_id": diario.id, "date": self.date,
            "ref": _("Complemento CBS/IBS × XML — %s") % self.name, "line_ids": linhas})
        ajuste.action_post()
        return ajuste

    def _gz_rt_estornar_complemento(self):
        """NFS-e cancelada: o complemento é estornado (BUG-10/T70)."""
        for move in self.filtered(lambda m: m.gz_rt_ajuste_move_id.state == "posted"):
            ajuste = move.gz_rt_ajuste_move_id.with_user(SUPERUSER_ID)
            if ajuste.reversal_move_ids:
                continue
            data = gz_hoje(move.env, move.company_id)
            ajuste._reverse_moves([{"date": data, "ref": _("Estorno: %s") % ajuste.ref}],
                                  cancel=True)
            move.message_post(body=_("NFS-e cancelada: complemento de CBS/IBS %s estornado.")
                              % ajuste.name)

    def action_gz_rt_reconferir_xml(self):
        """Botão "Reconferir XML" (só a contabilidade): repete a conferência com o anexo, com
        recusa se o arquivo mudou (SEG-2) e o autor no chatter."""
        if not self.env.user.has_group("account.group_account_manager"):
            raise UserError(_("Só a contabilidade (administrador de contabilidade) reconfere o "
                              "XML."))
        for move in self:
            if move.l10n_br_fiscal_state != "authorized":
                raise UserError(_("Só se reconfere nota autorizada."))
            move._gz_rt_conferir_xml(reconferir=True)
            move.message_post(body=_("XML reconferido por %(u)s: %(t)s") % {
                "u": self.env.user.name, "t": move.gz_rt_conferencia or _("nada a conferir "
                                                                          "(regra 2026)")})
        return True

    # ==================================================================
    # Diagnóstico (lido pelo MCP `emissao_diagnostico`, RT27 E12)
    # ==================================================================
    def _gz_rt_diagnostico(self):
        """O que o MCP mostra de uma nota — montado aqui, pelos donos de cada regra, para o
        adaptador só repassar: regra calculada e aplicada, competência e ``dCompet``, valor do
        serviço e do contrato, CBS/IBS previstos × XML, retenções retiradas e pendências. Nunca
        o payload bruto (SEG-9)."""
        self.ensure_one()
        v = self._gz_valores_fiscais()
        if self._gz_rt_cbs_na_fatura() or any(v["soma"][t] for t in GZ_RT_TRIBUTOS):
            previsto = {t: v["soma"][t] for t in GZ_RT_TRIBUTOS}
            previsto["base"] = v["base_ibs_cbs"]
        else:
            calculo = self._gz_ibs_cbs_previsto()
            previsto = {"cbs": float(calculo.get("cbs_valor") or 0),
                        "ibs_uf": float(calculo.get("ibs_uf_valor") or 0),
                        "ibs_mun": float(calculo.get("ibs_mun_valor") or 0),
                        "base": calculo.get("ibs_cbs_base_calculo")} if calculo else None
        xml = None
        anexo = self.l10n_br_fiscal_xml_id.sudo()
        if anexo and anexo.raw:
            lido = nfse_xml.ler_ibs_cbs(anexo.raw)
            if lido:
                xml = {"cbs": float(lido["vCBS"]), "ibs_uf": float(lido["vIBSUF"]),
                       "ibs_mun": float(lido["vIBSMun"]), "base": float(lido["vBC"]),
                       "iss": float(lido["vISSQN"])}
        return {
            "move_id": self.id, "fatura": self.name,
            "regra": self._gz_rt_regime_da_nota(),
            "regra_aplicada": self.gz_rt_regime_aplicado or None,
            "competencia": str(self._gz_competencia()),
            "dcompet": str(self._gz_data_competencia_dps()),
            "valor_servico": v["valor_servico"],
            "total_contratado": self.gz_rt_total_contratado or None,
            "embutida": self._gz_rt_embutida_da_nota(),
            "previsto": previsto, "xml": xml,
            "conferencia": self.gz_rt_conferencia or None,
            "divergencia_xml": self.gz_rt_divergencia_xml,
            "pis_cofins_retidos_retirados": self._gz_sem_retencao_pis_cofins(),
            "pendencias": self._gz_validar_pre_emissao(),
        }

