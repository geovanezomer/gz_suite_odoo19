# -*- coding: utf-8 -*-
"""A superfície pública do emissor, testada de fora.

Este módulo tinha 13 testes para 1.028 linhas — e a lacuna estava
exatamente na parte mais exposta: as rotas ``auth="public"`` que emitem
documento fiscal no balcão. Os testes de modelo cobrem a regra; estes
cobrem o PORTÃO — token, vínculo e revogação — batendo nas rotas por
HTTP de verdade, como um curioso bateria.

O que se garante aqui:

- token inexistente e link arquivado respondem **404**, não 403 — negar
  acesso confirmaria que a rota existe e convidaria a enumerar;
- o ``r=`` de outro link não vaza atendimento alheio;
- o download confere o vínculo registro→link antes de servir bytes;
- regenerar o token mata o link antigo NA HORA.
"""
from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install", "gz_emissao_publico")
class TestControllerPublico(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.company = cls.env.company
        cls.link = cls.env["gz.emissao.link"].create({
            "name": "Operador Teste Público",
            "company_id": cls.company.id,
        })
        cls.outro_link = cls.env["gz.emissao.link"].create({
            "name": "Outro Operador",
            "company_id": cls.company.id,
        })

    def _get(self, caminho):
        return self.url_open(caminho, timeout=30)

    def test_token_valido_abre_o_formulario(self):
        r = self._get("/emitir/%s" % self.link.token)
        self.assertEqual(r.status_code, 200)

    def test_token_inexistente_e_404(self):
        """404, não 403 — não confirmar que a rota existe."""
        r = self._get("/emitir/nao-existe-token")
        self.assertEqual(r.status_code, 404)

    def test_link_arquivado_e_404(self):
        link = self.env["gz.emissao.link"].create({
            "name": "Efêmero", "company_id": self.company.id})
        token = link.token
        link.action_archive()
        r = self._get("/emitir/%s" % token)
        self.assertEqual(r.status_code, 404)

    def test_regenerar_token_mata_o_antigo_na_hora(self):
        """Revogação imediata: o valor do link revogável está aqui."""
        link = self.env["gz.emissao.link"].create({
            "name": "Rotativo", "company_id": self.company.id})
        antigo = link.token
        link.action_regenerar_token()
        self.assertNotEqual(link.token, antigo)
        r = self._get("/emitir/%s" % antigo)
        self.assertEqual(r.status_code, 404)
        r2 = self._get("/emitir/%s" % link.token)
        self.assertEqual(r2.status_code, 200)

    def test_registro_de_outro_link_nao_aparece(self):
        """Trocar o ``r=`` na URL não exibe atendimento alheio.

        A página abre (200 — o token é válido), mas sem o registro do
        outro operador: o formulário volta ao estado inicial.
        """
        registro = self.env["gz.emissao.registro"].create({
            "link_id": self.outro_link.id,
            "company_id": self.company.id,
            "descricao": "Consulta sigilosa",
            "valor": 100.0,
        })
        r = self._get("/emitir/%s?r=%s" % (self.link.token, registro.id))
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(b"Consulta sigilosa", r.content)

    def test_baixar_de_registro_alheio_e_404(self):
        registro = self.env["gz.emissao.registro"].create({
            "link_id": self.outro_link.id,
            "company_id": self.company.id,
            "descricao": "Nota alheia",
            "valor": 50.0,
        })
        r = self._get("/emitir/%s/baixar/%s/pdf" % (
            self.link.token, registro.id))
        self.assertEqual(r.status_code, 404)

    def test_baixar_sem_anexo_e_404(self):
        """Registro do próprio link, mas nota ainda sem PDF: 404 limpo."""
        registro = self.env["gz.emissao.registro"].create({
            "link_id": self.link.id,
            "company_id": self.company.id,
            "descricao": "Sem anexo ainda",
            "valor": 80.0,
        })
        r = self._get("/emitir/%s/baixar/%s/pdf" % (
            self.link.token, registro.id))
        self.assertEqual(r.status_code, 404)
