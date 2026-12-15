# -*- coding: utf-8 -*-
"""A tela do caixa (pacote 0811n, avaliação de 11/11/2026): UIX-01, UIX-04/05, UIX-06, UIX-08.

O `lerValor` do `caixa.js` roda de verdade (no node), contra a MESMA tabela de casos do leitor da
emissão rápida (`gz_emissao_rapida/tests/test_valor_digitado.py`, A3 do 0811m) — sem dependência
entre os módulos: a regra é copiada, a tabela é a prova. O resto é guarda estática do template.
"""
import json
import os
import re
import shutil
import subprocess

from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tools.misc import file_open

#: A tabela do A3 (emissão rápida): texto digitado → reais; None = não ficou claro (recusa).
CASOS = {"1500": 1500.0, "1.500,00": 1500.0, "1,5": 1.5, "1.5": 1.5, "10.50": 10.5,
         "1.500.000": 1500000.0, "R$ 1.234,56": 1234.56, "150,00": 150.0, "": 0.0,
         "1.500": None, "12,345": None, "1,2,3": None}


def _ler(caminho):
    with file_open(caminho) as arquivo:
        return arquivo.read()


@tagged("post_install", "-at_install", "gz_caixa")
class TestCaixaTela(TransactionCase):

    def test_ler_valor_tem_a_regra_da_emissao(self):
        """UIX-01: `parseFloat("1.500")` dava R$ 1,50 no livro, sem aviso. Agora, como na emissão:
        com vírgula os pontos são milhar; "1.500" sem vírgula é ambíguo (NaN, não lança); mais de 2
        casas depois da vírgula também."""
        node = shutil.which("node") or "/opt/node22/bin/node"
        if not os.path.exists(node):
            self.skipTest("sem node nesta máquina")
        js = _ler("gz_clinica_caixa/static/src/js/caixa.js")
        funcao = re.search(r"^function lerValor\(.*?^}\n", js, re.S | re.M)
        self.assertTrue(funcao, "lerValor é uma função de topo do caixa.js")
        programa = "%s\nconsole.log(JSON.stringify(%s.map(lerValor)));" % (
            funcao.group(0), json.dumps(list(CASOS)))
        saida = subprocess.run([node, "-e", programa], capture_output=True, text=True,
                               timeout=30, check=True).stdout
        lidos = dict(zip(CASOS, json.loads(saida)))   # NaN vira null no JSON
        self.assertEqual(lidos, CASOS)

    def test_eco_do_valor_antes_de_gravar(self):
        """UIX-01: a janela diz o que vai gravar ("Vai lançar R$ 1.500,00") ou por que não grava."""
        xml = _ler("gz_clinica_caixa/static/src/xml/caixa.xml")
        js = _ler("gz_clinica_caixa/static/src/js/caixa.js")
        self.assertIn('t-esc="ecoValor.texto"', xml)
        self.assertIn("Vai lançar", js)
        self.assertIn("AVISO_VALOR", js)
        self.assertEqual(js.count("this.valorDaJanela("), 3,
                         "abrir, lançar e fechar recusam o valor que não ficou claro")

    def test_janela_e_dialogo_com_foco_e_teclado(self):
        """UIX-06: a janela é um diálogo (role/aria), o foco vai ao campo de valor, Esc fecha e
        Enter confirma."""
        xml = _ler("gz_clinica_caixa/static/src/xml/caixa.xml")
        js = _ler("gz_clinica_caixa/static/src/js/caixa.js")
        self.assertRegex(xml, r'role="dialog"[^>]*aria-modal="true"[^>]*aria-labelledby="gz-cx-titulo-janela"')
        self.assertIn('id="gz-cx-titulo-janela"', xml)
        self.assertIn('t-on-keydown="teclaNaJanela"', xml)
        self.assertGreaterEqual(xml.count('t-ref="autofocus"'), 4, "abrir, lançar, fechar, estornar")
        self.assertIn("useAutofocus", js)
        self.assertIn('"Escape"', js)
        self.assertIn('"Enter"', js)

    def test_rotulos_ligados_e_sem_emoji(self):
        """UIX-04: cada rótulo aponta para o seu campo. UIX-08: ícones `fa-*` do Odoo, não emoji."""
        xml = _ler("gz_clinica_caixa/static/src/xml/caixa.xml")
        rotulos = re.findall(r"<label\b[^>]*>", xml)
        self.assertTrue(rotulos)
        for rotulo in rotulos:
            alvo = re.search(r'\sfor="([^"]+)"', rotulo)
            self.assertTrue(alvo, rotulo)
            self.assertIn('id="%s"' % alvo.group(1), xml)
        emoji = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
        for caminho in ("gz_clinica_caixa/static/src/xml/caixa.xml",
                        "gz_clinica_caixa/static/src/js/caixa.js",
                        "gz_clinica_caixa/models/caixa.py"):
            self.assertFalse(emoji.findall(_ler(caminho)), caminho)

    def test_tela_manda_icone_fa(self):
        """UIX-08: a categoria chega à tela com a classe do ícone do Odoo — inclusive a que alguém
        cadastrou com emoji antes desta versão (vira o ícone padrão)."""
        self.env["gz.caixa.categoria"].create({"name": "Lanche", "tipo": "saida", "icone": "\U0001F354"})
        tela = self.env["gz.caixa.dia"].gz_tela()
        icones = [c["icone"] for t in ("entrada", "saida") for c in tela["categorias"][t]]
        self.assertTrue(icones)
        self.assertTrue(all(re.fullmatch(r"fa-[a-z0-9-]+", i) for i in icones), icones)


@tagged("post_install", "-at_install", "gz_caixa")
class TestCaixaJanelaTour(HttpCase):
    """UIX-01 + UIX-06 no navegador: o tour digita "1.500" (aviso, não lança), "1.500,00" (eco e
    Enter lança), e Esc fecha. Aqui: o livro tem R$ 1.500,00 — nunca R$ 1,50."""

    def test_janela_do_caixa(self):
        empresa = self.env.company
        diario = self.env["account.journal"].create({
            "name": "Caixa Tour", "type": "cash", "code": "CXTR", "company_id": empresa.id})
        empresa.write({"gz_caixa_journal_id": diario.id})
        Dia = self.env["gz.caixa.dia"]
        Dia.sudo().search([("company_id", "=", empresa.id)]).write({"estado": "fechado"})
        self.env.cr.execute("UPDATE gz_caixa_dia SET data = data - 3650 WHERE company_id = %s",
                            (empresa.id,))
        ultimo = Dia._gz_ultimo_fechado(empresa)
        base = ultimo.fechamento_contado if ultimo else 0.0
        dia = Dia.browse(Dia.gz_abrir(base))
        self.start_tour("/odoo/action-gz_clinica_caixa.action_caixa_recepcao", "gz_caixa_janela",
                        login="admin")
        manuais = dia.movimento_ids.filtered(lambda m: not m.automatico)
        self.assertEqual(manuais.mapped("valor"), [1500.0])
