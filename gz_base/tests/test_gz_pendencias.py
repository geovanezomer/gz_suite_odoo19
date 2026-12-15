# -*- coding: utf-8 -*-
"""B2 (0811r) — "O que falta configurar" na tela (UX-3 = CLI-6 = ARQ-4, PRD-7).

Antes a lista só existia pela ferramenta MCP `configuracao_pendente`: o dono de uma unidade nova
(Cocal do Sul) não via na tela o que impede operar. Agora o ponto é do gz_base —
`res.company._gz_pendencias()`, cada módulo soma o seu pedaço — e a tela lista o que falta por
unidade e para as cinco, "impede" antes de "atrapalha", com o atalho para onde se configura.
"""
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger


def _item(empresa, texto, gravidade="impede", sequencia=10, acao=None):
    return {"chave": "teste.%s" % texto, "area": "Teste", "texto": texto,
            "onde": "Configurações → Empresas", "gravidade": gravidade,
            "acao": acao, "sequencia": sequencia}


@tagged("post_install", "-at_install", "gz_pendencias")
class TestPendenciasConfiguracao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.outra = cls.env["res.company"].create({"name": "Unidade B2 (teste)"})
        cls.env.user.company_ids |= cls.outra
        cls.Company = cls.env.registry["res.company"]

    def _ponto_falso(self):
        empresa, outra = self.empresa, self.outra

        def _gz_pendencias(rec):
            if rec == empresa:
                return [_item(rec, "atrapalha aqui", "atrapalha", 5),
                        _item(rec, "impede aqui", "impede", 50,
                              acao="base.action_res_company_form")]
            if rec == outra:
                return [_item(rec, "impede na outra")]
            return []
        return patch.object(self.Company, "_gz_pendencias", _gz_pendencias)

    # ── o ponto ───────────────────────────────────────────────────────

    def test_cada_item_diz_o_que_onde_e_a_gravidade(self):
        """O contrato do ponto, valendo para o que os módulos instalados contribuem."""
        for item in self.empresa._gz_pendencias_lista():
            with self.subTest(item=item.get("chave")):
                self.assertTrue(item["texto"])
                self.assertTrue(item["onde"], "pendência sem 'onde' é reclamação")
                self.assertIn(item["gravidade"], ("impede", "atrapalha"))
                self.assertTrue(item["area"])

    def test_lista_ordenada_pela_sequencia(self):
        with self._ponto_falso():
            textos = [i["texto"] for i in self.empresa._gz_pendencias_lista()]
        self.assertEqual(textos, ["atrapalha aqui", "impede aqui"])

    @mute_logger("odoo.addons.gz_base.models.gz_extensao")
    def test_contribuicao_quebrada_aparece_na_lista(self):
        """Verificação que falhou não pode sumir calada: vira um item que diz o que não deu para
        conferir (log não é aviso)."""
        def quebra():
            raise ValueError("de propósito")
        base = [_item(self.empresa, "veio antes")]
        r = self.empresa._gz_pendencias_somar(base, quebra, "verificações de teste")
        self.assertEqual(r[0]["texto"], "veio antes")
        self.assertEqual(len(r), 2)
        self.assertIn("verificações de teste", r[1]["texto"])
        self.assertEqual(r[1]["gravidade"], "atrapalha")

    def test_contribuicao_boa_soma(self):
        r = self.empresa._gz_pendencias_somar(
            [], lambda: [_item(self.empresa, "nova")], "x")
        self.assertEqual([i["texto"] for i in r], ["nova"])

    # ── a tela ────────────────────────────────────────────────────────

    def _linhas(self, acao):
        self.assertEqual(acao["res_model"], "gz.configuracao.pendencia")
        return self.env["gz.configuracao.pendencia"].search(acao["domain"])

    def test_tela_das_cinco_traz_cada_unidade_impede_primeiro(self):
        with self._ponto_falso():
            acao = self.env["res.company"]._gz_abrir_pendencias()
        linhas = self._linhas(acao)
        da_empresa = linhas.filtered(lambda l: l.company_id == self.empresa)
        self.assertEqual(da_empresa.mapped("texto"), ["impede aqui", "atrapalha aqui"],
                         "o que impede vem antes do que atrapalha")
        self.assertEqual(linhas.filtered(lambda l: l.company_id == self.outra).mapped("texto"),
                         ["impede na outra"])
        self.assertEqual(set(da_empresa.mapped("gravidade")), {"impede", "atrapalha"})

    def test_tela_por_unidade(self):
        with self._ponto_falso():
            acao = self.outra.action_gz_pendencias()
        linhas = self._linhas(acao)
        self.assertEqual(linhas.company_id, self.outra)
        self.assertEqual(linhas.mapped("texto"), ["impede na outra"])

    def test_atalho_abre_a_empresa_da_linha(self):
        with self._ponto_falso():
            linhas = self._linhas(self.env["res.company"]._gz_abrir_pendencias())
        linha = linhas.filtered(lambda l: l.texto == "impede aqui")
        acao = linha.action_gz_abrir()
        self.assertEqual(acao["res_model"], "res.company")
        self.assertEqual(acao["res_id"], self.empresa.id)
        self.assertFalse(linhas.filtered(lambda l: l.texto == "atrapalha aqui").acao,
                         "sem atalho, a linha só diz o caminho")

    def test_faixa_da_empresa_conta_o_que_impede(self):
        with self._ponto_falso():
            self.empresa.invalidate_recordset(["gz_pendencias_total", "gz_pendencias_impedem"])
            self.assertEqual(self.empresa.gz_pendencias_total, 2)
            self.assertEqual(self.empresa.gz_pendencias_impedem, 1)

    def test_o_ponto_conta_como_isolado_no_catalogo(self):
        """`_gz_pendencias_somar` usa `_gz_contribuir`: o catálogo dos pontos de extensão
        (`gz.extensao.registro`) tem de reconhecer o ponto como isolado."""
        ponto = [p for p in self.env["gz.extensao.registro"].gz_pontos()
                 if p["modelo"] == "res.company" and p["metodo"] == "_gz_pendencias"]
        self.assertEqual(len(ponto), 1)
        self.assertTrue(ponto[0]["isolado"])
