# -*- coding: utf-8 -*-
"""Obra ARQ, F3 etapa 3b (C3) — a reauditoria (`REAUDITORIA_F3.md`) no balcão e as decisões do dono
de 15/12. Cada teste falha no `d64637c`:

* REAUD-1: o "Tirar dependente" (FR14) dizia "Na exclusão de dependente não há multa", o termo
  levava R$ 0,00 fixo e o efeito cobrava a multa própria — agora o passo "o que vai acontecer" é a
  prévia do motor (a multa, a mensalidade), a versão que a tela mostrou vai ao `efetivar`, e a
  tela, o termo e o efeito dão o mesmo valor;
* Q-C na tela: "Isentar a multa" só para o gestor (o papel lido do banco), com motivo; a recepção
  não vê, e o motor recusa a isenção que a tela não ofereceu;
* REAUD-2: no "Editar contrato", sai dois e entra um — só a saída de MAIOR multa vai em par; o
  pedido recusado depois de a exclusão assinada cobra a multa de quem saiu em par.
"""
import re
import secrets

from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.models.familia_frases import TEXTO_MUDOU_CONTRATO
from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica_adesao.models.adesao import so_digitos
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO
from odoo.addons.gz_contratos_clinica.tests.test_f3_e3_ponte import _papel

from ..models.ator import Ator
from .comum import AREA, arvore, valor
from .test_0512_integ import _Integ
from .test_o4a_porta import _texto

SAIDA = AREA + "/saida"
#: a multa própria simulada no dono do cálculo (`_gz_multa_propria`): o plano do cenário já tem
#: associados (a regra não se muda); as exceções, a prévia, o termo e o efeito são os reais
MULTAS = {"Lia Pereira Dias": 60.0, "Davi Pereira Dias": 30.0}


@tagged("post_install", "-at_install", "gz_f3_c3", "gz_portal_recepcao")
class TestF3C3Balcao(_Integ, HttpCase):

    def setUp(self):
        super().setUp()
        Vinc = type(self.env["gz.clinica.paciente.convenio"])
        self.patch(Vinc, "_gz_tem_clausula_multa_dependente", lambda rec: True)

        def _propria(rec, data=None):
            valor_ = MULTAS.get(rec.paciente_id.name, 0.0)
            return {"vinculo_id": rec.id, "nome": rec.paciente_id.name or "",
                    "papel": "dependente", "valor": valor_, "meses": 4 if valor_ else 0,
                    "porque": "" if valor_ else "cumprida", "propria": True, "ate": False}
        self.patch(Vinc, "_gz_multa_propria", _propria)
        # BUG-7: a multa precisa do produto da taxa (e a unidade, do plano de contas da fatura)
        if not self.env["account.journal"].sudo().search_count(
                [("company_id", "=", self.unidade.id), ("type", "=", "sale")]):
            self.env["account.chart.template"].try_loading("generic_coa", company=self.unidade,
                                                           install_demo=False)
        produto = self.env["product.product"].sudo().create(
            {"name": "Taxas C3", "type": "service", "list_price": 0.0})
        self.patch(Vinc, "_gz_produto_da_taxa", lambda rec: produto)
        self.cpf = so_digitos(self.vinculo.paciente_id.vat)

    def _ator(self):
        return Ator(self.recep, self.unidade, self.unidade)

    def _post(self, dados):
        html = self._abrir(SAIDA + "?tipo=exclusao")
        dados = dict({"csrf_token": valor(html, "csrf_token"), "tipo": "exclusao",
                      "cpf": self.cpf}, **dados)
        with mute_logger(*SILENCIO):
            return self.url_open(SAIDA, data=dados, allow_redirects=False)

    def _previa(self, deps, isentar=""):
        resposta = self._post({"etapa": "previa", "dep": [d.id for d in deps],
                               "motivo": "pedido_titular", "isentar_novo": isentar})
        self.assertEqual(resposta.status_code, 200, resposta.text[-800:])
        return resposta.text

    def _evento(self, vinculo, tipo):
        vinculo.invalidate_recordset()
        return vinculo.sudo().evento_ids.filtered(lambda e: e.tipo == tipo)

    # ── REAUD-1 ──────────────────────────────────────────────────────────
    def test_reaud1_tela_termo_e_efeito_dao_a_mesma_multa(self):
        busca = _texto(self._post({"etapa": "buscar"}).text)
        self.assertNotIn("não há multa", busca, "a frase fixa saiu")
        self.assertIn("Ver o que vai acontecer", busca)
        html = self._previa(self.lia)
        tela = _texto(html)
        self.assertIn("O que vai acontecer", tela)
        self.assertIn("Multa por saída antecipada: R$ 60,00", tela, "a tela mostra a multa")
        self.assertTrue(valor(html, "versao"), "a versão da prévia vai ao salvar")
        self.assertFalse(arvore(html).xpath('//*[@data-gz-isencao]'), "a recepção não isenta")
        resposta = self._post({"etapa": "salvar", "dep": [self.lia.id], "motivo": "pedido_titular",
                               "versao": valor(html, "versao"), "ato": valor(html, "ato")})
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        numero = int(re.search(r"/saida/(\d+)", resposta.headers["Location"]).group(1))
        termo = self.env["gz.contrato"].sudo().browse(numero)
        self.assertEqual(termo._gz_dados()["multa"]["valor"], "60,00")
        self.assertIn("R$ 60,00", str(termo.corpo_renderizado), "o termo diz a multa")
        self.assertEqual(self._anexar(termo).status_code, 303)
        self.assertFalse(self.lia.ativo)
        self.assertEqual(sum(self._evento(self.lia, "multa").mapped("valor")), 60.0,
                         "o efeito cobra o que a tela e o termo disseram")

    def test_reaud1_a_versao_que_a_tela_mostrou_vai_ao_efetivar(self):
        Saida = self.env["gz.recepcao.saida"].with_user(self.recep).sudo()
        achado = Saida._gz_buscar(self.unidade, "exclusao", self.cpf)
        previa = Saida._gz_previa_exclusao(self._ator(), achado, [self.lia.id])
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertEqual(previa["multa"]["valor"], 60.0)
        # a família muda entre a tela e o salvar (outra pessoa tirou o Davi)
        self.davi.sudo().with_context(gz_termos_desligados=MARCA).write({"ativo": False})
        resultado = Saida._gz_salvar(self._ator(), "exclusao", self.cpf, "pedido_titular",
                                     [self.lia.id], {}, False, secrets.token_urlsafe(24),
                                     versao=previa["versao"])
        self.assertFalse(resultado["ok"])
        self.assertEqual(resultado["erro"], TEXTO_MUDOU_CONTRATO)
        self.assertTrue(self.lia.ativo)

    # ── Q-C na tela ──────────────────────────────────────────────────────
    def test_qc_isentar_a_multa_so_o_gestor_na_tela(self):
        Saida = self.env["gz.recepcao.saida"].with_user(self.recep).sudo()
        recusado = Saida._gz_salvar(self._ator(), "exclusao", self.cpf, "pedido_titular",
                                    [self.lia.id], {}, False, secrets.token_urlsafe(24),
                                    isentar="Eu quis (recepção)")
        self.assertFalse(recusado["ok"], "a isenção que a tela não ofereceu: o motor recusa")
        self.assertIn("gestor", recusado["erro"])
        # o gestor (o papel lido do banco: aqui, simulado no dono da regra)
        self.patch(type(self.env["gz.clinica.familia"]), "_gz_pode_isentar_multa",
                   lambda rec, ator: True)
        html = self._previa(self.lia)
        self.assertTrue(arvore(html).xpath('//*[@data-gz-isencao]'), "o gestor vê a isenção")
        html = self._previa(self.lia, isentar="Mudou de cidade (C3)")
        self.assertIn("Sem multa: isenção do gestor", _texto(html))
        resposta = self._post({"etapa": "salvar", "dep": [self.lia.id], "motivo": "pedido_titular",
                               "versao": valor(html, "versao"), "ato": valor(html, "ato"),
                               "isentar": valor(html, "isentar")})
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        numero = int(re.search(r"/saida/(\d+)", resposta.headers["Location"]).group(1))
        termo = self.env["gz.contrato"].sudo().browse(numero)
        self.assertIn("Mudou de cidade (C3)", termo.gz_motor_isencao)
        self.assertIn("Sem multa: isenção do gestor", str(termo.corpo_renderizado))
        self.assertEqual(self._anexar(termo).status_code, 303)
        self.assertFalse(self._evento(self.lia, "multa"), "a multa isenta não é cobrada")

    # ── REAUD-2 ──────────────────────────────────────────────────────────
    def _editar_dois_saem_um_entra(self):
        Editar = self.env["gz.recepcao.editar"]
        form = Editar._gz_form(self.vinculo)
        resultado = Editar.with_user(self.recep).sudo()._gz_salvar(
            self._ator(), self.vinculo, Editar._gz_versao(self.vinculo), form["titular"],
            [{"vid": self.lia.id, "sai": "pedido_titular"},
             {"vid": self.davi.id, "sai": "pedido_titular"}],
            [{"nome": "Theo Pereira Dias", "data_nascimento": "2021-02-02",
              "parentesco": "filho", "cpf": "", "nome_mae": "Rosa Pereira Dias",
              "nome_pai": "Não declarado"}],
            "Não tem e-mail", secrets.token_urlsafe(24), papel=True)
        self.assertTrue(resultado["ok"], resultado["erro"])
        pedido = resultado["pedido"].sudo()
        return pedido, pedido._gz_rc_exclusoes()

    def test_reaud2_sai_dois_entra_um_so_a_maior_multa_vai_em_par(self):
        _pedido, exclusao = self._editar_dois_saem_um_entra()
        self.assertEqual(exclusao.gz_motor_troca_ids, self.lia, "a entrada isenta a maior multa")
        exclusao._gz_assinar_em_papel(_papel(), "termo assinado.jpg")
        self.assertFalse(self.lia.ativo or self.davi.ativo, exclusao.efeito_mensagem)
        self.assertFalse(self._evento(self.lia, "multa"), "Lia sai em par: sem multa (por ora)")
        self.assertEqual(self._evento(self.davi, "multa").valor, 30.0,
                         "Davi sai sozinho: paga a multa dele")

    def test_reaud2_pedido_recusado_cobra_quem_saiu_em_par(self):
        pedido, exclusao = self._editar_dois_saem_um_entra()
        exclusao._gz_assinar_em_papel(_papel(), "termo assinado.jpg")
        self.assertFalse(self._evento(self.lia, "multa"))
        pedido._gz_encerrar("A entrada não foi aprovada (C3).", momento="recusado", avisar=False)
        self.assertEqual(self._evento(self.lia, "multa").valor, 60.0,
                         "a entrada não aconteceu: a isenção da troca não vale")
