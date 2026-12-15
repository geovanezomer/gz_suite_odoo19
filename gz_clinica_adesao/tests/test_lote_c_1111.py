# -*- coding: utf-8 -*-
"""Pacote 0811n, grupo C (avaliação da suíte de 11/11/2026).

- Q9 (ENG-05): "o gestor responde até…" usa os dias úteis do gz_base (com feriados nacionais).
- PRD-4: "Registros para o gestor" sai de "Relacionamento" para "Pendências do gestor".
- UIX-03: no celular, o erro do "Continuar" aparecia no alto, fora da vista — o aviso de erro rola
  até ele.
- UIX-04: os rótulos do titular (cadastro em etapas) e do dependente ligados aos campos (`for`).
- UIX-05: "Recomeçar", "Prefiro fazer com ajuda" e o tipo do documento (CNH/RG/CIN) sem `btn-sm`.

As telas são JavaScript sem teste de navegador para isso: os três últimos conferem o código-fonte
(o mesmo padrão de `test_fk2_camera_site.TestFk2Bundle`).
"""
import pathlib
import re
from datetime import date

from odoo.tests import TransactionCase, tagged

JS = (pathlib.Path(__file__).resolve().parents[1] / "static" / "src" / "js" / "gz_adesao.js")


def _funcao(fonte, assinatura):
    """O corpo de `function <assinatura>` (até a chave que fecha, contando chaves)."""
    inicio = fonte.index("function " + assinatura)
    abre = fonte.index("{", inicio)
    nivel, i = 0, abre
    while True:
        if fonte[i] == "{":
            nivel += 1
        elif fonte[i] == "}":
            nivel -= 1
            if not nivel:
                return fonte[inicio:i + 1]
        i += 1


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_lote_c_1111")
class TestLoteC1111Adesao(TransactionCase):

    def test_q9_resposta_do_gestor_pula_o_feriado(self):
        from odoo.addons.gz_clinica_adesao.models import registro_gestor
        # quarta 18/11/2026 + 2 dias úteis: quinta 19, (sexta 20 é feriado) segunda 23
        self.assertEqual(registro_gestor.dias_uteis_depois(date(2026, 11, 18)), date(2026, 11, 23))

    def test_prd4_registros_para_o_gestor_em_pendencias(self):
        menu = self.env.ref("gz_clinica_adesao.menu_gz_clinica_registro_gestor")
        self.assertEqual(menu.parent_id, self.env.ref("gz_clinica.menu_pendencias_gestor"))
        self.assertEqual(set(menu.group_ids.mapped(lambda g: g.get_external_id()[g.id])),
                         {"gz_clinica.group_gestor", "base.group_system"}, "permissões iguais")

    def test_uix03_erro_rola_ate_o_aviso(self):
        corpo = _funcao(JS.read_text(encoding="utf-8"), "mostrarAviso(")
        self.assertIn("scrollIntoView", corpo)
        # só no erro (o aviso informativo não puxa a página)
        self.assertRegex(corpo, r'if \(texto && tipo === "danger"[^)]*\)[^}]*scrollIntoView')

    def test_uix04_rotulos_ligados_no_titular_e_no_dependente(self):
        fonte = JS.read_text(encoding="utf-8")
        for assinatura in ("telaTitular(", "blocoDependente("):
            with self.subTest(tela=assinatura):
                corpo = _funcao(fonte, assinatura)
                campo = _funcao(corpo, "campo(")
                self.assertIn('"for"', campo, "o rótulo aponta para o campo")

    def test_uix05_alvos_sem_btn_sm(self):
        fonte = JS.read_text(encoding="utf-8")
        for inicio in ("var recomecar = el(", "ajudaEl = el("):
            with self.subTest(botao=inicio):
                linha = [l for l in fonte.splitlines() if inicio in l]
                self.assertEqual(len(linha), 1)
                self.assertIn("btn", linha[0])
                self.assertNotIn("btn-sm", linha[0])
        rotulos_tipo = re.findall(r'el\("label", \{"class": "([^"]*)", "for": id, text: o\[1\]\}\)',
                                  fonte)
        self.assertEqual(len(rotulos_tipo), 2, "os dois grupos CNH/RG/CIN")
        for classe in rotulos_tipo:
            self.assertNotIn("btn-sm", classe)
