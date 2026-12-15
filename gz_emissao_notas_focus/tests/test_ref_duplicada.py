# -*- coding: utf-8 -*-
"""A referência duplicada é deduplicação, não erro.

O cenário real: o envio chegou à Focus, a resposta se perdeu (timeout),
o Odoo fez rollback. A retentativa reusa a mesma ref — e a Focus
responde "referência já utilizada". Antes desta correção, isso estourava
UserError e a fatura ficava presa: incapaz de emitir de novo, com uma
nota órfã do outro lado.

Agora o cliente devolve ``status=ref_ja_utilizada`` e a emissão ADOTA a
nota existente: grava pending e deixa o cron de consulta resolver.
"""
from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


class ClienteFocusDuplicada:
    """Dublê: o POST responde que a ref já existe."""

    def emit_nfse(self, ref, payload):
        return {"status": "ref_ja_utilizada", "raw_status": 422,
                "mensagem": "Referência já foi utilizada"}

    def consult_nfse(self, ref):
        return {"status": "processando_autorizacao", "ref": ref}


@tagged("post_install", "-at_install", "gz_ref_duplicada")
class TestRefDuplicada(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        # Tomador com município resolvível (26/09/2026): a validação da
        # nota exige o IBGE do tomador. Uma cidade com código na base;
        # se não houver, cria uma.
        City = cls.env["res.city"]
        cidade = City.search([("ibge_code", "!=", False)], limit=1)
        if not cidade:
            estado = cls.env["res.country.state"].search(
                [("code", "=", "SC")], limit=1) or cls.env[
                "res.country.state"].search([], limit=1)
            cidade = City.create({"name": "Cidade Dup (teste)",
                                  "state_id": estado.id,
                                  "country_id": estado.country_id.id,
                                  "ibge_code": "4211900"})
        cls.parceiro = cls.env["res.partner"].create({
            "name": "Tomador Duplicada", "vat": "52998224725",
            "city_id": cidade.id, "city": cidade.name,
            "state_id": cidade.state_id.id, "country_id": cidade.country_id.id})
        cls.produto = cls.env["product.product"].create({
            "name": "Serviço Dup", "type": "service",
            "list_price": 150.0})

    def _fatura_postada(self):
        move = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.parceiro.id,
            "invoice_date": fields.Date.context_today(self.env["account.move"]),
            # Explícito (26/09/2026): vinha de um padrão da base local, e
            # na cópia da produção a fatura saía sem código de serviço.
            "l10n_br_service_code": "0101",
            "invoice_line_ids": [(0, 0, {
                "product_id": self.produto.id,
                "quantity": 1, "price_unit": 150.0})],
        })
        move.action_post()
        return move

    def test_ref_duplicada_adota_em_vez_de_estourar(self):
        """RETENTATIVA: a ref já era desta fatura — adota, vira pending.

        Até 22/09/2026 este teste usava fatura NOVA, sem ref anterior, e
        exigia adoção. Passava porque o código não distinguia reenvio de
        colisão — e era justamente a colisão (ref recém-gerada que
        pertencia a OUTRA fatura) que gravava a nota de um cliente na
        fatura de outro. O teste codificava o defeito. Agora ele monta o
        cenário que a docstring do módulo descreve: a ref já existia.
        """
        move = self._fatura_postada()
        move.sudo().l10n_br_fiscal_ref_seq = "NFS000001-000777"
        with patch.object(
                type(self.company), "_get_fiscal_api_client",
                return_value=ClienteFocusDuplicada()):
            resultado = move.gz_emitir_nota()
        self.assertEqual(move.l10n_br_fiscal_state, "pending")
        self.assertTrue(move.l10n_br_fiscal_ref)
        self.assertEqual(resultado["status"], "ref_ja_utilizada")

    def test_ref_recem_gerada_ja_usada_e_colisao_nao_adocao(self):
        """A ref acabou de ser gerada e a Focus já a conhece: é de OUTRA
        emissão. Adotar gravaria nesta fatura a NFS-e de outro cliente."""
        move = self._fatura_postada()
        self.assertFalse(move.l10n_br_fiscal_ref_seq)
        with patch.object(
                type(self.company), "_get_fiscal_api_client",
                return_value=ClienteFocusDuplicada()), \
                self.assertRaisesRegex(UserError, "outra emissão"):
            move.gz_emitir_nota()
        self.assertNotEqual(move.l10n_br_fiscal_state, "pending")

    def test_cliente_detecta_duplicada_por_codigo(self):
        """O 422 com código `referencia_ja_utilizada` vira status."""
        from odoo.addons.gz_emissao_notas_focus.models.focus_nfe_client \
            import FocusNFeClient
        cliente = FocusNFeClient("token-teste")

        resp = MagicMock()
        resp.status_code = 422
        resp.json.return_value = {"codigo": "referencia_ja_utilizada",
                                  "mensagem": "Referência já utilizada"}
        with patch("requests.request", return_value=resp):
            resultado = cliente._request("POST", "/v2/nfsen",
                                         params={"ref": "r1"},
                                         payload={})
        self.assertEqual(resultado["status"], "ref_ja_utilizada")

    def test_cliente_detecta_duplicada_por_texto(self):
        """Sem código estruturado, o texto da mensagem basta.

        A Focus varia o formato entre municipal e nacional — a detecção
        não pode depender de um único campo.
        """
        from odoo.addons.gz_emissao_notas_focus.models.focus_nfe_client \
            import FocusNFeClient
        cliente = FocusNFeClient("token-teste")

        resp = MagicMock()
        resp.status_code = 422
        resp.json.return_value = {
            "erros": [{"mensagem":
                       "Esta referência já existe em processamento"}]}
        with patch("requests.request", return_value=resp):
            resultado = cliente._request("POST", "/v2/nfsen",
                                         params={"ref": "r2"},
                                         payload={})
        self.assertEqual(resultado["status"], "ref_ja_utilizada")

    def test_outros_422_continuam_estourando(self):
        """A tolerância é SÓ para duplicada — rejeição real segue erro."""
        from odoo.exceptions import UserError
        from odoo.addons.gz_emissao_notas_focus.models.focus_nfe_client \
            import FocusNFeClient
        cliente = FocusNFeClient("token-teste")

        resp = MagicMock()
        resp.status_code = 422
        resp.json.return_value = {"codigo": "nfe_nao_autorizada",
                                  "mensagem": "CNAE incompatível"}
        with patch("requests.request", return_value=resp):
            with self.assertRaises(UserError):
                cliente._request("POST", "/v2/nfsen",
                                 params={"ref": "r3"}, payload={})
