# -*- coding: utf-8 -*-
"""A regra de vigência do termo corrigido e o "Substituído" (R3; guia §4 "Corrigir"; FR0 §2;
parecer 05 E3/E4/CT1/RA5) — por HERANÇA, sem tocar o `gz_sign` nem o documento assinado.

**O termo assinado continua íntegro e guardado** (o PDF, o hash e a trilha do `gz_sign` não mudam:
parecer 08 §8.1). O que muda é só a VIGÊNCIA, num campo do servidor no próprio termo:

* a correção (na recepção ou pelo associado num pedido devolvido) que muda dado do termo marca os
  termos ASSINADOS do pedido `gz_rc_vigencia = "em_substituicao"`: eles saem de `_gz_termos()` (a
  aprovação espera o termo novo — E4 — e `_gz_refazer_termos` gera o termo COMPLETO, não o
  complementar), mas **continuam valendo** — o aceite do vínculo (a prova da multa) fica com eles;
* o termo novo é ligado em `gz_rc_substituto_id` (e religado se for refeito: recusado, vencido,
  corrigido de novo — E2);
* **assinado o novo**, o antigo vira "Substituído" (`gz_rc_vigencia = "substituido"`,
  `gz_rc_substituido_em`) e o aceite do titular passa ao termo novo NA PRÓPRIA assinatura
  (`_gz_efeito_adesao`: reabre e registra de novo, com o PDF novo — sem janela "sem aceite");
* **recusado, vencido ou abandonado o novo**, o antigo continua valendo (o aceite não mudou; o
  rótulo diz "Assinado — vale até o termo corrigido ser assinado"); o pedido volta à conferência
  com o alerta de sempre, e o encerramento automático de 30 dias **não o derruba** (CT1:
  `_gz_dominio_sem_assinatura_extra`).

Telas: a lista "Termos" da conferência no Odoo (`_gz_situacao_termo`) e a página dos termos
assinados por link (o substituído sai da lista: o novo é o que vale) dizem o mesmo.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica_adesao.models.edicao import ESTADOS_ABERTOS

VIGENCIAS = [("em_substituicao", "Vale até o termo corrigido ser assinado"),
             ("substituido", "Substituído")]
CAMPOS_DA_VIGENCIA = ("gz_rc_vigencia", "gz_rc_substituto_id", "gz_rc_substituido_em")


class GzContratoSubstituido(models.Model):
    _inherit = "gz.contrato"

    gz_rc_vigencia = fields.Selection(
        VIGENCIAS, "Vigência (correção)", readonly=True, copy=False, index=True,
        help="Vazio: o termo vale como está. \"Vale até o termo corrigido ser assinado\": uma "
             "correção gerou um termo novo, que ainda não foi assinado. \"Substituído\": o termo "
             "corrigido foi assinado; este fica guardado, íntegro, como histórico.")
    gz_rc_substituto_id = fields.Many2one(
        "gz.contrato", "Termo corrigido (substituto)", readonly=True, copy=False,
        index="btree_not_null")
    gz_rc_substituido_em = fields.Datetime("Substituído em", readonly=True, copy=False)

    def _gz_rc_vigencia_so_do_servidor(self, vals_list):
        if not self.env.su and any(set(CAMPOS_DA_VIGENCIA) & set(vals) for vals in vals_list):
            raise UserError(_("A vigência do termo é gravada só pelo sistema — nunca à mão."))

    @api.model_create_multi
    def create(self, vals_list):
        self._gz_rc_vigencia_so_do_servidor(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._gz_rc_vigencia_so_do_servidor([vals])
        resultado = super().write(vals)
        if vals.get("estado") == "assinado":
            self._gz_rc_marcar_substituidos()
        return resultado

    @api.model
    def default_get(self, campos):
        return super().default_get([c for c in campos if c not in CAMPOS_DA_VIGENCIA])

    def _gz_rc_antigos(self):
        """Os termos assinados que ESTES termos substituem (ou vão substituir ao serem assinados)."""
        if not self:
            return self.browse()
        return self.sudo().search([("gz_rc_substituto_id", "in", self.ids),
                                   ("estado", "=", "assinado")])

    def _gz_rc_marcar_substituidos(self):
        """O termo corrigido foi ASSINADO: o anterior vira "Substituído" (fica guardado)."""
        agora = fields.Datetime.now()
        for novo in self.sudo():
            antigos = novo._gz_rc_antigos().filtered(
                lambda c: c.gz_rc_vigencia == "em_substituicao")
            if not antigos:
                continue
            antigos.write({"gz_rc_vigencia": "substituido", "gz_rc_substituido_em": agora})
            for antigo in antigos:
                antigo.message_post(body=_(
                    "Substituído pelo termo corrigido %(n)s, assinado em %(q)s. Este termo continua "
                    "guardado, íntegro, como histórico.") % {
                        "n": novo.name, "q": fields.Datetime.to_string(agora)},
                    subtype_xmlid="mail.mt_note")
            pedidos = self.env["gz.clinica.adesao"].sudo().search(
                ["|", ("termo_ids", "in", antigos.ids), ("contrato_id", "in", antigos.ids)])
            for pedido in pedidos:
                pedido.message_post(body=_(
                    "O termo corrigido %(n)s foi assinado: %(a)s agora é \"Substituído\" (guardado "
                    "como histórico).") % {"n": novo.name, "a": ", ".join(antigos.mapped("name"))},
                    message_type="notification", subtype_xmlid="mail.mt_note",
                    author_id=self.env.ref("base.partner_root").id)

    def _gz_efeito_adesao(self):
        """O aceite do titular passa ao termo corrigido NA ASSINATURA dele (FR0 §2, item 3): o
        aceite registrado pelo termo que este substitui é reaberto e registrado de novo, com o PDF
        assinado agora — na mesma transação, sem a janela "sem aceite = sem multa"."""
        vinculo = self.vinculo_id.sudo()
        original_em = False
        if vinculo and vinculo.aceite_estado == "aceito" and self._gz_rc_antigos().filtered(
                lambda c: c.vinculo_id == vinculo and c._gz_eh_adesao()):
            original_em = vinculo.aceite_em
            vinculo.gz_aceite_reabrir()
        resultado = super()._gz_efeito_adesao()
        if original_em and vinculo.aceite_estado == "aceito":
            # R4b (decisão do dono): prazos, permanência e aceite contam da data do termo
            # ORIGINAL — a correção troca a prova (o PDF), nunca a data do aceite.
            vinculo.with_context(gz_aceite_interno=MARCA).write({"aceite_em": original_em})
        return resultado


class GzClinicaAdesaoVigencia(models.Model):
    _inherit = "gz.clinica.adesao"

    def _gz_termos(self):
        """Os termos que valem PARA A APROVAÇÃO: sem os que uma correção está substituindo (eles
        continuam valendo como prova até o novo ser assinado, mas a aprovação espera o novo) e sem
        os já substituídos."""
        return super()._gz_termos().filtered(lambda c: not c.gz_rc_vigencia)

    def _gz_rc_em_substituicao(self):
        """Os termos assinados deste pedido que valem até o termo corrigido ser assinado."""
        self.ensure_one()
        registro = self.sudo()
        return (registro.termo_ids | registro.contrato_id).filtered(
            lambda c: c.estado == "assinado" and c.gz_rc_vigencia == "em_substituicao")

    def _gz_situacao_termo(self, termo, estados=None):
        if termo.gz_rc_vigencia == "substituido":
            quando = self._gz_hora_local(termo.gz_rc_substituido_em, "%d/%m/%Y") \
                if termo.gz_rc_substituido_em else ""
            return _("Substituído por %(n)s%(q)s") % {
                "n": termo.gz_rc_substituto_id.name or _("termo corrigido"),
                "q": (_(" em %s") % quando) if quando else ""}
        if termo.gz_rc_vigencia == "em_substituicao" and termo.estado == "assinado":
            novo = termo.gz_rc_substituto_id
            # FR4 (auditoria funcional do r3, S.3-2): o termo novo VENCIDO fica com o estado
            # "em assinatura" (o vencimento é do pedido de assinatura): não está mais "a assinar".
            if novo and novo.estado not in ("assinado", "cancelado", "recusado") \
                    and novo.request_id.state != "vencido":
                return _("Assinado — vale até %s ser assinado") % novo.name
            return _("Assinado — continua valendo (a correção não foi assinada)")
        return super()._gz_situacao_termo(termo, estados)

    @api.model
    def _gz_dominio_sem_assinatura_extra(self):
        """CT1: quem assinou e espera só a reassinatura de uma correção não se encerra sozinho em
        30 dias (o termo assinado continua valendo; a equipe decide)."""
        # 2611a (OD-06/ENG-10): também não se encerram sozinhos o termo em PAPEL (o idoso sem
        # celular: o papel pode estar assinado na gaveta), o ADITIVO e a EXCLUSÃO (o encerramento
        # calado deixava o débito correndo e mandava "refaça pela página de adesão"): ficam no
        # "Esperando"/"Meu dia" até a recepção resolver.
        return list(super()._gz_dominio_sem_assinatura_extra()) + [
            ("termo_ids", "not any", [("estado", "=", "assinado"),
                                      ("gz_rc_vigencia", "=", "em_substituicao")]),
            ("assinatura_papel", "=", False), ("gz_rc_aditivo", "=", False),
            ("gz_rc_exclusao", "=", False)]

    def _gz_adesao_do_titular_a_refazer(self):
        """A adesão do titular (a junção da inclusão) que está sendo substituída por uma correção
        nasce de novo com o termo novo — nunca uma inclusão no lugar da adesão."""
        if super()._gz_adesao_do_titular_a_refazer():
            return True
        registro = self.sudo()
        vinculo = registro.titular_vinculo_id
        return bool(vinculo and registro.tipo == "inclusao"
                    and registro._gz_rc_em_substituicao().filtered(
                        lambda c: c.vinculo_id == vinculo and c._gz_eh_adesao()))

    def _gz_refazer_termos(self, forcar=False):
        """O termo novo de uma correção (ou o termo novo depois de recusado/vencido) é o substituto
        dos assinados em substituição: o vínculo `gz_rc_substituto_id` acompanha o termo vivo mais
        novo. No pedido de ADITIVO, o aditivo cancelado ou recusado nasce de novo, igual."""
        self.ensure_one()
        registro = self.sudo()
        self.env.cr.execute("SELECT COALESCE(MAX(id), 0) FROM gz_contrato")
        ultimo = self.env.cr.fetchone()[0]
        erro = super()._gz_refazer_termos(forcar=forcar)
        if registro.gz_rc_aditivo or registro.gz_rc_exclusao:
            registro._gz_rc_garantir_aditivo()
        novos = registro._gz_termos().filtered(lambda c: c.id > ultimo and c.estado != "assinado")
        registro._gz_rc_ligar_substitutos(novos)
        return erro

    def _gz_rc_ligar_substitutos(self, novos):
        """Liga os assinados em substituição aos termos novos: a adesão à adesão nova; o resto, ao
        termo principal novo."""
        self.ensure_one()
        antigos = self._gz_rc_em_substituicao()
        if not novos or not antigos:
            return False
        principal = novos.sorted("id")[-1]
        for antigo in antigos:
            mesmo_tipo = novos.filtered(lambda c, a=antigo: c.tipo_id == a.tipo_id).sorted("id")
            antigo.write({"gz_rc_substituto_id": (mesmo_tipo[-1:] or principal).id})
        return True

    def _gz_termo_problema(self, contrato, motivo):
        """O termo corrigido recusado ou vencido: o assinado antes CONTINUA valendo (RA5/D14) — a
        nota diz qual; o pedido vai à conferência com o alerta de sempre."""
        resultado = super()._gz_termo_problema(contrato, motivo)
        for rec in self.sudo().filtered(lambda a: a.estado in ESTADOS_ABERTOS):
            antigos = rec._gz_rc_em_substituicao().filtered(
                lambda c: c.gz_rc_substituto_id == contrato)
            if antigos:
                rec.message_post(body=_(
                    "O termo corrigido %(n)s foi %(m)s: o termo %(a)s, assinado antes, continua "
                    "valendo (o aceite do contrato não mudou). Gere um termo novo para a correção "
                    "ou encerre o pedido.") % {
                        "n": contrato.name, "a": ", ".join(antigos.mapped("name")),
                        "m": _("recusado") if motivo == "recusado" else _("vencido")},
                    message_type="notification", subtype_xmlid="mail.mt_note",
                    author_id=self.env.ref("base.partner_root").id)
        return resultado


class GzTermoLinkVigencia(models.Model):
    _inherit = "gz.termo.link"

    def _gz_dominio_termos(self, busca=None, de=None, ate=None, unidade=None):
        """A página dos termos assinados por link: o SUBSTITUÍDO sai (o que vale é o corrigido, que
        aparece quando assinado). Ele continua guardado no Odoo, com a trilha."""
        return super()._gz_dominio_termos(busca=busca, de=de, ate=ate, unidade=unidade) + [
            ("gz_rc_vigencia", "!=", "substituido")]
